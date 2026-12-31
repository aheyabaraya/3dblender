from collections import Counter

import pytest

from sceneloop.scene import SHAPES, footprint, plan_scene

SIZES = {"rib": (6.4, 0.16, 3.8), "bench": (2.8, 0.38, 0.45), "table": (3.2, 0.95, 0.74),
         "shelf": (1.7, 0.32, 2.1), "planter": (1.2, 1.2, 2.3), "lantern": (0.6, 0.6, 0.5)}


def volume(points, faces):
    total = 0.0
    for face in faces:
        a = points[face[0]]
        for i in range(1, len(face) - 1):
            b, c = points[face[i]], points[face[i + 1]]
            total += (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2])
                      + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    return total


@pytest.mark.parametrize("kind", SHAPES)
def test_a_shape_is_closed_faces_outward_and_keeps_its_size(kind):
    points, faces = SHAPES[kind](SIZES[kind])
    edges = Counter((face[i], face[(i + 1) % len(face)]) for face in faces for i in range(len(face)))
    assert set(edges.values()) == {1} and all((b, a) in edges for a, b in edges)
    assert volume(points, faces) > 0
    for axis, size in enumerate(SIZES[kind]):
        values = [point[axis] for point in points]
        assert max(values) - min(values) <= size + 1e-6
        assert max(values) - min(values) >= size * 0.85
    assert min(point[2] for point in points) == pytest.approx(0, abs=1e-6)


def test_the_same_shape_comes_out_every_time():
    assert SHAPES["shelf"](SIZES["shelf"]) == SHAPES["shelf"](SIZES["shelf"])


def test_a_turned_element_needs_more_floor():
    assert footprint((2, 1, 1), 90) == pytest.approx((1, 2))
    assert footprint((2, 1, 1), 45)[0] > 2


def test_the_graybox_is_planned_before_anyone_chose_a_material():
    inputs = {
        "brief": {"room": {"width": 5, "depth": 5, "height": 3}},
        "elements": {"elements": [{"id": "b", "kind": "bench", "size": [1, 0.4, 0.4], "count": 1}]},
        "layout": {"placements": [{"id": "b1", "element": "b", "at": [0, 0, 0]}], "cameras": []},
    }
    plan = plan_scene(inputs, clay=True, samples=1, width=320)
    assert {row["name"] for row in plan["objects"]} == {"floor", "wall", "b1"}
    assert plan["resolution"] == [320, 180] and set(plan["materials"]) == {"floor", "wall", "b"}
