"""Compile the workflow file into one LangGraph graph and drive it.

- Every node is two graph nodes: one fills, one judges. The one that makes is never the one that accepts.
- ``frontier`` asks the store what runs next. Each step may also go straight to a node that the workflow file
  names as its successor; anything else passes through ``frontier``. So the drawn graph is the real graph.
- A stage and a held return stop with ``interrupt``. The process can end there and resume days later.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from sceneloop.executors import Executor, FillRequest
from sceneloop.frontier import Step, next_step
from sceneloop.gates import Problem
from sceneloop.seed import Seed
from sceneloop.store import Store, StoreError

FRONTIER, HOLD, JUDGE, STAGE = "frontier", "hold", "_judgment", "stage_"

Check = Callable[[str, dict, Mapping[str, dict]], list[Problem]]


class State(TypedDict, total=False):
    last: str


@dataclass
class Context:
    seed: Seed
    store: Store
    executors: Mapping[str, Executor]     # by the node's kind
    checks: tuple[Check, ...]             # code gates first, then any judge
    say: Callable[[str], None] = print


def start(ctx: Context) -> dict:
    return _drive(ctx, {"last": START})


def resume(ctx: Context, answer: dict | None = None) -> dict:
    """Go on after a stop or a crash. ``answer`` is a person's reply to the open question."""
    return _drive(ctx, None, answer)


def build(seed: Seed, ctx: Context | None = None) -> StateGraph:
    """The graph. Without ``ctx`` it can be drawn but not run."""
    graph = StateGraph(State)
    graph.add_node(FRONTIER, lambda state: {"last": FRONTIER})
    graph.add_node(HOLD, lambda state: _hold(ctx))
    steps = [HOLD]
    for node in seed.nodes:
        graph.add_node(node.id, lambda state, name=node.id: _fill(ctx, name))
        graph.add_node(node.id + JUDGE, lambda state, name=node.id: _judge(ctx, name))
        steps += [node.id, node.id + JUDGE]
    for stage in seed.stages:
        graph.add_node(STAGE + stage, lambda state, name=stage: _stage(ctx, name))
        steps.append(STAGE + stage)
    graph.add_edge(START, FRONTIER)
    graph.add_conditional_edges(FRONTIER, lambda state: _route(ctx, None), {name: name for name in (*steps, END)})
    for name, targets in successors(seed).items():
        allowed = (*targets, FRONTIER)
        graph.add_conditional_edges(name, lambda state, allowed=allowed: _route(ctx, allowed),
                                    {target: target for target in allowed})
    graph.add_edge(HOLD, FRONTIER)
    return graph


def successors(seed: Seed) -> dict[str, list[str]]:
    """The edges that the workflow file declares: forward, back to an owner, and to the end of a stage."""
    found: dict[str, list[str]] = {}
    for node in seed.nodes:
        forward = [other.id for other in seed.nodes if node.id in other.needs and other.stage == node.stage]
        back = [node.id, *node.returns.values()]
        found[node.id] = [node.id + JUDGE]
        found[node.id + JUDGE] = list(dict.fromkeys([*forward, *back, STAGE + node.stage]))
    for index, stage in enumerate(seed.stages):
        later = seed.stages[index + 1: index + 2]
        found[STAGE + stage] = [node.id for name in later for node in seed.in_stage(name)
                                if all(seed.node(need).stage != name for need in node.needs)]
    return found


def _next(ctx: Context) -> Step:
    store = ctx.store
    return next_step(ctx.seed, store.rows(), store.approved(), held=store.hold() is not None, state=store.state())


def _route(ctx: Context, allowed: tuple[str, ...] | None) -> str:
    step = _next(ctx)
    name = {"fill": step.name, "judge": step.name + JUDGE, "stage": STAGE + step.name,
            "hold": HOLD, "end": END}[step.kind]
    return name if allowed is None or name in allowed else FRONTIER


def _drive(ctx: Context, first: State | None, answer: dict | None = None) -> dict:
    store = ctx.store
    config = {"configurable": {"thread_id": "run"}, "recursion_limit": 1000}
    with SqliteSaver.from_conn_string(str(store.run_dir / "checkpoints.sqlite")) as saver:
        app = build(ctx.seed, ctx).compile(checkpointer=saver)
        waiting = app.get_state(config).interrupts
        # A crash between the store and the checkpoint leaves a question that was answered already. The store decides.
        open_now = bool(waiting) and _still_asked(_next(ctx), waiting[-1].value)
        if first is None and open_now:
            if answer is None:
                return {"state": "waiting", **waiting[-1].value}
            _check_answer(ctx, waiting[-1].value, answer)
            first = Command(resume=answer)
        elif answer is not None:
            raise StoreError("the run asks nothing now")
        else:
            first = first or {"last": START}  # after a crash: the store knows what is done, so begin at the frontier
        app.invoke(first, config, durability="sync")
        waiting = app.get_state(config).interrupts
        if waiting:
            return {"state": "waiting", **waiting[-1].value}
    state = _next(ctx).name
    store.finish(state)
    return {"state": state}


