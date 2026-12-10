"""Prototype 3: the market square filled like a market, worn, and lit by day or by evening.

    blender -b -P scene3.py -- <assets dir> <out png> <scale 0-1> <day|evening>

Builds on scene.py's helpers (the houses, the ground, placing props). Stalls stand in rows with their goods round
them; shop fronts get doorsteps and lanterns; trees stand in planters; lamp posts at the corners. The paving has grime
in blotches, the cobbles puddles, the slate roofs moss, and the thatch is straw again. "evening" lights the lanterns
and doorways under a low, red sun.
"""
import math
import random
import sys
from pathlib import Path

import bpy

_argv = sys.argv[sys.argv.index("--") + 1:]
MODE = _argv[3] if len(_argv) > 3 else "day"
STYLE = _argv[4] if len(_argv) > 4 else "render"  # "drawn": ink outlines round everything standing up
_src = (Path(_argv[0]) / "scene.py").read_text(encoding="utf-8").replace("\nbuild()\n", "\n")
exec(compile(_src, "scene.py", "exec"))  # at, join, place, template, gltf, gable, ground_patch, render.py's helpers
rnd = random.Random(23)
PROP, STALL = 1.35, 1.3  # props and stalls drawn bigger than life
LIGHTS: list = []  # (x, y, z, kind) where evening puts a light


def emissive(name, rgb, strength):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Emission Color"].default_value = (*rgb, 1)
    b.inputs["Emission Strength"].default_value = strength
    return m


def leaves(name, rgb):
    """Foliage: fine leaf-sized bump and light/dark leaf clumps, little shine; a coarse bump reads as rock once painted."""
    m = colour(name, rgb, 0.85)
    N, L = m.node_tree.nodes, m.node_tree.links
    bsdf = N["Principled BSDF"]
    bsdf.inputs["Specular IOR Level"].default_value = 0.15
    nz = N.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 38
    nz.inputs["Detail"].default_value = 4
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    L.new(nz.outputs[0], bump.inputs["Height"])
    L.new(bump.outputs[0], bsdf.inputs["Normal"])
    clump = N.new("ShaderNodeTexVoronoi")
    clump.inputs["Scale"].default_value = 6
    mix = N.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    L.new(clump.outputs["Distance"], mix.inputs[0])
    mix.inputs[6].default_value = (rgb[0] * 1.35, rgb[1] * 1.3, rgb[2] * 0.9, 1)  # sunlit leaf tips
    mix.inputs[7].default_value = (rgb[0] * 0.6, rgb[1] * 0.7, rgb[2] * 0.6, 1)  # shade between clumps
    L.new(mix.outputs[2], bsdf.inputs["Base Color"])
    return m


