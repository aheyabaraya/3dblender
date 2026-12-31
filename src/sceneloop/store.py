"""The state of one run, in SQLite. This is the truth: a LangGraph checkpoint only says where the graph stood.

A node row is ``pending`` -> ``filled`` -> ``accepted``. Reopening a row raises its revision, and every revision
has its own folder, so earlier work is never overwritten.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from sceneloop.seed import Seed

_TABLES = """
create table if not exists run (id integer primary key check (id = 1), digest text not null, state text not null);
create table if not exists nodes (id text primary key, state text not null, revision integer not null,
  returns integer not null, feedback text);
create table if not exists stages (id text primary key, approved integer not null, note text);
create table if not exists hold (id integer primary key check (id = 1), body text not null);
create table if not exists log (seq integer primary key autoincrement, at real not null, kind text not null,
  node text, revision integer, body text not null);
"""


class StoreError(Exception):
    """The run folder and the request do not fit together."""


@dataclass(frozen=True)
class Row:
    id: str
    state: str
    revision: int
    returns: int
    feedback: dict | None


class Store:
    def __init__(self, run_dir: Path, seed: Seed, *, create: bool = False) -> None:
        self.run_dir = Path(run_dir).resolve()
        self.seed = seed
        path = self.run_dir / "run.sqlite"
        if create and path.exists():
            raise StoreError(f"{run_dir} already holds a run; resume it or choose another folder")
        if not create and not path.is_file():
            raise StoreError(f"{run_dir} holds no run")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.executescript(_TABLES)
        if create:
            with self._all_or_nothing():
                self.db.execute("insert into run values (1, ?, 'running')", (seed.digest,))
                self.db.executemany("insert into nodes values (?, 'pending', 1, 0, null)",
                                    [(node.id,) for node in seed.nodes])
                self.db.executemany("insert into stages values (?, 0, null)", [(name,) for name in seed.stages])
        elif self.db.execute("select digest from run").fetchone()[0] != seed.digest:
            self.close()
            raise StoreError("the workflow file changed after this run began")

    def close(self) -> None:
        self.db.close()

    # --- read
    def rows(self) -> dict[str, Row]:
        found = {row[0]: Row(*row[:4], json.loads(row[4]) if row[4] else None)
                 for row in self.db.execute("select id, state, revision, returns, feedback from nodes")}
        return {node.id: found[node.id] for node in self.seed.nodes}

    def approved(self) -> dict[str, bool]:
        found = dict(self.db.execute("select id, approved from stages").fetchall())
        return {name: bool(found[name]) for name in self.seed.stages}

    def hold(self) -> dict | None:
        row = self.db.execute("select body from hold").fetchone()
        return json.loads(row[0]) if row else None

    def state(self) -> str:
        return self.db.execute("select state from run").fetchone()[0]

    def log(self) -> list[dict]:
        return [{"at": at, "kind": kind, "node": node, "revision": revision, **json.loads(body)}
                for at, kind, node, revision, body in
                self.db.execute("select at, kind, node, revision, body from log order by seq")]

    def folder(self, node_id: str, revision: int | None = None) -> Path:
        number = self.rows()[node_id].revision if revision is None else revision
        return self.run_dir / "nodes" / node_id / f"r{number:03d}"

    def payload(self, node_id: str) -> dict:
        return json.loads((self.folder(node_id) / "payload.json").read_text(encoding="utf-8"))

    def previous(self, node_id: str) -> dict | None:
        """The newest version before this one. A revision that was reopened before it was made has no folder."""
        for number in range(self.rows()[node_id].revision - 1, 0, -1):
            path = self.folder(node_id, number) / "payload.json"
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        return None

    # --- change
    def filled(self, node_id: str, wall_s: float) -> None:
        with self._all_or_nothing():
            self._set(node_id, "filled")
            self._note("fill", node_id, wall_s=round(wall_s, 2))

    def accept(self, node_id: str, *, by: str = "checks", **why: object) -> None:
        with self._all_or_nothing():
            self._set(node_id, "accepted")
            self.db.execute("delete from hold")
            self._note("accept", node_id, by=by, **why)

    def send_back(self, found_at: str, target: str, problems: list[dict], *, by: str = "checks") -> None:
        """Reopen ``target`` and what was built on it. Work beside it stays accepted."""
        with self._all_or_nothing():
            self._note("return", found_at, to=target, problems=problems, by=by)
            rows = self.rows()
            for name in (target, *self.seed.after(target)):
                if name != target and rows[name].state == "pending":
                    continue
                self.db.execute("update nodes set state='pending', revision=revision+1, feedback=null where id=?", (name,))
                self.db.execute("update stages set approved=0 where id=?", (self.seed.node(name).stage,))
            feedback = json.dumps({"found_at": found_at, "problems": problems}, ensure_ascii=False)
            self.db.execute("update nodes set returns=returns+1, feedback=? where id=?", (feedback, target))
            self.db.execute("delete from hold")

    def ask(self, body: dict) -> None:
        """Keep a return that a person has to decide on."""
        with self._all_or_nothing():
            self.db.execute("insert or replace into hold values (1, ?)", (json.dumps(body, ensure_ascii=False),))
            self._note("hold", body["found_at"], **{k: v for k, v in body.items() if k != "found_at"})

    def allow_more(self, node_id: str) -> None:
        self.db.execute("update nodes set returns=0 where id=?", (node_id,))

    def approve(self, stage: str, note: str) -> None:
        rows = self.rows()
        if unfinished := [node.id for node in self.seed.in_stage(stage) if rows[node.id].state != "accepted"]:
            raise StoreError(f"{stage} cannot be approved: {unfinished[0]} is not accepted")
        with self._all_or_nothing():
            self.db.execute("update stages set approved=1, note=? where id=?", (note, stage))
            self._note("approve", None, stage=stage, note=note)

    def finish(self, state: str) -> None:
        self.db.execute("update run set state=?", (state,))

    def _set(self, node_id: str, state: str) -> None:
        self.db.execute("update nodes set state=? where id=?", (state, node_id))

    def _note(self, kind: str, node: str | None, **body: object) -> None:
        revision = self.rows()[node].revision if node else None
        self.db.execute("insert into log (at, kind, node, revision, body) values (?, ?, ?, ?, ?)",
                        (time.time(), kind, node, revision, json.dumps(body, ensure_ascii=False)))

    def _all_or_nothing(self) -> _Transaction:
        return _Transaction(self.db)


class _Transaction:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def __enter__(self) -> None:
        self.db.execute("begin immediate")

    def __exit__(self, kind, _error, _trace) -> None:
        self.db.execute("commit" if kind is None else "rollback")
