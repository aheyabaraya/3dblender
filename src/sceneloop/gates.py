"""Checks in code. They measure; they do not have taste. Taste is left to a judge and to the person at each stage.

A gate names a failure class, not a node. ``graph.yaml`` says who owns that class.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass

from sceneloop.scene import SHAPES, footprint

SEEN_AT_LEAST = 0.25           # of an element's sample points, from its best camera
BRIGHTNESS = (0.22, 0.72)      # mean of the finished image, 0 to 1
CLIPPED_AT_MOST = 0.08         # share of pixels that are pure white
CONTRAST_AT_LEAST = 0.06       # between the main element and the wall, in relative luminance


@dataclass(frozen=True)
class Problem:
    failure: str
    reason: str

    def record(self) -> dict[str, str]:
        return asdict(self)


def check(node: str, payload: dict, inputs: Mapping[str, dict]) -> list[Problem]:
    gate = GATES.get(node)
    if gate is None:
        return []
    try:
        return list(gate(payload, inputs))
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return [Problem("form", f"the payload has another form: {type(exc).__name__}: {exc}")]


def luminance(color: str) -> float:
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError(f"{color} is not a colour like #aabbcc")
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _numbers(*values: object) -> None:
    """Models like to write "38" for 38. Blender would only find out later, when nobody can send it back."""
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise ValueError(f"{value!r} is not a number")


def _point(value) -> None:
    if len(value) != 3:
        raise ValueError(f"{value} is not a point with x, y and z")
    _numbers(*value)


def _brief(payload, _inputs):
    _numbers(*(payload["room"][side] for side in ("width", "depth", "height")))
    if min(payload["room"][side] for side in ("width", "depth", "height")) <= 0:
        yield Problem("form", "the room has no volume")
    if not payload["must_have"]:
        yield Problem("form", "nothing in the brief can be checked later: must_have is empty")


def _elements(payload, inputs):
    rows, room = payload["elements"], inputs["brief"]["room"]
    ids = [item["id"] for item in rows]
    if len(ids) != len(set(ids)):
        yield Problem("form", "an element id is used twice")
    if [item["role"] for item in rows].count("main") != 1:
        yield Problem("form", "exactly one element has the role main")
    for item in rows:
        _point(item["size"])
        if not isinstance(item["count"], int):
            raise TypeError(f"{item['id']}: count is not a whole number")
        if item["id"] in ("floor", "wall"):
            yield Problem("form", f"{item['id']} is the name of a part of the room")
        if item["kind"] not in SHAPES:
            yield Problem("form", f"{item['id']}: no shape is called {item['kind']}")
        if min(item["size"]) <= 0 or item["count"] < 1:
            yield Problem("form", f"{item['id']}: size and count must be above zero")
        if item["size"][2] > room["height"]:
            yield Problem("form", f"{item['id']} is {item['size'][2]} m high in a room of {room['height']} m")
    for kind in inputs["brief"]["must_have"]:
        if kind not in {item["kind"] for item in rows}:
            yield Problem("form", f"the brief asks for a {kind} and the list has none")


def _layout(payload, inputs):
    room = inputs["brief"]["room"]
    elements = {item["id"]: item for item in inputs["elements"]["elements"]}
    placed = Counter(place["element"] for place in payload["placements"])
    for name, item in elements.items():
        if placed[name] != item["count"]:
            yield Problem("form", f"{name}: {item['count']} planned, {placed[name]} placed")
    if not payload["cameras"]:
        yield Problem("form", "there is no camera")
    names = [row["id"] for row in (*payload["placements"], *payload["cameras"])]
    if len(names) != len(set(names)):
        yield Problem("form", "two pieces or cameras have the same id")
    for camera in payload["cameras"]:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", camera["id"]):  # it becomes a file name
            yield Problem("form", f"camera id {camera['id']!r}: only a-z, 0-9 and - are allowed")
        _point(camera["at"])
        _point(camera["look_at"])
        _numbers(camera["lens"])
        if camera["lens"] < 1 or camera["at"] == camera["look_at"]:
            yield Problem("form", f"camera {camera['id']} looks at nothing: check lens, at and look_at")
    boxes = []
    for place in payload["placements"]:
        _point(place["at"])
        _numbers(place.get("turn", 0))
        size = elements[place["element"]]["size"]
        x, y, z = place["at"]
        w, d = footprint(size, place.get("turn", 0))
        if abs(x) + w / 2 > room["width"] / 2 + 1e-6 or abs(y) + d / 2 > room["depth"] / 2 + 1e-6 \
                or z < 0 or z + size[2] > room["height"] + 1e-6:
            yield Problem("form", f"{place['id']} stands outside the room")
        if elements[place["element"]]["kind"] != "rib":  # a rib is hollow: people and furniture go through it
            boxes.append((place["id"], (x - w / 2, y - d / 2, z), (x + w / 2, y + d / 2, z + size[2])))
    for index, (name, low, high) in enumerate(boxes):
        for other, low2, high2 in boxes[index + 1:]:
            if all(low[i] < high2[i] - 1e-6 and low2[i] < high[i] - 1e-6 for i in range(3)):
                yield Problem("form", f"{name} and {other} stand in each other")


def _seen(payload, inputs):
    views = payload["seen"]
    for item in inputs["elements"]["elements"]:
        best = max(view.get(item["id"], 0.0) for view in views.values())
        if best < SEEN_AT_LEAST:
            yield Problem("placement", f"{item['id']} is hidden: its best camera sees {best:.0%} of it")


def _materials(payload, inputs):
    look = payload["materials"]
    elements = inputs["elements"]["elements"]
    if missing := [name for name in ("floor", "wall", *(item["id"] for item in elements)) if name not in look]:
        yield Problem("form", f"no material for {', '.join(missing)}")
        return
    for name, row in look.items():
        luminance(row["color"])
        _numbers(row["roughness"], row["metallic"])
        if not (0 <= row["roughness"] <= 1 and 0 <= row["metallic"] <= 1):
            yield Problem("form", f"{name}: roughness and metallic go from 0 to 1")
    main = next(item["id"] for item in elements if item["role"] == "main")
    gap = abs(luminance(look[main]["color"]) - luminance(look["wall"]["color"]))
    if gap < CONTRAST_AT_LEAST:
        yield Problem("form", f"{main} disappears against the wall: contrast {gap:.2f}, at least {CONTRAST_AT_LEAST}")


def _light(payload, _inputs):
    sun = payload["sun"]
    _numbers(sun["elevation"], sun["azimuth"], sun["strength"], payload["sky"], payload["lantern"])
    if min(sun["strength"], payload["sky"], payload["lantern"]) < 0:
        yield Problem("form", "a light cannot be below zero")
    luminance(sun["color"])


def _render(payload, inputs):
    yield from _seen(payload, inputs)
    low, high = BRIGHTNESS
    for name, image in payload["images"].items():
        if not low <= image["brightness"] <= high:
            word = "dark" if image["brightness"] < low else "bright"
            yield Problem("light", f"{name} is too {word}: mean {image['brightness']:.2f}, wanted {low} to {high}")
        if image["clipped"] > CLIPPED_AT_MOST:
            yield Problem("light", f"{name}: {image['clipped']:.0%} of the image is pure white")


GATES: dict[str, Callable] = {
    "brief": _brief, "elements": _elements, "layout": _layout, "graybox": _seen,
    "materials": _materials, "light": _light, "render": _render,
}
