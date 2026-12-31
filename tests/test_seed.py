import pytest
from conftest import ROOT

from sceneloop.runner import FRONTIER, HOLD, build
from sceneloop.seed import SeedError, load_seed

GOOD = (ROOT / "graph" / "graph.yaml").read_text(encoding="utf-8")


def test_what_depends_on_what(seed):
    assert seed.before("graybox") == ("brief", "elements", "layout")
    assert seed.after("layout") == ("graybox", "materials", "light", "render")
    assert seed.after("light") == ("render",)
    assert seed.owner_of("render", "light") == "light"
    assert seed.owner_of("render", "something else") == "render"


@pytest.mark.parametrize(("old", "new", "says"), [
    ("needs: [layout]", "needs: [render]", "does not come before"),
    ("needs: [layout]", "needs: [nobody]", "does not come before"),
    ("placement: layout}}", "placement: light}}", "not before it"),
    ("id: elements,", "id: brief,", "used twice"),
    ("stage: layout,  kind: blender", "stage: concept, kind: blender", "stage is over"),
    ("stages: [concept, layout, look]", "stages: [concept, layout, look, film]", "has no node"),
    ("kind: blender, needs: [layout]", "kind: magic, needs: [layout]", "unknown kind"),
])
def test_a_broken_workflow_file_is_refused(tmp_path, old, new, says):
    assert old in GOOD
    path = tmp_path / "graph.yaml"
    path.write_text(GOOD.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(SeedError, match=says):
        load_seed(path)


def test_the_compiled_graph_is_the_workflow_file(seed):
    """The edges are written out here, so that a fault in the builder cannot hide in the expectation."""
    drawn = build(seed).compile().get_graph()
    runner = {FRONTIER, HOLD, "__start__", "__end__"}
    edges = {(edge.source, edge.target) for edge in drawn.edges if not runner & {edge.source, edge.target}}
    names = ("brief", "elements", "layout", "graybox", "materials", "light", "render")
    forward = {("brief", "elements"), ("layout", "graybox"), ("materials", "render"), ("light", "render")}
    back = {("layout", "elements"), ("graybox", "layout"), ("render", "light"), ("render", "layout")}
    ends = {"brief": "concept", "elements": "concept", "layout": "layout", "graybox": "layout",
            "materials": "look", "light": "look", "render": "look"}
    assert edges == (
        {(name, f"{name}_judgment") for name in names}
        | {(f"{name}_judgment", name) for name in names}
        | {(f"{source}_judgment", target) for source, target in forward | back}
        | {(f"{name}_judgment", f"stage_{stage}") for name, stage in ends.items()}
        | {("stage_concept", "layout"), ("stage_layout", "materials"), ("stage_layout", "light")})
