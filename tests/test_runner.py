"""The loop with a stand-in for Blender: what goes back, what stays, and what survives a crash."""

import copy

import pytest
from conftest import ANSWERS

from sceneloop import gates
from sceneloop.executors import ScriptedExecutor
from sceneloop.frontier import next_step
from sceneloop.gates import Problem
from sceneloop.runner import Context, resume, start
from sceneloop.store import Store, StoreError

YES = {"approve": True, "note": "good"}
NO = {"approve": False, "note": ""}
ELEMENTS = ("ribs", "long-table", "benches", "shelves", "lanterns", "trees")


class FakeBlender:
    """Everything is seen and well lit, but for what a test puts in ``wrong``."""

    def __init__(self):
        self.calls, self.wrong = [], {}

    def fill(self, request):
        self.calls.append((request.node, request.revision))
        seen = {"cam": {name: 1.0 for name in ELEMENTS}}
        measured = {"seen": seen, "images": {"cam": {"brightness": 0.5, "clipped": 0.0}}}
        change = self.wrong.get((request.node, request.revision)) or self.wrong.get(request.node)
        if isinstance(change, Exception):
            self.wrong.clear()
            raise change
        if change:
            measured = copy.deepcopy(measured)
            change(measured)
        return measured


class Recorder(ScriptedExecutor):
    def __init__(self):
        super().__init__(ANSWERS)
        self.requests = []

    def fill(self, request):
        self.requests.append(request)
        return super().fill(request)


@pytest.fixture
def run(tmp_path, seed):
    store = Store(tmp_path / "run", seed, create=True)
    yield Context(seed, store, {"model": Recorder(), "blender": FakeBlender()}, (gates.check,), lambda text: None)
    store.close()


def dark(measured):
    measured["images"]["cam"]["brightness"] = 0.05


def hidden(measured):
    measured["seen"]["cam"]["trees"] = 0.1


def revisions(run):
    return {name: row.revision for name, row in run.store.rows().items()}


def to_the_look_stage(run):
    start(run)
    resume(run, YES)
    return resume(run, YES)


def test_a_run_stops_at_each_stage_and_then_ends(run):
    asked = [start(run), resume(run, YES), resume(run, YES)]
    assert [item["stage"] for item in asked] == ["concept", "layout", "look"]
    assert resume(run, YES) == {"state": "completed"}
    assert resume(run) == {"state": "completed"}
    assert run.store.state() == "completed"


def test_nothing_of_the_next_stage_begins_before_the_approval(run):
    start(run)
    assert {request.node for request in run.executors["model"].requests} == {"brief", "elements"}
    assert resume(run)["stage"] == "concept"  # asking again changes nothing
    assert len(run.executors["model"].requests) == 2


def test_a_gate_sends_the_work_back_with_the_reason(run):
    start(run)
    resume(run, YES)
    tries = [request for request in run.executors["model"].requests if request.node == "layout"]
    assert tries[0].feedback is None
    assert "stand in each other" in tries[1].feedback["problems"][0]["reason"]


def test_a_dark_image_goes_back_to_the_light_and_to_nothing_else(run):
    run.executors["blender"].wrong[("render", 1)] = dark
    to_the_look_stage(run)
    assert revisions(run) == {"brief": 1, "elements": 1, "layout": 2, "graybox": 1, "materials": 1, "light": 2, "render": 2}
    assert run.executors["blender"].calls == [("graybox", 1), ("render", 1), ("render", 2)]


def test_the_earlier_work_is_kept(run):
    run.executors["blender"].wrong[("render", 1)] = dark
    to_the_look_stage(run)
    first, second = (run.store.folder("light", number) / "payload.json" for number in (1, 2))
    assert first.read_text() != second.read_text()


def test_a_return_behind_an_approved_stage_asks_a_person(run):
    run.executors["blender"].wrong[("render", 1)] = hidden
    asked = to_the_look_stage(run)
    assert (asked["question"], asked["why"], asked["target"]) == ("return", "past_approval", "layout")
    assert run.store.approved()["layout"]
    asked = resume(run, YES)
    assert asked["stage"] == "layout"  # the approval is gone, because what it was given for has changed
    assert revisions(run)["layout"] == 3 and revisions(run)["elements"] == 1


def test_a_person_can_take_the_work_as_it_is(run):
    run.executors["blender"].wrong[("render", 1)] = hidden
    to_the_look_stage(run)
    assert resume(run, NO)["stage"] == "look"
    assert run.store.log()[-1] == {**run.store.log()[-1], "kind": "accept", "node": "render", "by": "person"}


def test_a_loop_that_does_not_get_better_stops_and_asks(run):
    run.executors["blender"].wrong["render"] = dark
    asked = to_the_look_stage(run)
    assert (asked["why"], asked["target"]) == ("too_many_returns", "light")
    assert revisions(run)["light"] == 1 + run.seed.max_returns
    assert resume(run, YES)["why"] == "too_many_returns"  # the person gave it as many tries again
    assert revisions(run)["light"] == 1 + 2 * run.seed.max_returns
    assert resume(run, NO)["stage"] == "look"