def blob(r, loc, mat, squash=0.6, segs=14):
    o = mesh_object("Sphere", lambda bm: bmesh.ops.create_uvsphere(
        bm, u_segments=segs, v_segments=segs // 2, radius=r, calc_uvs=True), loc)  # render.py's: no operator
    o.scale = (1, 1, squash)
    o.data.materials.append(mat)
    return o


def tree():
    bark = colour("bark", (0.22, 0.15, 0.09), 0.9)
    green = leaves("leaves", (0.16, 0.3, 0.09))
    green2 = leaves("leaves2", (0.24, 0.36, 0.11))
    objs = [cyl(0.25, 3.0, (0, 0, 1.5), bark, 10)]
    for i in range(9):
        a, d = rnd.uniform(0, 2 * math.pi), rnd.uniform(0, 1.6)
        objs.append(blob(rnd.uniform(1.0, 1.6), (d * math.cos(a), d * math.sin(a), 3.4 + rnd.uniform(-0.3, 0.6)),
                         green if i % 2 else green2, 0.7))
    return objs


def planter():
    wood = pbr("wood_p", "planks", 0)
    soil = colour("soil", (0.12, 0.08, 0.05), 1.0)
    return [box(1.6, 1.6, 0.5, (0, 0, 0.25), wood), box(1.45, 1.45, 0.05, (0, 0, 0.5), soil)]


def lamp_post():
    iron = colour("iron", (0.05, 0.05, 0.05), 0.4)
    if MODE == "evening":  # pure glow, no surface for the lamp's own light to blow out to white
        glass = bpy.data.materials.new("lamp_glass")
        glass.use_nodes = True
        N = glass.node_tree.nodes
        N.remove(N["Principled BSDF"])
        em = N.new("ShaderNodeEmission")
        em.inputs["Color"].default_value, em.inputs["Strength"].default_value = (1.0, 0.45, 0.12, 1), 1.1
        glass.node_tree.links.new(em.outputs[0], N["Material Output"].inputs["Surface"])
    else:
        glass = colour("lamp_glass", (0.35, 0.3, 0.2), 0.2)
    # no cap: from above the references show a lamp as its glowing glass (a cap over it rendered as a white square)
    return [cyl(0.07, 3.1, (0, 0, 1.55), iron, 8), box(0.4, 0.4, 0.45, (0, 0, 3.35), glass),
            box(0.46, 0.46, 0.05, (0, 0, 3.1), iron)]


def table_goods():
    wood = pbr("wood_t", "planks", 0)
    objs = [box(1.8, 0.8, 0.06, (0, 0, 0.8), wood)]
    for x in (-0.8, 0.8):
        for y in (-0.33, 0.33):
            objs.append(box(0.06, 0.06, 0.8, (x, y, 0.4), wood))
    palette = [(0.75, 0.2, 0.08), (0.85, 0.65, 0.12), (0.3, 0.5, 0.12), (0.5, 0.3, 0.55), (0.9, 0.85, 0.7)]
    for i in range(7):
        c = colour(f"good{i}", palette[i % len(palette)], 0.7)
        if i % 3 == 0:
            objs.append(box(0.32, 0.24, 0.12, (-0.7 + i * 0.23, rnd.uniform(-0.2, 0.2), 0.9), c))
        else:
            objs.append(blob(0.13, (-0.7 + i * 0.23, rnd.uniform(-0.2, 0.2), 0.92), c, 0.6, 10))
    return objs


def sacks():
    out = []
    for i in range(3):
        out.append(blob(0.32, (i * 0.45 - 0.45, rnd.uniform(-0.1, 0.1), 0.25),
                        colour(f"sack{i}", (0.62, 0.52, 0.34), 0.95), 0.75, 12))
    return out


def doorstep():
    return [box(1.4, 0.7, 0.15, (0, 0, 0.075), pbr("step", "flagstone", 0))]


def well():
    stone = pbr("well_stone", "stone_wall", 0)
    wood = pbr("wood_w", "planks", 0)
    dark = colour("well_dark", (0.01, 0.01, 0.015), 0.9)
    roofm = pbr("well_roof", "roof_clay", 0)
    objs = [cyl(1.0, 0.9, (0, 0, 0.45), stone, 16), cyl(0.75, 0.05, (0, 0, 0.9), dark, 16)]
    for x in (-0.9, 0.9):
        objs.append(box(0.12, 0.12, 2.4, (x, 0, 1.2), wood))
    objs.append(box(2.0, 0.08, 0.08, (0, 0, 2.2), wood))
    for side in (-1, 1):
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, side * 0.45, 2.55))
        o = bpy.context.active_object
        o.scale = (2.3, 1.0, 1)
        o.rotation_euler = (side * math.radians(30), 0, 0)
        bpy.ops.object.transform_apply(scale=True, rotation=True)
        o.data.materials.append(roofm)
        objs.append(o)
    return objs


def light(sx, sy, z, kind):
    if MODE != "evening":
        return
    x, y, _ = at(sx, sy)
    if kind == "lamp":
        x += 0.3  # beside the post, under the head: inside either, its light is trapped
    if kind == "door":  # warm light spilling out of a doorway
        d = bpy.data.lights.new("door", "AREA")
        d.energy, d.size = 260, 1.4
    else:
        d = bpy.data.lights.new("lamp", "POINT")
        d.energy, d.shadow_soft_size = (380, 0.15) if kind == "lamp" else (110, 0.1)
    d.color = (1.0, 0.62, 0.3)
    o = bpy.data.objects.new(d.name, d)
    o.location = (x, y, z)
    o.visible_camera = False  # the lamp is the light: don't draw the light itself as a white square
    bpy.context.scene.collection.objects.link(o)


