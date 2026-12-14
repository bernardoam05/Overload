"""Render the rank badges (tier x division) for Overload.

Headless:
    blender -b --factory-startup -P tools/blender/render_badges.py -- [--only 0,8] [--size 512] [--out DIR]

Colours come from lib/domain/ranks.dart, the per-tier look from badges.json.
The studio (camera, lights, HDRI, colour management) is built here and is the
same for every badge, so they stay consistent when re-rendered.

HDRI: studio_small_09 by Poly Haven (CC0), https://polyhaven.com/a/studio_small_09
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
HDRI = HERE / "hdri" / "studio_small_09_1k.hdr"

HEX_R = 1.0
FLOOR_R = 0.8
RIM_IN = 0.82
STUD_R = 0.91
HEX_TOP = HEX_R * math.sqrt(3) / 2


# ---------------------------------------------------------------- inputs


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--only", default="", help="comma-separated tier indexes")
    p.add_argument("--size", type=int, default=512)
    p.add_argument("--samples", type=int, default=64)
    p.add_argument("--out", default=str(ROOT / "assets" / "ranks"))
    return p.parse_args(argv)


def read_tiers():
    src = (ROOT / "lib" / "domain" / "ranks.dart").read_text(encoding="utf-8")
    found = re.findall(r"Tier\('([^']+)',\s*0x([0-9A-Fa-f]{8}),\s*0x([0-9A-Fa-f]{8})\)", src)
    if not found:
        raise SystemExit("no tiers found in ranks.dart")
    return [(name, argb_to_linear(c), argb_to_linear(g)) for name, c, g in found]


def argb_to_linear(argb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    v = int(argb, 16)
    return (lin((v >> 16) & 255), lin((v >> 8) & 255), lin(v & 255), 1.0)


def slug(name):
    return name.lower()


# ---------------------------------------------------------------- studio


def setup_world(scene):
    """Colour management and HDRI world shared by every Overload render."""
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass

    world = bpy.data.worlds.new("studio")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    coord = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Rotation"].default_value = (0, 0, math.radians(120))
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(str(HDRI))
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 1.2
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def setup_studio(size, samples):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    r = scene.render
    r.engine = "BLENDER_EEVEE"
    r.resolution_x = r.resolution_y = size
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    scene.eevee.taa_render_samples = samples
    if hasattr(scene.eevee, "use_raytracing"):
        scene.eevee.use_raytracing = True
    setup_world(scene)

    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 3.3
    cam = bpy.data.objects.new("cam", cam_data)
    cam.location = (0, -0.12, 10)
    scene.collection.objects.link(cam)
    scene.camera = cam

    def area(name, loc, energy, size_, color=(1, 1, 1)):
        d = bpy.data.lights.new(name, "AREA")
        d.energy, d.size, d.color = energy, size_, color
        o = bpy.data.objects.new(name, d)
        o.location = loc
        o.rotation_euler = (Vector((0, 0, 0)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(o)

    area("key", (-3, 3, 5), 450, 3)
    area("fill", (4, -1, 3), 120, 4, (0.9, 0.95, 1.0))
    area("rim", (0, 4, -1.5), 300, 2)
    area("front", (0.5, -1.5, 8), 160, 3)


# ---------------------------------------------------------------- materials


def principled(name, color, metallic=1.0, roughness=0.3, **extra):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = color
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = roughness
    for k, v in extra.items():
        b.inputs[k].default_value = v
    return m


def worn(mat):
    """Scratched cast-iron look: noise drives roughness and a light bump."""
    nt = mat.node_tree
    b = nt.nodes["Principled BSDF"]
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 14
    noise.inputs["Detail"].default_value = 8
    ramp = nt.nodes.new("ShaderNodeMapRange")
    ramp.inputs["To Min"].default_value = 0.4
    ramp.inputs["To Max"].default_value = 0.85
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Value"])
    nt.links.new(ramp.outputs["Result"], b.inputs["Roughness"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return mat


def halo_material(color):
    m = bpy.data.materials.new("halo")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    coord = nt.nodes.new("ShaderNodeTexCoord")
    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = "SPHERICAL"
    power = nt.nodes.new("ShaderNodeMath")
    power.operation = "POWER"
    power.inputs[1].default_value = 2.2
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = color
    emit.inputs["Strength"].default_value = 2.5
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(coord.outputs["Object"], grad.inputs["Vector"])
    nt.links.new(grad.outputs["Fac"], power.inputs[0])
    nt.links.new(power.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    return m


def mix(a, b, t):
    return tuple(a[i] * (1 - t) + b[i] * t for i in range(3)) + (1.0,)


# ---------------------------------------------------------------- geometry


def finish(bm, name, mat, parent, bevel=0.025, segments=3):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = parent
    if bevel:
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width = bevel
        mod.segments = segments
        mod.limit_method = "ANGLE"
        mod.harden_normals = True
    return ob


def prism(name, pts, z0, z1, mat, parent, matrix=Matrix(), bevel=0.02):
    """Extrude a convex 2D polygon (counter-clockwise) between z0 and z1."""
    bm = bmesh.new()
    bot = [bm.verts.new(matrix @ Vector((x, y, z0))) for x, y in pts]
    top = [bm.verts.new(matrix @ Vector((x, y, z1))) for x, y in pts]
    bm.faces.new(top)
    bm.faces.new(list(reversed(bot)))
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return finish(bm, name, mat, parent, bevel)


def hex_pts(r):
    return [(r * math.cos(math.radians(60 * k)), r * math.sin(math.radians(60 * k))) for k in range(6)]


def hex_ring(name, r_out, r_in, z0, z1, mat, parent):
    bm = bmesh.new()
    o, i_ = hex_pts(r_out), hex_pts(r_in)
    ob = [bm.verts.new((x, y, z0)) for x, y in o]
    ot = [bm.verts.new((x, y, z1)) for x, y in o]
    ib = [bm.verts.new((x, y, z0)) for x, y in i_]
    it = [bm.verts.new((x, y, z1)) for x, y in i_]
    for k in range(6):
        j = (k + 1) % 6
        bm.faces.new((ot[k], ot[j], it[j], it[k]))
        bm.faces.new((ob[k], ib[k], ib[j], ob[j]))
        bm.faces.new((ob[k], ob[j], ot[j], ot[k]))
        bm.faces.new((ib[k], it[k], it[j], ib[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return finish(bm, name, mat, parent, 0.015)


def cylinder(name, radius, length, x, mat, parent, rot):
    """Cylinder along the bar axis, centred at `x` on that axis."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=40, radius1=radius, radius2=radius, depth=length)
    m = rot @ Matrix.Translation((x, 0, 0)) @ Matrix.Rotation(math.radians(90), 4, "Y")
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    return finish(bm, name, mat, parent, min(0.012, radius * 0.25), 2)


