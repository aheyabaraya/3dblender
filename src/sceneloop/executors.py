"""Who fills a node. The graph does not know whether that is a file, a model or Blender."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sceneloop.blender import Blender
from sceneloop.gates import Problem
from sceneloop.scene import plan_scene


class FillError(Exception):
    """The node could not be filled. The run stays where it is and can be resumed."""


@dataclass(frozen=True)
class FillRequest:
    node: str
    revision: int
    inputs: dict[str, dict]      # the accepted payload of every node before this one
    feedback: dict | None        # why the last revision came back
    previous: dict | None        # that revision
    folder: Path                 # the only place to write


class Executor(Protocol):
    def fill(self, request: FillRequest) -> dict: ...


class ScriptedExecutor:
    """Answers from files, for a demo and for tests: ``<node>.1.json``, then ``<node>.2.json`` after a return.

    When no newer file exists the last one is used again.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def fill(self, request: FillRequest) -> dict:
        for number in range(request.revision, 0, -1):
            path = self.folder / f"{request.node}.{number}.json"
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        raise FillError(f"no answer for {request.node} in {self.folder}")


class CommandExecutor:
    """A model behind a command line. The prompt goes in on stdin, one JSON object comes back on stdout."""

    def __init__(self, argv: list[str], node_texts: Path, brief: str = "", timeout_s: float = 600) -> None:
        self.argv, self.node_texts, self.brief, self.timeout_s = argv, Path(node_texts), brief, timeout_s

    def fill(self, request: FillRequest) -> dict:
        prompt = "\n\n".join(part for part in (
            (self.node_texts / f"{request.node}.md").read_text(encoding="utf-8"),
            f"# What the client asked\n{self.brief}" if self.brief else "",
            f"# Accepted so far\n{json.dumps(request.inputs, ensure_ascii=False, indent=1)}",
            f"# Your last version came back\n{json.dumps(request.feedback, ensure_ascii=False, indent=1)}"
            if request.feedback else "",
            f"# That version\n{json.dumps(request.previous, ensure_ascii=False, indent=1)}"
            if request.feedback and request.previous else "",
            "Answer with one JSON object and nothing else.",
        ) if part)
        (request.folder / "prompt.md").write_text(prompt, encoding="utf-8")
        return ask(self.argv, prompt, self.timeout_s)


class CommandJudge:
    """A second, fresh model process. It sees the work and the rule text, never the maker's prompt or reasons."""

    def __init__(self, argv: list[str], node_texts: Path, timeout_s: float = 600) -> None:
        self.argv, self.node_texts, self.timeout_s = argv, Path(node_texts), timeout_s

    def __call__(self, node: str, payload: dict, inputs: dict[str, dict]) -> list[Problem]:
        rules = self.node_texts / f"{node}.judge.md"
        if not rules.is_file():
            return []
        prompt = (f"{rules.read_text(encoding='utf-8')}\n\n# Before it\n{json.dumps(inputs, ensure_ascii=False)}"
                  f"\n\n# The work\n{json.dumps(payload, ensure_ascii=False)}\n\n"
                  'Answer with one JSON object: {"problems": [{"failure": "...", "reason": "..."}]}. '
                  "An empty list accepts the work.")
        answer = ask(self.argv, prompt, self.timeout_s)
        try:
            return [Problem(str(item["failure"]), str(item["reason"])) for item in answer["problems"]]
        except (KeyError, TypeError) as exc:
            raise FillError(f"the judge of {node} answered in another form") from exc


class BlenderExecutor:
    """Turns the accepted payloads into a plan, has Blender build it, and hands back what was measured."""

    def __init__(self, blender: Blender, *, samples: int = 64, width: int = 960) -> None:
        self.blender, self.samples, self.width = blender, samples, width

    def fill(self, request: FillRequest) -> dict:
        clay = "materials" not in request.inputs
        plan = plan_scene(request.inputs, clay=clay, samples=16 if clay else self.samples, width=self.width)
        (request.folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        return self.blender.build(request.folder)


def ask(argv: list[str], prompt: str, timeout_s: float) -> dict:
    try:
        done = subprocess.run(argv, input=prompt, capture_output=True, text=True, encoding="utf-8",
                              timeout=timeout_s, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FillError(f"{argv[0]}: {exc}") from exc
    if done.returncode:
        raise FillError(f"{argv[0]} ended with {done.returncode}: {done.stderr.strip()[-300:]}")
    text = done.stdout
    try:  # models like to wrap JSON in a code fence
        answer = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError as exc:
        raise FillError(f"{argv[0]} answered without a JSON object") from exc
    return answer
