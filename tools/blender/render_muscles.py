"""Render the muscle maps for Overload (ranks screen, exercise detail).

Headless:
    blender -b --factory-startup -P tools/blender/render_muscles.py -- [--width 640] [--height 1024] [--out DIR]

Input: models/muscle_body.blend, a body with one vertex group per RankGroup
(rank_chest, ...) and one per Muscle (muscle_chest, muscle_sideDelts, ...).
For each view (front, back) it writes:
  body_<view>.png          the shaded body, same HDRI and colour as the badges
  <view>_rank_<group>.png  white mask of a RankGroup, for the app to tint per tier
  <view>_<muscle>.png      white mask of a Muscle, for the exercise detail
Masks are white on transparent and occluded by the rest of the body.

Body: "Male Base Mesh" by alexeykurash98, CC BY 4.0,
https://sketchfab.com/3d-models/a55c995cadc64b029fadce8072040fb8
(joined, welded, decimated and grouped for Overload).
"""

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from render_badges import ROOT, setup_world  # noqa: E402

BODY = HERE / "models" / "muscle_body.blend"
# RankGroup names (lib/domain/enums.dart) -> vertex group rank_<name>.
GROUPS = ["chest", "back", "shoulders", "biceps", "triceps", "quads", "posterior"]
# Muscle names with a place on the body (not fullBody, cardio) -> muscle_<name>.
MUSCLES = ["chest", "back", "traps", "lowerBack", "shoulders", "sideDelts", "rearDelts",
           "biceps", "triceps", "forearms", "quads", "hamstrings", "glutes", "adductors",
           "calves", "core", "obliques"]
VIEWS = {"front": (0, -10, 0), "back": (0, 10, 180)}
ORTHO = 1.98  # body is 1.80 m tall, 1.17 m across the hands


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=1024)
    p.add_argument("--samples", type=int, default=64)
    p.add_argument("--exposure", type=float, default=-1.5, help="body render only")
    p.add_argument("--world", type=float, default=0.35, help="HDRI strength")
    p.add_argument("--edge-blur", type=float, default=2.5, help="mask edge smoothing, px")
    p.add_argument("--out", default=str(ROOT / "assets" / "muscles"))
    return p.parse_args(argv)


def load_body():
    bpy.ops.wm.read_homefile(use_empty=True)
    with bpy.data.libraries.load(str(BODY), link=False) as (src, dst):
        dst.objects = [n for n in src.objects if n in ("Body", "Eyes")]
    scene = bpy.context.scene
    for ob in dst.objects:
        scene.collection.objects.link(ob)
    return scene, bpy.data.objects["Body"], bpy.data.objects["Eyes"]


def setup_scene(scene, args):
    r = scene.render
    r.engine = "BLENDER_EEVEE"
    r.resolution_x, r.resolution_y = args.width, args.height
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    scene.eevee.taa_render_samples = args.samples
    setup_world(scene)
    # Same HDRI as the badges, but dimmer: as fill it flattens the muscle
    # relief that the raking area lights below are there to bring out.
    bg = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Strength"].default_value = args.world

    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = ORTHO
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    # Raking key lights from above on both sides, so the muscle relief reads
    # in front and back views alike.
    def area(name, loc, energy, size):
        d = bpy.data.lights.new(name, "AREA")
        d.energy, d.size = energy, size
        o = bpy.data.objects.new(name, d)
        o.location = loc
        o.rotation_euler = (Vector((0, 0, 1.1)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(o)

    area("key_front", (-1.6, -2.2, 2.9), 220, 0.6)
    area("key_back", (1.6, 2.2, 2.9), 220, 0.6)
    area("rim_left", (-2.5, 1.0, 1.4), 60, 1.0)
    area("rim_right", (2.5, -1.0, 1.4), 60, 1.0)
    return cam


def aim(cam, view, body):
    x, y, rz = VIEWS[view]
    cz = body.dimensions.z / 2
    cam.location = (x, y, cz)
    cam.rotation_euler = (math.radians(90), 0, math.radians(rz))


def mask_material():
    """White where the `mask` attribute is set, holdout everywhere else."""
    m = bpy.data.materials.new("mask")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "mask"
    step = nt.nodes.new("ShaderNodeMath")
    step.operation = "GREATER_THAN"
    step.inputs[1].default_value = 0.5
    hold = nt.nodes.new("ShaderNodeHoldout")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1, 1, 1, 1)
    emit.inputs["Strength"].default_value = 1.0
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(attr.outputs["Fac"], step.inputs[0])
    nt.links.new(step.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(hold.outputs["Holdout"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return m


def set_mask(body, vgroup):
    me = body.data
    vg = body.vertex_groups[vgroup]
    values = [0.0] * len(me.vertices)
    for v in me.vertices:
        for g in v.groups:
            if g.group == vg.index and g.weight > 0:
                values[v.index] = 1.0
    attr = me.attributes.get("mask") or me.attributes.new("mask", "FLOAT", "POINT")
    attr.data.foreach_set("value", values)
    me.update()


def render(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print("rendered", path)


def read_rgba(path):
    import numpy as np

    img = bpy.data.images.load(str(path))
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4)


def clean_mask(path, body_path, sigma):
    """Round off the serrated edges the decimated mesh leaves on a mask.

    Blur the alpha, re-threshold it softly around 0.5 (edges stay put, steps
    smooth out), then clip to the body's own alpha so nothing spills past the
    silhouette.
    """
    import numpy as np

    rgba = read_rgba(path)
    a = rgba[..., 3]
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    blur = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 0, a)
    blur = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 1, blur)
    t = np.clip((blur - 0.4) / 0.2, 0, 1)
    a = t * t * (3 - 2 * t) * read_rgba(body_path)[..., 3]
    rgba[..., :3] = 1.0
    rgba[..., 3] = a
    h, w = a.shape
    img = bpy.data.images.new("mask_out", w, h, alpha=True)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = str(path)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def main():
    args = parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scene, body, eyes = load_body()
    cam = setup_scene(scene, args)

    scene.view_settings.exposure = args.exposure
    for view in VIEWS:
        aim(cam, view, body)
        render(scene, out / f"body_{view}.png")

    # Masks: flat white, no tone mapping, every other surface held out.
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.eevee.taa_render_samples = 16
    mat = mask_material()
    hold = bpy.data.materials.new("holdout")
    hold.use_nodes = True
    hold.node_tree.nodes.clear()
    hout = hold.node_tree.nodes.new("ShaderNodeOutputMaterial")
    hold.node_tree.links.new(hold.node_tree.nodes.new("ShaderNodeHoldout").outputs[0], hout.inputs["Surface"])
    body.data.materials.clear()
    body.data.materials.append(mat)
    eyes.data.materials.clear()
    eyes.data.materials.append(hold)
    masks = [(f"rank_{g}", f"rank_{g}") for g in GROUPS] + [(f"muscle_{m}", m) for m in MUSCLES]
    for vgroup, name in masks:
        set_mask(body, vgroup)
        for view in VIEWS:
            aim(cam, view, body)
            path = out / f"{view}_{name}.png"
            render(scene, path)
            clean_mask(path, out / f"body_{view}.png", args.edge_blur)


if __name__ == "__main__":
    main()