def _still_asked(step: Step, asked: dict) -> bool:
    return step.kind == "hold" if asked["question"] == "return" else step == Step("stage", asked["stage"])


# --- the steps

def _fill(ctx: Context, name: str) -> State:
    store, row = ctx.store, ctx.store.rows()[name]
    folder = store.folder(name)
    begun = time.perf_counter()
    if not folder.is_dir():  # it is there when a crash came between the rename and the store
        ctx.say(f"  make    {name} r{row.revision}")
        draft = folder.with_name(folder.name + ".draft")
        shutil.rmtree(draft, ignore_errors=True)
        draft.mkdir(parents=True)
        inputs = {other: store.payload(other) for other in ctx.seed.before(name)}
        payload = ctx.executors[ctx.seed.node(name).kind].fill(
            FillRequest(name, row.revision, inputs, row.feedback, store.previous(name), draft))
        text = json.dumps(payload, ensure_ascii=False, indent=1)
        (draft / "payload.json").write_text(text, encoding="utf-8")
        draft.rename(folder)
    store.filled(name, time.perf_counter() - begun)
    return {"last": name}


def _judge(ctx: Context, name: str) -> State:
    seed, store = ctx.seed, ctx.store
    inputs = {other: store.payload(other) for other in seed.before(name)}
    payload = store.payload(name)
    problems: list[Problem] = []
    for check in ctx.checks:  # a judge is not asked about work that a code gate refuses
        if problems := check(name, payload, inputs):
            break
    if not problems:
        ctx.say(f"  accept  {name}")
        store.accept(name)
        return {"last": name + JUDGE}
    # Several owners: the earliest goes first, because the others stand on it.
    order = [node.id for node in seed.nodes]
    target = min((seed.owner_of(name, item.failure) for item in problems), key=order.index)
    mine = [item.record() for item in problems if seed.owner_of(name, item.failure) == target]
    why = None
    if seed.node(target).stage != seed.node(name).stage and store.approved()[seed.node(target).stage]:
        why = "past_approval"
    elif store.rows()[target].returns >= seed.max_returns:
        why = "too_many_returns"
    if why:
        store.ask({"found_at": name, "target": target, "why": why, "problems": mine,
                   "other_problems": [item.record() for item in problems if seed.owner_of(name, item.failure) != target]})
    else:
        ctx.say(f"  return  {name} -> {target}: {mine[0]['reason']}")
        store.send_back(name, target, mine)
    return {"last": name + JUDGE}


def _stage(ctx: Context, stage: str) -> State:
    nodes = [node.id for node in ctx.seed.in_stage(stage)]
    answer = interrupt({"question": "stage", "stage": stage,
                        "look_at": {name: str(ctx.store.folder(name)) for name in nodes}})
    if answer["approve"]:
        ctx.store.approve(stage, answer.get("note", ""))
    else:
        ctx.store.send_back(nodes[-1], answer["target"], [{"failure": "person", "reason": answer["note"]}], by="person")
    return {"last": STAGE + stage}


def _hold(ctx: Context) -> State:
    held = ctx.store.hold()
    answer = interrupt({"question": "return", **held,
                        "approve_means": f"send it back to {held['target']}",
                        "reject_means": f"take {held['found_at']} as it is, with every problem listed here"})
    if answer["approve"]:
        if held["why"] == "too_many_returns":
            ctx.store.allow_more(held["target"])
        ctx.store.send_back(held["found_at"], held["target"], held["problems"], by="person")
    else:
        ctx.store.accept(held["found_at"], by="person", note=answer.get("note", ""),
                         in_spite_of=held["problems"] + held["other_problems"])
    return {"last": HOLD}


def _check_answer(ctx: Context, asked: dict, answer: dict) -> None:
    """Refuse an answer before the graph takes it in, so that the question stays open."""
    if asked["question"] == "return":
        if answer.get("target"):
            raise StoreError("this return goes to a fixed node; leave --to out. " +
                             f"--approve: {asked['approve_means']}. --reject: {asked['reject_means']}")
        return
    if answer["approve"]:
        return
    if not answer.get("note"):
        raise StoreError("say what should change (--note)")
    allowed = [node.id for node in ctx.seed.in_stage(asked["stage"]) if node.kind == "model"]
    if answer.get("target") not in allowed:
        raise StoreError(f"say which node should change it (--to): {', '.join(allowed)}")
