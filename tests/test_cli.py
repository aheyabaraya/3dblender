import json
import sys
from pathlib import Path

import pytest
from conftest import ROOT

from sceneloop.cli import main

MODEL = """
import json, pathlib, sys
prompt = sys.stdin.read()
name = "judge" if prompt.startswith("# Judge") else prompt.split()[1].lower()
with open("calls.txt", "a", encoding="utf-8") as out:
    out.write(json.dumps([name, "a quiet room" in prompt]) + "\\n")
if name == "judge":
    print('{"problems": []}')
else:
    print(pathlib.Path(sys.argv[1], name + ".1.json").read_text(encoding="utf-8"))
"""


def test_a_model_command_fills_and_a_second_call_judges(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("model.py").write_text(MODEL, encoding="utf-8")
    Path("brief.md").write_text("a quiet room", encoding="utf-8")
    answers = ROOT / "examples" / "reading-pavilion" / "answers"
    command = " ".join(f'"{Path(part).as_posix()}"' for part in (sys.executable, "model.py", answers))
    assert main(["--graph", str(ROOT / "graph" / "graph.yaml"), "start", "run",
                 "--model-command", command, "--brief", "brief.md"]) == 0
    calls = [json.loads(line) for line in Path("calls.txt").read_text(encoding="utf-8").splitlines()]
    assert calls == [["brief", True], ["elements", True], ["judge", False]]


@pytest.mark.parametrize("wrong", [["--answers", "nowhere"], ["--model-command", "x '"],
                                   ["--model-command", "x", "--brief", "nowhere"]])
def test_a_typo_at_the_start_leaves_no_run_behind(tmp_path, wrong):
    run = tmp_path / "run"
    assert main(["--graph", str(ROOT / "graph" / "graph.yaml"), "start", str(run), *wrong]) == 1
    assert not run.exists()


def test_a_node_without_a_gate_is_refused(tmp_path, capsys):
    path = tmp_path / "graph.yaml"
    path.write_text((ROOT / "graph" / "graph.yaml").read_text(encoding="utf-8").replace("materials", "surfaces"), encoding="utf-8")
    assert main(["--graph", str(path), "draw"]) == 1
    assert "surfaces has no gate" in capsys.readouterr().err