def light_and_sky(sc):
    sun = bpy.data.objects["sun"]
    bg = sc.world.node_tree.nodes["Background"]
    if MODE == "evening":  # as the references do night: cool blue moonlight, so the warm lamps stand out against it
        # night is a colour, not darkness: the ground stays readable, as on the references' night maps
        sun.data.energy, sun.data.color = 0.95, (0.55, 0.68, 1.0)
        sun.rotation_euler = (math.radians(40), 0, math.radians(-128))
        bg.inputs[0].default_value, bg.inputs[1].default_value = (0.1, 0.15, 0.32, 1), 0.85
    else:  # light from the top left, and less sky fill, so a roof's two slopes read as light and dark
        # a high sun (as the references light theirs): short shadows that don't swallow the map,
        # filled by a bluer sky so shade reads cool against warm light
        sun.data.energy, sun.data.color = 3.4, (1.0, 0.88, 0.72)
        sun.rotation_euler = (math.radians(36), 0, math.radians(-128))
        bg.inputs[0].default_value, bg.inputs[1].default_value = (0.5, 0.62, 0.95, 1), 0.46


def build3():
    global CHIMNEY
    sc = reset(transparent=False)
    sc.cycles.samples = 96 if MODE == "evening" else 64
    sc.cycles.use_auto_tile, sc.cycles.tile_size = True, 1024  # smaller tiles: less memory at full size
    light_and_sky(sc)
    CHIMNEY = pbr("chimney", "brick", 0)
    global RIDGE
    RIDGE = colour("ridge", (0.1, 0.07, 0.05), 0.8)
    # ground: puddled cobbles, grimy flagstones, earth lanes
    flat = [ground_patch(-1, -1, W + 1, H + 1, pbr("cobbles", "cobbles", 0.04, mult=1.3, grime=0.55, puddles=0.9), 0, 8)]
    flat += [ground_patch(6, 6.5, 34, 21.5, pbr("flagstone", "flagstone", 0.06, mult=3.0, grime=0.6,
                                       grime_colour=(0.1, 0.09, 0.07)), 0.06, 8)]
    dirt = pbr("dirt", "dirt", 0.02, grime=0.4)
    for x0, y0, x1, y1 in [(8, 0, 9, 5), (31, 0, 32, 5), (16, 23, 18, 28), (32, 23, 33, 28)]:
        flat.append(ground_patch(x0, y0, x1, y1, dirt, 0.03, 6))
    # the square designed, as the references lay theirs out: a kerb round it, cobbled paths crossing it, and a ring
    # of darker paving round the fountain
    kerb = pbr("kerb", "stone_wall", 0, mult=0.6, tint=(0.8, 0.78, 0.74), gain=1.2)
    for x0, y0, x1, y1 in [(5.6, 6.1, 34.4, 6.5), (5.6, 21.5, 34.4, 21.9), (5.6, 6.5, 6.0, 21.5), (34.0, 6.5, 34.4, 21.5)]:
        (ax, ay, _), (bx, by, _) = at(x0, y0), at(x1, y1)
        flat.append(box(abs(bx - ax), abs(by - ay), 0.14, ((ax + bx) / 2, (ay + by) / 2, 0.07), kerb))
    path = pbr("path", "cobbles", 0, mult=0.9, grime=0.5, tint=(0.85, 0.8, 0.72), gain=1.1)
    for x0, y0, x1, y1 in [(6, 12.9, 34, 15.1), (18.9, 6.5, 21.1, 21.5)]:
        flat.append(ground_patch(x0, y0, x1, y1, path, 0.065, 0))
    ringm = pbr("ring", "flagstone", 0, mult=1.6, tint=(0.75, 0.7, 0.66), grime=0.4)
    cx_, cy_, _ = at(20, 14)
    flat.append(cyl(5.2, 0.02, (cx_, cy_, 0.075), ringm, 48))
    flat.append(cyl(5.4, 0.015, (cx_, cy_, 0.07), kerb, 48))
    # houses, weathered
    roofs = {"roof_clay": pbr("roof_clay", "roof_clay", 0.02, grime=0.35),
             "roof_slate": pbr("roof_slate", "roof_slate", 0.02, grime=0.7, grime_colour=(0.12, 0.16, 0.06)),
             "thatch": pbr("thatch", "thatch", 0.04, mult=2.5, tint=(1.0, 0.8, 0.48), gain=2.3, grime=0.4)}
    plaster = colour("plaster", (0.62, 0.55, 0.45), 0.9)
    stone = pbr("stone", "stone_wall", 0)
    north = [(1, 0, 8, 5, "roof_clay"), (9, 0, 15, 4.5, "roof_slate"), (17, 0, 24, 5, "roof_clay"),
             (25, 0, 31, 4.5, "thatch"), (32, 0, 39, 5, "roof_slate")]
    south = [(1, 23, 8, 28, "roof_slate"), (9, 23.5, 16, 28, "roof_clay"), (18, 23, 24, 28, "thatch"),
             (26, 23.5, 32, 28, "roof_clay"), (33, 23, 39, 28, "roof_slate")]
    awnings = [template(shop_awning(v), f"awning_{v}") for v in ("a", "b", "c")]
    step = template(doorstep(), "doorstep")
    kinds = {k: gltf(v) for k, v in {"crate": "wooden_crate_01", "crate2": "wooden_crate_02", "barrel": "wine_barrel_01",
                                     "barrel2": "barrel_03", "barrels": "wooden_barrels_01", "basket": "wicker_basket_01",
                                     "bucket": "wooden_bucket_01", "bench": "painted_wooden_bench",
                                     "lantern": "wooden_lantern_01", "stool": "wooden_stool_01"}.items()}
    baskets = [template(produce_basket(k), f"basket{k}") for k in range(3)]
    for t in list(kinds.values()) + baskets:  # bigger than life, as drawn maps show props: readable next to a token
        t.scale = (PROP,) * 3
    for row, face in ((north, "south"), (south, "north")):
        for x0, y0, x1, y1, m in row:
            hgt, pitch, wall = rnd.uniform(4.5, 6.5), rnd.uniform(32, 42), rnd.choice([plaster, stone])
            gable(x0, y0, x1, y1, hgt, pitch, roofs[m], wall)
            # a ridge cap along the top and dormers on the slope facing the square, so each roof has a shape
            rise = (y1 - y0) * SQ / 2 * math.tan(math.radians(pitch))
            (ax, _, _), (bx, _, _) = at(x0, 0), at(x1, 0)
            _, ym, _ = at(0, (y0 + y1) / 2)
            box(abs(bx - ax) + 0.8, 0.32, 0.22, ((ax + bx) / 2, ym, hgt + rise + 0.05), RIDGE)
            front_edge = y1 if face == "south" else y0
            inward = -1 if face == "south" else 1
            for k in range(rnd.choice([0, 1, 2, 2])):
                dx = x0 + (x1 - x0) * (k + 1) / (3 if k < 2 else 4) + rnd.uniform(-0.4, 0.4)
                fy, by_ = front_edge + inward * 0.9, (y0 + y1) / 2
                parts, _, _ = gable(dx - 0.55, min(fy, by_), dx + 0.55, max(fy, by_), hgt + rise * 0.42, 45, roofs[m], wall)
                for extra in parts[2:]:  # a dormer has no chimney of its own
                    bpy.data.objects.remove(extra)
            mid = (x0 + x1) / 2
            front = y1 if face == "south" else y0
            out = 1 if face == "south" else -1  # towards the square
            place(rnd.choice(awnings), mid, front + 0.05 * out, rot=0 if face == "south" else 180)
            door_x = mid + rnd.choice([-1.6, 1.6])
            place(step, door_x, front + 0.35 * out, rot=0 if face == "south" else 180)
            place(kinds["lantern"], door_x + 0.7, front + 0.25 * out, z=0)
            light(door_x, front + 0.6 * out, 2.2, "door")
            for k in rnd.sample(["barrel", "crate", "crate2", "bucket", "barrel2"], 2):  # by the shop front
                place(kinds[k], mid + rnd.uniform(-2.8, 2.8), front + rnd.uniform(0.35, 0.9) * out, rot=rnd.uniform(0, 360))
    # the square: fountain, benches, a well, trees in planters, lamp posts at the corners
    place(template(fountain(), "fountain"), 20, 14, z=0.06)
    for dx, dy, r in ((0, -3.1, 0), (0, 3.1, 180), (-3.3, 0, 90), (3.3, 0, -90)):
        place(kinds["bench"], 20 + dx, 14 + dy, rot=r, z=0.06)
    place(template(well(), "well"), 30.5, 15.5, z=0.06)
    pl, tr = template(planter(), "planter"), template(tree(), "tree")
    for x, y in ((7.6, 8.0), (32.4, 20.0)):
        place(pl, x, y, z=0.06)
        place(tr, x, y, rot=rnd.uniform(0, 360), z=0.5)
    lp = template(lamp_post(), "lamp_post")
    for x, y in ((6.6, 7.1), (33.4, 7.1), (6.6, 20.9), (33.4, 20.9), (20, 6.9), (20, 21.1)):
        place(lp, x, y, z=0.06)
        light(x, y, 2.9, "lamp")  # under the glass: inside the head its light is trapped
    # stalls in rows facing the walkways, each with its goods round it
    stalls = [template(stall(v), f"stall_{v}") for v in STRIPES]
    tables = template(table_goods(), "table_goods")
    for t in stalls + [tables]:
        t.scale = (STALL,) * 3
    spots = [(x, 9.3, 0) for x in (9.5, 13.5, 17.5, 22.5, 26.5)] + [(x, 18.7, 180) for x in (9.5, 13.5, 26.5, 30.5)] \
        + [(8.6, 13.0, -90), (8.6, 16.2, -90), (31.6, 11.5, 90)]
    def heap(hx, hy, n, z=0.06, spread=0.9):
        """Goods piled together, as the references cluster them: crates (some stacked), barrels, sacks, baskets."""
        for _ in range(n):
            k = rnd.choice(["crate", "crate", "crate2", "barrel", "barrel2", "bucket", "basket"])
            gx, gy = hx + rnd.uniform(-spread, spread), hy + rnd.uniform(-spread, spread)
            place(kinds[k], gx, gy, rot=rnd.uniform(0, 360), z=z)
            if k.startswith("crate") and rnd.random() < 0.35:
                place(kinds["crate2"], gx, gy, rot=rnd.uniform(0, 360), z=z + 0.55 * PROP)
        if rnd.random() < 0.6:
            place(sk, hx + rnd.uniform(-spread, spread), hy + rnd.uniform(-spread, spread), rot=rnd.uniform(0, 360), z=z)

    sk = template(sacks(), "sacks")
    sk.scale = (PROP,) * 3
    # stalls off the grid: each nudged and turned a little, as a market grows rather than is laid out
    spots = [(x + rnd.uniform(-0.9, 0.9), y + rnd.uniform(-0.7, 0.7), r) for x, y, r in spots]
    for i, (x, y, r) in enumerate(spots):
        r += rnd.uniform(-14, 14)
        place(stalls[i % len(stalls)], x, y, rot=r, z=0.06)
        a = math.radians(r)
        bx, by = -math.sin(a) * 1.6, math.cos(a) * 1.6  # behind the stall (the side away from its counter), in squares
        heap(x + bx / SQ * 1.0 + rnd.uniform(-0.5, 0.5), y - by / SQ, rnd.randint(3, 6))
    for hx, hy in ((11.0, 15.0), (24.5, 9.0), (28.5, 19.6), (17.0, 19.8), (6.8, 11.0), (34.0, 16.5), (23.0, 18.0)):
        heap(hx, hy, rnd.randint(4, 8), spread=1.1)  # goods waiting about the square
        light(x, y, 1.9, "stall")  # a lantern under the awning
        back = -1 if r == 0 else 1 if r == 180 else 0
        side = 1 if r == -90 else -1 if r == 90 else 0
        place(kinds[rnd.choice(["crate", "crate2"])], x + 1.25, y + 0.25 * back, rot=rnd.uniform(0, 30), z=0.06)
        if rnd.random() < 0.6:  # a second crate stacked on it
            place(kinds["crate2"], x + 1.25, y + 0.25 * back, rot=rnd.uniform(20, 70), z=0.6 * PROP)
        place(rnd.choice(baskets), x + rnd.uniform(-0.6, 0.6) - 0.9 * side, y - 1.0 * back, rot=rnd.uniform(0, 360), z=0.06)
        if rnd.random() < 0.5:
            place(rnd.choice(baskets), x + rnd.uniform(-0.9, 0.9) - 0.9 * side, y - 1.0 * back, rot=rnd.uniform(0, 360), z=0.06)
        place(kinds[rnd.choice(["barrel", "barrel2"])], x - 1.2, y + 0.6 * back + 0.6 * side, rot=rnd.uniform(0, 360), z=0.06)
        if rnd.random() < 0.5:
            place(kinds["stool"], x + 0.4, y + 0.9 * back, rot=rnd.uniform(0, 360), z=0.06)
    for x, y, r in ((12, 12.5, 5), (27, 16.2, -8), (15, 17.0, 90)):
        place(tables, x, y, rot=r, z=0.06)
        place(sk, x + 1.3, y + 0.6, rot=rnd.uniform(0, 360), z=0.06)
    c = template(cart(), "cart")
    place(c, 3.8, 13.8, rot=95)
    place(sk, 3.6, 16.2, rot=20)
    place(c, 36.4, 12.5, rot=-80, z=0)
    place(kinds["barrel"], 36.2, 15.2, rot=30)
    place(kinds["barrel2"], 36.9, 15.6, rot=80)
    if STYLE == "drawn":
        ink(sc, flat)
    frame(sc, W * SQ, H * SQ)
    sc.render.resolution_x, sc.render.resolution_y = round(W * PX * SCALE), round(H * PX * SCALE)
    render(sc, OUT_PNG)


