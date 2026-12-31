"""What runs next. A pure function of the stored state, so a restart gives the same answer as before."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sceneloop.seed import Seed
from sceneloop.store import Row


@dataclass(frozen=True)
class Step:
    kind: str   # "fill" | "judge" | "stage" | "hold" | "end"
    name: str   # a node, a stage, or for "end" the state the run ends in


def next_step(seed: Seed, rows: Mapping[str, Row], approved: Mapping[str, bool], *,
              held: bool = False, state: str = "running") -> Step:
    """The one next step. First match wins: an open question, then a node, then a stage, then the end."""
    if state != "running":
        return Step("end", state)
    if held:
        return Step("hold", "hold")
    for node in seed.nodes:
        row = rows[node.id]
        if row.state == "filled":
            return Step("judge", node.id)
        if row.state == "pending" and _may_start(seed, rows, approved, node.id):
            return Step("fill", node.id)
    for stage in seed.stages:
        if not approved[stage] and all(rows[node.id].state == "accepted" for node in seed.in_stage(stage)):
            return Step("stage", stage)
    if all(approved.values()):
        return Step("end", "completed")
    return Step("end", "blocked")


def _may_start(seed: Seed, rows: Mapping[str, Row], approved: Mapping[str, bool], node_id: str) -> bool:
    """Everything it needs is accepted, and a person has approved every earlier stage."""
    node = seed.node(node_id)
    earlier = seed.stages[: seed.stages.index(node.stage)]
    return all(rows[name].state == "accepted" for name in node.needs) and all(approved[name] for name in earlier)