def sphere(name, radius, loc, mat, parent, ico=False, squash=1.0):
    bm = bmesh.new()
    if ico:
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=radius)
    else:
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=radius)
    bmesh.ops.scale(bm, vec=(1, 1, squash), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector(loc), verts=bm.verts)
    ob = finish(bm, name, mat, parent, 0)
    if ico:
        for p in ob.data.polygons:
            p.use_smooth = False
    return ob


# ---------------------------------------------------------------- badge


def build_badge(tier, spec):
    name, color, glow = tier
    root = bpy.data.objects.new("badge", None)
    bpy.context.scene.collection.objects.link(root)
    root.rotation_euler = (math.radians(-14), math.radians(6), 0)

    rough = spec["roughness"]
    if spec["worn"]:
        metal = worn(principled("metal", mix(color, (0, 0, 0), 0.55), 0.75, rough))
    else:
        metal = principled("metal", color, 1.0, rough)
    dark = principled("floor", mix(glow, (0, 0, 0), 0.88), 0.25, 0.6)
    bright = principled("bright", mix(color, (1, 1, 1), 0.38), 1.0, max(0.08, rough - 0.12))
    gem = principled("gem", color, 0.0, 0.02, **{
        "Transmission Weight": 1.0, "IOR": 2.4,
        "Emission Color": color, "Emission Strength": 0.6})

    prism("plate", hex_pts(HEX_R), -0.11, 0.11, metal, root, bevel=0.04)
    prism("floor", hex_pts(FLOOR_R), 0.11, 0.125, dark, root, bevel=0.0)
    if spec["rim"]:
        hex_ring("rim", HEX_R, RIM_IN, 0.11, 0.17, metal, root)

    # Dumbbell, diagonal like the app symbol.
    rot = Matrix.Translation((0, 0, 0.3)) @ Matrix.Rotation(math.radians(45), 4, "Z")
    cylinder("bar", 0.055, 1.12, 0, bright, root, rot)
    for s in (-1, 1):
        cylinder("plate_big", 0.29, 0.1, s * 0.3, bright, root, rot)
        cylinder("plate_small", 0.22, 0.08, s * 0.4, bright, root, rot)
        cylinder("collar", 0.085, 0.05, s * 0.47, bright, root, rot)

    studs = spec["studs"]
    if studs != "none":
        for k in range(6):
            a = math.radians(60 * k)
            loc = (STUD_R * math.cos(a), STUD_R * math.sin(a), 0.18)
            if studs == "gem":
                sphere("stud", 0.075, loc, gem, root, ico=True, squash=0.7)
            else:
                sphere("stud", 0.04, loc, bright, root, squash=0.6)

    n, length = spec["wings"]
    for side in (-1, 1):
        for i in range(n):
            # i = 0 is the lowest, shortest blade; upper blades are longer.
            ang = 8 + i * (46 / max(n - 1, 1)) if n > 1 else 20
            L = length * (0.75 + 0.25 * i / max(n - 1, 1))
            w = 0.3
            pts = [(0, -w / 2), (L * 0.7, -w * 0.32), (L, 0.02), (L * 0.55, w * 0.42), (0, w / 2)]
            if side < 0:
                pts = [(-x, y) for x, y in reversed(pts)]
            m = Matrix.Translation((side * 0.8, 0.05, 0)) @ \
                Matrix.Rotation(math.radians(side * ang), 4, "Z")
            z = -0.09 - 0.02 * i
            prism("wing", pts, z, z + 0.06, metal, root, m, bevel=0.014)

    crest = spec["crest"]
    if crest in ("spike", "gem"):
        prism("crest", [(-0.24, 0), (0.24, 0), (0, 0.38)], -0.08, 0.06, metal, root,
              Matrix.Translation((0, HEX_TOP - 0.08, 0)))
        if crest == "gem":
            sphere("crest_gem", 0.08, (0, HEX_TOP + 0.08, 0.08), gem, root, ico=True)
    elif crest == "crown":
        prism("crown_band", [(-0.42, 0), (0.42, 0), (0.42, 0.1), (-0.42, 0.1)], 0.0, 0.14, metal, root,
              Matrix.Translation((0, HEX_TOP - 0.04, 0)))
        for x, h, tilt in ((0, 0.42, 0), (-0.3, 0.3, 12), (0.3, 0.3, -12)):
            m = Matrix.Translation((x, HEX_TOP + 0.04, 0)) @ Matrix.Rotation(math.radians(tilt), 4, "Z")
            prism("crown", [(-0.14, 0), (0.14, 0), (0, h)], 0.02, 0.12, metal, root, m)
        sphere("crown_gem", 0.075, (0, HEX_TOP + 0.13, 0.16), gem, root, ico=True)

    if spec["halo"]:
        bm = bmesh.new()
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=1.0)
        halo = finish(bm, "halo", halo_material(color), root, 0)
        halo.scale = (1.6, 1.6, 1)
        halo.location = (0, 0.05, -0.4)

    return root