# drawn ground, by material name: (base colour, stone size in metres, how irregular)
DRAWN_STONE = {"cobbles": ((0.36, 0.3, 0.24), 0.3, 0.9), "path": ((0.42, 0.35, 0.26), 0.3, 0.9),
               "flagstone": ((0.46, 0.41, 0.35), 0.8, 0.55), "ring": ((0.4, 0.35, 0.3), 0.62, 0.6),
               "kerb": ((0.52, 0.47, 0.4), 0.4, 0.3), "pavement": ((0.48, 0.43, 0.36), 0.7, 0.5),
               "coping": ((0.52, 0.48, 0.42), 0.55, 0.3), "town": ((0.36, 0.3, 0.24), 0.3, 0.9)}
# warm browns and greys, measured by eye against the references' cobbles and flags (ours were pale and grey)


def drawn_stone(name, rgb, size, irregular, ink=True):
    """Ground drawn stone by stone, as the hand-inked reference does it: each stone its own shade, darker towards its
    rim so it looks gently domed, and a dark ink line between stones. Voronoi cells, their edges wobbled by noise."""
    m = bpy.data.materials.new(f"drawn_{name}")
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    b.inputs["Roughness"].default_value = 0.9
    tc = N.new("ShaderNodeTexCoord")
    wob = N.new("ShaderNodeTexNoise")
    wob.inputs["Scale"].default_value = 1.6 / size
    L.new(tc.outputs["Object"], wob.inputs["Vector"])
    shift = N.new("ShaderNodeVectorMath")
    shift.operation = "MULTIPLY_ADD"
    L.new(wob.outputs["Color"], shift.inputs[0])
    shift.inputs[1].default_value = (0.35 * size * irregular,) * 3
    L.new(tc.outputs["Object"], shift.inputs[2])
    cells, edge = N.new("ShaderNodeTexVoronoi"), N.new("ShaderNodeTexVoronoi")
    edge.feature = "DISTANCE_TO_EDGE"
    for v in (cells, edge):
        v.inputs["Scale"].default_value = 1 / size
        v.inputs["Randomness"].default_value = 0.4 + 0.6 * irregular
        L.new(shift.outputs[0], v.inputs["Vector"])
    # a shade per stone: the cell's random colour, pulled most of the way to grey and lifted round the base colour
    grey = N.new("ShaderNodeRGBToBW")
    L.new(cells.outputs["Color"], grey.inputs[0])
    var = N.new("ShaderNodeMapRange")
    var.inputs["To Min"].default_value, var.inputs["To Max"].default_value = 0.8, 1.15
    L.new(grey.outputs[0], var.inputs["Value"])
    base = N.new("ShaderNodeMix")
    base.data_type, base.blend_type = "RGBA", "MULTIPLY"
    base.inputs[0].default_value = 1.0
    base.inputs[6].default_value = (*rgb, 1)
    L.new(var.outputs["Result"], base.inputs[7])
    dome = N.new("ShaderNodeMapRange")  # 0.72 at the rim, 1 a little way in
    dome.inputs["From Min"].default_value, dome.inputs["From Max"].default_value = 0.03, 0.22
    dome.inputs["To Min"].default_value, dome.inputs["To Max"].default_value = 0.72, 1.0
    L.new(edge.outputs["Distance"], dome.inputs["Value"])
    shaded = N.new("ShaderNodeMix")
    shaded.data_type, shaded.blend_type = "RGBA", "MULTIPLY"
    shaded.inputs[0].default_value = 1.0
    L.new(base.outputs[2], shaded.inputs[6])
    L.new(dome.outputs["Result"], shaded.inputs[7])
    line = N.new("ShaderNodeMath")  # the ink: 1 within a hair of the edge
    line.operation = "LESS_THAN"
    line.inputs[1].default_value = 0.035
    L.new(edge.outputs["Distance"], line.inputs[0])
    inked = N.new("ShaderNodeMix")
    inked.data_type = "RGBA"
    L.new(line.outputs[0], inked.inputs[0])
    L.new(shaded.outputs[2], inked.inputs[6])
    inked.inputs[7].default_value = (0.1, 0.08, 0.065, 1) if ink else (rgb[0] * 0.42, rgb[1] * 0.42, rgb[2] * 0.42, 1)
    L.new(inked.outputs[2], b.inputs["Base Color"])
    if not ink:  # rendered: grout instead of ink, and each stone's rim given relief for the sun to catch
        line.inputs[1].default_value = 0.05
        bump = N.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.55
        bump.inputs["Distance"].default_value = 0.04
        L.new(dome.outputs["Result"], bump.inputs["Height"])
        L.new(bump.outputs[0], b.inputs["Normal"])
        b.inputs["Roughness"].default_value = 0.75
    return m


