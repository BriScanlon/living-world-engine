"""Prototype 2: a whole battle map built as one 3D scene in Blender and rendered top-down on the GPU.

    blender -b -P scene.py -- <assets dir> <out png> [scale 0-1]

One sun and one sky light everything, so shadows agree; buildings have real gabled roofs with eaves and chimneys,
shop awnings hang off their fronts, the square and streets have true relief. 40 x 28 five-foot squares at 140 px a
square (the VTT's own scale): 5600 x 3920 px at scale 1.
"""
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
ROOT, OUT_PNG = Path(argv[0]), Path(argv[1])
SCALE = float(argv[2]) if len(argv) > 2 else 1.0
sys.argv = [sys.argv[0], "--", str(ROOT), str(ROOT / "pack"), "none"]  # load render.py's helpers, run nothing
exec(compile((ROOT / "render.py").read_text(encoding="utf-8"), "render.py", "exec"))

W, H, PX = 40, 28, 140
rnd = random.Random(11)


def at(sx, sy, z=0.0):
    """Squares (x right, y down from the top-left) to metres (x east, y north, origin at the centre)."""
    return ((sx - W / 2) * SQ, (H / 2 - sy) * SQ, z)


def join(objs, name):
    bpy.ops.object.select_all(action="DESELECT")
    meshes = [o for o in objs if o.type == "MESH"]
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = name
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return o


def place(template, sx, sy, rot=0.0, z=0.0):
    o = template.copy()  # shares the mesh: cheap
    bpy.context.scene.collection.objects.link(o)
    o.location = at(sx, sy, z)
    o.rotation_euler = (0, 0, math.radians(rot))
    o.hide_render = False
    return o


def template(objs, name):
    o = join(objs, name)
    o.location = (0, 0, 0)
    o.hide_render = True
    return o


def gltf(pid):
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(ASSETS / "models" / pid / f"{pid}.gltf"))
    new = [o for o in bpy.context.scene.objects if o not in before]
    bpy.context.view_layer.update()
    for o in new:  # unparent, keeping where they are, so the parts can be joined
        if o.parent:
            mw = o.matrix_world.copy()
            o.parent = None
            o.matrix_world = mw
    empties = [o for o in new if o.type == "EMPTY"]
    t = template(new, pid)
    for o in empties:
        bpy.data.objects.remove(o)
    lo = min(v.co.z for v in t.data.vertices)
    for v in t.data.vertices:
        v.co.z -= lo
    return t


def gable(x0, y0, x1, y1, height, pitch, roof_mat, wall_mat):
    """A house: walls up to ``height``, then a roof with eaves overhanging 0.4 m and its ridge along the longer side."""
    (ax, ay, _), (bx, by, _) = at(x0, y0), at(x1, y1)
    lo_x, hi_x, lo_y, hi_y = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
    walls = box(hi_x - lo_x, hi_y - lo_y, height, ((lo_x + hi_x) / 2, (lo_y + hi_y) / 2, height / 2), wall_mat)
    o, along_x = 0.4, (hi_x - lo_x) >= (hi_y - lo_y)
    span = (hi_y - lo_y) if along_x else (hi_x - lo_x)
    rise = span / 2 * math.tan(math.radians(pitch))
    me = bpy.data.meshes.new("roof")
    bm = bmesh.new()
    if along_x:
        ym = (lo_y + hi_y) / 2
        p = [(lo_x - o, lo_y - o, height), (hi_x + o, lo_y - o, height), (hi_x + o, hi_y + o, height),
             (lo_x - o, hi_y + o, height), (lo_x - o, ym, height + rise), (hi_x + o, ym, height + rise)]
        faces = [(0, 1, 5, 4), (3, 4, 5, 2), (0, 4, 3), (1, 2, 5)]
    else:
        xm = (lo_x + hi_x) / 2
        p = [(lo_x - o, lo_y - o, height), (hi_x + o, lo_y - o, height), (hi_x + o, hi_y + o, height),
             (lo_x - o, hi_y + o, height), (xm, lo_y - o, height + rise), (xm, hi_y + o, height + rise)]
        faces = [(0, 4, 5, 3), (1, 2, 5, 4), (0, 1, 4), (3, 5, 2)]
    vs = [bm.verts.new(v) for v in p]
    for f in faces:
        bm.faces.new([vs[i] for i in f])
    bm.to_mesh(me)
    roof = bpy.data.objects.new("roof", me)
    bpy.context.scene.collection.objects.link(roof)
    roof.data.materials.append(roof_mat)
    roof.modifiers.new("thick", "SOLIDIFY").thickness = 0.15
    out = [walls, roof]
    for _ in range(rnd.choice([0, 1, 1, 2])):  # chimneys
        cx, cy = rnd.uniform(lo_x + 1, hi_x - 1), rnd.uniform(lo_y + 1, hi_y - 1)
        out.append(box(0.6, 0.6, rise + 1.2, (cx, cy, height + (rise + 1.2) / 2), CHIMNEY))
    return out, (lo_x, lo_y, hi_x, hi_y), along_x


