from pathlib import Path

import pytest

from sceneloop.seed import load_seed

ROOT = Path(__file__).resolve().parents[1]
ANSWERS = ROOT / "examples" / "reading-pavilion" / "answers"


@pytest.fixture
def seed():
    return load_seed(ROOT / "graph" / "graph.yaml")