def test_a_person_sends_a_stage_back_with_words(run):
    start(run)
    resume(run, YES)
    with pytest.raises(StoreError, match="--note"):
        resume(run, NO)
    with pytest.raises(StoreError, match="layout"):
        resume(run, {"approve": False, "note": "closer", "target": "graybox"})
    assert resume(run, {"approve": False, "note": "move the table closer", "target": "layout"})["stage"] == "layout"
    last = run.executors["model"].requests[-1]
    assert last.feedback["problems"][0]["reason"] == "move the table closer"


def test_after_a_crash_the_run_goes_on_where_it_was(run):
    start(run)
    run.executors["blender"].wrong["graybox"] = RuntimeError("Blender is gone")
    with pytest.raises(RuntimeError):
        resume(run, YES)
    before = len(run.executors["model"].requests)
    assert resume(run)["stage"] == "layout"
    assert len(run.executors["model"].requests) == before  # no accepted work is made twice


def test_work_that_was_finished_just_before_a_crash_is_used(run, monkeypatch):
    start(run)
    filled = Store.filled

    def crash_after_blender(store, name, wall_s):
        if name == "graybox":
            raise RuntimeError("power cut")
        filled(store, name, wall_s)

    monkeypatch.setattr(Store, "filled", crash_after_blender)
    with pytest.raises(RuntimeError):
        resume(run, YES)
    monkeypatch.undo()
    resume(run)
    assert run.executors["blender"].calls == [("graybox", 1)]


class PowerCut(Exception):
    pass


def cut_after(monkeypatch, name):
    """The store has the change, the LangGraph checkpoint does not."""
    change = getattr(Store, name)

    def then_die(*args, **kwargs):
        change(*args, **kwargs)
        raise PowerCut

    monkeypatch.setattr(Store, name, then_die)


def test_a_crash_right_after_a_person_sent_a_stage_back_does_not_skip_the_approval(run, monkeypatch):
    start(run)
    cut_after(monkeypatch, "send_back")
    with pytest.raises(PowerCut):
        resume(run, {"approve": False, "note": "warmer", "target": "elements"})
    monkeypatch.undo()
    with pytest.raises(StoreError, match="asks nothing"):
        resume(run, YES)  # it would approve work that nobody has made yet
    assert resume(run)["stage"] == "concept"
    assert revisions(run)["elements"] == 2 and not run.store.approved()["concept"]


@pytest.mark.parametrize(("answer", "change", "stage"), [(YES, "send_back", "layout"), (NO, "accept", "look")])
def test_a_crash_right_after_a_held_return_was_answered_does_not_lock_the_run(run, monkeypatch, answer, change, stage):
    run.executors["blender"].wrong[("render", 1)] = hidden
    to_the_look_stage(run)
    cut_after(monkeypatch, change)
    with pytest.raises(PowerCut):
        resume(run, answer)
    monkeypatch.undo()
    assert resume(run)["stage"] == stage


def test_a_crash_right_after_an_approval_goes_on(run, monkeypatch):
    start(run)
    cut_after(monkeypatch, "approve")
    with pytest.raises(PowerCut):
        resume(run, YES)
    monkeypatch.undo()
    assert resume(run)["stage"] == "layout"


def test_a_stage_with_open_work_cannot_be_approved(run):
    with pytest.raises(StoreError, match="brief is not accepted"):
        run.store.approve("concept", "")


def test_a_held_return_shows_every_problem_and_the_earliest_owner_goes_first(run):
    def both(measured):
        dark(measured)
        hidden(measured)

    run.executors["blender"].wrong[("render", 1)] = both
    asked = to_the_look_stage(run)
    assert asked["target"] == "layout" and "too dark" in asked["other_problems"][0]["reason"]
    with pytest.raises(StoreError, match="leave --to out"):
        resume(run, {"approve": False, "note": "move it", "target": "layout"})
    resume(run, NO)
    assert len(run.store.log()[-1]["in_spite_of"]) == 2


def test_a_returned_node_gets_its_last_version(run):
    start(run)
    resume(run, YES)
    tries = [request for request in run.executors["model"].requests if request.node == "layout"]
    assert tries[0].previous is None and tries[1].previous["placements"]


def test_the_judge_is_asked_only_about_work_that_passes_the_gates(run):
    asked = []

    def judge(node, payload, inputs):
        asked.append((node, run.store.rows()[node].revision))
        return [Problem("form", "says nothing")] if asked == [("brief", 1)] else []

    run.checks = (gates.check, judge)
    start(run)
    resume(run, YES)
    assert asked == [("brief", 1), ("brief", 2), ("elements", 1), ("layout", 2), ("graybox", 1)]


def test_a_changed_workflow_file_cannot_take_over_a_run(run, tmp_path):
    from dataclasses import replace
    with pytest.raises(StoreError, match="changed"):
        Store(run.store.run_dir, replace(run.seed, digest="other"))


def test_a_folder_with_a_run_is_not_started_again(run):
    with pytest.raises(StoreError, match="already"):
        Store(run.store.run_dir, run.seed, create=True)


def test_the_next_step_is_read_from_the_state_alone(run):
    rows, approved = run.store.rows(), run.store.approved()
    assert next_step(run.seed, rows, approved).name == "brief"
    assert next_step(run.seed, rows, approved, held=True).kind == "hold"