def add_chevrons(count, mat, parent):
    objs = []
    for i in range(count):
        y = -HEX_TOP - 0.14 - i * 0.17
        for s in (-1, 1):
            # one arm of the V: a parallelogram from the centre outwards and up
            pts = [(0, 0), (s * 0.36, 0.2), (s * 0.36, 0.28), (0, 0.08)]
            if s < 0:
                pts.reverse()
            objs.append(prism("chevron", pts, -0.04, 0.05, mat, parent,
                              Matrix.Translation((0, y - 0.17, 0)), bevel=0.012))
    return objs


def clear():
    for ob in list(bpy.data.objects):
        if ob.type in {"MESH", "EMPTY"}:
            bpy.data.objects.remove(ob, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.materials):
        for item in list(coll):
            if item.users == 0:
                coll.remove(item)


# ---------------------------------------------------------------- main


def main():
    args = parse_args()
    spec = json.loads((HERE / "badges.json").read_text(encoding="utf-8"))
    tiers = read_tiers()
    if len(tiers) != len(spec["tiers"]):
        raise SystemExit(f"ranks.dart has {len(tiers)} tiers, badges.json has {len(spec['tiers'])}")
    only = {int(i) for i in args.only.split(",") if i != ""}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    setup_studio(args.size, args.samples)
    scene = bpy.context.scene
    for idx, (tier, tspec) in enumerate(zip(tiers, spec["tiers"])):
        if only and idx not in only:
            continue
        clear()
        root = build_badge(tier, tspec)
        chev_mat = bpy.data.materials["metal"]
        for d, div in enumerate(spec["divisions"]):
            chevrons = add_chevrons(d + 1, chev_mat, root)
            scene.render.filepath = str(out / f"{slug(tier[0])}_{div.lower()}.png")
            bpy.ops.render.render(write_still=True)
            print("rendered", scene.render.filepath)
            for ob in chevrons:
                bpy.data.objects.remove(ob, do_unlink=True)


if __name__ == "__main__":
    main()
