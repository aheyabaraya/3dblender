# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside Blender. Reads ``plan.json``; writes ``scene.blend``, one PNG per camera and ``measured.json``.

It decides nothing: every mesh, material, light and camera is in the plan. It imports nothing of the engine.
"""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


def linear(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]


def material(name, row, glow):
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    shader = made.node_tree.nodes["Principled BSDF"]
    color = (*linear(row["color"]), 1)
    shader.inputs["Base Color"].default_value = color
    shader.inputs["Roughness"].default_value = row["roughness"]
    shader.inputs["Metallic"].default_value = row["metallic"]
    if glow:
        shader.inputs["Emission Color"].default_value = color
        shader.inputs["Emission Strength"].default_value = glow
    return made


def add_objects(scene, plan):
    made, looks = {}, {}
    for row in plan["objects"]:
        mesh = bpy.data.meshes.new(row["name"])
        mesh.from_pydata(row["points"], [], row["faces"])
        if mesh.validate():
            raise ValueError(f"{row['name']}: the mesh is broken")
        mesh.polygons.foreach_set("use_smooth", [row["smooth"]] * len(mesh.polygons))
        if row["element"] not in looks:
            looks[row["element"]] = material(row["element"], plan["materials"][row["element"]], row["glow"])
        mesh.materials.append(looks[row["element"]])
        thing = bpy.data.objects.new(row["name"], mesh)
        thing.location = row["at"]
        thing.rotation_euler.z = math.radians(row["turn"])
        scene.collection.objects.link(thing)
        made[thing.name] = (thing, row["element"])
    return made


def add_light(scene, light):
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy, sun.color, sun.angle = light["sun"]["strength"], linear(light["sun"]["color"]), math.radians(2)
    thing = bpy.data.objects.new("sun", sun)
    up, around = math.radians(light["sun"]["elevation"]), math.radians(light["sun"]["azimuth"])
    towards = Vector((math.cos(up) * math.sin(around), math.cos(up) * math.cos(around), math.sin(up)))
    thing.rotation_euler = towards.to_track_quat("Z", "Y").to_euler()
    scene.collection.objects.link(thing)
    world = bpy.data.worlds.new("sky")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.86, 0.92, 1.0, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = light["sky"]
    scene.world = world


def add_cameras(scene, rows):
    made = []
    for row in rows:
        data = bpy.data.cameras.new(row["id"])
        data.lens = row["lens"]
        thing = bpy.data.objects.new(row["id"], data)
        thing.location = row["at"]
        thing.rotation_euler = (Vector(row["look_at"]) - Vector(row["at"])).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(thing)
        made.append(thing)
    return made


def seen_from(scene, camera, objects):
    """For each element, how much of it reaches the camera: 1.0 is all that it could show from there.

    Points that the element hides from the camera by itself (its far side, a book behind a book) do not count.
    """
    graph = bpy.context.evaluated_depsgraph_get()
    eye = camera.matrix_world.translation
    hits, total = {}, {}
    for thing, element in objects.values():
        faces = thing.data.polygons
        for face in list(faces)[:: max(1, len(faces) // 300)]:
            point = thing.matrix_world @ face.center
            normal = thing.matrix_world.to_3x3() @ face.normal
            way = point - eye
            hit, place, _, _, first, _ = scene.ray_cast(graph, eye, way.normalized(), distance=way.length + 0.01)
            clear = hit and (place - point).length < 0.02
            if normal.dot(way) >= 0 or (hit and not clear and objects[first.name][1] == element):
                continue
            total[element] = total.get(element, 0) + 1
            frame = world_to_camera_view(scene, camera, point)
            if clear and 0 <= frame.x <= 1 and 0 <= frame.y <= 1 and frame.z > 0:
                hits[element] = hits.get(element, 0) + 1
    return {name: round(hits.get(name, 0) / count, 3) for name, count in total.items()}


def image_numbers(path):
    image = bpy.data.images.load(str(path))
    pixels = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    colors = pixels.reshape(-1, 4)[:, :3]
    return {"brightness": round(float((colors @ [0.2126, 0.7152, 0.0722]).mean()), 3),
            "clipped": round(float((colors.min(axis=1) > 0.995).mean()), 3)}


def main(folder):
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    objects = add_objects(scene, plan)
    add_light(scene, plan["light"])
    cameras = add_cameras(scene, plan["cameras"])
    scene.render.engine = "CYCLES"
    scene.cycles.samples, scene.cycles.seed = plan["samples"], 0
    scene.cycles.use_denoising = True
    scene.render.resolution_x, scene.render.resolution_y = plan["resolution"]
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard" if plan["clay"] else "AgX"
    bpy.context.view_layer.update()
    measured = {"blender": bpy.app.version_string, "seen": {}, "images": {}}
    for camera in cameras:
        measured["seen"][camera.name] = seen_from(scene, camera, objects)
        scene.camera = camera
        path = folder / f"{camera.name}.png"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        measured["images"][camera.name] = {"file": path.name, **image_numbers(path)}
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "scene.blend"), compress=True)
    (folder / "measured.json").write_text(json.dumps(measured, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]))
