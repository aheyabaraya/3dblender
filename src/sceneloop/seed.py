"""Read the workflow file. Nothing here names a node, a stage or an order: those come from the file."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KINDS = ("model", "blender")


class SeedError(Exception):
    """The workflow file cannot be used."""


@dataclass(frozen=True)
class Node:
    id: str
    stage: str
    kind: str
    needs: tuple[str, ...]
    returns: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Seed:
    nodes: tuple[Node, ...]
    stages: tuple[str, ...]
    max_returns: int
    digest: str

    def node(self, node_id: str) -> Node:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise SeedError(f"unknown node: {node_id}")

    def in_stage(self, stage: str) -> tuple[Node, ...]:
        return tuple(node for node in self.nodes if node.stage == stage)

    def before(self, node_id: str) -> tuple[str, ...]:
        """Every node this one depends on, in file order."""
        found: set[str] = set()
        todo = list(self.node(node_id).needs)
        while todo:
            name = todo.pop()
            if name not in found:
                found.add(name)
                todo.extend(self.node(name).needs)
        return tuple(node.id for node in self.nodes if node.id in found)

    def after(self, node_id: str) -> tuple[str, ...]:
        """Every node that depends on this one. A change here makes their work out of date."""
        return tuple(node.id for node in self.nodes if node_id in self.before(node.id))

    def owner_of(self, node_id: str, failure: str) -> str:
        """Where a problem found at ``node_id`` goes back to."""
        return self.node(node_id).returns.get(failure, node_id)


def load_seed(path: Path) -> Seed:
    raw = Path(path).read_bytes()
    try:
        data = yaml.safe_load(raw)
        nodes = tuple(
            Node(row["id"], row["stage"], row["kind"], tuple(row["needs"]), dict(row.get("returns") or {}))
            for row in data["nodes"]
        )
        seed = Seed(nodes, tuple(data["stages"]), int(data["max_returns"]), hashlib.sha256(raw).hexdigest())
        entry = data["entry"]
    except (yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise SeedError(f"{path}: {type(exc).__name__}: {exc}") from exc
    _check(seed, entry)
    return seed


def _check(seed: Seed, entry: str) -> None:
    names = [node.id for node in seed.nodes]
    if len(names) != len(set(names)):
        raise SeedError("a node id is used twice")
    if not names or names[0] != entry or seed.nodes[0].needs:
        raise SeedError("the entry must be the first node and need nothing")
    seen: set[str] = set()
    last_stage = 0
    for node in seed.nodes:
        if node.kind not in KINDS:
            raise SeedError(f"{node.id}: unknown kind {node.kind}")
        if node.stage not in seed.stages:
            raise SeedError(f"{node.id}: unknown stage {node.stage}")
        if seed.stages.index(node.stage) < last_stage:
            raise SeedError(f"{node.id}: its stage is over already")
        last_stage = seed.stages.index(node.stage)
        if missing := [name for name in node.needs if name not in seen]:  # also rules out a circle
            raise SeedError(f"{node.id}: needs {missing[0]}, which does not come before it")
        if node.id != entry and not node.needs:
            raise SeedError(f"{node.id}: nothing leads to it")
        seen.add(node.id)
    for node in seed.nodes:
        for failure, target in node.returns.items():
            if target not in seed.before(node.id):
                raise SeedError(f"{node.id}: {failure} goes to {target}, which is not before it")
    if empty := [stage for stage in seed.stages if not seed.in_stage(stage)]:
        raise SeedError(f"stage {empty[0]} has no node")
