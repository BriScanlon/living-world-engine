"""Render a top-down Map Studio pack with Blender (headless): ground materials and props, at 200 px per 5 ft square.

    blender -b -P render.py -- <assets dir> <out dir> [materials] [models] [props]

Materials: an opaque picture of a 10 x 10 square patch of each ground, lit from the north-west with true
displacement (Poly Haven's CC0 scans, see CREDITS.txt), named after the Studio's own materials. Objects and props:
each on its own, from straight above, with its shadow on a transparent ground (a shadow catcher), framed so the
importer measures its true size. Props that the free libraries lack (market stalls, carts, a fountain, shop
awnings) are modelled here from the same textures.
"""
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
ROOT, OUT = Path(argv[0]), Path(argv[1])
ASSETS = Path(os.environ.get("BATTLEMAP_ASSETS") or ROOT)  # textures/ and models/ (scripts/fetch_assets.py)
WHAT = set(argv[2:]) or {"materials", "models", "props"}
PPS, SQ = 200, 1.524  # px per square, metres per square
DIMS = json.loads((ROOT / "dims.json").read_text())
MATERIALS = {  # Studio material name -> texture folder (and how far it is displaced, metres)
    "cobbles": ("cobbles", 0.04), "flagstone": ("flagstone", 0.03), "wood_planks": ("planks", 0.012),
    "dirt": ("dirt", 0.02), "grass": ("grass", 0.03), "stone_wall": ("stone_wall", 0.05), "sand": ("sand", 0.02),
    "roof_clay": ("roof_clay", 0.04), "roof_slate": ("roof_slate", 0.03), "thatch": ("thatch", 0.05),
    "brick": ("brick", 0.03),
}
MODELS = {  # asset name for the pack (variants share it) -> Poly Haven model
    "crate_1": "wooden_crate_01", "crate_2": "wooden_crate_02", "barrel_1": "wine_barrel_01",
    "barrel_2": "barrel_03", "barrels": "wooden_barrels_01", "basket": "wicker_basket_01",
    "bucket": "wooden_bucket_01", "bench": "painted_wooden_bench", "stool": "wooden_stool_01",
    "lantern": "wooden_lantern_01", "chest": "treasure_chest", "stump": "tree_stump_01",
}
STRIPES = {"a": ((0.62, 0.08, 0.06), (0.93, 0.9, 0.82)), "b": ((0.08, 0.22, 0.55), (0.93, 0.9, 0.82)),
           "c": ((0.12, 0.4, 0.14), (0.85, 0.68, 0.16)), "d": ((0.75, 0.5, 0.1), (0.75, 0.5, 0.1))}


# ----------------------------------------------------------------------------------------------- scene
DEVICE = {"kind": "NONE"}  # the card's kind gpu() chose (OPTIX, CUDA, HIP, ONEAPI) or NONE


def gpu() -> str:
    """Render on the graphics card when Blender can (OptiX, else CUDA, HIP for AMD, oneAPI for Intel); else the
    processor. Battle-map farm machines (#159) have all sorts of cards, or none."""
    prefs = bpy.context.preferences.addons["cycles"].preferences
    DEVICE["kind"] = "NONE"
    for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
        except TypeError:
            continue
        found = [d for d in prefs.devices if d.type == kind]
        if found:
            for d in prefs.devices:
                d.use = d.type == kind
            DEVICE["kind"] = kind
            return "GPU"
    return "CPU"


def denoise_on_card(sc) -> None:
    """OptiX's denoiser where Blender has it (an NVIDIA card), else OpenImageDenoise; on the card when rendering on
    one, so a full-size map isn't denoised in RAM."""
    sc.cycles.denoiser = "OPENIMAGEDENOISE"
    if DEVICE["kind"] in ("OPTIX", "CUDA"):
        try:  # Blender lists OptiX only where it can run it (bl_rna's static list never has it)
            sc.cycles.denoiser = "OPTIX"
        except TypeError:
            pass
    sc.cycles.denoising_use_gpu = sc.cycles.device == "GPU"


