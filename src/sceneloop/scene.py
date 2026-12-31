"""From accepted payloads to a plan that Blender can build. Pure Python: meshes are lists of points and faces.

Metres, z up. The room stands on z = 0 with its centre at the origin; its open side is at -y.
"""

from __future__ import annotations

import math
from collections.abc import Callable

Mesh = tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]

CLAY = {"color": "#b9b6b0", "roughness": 0.9, "metallic": 0.0}


def _join(parts: list[Mesh]) -> Mesh:
    points: list = []
    faces: list = []
    for more, sides in parts:
        faces += [tuple(index + len(points) for index in face) for face in sides]
        points += more
    return points, faces


def box(size, at=(0.0, 0.0, 0.0)) -> Mesh:
    """``at`` is the middle of the underside."""
    x, y, z = size[0] / 2, size[1] / 2, size[2]
    points = [(at[0] + sx * x, at[1] + sy * y, at[2] + top * z)
              for top in (0, 1) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return points, [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def turned(profile, sides: int = 40, at=(0.0, 0.0, 0.0)) -> Mesh:
    """Turn (radius, height) pairs, from bottom to top, around the z axis."""
    points = [(at[0] + r * math.cos(2 * math.pi * i / sides), at[1] + r * math.sin(2 * math.pi * i / sides), at[2] + z)
              for r, z in profile for i in range(sides)]
    faces = [(row * sides + i, row * sides + (i + 1) % sides,
              (row + 1) * sides + (i + 1) % sides, (row + 1) * sides + i)
             for row in range(len(profile) - 1) for i in range(sides)]
    last = (len(profile) - 1) * sides
    return points, [*faces, tuple(reversed(range(sides))), tuple(range(last, last + sides))]


def ellipsoid(size, at=(0.0, 0.0, 0.0), rows: int = 20) -> Mesh:
    profile = [(max(1e-3, math.sin(math.pi * i / rows)), (1 - math.cos(math.pi * i / rows)) / 2) for i in range(rows + 1)]
    points, faces = turned(profile)
    return [(at[0] + x * size[0] / 2, at[1] + y * size[1] / 2, at[2] + z * size[2]) for x, y, z in points], faces


def rib(size) -> Mesh:
    """A flat timber arch: straight legs that go over into half an ellipse."""
    width, depth, height = size
    beam = min(0.14, width / 6)
    legs = height * 0.45
    outer, inner = [], []
    for i in range(33):
        angle = math.pi - math.pi * i / 32
        outer.append((math.cos(angle) * width / 2, legs + math.sin(angle) * (height - legs)))
        inner.append((math.cos(angle) * (width / 2 - beam), legs + math.sin(angle) * (height - legs - beam)))
    outer = [(-width / 2, 0.0), *outer, (width / 2, 0.0)]
    inner = [(-width / 2 + beam, 0.0), *inner, (width / 2 - beam, 0.0)]
    count = len(outer)
    points = [(x, y, z) for y in (-depth / 2, depth / 2) for line in (outer, inner) for x, z in line]
    a, b, c, d = 0, count, 2 * count, 3 * count  # front outer, front inner, back outer, back inner
    faces: list[tuple[int, ...]] = []
    for i in range(count - 1):
        faces += [(a + i, a + i + 1, b + i + 1, b + i), (c + i + 1, c + i, d + i, d + i + 1),
                  (a + i + 1, a + i, c + i, c + i + 1), (b + i, b + i + 1, d + i + 1, d + i)]
    end = count - 1
    faces += [(a, b, d, c), (b + end, a + end, c + end, d + end)]
    return points, [tuple(reversed(face)) for face in faces]  # outward


def bench(size) -> Mesh:
    w, d, h = size
    leg = (0.07, d * 0.86, h - 0.06)
    return _join([box((w, d, 0.06), (0, 0, h - 0.06)), box(leg, (-w / 2 + 0.18, 0, 0)), box(leg, (w / 2 - 0.18, 0, 0))])


def table(size) -> Mesh:
    w, d, h = size
    foot = [(d * 0.2, 0), (d * 0.13, h * 0.5), (d * 0.24, h - 0.05)]
    return _join([box((w, d, 0.05), (0, 0, h - 0.05)), *(turned(foot, at=(x, 0, 0)) for x in (-w * 0.32, w * 0.32))])


def shelf(size) -> Mesh:
    """An open bookcase with books. The books' sizes follow a fixed pattern, so a build can be repeated."""
    w, d, h = size
    board, rows = 0.035, max(2, round(h / 0.42))
    step = (h - board) / rows
    parts = [box((board, d, h), (x, 0, 0)) for x in (-w / 2 + board / 2, w / 2 - board / 2)]
    parts += [box((w - 2 * board, d, board), (0, 0, i * step)) for i in range(rows + 1)]
    for row in range(rows):
        x, count = -w / 2 + board + 0.02, 0
        while x < w / 2 - board - 0.08:
            pick = (row * 7 + count * 5) % 11
            thick = 0.025 + 0.004 * (pick % 6)
            if pick != 3:
                tall = (step - board) * (0.62 + 0.03 * pick)
                parts.append(box((thick, d * 0.7, tall), (x + thick / 2, 0, row * step + board)))
            x += thick + (0.09 if pick == 3 else 0.004)
            count += 1
    return _join(parts)


def _leaf(at, length, width, turn, tilt) -> Mesh:
    """A flat, closed diamond."""
    c, s, ct, st = math.cos(turn), math.sin(turn), math.cos(tilt), math.sin(tilt)
    corners = [(length, 0, 0), (0, width, 0), (-length, 0, 0), (0, -width, 0), (0, 0, 0.004), (0, 0, -0.004)]
    points = []
    for x, y, z in corners:
        x, z = x * ct - z * st, x * st + z * ct
        points.append((at[0] + x * c - y * s, at[1] + x * s + y * c, at[2] + z))
    return points, [face for i in range(4) for face in ((i, (i + 1) % 4, 4), ((i + 1) % 4, i, 5))]


def planter(size) -> Mesh:
    """A pot, a trunk and a crown of leaves, spread by the golden angle so that no two builds differ."""
    w, d, h = size
    pot, leaf, count = h * 0.18, 0.1, 900
    parts = [turned([(min(w, d) * 0.2, 0), (min(w, d) * 0.27, pot)]), turned([(0.045, pot), (0.02, h * 0.8)], 12)]
    for i in range(count):
        up, turn = 1 - 2 * (i + 0.5) / count, i * 2.39996
        deep = 0.45 + 0.55 * ((i * 0.618034) % 1) ** 0.5
        flat = math.sqrt(1 - up * up) * deep
        at = ((w / 2 - leaf) * flat * math.cos(turn), (d / 2 - leaf) * flat * math.sin(turn),
              h * 0.66 + (h * 0.34 - leaf) * up * deep)
        parts.append(_leaf(at, leaf, leaf * 0.45, turn * 1.7, 0.9 * math.sin(i * 1.3)))
    return _join(parts)


def lantern(size) -> Mesh:
    return ellipsoid(size)


SHAPES: dict[str, Callable[..., Mesh]] = {
    "rib": rib, "bench": bench, "table": table, "shelf": shelf, "planter": planter, "lantern": lantern,
}
SMOOTH = {"lantern"}
GLOWS = {"lantern"}


def footprint(size, turn_deg: float) -> tuple[float, float]:
    """Width and depth of the upright box around a turned element."""
    c, s = abs(math.cos(math.radians(turn_deg))), abs(math.sin(math.radians(turn_deg)))
    return size[0] * c + size[1] * s, size[0] * s + size[1] * c


def plan_scene(inputs: dict[str, dict], *, clay: bool, samples: int, width: int) -> dict:
    room = inputs["brief"]["room"]
    elements = {item["id"]: item for item in inputs["elements"]["elements"]}
    look = {} if clay else inputs["materials"]["materials"]
    light = {"sun": {"elevation": 50, "azimuth": 215, "strength": 2.5, "color": "#ffffff"}, "sky": 0.9, "lantern": 0.0} \
        if clay else inputs["light"]
    w, d, h = room["width"], room["depth"], room["height"]
    parts = {"floor": box((w, d, 0.1), (0, 0, -0.1)), "wall": _join([
        box((w, 0.1, h), (0, d / 2 + 0.05, 0)), box((0.1, d, h), (-w / 2 - 0.05, 0, 0))])}
    objects = [{"name": name, "element": name, "points": mesh[0], "faces": mesh[1], "smooth": False,
                "at": [0, 0, 0], "turn": 0, "glow": 0} for name, mesh in parts.items()]
    for place in inputs["layout"]["placements"]:
        item = elements[place["element"]]
        points, faces = SHAPES[item["kind"]](item["size"])
        objects.append({"name": place["id"], "element": item["id"], "points": points, "faces": faces,
                        "smooth": item["kind"] in SMOOTH, "at": place["at"], "turn": place.get("turn", 0),
                        "glow": light["lantern"] if item["kind"] in GLOWS else 0})
    return {"clay": clay, "samples": samples, "resolution": [width, width * 9 // 16], "objects": objects,
            "materials": {name: look.get(name, CLAY) for name in ("floor", "wall", *elements)},
            "light": light, "cameras": inputs["layout"]["cameras"]}
