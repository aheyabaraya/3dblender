"""One real run, small and quick: Blender builds, measures, and the light is sent back once."""

import importlib.util
import json

import pytest
from conftest import ANSWERS, ROOT

from sceneloop.cli import main

pytestmark = [pytest.mark.blender,
              pytest.mark.skipif(importlib.util.find_spec("bpy") is None, reason="bpy is not installed")]


def test_the_example_from_the_brief_to_the_last_image(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    run = tmp_path / "run"
    assert main(["start", str(run), "--answers", str(ANSWERS), "--width", "192", "--samples", "4"]) == 0
    for _stage in range(3):
        assert main(["resume", str(run), "--approve"]) == 0
    latest = {path.name: max(path.iterdir()) for path in (run / "nodes").iterdir()}
    assert {name: folder.name for name, folder in latest.items()} == {
        "brief": "r001", "elements": "r001", "layout": "r003", "graybox": "r002",
        "materials": "r001", "light": "r002", "render": "r002"}
    first, last = (json.loads((run / "nodes" / "render" / name / "measured.json").read_text()) for name in ("r001", "r002"))
    assert first["images"]["visitor"]["brightness"] < 0.22 < last["images"]["visitor"]["brightness"]
    assert (latest["render"] / "scene.blend").stat().st_size > 10_000