def reset(transparent: bool) -> bpy.types.Scene:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = gpu()
    sc.cycles.samples = 40
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 4
    sc.render.film_transparent = transparent
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "Medium High Contrast"
    w = bpy.data.worlds.new("sky")
    sc.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (0.6, 0.66, 0.78, 1)
    bg.inputs[1].default_value = 0.9  # fill light: shadows stay readable
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy = 2.6
    sun.data.angle = math.radians(7)  # a soft edge, as on a drawn map
    sun.rotation_euler = (math.radians(28), 0, math.radians(-135))  # from the north-west: shadows fall south-east
    sc.collection.objects.link(sun)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.type = "ORTHO"
    cam.location = (0, 0, 60)
    cam.data.clip_end = 200
    sc.collection.objects.link(cam)
    sc.camera = cam
    return sc


def frame(sc, width_m: float, height_m: float, cx=0.0, cy=0.0) -> None:
    cam = sc.camera
    cam.location = (cx, cy, 60)
    cam.data.ortho_scale = max(width_m, height_m)
    sc.render.resolution_x = max(8, round(width_m / SQ * PPS))
    sc.render.resolution_y = max(8, round(height_m / SQ * PPS))
    sc.render.resolution_percentage = 100


def render(sc, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print("rendered", path.name, flush=True)


# ----------------------------------------------------------------------------------------------- materials
PLANK_ROWS = {"planks": 9}  # boards across one tile of a plank scan (they run along its x)
DETILE = {"flagstone", "cobbles", "stone_wall", "grass", "dirt", "sand"}  # no direction: safe to turn
DRIFT = {"roof_clay", "roof_slate", "thatch", "brick"}  # rows that must keep their direction: tone drift only


def pbr(name: str, folder: str, disp: float = 0.0, tint=None, mult: float = 1.0, gain: float = 1.0,
        grime: float = 0.0, grime_colour=(0.09, 0.07, 0.05), puddles: float = 0.0) -> bpy.types.Material:
    """A Principled material from a scan folder (diff, nor, rough, disp), at its real size, object space.

    Without help a scan repeats in a visible grid. Boards (PLANK_ROWS) each slide along their length by a random
    amount, take their own shade and get butt joints, so no two rows match; other scans (DETILE) are blended in
    patches with a copy of themselves turned 90 degrees and shifted, and their tone drifts over the ground."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt, N, L = m.node_tree, m.node_tree.nodes, m.node_tree.links
    bsdf = N["Principled BSDF"]
    tc, mp = N.new("ShaderNodeTexCoord"), N.new("ShaderNodeMapping")
    size = DIMS.get(folder, [2.0, 2.0])[0] * mult  # mult > 1: bigger than life, as drawn maps show them
    mp.inputs["Scale"].default_value = (1 / size, 1 / size, 1 / size)
    L.new(tc.outputs["Object"], mp.inputs["Vector"])
    d = ASSETS / "textures" / folder

    uv, row_rnd = mp.outputs[0], None
    rows = PLANK_ROWS.get(folder)
    if rows:  # each board slides along its length by its own random amount
        sep = N.new("ShaderNodeSeparateXYZ")
        L.new(mp.outputs[0], sep.inputs[0])
        row = N.new("ShaderNodeMath")
        row.operation = "MULTIPLY"
        row.inputs[1].default_value = rows
        L.new(sep.outputs[1], row.inputs[0])
        fl = N.new("ShaderNodeMath")
        fl.operation = "FLOOR"
        L.new(row.outputs[0], fl.inputs[0])
        wn = N.new("ShaderNodeTexWhiteNoise")
        wn.noise_dimensions = "1D"
        L.new(fl.outputs[0], wn.inputs["W"])
        row_rnd = wn.outputs["Value"]
        slide = N.new("ShaderNodeMath")
        slide.operation = "MULTIPLY_ADD"
        L.new(row_rnd, slide.inputs[0])
        slide.inputs[1].default_value = 17.3
        L.new(sep.outputs[0], slide.inputs[2])
        comb = N.new("ShaderNodeCombineXYZ")
        L.new(slide.outputs[0], comb.inputs[0])
        L.new(sep.outputs[1], comb.inputs[1])
        uv = comb.outputs[0]
    uv2 = mask = None
    if folder in DETILE:  # a second, turned and shifted copy, swapped in by patches
        rot = N.new("ShaderNodeMapping")
        rot.inputs["Rotation"].default_value = (0, 0, math.radians(90))
        rot.inputs["Location"].default_value = (0.37, 0.61, 0)
        L.new(mp.outputs[0], rot.inputs["Vector"])
        uv2 = rot.outputs[0]
        mn = N.new("ShaderNodeTexNoise")
        mn.inputs["Scale"].default_value = 0.35
        mn.inputs["Detail"].default_value = 3
        L.new(tc.outputs["Object"], mn.inputs["Vector"])
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 0.47, 0.53
        L.new(mn.outputs["Fac"], mr.inputs["Value"])
        mask = mr.outputs["Result"]

    class Out:  # what callers use of a texture node: .outputs[0]
        def __init__(self, sock):
            self.outputs = [sock]

    def tex(stem: str, data: bool):
        f = next(iter(d.glob(f"{stem}.*")), None)
        if not f:
            return None
        img = bpy.data.images.load(str(f), check_existing=True)
        if data:
            img.colorspace_settings.name = "Non-Color"
        t = N.new("ShaderNodeTexImage")
        t.image = img
        L.new(uv, t.inputs[0])
        if uv2 is None:
            return t
        t2 = N.new("ShaderNodeTexImage")
        t2.image = img
        L.new(uv2, t2.inputs[0])
        mx = N.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        L.new(mask, mx.inputs[0])
        L.new(t.outputs[0], mx.inputs[6])
        L.new(t2.outputs[0], mx.inputs[7])
        return Out(mx.outputs[2])

    c = tex("diff", False)
    col = c.outputs[0] if c else None
    if col is not None and (row_rnd is not None or uv2 is not None or folder in DRIFT):  # each board, or the ground, its own shade
        shade = N.new("ShaderNodeMapRange")
        if row_rnd is not None:
            shade.inputs["To Min"].default_value, shade.inputs["To Max"].default_value = 0.78, 1.15
            L.new(row_rnd, shade.inputs["Value"])
        else:
            drift = N.new("ShaderNodeTexNoise")
            drift.inputs["Scale"].default_value = 0.09
            L.new(tc.outputs["Object"], drift.inputs["Vector"])
            shade.inputs["From Min"].default_value, shade.inputs["From Max"].default_value = 0.3, 0.7
            shade.inputs["To Min"].default_value, shade.inputs["To Max"].default_value = 0.86, 1.1
            L.new(drift.outputs["Fac"], shade.inputs["Value"])
        sm = N.new("ShaderNodeMix")
        sm.data_type, sm.blend_type = "RGBA", "MULTIPLY"
        sm.inputs[0].default_value = 1.0
        L.new(col, sm.inputs[6])
        L.new(shade.outputs["Result"], sm.inputs[7])
        col = sm.outputs[2]
    if col is not None and row_rnd is not None:  # butt joints: a dark gap across each board, at its own place
        sep2 = N.new("ShaderNodeSeparateXYZ")
        L.new(uv, sep2.inputs[0])
        per = N.new("ShaderNodeMath")
        per.operation = "WRAP"
        L.new(sep2.outputs[0], per.inputs[0])
        per.inputs[1].default_value, per.inputs[2].default_value = 0.0, 2.3
        gap = N.new("ShaderNodeMath")
        gap.operation = "LESS_THAN"
        gap.inputs[1].default_value = 0.018
        L.new(per.outputs[0], gap.inputs[0])
        gm = N.new("ShaderNodeMix")
        gm.data_type = "RGBA"
        L.new(gap.outputs[0], gm.inputs[0])
        L.new(col, gm.inputs[6])
        gm.inputs[7].default_value = (0.06, 0.045, 0.03, 1)
        col = gm.outputs[2]
    if col is not None and (tint or gain != 1.0):  # recolour (and brighten) the scan
        t = tint or (1, 1, 1)
        mix = N.new("ShaderNodeMix")
        mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
        mix.inputs[0].default_value = 1.0
        L.new(col, mix.inputs[6])
        mix.inputs[7].default_value = (t[0] * gain, t[1] * gain, t[2] * gain, 1)
        col = mix.outputs[2]

    def patches(scale: float, lo: float, hi: float, seed: float):
        """Soft blotches over the surface (0..1), in object space: dirt, moss, wet."""
        nz = N.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = scale
        nz.inputs["Detail"].default_value = 6
        nz.noise_dimensions = "4D"
        nz.inputs["W"].default_value = seed
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        ramp = N.new("ShaderNodeMapRange")
        ramp.inputs["From Min"].default_value, ramp.inputs["From Max"].default_value = lo, hi
        L.new(nz.outputs["Fac"], ramp.inputs["Value"])
        return ramp.outputs["Result"]

    if col is not None and grime:  # grime or moss gathered in blotches: no clean repeats
        g = N.new("ShaderNodeMix")
        g.data_type, g.blend_type = "RGBA", "MULTIPLY"
        f = N.new("ShaderNodeMath")
        f.operation = "MULTIPLY"
        L.new(patches(0.12, 0.42, 0.72, 1.3), f.inputs[0])
        f.inputs[1].default_value = grime
        L.new(f.outputs[0], g.inputs[0])
        L.new(col, g.inputs[6])
        g.inputs[7].default_value = (*[min(1.0, v * 4) for v in grime_colour], 1)
        col = g.outputs[2]
    wet = patches(0.06, 0.55, 0.585, 7.7) if puddles else None
    if col is not None and wet is not None:  # puddles: darker and glossy
        w = N.new("ShaderNodeMix")
        w.data_type, w.blend_type = "RGBA", "MULTIPLY"
        f = N.new("ShaderNodeMath")
        f.operation = "MULTIPLY"
        L.new(wet, f.inputs[0])
        f.inputs[1].default_value = puddles
        L.new(f.outputs[0], w.inputs[0])
        L.new(col, w.inputs[6])
        w.inputs[7].default_value = (0.22, 0.25, 0.3, 1)
        col = w.outputs[2]
    if col is not None:
        L.new(col, bsdf.inputs["Base Color"])
    r = tex("rough", True)
    if r and wet is not None:
        rm = N.new("ShaderNodeMix")
        rm.data_type = "FLOAT"
        L.new(wet, rm.inputs[0])
        L.new(r.outputs[0], rm.inputs[2])
        rm.inputs[3].default_value = 0.04
        L.new(rm.outputs[0], bsdf.inputs["Roughness"])
    elif r:
        L.new(r.outputs[0], bsdf.inputs["Roughness"])
    n = tex("nor", True)
    if n:
        nm = N.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = 1.6  # a little more relief than life: it is read from far above
        L.new(n.outputs[0], nm.inputs["Color"])
        L.new(nm.outputs[0], bsdf.inputs["Normal"])
    h = tex("disp", True)
    if h and disp:
        dn = N.new("ShaderNodeDisplacement")
        dn.inputs["Scale"].default_value = disp
        dn.inputs["Midlevel"].default_value = 0.5
        L.new(h.outputs[0], dn.inputs["Height"])
        L.new(dn.outputs[0], N["Material Output"].inputs["Displacement"])
        m.displacement_method = "BOTH"
    return m


def plane(size_x: float, size_y: float, mat, subdiv: int = 0, loc=(0, 0, 0)) -> bpy.types.Object:
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc)
    o = bpy.context.active_object
    o.scale = (size_x, size_y, 1)
    bpy.ops.object.transform_apply(scale=True)
    if subdiv:
        mod = o.modifiers.new("sub", "SUBSURF")
        mod.subdivision_type = "SIMPLE"
        mod.levels = mod.render_levels = subdiv
    o.data.materials.append(mat)
    return o


def materials() -> None:
    for name, (folder, disp) in MATERIALS.items():
        if (OUT / "materials" / f"{name}.png").exists():
            continue
        sc = reset(transparent=False)
        side = 10 * SQ
        plane(side * 1.1, side * 1.1, pbr(name, folder, disp), subdiv=8)
        frame(sc, side, side)
        render(sc, OUT / "materials" / f"{name}.png")


# ----------------------------------------------------------------------------------------------- objects
def shadow_catcher(size: float = 30) -> None:
    bpy.ops.mesh.primitive_plane_add(size=size)
    bpy.context.active_object.is_shadow_catcher = True


def fit_and_render(sc, objs, path: Path, pad: float = 0.5) -> None:
    """Frame these objects (and room for their shadow to the south-east) and render them."""
    lo, hi = Vector((1e9, 1e9, 1e9)), Vector((-1e9, -1e9, -1e9))
    for o in objs:
        if o.type != "MESH":
            continue
        for v in o.bound_box:
            p = o.matrix_world @ Vector(v)
            lo, hi = Vector(map(min, lo, p)), Vector(map(max, hi, p))
    shadow = hi.z * 0.55  # the shadow reaches this far south-east
    x0, x1, y0, y1 = lo.x - pad, hi.x + pad + shadow, lo.y - pad - shadow, hi.y + pad
    frame(sc, x1 - x0, y1 - y0, (x0 + x1) / 2, (y0 + y1) / 2)
    render(sc, path)


def ground(objs) -> None:
    """Stand the objects on the ground, centred on the origin."""
    lo = min((o.matrix_world @ Vector(v)).z for o in objs if o.type == "MESH" for v in o.bound_box)
    for o in objs:
        if o.parent is None:
            o.location.z -= lo


def models() -> None:
    for name, pid in MODELS.items():
        sc = reset(transparent=True)
        bpy.ops.import_scene.gltf(filepath=str(ASSETS / "models" / pid / f"{pid}.gltf"))
        objs = list(bpy.context.scene.objects)
        objs = [o for o in objs if o.type in ("MESH", "EMPTY")]
        ground(objs)
        bpy.context.view_layer.update()
        shadow_catcher()
        fit_and_render(sc, [o for o in objs if o.type == "MESH"], OUT / "objects" / f"{name}.png")


# ----------------------------------------------------------------------------------------------- props
def mesh_object(name, make, loc=(0, 0, 0), rot=(0, 0, 0)):
    """A new object from a bmesh ``make(bm)`` fills, linked, active and selected, as ``bpy.ops.mesh.primitive_*_add``
    leaves one; but no operator: each operator call updates the whole scene before and after it, so with a
    thousand props in the scene adding the next one took a tenth of a second, and a map's props two minutes."""
    bm = bmesh.new()
    bm.loops.layers.uv.new("UVMap")
    make(bm)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    o.location, o.rotation_euler = loc, rot
    for other in bpy.context.selected_objects:
        other.select_set(False)
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    return o


def box(sx, sy, sz, loc, mat, rot=0.0):
    def make(bm):  # scale, turn and place baked into the mesh, the object at the origin: as transform_apply left it
        bmesh.ops.create_cube(bm, size=1, calc_uvs=True)
        bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
        bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(rot, 3, "Z"), verts=bm.verts)
        bmesh.ops.translate(bm, vec=loc, verts=bm.verts)
    o = mesh_object("Cube", make)
    o.data.materials.append(mat)
    bev = o.modifiers.new("bevel", "BEVEL")
    bev.width = min(sx, sy, sz) * 0.08
    bev.segments = 2
    return o