def draw_ground(flat, ink=True):
    """Stone ground made stone by stone (no scan, so nothing repeats): inked for the drawn style, grouted and in
    relief for the rendered one."""
    made = {}
    for o in flat:
        mat = o.active_material
        key = mat.name.split(".")[0] if mat else ""
        if key in DRAWN_STONE:
            if key not in made:
                made[key] = drawn_stone(key, *DRAWN_STONE[key], ink=ink)
            o.data.materials[0] = made[key]
            for mod in list(o.modifiers):  # drawn stones are flat: no scanned relief
                if mod.type == "SUBSURF":
                    o.modifiers.remove(mod)


def ink(sc, flat):
    """Ink outlines (Freestyle) round everything standing up: roofs, stalls, props; the ground drawn stone by stone
    with its own ink (draw_ground), so Freestyle leaves it alone. Shading is lifted a little, as on a drawn map."""
    draw_ground(flat)
    nolines = bpy.data.collections.new("nolines")
    sc.collection.children.link(nolines)
    for o in flat:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        nolines.objects.link(o)
    sc.render.use_freestyle = True
    sc.render.line_thickness_mode = "ABSOLUTE"
    sc.render.line_thickness = max(1.5, 3.6 * SCALE)
    fs = sc.view_layers[0].freestyle_settings
    fs.crease_angle = math.radians(125)
    ls = fs.linesets[0] if len(fs.linesets) else fs.linesets.new("ink")
    ls.select_by_visibility = ls.select_by_edge_types = True
    ls.select_silhouette = ls.select_border = ls.select_crease = True
    ls.select_by_collection = True
    ls.collection = nolines
    ls.collection_negation = "EXCLUSIVE"
    if ls.linestyle is None:
        ls.linestyle = bpy.data.linestyles.new("ink")
    ls.linestyle.color = (0.1, 0.07, 0.05)
    ls.linestyle.thickness = max(1.5, 3.6 * SCALE)
    bg = sc.world.node_tree.nodes["Background"]
    bg.inputs[1].default_value *= 1.35  # softer shading


build3()
