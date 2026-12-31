"""``sceneloop start | resume | status | draw``"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

from sceneloop import gates
from sceneloop.blender import Blender, BlenderError
from sceneloop.executors import BlenderExecutor, CommandExecutor, CommandJudge, FillError, ScriptedExecutor
from sceneloop.runner import Context, build, resume, start
from sceneloop.seed import SeedError, load_seed
from sceneloop.store import Store, StoreError

SETTINGS = "settings.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sceneloop", description=__doc__)
    parser.add_argument("--graph", type=Path, default=Path("graph/graph.yaml"))
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("start", help="begin a run and go on until a person is needed")
    first.add_argument("run", type=Path)
    who = first.add_mutually_exclusive_group(required=True)
    who.add_argument("--answers", type=Path, help="folder of prepared answers: no model is called")
    who.add_argument("--model-command", help='a command that reads a prompt on stdin, such as "claude -p"')
    first.add_argument("--brief", type=Path, help="what the client asked, as text (with --model-command)")
    first.add_argument("--samples", type=int, default=64)
    first.add_argument("--width", type=int, default=960)
    again = commands.add_parser("resume", help="answer the open question, or go on after a crash")
    again.add_argument("run", type=Path)
    reply = again.add_mutually_exclusive_group()
    reply.add_argument("--approve", action="store_true")
    reply.add_argument("--reject", action="store_true")
    again.add_argument("--note", default="")
    again.add_argument("--to", help="at a stage: the node that should change its work")
    commands.add_parser("status", help="where the run stands and how it got there").add_argument("run", type=Path)
    commands.add_parser("draw", help="the compiled graph as Mermaid text")
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except (SeedError, StoreError, FillError, BlenderError, OSError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace) -> int:
    seed = load_seed(args.graph)
    if unchecked := [node.id for node in seed.nodes if node.id not in gates.GATES]:
        raise SeedError(f"{unchecked[0]} has no gate in gates.py, so nothing would check it")
    if args.command == "draw":
        print(build(seed).compile().get_graph().draw_mermaid())
        return 0
    settings = _settings(args) if args.command == "start" else None  # a typo here must not leave a run behind
    store = Store(args.run, seed, create=args.command == "start")
    try:
        if args.command == "status":
            _status(store)
            return 0
        path = store.run_dir / SETTINGS
        if args.command == "start":
            path.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
            result = start(_context(store, settings, args.graph))
        else:
            answer = None
            if args.approve or args.reject:
                answer = {"approve": args.approve, "note": args.note, "target": args.to}
            settings = json.loads(path.read_text(encoding="utf-8"))
            result = resume(_context(store, settings, args.graph), answer)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if result["state"] in ("waiting", "completed") else 1
    finally:
        store.close()


def _settings(args: argparse.Namespace) -> dict:
    if args.answers and not args.answers.is_dir():
        raise StoreError(f"{args.answers} is not a folder")
    try:
        command = shlex.split(args.model_command) if args.model_command else None
    except ValueError as exc:
        raise StoreError(f"--model-command: {exc}") from exc
    return {"answers": str(args.answers.resolve()) if args.answers else None, "model_command": command,
            "brief": args.brief.read_text(encoding="utf-8") if args.brief else "",
            "samples": args.samples, "width": args.width}


def _context(store: Store, settings: dict, graph: Path) -> Context:
    texts = graph.resolve().parent / "nodes"
    checks = [gates.check]
    if settings["answers"]:
        model = ScriptedExecutor(Path(settings["answers"]))
    else:
        model = CommandExecutor(settings["model_command"], texts, settings["brief"])
        checks.append(CommandJudge(settings["model_command"], texts))
    blender = BlenderExecutor(Blender(), samples=settings["samples"], width=settings["width"])
    return Context(store.seed, store, {"model": model, "blender": blender}, tuple(checks))


def _status(store: Store) -> None:
    approved = store.approved()
    for stage in store.seed.stages:
        print(f"{stage} ({'approved' if approved[stage] else 'open'})")
        for node in store.seed.in_stage(stage):
            row = store.rows()[node.id]
            print(f"  {node.id:<10} {row.state:<9} r{row.revision}")
    print("\nhistory")
    for item in store.log():
        where = f"{item['node']} r{item['revision']}" if item["node"] else item["stage"]
        more = f" -> {item['to']}: {item['problems'][0]['reason']}" if item["kind"] == "return" else ""
        print(f"  {item['kind']:<8} {where}{more}")


if __name__ == "__main__":
    raise SystemExit(main())