def cyl(r, h, loc, mat, verts=24, rot=(0, 0, 0)):
    o = mesh_object("Cylinder", lambda bm: bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=verts, radius1=r, radius2=r, depth=h, calc_uvs=True), loc, rot)
    o.data.materials.append(mat)
    return o


def stripes(name: str, a, b, width=0.25) -> bpy.types.Material:
    """Canvas in two colours, striped along x, with a little weave."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    bsdf = N["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.85
    tc, sep = N.new("ShaderNodeTexCoord"), N.new("ShaderNodeSeparateXYZ")
    L.new(tc.outputs["Object"], sep.inputs[0])
    math_n = N.new("ShaderNodeMath")
    math_n.operation = "MULTIPLY"
    math_n.inputs[1].default_value = 1 / width
    L.new(sep.outputs[0], math_n.inputs[0])
    fl = N.new("ShaderNodeMath")
    fl.operation = "PINGPONG"
    fl.inputs[1].default_value = 1.0
    L.new(math_n.outputs[0], fl.inputs[0])
    st = N.new("ShaderNodeMath")
    st.operation = "GREATER_THAN"
    st.inputs[1].default_value = 0.5
    L.new(fl.outputs[0], st.inputs[0])
    mix = N.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    L.new(st.outputs[0], mix.inputs[0])
    mix.inputs[6].default_value = (*a, 1)
    mix.inputs[7].default_value = (*b, 1)
    noise = N.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 60
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.15
    L.new(noise.outputs[0], bump.inputs["Height"])
    L.new(bump.outputs[0], bsdf.inputs["Normal"])
    L.new(mix.outputs[2], bsdf.inputs["Base Color"])
    return m


def colour(name, rgb, rough=0.6) -> bpy.types.Material:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    return m


def awning_roof(w, d, h, mat, pitch=26.0, sag=0.12):
    """A canvas roof peaked along its length, sagging between its poles, with a valance at each eave and a ridge
    pole: from above the fold and the sag show as light and shade."""
    trim = colour("trim", (0.22, 0.14, 0.07), 0.8)
    rise = d / 2 * math.tan(math.radians(pitch))
    objs = []
    for side in (-1, 1):
        me = bpy.data.meshes.new("awning")
        bm = bmesh.new()
        nx, ny = 18, 5
        vs = [[None] * (ny + 1) for _ in range(nx + 1)]
        for i in range(nx + 1):
            for j in range(ny + 1):
                t = j / ny  # 0 at the ridge, 1 at the eave
                z = h + rise * (1 - t) - sag * math.sin(math.pi * i / nx) * math.sin(math.pi * t)
                vs[i][j] = bm.verts.new((-w / 2 + w * i / nx, side * t * d / 2, z))
        for i in range(nx):
            for j in range(ny):
                q = (vs[i][j], vs[i + 1][j], vs[i + 1][j + 1], vs[i][j + 1])
                bm.faces.new(q if side > 0 else q[::-1])
        bm.to_mesh(me)
        for f in me.polygons:
            f.use_smooth = True
        o = bpy.data.objects.new("awning", me)
        bpy.context.scene.collection.objects.link(o)
        o.data.materials.append(mat)
        objs.append(o)
        objs.append(box(w, 0.03, 0.28, (0, side * d / 2, h - 0.12), mat))  # the valance
    objs.append(cyl(0.05, w + 0.15, (0, 0, h + rise + 0.03), trim, 8, (0, math.radians(90), 0)))  # ridge pole
    return objs


def produce_basket(kind: int = 0):
    """A wicker basket heaped with produce: apples, oranges or greens."""
    wicker = colour("wicker", (0.5, 0.36, 0.17), 0.9)
    nz = wicker.node_tree.nodes.new("ShaderNodeTexWave")
    nz.inputs["Scale"].default_value = 40
    bump = wicker.node_tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    wicker.node_tree.links.new(nz.outputs[1], bump.inputs["Height"])
    wicker.node_tree.links.new(bump.outputs[0], wicker.node_tree.nodes["Principled BSDF"].inputs["Normal"])
    fruit = [(0.62, 0.06, 0.04), (0.9, 0.45, 0.05), (0.28, 0.5, 0.12)][kind % 3]
    objs = [cyl(0.32, 0.28, (0, 0, 0.14), wicker, 20), cyl(0.34, 0.05, (0, 0, 0.28), wicker, 20)]
    rng = __import__("random").Random(kind)
    m = colour(f"fruit{kind}", fruit, 0.45)
    for _ in range(9):
        a, r = rng.uniform(0, 2 * math.pi), rng.uniform(0, 0.2)
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.075 if kind != 2 else 0.11,
                                             location=(r * math.cos(a), r * math.sin(a), 0.3 + rng.uniform(0, 0.06)),
                                             segments=10, ring_count=6)
        o = bpy.context.active_object
        o.data.materials.append(m)
        objs.append(o)
    return objs


def water_material():
    """Dark, glossy water with rings of ripples round the middle and a little chop."""
    m = bpy.data.materials.new("water")
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.02, 0.1, 0.12, 1)
    b.inputs["Roughness"].default_value = 0.04
    tc = N.new("ShaderNodeTexCoord")
    rings = N.new("ShaderNodeTexWave")
    rings.wave_type = "RINGS"
    rings.inputs["Scale"].default_value = 1.6
    rings.inputs["Distortion"].default_value = 1.5
    L.new(tc.outputs["Object"], rings.inputs["Vector"])
    chop = N.new("ShaderNodeTexNoise")
    chop.inputs["Scale"].default_value = 6
    add = N.new("ShaderNodeMath")
    add.operation = "ADD"
    L.new(rings.outputs["Fac"], add.inputs[0])
    L.new(chop.outputs["Fac"], add.inputs[1])
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    L.new(add.outputs[0], bump.inputs["Height"])
    L.new(bump.outputs[0], b.inputs["Normal"])
    return m


def stall(variant: str):
    wood = pbr("wood", "planks", 0)
    canvas = stripes(f"canvas_{variant}", *STRIPES[variant])
    objs = [box(2.4, 1.0, 0.08, (0, -0.2, 0.9), wood), box(2.4, 0.08, 0.9, (0, -0.68, 0.45), wood)]
    for x in (-1.15, 1.15):
        for y in (-0.7, 0.7):
            objs.append(box(0.08, 0.08, 2.2, (x, y, 1.1), wood))
    objs += awning_roof(2.7, 1.9, 2.2, canvas)
    goods = [colour("g1", (0.7, 0.15, 0.08)), colour("g2", (0.85, 0.6, 0.1)), colour("g3", (0.25, 0.45, 0.12)),
             colour("g4", (0.55, 0.35, 0.2))]
    for i in range(5):  # baskets of produce along the counter's front, peeping out from under the awning
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.16, location=(-0.9 + i * 0.45, -0.95, 0.95), segments=12, ring_count=8)
        o = bpy.context.active_object
        o.scale = (1, 1, 0.5)
        o.data.materials.append(goods[i % 4])
        objs.append(o)
    return objs


def cart():
    wood = pbr("wood", "planks", 0)
    iron = colour("iron", (0.08, 0.08, 0.09), 0.4)
    objs = [box(1.3, 2.2, 0.08, (0, 0, 0.75), wood)]
    for x in (-0.65, 0.65):
        objs.append(box(0.06, 2.2, 0.35, (x, 0, 0.95), wood))
    for y in (-1.1, 1.1):
        objs.append(box(1.3, 0.06, 0.35, (0, y, 0.95), wood))
    for x in (-0.78, 0.78):
        objs.append(cyl(0.55, 0.08, (x, -0.2, 0.55), wood, 20, (0, math.radians(90), 0)))
        objs.append(cyl(0.57, 0.04, (x * 1.02, -0.2, 0.55), iron, 20, (0, math.radians(90), 0)))
    for x in (-0.45, 0.45):
        objs.append(box(0.07, 1.8, 0.07, (x, 1.9, 0.55), wood, 0))
    for i, c in enumerate(((0.6, 0.5, 0.3), (0.5, 0.42, 0.25))):  # sacks
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=(-0.3 + i * 0.6, -0.4, 1.0), segments=12, ring_count=8)
        o = bpy.context.active_object
        o.scale = (1, 1.3, 0.6)
        o.data.materials.append(colour(f"sack{i}", c, 0.95))
        objs.append(o)
    return objs


def fountain():
    stone = pbr("stone", "flagstone", 0)
    water = water_material()
    objs = [cyl(2.4, 0.55, (0, 0, 0.275), stone, 8), cyl(2.1, 0.5, (0, 0, 0.32), water, 8),
            cyl(0.35, 1.5, (0, 0, 0.75), stone, 12), cyl(0.9, 0.18, (0, 0, 1.5), stone, 16),
            cyl(0.75, 0.1, (0, 0, 1.56), water, 16), cyl(0.18, 0.6, (0, 0, 1.85), stone, 12)]
    return objs


def shop_awning(variant: str):
    """A shop front's awning, sloping out from a wall (the wall on the north edge)."""
    canvas = stripes(f"shop_{variant}", *STRIPES[variant], width=0.3)
    wood = pbr("wood", "planks", 0)
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -0.6, 2.4))
    o = bpy.context.active_object
    o.scale = (3.0, 1.3, 1)
    o.rotation_euler = (math.radians(-18), 0, 0)
    bpy.ops.object.transform_apply(scale=True, rotation=True)
    o.modifiers.new("thick", "SOLIDIFY").thickness = 0.02
    o.data.materials.append(canvas)
    return [o, box(3.0, 0.06, 0.06, (0, -1.22, 2.2), wood)]


def props() -> None:
    builds = {f"market_stall_{v}": (lambda v=v: stall(v)) for v in STRIPES}
    builds.update({"cart": cart, "fountain": fountain})
    builds.update({f"shop_awning_{v}": (lambda v=v: shop_awning(v)) for v in ("a", "b", "c")})
    for name, build in builds.items():
        sc = reset(transparent=True)
        objs = build()
        bpy.context.view_layer.update()
        shadow_catcher()
        fit_and_render(sc, objs, OUT / "objects" / f"{name}.png")


if "materials" in WHAT:
    materials()
if "models" in WHAT:
    models()
if "props" in WHAT:
    props()
