import copy
import json

import pytest
from conftest import ANSWERS

from sceneloop.gates import check


def answer(name):
    return json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))


GOOD = {"brief": answer("brief.1"), "elements": answer("elements.1"), "layout": answer("layout.3"),
        "materials": answer("materials.1"), "light": answer("light.2")}


@pytest.mark.parametrize("node", GOOD)
def test_the_last_answers_pass(node):
    assert check(node, GOOD[node], GOOD) == []


def change(node, *path, to):
    payload = copy.deepcopy(GOOD[node])
    place = payload
    for key in path[:-1]:
        place = place[key]
    place[path[-1]] = to
    return payload


@pytest.mark.parametrize(("node", "path", "to", "says"), [
    ("brief", ("must_have",), [], "must_have"),
    ("brief", ("room", "width"), 0, "no volume"),
    ("elements", ("elements", 1, "role"), "main", "exactly one"),
    ("elements", ("elements", 1, "kind"), "sofa", "no shape"),
    ("elements", ("elements", 0, "size"), [6, 0.2, 5], "5 m high"),
    ("layout", ("placements", 0, "at"), [3, 0, 0], "outside the room"),
    ("layout", ("placements", 6, "at"), [0.3, -0.4, 0], "stand in each other"),
    ("layout", ("placements", 0, "element"), "trees", "5 planned, 4 placed"),
    ("layout", ("cameras",), [], "no camera"),
    ("materials", ("materials", "ribs", "color"), "#e9e3d6", "disappears"),
    ("materials", ("materials", "ribs", "color"), "brown", "not a colour"),
    ("materials", ("materials",), {}, "no material for"),
    ("materials", ("materials", "ribs", "roughness"), 2, "from 0 to 1"),
    ("layout", ("cameras", 0), {"id": "a", "at": [0, 0, 1], "look_at": [0, 1, 1]}, "another form"),
    ("layout", ("cameras", 0, "id"), "../../../x", "only a-z"),
    ("layout", ("cameras", 0, "id"), "seat", "same id"),
    ("light", ("sun", "elevation"), "38", "not a number"),
    ("light", ("sky",), float("nan"), "not a number"),
    ("light", ("sky",), -1, "below zero"),
    ("light", ("sun",), None, "another form"),
])
def test_a_fault_is_found_and_named(node, path, to, says):
    assert any(says in problem.reason for problem in check(node, change(node, *path, to=to), GOOD))


@pytest.mark.parametrize(("seen", "brightness", "clipped", "failure"), [
    (0.0, 0.5, 0.0, "placement"), (1.0, 0.9, 0.0, "light"), (1.0, 0.1, 0.0, "light"), (1.0, 0.5, 0.5, "light")])
def test_each_measured_fault_goes_to_its_class(seen, brightness, clipped, failure):
    names = [item["id"] for item in GOOD["elements"]["elements"]]
    good = {"seen": {"cam": dict.fromkeys(names, 1.0)}, "images": {"cam": {"brightness": 0.5, "clipped": 0.0}}}
    assert check("render", good, GOOD) == []
    bad = {"seen": {"cam": dict.fromkeys(names, seen)}, "images": {"cam": {"brightness": brightness, "clipped": clipped}}}
    assert {problem.failure for problem in check("render", bad, GOOD)} == {failure}
