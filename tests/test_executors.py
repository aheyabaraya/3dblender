import json
import sys
import time

import pytest

from sceneloop.blender import Blender, BlenderError
from sceneloop.executors import CommandExecutor, CommandJudge, FillError, FillRequest

ECHO = "import sys, json; print('```json'); print(json.dumps({'got': sys.stdin.read()})); print('```')"


def request(folder, feedback=None):
    return FillRequest("light", 2, {"brief": {"title": "a room"}}, feedback, {"sky": 0.123}, folder)


def test_a_model_gets_its_task_the_accepted_work_and_the_reason_of_the_return(tmp_path):
    (tmp_path / "light.md").write_text("# Light task", encoding="utf-8")
    maker = CommandExecutor([sys.executable, "-c", ECHO], tmp_path, "a quiet room")
    got = maker.fill(request(tmp_path, {"problems": [{"reason": "too dark"}]}))["got"]
    assert all(text in got for text in ("# Light task", "a quiet room", "a room", "too dark", "0.123"))
    assert (tmp_path / "prompt.md").read_text(encoding="utf-8") == got


@pytest.mark.parametrize("code", ["print('no idea')", "raise SystemExit(3)", "import time; time.sleep(9)"])
def test_a_model_that_fails_is_an_error_and_not_an_answer(tmp_path, code):
    (tmp_path / "light.md").write_text("task", encoding="utf-8")
    with pytest.raises(FillError):
        CommandExecutor([sys.executable, "-c", code], tmp_path, timeout_s=2).fill(request(tmp_path))


def test_a_judge_returns_problems_and_skips_nodes_without_rules(tmp_path):
    (tmp_path / "layout.judge.md").write_text("rules", encoding="utf-8")
    said = json.dumps({"problems": [{"failure": "form", "reason": "no way in"}]})
    judge = CommandJudge([sys.executable, "-c", f"print({said!r})"], tmp_path)
    assert judge("layout", {}, {})[0].reason == "no way in"
    assert judge("light", {}, {}) == []


def test_a_missing_blender_is_named(monkeypatch, tmp_path):
    monkeypatch.setenv("BLENDER_EXECUTABLE", str(tmp_path / "nothing"))
    with pytest.raises(BlenderError, match="runtime_not_found"):
        Blender().build(tmp_path)


def test_a_blender_that_hangs_is_stopped(monkeypatch, tmp_path):
    late = tmp_path / "late"
    code = f"import time, pathlib; time.sleep(2); pathlib.Path({str(late)!r}).touch()"
    monkeypatch.setattr(Blender, "command", lambda self, *args: [sys.executable, "-c", code])
    with pytest.raises(BlenderError, match="timeout"):
        Blender(timeout_s=0.3).build(tmp_path)
    time.sleep(2.2)
    assert not late.exists()