def ground_patch(x0, y0, x1, y1, mat, z, subdiv=7):
    (ax, ay, _), (bx, by, _) = at(x0, y0), at(x1, y1)
    return plane(abs(bx - ax), abs(by - ay), mat, subdiv, ((ax + bx) / 2, (ay + by) / 2, z))


def build():
    sc = reset(transparent=False)
    sc.cycles.samples = 64
    # the ground: cobbled streets, a flagstone square raised a kerb's height, earth lanes
    ground_patch(-1, -1, W + 1, H + 1, pbr("cobbles", "cobbles", 0.04), 0, 9)
    ground_patch(6, 6.5, 34, 21.5, pbr("flagstone", "flagstone", 0.06, mult=3.0), 0.06, 9)
    dirt = pbr("dirt", "dirt", 0.02)
    for x0, y0, x1, y1 in [(8, 0, 9, 5), (31, 0, 32, 5), (16, 23, 18, 28), (32, 23, 33, 28)]:
        ground_patch(x0, y0, x1, y1, dirt, 0.03, 6)
    # houses on the north and south of the square
    roofs = {"roof_clay": pbr("roof_clay", "roof_clay", 0.02), "roof_slate": pbr("roof_slate", "roof_slate", 0.02),
             "thatch": pbr("thatch", "thatch", 0.04, mult=2.5)}
    plaster = colour("plaster", (0.62, 0.55, 0.45), 0.9)
    global CHIMNEY
    CHIMNEY = pbr("chimney", "brick", 0)
    stone = pbr("stone", "stone_wall", 0)
    north = [(1, 0, 8, 5, "roof_clay"), (9, 0, 15, 4.5, "roof_slate"), (17, 0, 24, 5, "roof_clay"),
             (25, 0, 31, 4.5, "thatch"), (32, 0, 39, 5, "roof_slate")]
    south = [(1, 23, 8, 28, "roof_slate"), (9, 23.5, 16, 28, "roof_clay"), (18, 23, 24, 28, "thatch"),
             (26, 23.5, 32, 28, "roof_clay"), (33, 23, 39, 28, "roof_slate")]
    awnings = [template(shop_awning(v), f"awning_{v}") for v in ("a", "b", "c")]
    for row, face in ((north, "south"), (south, "north")):
        for x0, y0, x1, y1, m in row:
            gable(x0, y0, x1, y1, rnd.uniform(4.5, 6.5), rnd.uniform(32, 42), roofs[m], rnd.choice([plaster, stone]))
            # a shop awning on the front facing the square (the template's wall is on its north edge)
            front_y = y1 if face == "south" else y0
            place(rnd.choice(awnings), (x0 + x1) / 2, front_y + (0.05 if face == "south" else -0.05),
                  rot=0 if face == "south" else 180)
    # the square: a fountain, stalls round it, carts, benches, goods and clutter
    place(template(fountain(), "fountain"), 20, 14, z=0.06)
    stalls = [template(stall(v), f"stall_{v}") for v in STRIPES]
    for i, (dx, dy, r) in enumerate([(-8, -4, 10), (-2, -5.5, -5), (5, -4.5, 8), (8.5, 1, 95), (4, 5.5, 185),
                                     (-3, 5.5, 172), (-8.5, 3, 85)]):
        place(stalls[i % len(stalls)], 20 + dx, 14 + dy, rot=r, z=0.06)
    c = template(cart(), "cart")
    place(c, 12, 9.5, rot=25, z=0.06)
    place(c, 30, 19, rot=-110, z=0.06)
    kinds = {k: gltf(v) for k, v in {"crate": "wooden_crate_01", "crate2": "wooden_crate_02", "barrel": "wine_barrel_01",
                                     "barrel2": "barrel_03", "barrels": "wooden_barrels_01", "basket": "wicker_basket_01",
                                     "bucket": "wooden_bucket_01", "bench": "painted_wooden_bench",
                                     "lantern": "wooden_lantern_01", "chest": "treasure_chest"}.items()}
    place(kinds["bench"], 16.3, 14, rot=90, z=0.06)
    place(kinds["bench"], 23.7, 14, rot=-90, z=0.06)
    for i in range(34):  # goods by the stalls and along the shop fronts
        k = rnd.choice(["crate", "crate2", "barrel", "barrel2", "barrels", "basket", "bucket", "crate", "barrel"])
        if i < 18:
            x, y = 20 + rnd.uniform(-11, 11), 14 + rnd.uniform(-7, 7)
            if abs(x - 20) < 3.8 and abs(y - 14) < 3.8:
                continue
            z = 0.06
        else:
            x, y, z = rnd.uniform(2, 38), rnd.choice([rnd.uniform(5.6, 6.2), rnd.uniform(21.8, 22.4)]), 0
        place(kinds[k], x, y, rot=rnd.uniform(0, 360), z=z)
    # frame the whole map
    frame(sc, W * SQ, H * SQ)
    sc.render.resolution_x, sc.render.resolution_y = round(W * PX * SCALE), round(H * PX * SCALE)
    render(sc, OUT_PNG)


build()
