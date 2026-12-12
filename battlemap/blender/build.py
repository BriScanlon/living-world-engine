"""Battle maps from any settlement plan: bm/prep.py's window built as one 3D scene in Blender, rendered top-down.

    blender -b -P blender/build.py -- <this folder> <out png> <scale> <day|evening> <render|drawn> <window.json>

(textures and models from $BATTLEMAP_ASSETS; ``battlemap.worker`` runs it.)

Grown from the docks prototype (planscene.py) into the generic builder: any of a village, town or city window.

Land is paved in the town (puddled cobbles) and grassy outside it, with a stone quay wall down to the sea; every
house in the plan stands where the plan has it, with walls and a hipped roof of clay, slate or thatch; piers are
planked decks on posts; rowing boats lie along them; crates, barrels, sacks and baskets gather at the piers' roots and
along the house fronts; lamps at the pier ends.
"""
import json
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy

_a = sys.argv[sys.argv.index("--") + 1:]
WINDOW = json.loads(Path(_a[5]).read_text())
_src = (Path(_a[0]) / "scene3.py").read_text(encoding="utf-8").replace("\nbuild3()\n", "\n")
exec(compile(_src, "scene3.py", "exec"))  # scene3's helpers, lights and props (and scene.py's, render.py's)
rnd = random.Random(31)
sys.path.insert(0, str(Path(_a[0]).parent))  # battlemap/condition.py
import condition  # noqa: E402

COND = condition.get(WINDOW.get("condition"), WINDOW.get("climate"))
BUILT = condition.buildings(WINDOW.get("climate"), WINDOW.get("people"), WINDOW.get("culture"))  # what with, by whom
STYLE = condition.style(BUILT)  # how houses are shaped here
# where the window's middle is, for the seeds: in the world's frame (prep.world_at) when the map is laid on the globe,
# so every map showing a piece of ground seeds it alike; else on its plan
CX, CY = WINDOW.get("world") or WINDOW.get("centre") or (0.0, 0.0)


def at(x, y, salt=""):
    """Seed the dice by where a thing stands on the plan (not by what this window built before it): a house, a
    tree, a heap of crates comes out the same in every map that has it, so neighbouring maps agree."""
    rnd.seed(f"{salt}:{x + CX:.1f},{y + CY:.1f}")
_pbr = pbr
MOSS = (0.1, 0.17, 0.04)
DUST = (0.25, 0.22, 0.17)   # grime in dry country: pale grit, not dark moss
STRAW = (0.4, 0.34, 0.17)   # what green fades to there


def pbr(name, folder, disp=0.0, mossy=1.0, **kw):  # noqa: F811
    """render.py's pbr, worn to the place's condition: more grime the less kept, greener (moss) with it where it
    rains, paler and dustier where it doesn't. ``mossy`` scales the green (thatch greened reads as a turf roof)."""
    gc = kw.get("grime_colour", (0.09, 0.07, 0.05))
    moss = COND["moss"] * mossy
    kw["grime"] = min(0.95, kw.get("grime", 0.0) * COND["grime"] + 0.15 * moss)
    gc = tuple(c + (m - c) * moss for c, m in zip(gc, MOSS))
    kw["grime_colour"] = tuple(c + (d - c) * COND["dust"] for c, d in zip(gc, DUST))
    return _pbr(name, folder, disp, **kw)


def bleached(tint):
    """A thatch tint as the sun leaves it in dry country: greyer and paler."""
    return tuple(c + (g - c) * 0.55 * COND["dust"] for c, g in zip(tint, (0.82, 0.78, 0.7)))


def parched(rgb, k=0.6):
    """A green as the climate leaves it: faded towards straw in dry country."""
    return tuple(c + (s - c) * k * COND["dust"] for c, s in zip(rgb, STRAW))


IVY = []


def ivy(ring, top, amount, seed=0, spill=True):
    """Ivy up the outside of a ring of walls: clumps of leaves every metre or so, by ``amount`` (0 none, 1 all over),
    each a column of blobs from the ground towards ``top``, and (``spill``) a lip spilling over the top that shows
    from above."""
    if amount <= 0:
        return
    if not IVY:
        IVY.extend(leaves(f"ivy{k}", c) for k, c in enumerate([(0.07, 0.16, 0.04), (0.1, 0.2, 0.05), (0.13, 0.2, 0.06)]))
    r_ = random.Random(seed)
    area2 = sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))
    side = -1 if area2 > 0 else 1  # outward normal
    for i in range(len(ring)):
        (ax, ay), (bx, by) = ring[i - 1][:2], ring[i][:2]
        L_ = math.dist((ax, ay), (bx, by))
        if L_ < 0.5:
            continue
        ux, uy = (bx - ax) / L_, (by - ay) / L_
        nx, ny = -uy * side, ux * side
        d = r_.uniform(0, 1.5)
        while d < L_:
            run = r_.uniform(1.0, 3.5)  # ivy grows in patches: a run of clumps, then a gap
            if r_.random() < amount:
                e = d
                while e < min(L_, d + run):
                    x, y = ax + ux * e, ay + uy * e
                    h = top * r_.uniform(0.4, 1.0)
                    for z in [h * f for f in (0.15, 0.45, 0.75)]:
                        blob(r_.uniform(0.35, 0.55), (x + nx * 0.2, y + ny * 0.2, z), r_.choice(IVY), 0.6, 8)
                    if spill and h > top * 0.85:
                        blob(r_.uniform(0.5, 0.8), (x - nx * 0.2, y - ny * 0.2, top + 0.05), r_.choice(IVY), 0.35, 8)
                    e += r_.uniform(0.6, 1.0)
            d += run + r_.uniform(0.5, 3.0) / max(amount, 0.1)


WM, HM = WINDOW["size"]
SW, SH = WINDOW["squares_wh"]


def poly_mesh(rings, z, mat, name="poly", depth=0.0, side_mat=None):
    """A flat polygon (with holes) at height z; with ``depth``, walls down to z - depth (a quay, a house)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    edges = []
    for ring in rings:
        vs = [bm.verts.new((x, y, z)) for x, y in ring]
        edges += [bm.edges.new((vs[i], vs[(i + 1) % len(vs)])) for i in range(len(vs))]
    bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=edges)
    if depth:
        top = list(bm.faces)
        ret = bmesh.ops.extrude_face_region(bm, geom=top)
        moved = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, vec=(0, 0, -depth), verts=moved)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.data.materials.append(mat)
    if side_mat:
        o.data.materials.append(side_mat)
        for f in o.data.polygons:
            if abs(f.normal.z) < 0.5:
                f.material_index = 1
    return o


def house_rect(ring, roof_mat, wall_mat, chimney_mat, plain=False):
    """A rectangular plot: walls, then a gabled roof, its ridge along the longer side, shaped by the climate's
    ``STYLE``: pitch, eaves, wall height; a chimney, else perhaps a smoke hole at the ridge; dormers; boards crossed
    over the gable ends. ``plain``: walls and roof only (a temple). The walls carry ``roof_z``."""
    (ax, ay), (bx, by), (cx_, cy_) = ring[0], ring[1], ring[2]
    if math.dist((ax, ay), (bx, by)) < math.dist((bx, by), (cx_, cy_)):
        ring = ring[1:] + ring[:1]
        (ax, ay), (bx, by), (cx_, cy_) = ring[0], ring[1], ring[2]
    length, span = math.dist((ax, ay), (bx, by)), math.dist((bx, by), (cx_, cy_))
    ang = math.atan2(by - ay, bx - ax)
    mx, my = sum(x for x, _ in ring[:4]) / 4, sum(y for _, y in ring[:4]) / 4
    height = rnd.uniform(*STYLE["height"])
    rise = span / 2 * math.tan(math.radians(rnd.uniform(*STYLE["pitch"])))
    o, hl, hs = STYLE["eaves"], length / 2, span / 2
    walls = box(length, span, height, (0, 0, height / 2), wall_mat)
    me = bpy.data.meshes.new("roof")
    bm = bmesh.new()
    # deep eaves keep the slope going out past the walls, so they hang lower than the wall top
    drop = o * rise / hs
    p = [(-hl - o, -hs - o, height - drop), (hl + o, -hs - o, height - drop), (hl + o, hs + o, height - drop),
         (-hl - o, hs + o, height - drop), (-hl - o, 0, height + rise), (hl + o, 0, height + rise)]
    vs = [bm.verts.new(v) for v in p]
    for f in [(0, 1, 5, 4), (3, 4, 5, 2), (0, 4, 3), (1, 2, 5)]:
        bm.faces.new([vs[i] for i in f])
    bm.to_mesh(me)
    roof = bpy.data.objects.new("roof", me)
    bpy.context.scene.collection.objects.link(roof)
    roof.data.materials.append(roof_mat)
    roof.modifiers.new("thick", "SOLIDIFY").thickness = 0.15
    parts, tilts = [walls, roof], {}
    if not plain:
        if rnd.random() < STYLE["chimney"]:
            parts.append(box(0.55, 0.55, rise + 1.4, (rnd.uniform(-hl + 1, hl - 1), rnd.uniform(-0.8, 0.8),
                                                      height + (rise + 1.4) / 2), chimney_mat))
        elif rnd.random() < STYLE["smoke_hole"]:  # no chimney: the smoke finds its own way out at the ridge
            parts.append(box(0.9, 0.7, 0.3, (rnd.uniform(-hl * 0.4, hl * 0.4), 0, height + rise + 0.02), SOOT))
        if length > 6 and rnd.random() < STYLE["dormers"]:  # a dormer or two on one slope
            side = rnd.choice((-1, 1))
            for x in rnd.sample([-hl * 0.45, 0.0, hl * 0.45], k=rnd.choice((1, 2))):
                parts.append(box(1.4, hs * 0.55, rise * 0.55, (x, side * hs * 0.5, height + rise * 0.5), roof_mat))
        if rnd.random() < STYLE["crossed"]:  # boards crossed over each gable end, as northern halls have them
            for end in (-1, 1):
                for lean in (-1, 1):
                    q = box(0.16, 0.12, 1.5, (end * (hl + o + 0.05), lean * 0.25, height + rise + 0.35), BOARD)
                    parts.append(q)
                    tilts[q.name] = lean * math.radians(35)
    for q in parts:
        q.location = (q.location.x * math.cos(ang) - q.location.y * math.sin(ang) + mx,
                      q.location.x * math.sin(ang) + q.location.y * math.cos(ang) + my, q.location.z)
        q.rotation_euler = (tilts.get(q.name, 0.0), 0, ang)
    walls["roof_z"] = height
    return parts, (mx, my)


def house(ring, roof_mat, wall_mat, chimney_mat, flat=False, plain=False):
    """Walls up the plan's footprint, then a hipped roof: the top pushed out to the eaves, inset towards the middle
    and lifted (a rectangle gets a gabled one), shaped by ``STYLE``. ``flat``: a flat roof sunk behind a low
    parapet, as dry country builds. ``plain``: no chimney or smoke hole (a temple). The first part carries
    ``roof_z``: the height of its roof (a flat one's floor), for what is put on top."""
    if len(ring) == 4 and not flat:
        return house_rect(ring, roof_mat, wall_mat, chimney_mat, plain)
    me = bpy.data.meshes.new("house")
    bm = bmesh.new()
    height = rnd.uniform(*STYLE["height"])
    vs = [bm.verts.new((x, y, 0)) for x, y in ring]
    face = bm.faces.new(vs)
    if face.normal.z < 0:
        face.normal_flip()
    ret = bmesh.ops.extrude_face_region(bm, geom=[face])
    top_verts = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 0, height), verts=top_verts)
    top = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMFace)][0]
    xs, ys = [v.co.x for v in top.verts], [v.co.y for v in top.verts]
    span = min(max(xs) - min(xs), max(ys) - min(ys))
    cx, cy = sum(x for x, _ in ring) / len(ring), sum(y for _, y in ring) / len(ring)
    if flat:  # the parapet is wall, the roof inside it sunk a little
        bmesh.ops.inset_region(bm, faces=[top], thickness=0.35, use_even_offset=True)
        bmesh.ops.translate(bm, vec=(0, 0, -0.3), verts=list(top.verts))
        roof_faces, rise, roof_z = {top}, 0.0, height - 0.3
    else:
        eaves = set()
        if STYLE["eaves"] > 0:  # out past the walls to the eaves: a flat ring under the roof
            ret = bmesh.ops.extrude_face_region(bm, geom=[top])
            top = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMFace)][0]
            eaves = {f for f in ret["geom"] if isinstance(f, bmesh.types.BMFace) and f is not top}
            k = 1 + STYLE["eaves"] / max(span / 2, 1.0)
            for v in top.verts:
                v.co.x, v.co.y = cx + (v.co.x - cx) * k, cy + (v.co.y - cy) * k
            span *= k
        ins = bmesh.ops.inset_region(bm, faces=[top], thickness=max(0.5, span * 0.42), use_even_offset=True)
        inner = top
        rise = max(1.2, span * 0.42 * math.tan(math.radians(rnd.uniform(*STYLE["pitch"]))))
        bmesh.ops.translate(bm, vec=(0, 0, rise), verts=list(inner.verts))
        roof_faces, roof_z = {inner} | set(ins["faces"]) | eaves, height + rise
    bm.to_mesh(me)
    o = bpy.data.objects.new("house", me)
    bpy.context.scene.collection.objects.link(o)
    o.data.materials.append(wall_mat)
    o.data.materials.append(roof_mat)
    roof_ids = {f.index for f in roof_faces}
    for f in o.data.polygons:
        f.material_index = 1 if f.index in roof_ids else 0
    bm.free()
    o["roof_z"] = roof_z
    parts = [o]
    if not flat and not plain:
        if rnd.random() < STYLE["chimney"]:
            parts.append(box(0.55, 0.55, rise + 1.4, (cx + rnd.uniform(-1, 1), cy + rnd.uniform(-1, 1),
                                                      height + (rise + 1.4) / 2), chimney_mat))
        elif rnd.random() < STYLE["smoke_hole"]:
            parts.append(box(0.8, 0.8, 0.3, (cx, cy, height + rise + 0.02), SOOT))
    return parts, (cx, cy)


def extent(ring):
    """A footprint's centre, its two sides (a rectangle's own, else its bounding box's) and its angle."""
    if len(ring) == 4:
        (ax, ay), (bx, by), (cx_, cy_) = ring[0], ring[1], ring[2]
        return ((sum(x for x, _ in ring) / 4, sum(y for _, y in ring) / 4), math.dist((ax, ay), (bx, by)),
                math.dist((bx, by), (cx_, cy_)), math.atan2(by - ay, bx - ax))
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), max(xs) - min(xs), max(ys) - min(ys), 0.0


def restyled(fn, *args, **style):
    """Build with the style changed for this one house (a tent is low, whatever the town's houses are)."""
    keep = dict(STYLE)
    STYLE.update(style)
    try:
        return fn(*args)
    finally:
        STYLE.clear()
        STYLE.update(keep)


def round_house(ring, roof_mat, wall_mat, chimney_mat, plain=False, low=False, sides=28):
    """A round house filling the footprint's narrow side: round walls under a cone, its eaves hanging past them; a
    smoke hole at the top. ``low``: a yurt's short wall and shallow cone, a wooden crown ring at its top (with
    ``sides`` 5: an orc's tent of hides on five sides, its centre pole standing out of the top)."""
    (cx, cy), a, b, _ = extent(ring)
    r = max(1.6, min(min(a, b) / 2, 4.5 if low else 7.0))
    height = 1.7 if low else rnd.uniform(*STYLE["height"])
    pitch = math.radians(24 if low else rnd.uniform(*STYLE["pitch"]))
    o = 0.15 if low else STYLE["eaves"]
    R, rise = r + o, (r + o) * math.tan(pitch)
    if sides < 8:  # a hide tent: steeper, its hides down to the ground
        height, pitch, o = 0.5, math.radians(48), 0.1
        R, rise = r + o, (r + o) * math.tan(pitch)
    walls = cyl(r, height, (cx, cy, height / 2), wall_mat, verts=sides)
    base = height - o * math.tan(pitch)
    bpy.ops.mesh.primitive_cone_add(vertices=sides, radius1=R, depth=rise, location=(cx, cy, base + rise / 2),
                                    rotation=(0, 0, rnd.uniform(0, math.pi)))
    roof = bpy.context.active_object
    roof.name = "cone"
    roof.data.materials.append(roof_mat)
    parts = [walls, roof]
    if sides < 8:  # the centre pole
        parts.append(cyl(0.1, rise + 1.2, (cx, cy, base + (rise + 1.2) / 2), BOARD, verts=6))
    elif low:  # the crown ring the felt is drawn up to
        parts.append(cyl(R * 0.16, 0.15, (cx, cy, base + rise * 0.86), BOARD, verts=16))
    elif not plain and (rnd.random() < STYLE["smoke_hole"] or rnd.random() < STYLE["chimney"] * 0.5):
        parts.append(cyl(0.3, 0.3, (cx, cy, base + rise - 0.1), SOOT, verts=12))
    walls["roof_z"] = height
    return parts, (cx, cy)


def tent(ring, cover, wall_mat):
    """A tent: a round felt yurt, or a ridge tent of hides on a low wall, at most a few metres across."""
    (cx, cy), a, b, ang = extent(ring)
    if STYLE["tent_sides"]:
        return round_house(ring, cover, cover, None, plain=True, low=True, sides=STYLE["tent_sides"])
    if rnd.random() < 0.85 or len(ring) != 4:
        return round_house(ring, cover, cover, None, plain=True, low=True)
    a, b = min(a, 9.0), min(b, 6.0)
    c, s_ = math.cos(ang), math.sin(ang)
    small = [(cx + dx * c - dy * s_, cy + dx * s_ + dy * c) for dx, dy in
             ((-a / 2, -b / 2), (a / 2, -b / 2), (a / 2, b / 2), (-a / 2, b / 2))]
    return restyled(house_rect, small, cover, cover, None, True, height=(0.5, 0.7), pitch=(50, 58), eaves=0.15)


def inside(pt, ring):
    """Whether a point is inside a polygon ring (ray casting)."""
    x, y = pt
    hit = False
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def open_side(ring):
    """Which side of a footprint faces open ground (a lane, a yard): the side whose ground a few metres out is
    clear of other houses, nearest a street. Returns (dx, dy) out of that side, how far the side is from the centre,
    and how long it is."""
    (cx, cy), a, b, ang = extent(ring)
    c, s_ = math.cos(ang), math.sin(ang)
    sides = [((-s_, c), b / 2, a), ((s_, -c), b / 2, a), ((c, s_), a / 2, b), ((-c, -s_), a / 2, b)]
    others = [h[0] for h in WINDOW["houses"] if h[0] is not ring]

    def clear(d, reach):
        return sum(not any(inside((cx + d[0] * (reach + k), cy + d[1] * (reach + k)), o) for o in others)
                   for k in (1.5, 3.5, 6.0))
    return max(sides, key=lambda sd: (clear(sd[0], sd[1]), sd[2], rnd.random()))


def burrow(ring, turf, stone, chimney_mat, kit):
    """A halfling's burrow: dug into a grassy bank wider than the house, the bank's front cut back to a stone face
    on the open side with a round painted door and round windows; a flagged step, a gravel path out through a fenced
    front garden of flowers and vegetables; chimney pots poking up through the turf behind."""
    (cx, cy), a, b, ang = extent(ring)
    (dx, dy), reach, span = open_side(ring)
    h = rnd.uniform(*STYLE["height"]) + 0.6
    face_ang = math.atan2(dy, dx) + math.pi / 2
    # the bank: rounded over the house and spilling back from it, its front at the stone face
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=(cx - dx * reach * 0.35, cy - dy * reach * 0.35, -0.7),
                                         segments=32, ring_count=16, rotation=(0, 0, ang))
    m = bpy.context.active_object
    m.scale = (a / 2 * 1.45, b / 2 * 1.45, h + 0.7)
    m.data.materials.append(turf)
    bpy.ops.object.shade_smooth()
    fx, fy = cx + dx * reach, cy + dy * reach
    fw = min(span * 0.85, 8.0)
    # the stone face, its top a broad band of dressed stone that shows from above, the door's arch standing proud
    parts = [m, box(fw, 1.1, 3.0, (fx - dx * 0.2, fy - dy * 0.2, 1.5), stone, rot=face_ang)]
    door = cyl(1.1, 0.5, (fx + dx * 0.45, fy + dy * 0.45, 1.15), rnd.choice(kit["doors"]), verts=28,
               rot=(math.pi / 2, 0, face_ang))
    parts.append(box(2.6, 0.7, 0.35, (fx + dx * 0.35, fy + dy * 0.35, 2.45), stone, rot=face_ang))  # its lintel
    parts.append(door)
    for side in (-1, 1):  # round windows either side of the door
        if fw > 3.2:
            ox, oy = math.cos(face_ang) * side * fw * 0.33, math.sin(face_ang) * side * fw * 0.33
            parts.append(cyl(0.5, 0.4, (fx + ox + dx * 0.4, fy + oy + dy * 0.4, 1.4), kit["glass"], verts=16,
                             rot=(math.pi / 2, 0, face_ang)))
    bpy.ops.mesh.primitive_cylinder_add(radius=1.6, depth=0.08, vertices=24, location=(fx + dx * 0.7, fy + dy * 0.7,
                                                                                       0.04))
    bpy.context.active_object.data.materials.append(STEP)  # a half-round flagged step before the door
    parts.append(bpy.context.active_object)
    # the front garden, if there is room: a path down the middle, beds either side, a fence round it
    depth = 3.2
    gx, gy = fx + dx * (1.5 + depth / 2), fy + dy * (1.5 + depth / 2)
    others = [hh[0] for hh in WINDOW["houses"] if hh[0] is not ring]
    if not any(inside((gx + dx * depth / 2, gy + dy * depth / 2), o) for o in others):
        gw = min(fw + 1.0, 7.0)
        parts.append(box(1.0, depth + 1.5, 0.05, (fx + dx * (0.75 + depth / 2), fy + dy * (0.75 + depth / 2), 0.03),
                         kit["gravel"], rot=face_ang + math.pi / 2))
        for side in (-1, 1):
            ox, oy = math.cos(face_ang) * side * (gw / 4 + 0.3), math.sin(face_ang) * side * (gw / 4 + 0.3)
            parts.append(box(gw / 2 - 0.9, depth - 0.4, 0.08, (gx + ox, gy + oy, 0.05), kit["soil"], rot=face_ang))
            for _ in range(rnd.randint(3, 7)):  # flowers and greens in the beds
                u, v = rnd.uniform(-0.4, 0.4) * (gw / 2 - 1.2), rnd.uniform(-0.4, 0.4) * (depth - 0.8)
                px = gx + ox + math.cos(face_ang) * u + dx * v
                py = gy + oy + math.sin(face_ang) * u + dy * v
                parts.append(blob(rnd.uniform(0.25, 0.45), (px, py, 0.25), rnd.choice(kit["flowers"]), 0.7, 8))
        # the fence: posts and rails along the far side and the two ends, a gap for the path
        far = (gx + dx * depth / 2, gy + dy * depth / 2)
        for side in (-1, 1):
            ox, oy = math.cos(face_ang) * side, math.sin(face_ang) * side
            parts.append(box(gw / 2 - 0.6, 0.08, 0.7, (far[0] + ox * (gw / 4 + 0.3), far[1] + oy * (gw / 4 + 0.3),
                                                        0.35), kit["fence"], rot=face_ang))
            parts.append(box(0.08, depth, 0.7, (gx + ox * gw / 2, gy + oy * gw / 2, 0.35), kit["fence"],
                             rot=face_ang))
    for k in range(rnd.choice((1, 2, 3)) if rnd.random() < STYLE["chimney"] else 0):  # chimney pots in the turf
        t = rnd.uniform(-0.3, 0.3) * span
        px, py = cx - dx * reach * 0.3 + math.cos(face_ang) * t, cy - dy * reach * 0.3 + math.sin(face_ang) * t
        parts += [cyl(0.24, 1.0, (px, py, h - 0.2), chimney_mat, verts=12), cyl(0.18, 0.05, (px, py, h + 0.31),
                                                                              SOOT, verts=12)]
    m["roof_z"] = h
    return parts, (cx, cy)


def burrow_kit():
    """What a burrow's front and garden are made of: doors painted green, red, blue and yellow, window glass, garden
    soil, gravel, a fence, flowers and greens."""
    return {"doors": [colour(f"burrow_door{i}", c, 0.5) for i, c in enumerate(
                [(0.1, 0.32, 0.12), (0.5, 0.1, 0.08), (0.1, 0.2, 0.45), (0.75, 0.6, 0.12)])],
            "glass": colour("burrow_glass", (0.15, 0.2, 0.22), 0.15),
            "soil": pbr("garden_soil", "dirt", 0, mult=0.8, tint=(0.6, 0.45, 0.32), gain=0.8),
            "gravel": pbr("garden_path", "flagstone", 0, mult=0.5, tint=(1.0, 0.95, 0.88), gain=1.2),
            "fence": colour("fence", (0.85, 0.82, 0.74), 0.8),
            "flowers": [colour(f"bloom{i}", c, 0.8) for i, c in enumerate(
                [(0.8, 0.2, 0.25), (0.9, 0.75, 0.15), (0.6, 0.3, 0.7), (0.95, 0.95, 0.9), (0.12, 0.3, 0.08),
                 (0.16, 0.36, 0.1), (0.1, 0.26, 0.07)])]}


def near_water(ring, reach=8.0):
    """Whether the sea, a river or a lake comes within ``reach`` metres of a footprint."""
    (cx, cy), a, b, _ = extent(ring)
    r = max(a, b) / 2 + reach
    pts = [(cx + math.cos(t) * r, cy + math.sin(t) * r) for t in (k * math.pi / 6 for k in range(12))]
    return any(inside(p, sea[0]) for sea in WINDOW.get("sea", []) for p in pts)


def beside_spot(ring, depth):
    """Where something can stand on a house's open side: its centre, angle along the side, and how wide it may be;
    None when the ground there isn't clear."""
    (cx, cy), _, _, _ = extent(ring)
    (dx, dy), reach, span = open_side(ring)
    x, y = cx + dx * (reach + depth / 2 + 0.6), cy + dy * (reach + depth / 2 + 0.6)
    others = [h[0] for h in WINDOW["houses"]]
    if any(inside((x + dx * depth / 2, y + dy * depth / 2), o) for o in others):
        return None
    return x, y, math.atan2(dy, dx) + math.pi / 2, (dx, dy), span


def yard_things(beside, quarter, trees_t, wall_of):
    """Beside the houses, what the people living there keep: fishers' net racks and upturned boats, hunters' hides
    stretched on drying racks, the poor's lean-to sheds and muddy puddles, the rich's walled gardens."""
    rnd.seed("yard")
    post = pbr("yard_post", "planks", 0, mult=2.0, tint=(0.4, 0.3, 0.22))
    net = colour("net", (0.16, 0.15, 0.12), 0.95)
    hide = [pbr(f"rack_hide{i}", "leather", 0, mult=4.0, tint=t) for i, t in enumerate([(1.0, 0.85, 0.7), (0.8, 0.65, 0.5)])]
    boats = [template(rowboat(c), f"yard_boat{i}") for i, c in enumerate([(0.35, 0.12, 0.08), (0.12, 0.22, 0.3)])] \
        if STYLE["nets"] else []
    mud = pbr("mud", "dirt", 0, mult=1.0, tint=(0.45, 0.36, 0.28), gain=0.7, grime=0.4, puddles=0.8)
    shed = pbr("lean_to", "planks", 0, mult=2.0, tint=(0.5, 0.42, 0.34), grime=0.6)
    lawn = grass_material("garden_lawn", (0.16, 0.26, 0.09))
    for ring, area, quarter in beside:
        at(*extent(ring)[0], "yard")
        if STYLE["nets"] and rnd.random() < STYLE["nets"]:
            spot = beside_spot(ring, 2.5)
            if spot:
                x, y, ang, _, span = spot
                w = min(span * 0.7, 5.0)
                c, s_ = math.cos(ang), math.sin(ang)
                for side in (-1, 1):  # two posts, a pole between, the net hanging off it in a sag
                    box(0.15, 0.15, 2.0, (x + c * side * w / 2, y + s_ * side * w / 2, 1.0), post)
                box(w, 0.1, 0.1, (x, y, 2.0), post, rot=ang)
                box(w - 0.3, 0.9, 0.04, (x, y, 1.7), net, rot=ang).rotation_euler.x = math.radians(35)
                if boats and rnd.random() < 0.6:  # a boat pulled up and turned over
                    b_ = place_m(rnd.choice(boats), x + c * w * 0.9, y + s_ * w * 0.9, rot=math.degrees(ang) + 90,
                                 z=0.4)
                    b_.rotation_euler.x = math.pi
        if STYLE["racks"] and rnd.random() < STYLE["racks"]:
            spot = beside_spot(ring, 2.0)
            if spot:
                x, y, ang, _, span = spot
                w = min(span * 0.6, 4.5)
                c, s_ = math.cos(ang), math.sin(ang)
                for side in (-1, 1):
                    box(0.14, 0.14, 2.2, (x + c * side * w / 2, y + s_ * side * w / 2, 1.1), post)
                box(w, 0.1, 0.1, (x, y, 2.2), post, rot=ang)
                for k in range(rnd.randint(1, 3)):  # hides stretched in the frame, a little apart
                    u = (k - 1) * w / 3
                    box(w / 3 - 0.2, 0.05, 1.5, (x + c * u, y + s_ * u, 1.3), rnd.choice(hide), rot=ang)
        if quarter == "poor" and area < 120 and rnd.random() < 0.45:
            spot = beside_spot(ring, 2.2)
            if spot:  # a lean-to shed against the wall, its roof sloping away
                x, y, ang, (dx, dy), span = spot
                w = min(span * 0.5, 4.0)
                box(w, 2.0, 1.6, (x - dx * 0.3, y - dy * 0.3, 0.8), shed, rot=ang)
                box(w + 0.3, 2.4, 0.08, (x - dx * 0.3, y - dy * 0.3, 1.75), shed, rot=ang).rotation_euler.x = \
                    math.radians(-14)
        if quarter == "poor" and rnd.random() < 0.35:
            spot = beside_spot(ring, 3.0)
            if spot:  # a muddy puddle trodden out in the street
                x, y, ang, _, _ = spot
                bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=0.02, vertices=16, location=(x, y, 0.06))
                pud = bpy.context.active_object
                pud.scale = (rnd.uniform(1.2, 2.6), rnd.uniform(0.8, 1.6), 1)
                pud.rotation_euler.z = ang
                pud.data.materials.append(mud)
        if quarter == "rich" and area > 80 and rnd.random() < 0.6:
            spot = beside_spot(ring, 5.0)
            if spot:  # a walled garden: a lawn, a clipped hedge round it, a tree
                x, y, ang, _, span = spot
                w = min(span * 0.9, 9.0)
                box(w, 4.6, 0.06, (x, y, 0.04), lawn, rot=ang)
                c, s_ = math.cos(ang), math.sin(ang)
                for (u, v, L_, rot) in ((0, 2.4, w, ang), (0, -2.4, w, ang), (w / 2, 0, 4.8, ang + math.pi / 2),
                                        (-w / 2, 0, 4.8, ang + math.pi / 2)):
                    box(L_, 0.5, 1.0, (x + c * u - s_ * v, y + s_ * u + c * v, 0.5), wall_of("stone"), rot=rot)
                place_m(rnd.choice(trees_t), x + c * w * 0.2, y + s_ * w * 0.2, rot=rnd.uniform(0, 360),
                        z=0.02).scale = (0.8,) * 3


def tree_house(ring, roof_mat, wall_mat, deck, trees_t, bark):
    """A wood elf's home: a great living tree, a round platform round its trunk, a round hut or two on the platform
    and the crown spread over part of it."""
    (cx, cy), a, b, _ = extent(ring)
    r = max(3.0, min(min(a, b) / 2 + 1.0, 6.5))
    z = rnd.uniform(3.5, 5.0)
    parts = [cyl(1.0, z + 8, (cx, cy, (z + 8) / 2), bark, verts=12), cyl(r, 0.25, (cx, cy, z), deck, verts=32)]
    for k in range(6):  # posts under the platform's rim
        t = k * math.pi / 3
        parts.append(cyl(0.12, z, (cx + math.cos(t) * (r - 0.4), cy + math.sin(t) * (r - 0.4), z / 2), deck, verts=6))
    t0 = rnd.uniform(0, 2 * math.pi)
    for k in range(rnd.choice((1, 2))):
        t = t0 + k * math.pi
        hx, hy = cx + math.cos(t) * r * 0.5, cy + math.sin(t) * r * 0.5
        hr = r * 0.38
        hut, _ = round_house([(hx - hr, hy - hr), (hx + hr, hy - hr), (hx + hr, hy + hr), (hx - hr, hy + hr)],
                             roof_mat, wall_mat, None, plain=True)
        for q in hut:
            q.location.z += z
        parts += hut
    crown = place_m(rnd.choice(trees_t), cx - math.cos(t0) * r * 0.45, cy - math.sin(t0) * r * 0.45, z=z + 3.0)
    crown.scale = (r / 2.4,) * 3
    parts[0]["roof_z"] = z
    return parts, (cx, cy), (cx, cy, r, z)


def walkway(p, q, z, deck, rope=None):
    """A plank walk (or a rope bridge) from one deck's rim to another's, at deck height."""
    (ax, ay, ar), (bx, by, br) = p, q
    d = math.dist((ax, ay), (bx, by))
    if d <= ar + br + 0.5:
        return []
    ux, uy = (bx - ax) / d, (by - ay) / d
    sx, sy, ex, ey = ax + ux * ar, ay + uy * ar, bx - ux * br, by - uy * br
    ang, L_ = math.atan2(uy, ux), math.dist((sx, sy), (ex, ey))
    mx, my = (sx + ex) / 2, (sy + ey) / 2
    out = [box(L_, 1.1, 0.12, (mx, my, z), deck, rot=ang)]
    if rope:  # rope rails either side
        out += [box(L_, 0.06, 0.06, (mx - uy * side * 0.6, my + ux * side * 0.6, z + 0.9), rope, rot=ang)
                for side in (-1, 1)]
    return out


def link_decks(decks, deck, rope=None, reach=16.0):
    """Join each deck to its nearest neighbour or two by a walkway, never twice the same pair."""
    done = set()
    for i, (x, y, r, z) in enumerate(decks):
        near = sorted((math.dist((x, y), (x2, y2)), j) for j, (x2, y2, _, _) in enumerate(decks) if j != i)
        for d, j in near[:2]:
            if d < reach and (min(i, j), max(i, j)) not in done:
                done.add((min(i, j), max(i, j)))
                walkway((x, y, r), decks[j][:3], min(z, decks[j][3]), deck, rope)


def bone_spikes(cx, cy, r, bone):
    """Sharpened stakes and bones round a hut, leaning out: an orc's trophies."""
    for k in range(rnd.randint(5, 9)):
        t = rnd.uniform(0, 2 * math.pi)
        bpy.ops.mesh.primitive_cone_add(vertices=6, radius1=0.12, depth=1.6,
                                        location=(cx + math.cos(t) * (r + 0.6), cy + math.sin(t) * (r + 0.6), 0.7),
                                        rotation=(math.radians(25) * math.cos(t + math.pi / 2),
                                                  math.radians(25) * math.sin(t + math.pi / 2) * -1, 0))
        bpy.context.active_object.data.materials.append(bone)


def compound(ring, wall, stone):
    """A tomb's family compound: a low wall a few metres out round it, a gateway on its open side, rows of
    gravestones between the wall and the tomb."""
    (cx, cy), a, b, ang = extent(ring)
    (dx, dy), _, _ = open_side(ring)
    c, s_ = math.cos(ang), math.sin(ang)
    A, B = a / 2 + 2.6, b / 2 + 2.6
    out = []
    for (ox, oy), L_, rot in (((0, B), 2 * A, ang), ((0, -B), 2 * A, ang), ((A, 0), 2 * B, ang + math.pi / 2),
                              ((-A, 0), 2 * B, ang + math.pi / 2)):
        wx, wy = cx + ox * c - oy * s_, cy + ox * s_ + oy * c
        n = (wx - cx, wy - cy)
        gate = (n[0] * dx + n[1] * dy) / max(math.hypot(*n), 1e-6) > 0.9
        if gate:  # two wall stubs either side of the gateway
            for side in (-1, 1):
                gx, gy = wx + math.cos(rot) * side * (L_ / 4 + 0.6), wy + math.sin(rot) * side * (L_ / 4 + 0.6)
                out.append(box(L_ / 2 - 1.2, 0.4, 1.5, (gx, gy, 0.75), wall, rot=rot))
        else:
            out.append(box(L_, 0.4, 1.5, (wx, wy, 0.75), wall, rot=rot))
    for u in [k * 1.3 for k in range(-int(A / 1.3) + 1, int(A / 1.3))]:  # gravestones along the long sides
        for v in (B - 1.2, -(B - 1.2)):
            if rnd.random() < 0.75:
                out.append(box(0.6, 0.22, rnd.uniform(0.6, 1.0), (cx + u * c - v * s_, cy + u * s_ + v * c, 0.4),
                               stone, rot=ang))
    return out


def rune_circle(cx, cy, R, glow):
    """A glowing circle of runes inlaid in the paving: two rings, a star of lines between them, glyph marks."""
    for rr in (R, R * 0.72):
        bpy.ops.mesh.primitive_torus_add(major_radius=rr, minor_radius=0.07, location=(cx, cy, 0.06),
                                         major_segments=64, minor_segments=6)
        o = bpy.context.active_object
        o.scale.z = 0.3
        o.data.materials.append(glow)
    for k in range(5):  # a five-pointed star inside
        t1, t2 = k * 2 * math.pi / 5, (k + 2) * 2 * math.pi / 5
        x1, y1, x2, y2 = cx + math.cos(t1) * R * 0.7, cy + math.sin(t1) * R * 0.7, cx + math.cos(t2) * R * 0.7, \
            cy + math.sin(t2) * R * 0.7
        box(math.dist((x1, y1), (x2, y2)), 0.08, 0.03, ((x1 + x2) / 2, (y1 + y2) / 2, 0.06), glow,
            rot=math.atan2(y2 - y1, x2 - x1))
    for k in range(16):  # glyphs between the rings
        t = k * 2 * math.pi / 16
        box(0.25, 0.12, 0.03, (cx + math.cos(t) * R * 0.86, cy + math.sin(t) * R * 0.86, 0.06), glow, rot=t)


def reflecting_pool(cx, cy, w, h, ang, rim):
    """A long still pool in a square, rimmed with marble."""
    water = colour("pool_water", (0.03, 0.09, 0.12), 0.04)
    box(w + 0.8, h + 0.8, 0.3, (cx, cy, 0.1), rim, rot=ang)
    box(w, h, 0.3, (cx, cy, 0.13), water, rot=ang)


def on_stilts(parts, ring, deck, post, lift=1.8):
    """The house raised on posts over a deck wider than it, with a ladder down."""
    for q in parts:
        q.location.z += lift
    (cx, cy), a, b, ang = extent(ring)
    out = [box(a + 2.4, b + 2.4, 0.2, (cx, cy, lift - 0.1), deck, rot=ang)]
    c, s_ = math.cos(ang), math.sin(ang)
    for dx in (-(a / 2 + 1.0), 0.0, a / 2 + 1.0):
        for dy in (-(b / 2 + 1.0), b / 2 + 1.0):
            out.append(cyl(0.16, lift, (cx + dx * c - dy * s_, cy + dx * s_ + dy * c, lift / 2), post, verts=8))
    out.append(box(0.8, 2.2, 0.1, (cx - (b / 2 + 2.2) * s_, cy + (b / 2 + 2.2) * c, lift / 2), deck,
                   rot=ang))
    out[-1].rotation_euler.x = math.radians(50)
    return out


def tiers(ring, z, wall_mat, roof_mat, steps=1):
    """Storeys stepped up on a flat roof, each smaller than the one below, flat-topped."""
    (cx, cy), a, b, ang = extent(ring)
    out = []
    for i in range(steps):
        k = 0.62 ** (i + 1)
        if min(a, b) * k < 2.5:
            break
        h = rnd.uniform(2.0, 3.0)
        out.append(box(a * k, b * k, h, (cx, cy, z + h / 2), wall_mat, rot=ang))
        out.append(box(a * k - 0.5, b * k - 0.5, 0.08, (cx, cy, z + h + 0.02), roof_mat, rot=ang))
        z += h
    return out


def turret(ring, top_z, wall_mat, roof_mat, crystal=None):
    """A round tower at a corner, over the roof, under a slender cone (or a glowing crystal spire)."""
    (cx, cy), a, b, _ = extent(ring)
    vx, vy = rnd.choice(ring)
    x, y = cx + (vx - cx) * 0.72, cy + (vy - cy) * 0.72
    r = max(1.0, min(1.8, min(a, b) / 6))
    h = top_z + rnd.uniform(2.0, 4.0)
    out = [cyl(r, h, (x, y, h / 2), wall_mat, verts=20)]
    if crystal:
        bpy.ops.mesh.primitive_cone_add(vertices=6, radius1=r * 0.7, depth=r * 5, location=(x, y, h + r * 2.5))
        bpy.context.active_object.data.materials.append(crystal)
    else:
        bpy.ops.mesh.primitive_cone_add(vertices=20, radius1=r * 1.25, depth=r * 3.5, location=(x, y, h + r * 1.75))
        bpy.context.active_object.data.materials.append(roof_mat)
    out.append(bpy.context.active_object)
    return out


def pipes(cx, cy, z, brass):
    """Brass pipes up through the roof and a tank lying beside them, as gnomes plumb their houses."""
    out = [cyl(0.14, 2.4, (cx + dx, cy + dy, z + 0.6), brass, verts=10)
           for dx, dy in rnd.sample([(-1.2, 0.4), (-0.6, -0.8), (0.9, 0.6), (1.3, -0.5)], k=rnd.choice((2, 3)))]
    out.append(cyl(0.55, 1.8, (cx, cy + rnd.uniform(-1, 1), z + 1.2), brass, verts=16, rot=(0, math.pi / 2, 0)))
    return out


def forge(cx, cy, z, stone, ember):
    """A broad stone chimney over a forge, embers glowing in its mouth."""
    h = z + 2.0
    return [box(1.6, 1.6, h, (cx, cy, h / 2), stone), box(1.1, 1.1, 0.06, (cx, cy, h + 0.01), ember)]


# what the plan says a building is (the engine's atlas.buildings): how its house is built
TRADE_HEIGHT = {"inn": 1.3, "tavern": 1.0, "guildhall": 1.5, "warehouse": 1.4, "stables": 0.75, "smithy": 0.9,
                "watermill": 1.15, "tannery": 0.9, "pottery": 0.85, "bathhouse": 1.2, "brewery": 1.3, "granary": 1.1}


def placed(o, m):
    """``o`` (made about the origin) moved by the matrix ``m``: for parts a turn about the up axis can't place."""
    o.matrix_world = m @ o.matrix_world
    return o


def tower_mill(ring, stone, wood, cloth, cap_mat):
    """A tower mill on the edge of a place, as it is from straight above: a round stone tower, wider at the foot,
    ringed by its reefing stage (a plank walk round the tower, where the miller sets the sails); the cap on top
    turned into the wind; the sails upright on the windshaft out in front, so from above they are the stocks and the
    lattice frames seen edge on, a bar across the front of the cap, leaning back with the shaft's tilt; their
    shadow throws the cross on the ground. A tail pole runs from the cap down to the ground behind."""
    (cx, cy), a, b, _ = extent(ring)
    r = max(2.6, min(3.6, min(a, b) / 2))
    wind = rnd.uniform(0, 2 * math.pi)
    fx, fy = math.cos(wind), math.sin(wind)
    tall = 9.5
    parts = [mesh_object("tower", lambda bm: bmesh.ops.create_cone(
        bm, cap_ends=True, segments=28, radius1=r, radius2=r * 0.78, depth=tall, calc_uvs=True), (cx, cy, tall / 2))]
    parts[0].data.materials.append(stone)
    parts.append(cyl(r * 0.78 + 1.4, 0.15, (cx, cy, 4.2), wood, 28))  # the reefing stage
    parts.append(cyl(r * 0.78 - 0.1, 0.18, (cx, cy, 4.2), stone, 28))  # (the tower through its middle)
    parts.append(mesh_object("roof_cap", lambda bm: bmesh.ops.create_cone(
        bm, cap_ends=True, segments=24, radius1=r * 0.78 + 0.35, radius2=0.25, depth=2.6, calc_uvs=True),
        (cx, cy, tall + 1.3)))
    parts[-1].data.materials.append(cap_mat)
    # the sails: in their own frame, x across the sail plane, z up it, y along the windshaft (out in front)
    hub = Matrix.Translation((cx + fx * (r * 0.78 + 1.9), cy + fy * (r * 0.78 + 1.9), tall + 0.6)) @ \
        Matrix.Rotation(wind - math.pi / 2, 4, "Z") @ Matrix.Rotation(math.radians(10), 4, "X")
    parts.append(placed(cyl(0.45, 1.6, (0, 0, 0), wood, 14, (math.pi / 2, 0, 0)), hub))  # the hub on the shaft
    for k in range(4):
        arm = hub @ Matrix.Rotation(-(math.pi / 4 + k * math.pi / 2), 4, "Y")  # x now runs out along this sail
        parts.append(placed(box(9.4, 0.3, 0.3, (4.7, 0, 0), wood), arm))  # the stock
        for side in (-0.55, 1.75):  # the lattice frame, wider on the trailing side
            parts.append(placed(box(7.6, 0.12, 0.1, (5.5, 0, side), wood), arm))
        for i in range(9):  # its bars
            parts.append(placed(box(0.09, 0.12, 2.3, (1.9 + i * 0.9, 0, 0.6), wood), arm))
        if k % 2 == 0:  # two sails spread with cloth, two left bare
            parts.append(placed(box(7.2, 0.04, 2.1, (5.5, 0.12, 0.6), cloth), arm))
    tail = Matrix.Translation((cx - fx * (r + 3.0), cy - fy * (r + 3.0), tall * 0.45)) @ \
        Matrix.Rotation(wind - math.pi / 2, 4, "Z") @ Matrix.Rotation(math.atan2(tall * 0.9, 7.0), 4, "X")
    parts.append(placed(box(0.22, 11.5, 0.22, (0, 0, 0), wood), tail))  # the tail pole, cap to ground
    parts.append(cyl(0.7, 0.25, (cx - fx * (r + 6.2), cy - fy * (r + 6.2), 0.6), wood, 12, (math.pi / 2, 0, wind)))
    return parts, (cx, cy)


def belfry(centre, z, wall, roof_mat, copper):
    """An eight-sided belfry on a guildhall's ridge under a spire of green copper: from above an octagon of
    verdigris on a tiled roof, which no house has."""
    cx, cy = centre
    out = [cyl(2.0, 4.2, (cx, cy, z + 2.1), wall, 8), cyl(2.35, 0.25, (cx, cy, z + 4.3), roof_mat, 8)]
    cap = mesh_object("cap", lambda bm: bmesh.ops.create_cone(
        bm, cap_ends=True, segments=8, radius1=2.3, radius2=0.15, depth=3.4, calc_uvs=True), (cx, cy, z + 6.1))
    cap.data.materials.append(copper)
    return out + [cap, cyl(0.1, 1.4, (cx, cy, z + 8.3), roof_mat, 8), blob(0.28, (cx, cy, z + 7.9), copper, 1.0)]


def mill_wheel(ring, wood, water):
    """A watermill's wheel against the house's open side, half in a millrace channel along the wall."""
    (cx, cy), _, _, _ = extent(ring)
    (dx, dy), reach, span = open_side(ring)
    x, y = cx + dx * (reach + 0.6), cy + dy * (reach + 0.6)
    along = math.atan2(dy, dx) + math.pi / 2
    parts = [cyl(2.1, 0.9, (x, y, 1.4), wood, 20, (math.pi / 2, 0, along))]
    for k in range(10):  # paddles round the rim
        a = k * math.pi / 5
        parts.append(box(0.95, 0.1, 0.5, (x, y, 1.4 + 2.0 * math.sin(a)), wood, rot=along))
    parts.append(box(min(span, 9.0), 1.5, 0.06, (x + dx * 0.1, y + dy * 0.1, 0.03), water, rot=along))
    return parts


# trades shown roofless, as drawn maps cut a building open to show what it is: the forge, the tap room, the hall
CUTAWAY = {"smithy", "inn", "tavern", "guildhall", "bathhouse", "brewery", "granary"}
_INSIDE = {}


def inside_kit():
    """The cutaways' materials (made once)."""
    if not _INSIDE:
        iron = colour("iron_in", (0.16, 0.16, 0.17), 0.45)
        iron.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.8
        _INSIDE.update(
            boards=pbr("floor_boards", "planks", 0, mult=1.5, tint=(0.78, 0.6, 0.42), gain=1.1, grime=0.3),
            earth=pbr("floor_earth", "dirt", 0, mult=1.0, tint=(0.62, 0.5, 0.38), grime=0.5),  # a smithy's: trodden
            # earth, black with scale by the forge (flagstones there the painter took for water)
            furniture=pbr("furniture", "planks", 0, mult=2.0, tint=(0.55, 0.38, 0.24)),
            top=colour("wall_top", (0.16, 0.12, 0.09), 0.9),  # the cut wall's top: a dark band, as maps ink it
            runner=colour("runner", (0.5, 0.09, 0.07), 0.95), gold=colour("gold_trim", (0.75, 0.55, 0.15), 0.5),
            coals=emissive("hearth_coals", (0.9, 0.16, 0.02), 1.1),  # orange, not blown out to yellow
            leather=colour("bellows_leather", (0.32, 0.2, 0.12), 0.8),
            cinder=colour("cinder_floor", (0.16, 0.12, 0.09), 1.0),
            coal=colour("coal_in", (0.04, 0.04, 0.045), 0.9), iron=iron,
            water=colour("tub_water", (0.04, 0.07, 0.08), 0.1), ale=colour("ale_mug", (0.45, 0.32, 0.18), 0.5),
            bottle=colour("bottle", (0.15, 0.3, 0.18), 0.3), cloth=colour("table_cloth", (0.85, 0.8, 0.68), 0.9),
            pewter=colour("pewter", (0.45, 0.45, 0.47), 0.4), wine=colour("wine", (0.3, 0.04, 0.05), 0.2),
            book=colour("open_book", (0.82, 0.74, 0.58), 0.9),
            barrels=[gltf("wine_barrel_01"), gltf("barrel_03")])
    return _INSIDE


# the open-air houses of show: a ring of roofed galleries round an open middle, as the Bankside playhouses and bear
# gardens were built (polygons of 14 to 20 sides, about 22-30 m across, galleries some 3.5 m deep)
ARENAS = {"playhouse", "fightpit"}


def arena(ring, kind, roof_mat, wall):
    """A playhouse or a fighting pit, as big as its footprint allows, its door to the open side. The galleries: an
    outer wall, a roof ring pitched both ways over them, drawn back from the inner edge so the gallery front and its
    rail show. A playhouse (three tiers, 9 m): an open yard of trodden earth and straw, the stage jutting a third of
    the way in from the tiring house at the back, its trap, the heavens over it on two pillars, a flag over the
    tiring house, an ale seller's barrels by the door. A fighting pit (one tier, 4.5 m): stepped benches down to a
    timber barrier, a sanded pit inside, the stake in its middle, dark stains, a cage for the beasts and the gate in."""
    k = inside_kit()
    (cx, cy), a, b, _ = extent(ring)
    play = kind == "playhouse"
    R_ = min(min(a, b) / 2 - 0.3, 15.0 if play else 11.0)
    n = 20 if R_ > 12 else 16 if R_ > 9 else 14
    depth = min(3.6, R_ * 0.3) if play else min(2.4, R_ * 0.22)
    Ri, H = R_ - depth, 7.0 if play else 3.6  # (lower than the real 9 m: a long shadow is painted as a pool)
    (dx, dy), _, _ = open_side(ring)
    ang = math.atan2(dy, dx)
    ux, uy = math.cos(ang), math.sin(ang)

    def L(s_, t):  # s towards the door, t across
        return cx + ux * s_ - uy * t, cy + uy * s_ + ux * t

    def circle(r_, m=n, off=0.0):
        return [(cx + r_ * math.cos(ang + off + 2 * math.pi * q / m), cy + r_ * math.sin(ang + off + 2 * math.pi * q / m))
                for q in range(m)]
    off = math.pi / n  # a flat side to the door, not a corner
    wood = k["furniture"]
    boards = k["boards"]
    earth = pbr("yard_earth", "dirt", 0, mult=1.0, tint=(0.74, 0.62, 0.42), grime=0.4)  # straw trodden in
    parts = [poly_mesh([circle(R_, off=off), circle(R_ - 0.45, off=off)], H, wall, "arena_wall", depth=H)]
    parts[0]["roof_z"] = H + 1.4
    # the galleries' floor (the lowest tier) and their front posts, under the roof's inner edge
    parts.append(poly_mesh([circle(R_ - 0.45, off=off), circle(Ri, off=off)], 0.6, boards, "gallery_floor", depth=0.6))
    for q in range(n):
        x_, y_ = circle(Ri + 0.15, off=off)[q]
        parts.append(cyl(0.16, H, (x_, y_, H / 2), wood, 8))
    rail = circle(Ri + 0.1, off=off)
    for q in range(n):  # the rail along the gallery front
        (x0, y0), (x1, y1) = rail[q], rail[(q + 1) % n]
        parts.append(box(math.dist((x0, y0), (x1, y1)), 0.12, 0.1, ((x0 + x1) / 2, (y0 + y1) / 2, 1.6), wood,
                         rot=math.atan2(y1 - y0, x1 - x0)))
    if play:  # the upper tiers' fronts: a dark band where they look out over the yard
        parts.append(poly_mesh([circle(Ri + 0.55, off=off), circle(Ri + 0.2, off=off)], H - 0.2, k["top"],
                               "gallery_front"))
    # the roof: each side a pair of slopes from a ridge halfway out, eaves past the wall, drawn back from the front
    r_in, r_out, r_mid = Ri + (1.0 if play else 0.8), R_ + 0.5, (Ri + 1.0 + R_ + 0.5) / 2

    def make(bm):
        def ring_at(r_, z):
            return [bm.verts.new((r_ * math.cos(off + 2 * math.pi * q / n), r_ * math.sin(off + 2 * math.pi * q / n), z))
                    for q in range(n)]
        o_, m_, i_ = ring_at(r_out, 0.0), ring_at(r_mid, 1.4), ring_at(r_in, 0.1)
        for q in range(n):
            q1 = (q + 1) % n
            bm.faces.new([o_[q], o_[q1], m_[q1], m_[q]])
            bm.faces.new([m_[q], m_[q1], i_[q1], i_[q]])
    roof = mesh_object("galleries", make, (cx, cy, H), (0, 0, ang))
    roof.data.materials.append(roof_mat)
    parts.append(roof)
    sx, sy = L(R_ + 0.9, 0)  # the way in: a porch through the galleries
    parts.append(box(3.0, 1.8, 3.0, (sx, sy, 1.5), wall, rot=ang + math.pi / 2))
    parts.append(gable(sx, sy, 3.0, 3.4, 2.2, 0.9, ang + math.pi / 2, roof_mat))
    if play:
        parts.append(poly_mesh([circle(Ri, off=off)], 0.03, earth, "playhouse_yard"))
        ws, ds = min(Ri * 1.15, 13.0), Ri * 0.75  # the stage: a third of the way in from the back
        s0 = -Ri - 0.3
        parts.append(box(ds, ws, 1.5, (*L(s0 + ds / 2, 0), 0.75), boards, rot=ang))
        parts.append(box(1.0, 1.4, 0.04, (*L(s0 + ds * 0.62, ws * 0.12), 1.52), k["top"], rot=ang))  # the trap
        hs = ds * 0.4  # the heavens: a slim canopy over the back of the stage, on two pillars at its front
        for t in (-ws * 0.36, ws * 0.36):
            parts.append(cyl(0.3, 5.5, (*L(s0 + hs, t), 2.75), k["gold"], 12))
        parts.append(gable(*L(s0 + hs / 2 + 0.2, 0), 5.5, ws * 0.86, hs + 0.4, 0.6, ang + math.pi / 2, roof_mat))
        parts.append(box(0.3, ws * 0.8, 4.5, (*L(s0 + 0.2, 0), 3.0), k["runner"], rot=ang))  # the hangings behind
        for t in (-ws * 0.3, ws * 0.15):  # what is set on the stage: a throne, a chest
            parts.append(box(0.8, 0.8, 1.2, (*L(s0 + ds * 0.8, t), 2.1), k["gold"] if t < 0 else wood, rot=ang))
        fx, fy = L(-R_ + depth / 2, 0)  # the flag over the tiring house: a play today
        parts.append(cyl(0.1, 3.0, (fx, fy, H + 2.0), wood, 6))
        parts.append(box(1.8, 1.1, 0.05, (*L(-R_ + depth / 2, 0.95), H + 3.2), k["runner"], rot=ang))
        for q in range(3):  # the ale seller's barrels by the door
            px, py = L(Ri - 1.2, -2.2 + q * 0.9)
            parts.append(cyl(0.4, 0.9, (px, py, 0.48), wood, 12))
    else:
        Rp = max(2.2, Ri - 2.2)
        steps = max(1, min(3, int((Ri - Rp) / 0.8)))
        w_ = (Ri - Rp - 0.3) / steps
        for j in range(steps):  # benches stepping down to the pit
            z = 1.5 - j * 0.4
            parts.append(poly_mesh([circle(Ri - j * w_, off=off), circle(Ri - (j + 1) * w_, off=off)], z, boards,
                                   f"pit_tier{j}", depth=z))
        parts.append(poly_mesh([circle(Rp + 0.3, off=off), circle(Rp, off=off)], 1.1, wood, "pit_barrier",
                               depth=1.1))
        sand = pbr("pit_sand", "dirt", 0, mult=1.2, tint=(0.9, 0.76, 0.52), grime=0.4)
        parts.append(poly_mesh([circle(Rp, off=off)], 0.04, sand, "pit_floor"))
        blood = colour("pit_stain", (0.22, 0.05, 0.03), 0.7)
        for _ in range(5):
            a_, d_ = rnd.uniform(0, 2 * math.pi), (Rp - 0.8) * math.sqrt(rnd.random())
            parts.append(blob(rnd.uniform(0.3, 0.7), (cx + d_ * math.cos(a_), cy + d_ * math.sin(a_), 0.04), blood,
                              0.05, 10))
        parts.append(cyl(0.2, 1.8, (cx, cy, 0.9), wood, 10))  # the stake, its iron ring and chain
        parts.append(cyl(0.3, 0.08, (cx, cy, 1.5), k["iron"], 12))
        for q in range(4):
            parts.append(box(0.3, 0.1, 0.06, (cx + 0.4 + q * 0.28, cy - 0.05 * q, 0.07), k["iron"], rot=0.3 * q))
        gx, gy = L(Rp + 0.15, 0)  # the gate in from the door side
        parts.append(box(0.35, 1.6, 1.3, (gx, gy, 0.65), k["top"], rot=ang))
        bx, by = L(-(Rp - 1.0), 0)  # the cage for the beasts against the barrier at the back
        parts.append(box(1.6, 2.2, 0.08, (bx, by, 1.6), k["iron"], rot=ang))
        for q in range(6):
            parts.append(box(0.06, 2.2, 1.6, (*L(-(Rp - 1.0) - 0.75 + q * 0.3, 0), 0.8), k["iron"], rot=ang))
    return parts, (cx, cy)


def cutaway(ring, kind, wall):
    """A trade's building with its roof off: its floor, its walls cut at waist height (a doorway on the street side),
    and inside what it is: a smithy's forge, anvil, quench tub and bench; an inn's or tavern's bar with its barrels,
    hearth and tables; a guildhall's long table on a red runner, the master's chair on a dais at its head; a
    bathhouse's pools; a brewery's copper kettles, mash tun and casks; a granary's bays of grain and its sacks."""
    k = inside_kit()
    (cx, cy), a, b, ang = extent(ring)
    if a < b:  # the long side along u
        a, b, ang = b, a, ang + math.pi / 2
    ux, uy = math.cos(ang), math.sin(ang)
    vx, vy = -uy, ux

    def L(s_, t):
        return cx + ux * s_ + vx * t, cy + uy * s_ + vy * t
    A, B = a / 2 - 0.5, b / 2 - 0.5  # inside the walls
    parts = [poly_mesh([ring], 0.05, k["earth"] if kind == "smithy" else k["boards"], name="cut_floor")]
    (dx, dy), _, _ = open_side(ring)
    door = max(range(4), key=lambda i: (ring[i][0] + ring[(i + 1) % 4][0] - 2 * cx) * dx +
               (ring[i][1] + ring[(i + 1) % 4][1] - 2 * cy) * dy)
    for i in range(4):  # the walls, cut at 1.3 m, a dark band on the cut
        (x0, y0), (x1, y1) = ring[i], ring[(i + 1) % 4]
        n = math.dist((x0, y0), (x1, y1))
        ex, ey = (x1 - x0) / n, (y1 - y0) / n
        nx, ny = ey, -ex  # in from this side
        if (cx - x0) * nx + (cy - y0) * ny < 0:
            nx, ny = -nx, -ny
        runs = [(0.0, n)] if i != door else [(0.0, n / 2 - 0.8), (n / 2 + 0.8, n)]
        for t0, t1 in runs:
            if t1 - t0 < 0.2:
                continue
            mx, my = x0 + ex * (t0 + t1) / 2 + nx * 0.25, y0 + ey * (t0 + t1) / 2 + ny * 0.25
            parts.append(box(t1 - t0, 0.5, 1.3, (mx, my, 0.65), wall, rot=math.atan2(ey, ex)))
            parts.append(box(t1 - t0, 0.5, 0.04, (mx, my, 1.32), k["top"], rot=math.atan2(ey, ex)))
    parts[0]["roof_z"] = 1.3
    wood = k["furniture"]

    def hearth(s_, t, w, d, z=0.9):  # a stone hearth against a wall, its coals glowing, lumps of coal on them
        x, y = L(s_, t)
        parts.append(box(w, d, z, (x, y, z / 2), STEP, rot=ang))
        parts.append(box(w - 0.5, d - 0.4, 0.04, (x, y, z + 0.01), k["coals"], rot=ang))
        for _ in range(6):
            px, py = L(s_ + rnd.uniform(-(w - 0.6) / 2, (w - 0.6) / 2), t + rnd.uniform(-(d - 0.5) / 2, (d - 0.5) / 2))
            blob(0.12, (px, py, z + 0.04), k["coal"], 0.5, 8)
        light_m(x, y, z + 0.6, "lamp")

    if kind == "smithy":  # the forge in the middle of the back wall, the anvil before it: the room's heart
        fs = -A * 0.3
        hearth(fs, B - 0.9, 2.4, 1.6)
        hx, hy = L(fs, B - 0.15)
        parts.append(box(2.6, 0.7, 3.4, (hx, hy, 1.7), STEP, rot=ang))  # the chimney breast, up through the cut wall
        box(0.7, 1.4, 0.45, (*L(fs + 1.75, B - 0.9), 0.6), k["leather"], rot=ang)  # the bellows
        parts.append(cyl(2.6, 0.01, (*L(fs, B - 2.6), 0.06), k["cinder"], 24))  # scale and cinders round the work
        ax, ay = L(fs, B - 3.0)  # the anvil on its stump, horn out
        cyl(0.45, 0.6, (ax, ay, 0.35), wood, 12)
        box(1.0, 0.42, 0.34, (ax, ay, 0.82), k["iron"], rot=ang)
        cyl(0.17, 0.5, (*L(fs + 0.72, B - 3.0), 0.86), k["iron"], 10, (0, math.pi / 2, ang))
        qx, qy = L(fs - 1.7, B - 2.6)  # the quench tub
        cyl(0.5, 0.65, (qx, qy, 0.37), wood, 14)
        cyl(0.44, 0.02, (qx, qy, 0.7), k["water"], 14)
        gx, gy = L(fs + 1.9, B - 2.9)  # the grindstone in its frame
        box(1.2, 0.7, 0.5, (gx, gy, 0.3), wood, rot=ang)
        cyl(0.5, 0.16, (gx, gy, 0.6), STEP, 18, (math.pi / 2, 0, ang))
        wx, wy = L(0.0, -B + 0.45)  # the bench along the front wall, tools laid out on it
        box(min(4.5, 2 * A - 2.0), 0.8, 0.9, (wx, wy, 0.5), wood, rot=ang)
        for j in range(7):
            tx, ty = L((j - 3) * 0.55, -B + 0.45 + rnd.uniform(-0.15, 0.15))
            box(0.45, 0.08, 0.05, (tx, ty, 0.97), k["iron"], rot=ang + rnd.uniform(-0.5, 0.5))
        for j in range(8):  # bar stock in a rack along the end wall
            box(0.06, 2.2, 0.06, (*L(A - 0.4 - j * 0.1, 0.0), 0.5), k["iron"], rot=ang + 0.03 * j)
        blob(0.85, (*L(-A + 1.0, B - 1.0), 0.1), k["coal"], 0.45)  # the coal heap in the corner
        wx2, wy2 = L(A * 0.5, -B + 2.2)  # a cartwheel waiting for its tyre
        cyl(0.75, 0.08, (wx2, wy2, 0.1), k["iron"], 24)
        cyl(0.68, 0.09, (wx2, wy2, 0.11), wood, 24)
        for j in range(6):
            box(1.35, 0.07, 0.05, (wx2, wy2, 0.17), wood, rot=j * math.pi / 6)
    elif kind in ("inn", "tavern"):
        bar = min(A * 1.2, 5.0)  # the bar along one long wall, the barrels behind it
        bx_, by_ = L(-A + bar / 2, B - 1.1)
        parts.append(box(bar, 0.6, 1.05, (bx_, by_, 0.55), wood, rot=ang))
        for j in range(int(bar / 0.75)):
            place_m(rnd.choice(k["barrels"]), *L(-A + 0.45 + j * 0.75, B - 0.3),
                    rot=rnd.uniform(0, 360), z=0.05)
            if rnd.random() < 0.5:
                mx, my = L(-A + 0.4 + j * 0.75, B - 1.1)
                cyl(0.06, 0.16, (mx, my, 1.16), rnd.choice((k["ale"], k["bottle"])), 10)
        hearth(A - 0.45, 0.0, 0.8, 1.8, z=0.5)  # the fire at the end wall
        # tables where they've been dragged to, not on a grid: each a good 3 m from the next and clear of the bar
        # and the fire; round or long, stools set round at odd angles, some pushed back, some missing
        tables = []
        for _ in range(60):
            s_, t = rnd.uniform(-A + 1.3, A - 1.8), rnd.uniform(-B + 1.1, B - 2.3)
            if all(math.dist((s_, t), q) > 3.0 for q in tables):
                tables.append((s_, t))
            if len(tables) >= max(2, int(4 * A * B / 9.0)):
                break
        for s_, t in tables:
            x, y = L(s_, t)
            spin = rnd.uniform(0, math.pi)
            if rnd.random() < 0.3:  # a long table with a bench along each side
                cs, sn = math.cos(ang + spin), math.sin(ang + spin)
                box(1.8, 0.75, 0.06, (x, y, 0.75), wood, rot=ang + spin)
                for sd in (-1, 1):
                    if rnd.random() < 0.85:
                        off = sd * (0.7 + rnd.uniform(0, 0.25))
                        box(1.6, 0.3, 0.05, (x - sn * off, y + cs * off, 0.45), wood, rot=ang + spin + rnd.uniform(-0.1, 0.1))
            else:
                cyl(0.55, 0.75, (x, y, 0.42), wood, 16)  # a round table, stools round it, mugs on it
                n = rnd.randint(2, 5)
                for q in range(n):
                    qa = spin + q * 2 * math.pi / n + rnd.uniform(-0.35, 0.35)
                    d_ = rnd.uniform(0.8, 1.15)
                    cyl(0.2, 0.45, (x + math.cos(qa) * d_, y + math.sin(qa) * d_, 0.27), wood, 10)
            for _ in range(rnd.randint(0, 3)):
                cyl(0.06, 0.16, (x + rnd.uniform(-0.3, 0.3), y + rnd.uniform(-0.3, 0.3), 0.88), k["ale"], 10)
    elif kind == "guildhall":  # a medieval hall: the high table across the dais, long tables down the sides
        tx, ty = L(-0.4, 0.0)
        parts.append(box(2 * A - 0.6, 2.0, 0.02, (tx, ty, 0.065), k["runner"], rot=ang))  # the red runner, the aisle
        hall = B >= 3.6  # wide enough for a table down each side of the aisle, else one down the middle
        lines = [(sd * (B - 1.55), sd) for sd in (-1, 1)] if hall else [(0.0, 0)]

        def place(cs_, t_, sd_):  # a chair (or a stool) at the table, its plate and cup before it
            box(0.45, 0.45, 0.5, (*L(cs_, t_ + sd_ * rnd.uniform(0.85, 1.3)), 0.3), wood,
                rot=ang + rnd.uniform(-0.5, 0.5))
            cyl(0.17, 0.02, (*L(cs_, t_ + sd_ * 0.33), 0.82), k["pewter"], 14)
            cyl(0.06, 0.14, (*L(cs_ + 0.3, t_ + sd_ * 0.4), 0.88), k["wine"], 10)

        for off0, wall_sd in lines:
            # a long run broken into tables of a few metres with gaps between, not quite in line; the side by the
            # fireplace leaves it room
            s0, s1 = -A + 1.4, A - 3.0
            while s1 - s0 > 1.6:
                n_ = min(s1 - s0, rnd.uniform(3.2, 5.5))
                if wall_sd == -1 and s0 < 1.5 and s0 + n_ > -1.5:  # the hearth's place
                    n_ = -1.5 - s0
                    if n_ < 1.6:
                        s0 = 1.6
                        continue
                mid, off, turn = s0 + n_ / 2, off0 + rnd.uniform(-0.15, 0.15), rnd.uniform(-0.04, 0.04)
                parts.append(box(n_, 1.1, 0.06, (*L(mid, off), 0.78), k["cloth"], rot=ang + turn))
                if wall_sd:  # a bench against the wall behind it, chairs on the aisle side, a few gone
                    box(n_, 0.4, 0.45, (*L(mid, off + wall_sd * 0.85), 0.25), wood, rot=ang + turn)
                for j in range(int(n_ / 1.1 if wall_sd else n_ / 1.3)):
                    cs_ = s0 + 0.6 + j * (1.1 if wall_sd else 1.3) + rnd.uniform(-0.15, 0.15)
                    for sd in ((-wall_sd,) if wall_sd else (-1, 1)):
                        if rnd.random() > 0.25:
                            place(cs_, off, sd)
                    if wall_sd and rnd.random() > 0.3:  # the bench's places
                        cyl(0.17, 0.02, (*L(cs_, off + wall_sd * 0.33), 0.82), k["pewter"], 14)
                dishes = max(1, int(n_ / 2.2))
                for j in range(dishes):  # down the middle: platters, a loaf or a joint on each
                    q = s0 + (j + 0.5) * n_ / dishes + rnd.uniform(-0.3, 0.3)
                    cyl(0.3, 0.03, (*L(q, off), 0.82), k["pewter"], 16)
                    blob(0.16, (*L(q, off), 0.86), k["ale"], 0.6, 8)
                s0 += n_ + rnd.uniform(1.2, 2.0)
        # the dais across the end, the high table on it facing down the hall, the master's gilt chair at its middle
        dw = min(2 * B - 1.0, 7.0)
        hx, hy = L(A - 1.3, 0.0)
        parts.append(box(2.4, dw, 0.35, (hx, hy, 0.18), STEP, rot=ang))
        parts.append(box(0.9, dw - 1.4, 0.06, (*L(A - 1.7, 0.0), 1.1), k["cloth"], rot=ang))
        for j in range(int((dw - 1.6) / 0.9)):
            t_ = -(dw - 1.6) / 2 + 0.45 + j * 0.9
            if abs(t_) > 0.5:
                box(0.45, 0.45, 0.5, (*L(A - 1.0, t_), 0.6), wood, rot=ang + rnd.uniform(-0.3, 0.3))
            cyl(0.17, 0.02, (*L(A - 1.55, t_), 1.14), k["pewter"], 14)
        mx_, my_ = L(A - 0.85, 0.0)
        box(0.8, 0.9, 0.9, (mx_, my_, 0.8), k["runner"], rot=ang)
        box(0.2, 0.9, 1.5, (mx_ + ux * 0.35, my_ + uy * 0.35, 1.0), k["gold"], rot=ang)
        hearth(0.0, -B + 0.45, 1.8, 0.8, z=0.5)  # a fireplace in the long wall
        for sd in (-1, 1):  # chests of the guild's records in the corners by the door end
            box(1.0, 0.6, 0.6, (*L(-A + 0.8, sd * (B - 0.6)), 0.35), wood, rot=ang)
        if not hall:  # a narrow hall: a sideboard opposite the fire, benches along the walls
            box(2.4, 0.6, 0.9, (*L(0.0, B - 0.35), 0.5), wood, rot=ang)
            for j in range(4):
                if j % 2:
                    cyl(0.2, 0.03, (*L(-0.9 + j * 0.6, B - 0.35), 0.97), k["pewter"], 14)
                else:
                    cyl(0.09, 0.3, (*L(-0.9 + j * 0.6, B - 0.35), 1.1), k["pewter"], 10)
            if B >= 2.6:
                for sd in (-1, 1):
                    for lo, hi in ((-A + 1.5, -1.5), (1.5, A - 2.6)):
                        if hi - lo > 1.2:
                            box(hi - lo, 0.4, 0.45, (*L((lo + hi) / 2, sd * (B - 0.25)), 0.25), wood, rot=ang)
        lx, ly = L(A - 3.2, 1.4)  # the lectern below the dais, the guild's book open on it
        box(0.6, 0.5, 1.1, (lx, ly, 0.6), wood, rot=ang)
        box(0.5, 0.36, 0.03, (lx, ly, 1.17), k["book"], rot=ang)
    elif kind == "bathhouse":  # the great bath in the middle, a hot plunge at the end, benches round the walls
        pool = colour("bath_water", (0.12, 0.42, 0.48), 0.05)
        hot = colour("hot_water", (0.2, 0.45, 0.42), 0.05)
        pl, pw = max(2.0, 2 * A - 4.2), max(1.5, 2 * B - 3.0)
        px, py = L(-1.0, 0.0)
        parts.append(box(pl + 0.8, pw + 0.8, 0.35, (px, py, 0.2), STEP, rot=ang))  # its stone kerb
        parts.append(box(pl, pw, 0.04, (px, py, 0.36), pool, rot=ang))
        for j in range(3):  # steps down at one end
            parts.append(box(0.35, pw * 0.5, 0.03, (*L(-1.0 - pl / 2 + 0.2 + j * 0.35, 0.0), 0.39 - j * 0.01), STEP,
                             rot=ang))
        hx, hy = L(A - 1.3, 0.0)
        parts.append(cyl(1.15, 0.4, (hx, hy, 0.22), STEP, 20))
        parts.append(cyl(0.9, 0.03, (hx, hy, 0.43), hot, 20))
        for sd in (-1, 1):  # benches along the long walls
            box(2 * A - 2.5, 0.45, 0.45, (*L(-0.6, sd * (B - 0.3)), 0.28), STEP, rot=ang)
        for j in range(4):  # towels and oil jars on the benches
            cyl(0.12, 0.3, (*L(-A + 1.5 + j * 1.3, B - 0.3), 0.65), k["ale"], 10)
        light_m(hx, hy, 1.0, "lamp")
    elif kind == "brewery":  # copper kettles over fires, the mash tun, the casks filled
        copper = colour("copper_kettle", (0.62, 0.3, 0.14), 0.35)
        copper.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.85
        wort = colour("wort", (0.18, 0.09, 0.03), 0.1)
        for j, s_ in enumerate((-A + 1.4, -A + 3.9)):
            if s_ > A - 1.2:
                break
            x, y = L(s_, B - 1.4)
            parts.append(cyl(1.3, 0.5, (x, y, 0.3), STEP, 20))  # the fire's brick base
            parts.append(cyl(1.1, 1.1, (x, y, 1.0), copper, 24))
            parts.append(cyl(0.95, 0.02, (x, y, 1.56), wort, 24))
        mx, my = L(A - 1.5, B - 1.4)  # the mash tun: a broad wooden vat
        parts.append(cyl(1.2, 1.0, (mx, my, 0.55), wood, 24))
        parts.append(cyl(1.08, 0.02, (mx, my, 1.06), colour("mash", (0.6, 0.45, 0.22), 0.9), 24))
        for j in range(max(1, int((2 * A - 1.0) / 0.75))):  # the casks along the far wall
            place_m(rnd.choice(k["barrels"]), *L(-A + 0.5 + j * 0.75, -B + 0.4), rot=rnd.uniform(0, 360), z=0.05)
        gap0, gap1 = -A + (5.3 if -A + 3.9 <= A - 1.2 else 2.8), A - 2.9
        if gap1 - gap0 > 1.8:  # the coolship: a broad shallow tray where the wort cools
            parts.append(box(gap1 - gap0, 2.0, 0.45, (*L((gap0 + gap1) / 2, B - 1.3), 0.25), wood, rot=ang))
            parts.append(box(gap1 - gap0 - 0.3, 1.7, 0.02, (*L((gap0 + gap1) / 2, B - 1.3), 0.48), wort, rot=ang))
        foam = colour("ferment", (0.62, 0.48, 0.26), 0.9)  # the wort's froth: tan, not white
        t0, t1 = -B + 1.5, B - 2.8  # between the casks and the kettles
        rows = max(1, min(3, int((t1 - t0) / 2.3)))
        r_ = min(0.95, max(0.55, (t1 - t0) / rows / 2 - 0.12))
        # the fermenting vats take the brewhouse end, at most four deep; past them the store: casks stacked in
        # blocks with gangways between, the malt heaped on the floor, its sacks piled by it
        pitch = 2 * r_ + 0.45
        cols = max(1, min(4, int(min(2 * A - 3.6, A * 1.1) / pitch)))
        for i in range(cols):  # some frothing, some lidded
            for j in range(rows):
                x, y = L(-A + 1.0 + r_ + i * pitch + rnd.uniform(-0.1, 0.1),
                         t0 + (j + 0.5) * (t1 - t0) / rows + rnd.uniform(-0.1, 0.1))
                parts.append(cyl(r_, 1.2, (x, y, 0.6), wood, 20))
                parts.append(cyl(r_ - 0.13, 0.02, (x, y, 1.21), wood if rnd.random() < 0.35 else foam, 20))
        s0 = -A + 1.0 + cols * pitch + 0.6  # where the store begins
        sack = colour("malt_sack", (0.55, 0.43, 0.27), 0.95)
        malt = colour("malt", (0.62, 0.42, 0.18), 0.95)
        if A - 1.0 - s0 > 2.0:
            ms = min(A - 1.6, s0 + 1.6)
            blob(1.3, (*L(ms, t1 - 1.0), 0.0), malt, 0.3)  # the malt spread to dry
            for _ in range(6):
                blob(0.48, (*L(ms + rnd.uniform(-1.2, 1.2), t0 + rnd.uniform(0.2, 1.2)), 0.25), sack, 0.6)
            q = ms + 2.0
            while q < A - 1.3:  # blocks of casks, two by three, gangways between the blocks
                p_ = t0 + 0.2
                while p_ + 1.5 < t1 + 1.0:
                    for i in range(2):
                        for j in range(3):
                            if rnd.random() < 0.85:
                                place_m(rnd.choice(k["barrels"]), *L(q + i * 0.75, p_ + j * 0.75),
                                        rot=rnd.uniform(0, 360), z=0.05)
                    p_ += 3.4
                q += 2.6
        else:
            for j in range(6):
                blob(0.48, (*L(A - 1.1 + rnd.uniform(-0.4, 0.4), rnd.uniform(t0, t1)), 0.25), sack, 0.6)
    elif kind == "granary":  # bays of grain heaped behind low boards, sacks stacked down the middle
        grain = colour("grain", (0.82, 0.64, 0.3), 0.95)
        sack = colour("grain_sack", (0.72, 0.62, 0.42), 0.95)
        bays = max(2, int((2 * A) / 2.6))
        for j in range(bays):
            s_ = -A + (j + 0.5) * 2 * A / bays
            for sd in (-1, 1):
                x, y = L(s_, sd * (B - 1.0))
                blob(1.0, (x, y, 0.1), grain, 0.4)
                if j:
                    box(0.12, 1.8, 0.7, (*L(-A + j * 2 * A / bays, sd * (B - 1.0)), 0.4), wood, rot=ang)
        for j in range(int((2 * A - 1.5) / 0.7)):
            blob(0.34, (*L(-A + 1.0 + j * 0.7, rnd.uniform(-0.25, 0.25)), 0.22), sack, 0.55)
    return parts, (cx, cy)


def dome(cx, cy, z, r, mat):
    """A dome on a roof: a squashed half sphere on a low drum, a finial on top."""
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=(cx, cy, z), segments=32, ring_count=16)
    d = bpy.context.active_object
    d.scale = (1, 1, 0.85)
    bpy.ops.object.transform_apply(scale=True)
    d.data.materials.append(mat)
    bpy.ops.object.shade_smooth()
    drum = cyl(r * 1.04, 0.6, (cx, cy, z + 0.1), mat, verts=32)
    tip = cyl(0.12, 0.9, (cx, cy, z + r * 0.85 + 0.4), BOARD, verts=8)
    return [d, drum, tip]


def roof_terrace(ring, z, kit):
    """What a flat roof in dry country holds: a rug or two, pots, a striped awning on poles, a stair hut."""
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    if min(max(xs) - min(xs), max(ys) - min(ys)) < 4.5:
        return
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)

    def spot(u0=0.15, u1=0.5):  # somewhere well inside the parapet: from the middle towards a corner
        vx, vy = rnd.choice(ring)
        u = rnd.uniform(u0, u1)
        return cx + (vx - cx) * u, cy + (vy - cy) * u

    if rnd.random() < 0.6:
        place_m(rnd.choice(kit["rugs"]), *spot(), rot=rnd.uniform(0, 360), z=z)
    for _ in range(rnd.randint(0, 3)):
        place_m(rnd.choice(kit["pots"]), *spot(0.3, 0.6), z=z)
    if rnd.random() < 0.45:
        place_m(rnd.choice(kit["awnings"]), *spot(0.1, 0.35), rot=rnd.uniform(0, 360), z=z)
    if rnd.random() < 0.5:
        place_m(kit["stair"], *spot(0.5, 0.65), rot=rnd.uniform(0, 360), z=z)


def terrace_kit(wall_mat):
    """Templates for roof terraces: rugs, potted plants, striped awnings, a stair hut in the house's own wall."""
    pots = []
    for k, c in enumerate([(0.55, 0.28, 0.15), (0.62, 0.4, 0.25), (0.45, 0.3, 0.2)]):
        clay = colour(f"pot{k}", c, 0.8)
        leaf = colour(f"potplant{k}", parched((0.1, 0.22, 0.07), 0.4), 0.9)
        pots.append(template([cyl(0.28, 0.55, (0, 0, 0.28), clay, verts=16), blob(0.3, (0, 0, 0.62), leaf, 0.6, 10)],
                             f"pot{k}"))
    wood = pbr("awning_wood", "planks", 0)
    awnings = []
    for v in ("a", "b", "c"):
        canvas = stripes(f"awning_{v}", *STRIPES[v], width=0.3)
        objs = [box(3.0, 2.2, 0.04, (0, 0, 2.1), canvas)]
        objs += [box(0.08, 0.08, 2.1, (x, y, 1.05), wood) for x in (-1.4, 1.4) for y in (-1.0, 1.0)]
        awnings.append(template(objs, f"awning_{v}"))
    stair = template([box(1.6, 1.4, 1.8, (0, 0, 0.9), wall_mat), box(0.7, 0.05, 1.3, (0, -0.71, 0.65), SOOT)],
                     "stair_hut")
    return {"rugs": [template(rug(k), f"roofrug{k}") for k in range(3)], "pots": pots, "awnings": awnings,
            "stair": stair}


def verge_material():
    """Trodden earth and grime in patches: noise decides where it shows, so the band frays into the ground under it."""
    m = bpy.data.materials.new("verge")
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b, out = N["Principled BSDF"], N["Material Output"]
    b.inputs["Roughness"].default_value = 0.95
    tc = N.new("ShaderNodeTexCoord")
    tone = N.new("ShaderNodeTexNoise")
    tone.inputs["Scale"].default_value = 1.4
    tone.inputs["Detail"].default_value = 8
    L.new(tc.outputs["Object"], tone.inputs["Vector"])
    ramp = N.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.2, 0.15, 0.1, 1)
    ramp.color_ramp.elements[1].color = (0.42, 0.34, 0.24, 1)
    L.new(tone.outputs["Fac"], ramp.inputs["Fac"])
    L.new(ramp.outputs["Color"], b.inputs["Base Color"])
    patch = N.new("ShaderNodeTexNoise")
    patch.inputs["Scale"].default_value = 0.7
    patch.inputs["Detail"].default_value = 10
    patch.inputs["Roughness"].default_value = 0.65
    L.new(tc.outputs["Object"], patch.inputs["Vector"])
    mr = N.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 0.42, 0.6
    mr.inputs["To Max"].default_value = 0.85
    L.new(patch.outputs["Fac"], mr.inputs["Value"])
    clear = N.new("ShaderNodeBsdfTransparent")
    mix = N.new("ShaderNodeMixShader")
    L.new(mr.outputs["Result"], mix.inputs[0])
    L.new(clear.outputs[0], mix.inputs[1])
    L.new(b.outputs[0], mix.inputs[2])
    L.new(mix.outputs[0], out.inputs["Surface"])
    return m


def grass_material(name, rgb):
    """Grass without a scan (so nothing repeats): broad patches of lusher and drier green, clumps of darker tufts and
    a little yellow, with fine bump; it reads like the painted grass of drawn maps."""
    rgb = parched(rgb)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    b.inputs["Roughness"].default_value = 0.9
    tc = N.new("ShaderNodeTexCoord")
    col = None
    for scale, lo, hi, tint in ((0.08, 0.3, 0.7, (1.15, 1.08, 0.8)), (0.5, 0.4, 0.65, (0.88, 0.92, 0.85)),
                                (5.0, 0.45, 0.75, (0.92, 0.95, 0.88))):
        nz = N.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = scale
        nz.inputs["Detail"].default_value = 6
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = lo, hi
        L.new(nz.outputs["Fac"], mr.inputs["Value"])
        mx = N.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        L.new(mr.outputs["Result"], mx.inputs[0])
        if col is None:
            mx.inputs[6].default_value = (*rgb, 1)
        else:
            L.new(col, mx.inputs[6])
        mx.inputs[7].default_value = (rgb[0] * tint[0], rgb[1] * tint[1], rgb[2] * tint[2], 1)
        col = mx.outputs[2]
    L.new(col, b.inputs["Base Color"])
    fine = N.new("ShaderNodeTexNoise")
    fine.inputs["Scale"].default_value = 18
    L.new(tc.outputs["Object"], fine.inputs["Vector"])
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    L.new(fine.outputs["Fac"], bump.inputs["Height"])
    L.new(bump.outputs[0], b.inputs["Normal"])
    return m


def canopy(seed):
    """A tree as the references paint one: many leafy lobes in three greens, lit tops and darker undersides, the
    outline ragged; lumpy, not three smooth balls."""
    r_ = random.Random(seed)
    greens = [leaves(f"leafA{seed}", (0.13, 0.24, 0.07)), leaves(f"leafB{seed}", (0.2, 0.32, 0.09)),
              leaves(f"leafC{seed}", (0.1, 0.19, 0.06))]
    objs = [cyl(0.25, 3.0, (0, 0, 1.5), colour("bark", (0.22, 0.15, 0.09), 0.9), 8)]
    for i in range(26):
        a, d = r_.uniform(0, 2 * math.pi), 2.3 * math.sqrt(r_.random())
        rad = r_.uniform(0.55, 1.05) * (1.15 - d / 4)
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=rad,
                                              location=(d * math.cos(a), d * math.sin(a), 3.3 + r_.uniform(-0.2, 0.9) - d * 0.25))
        o = bpy.context.active_object
        o.scale = (1, 1, 0.75)
        o.data.materials.append(greens[0] if d > 1.6 else r_.choice(greens))
        disp = o.modifiers.new("lumps", "DISPLACE")
        tex = bpy.data.textures.new(f"lump{seed}_{i}", "CLOUDS")
        tex.noise_scale = 0.35
        disp.texture, disp.strength = tex, 0.25
        objs.append(o)
    return objs


def field_material():
    """Ploughed strips: furrows (waves) over the dirt scan, each field turned its own way by the object's noise."""
    m = pbr("field", "dirt", 0, mult=1.0, tint=(0.75, 0.62, 0.42), grime=0.3)
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    tc = N.new("ShaderNodeTexCoord")
    wave = N.new("ShaderNodeTexWave")
    wave.inputs["Scale"].default_value = 1.4
    wave.inputs["Distortion"].default_value = 0.6
    L.new(tc.outputs["Object"], wave.inputs["Vector"])
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.5
    L.new(wave.outputs["Fac"], bump.inputs["Height"])
    L.new(bump.outputs[0], b.inputs["Normal"])
    return m


def merlons(ring, z, mat, inset=0.3, pitch=1.15, skip=3.5):
    """Crenellations: a merlon every ``pitch`` along each long edge of a ring, set ``inset`` in from the face."""
    area2 = sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))
    side = 1 if area2 > 0 else -1  # inward normal on the left of a counter-clockwise ring
    for i in range(len(ring)):
        (ax, ay), (bx, by) = ring[i - 1], ring[i]
        L_ = math.dist((ax, ay), (bx, by))
        if L_ < skip:
            continue
        ux, uy = (bx - ax) / L_, (by - ay) / L_
        nx, ny = -uy * side, ux * side
        n = int(L_ / pitch)
        for k in range(n):
            t = (k + 0.5) * L_ / n
            box(0.6, 0.42, 0.75, (ax + ux * t + nx * inset, ay + uy * t + ny * inset, z + 0.37), mat,
                rot=math.atan2(uy, ux))


def build_tufts(tufts):
    """Grass tufts, flower clumps and low bushes scattered over open grass (a few templates, instanced)."""
    if not tufts:
        return
    g1, g2, g3 = (colour("tuft_a", parched((0.12, 0.2, 0.05), 0.8), 0.9),
                  colour("tuft_b", parched((0.24, 0.3, 0.08), 0.8), 0.9), colour("tuft_c", parched((0.3, 0.3, 0.1), 0.8), 0.9))
    petals = [colour(f"petal{k}", c, 0.7) for k, c in
              enumerate([(0.85, 0.82, 0.7), (0.85, 0.7, 0.15), (0.45, 0.25, 0.6), (0.7, 0.15, 0.12)])]
    kit = {"tuft": [], "flowers": [], "bush": []}
    for k in range(4):
        r_ = random.Random(70 + k)
        kit["tuft"].append(template([blob(r_.uniform(0.1, 0.2), (r_.uniform(-0.3, 0.3), r_.uniform(-0.3, 0.3), 0.04),
                                         r_.choice((g1, g2, g3)), 0.5, 8) for _ in range(6)], f"tuft{k}"))
        fl = [blob(0.3, (0, 0, 0.05), g1, 0.4, 10)]
        pc = petals[k]
        fl += [blob(0.06, (r_.uniform(-0.28, 0.28), r_.uniform(-0.28, 0.28), 0.16), pc, 0.8, 6) for _ in range(9)]
        kit["flowers"].append(template(fl, f"flowers{k}"))
        kit["bush"].append(template([blob(r_.uniform(0.4, 0.6), (r_.uniform(-0.35, 0.35), r_.uniform(-0.3, 0.3),
                                                                 0.3), leaves(f"bush{k}{j}", parched((0.1 + 0.03 * j, 0.22, 0.07), 0.85)),
                                         0.7, 10) for j in range(3)], f"bush{k}"))
    for x, y, kind in tufts:
        at(x, y, "tuft")
        place_m(rnd.choice(kit[kind]), x, y, rot=rnd.uniform(0, 360), z=0.03)


def build_hedges(lines):
    """Hedgerows: lumpy chunks of dark leaves strung along a line, each chunk a few blobs, no two alike."""
    if not lines:
        return
    greens = [leaves(f"hedge{k}", c) for k, c in enumerate([(0.1, 0.2, 0.06), (0.14, 0.25, 0.07), (0.12, 0.22, 0.09)])]
    chunks = []
    for k in range(4):
        r_ = random.Random(40 + k)
        objs = [blob(r_.uniform(0.55, 0.8), (r_.uniform(-0.4, 0.4), r_.uniform(-0.25, 0.25), r_.uniform(0.6, 0.9)),
                     greens[(k + j) % 3], 0.75, 10) for j in range(3)]
        chunks.append(template(objs, f"hedge_chunk{k}"))
    for line in lines:
        at(*line[0][:2], "hedge")
        for i in range(1, len(line)):
            (ax, ay), (bx, by) = line[i - 1][:2], line[i][:2]
            L_ = math.dist((ax, ay), (bx, by))
            n = max(1, int(L_ / 0.9))
            for k in range(n):
                t = (k + rnd.uniform(0.3, 0.7)) / n
                place_m(rnd.choice(chunks), ax + (bx - ax) * t, ay + (by - ay) * t, rot=rnd.uniform(0, 360), z=0.02)


def build_walls(walls, towers, gates):
    """Town walls: the wall's footprint raised 6 m in dressed stone, a flagged wall walk along its top between two
    rows of merlons; round towers at its corners, some crenellated, some under a slate cone; at each gate an arch
    across the gap between its two towers, the road running on beneath."""
    if not (walls or towers):
        return
    stone = pbr("wallstone", "stone_wall", 0, mult=0.8, tint=(0.9, 0.86, 0.8), grime=0.4)
    walk = pbr("wallwalk", "flagstone", 0, mult=2.2, tint=(0.95, 0.9, 0.82), gain=1.2, grime=0.5)  # flags that read
    cap = pbr("merlon", "flagstone", 0, mult=4.0, tint=(0.8, 0.82, 0.86), gain=1.5, grime=0.1)  # pale grey, not crate-brown
    slate = pbr("tower_slate", "roof_slate", 0, tint=(0.85, 0.9, 1.05), gain=1.1, grime=0.3,
                grime_colour=(0.1, 0.1, 0.11))
    for r in walls:
        poly_mesh(r, 6.0, walk, "wall", depth=6.0, side_mat=stone)
        merlons(r[0], 6.0, cap)
        ivy(r[0], 6.0, COND["ivy"], seed=len(r[0]))
    rnd_ = random.Random(5)
    for x, y, rad in towers:
        cyl(rad, 8.0, (x, y, 4.0), stone, 32)
        ivy([(x + rad * math.cos(a), y + rad * math.sin(a)) for a in (2 * math.pi * k / 16 for k in range(16))], 8.0,
            COND["ivy"], seed=int(x * 7 + y), spill=False)
        if rnd_.random() < 0.5:  # a slate cone
            bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=rad + 0.35, depth=4.2, location=(x, y, 10.1))
            bpy.context.active_object.data.materials.append(slate)
        else:  # an open top: a flagged floor inside a ring of merlons
            cyl(rad - 0.05, 0.1, (x, y, 8.05), walk, 32)
            n = max(8, int(2 * math.pi * rad / 1.15))
            for k in range(n):
                a = 2 * math.pi * k / n
                box(0.6, 0.45, 0.75, (x + (rad - 0.3) * math.cos(a), y + (rad - 0.3) * math.sin(a), 8.45), cap,
                    rot=a + math.pi / 2)
    for g in gates:  # the gate's arch: a stone span at wall height between its towers, crenellated both sides
        x, y, w = g[:3]
        ang = g[3] if len(g) > 3 else 0.0
        span = g[4] if len(g) > 4 else 8.0
        ca, sa = math.cos(ang), math.sin(ang)
        pts = [(x + ca * dx - sa * dy, y + sa * dx + ca * dy) for dx, dy in
               ((-span / 2, -w / 2 - 0.3), (span / 2, -w / 2 - 0.3), (span / 2, w / 2 + 0.3), (-span / 2, w / 2 + 0.3))]
        poly_mesh([pts], 6.4, walk, "gate", depth=2.4, side_mat=stone)
        merlons(pts, 6.4, cap)


def build_bridges(bridges):
    deck = pbr("bridge", "flagstone", 0, mult=0.8, tint=(0.8, 0.77, 0.72))
    for r in bridges:
        poly_mesh(r, 0.3, deck, "bridge", depth=1.2)
    return


def ridge_cap(ring, parts):
    """A dark ridge line along a gabled roof's top, so each roof reads as two slopes."""
    if len(ring) != 4 or not parts:
        return []
    roof = next((q for q in parts if q.name.startswith("roof")), None)
    if roof is None:
        return []
    bpy.context.view_layer.update()
    top = max(v.co.z for v in roof.data.vertices)
    ends = [roof.matrix_world @ v.co for v in roof.data.vertices if abs(v.co.z - top) < 1e-4]
    if len(ends) == 2:
        (ax, ay, _), (bx, by, _) = ends
        L_ = math.dist((ax, ay), (bx, by))
        return [box(L_, 0.3, 0.2, ((ax + bx) / 2, (ay + by) / 2, top + 0.08), RIDGE, rot=math.atan2(by - ay, bx - ax))]
    return []


def dress_squares(squares):
    """A market on every square big enough: stalls turned this way and that with goods heaped round them, a well."""
    if not squares:
        return
    rnd.seed("stalls")
    stalls = [template(stall(v), f"stall_{v}") for v in STRIPES] +         [template(pavilion(v), f"tent_{v}") for v in STRIPES] + [template(rug(k), f"rug_{k}") for k in range(3)]
    for t in stalls:
        t.scale = (STALL,) * 3
    goods = {k: gltf(v) for k, v in {"crate": "wooden_crate_01", "crate2": "wooden_crate_02", "barrel": "wine_barrel_01",
                                     "barrel2": "barrel_03", "basket": "wicker_basket_01"}.items()}
    for t in goods.values():
        t.scale = (PROP,) * 3
    w = template(well(), "well")
    for r in squares:
        ring = r[0]
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        area = abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(xs)))) / 2
        if area < 120:
            continue
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        at(cx, cy, "square")
        place_m(w, cx, cy, z=0.04)
        # rows of stalls along the square's long axis, aisles between them, kept off the edge and the well
        i = max(range(len(ring)), key=lambda j: math.dist(ring[j], ring[(j + 1) % len(ring)]))
        ang = math.atan2(ring[(i + 1) % len(ring)][1] - ring[i][1], ring[(i + 1) % len(ring)][0] - ring[i][0])
        ca, sa = math.cos(ang), math.sin(ang)

        def inside(x, y, margin):
            hit = False
            for k in range(len(ring)):
                (ax, ay), (bx, by) = ring[k], ring[(k + 1) % len(ring)]
                if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                    hit = not hit
                if margin and math.dist((x, y), (ax + (bx - ax) * 0.5, ay + (by - ay) * 0.5)) < 0:
                    pass
            if not hit:
                return False
            for k in range(len(ring)):  # distance to each edge
                (ax, ay), (bx, by) = ring[k], ring[(k + 1) % len(ring)]
                dx, dy = bx - ax, by - ay
                t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
                if math.dist((x, y), (ax + dx * t, ay + dy * t)) < margin:
                    return False
            return True

        half = math.sqrt(area) * 0.75
        v = -half
        row = 0
        while v <= half:
            u = -half + rnd.uniform(0, 2)
            while u <= half:
                x, y = cx + u * ca - v * sa, cy + u * sa + v * ca
                edge_ = not inside(x, y, 11.0)  # the references crowd stalls along a square's edges
                if inside(x, y, 4.0) and math.dist((x, y), (cx, cy)) > 6 and rnd.random() < (0.95 if edge_ else 0.6):
                    face = 0 if row % 2 == 0 else 180  # pairs of rows face each other across an aisle
                    jx, jy = rnd.uniform(-0.5, 0.5), rnd.uniform(-0.4, 0.4)
                    place_m(rnd.choice(stalls), x + jx, y + jy, rot=math.degrees(ang) + face + rnd.uniform(-7, 7), z=0.04)
                    bx_, by_ = -math.sin(ang + math.radians(face)) * 2.0, math.cos(ang + math.radians(face)) * 2.0
                    for _ in range(rnd.randint(2, 4)):  # goods heaped behind the stall
                        place_m(goods[rnd.choice(list(goods))], x - bx_ + rnd.uniform(-1.2, 1.2),
                                y - by_ + rnd.uniform(-0.6, 0.6), rot=rnd.uniform(0, 360), z=0.04)
                u += rnd.uniform(4.0, 5.2)
            v += 4.4 if row % 2 == 0 else 6.5  # stall backs close, then a wide aisle
            row += 1


def build_graves(graves):
    """A churchyard's graves, heads to the west: a grassed mound with a headstone (some leaning), a flat ledger stone,
    now and then a tomb chest; a fresh one bare earth."""
    if not graves:
        return
    stone = pbr("gravestone", "stone_wall", 0, mult=0.6, tint=(0.82, 0.82, 0.8), gain=1.2, grime=0.6)
    lichen = pbr("ledger", "flagstone", 0, mult=0.5, tint=(0.75, 0.76, 0.7), grime=0.8)
    turf = colour("grave_turf", (0.2, 0.27, 0.11), 1.0)
    soil = colour("grave_soil", (0.25, 0.18, 0.11), 1.0)
    for x, y, kind in graves:
        at(x, y, "grave")
        ang = rnd.uniform(-0.06, 0.06)
        ca, sa = math.cos(ang), math.sin(ang)
        hx, hy = x - ca * 0.95, y - sa * 0.95  # the head, at the west end
        if kind == "tomb":
            box(2.1, 1.0, 0.75, (x, y, 0.38), stone, rot=ang)
            box(2.3, 1.2, 0.1, (x, y, 0.8), lichen, rot=ang)
            continue
        if kind == "ledger":
            box(1.9, 0.9, 0.14, (x, y, 0.08), lichen, rot=ang)
            continue
        mound = blob(0.95, (x + ca * 0.1, y + sa * 0.1, 0.0), soil if rnd.random() < 0.15 else turf, 0.14, 12)
        mound.scale[1] = 0.45
        mound.rotation_euler[2] = ang
        if kind == "stone":
            lean = rnd.uniform(-0.35, 0.1) if rnd.random() < 0.3 else 0.0
            o = box(0.18, 0.65, 0.75, (0, 0, 0.375), stone)
            o.matrix_world = Matrix.Translation((hx, hy, 0)) @ Matrix.Rotation(ang, 4, "Z") @                 Matrix.Rotation(lean, 4, "Y") @ o.matrix_world


def clutter_kit(kinds, baskets, sk):
    """What stands against a house, by name: (place(x, y, wall angle), weight, village factor, town factor)."""
    wood = pbr("logs", "planks", 0, mult=1.0, tint=(0.6, 0.45, 0.3))
    bark = colour("log_end", (0.5, 0.36, 0.22), 0.9)
    hay = colour("hay", (0.78, 0.65, 0.32), 0.95)
    water = colour("trough_water", (0.05, 0.12, 0.14), 0.1)
    cloth = [colour(f"linen{i}", c, 0.9) for i, c in enumerate([(0.85, 0.82, 0.74), (0.6, 0.2, 0.15), (0.3, 0.4, 0.6)])]
    soil = colour("pot_soil", (0.12, 0.08, 0.05), 1.0)
    pot = colour("pot", (0.55, 0.28, 0.16), 0.7)
    flowers = [colour(f"flower{i}", c, 0.6) for i, c in enumerate([(0.8, 0.15, 0.2), (0.9, 0.75, 0.2), (0.6, 0.3, 0.75)])]
    bench_t = gltf("painted_wooden_bench")
    bench_t.scale = (PROP,) * 3
    cart_t = template(cart(), "cart_k")

    def at_wall(objs, x, y, ang):
        for o in objs:
            o.rotation_euler = (0, 0, math.radians(ang))
        return objs

    def heap(x, y, ang):
        for _ in range(rnd.randint(2, 5)):
            k = rnd.choice(["barrel", "barrel2", "crate", "crate", "crate2", "bucket"])
            o = place_m(kinds[k], x + rnd.uniform(-0.9, 0.9), y + rnd.uniform(-0.9, 0.9), rot=rnd.uniform(0, 360), z=0.02)
            if k.startswith("crate") and rnd.random() < 0.3:
                place_m(kinds["crate2"], o.location.x, o.location.y, rot=rnd.uniform(0, 360), z=0.02 + 0.55 * PROP)
        if rnd.random() < 0.5:
            place_m(sk, x, y, rot=rnd.uniform(0, 360), z=0.02)

    def woodpile(x, y, ang):
        a = math.radians(ang)
        for row in range(3):
            for k in range(6 - row):
                off = (k - (5 - row) / 2) * 0.24
                cyl(0.11, 1.1, (x + math.cos(a) * off, y + math.sin(a) * off, 0.12 + row * 0.2), bark, 8,
                    (0, math.radians(90), a + math.radians(90)))

    def haybale(x, y, ang):
        for _ in range(rnd.randint(1, 3)):
            cyl(0.6, 1.0, (x + rnd.uniform(-1, 1), y + rnd.uniform(-1, 1), 0.6), hay, 16,
                (math.radians(90), 0, math.radians(rnd.uniform(0, 180))))

    def trough(x, y, ang):
        box(1.8, 0.6, 0.5, (x, y, 0.25), wood, rot=math.radians(ang))
        box(1.6, 0.42, 0.05, (x, y, 0.48), water, rot=math.radians(ang))

    def washing(x, y, ang):
        a = math.radians(ang)
        for s_ in (-1.6, 1.6):
            cyl(0.05, 1.8, (x + math.cos(a) * s_, y + math.sin(a) * s_, 0.9), wood, 6)
        for k in range(4):
            off = -1.1 + k * 0.7
            box(0.5, 0.04, 0.6, (x + math.cos(a) * off, y + math.sin(a) * off, 1.4), rnd.choice(cloth), rot=a)

    def tubs(x, y, ang):
        for _ in range(rnd.randint(1, 3)):
            px, py = x + rnd.uniform(-0.8, 0.8), y + rnd.uniform(-0.4, 0.4)
            cyl(0.28, 0.4, (px, py, 0.2), pot, 12)
            cyl(0.25, 0.05, (px, py, 0.4), soil, 12)
            for _ in range(5):
                blob(0.09, (px + rnd.uniform(-0.15, 0.15), py + rnd.uniform(-0.15, 0.15), 0.48), rnd.choice(flowers), 0.8, 8)

    def bench(x, y, ang):
        place_m(bench_t, x, y, rot=ang, z=0.02)

    def a_cart(x, y, ang):
        place_m(cart_t, x, y, rot=ang + rnd.uniform(-20, 20), z=0.02)

    def basket(x, y, ang):
        for _ in range(rnd.randint(1, 3)):
            place_m(rnd.choice(baskets), x + rnd.uniform(-0.6, 0.6), y + rnd.uniform(-0.4, 0.4), rot=rnd.uniform(0, 360), z=0.02)

    return {"heap": (heap, 5, 0.6, 1.4), "woodpile": (woodpile, 3, 1.6, 0.5), "hay": (haybale, 2, 1.6, 0.1),
            "trough": (trough, 1.5, 1.4, 0.6), "washing": (washing, 1.5, 1.5, 0.5), "tubs": (tubs, 2, 1.0, 1.0),
            "bench": (bench, 2, 1.0, 1.0), "cart": (a_cart, 1, 1.3, 0.8), "basket": (basket, 2, 1.0, 1.0)}


def dress_trades(trades, kit, kinds, sk, lp):
    """What tells a trade's building from a house, on its open side (the street), as seen from above: an inn's
    huddle of ale barrels, tables, a covered wagon in its yard, trough and hay; a tavern's barrels and tables; a
    smithy's fenced yard black with cinders, its round hearth of glowing coals, anvil, quench tub and a cartwheel
    on the tyring plate; a tannery's vats of dye and its hides on frames; a potter's beehive kilns, pots drying and
    clay; stables' hay, trough and muck heap; a warehouse's crates and sacks; a mill's sacks and
    cart."""
    wood = pbr("trade_wood", "planks", 0, mult=2.0, tint=(0.75, 0.6, 0.42))  # pale enough to read on cobbles
    iron = colour("iron", (0.12, 0.12, 0.13), 0.45)
    iron.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.8
    coal = colour("coal", (0.04, 0.04, 0.045), 0.9)
    # coals a deep orange, not white-hot: the painter keeps a colour, and paints a blown-out glow as pale stone
    ember = emissive("forge_coals", (0.95, 0.22, 0.02), 2.2)
    halo = emissive("forge_glow", (0.6, 0.18, 0.03), 0.35)
    bellows = colour("bellows", (0.32, 0.2, 0.12), 0.8)
    muck = colour("muck", (0.2, 0.14, 0.08), 1.0)
    water = colour("quench", (0.04, 0.07, 0.08), 0.1)
    ale = colour("tankard", (0.45, 0.32, 0.18), 0.5)

    canvas = colour("wagon_canvas", (0.85, 0.8, 0.68), 0.9)
    cinder = colour("cinder", (0.07, 0.06, 0.05), 1.0)
    hide = colour("hide", (0.62, 0.48, 0.32), 0.9)
    kiln = pbr("kiln_brick", "brick", 0, mult=1.5, tint=(0.8, 0.55, 0.42), grime=0.5)
    clay, clay_dark = colour("pot", (0.68, 0.38, 0.22), 0.8), colour("pot_dark", (0.45, 0.25, 0.15), 0.8)
    ash = colour("kiln_ash", (0.14, 0.1, 0.07), 1.0)

    def table(x, y, ang):  # a trestle table, a bench each side, a tankard or two
        ux, uy = math.cos(ang), math.sin(ang)
        box(1.9, 0.8, 0.06, (x, y, 0.75), wood, rot=ang)
        for s_ in (-1, 1):
            box(1.9, 0.28, 0.05, (x - uy * s_ * 0.7, y + ux * s_ * 0.7, 0.45), wood, rot=ang)
        for _ in range(rnd.randint(1, 3)):
            t = rnd.uniform(-0.7, 0.7)
            cyl(0.06, 0.16, (x + ux * t + rnd.uniform(-0.15, 0.15), y + uy * t + rnd.uniform(-0.15, 0.15), 0.86), ale, 10)

    def barrels(x, y, n):  # the ale: barrels stood in a huddle by the door, the sure sign of a drinking house
        for k in range(n):
            a_ = k * 2.4 + rnd.uniform(-0.2, 0.2)
            d_ = 0 if k == 0 else 0.75 + 0.05 * (k // 6)
            place_m(rnd.choice((kinds["barrel"], kinds["barrel2"])), x + d_ * math.cos(a_), y + d_ * math.sin(a_),
                    rot=rnd.uniform(0, 360), z=0.0)

    def wagon(x, y, ang):  # a covered wagon in the inn yard: from above a long pale canvas tilt hooped with ribs
        ux, uy = math.cos(ang), math.sin(ang)
        box(3.6, 1.7, 0.5, (x, y, 0.95), wood, rot=ang)
        cyl(0.95, 3.3, (x, y, 1.2), canvas, 20, (0, math.pi / 2, ang))
        for k in range(5):
            t = (k - 2) * 0.78
            cyl(0.98, 0.07, (x + ux * t, y + uy * t, 1.2), wood, 20, (0, math.pi / 2, ang))
        box(2.2, 0.1, 0.1, (x + ux * 2.9, y + uy * 2.9, 0.6), wood, rot=ang)  # the shaft
        for s_ in (-1, 1):
            for t in (-1.2, 1.2):
                cyl(0.55, 0.1, (x + ux * t - uy * s_ * 0.95, y + uy * t + ux * s_ * 0.95, 0.55), wood, 14,
                    (math.pi / 2, 0, ang))

    for bk, ring, (cx, cy) in trades:
        at(cx, cy, "trade")
        deep = bk == "pottery" and beside_spot(ring, 5.5)  # kilns want more room
        spot = deep or beside_spot(ring, 3.5)
        if spot is None:
            continue
        x, y, along, (dx, dy), span = spot
        ux, uy = math.cos(along), math.sin(along)
        corner = (x + ux * span * 0.42, y + uy * span * 0.42)
        if bk == "inn_yard":  # a cut-open inn: its yard
            wagon(x - ux * span * 0.25 + dx * 1.0, y - uy * span * 0.25 + dy * 1.0, along + rnd.uniform(-0.2, 0.2))
            kit["trough"][0](x + ux * span * 0.2, y + uy * span * 0.2, math.degrees(along))
            kit["hay"][0](x + ux * span * 0.35 + dx * 1.2, y + uy * span * 0.35 + dy * 1.2, 0)
        elif bk in ("inn", "tavern"):
            barrels(corner[0] - dx * 0.8, corner[1] - dy * 0.8, rnd.randint(5, 7))
            n = rnd.randint(1, 2) if bk == "inn" else rnd.randint(2, 3)
            for k in range(n):  # set out unevenly: a good 3 m apart, some nearer the wall, some turned
                t = (k - (n - 1) / 2) * 3.4 + rnd.uniform(-0.5, 0.5) - (0 if bk == "inn" else span * 0.08)
                o = rnd.uniform(-0.4, 0.6)
                table(x + ux * t + dx * o, y + uy * t + dy * o, along + rnd.uniform(-0.4, 0.4))
            light_m(corner[0], corner[1], 2.4, "lamp")
            if bk == "inn":
                wagon(x - ux * span * 0.32 + dx * 2.4, y - uy * span * 0.32 + dy * 2.4, along + rnd.uniform(-0.2, 0.2))
                kit["trough"][0](x + ux * span * 0.1 + dx * 2.2, y + uy * span * 0.1 + dy * 2.2, math.degrees(along))
                kit["hay"][0](x + ux * span * 0.3 + dx * 2.6, y + uy * span * 0.3 + dy * 2.6, 0)
        elif bk == "smithy":  # an open work yard before the forge (a roof would hide it from the table), fenced
            w = min(span * 0.85, 7.0)
            for s_ in (-1, 1):  # low fence along the yard's sides
                box(0.08, 3.4, 0.9, (x + ux * s_ * w / 2 + dx * 0.2, y + uy * s_ * w / 2 + dy * 0.2, 0.45), wood,
                    rot=along + math.pi / 2)
            cyl(w / 2 - 0.2, 0.01, (x, y, 0.012), cinder, 24)  # ground black with cinders and scale
            # the forge against the house wall: a round stone hearth, its coals glowing under lumps of coal, its
            # chimney stack behind it (no hood over it: the fire shows from above), the bellows beside it
            fx, fy = x - dx * 0.7 - ux * (w / 2 - 1.3), y - dy * 0.7 - uy * (w / 2 - 1.3)
            cyl(2.4, 0.01, (fx, fy, 0.02), halo, 24)  # the fire's light on the ground round the hearth
            cyl(1.05, 0.85, (fx, fy, 0.425), STEP, 16)
            cyl(0.75, 0.04, (fx, fy, 0.87), ember, 16)
            for _ in range(7):
                a_, d_ = rnd.uniform(0, 2 * math.pi), rnd.uniform(0.1, 0.6)
                blob(0.13, (fx + d_ * math.cos(a_), fy + d_ * math.sin(a_), 0.89), coal, 0.5, 8)
            box(1.3, 1.1, 3.6, (fx - dx * 1.3, fy - dy * 1.3, 1.8), STEP, rot=along)  # the chimney stack
            box(1.5, 0.85, 0.4, (fx + ux * 1.55, fy + uy * 1.55, 0.7), bellows, rot=along)
            light_m(fx, fy, 1.0, "lamp")
            ax, ay = x + ux * 0.4, y + uy * 0.4  # the anvil on its stump, horn out
            cyl(0.4, 0.6, (ax, ay, 0.3), wood, 12)
            box(0.75, 0.38, 0.32, (ax, ay, 0.76), iron, rot=along)
            cyl(0.15, 0.45, (ax + ux * 0.58, ay + uy * 0.58, 0.8), iron, 10, (0, math.pi / 2, along))
            cyl(0.45, 0.6, (x + ux * 1.6 + dx * 0.6, y + uy * 1.6 + dy * 0.6, 0.3), wood, 14)  # the quench tub
            cyl(0.4, 0.02, (x + ux * 1.6 + dx * 0.6, y + uy * 1.6 + dy * 0.6, 0.61), water, 14)
            # the tyring plate: a round iron plate flush with the ground, a cartwheel laid on it to take its tyre
            tx, ty = x + ux * (w / 2 - 1.1) + dx * 1.4, y + uy * (w / 2 - 1.1) + dy * 1.4
            cyl(1.0, 0.06, (tx, ty, 0.03), iron, 24)
            cyl(0.72, 0.08, (tx, ty, 0.1), iron, 24)
            cyl(0.66, 0.09, (tx, ty, 0.11), wood, 24)
            for k in range(6):  # its spokes
                box(1.3, 0.07, 0.05, (tx, ty, 0.17), wood, rot=k * math.pi / 6)
            cyl(0.14, 0.2, (tx, ty, 0.18), wood, 10)
            blob(0.75, (x - ux * (w / 2 - 0.9) + dx * 1.6, y - uy * (w / 2 - 0.9) + dy * 1.6, 0.1), coal, 0.4)
            for k in range(5):  # iron bar stock
                box(1.6, 0.05, 0.05, (x + dx * 1.6 + ux * (0.3 + k * 0.12), y + dy * 1.6 + uy * (0.3 + k * 0.12), 0.5),
                    iron, rot=along + 0.05 * k)
        elif bk == "tannery":  # the tan pits and dye vats: a yard of round vats in rows, each its own colour
            dyes = [colour(f"vat{i}", c, 0.15) for i, c in enumerate(
                [(0.5, 0.36, 0.2), (0.6, 0.12, 0.08), (0.12, 0.18, 0.45), (0.7, 0.55, 0.12), (0.85, 0.82, 0.72),
                 (0.42, 0.3, 0.18)])]
            cols, rows = max(2, int(span * 0.8 / 1.5)), 2
            for i in range(cols):
                for j in range(rows):
                    vx_, vy_ = x + ux * (i - (cols - 1) / 2) * 1.5 + dx * (j - 0.5) * 1.5, \
                        y + uy * (i - (cols - 1) / 2) * 1.5 + dy * (j - 0.5) * 1.5
                    cyl(0.68, 0.45, (vx_, vy_, 0.22), STEP, 16)
                    cyl(0.55, 0.02, (vx_, vy_, 0.46), rnd.choice(dyes), 16)
            for k in range(3):  # hides stretched on frames
                hx_, hy_ = x + ux * (k - 1) * 1.9 + dx * 2.4, y + uy * (k - 1) * 1.9 + dy * 2.4
                box(1.5, 1.1, 0.04, (hx_, hy_, 0.9), hide, rot=along + rnd.uniform(-0.15, 0.15))
                box(1.7, 0.08, 0.08, (hx_, hy_, 0.93), wood, rot=along)
        elif bk == "pottery":  # the kilns: beehive domes of brick, fire in their mouths; pots drying in rows
            R = 2.4 if deep else 1.85
            n = 2 if span >= 4 * R + 8.2 else 1  # two only where the pots and the clay still fit past them
            for k in range(n):  # open-topped updraft kilns being loaded: a thick ring of brick, pots stacked inside
                kx_, ky_ = x + ux * (k - (n - 1) / 2) * (2 * R + 1.2), y + uy * (k - (n - 1) / 2) * (2 * R + 1.2)
                cyl(R, 1.4, (kx_, ky_, 0.7), kiln, 28)
                cyl(R - 0.45, 0.02, (kx_, ky_, 1.41), ash, 28)  # its sooty inside (brown-black: the painter turns black blue)
                for rr, m in ((R * 0.62, 10), (R * 0.3, 5)):  # the pots stacked in it, ring within ring
                    for q in range(m):
                        qa = q * 2 * math.pi / m + rr
                        cyl(0.24, 0.1, (kx_ + math.cos(qa) * rr, ky_ + math.sin(qa) * rr, 1.46),
                            rnd.choice((clay, clay_dark)), 12)
                fx_, fy_ = kx_ + dx * (R + 0.2), ky_ + dy * (R + 0.2)  # the stoke hole: a fire under a brick arch
                box(1.3, 1.0, 0.8, (fx_, fy_, 0.4), kiln, rot=along)
                box(0.8, 0.55, 0.04, (fx_ + dx * 0.25, fy_ + dy * 0.25, 0.82), ember, rot=along)
                for q in range(4):  # firewood stacked by it
                    box(1.2, 0.14, 0.14, (fx_ + ux * 1.4, fy_ + uy * 1.4, 0.08 + q * 0.14), wood,
                        rot=along + math.pi / 2 + rnd.uniform(-0.1, 0.1))
                light_m(fx_ + dx * 0.6, fy_ + dy * 0.6, 0.6, "lamp")
            end = n * (R + 0.6) + 0.6  # past the kilns: pots drying in rows; a heap of clay at the other end
            for i in range(5):
                for j in range(2):
                    px_ = x + ux * (end + i * 0.55) + dx * (j - 0.5) * 0.6
                    py_ = y + uy * (end + i * 0.55) + dy * (j - 0.5) * 0.6
                    cyl(0.22, 0.45, (px_, py_, 0.23), rnd.choice((clay, clay_dark)), 12)
                    cyl(0.12, 0.02, (px_, py_, 0.46), coal, 10)
            blob(0.9, (x - ux * (end + 0.6), y - uy * (end + 0.6), 0.0), clay_dark, 0.45)
        elif bk == "stables":
            kit["hay"][0](x, y, 0)
            kit["trough"][0](x + ux * span * 0.3, y + uy * span * 0.3, math.degrees(along))
            blob(1.0, (x - ux * span * 0.35 + dx * 0.8, y - uy * span * 0.35 + dy * 0.8, 0.0), muck, 0.35)
            if rnd.random() < 0.6:
                kit["cart"][0](x + dx * 1.5, y + dy * 1.5, math.degrees(along))
        elif bk == "warehouse":
            for k in range(rnd.randint(2, 3)):
                t = (k - 1) * span * 0.3
                kit["heap"][0](x + ux * t, y + uy * t, math.degrees(along))
            place_m(sk, x + dx * 1.2, y + dy * 1.2, rot=rnd.uniform(0, 360), z=0.02)
        elif bk in ("watermill", "windmill"):
            place_m(sk, x, y, rot=rnd.uniform(0, 360), z=0.02)
            place_m(sk, x + ux * 1.4, y + uy * 1.4, rot=rnd.uniform(0, 360), z=0.02)
            if rnd.random() < 0.7:
                kit["cart"][0](x + dx * 1.5 - ux * 2, y + dy * 1.5 - uy * 2, math.degrees(along))
        elif bk == "guildhall":
            for s_ in (-1, 1):
                place_m(lp, x + ux * s_ * span * 0.3, y + uy * s_ * span * 0.3, z=0.02)


def gable(cx, cy, z, length, span, rise, ang, mat):
    """A gabled roof alone (no walls), eaves at ``z``, its ridge along ``ang``: a keep's lead roofs in their recess."""
    hl, hs = length / 2, span / 2

    def make(bm):
        p = [(-hl, -hs, 0), (hl, -hs, 0), (hl, hs, 0), (-hl, hs, 0), (-hl, 0, rise), (hl, 0, rise)]
        vs = [bm.verts.new(v) for v in p]
        for f in [(0, 1, 5, 4), (3, 4, 5, 2), (0, 4, 3), (1, 2, 5), (0, 3, 2, 1)]:
            bm.faces.new([vs[i] for i in f])
    o = mesh_object("gable", make, (cx, cy, z), (0, 0, ang))
    o.data.materials.append(mat)
    return o


def build_strongholds(items, variants):
    """Strongholds whole on the map, each in its own frame: u along its long side, v out of its gate (turned to the
    road, see prep.strongholds). A watchtower: a round stone tower, a beacon in its iron basket on the crenellated top,
    a hatch, a timber stair up to the door, a lean-to and a paddock at its foot. A palisade fort: a ditch, a ring of
    sharpened stakes with a fighting walk inside, timber towers at the corners and over the gate, a bridge over the
    ditch; inside, trodden earth, a longhouse, a storehouse, a fire pit, a well. A tower keep: a square keep (corner
    turrets, buttresses, twin lead roofs sunk behind the parapet, a forebuilding with its stair) at the back of a
    walled bailey, a hall and stables against the curtain, a well. Seeded by the stronghold, not the window."""
    if not items:
        return
    k = inside_kit()
    stone = pbr("keep_stone", "stone_wall", 0, mult=0.8, tint=(0.9, 0.86, 0.8), grime=0.4)
    walk = pbr("keep_walk", "flagstone", 0, mult=2.2, tint=(0.95, 0.9, 0.82), gain=1.2, grime=0.5)
    cap = pbr("keep_merlon", "flagstone", 0, mult=4.0, tint=(0.8, 0.82, 0.86), gain=1.5, grime=0.1)
    earth = pbr("bailey_earth", "dirt", 0, mult=1.0, tint=(0.62, 0.5, 0.38), grime=0.5)
    planks = pbr("fort_planks", "planks", 0, mult=2.0, tint=(0.7, 0.55, 0.4), grime=0.4)
    bark = pbr("stake_bark", "bark", 0, mult=1.5, tint=(0.8, 0.68, 0.55), grime=0.3)
    mud = pbr("ditch_mud", "dirt", 0, mult=1.0, tint=(0.38, 0.3, 0.22), gain=0.7, grime=0.6, puddles=0.8)
    wood = k["furniture"]
    lead = pbr("lead_roof", "roof_slate", 0, tint=(0.72, 0.76, 0.8), gain=0.9, grime=0.3)
    hay = colour("hay_heap", (0.75, 0.62, 0.32), 0.95)
    stake = None
    for it in items:
        x, y, ang, kind = it["x"], it["y"], it["ang"], it["kind"]
        rnd.seed(f"stronghold:{it['seed']}")
        ux, uy = math.cos(ang), math.sin(ang)

        def P(s_, t):
            return x + ux * s_ - uy * t, y + uy * s_ + ux * t

        def rect(s0, t0, s1, t1):  # a ring in the stronghold's frame
            return [P(s0, t0), P(s1, t0), P(s1, t1), P(s0, t1)]

        def logs(s_, t, n=5):  # a woodpile
            for q in range(n):
                box(1.6, 0.16, 0.16, (*P(s_ + rnd.uniform(-0.1, 0.1), t + (q % 3) * 0.17), 0.1 + (q // 3) * 0.16),
                    wood, rot=ang + rnd.uniform(-0.06, 0.06))

        if kind == "watchtower":
            R, H = 3.4, 11.0
            ground = []  # the ground trodden bare round its foot: ragged, worn furthest out towards the door
            for q in range(36):
                a_ = q * 2 * math.pi / 36
                rr = 6.2 + rnd.uniform(-0.9, 0.9) + 1.2 * max(0.0, math.sin(a_))
                ground.append(P(rr * math.cos(a_), rr * math.sin(a_)))
            poly_mesh([ground], 0.012, earth, "tower_ground")
            o = mesh_object("watchtower", lambda bm: bmesh.ops.create_cone(
                bm, cap_ends=True, segments=32, radius1=R, radius2=R * 0.92, depth=H, calc_uvs=True), (x, y, H / 2))
            o.data.materials.append(stone)
            r_ = R * 0.92
            cyl(r_ - 0.05, 0.1, (x, y, H + 0.05), walk, 32)
            n = int(2 * math.pi * r_ / 1.15)
            for q in range(n):
                a = 2 * math.pi * q / n
                box(0.6, 0.45, 0.75, (x + (r_ - 0.3) * math.cos(a), y + (r_ - 0.3) * math.sin(a), H + 0.45), cap,
                    rot=a + math.pi / 2)
            box(0.9, 0.9, 0.06, (*P(-1.1, -0.7), H + 0.13), planks, rot=ang)  # the hatch down
            bx, by = P(0.7, 0.8)  # the beacon: an iron basket of coals on a stone footing
            cyl(0.8, 0.35, (bx, by, H + 0.25), STEP, 16)
            cyl(0.7, 0.5, (bx, by, H + 0.65), k["iron"], 16)
            cyl(0.6, 0.03, (bx, by, H + 0.91), k["coals"], 16)
            for _ in range(16):  # heaped with fresh wood and coal
                a_, d_ = rnd.uniform(0, 2 * math.pi), 0.5 * math.sqrt(rnd.random())
                blob(0.09, (bx + d_ * math.cos(a_), by + d_ * math.sin(a_), H + 0.95), k["coal"], 0.5, 8)
            light_m(bx, by, H + 1.6, "lamp")
            for q in range(10):  # the stair up the gate side to the door, a landing at the top
                box(0.5, 1.1, 0.18, (*P(-4.3 + q * 0.45, R + 0.75), 0.3 + q * 0.34), planks, rot=ang)
            box(1.4, 1.4, 0.2, (*P(0.6, R + 0.6), 3.7), planks, rot=ang)
            for s_ in (-4.3, -1.0, 0.6):
                cyl(0.12, 3.6, (*P(s_, R + 1.25), 1.8), wood, 8)
            shed = rect(-R - 5.2, -2.2, -R - 0.6, 1.2)  # a lean-to for the watch's stores
            house(shed, rnd.choice(variants["shingle"]), pbr("shed_planks", "planks", 0, mult=2.0,
                                                               tint=(0.5, 0.42, 0.34), grime=0.6), STEP, plain=True)
            logs(-R - 2.9, 1.8)
            cyl(0.45, 0.9, (*P(-R - 0.9, 2.0), 0.45), wood, 14)  # the water butt
            cyl(0.4, 0.02, (*P(-R - 0.9, 2.0), 0.91), k["water"], 14)
            for q in range(14):  # the paddock's fence, off the far side
                a, b_ = q / 14, (q + 1) / 14
                pts = [(R + 2.0, -1.5), (R + 7.5, -1.5), (R + 7.5, -6.5), (R + 2.0, -6.5)]
                side = int(a * 4)
                (s0, t0), (s1, t1) = pts[side], pts[(side + 1) % 4]
                f = (a * 4) % 1
                px_, py_ = P(s0 + (s1 - s0) * f, t0 + (t1 - t0) * f)
                cyl(0.1, 1.2, (px_, py_, 0.6), wood, 8)
            for (s0, t0), (s1, t1) in [((R + 2.0, -1.5), (R + 7.5, -1.5)), ((R + 7.5, -1.5), (R + 7.5, -6.5)),
                                       ((R + 7.5, -6.5), (R + 2.0, -6.5))]:
                (ax, ay), (bx_, by_) = P(s0, t0), P(s1, t1)
                box(math.dist((ax, ay), (bx_, by_)), 0.08, 0.1, ((ax + bx_) / 2, (ay + by_) / 2, 1.0), wood,
                    rot=math.atan2(by_ - ay, bx_ - ax))
            blob(0.9, (*P(R + 4.5, -4.5), 0.2), hay, 0.45)

        elif kind == "fort":
            pw, ph = 15.0, 12.0  # the palisade's half sides
            gate = 1.9
            ring_o = rect(-pw - 3.4, -ph - 3.4, pw + 3.4, ph + 3.4)
            ring_i = rect(-pw - 1.0, -ph - 1.0, pw + 1.0, ph + 1.0)
            poly_mesh([ring_o, ring_i[::-1]], 0.012, mud, "ditch")  # the ditch, a muddy band round it all
            if not COND["dust"]:  # standing water down its middle, where it rains
                poly_mesh([rect(-pw - 2.6, -ph - 2.6, pw + 2.6, ph + 2.6), rect(-pw - 1.8, -ph - 1.8, pw + 1.8, ph + 1.8)[::-1]],
                          0.016, colour("ditch_water", (0.05, 0.07, 0.06), 0.15), "ditch_water")
            poly_mesh([rect(-pw, -ph, pw, ph)], 0.015, earth, "fort_yard")  # inside: earth trodden bare
            if stake is None:  # one stake, its point cut pale, copied all round: from above a row of pale dots
                st = [cyl(0.21, 3.4, (0, 0, 1.7), bark, 10), mesh_object("tip", lambda bm: bmesh.ops.create_cone(
                    bm, cap_ends=True, segments=10, radius1=0.21, radius2=0.0, depth=0.55, calc_uvs=True), (0, 0, 3.67))]
                st[1].data.materials.append(colour("stake_tip", (0.66, 0.52, 0.36), 0.8))
                stake = template(st, "stake")
            for (s0, t0), (s1, t1) in [((-pw, -ph), (pw, -ph)), ((pw, -ph), (pw, ph)), ((pw, ph), (-pw, ph)),
                                       ((-pw, ph), (-pw, -ph))]:
                n = int(math.dist((s0, t0), (s1, t1)) / 0.42)
                for q in range(n + 1):
                    f = q / n
                    s_, t = s0 + (s1 - s0) * f, t0 + (t1 - t0) * f
                    if t == ph and abs(s_) < gate:
                        continue
                    o = place_m(stake, *P(s_, t), rot=rnd.uniform(0, 360), z=0.0)
                    o.scale = (1.0, 1.0, rnd.uniform(0.9, 1.06))
            # the fighting walk along the inside, on posts; broken at the gate
            # (narrow, and set in from the stakes, so they show beside it from above)
            for s0, t0, s1, t1 in [(-pw + 1.1, -ph + 1.1, pw - 1.1, -ph + 1.1), (-pw + 1.1, ph - 1.1, -gate, ph - 1.1),
                                   (gate, ph - 1.1, pw - 1.1, ph - 1.1)]:
                box(s1 - s0, 0.9, 0.12, (*P((s0 + s1) / 2, t0), 2.3), planks, rot=ang)
            for s_ in (-pw + 1.1, pw - 1.1):
                box(0.9, 2 * ph - 2.2, 0.12, (*P(s_, 0.0), 2.3), planks, rot=ang)
            for sx in (-1, 1):  # towers at the corners: a plank platform on four posts, a breastwork of stakes
                for sy in (-1, 1):
                    cx_, cy_ = P(sx * (pw - 0.6), sy * (ph - 0.6))
                    for dx_ in (-1.7, 1.7):
                        for dy_ in (-1.7, 1.7):
                            cyl(0.2, 5.0, (*P(sx * (pw - 0.6) + dx_, sy * (ph - 0.6) + dy_), 2.5), bark, 8)
                    box(4.0, 4.0, 0.2, (cx_, cy_, 5.0), planks, rot=ang)
                    if rnd.random() < 0.5:  # some roofed against arrows and rain
                        o = mesh_object("tower_roof", lambda bm: bmesh.ops.create_cone(
                            bm, cap_ends=True, segments=4, radius1=3.3, radius2=0.0, depth=2.0, calc_uvs=True),
                            (cx_, cy_, 7.3), (0, 0, ang + math.pi / 4))
                        o.data.materials.append(rnd.choice(variants["shingle"]))
                    for q in range(24):
                        a_ = q / 24 * 4
                        e = int(a_)
                        f = a_ - e
                        corners = [(-1.9, -1.9), (1.9, -1.9), (1.9, 1.9), (-1.9, 1.9)]
                        (s0, t0), (s1, t1) = corners[e], corners[(e + 1) % 4]
                        o = place_m(stake, *P(sx * (pw - 0.6) + s0 + (s1 - s0) * f, sy * (ph - 0.6) + t0 + (t1 - t0) * f),
                                    rot=rnd.uniform(0, 360), z=5.0)
                        o.scale = (0.8, 0.8, 0.4)
            gx, gy = P(0.0, ph)  # the gate: a fighting platform over it on four posts, the leaves swung open
            for dx_ in (-gate - 0.3, gate + 0.3):
                for dy_ in (-0.9, 0.9):
                    cyl(0.24, 4.8, (*P(dx_, ph + dy_), 2.4), bark, 8)
            box(2 * gate + 1.6, 2.6, 0.2, (gx, gy, 4.6), planks, rot=ang)
            for dy_ in (-1.2, 1.2):
                for q in range(13):
                    o = place_m(stake, *P(-gate - 0.7 + q * (2 * gate + 1.4) / 12, ph + dy_), rot=rnd.uniform(0, 360),
                                z=4.6)
                    o.scale = (0.8, 0.8, 0.4)
            for sd in (-1, 1):
                hx, hy = P(sd * (gate - 0.8), ph - 0.9)
                box(1.7, 0.14, 2.8, (hx, hy, 1.4), planks, rot=ang + sd * math.radians(75))
            box(2 * gate + 0.6, 4.2, 0.15, (*P(0.0, ph + 2.3), 0.22), planks, rot=ang)  # the bridge over the ditch
            # inside: the longhouse along the back, a storehouse, the fire pit, the well, wood, a rack of spears
            house(rect(-7.0, -ph + 1.8, 7.0, -ph + 7.4), rnd.choice(variants["thatch"]),
                  pbr("fort_hall", "planks", 0, mult=2.0, tint=(0.55, 0.42, 0.3), grime=0.5), STEP)
            house(rect(-pw + 1.8, 1.0, -pw + 6.4, ph - 2.4), rnd.choice(variants["shingle"]),
                  pbr("fort_store", "planks", 0, mult=2.0, tint=(0.5, 0.42, 0.34), grime=0.6), STEP, plain=True)
            fx, fy = P(3.5, 3.0)
            for q in range(10):  # the fire pit: a ring of stones round the embers
                a_ = q * 2 * math.pi / 10
                blob(0.28, (fx + 0.95 * math.cos(a_), fy + 0.95 * math.sin(a_), 0.1), STEP, 0.6, 8)
            cyl(0.7, 0.03, (fx, fy, 0.04), k["coals"], 16)
            light_m(fx, fy, 1.2, "lamp")
            for q in range(4):  # logs round it to sit on
                a_ = q * math.pi / 2 + rnd.uniform(-0.3, 0.3)
                box(1.5, 0.35, 0.35, (fx + 2.2 * math.cos(a_), fy + 2.2 * math.sin(a_), 0.18), bark,
                    rot=a_ + math.pi / 2)
            place_m(template(well(), "fort_well"), *P(pw - 4.0, -ph + 4.5), z=0.02)
            logs(pw - 3.0, 4.0, 8)
            logs(pw - 3.0, 5.2, 6)
            rx, ry = P(-2.5, ph - 3.0)
            box(2.4, 0.2, 0.2, (rx, ry, 1.2), wood, rot=ang)
            for q in range(7):
                box(0.06, 0.06, 2.6, (*P(-3.5 + q * 0.33, ph - 3.0), 1.3), k["iron"], rot=ang)
            blob(1.0, (*P(pw - 3.5, ph - 4.0), 0.2), hay, 0.45)

        elif kind == "keep":
            bw, bh = 19.5, 14.5  # the curtain wall's outer half sides
            wt, gate = 2.4, 2.2
            inner_s, inner_t = bw - wt, bh - wt
            walls = [[rect(-bw, -bh, bw, -inner_t)], [rect(-bw, -inner_t, -inner_s, inner_t)],
                     [rect(inner_s, -inner_t, bw, inner_t)], [rect(-bw, inner_t, -gate, bh)],
                     [rect(gate, inner_t, bw, bh)]]
            towers = [[*P(sx * (bw - 0.6), sy * (bh - 0.6)), 3.0] for sx in (-1, 1) for sy in (-1, 1)]
            towers += [[*P(sd * (gate + 1.6), bh - 0.4), 2.5] for sd in (-1, 1)]
            gx, gy = P(0.0, bh - wt / 2)
            build_walls(walls, towers, [[gx, gy, wt, ang, 2 * gate + 2.0]])
            # the keep at the back of the bailey, off to one side
            ks, kt, kh = -5.0, -3.6, 6.5
            H = 15.0
            kx, ky = P(ks, kt)
            o = box(2 * kh, 2 * kh, H, (kx, ky, H / 2), stone, rot=ang)
            o.modifiers["bevel"].width = 0.05
            box(2 * kh - 0.2, 2 * kh - 0.2, 0.06, (kx, ky, H + 0.03), walk, rot=ang)
            box(2 * kh - 3.2, 2 * kh - 3.2, 0.4, (kx, ky, H - 0.1), k["top"], rot=ang)  # the recess the roofs sit in
            for sd in (-1, 1):  # two lead roofs side by side, ridges along u
                gable(*P(ks, kt + sd * (kh - 1.6) / 2), H - 0.1, 2 * kh - 3.4, kh - 1.7, 1.5, ang, lead)
            merlons(rect(ks - kh, kt - kh, ks + kh, kt + kh), H, cap)
            for sx in (-1, 1):  # corner turrets standing above the parapet, crenellated
                for sy in (-1, 1):
                    tx_, ty_ = P(ks + sx * (kh - 1.2), kt + sy * (kh - 1.2))
                    box(3.2, 3.2, H + 2.6, (tx_, ty_, (H + 2.6) / 2), stone, rot=ang)
                    box(2.9, 2.9, 0.06, (tx_, ty_, H + 2.63), walk, rot=ang)
                    merlons(rect(ks + sx * (kh - 1.2) - 1.6, kt + sy * (kh - 1.2) - 1.6,
                                 ks + sx * (kh - 1.2) + 1.6, kt + sy * (kh - 1.2) + 1.6), H + 2.6, cap, skip=2.0,
                            pitch=1.05)
            for s_, t, w_, d_ in [(ks, kt - kh, 2.0, 0.6), (ks, kt + kh, 2.0, 0.6), (ks - kh, kt, 0.6, 2.0),
                                  (ks + kh, kt, 0.6, 2.0)]:  # a flat buttress down the middle of each face
                box(w_, d_, H - 0.5, (*P(s_, t), (H - 0.5) / 2), stone, rot=ang)
            fs, ft = ks + 2.6, kt + kh + 2.4  # the forebuilding on the bailey side, its stair up along the keep
            box(5.4, 4.8, 9.0, (*P(fs, ft), 4.5), stone, rot=ang)
            box(5.2, 4.6, 0.06, (*P(fs, ft), 9.03), walk, rot=ang)
            merlons(rect(fs - 2.7, ft - 2.4, fs + 2.7, ft + 2.4), 9.0, cap, skip=2.0)
            for q in range(12):
                box(0.42, 1.6, 0.3, (*P(fs + 3.1 + q * 0.42, ft + 0.6), 3.4 - q * 0.28), STEP, rot=ang)
            poly_mesh([rect(-1.6, kt + kh + 4.6, 1.6, inner_t + 0.2)], 0.014, earth, "bailey_path")  # gate to stair
            poly_mesh([rect(fs + 2.4, ft - 0.4, fs + 9.0, ft + 3.6)], 0.013, earth, "bailey_yard")
            # the hall against the far wall, the stables against the gate wall, a well, hay, a cart's worth of wood
            house(rect(4.0, -inner_t + 0.4, inner_s - 0.4, -inner_t + 7.4), rnd.choice(variants["slate"]),
                  pbr("bailey_hall", "stone_wall", 0, mult=0.8, tint=(0.85, 0.8, 0.74), grime=0.4), STEP)
            house(rect(5.5, inner_t - 3.6, inner_s - 0.6, inner_t - 0.2), rnd.choice(variants["shingle"]),
                  pbr("bailey_stable", "planks", 0, mult=2.0, tint=(0.5, 0.42, 0.34), grime=0.6), STEP, plain=True)
            place_m(template(well(), "keep_well"), *P(-inner_s + 3.0, inner_t - 3.5), z=0.02)
            blob(1.0, (*P(4.0, inner_t - 2.0), 0.2), hay, 0.45)
            logs(-inner_s + 2.5, -inner_t + 1.0, 8)
            cyl(0.5, 0.7, (*P(3.0, 1.5), 0.35), wood, 14)  # a trough by the stables
            light_m(*P(0.0, inner_t - 1.0), 2.5, "lamp")


def pavilion(variant):
    """A square market tent: a striped four-sided canopy peaked on a centre pole, valances round its edge."""
    canvas = stripes(f"tent_{variant}", *STRIPES[variant], width=0.35)
    wood = pbr("tent_wood", "planks", 0)
    bpy.ops.mesh.primitive_cone_add(vertices=4, radius1=2.9, depth=1.3, location=(0, 0, 2.75),
                                    rotation=(0, 0, math.radians(45)))
    top = bpy.context.active_object
    top.data.materials.append(canvas)
    objs = [top]
    for x in (-1.5, 1.5):
        for y in (-1.5, 1.5):
            objs.append(box(0.08, 0.08, 2.1, (x, y, 1.05), wood))
    for (x, y, sx, sy) in ((0, -1.62, 3.25, 0.03), (0, 1.62, 3.25, 0.03), (-1.62, 0, 0.03, 3.25), (1.62, 0, 0.03, 3.25)):
        objs.append(box(sx, sy, 0.3, (x, y, 2.0), canvas))
    objs.append(box(2.2, 0.8, 0.08, (0, 0, 0.85), wood))  # a trestle table under it
    return objs


def rug(k):
    """Goods laid out on a rug on the ground: the cheapest pitch in the market."""
    cloth = colour(f"rug{k}", [(0.5, 0.12, 0.1), (0.15, 0.22, 0.45), (0.45, 0.35, 0.12)][k], 0.95)
    objs = [box(2.4, 1.6, 0.03, (0, 0, 0.015), cloth)]
    for i in range(8):
        c = colour(f"ware{k}{i}", [(0.75, 0.6, 0.3), (0.6, 0.3, 0.15), (0.35, 0.45, 0.2), (0.8, 0.75, 0.6)][i % 4], 0.6)
        objs.append(blob(0.16, (-0.9 + (i % 4) * 0.6, -0.35 + (i // 4) * 0.7, 0.1), c, 0.5, 10))
    return objs


ROOFS = []
DECK_Z = 0.08  # a pier's deck: level with the quay


def build_pier(line, width, woods, wet, post):
    """A timber pier as drawn maps show one: boards laid across it (each its own grain and shade, a hair apart, ends
    a little ragged, now and then one missing), a stringer beam along each side, pilings standing proud of the deck
    every 2.4 m, the outer quarter darker with damp, a ladder down to the water at the end and rope on a few pilings.
    Built along +y from the shore end, then turned into place; level with the quay so the two meet flush."""
    (x0, y0), (x1, y1) = line[0], line[-1]  # out at sea first, the shore end last
    length = math.dist((x0, y0), (x1, y1))
    ux, uy = (x0 - x1) / length, (y0 - y1) / length
    hw = width / 2
    pitch = 2.5 / 9  # one board of the plank scan at this scale, so each board is one row of the texture
    parts = []
    n = int(length / pitch)
    for i in range(n):
        y = (i + 0.5) * pitch
        if y > 3 and rnd.random() < 0.03:
            continue  # a missing board
        mat = wet if y > length * 0.75 and rnd.random() < 0.8 else rnd.choice(woods)
        jit = rnd.uniform(-0.05, 0.05)
        b = box(width + rnd.uniform(-0.04, 0.1), pitch - 0.025, 0.06, (jit * 0.5, y, DECK_Z - 0.03), mat)
        b.rotation_euler = (0, rnd.uniform(-0.006, 0.006), rnd.uniform(-0.004, 0.004))
        parts.append(b)
    for side in (-1, 1):  # stringers, a little below the boards, and pilings standing proud
        parts.append(box(0.22, length, 0.3, (side * (hw + 0.12), length / 2, DECK_Z - 0.17), post))
        t = 1.2
        while t < length:
            parts.append(cyl(0.16, 2.6, (side * (hw + 0.14), t, DECK_Z + 0.42 - 1.3), post, 10))
            if rnd.random() < 0.25:  # rope round a piling top
                bpy.ops.mesh.primitive_torus_add(major_radius=0.2, minor_radius=0.045, location=(side * (hw + 0.14), t, DECK_Z + 0.3))
                r = bpy.context.active_object
                r.data.materials.append(ROPE)
                parts.append(r)
            t += 2.4
    for dy in (-0.22, 0.22):  # a ladder down to the water at the end
        parts.append(box(0.06, 0.06, 1.9, (hw + 0.3, length - 1.5 + dy, DECK_Z - 0.9), post))
    for z in range(5):
        parts.append(box(0.05, 0.5, 0.05, (hw + 0.3, length - 1.5, DECK_Z - 0.2 - z * 0.35), post))
    if rnd.random() < 0.7:  # a coil of rope on the deck
        bpy.ops.mesh.primitive_torus_add(major_radius=0.35, minor_radius=0.07, location=(-hw * 0.5, length * rnd.uniform(0.3, 0.8), DECK_Z + 0.06))
        r = bpy.context.active_object
        r.data.materials.append(ROPE)
        parts.append(r)
    bpy.ops.object.select_all(action="DESELECT")
    for o in parts:
        o.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)  # local coordinates = texture space
    o.location = (x1, y1, 0)
    o.rotation_euler = (0, 0, math.atan2(-ux, uy))
    return o


def ship():
    """A small two-masted trader, sails furled on their yards: a plank deck inside a gunwale, hatches, a bowsprit."""
    hull_m = colour("ship_hull", (0.2, 0.12, 0.07), 0.7)
    deck_m = pbr("ship_deck", "planks", 0, mult=1.2, tint=(0.85, 0.65, 0.42), gain=1.2)
    canvas = colour("sail", (0.6, 0.55, 0.44), 0.95)  # sun-bleached, not glaring white
    spar = colour("spar", (0.25, 0.16, 0.08), 0.7)
    L_, B_ = 17.0, 5.2
    outline = []
    for i in range(13):  # the bow: a curve to a point at +x
        a = math.radians(-90 + 180 * i / 12)
        outline.append((L_ * 0.18 + L_ * 0.32 * math.cos(a) ** 0.8 * (1 if math.cos(a) >= 0 else -1), B_ / 2 * math.sin(a)))
    outline = [(x, y) for x, y in outline]
    outline += [(-L_ / 2 + 0.6, B_ / 2 * 0.92), (-L_ / 2, B_ / 2 * 0.7), (-L_ / 2, -B_ / 2 * 0.7), (-L_ / 2 + 0.6, -B_ / 2 * 0.92)]
    outline = outline[6:] + outline[:6]  # start anywhere: a closed ring
    ring = sorted(outline, key=lambda q: math.atan2(q[1], q[0] - 1.0))
    hull = poly_mesh([ring], 2.4, hull_m, "hull", depth=2.6)
    inner = [(1.0 + (x - 1.0) * 0.86, y * 0.82) for x, y in ring]
    deck = poly_mesh([inner], 2.42, deck_m, "deck")
    objs = [hull, deck]
    for x, w in ((-1.5, 1.6), (3.2, 1.3)):
        objs.append(box(w, 1.4, 0.35, (x, 0, 2.6), deck_m))  # hatches
    objs.append(box(3.2, B_ * 0.62, 0.5, (-L_ / 2 + 2.2, 0, 2.7), deck_m))  # a raised stern deck
    for y in (-B_ * 0.31, B_ * 0.31):  # its rails
        objs.append(box(3.2, 0.1, 0.25, (-L_ / 2 + 2.2, y, 3.05), spar))
    for x, yard in ((-0.5, B_ * 1.5), (4.8, B_ * 1.3)):
        objs.append(cyl(0.2, 12, (x, 0, 8.4), spar, 10))
        objs.append(cyl(0.32, yard, (x, 0, 10.0), canvas, 12, (math.radians(90), 0, 0)))  # furled sail on its yard
        for k in range(-3, 4):  # ties round the furled sail
            objs.append(cyl(0.36, 0.12, (x, k * yard / 8, 10.0), spar, 12, (math.radians(90), 0, 0)))
        objs.append(cyl(0.09, yard + 0.6, (x, 0, 10.0), spar, 8, (math.radians(90), 0, 0)))
    objs.append(cyl(0.15, 5.0, (L_ / 2 + 1.6, 0, 3.0), spar, 8, (0, math.radians(75), 0)))  # bowsprit
    return objs


def rowboat(colour_rgb):
    hull_m = colour("hull", colour_rgb, 0.7)
    inside = pbr("boat_wood", "planks", 0)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1, segments=24, ring_count=12, location=(0, 0, 0))
    hull = bpy.context.active_object
    hull.scale = (2.3, 0.75, 0.45)
    hull.data.materials.append(hull_m)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1, segments=24, ring_count=12, location=(0, 0, 0.12))
    deck = bpy.context.active_object
    deck.scale = (2.1, 0.62, 0.32)
    deck.data.materials.append(inside)
    objs = [hull, deck]
    for x in (-0.7, 0.4):  # thwarts
        objs.append(box(0.18, 1.2, 0.05, (x, 0, 0.42), inside))
    return objs


def shore_sea_material():
    """The sea shaded by its distance from the shore (prep.py's map): pale in the shallows, deepening smoothly out to
    sea, broken foam right against the wall, and ripple lines that follow the shore."""
    m = sea_material()
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    tc = N.new("ShaderNodeTexCoord")
    img = N.new("ShaderNodeTexImage")
    img.image = bpy.data.images.load(str(Path(_a[5]).parent / Path(WINDOW["shore_png"]).name))
    img.image.colorspace_settings.name = "Non-Color"
    img.interpolation = "Cubic"
    L.new(tc.outputs["UV"], img.inputs[0])
    d = img.outputs["Color"]  # 0..1 = 0..25 m from the shore
    ramp = N.new("ShaderNodeValToRGB")
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (0.1, 0.24, 0.2, 1)
    els[1].position, els[1].color = 0.8, (0.018, 0.068, 0.085, 1)
    for pos, c in ((0.12, (0.065, 0.17, 0.155, 1)), (0.4, (0.03, 0.1, 0.11, 1))):
        e = els.new(pos)
        e.color = c
    L.new(d, ramp.inputs[0])

    def op(kind, a, bv=None):
        n = N.new("ShaderNodeMath")
        n.operation = kind
        for i, v in enumerate((a, bv)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                L.new(v, n.inputs[i])
        return n.outputs[0]

    wobble = N.new("ShaderNodeTexNoise")
    wobble.inputs["Scale"].default_value = 0.35
    L.new(tc.outputs["Object"], wobble.inputs["Vector"])
    metres = op("ADD", op("MULTIPLY", d, 25.0), op("MULTIPLY", wobble.outputs["Fac"], 2.5))
    ripple = op("SINE", op("MULTIPLY", metres, 2 * math.pi / 2.2))  # a ripple every 2.2 m, running along the shore
    near = op("SUBTRACT", 1.0, op("MINIMUM", op("DIVIDE", d, 0.32), 1.0))  # 1 at the shore, 0 by 8 m out
    crest = op("MULTIPLY", op("MAXIMUM", op("SUBTRACT", ripple, 0.75), 0.0), op("MULTIPLY", near, 2.4))
    lit = N.new("ShaderNodeMix")
    lit.data_type, lit.blend_type = "RGBA", "SCREEN"
    L.new(crest, lit.inputs[0])
    L.new(ramp.outputs[0], lit.inputs[6])
    lit.inputs[7].default_value = (0.25, 0.4, 0.38, 1)
    foam_n = N.new("ShaderNodeTexNoise")
    foam_n.inputs["Scale"].default_value = 1.8
    foam_n.inputs["Detail"].default_value = 10
    L.new(tc.outputs["Object"], foam_n.inputs["Vector"])
    edge = op("SUBTRACT", 1.0, op("MINIMUM", op("DIVIDE", d, 0.04), 1.0))  # the first metre
    foam = op("MULTIPLY", edge, op("MINIMUM", op("MULTIPLY", op("MAXIMUM", op("SUBTRACT", foam_n.outputs["Fac"], 0.42), 0.0), 6.0), 1.0))
    fm = N.new("ShaderNodeMix")
    fm.data_type = "RGBA"
    L.new(foam, fm.inputs[0])
    L.new(lit.outputs[2], fm.inputs[6])
    fm.inputs[7].default_value = (0.7, 0.75, 0.72, 1)
    L.new(fm.outputs[2], b.inputs["Base Color"])
    return m


def foam_material():
    """Foam against the quay: pale, broken up by noise so it laps rather than lines."""
    m = sea_material((0.06, 0.16, 0.15))
    N, L = m.node_tree.nodes, m.node_tree.links
    nz = N.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 2.2
    nz.inputs["Detail"].default_value = 10
    ramp = N.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.52, 0.6
    ramp.color_ramp.elements[0].color = (0.075, 0.19, 0.165, 1)
    ramp.color_ramp.elements[1].color = (0.62, 0.68, 0.66, 1)
    L.new(nz.outputs["Fac"], ramp.inputs[0])
    L.new(ramp.outputs[0], N["Principled BSDF"].inputs["Base Color"])
    return m


def sea_material(rgb=(0.02, 0.075, 0.09)):
    """Open water: dark, a soft chop, no glints in lines."""
    m = bpy.data.materials.new("sea")
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = 0.18
    nz = N.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 3.5
    nz.inputs["Detail"].default_value = 8
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    L.new(nz.outputs["Fac"], bump.inputs["Height"])
    L.new(bump.outputs[0], b.inputs["Normal"])
    return m


def place_m(t, x, y, rot=0.0, z=0.0):
    o = t.copy()
    bpy.context.scene.collection.objects.link(o)
    o.location = (x, y, z)
    o.rotation_euler = (0, 0, math.radians(rot))
    o.hide_render = False
    return o


def light_m(x, y, z, kind):
    if MODE != "evening":
        return
    if kind == "lamp":
        x += 0.3  # beside the post, under the head: inside either, its light is trapped
    d = bpy.data.lights.new(kind, "AREA" if kind == "door" else "POINT")
    if kind == "door":
        d.energy, d.size = 240, 1.3
    else:
        d.energy, d.shadow_soft_size = 420, 0.15
    d.color = (1.0, 0.62, 0.3)
    o = bpy.data.objects.new(kind, d)
    o.location = (x, y, z)
    o.visible_camera = False  # the lamp is the light: don't draw the light itself as a white square
    bpy.context.scene.collection.objects.link(o)


def build_plan():
    global CHIMNEY
    sc = reset(transparent=False)
    sc.cycles.samples = 96 if MODE == "evening" else 64
    sc.cycles.use_auto_tile, sc.cycles.tile_size = True, 1024  # smaller tiles: less memory at full size
    denoise_on_card(sc)  # noqa: F821 - render.py's (exec-chained): on the card, not in RAM; OptiX only where there is one
    light_and_sky(sc)
    chimney = pbr("chimney", "brick", 0)
    flat = []
    # the sea under everything, then the land with a quay wall down to it
    sea = plane(WM + 20, HM + 20, shore_sea_material() if "shore_png" in WINDOW else sea_material(), 0, (0, 0, -1.1))
    flat.append(sea)
    grass = grass_material("grass", (0.15, 0.2, 0.085))
    quay = pbr("quay", "stone_wall", 0)
    for r in WINDOW["land"]:
        flat.append(poly_mesh(r, 0, grass, "land", depth=1.6, side_mat=quay))
    cob = {"basalt": lambda: pbr("paving_basalt", "basalt", 0, mult=2.0, tint=(0.75, 0.75, 0.78), grime=0.3),
           "marble": lambda: pbr("paving_marble", "marble", 0, mult=1.5, gain=1.05, grime=0.2)}.get(
        STYLE["paving"], lambda: pbr("cobbles", "cobbles", 0, mult=0.75, grime=0.28, grime_colour=(0.16, 0.13, 0.1),
                                     puddles=0.35))()
    for r in WINDOW["town"]:
        flat.append(poly_mesh(r, 0.02, cob, "town"))
    coping = pbr("coping", "flagstone", 0, mult=0.8, tint=(0.82, 0.8, 0.76), gain=1.15, grime=0.3)
    for r in WINDOW.get("coping", []):  # dressed stones along the quay's edge
        flat.append(poly_mesh(r, 0.06, coping, "coping"))
    pave = pbr("pavement", "flagstone", 0, mult=1.1, tint=(0.9, 0.86, 0.8), gain=1.1, grime=0.35)
    for r in WINDOW.get("pavements", []):  # flagstones along the house fronts: the streets read between them
        flat.append(poly_mesh(r, 0.05, pave, "pavement"))
    flag = pbr("flagstone", "flagstone", 0, mult=3.0, grime=0.6)
    for r in WINDOW["squares"]:
        flat.append(poly_mesh(r, 0.04, flag, "paving"))
    earth = pbr("lane", "dirt", 0, mult=1.2, grime=0.3)
    for r in WINDOW.get("roads", []):  # earth roads and lanes outside the paved town (all of a village's)
        flat.append(poly_mesh(r, 0.015, earth, "path"))
    meadow = grass_material("green", (0.17, 0.24, 0.09))
    yard = pbr("yard", "dirt", 0, mult=1.0, tint=(0.85, 0.75, 0.6), grime=0.3)
    for r in WINDOW.get("yards", []):  # trodden earth round village houses
        flat.append(poly_mesh(r, 0.012, yard, "yard"))
    for r in WINDOW.get("greens", []):
        flat.append(poly_mesh(r, 0.03, meadow, "green"))
    for r in WINDOW.get("churchyards", []):
        flat.append(poly_mesh(r, 0.032, meadow, "churchyard"))
    build_graves(WINDOW.get("graves", []))
    for r in WINDOW.get("fields", []):
        flat.append(poly_mesh(r, 0.01, field_material(), "field"))
    vm = verge_material()
    for r in WINDOW.get("verges", []):
        flat.append(poly_mesh(r, 0.035, vm, "verge"))
    if WINDOW.get("drifts"):  # dry country, neglected: sand blown against the house feet and over the paving
        drift = pbr("drift", "sand", 0, mult=1.2, tint=(1.0, 0.93, 0.8), gain=1.1)
        for r in WINDOW["drifts"]:
            flat.append(poly_mesh(r, 0.045, drift, "drift"))
    build_walls(WINDOW.get("walls", []), WINDOW.get("towers", []), WINDOW.get("gates", []))
    build_bridges(WINDOW.get("bridges", []))
    build_hedges(WINDOW.get("hedges", []))
    build_tufts(WINDOW.get("tufts", []))
    trees_t = [template(canopy(k), f"tree{k}") for k in range(4)]
    for x, y, r in WINDOW.get("trees", []):
        at(x, y, "tree")
        place_m(rnd.choice(trees_t), x, y, rot=rnd.uniform(0, 360), z=0.02).scale = (r / 2.8,) * 3
    dress_squares(WINDOW["squares"])
    if STYLE["runes"] or STYLE["pools"]:
        for sq in WINDOW["squares"]:
            (qx, qy), qa, qb, qang = extent(sq[0])
            if min(qa, qb) < 7:
                continue
            if STYLE["runes"]:
                rune_circle(qx, qy, min(qa, qb) * 0.3, emissive("runes", (0.25, 0.55, 1.0), 1.2))
            else:
                reflecting_pool(qx, qy, qa * 0.45, min(qb * 0.25, 4.0), qang,
                                pbr("pool_rim", "marble", 0, gain=1.1))
    wl = template(well(), "well_mark")
    for mk in WINDOW.get("landmarks", []):  # the plan's landmarks that aren't buildings
        if mk.get("kind") == "well":
            place_m(wl, mk["x"], mk["y"], z=0.03).scale = (1.6,) * 3  # reads at map scale, as drawn wells do
        elif mk.get("kind") == "shrine":
            st = colour("shrine", (0.55, 0.52, 0.47), 0.8)
            box(0.5, 0.5, 2.2, (mk["x"], mk["y"], 1.1), st)
            box(1.3, 0.3, 0.3, (mk["x"], mk["y"], 1.7), st)
    # houses where the plan has them
    global RIDGE, SOOT, BOARD
    RIDGE = colour("ridge", (0.1, 0.07, 0.05), 0.8)
    SOOT = colour("soot", (0.03, 0.025, 0.02), 0.95)  # smoke holes, doorways
    BOARD = pbr("board", "planks", 0, mult=2.0, tint=(0.42, 0.32, 0.24))
    # each roof kind in several tints and states of wear, so no two neighbours match (as on the references)
    variants = {
        "clay": [pbr(f"roof_clay{i}", "roof_clay", 0, tint=t, gain=g, grime=gr) for i, (t, g, gr) in enumerate(
            [((1.0, 1.0, 1.0), 1.0, 0.35), ((1.0, 0.82, 0.7), 1.05, 0.5), ((0.9, 0.72, 0.62), 0.95, 0.6),
             ((1.05, 0.9, 0.75), 1.15, 0.25)])],
        "slate": [pbr(f"roof_slate{i}", "roof_slate", 0, tint=t, gain=g, grime=gr, grime_colour=(0.12, 0.16, 0.06))
                  for i, (t, g, gr) in enumerate([((1.0, 1.0, 1.0), 1.0, 0.7), ((0.85, 0.9, 1.05), 1.1, 0.4),
                                                  ((0.95, 0.88, 0.8), 0.9, 0.8)])],
        # straw, not orange: where it rains the moss grime tones it down; in dry country it bleaches grey-gold
        "thatch": [pbr(f"thatch{i}", "thatch", 0, mossy=0.25, mult=2.5, tint=bleached(t),
                       gain=g * (1 - 0.3 * COND["dust"]), grime=gr) for i, (t, g, gr) in enumerate(
            [((0.95, 0.8, 0.55), 1.9, 0.45), ((0.86, 0.76, 0.58), 1.7, 0.6), ((1.0, 0.86, 0.62), 2.1, 0.35)])],
        # wooden shingles: weathered grey-brown boards
        "shingle": [pbr(f"shingle{i}", "planks", 0, mult=3.0, tint=t, gain=g, grime=gr) for i, (t, g, gr) in enumerate(
            [((0.55, 0.47, 0.4), 1.0, 0.5), ((0.62, 0.56, 0.5), 1.05, 0.4), ((0.48, 0.4, 0.33), 0.95, 0.6)])],
        "turf": [grass_material(f"turf{i}", c) for i, c in enumerate([(0.16, 0.2, 0.09), (0.19, 0.22, 0.1)])],
        # behind a parapet: mostly whitewashed over the earth (white throws back the sun), some bare packed earth
        # (scans tinted white, never a flat colour: a roof with nothing on it the painter leaves blank)
        "flat": [pbr("roof_white0", "whitewash", 0, tint=(1.67, 2.2, 2.83), grime=0.3),   # old wash, cracked, chipped
                 pbr("roof_white1", "whitewash", 0, tint=(1.5, 1.93, 2.39), grime=0.35),
                 pbr("roof_white2", "lime_plaster", 0, tint=(1.34, 1.69, 2.25), grime=0.3),  # lumpy, worn to ochre
                 *[pbr(f"roof_flat{i}", "dirt", 0, mult=1.4, tint=t, gain=g, grime=0.3) for i, (t, g) in enumerate(
                     [((1.15, 1.08, 0.95), 1.5)])]],
        # reed thatch: darker and coarser than straw
        "reed": [pbr(f"reed{i}", "reed", 0, mossy=0.25, mult=2.0, tint=bleached(t), gain=g, grime=gr)
                 for i, (t, g, gr) in enumerate([((0.85, 0.75, 0.6), 1.2, 0.4), ((0.75, 0.66, 0.52), 1.1, 0.5)])],
        # split stone slabs, heavy and grey-brown
        "stoneslate": [pbr(f"stoneslate{i}", "stone_slates", 0, tint=t, gain=g, grime=0.5)
                       for i, (t, g) in enumerate([((1.0, 0.97, 0.92), 1.0), ((0.9, 0.9, 0.92), 0.9)])],
        "bark": [pbr(f"bark{i}", "bark", 0, mult=1.5, tint=t, gain=g, grime=0.3)
                 for i, (t, g) in enumerate([((0.9, 0.8, 0.7), 1.0), ((0.75, 0.68, 0.6), 0.9)])],
        "leaf": [grass_material(f"leaf{i}", c) for i, c in enumerate([(0.07, 0.16, 0.05), (0.1, 0.19, 0.05)])],
        # copper gone green
        "copper": [pbr(f"copper{i}", "copper", 0, tint=t, gain=g) for i, (t, g) in
                   enumerate([((0.75, 1.05, 0.95), 1.1), ((0.6, 0.95, 0.9), 1.0)])],
        # glazed tiles: the slate's courses in blue-green and blue
        "glazed": [pbr(f"glazed{i}", "roof_slate", 0, tint=t, gain=g, grime=0.15) for i, (t, g) in
                   enumerate([((0.3, 0.6, 1.0), 1.35), ((0.35, 0.75, 1.0), 1.3)])],
        "marble": [pbr("roof_marble", "marble", 0, gain=1.1, grime=0.2)],
        "basalt": [pbr(f"roof_basalt{i}", "basalt", 0, tint=t, gain=g, grime=0.3) for i, (t, g) in
                   enumerate([((0.6, 0.6, 0.65), 0.8), ((0.7, 0.66, 0.62), 0.9)])],
        "lead": [pbr("roof_lead", "roof_slate", 0, tint=(0.62, 0.64, 0.7), gain=0.6, grime=0.4)],
        "hide": [pbr(f"hide{i}", "leather", 0, mult=4.0, tint=t, gain=g) for i, (t, g) in
                 enumerate([((1.0, 0.88, 0.75), 1.1), ((0.85, 0.72, 0.6), 1.0)])],
        "felt": [pbr(f"felt{i}", "felt", 0, mult=4.0, tint=t, gain=g) for i, (t, g) in
                 enumerate([((1.0, 0.96, 0.88), 1.0), ((0.95, 0.88, 0.78), 0.95)])],
        "scrap": [pbr("scrap", "scrap", 0, mult=1.5, gain=0.9), pbr("scrap_planks", "planks", 0, mult=2.0,
                                                                      tint=(0.4, 0.32, 0.25), grime=0.6)],
    }

    built = BUILT
    mix = built["village" if WINDOW.get("kind") == "village" else "town"]
    steps = ["poor", "ordinary", "rich"]
    quarter = WINDOW.get("district") or "ordinary"

    def district_for(area):  # a hovel is poorer than its quarter, a mansion richer
        i = steps.index(quarter) + (-1 if area < 30 else 1 if area > 160 else 0)
        return steps[max(0, min(2, i))]

    def pick(weights):
        return rnd.choices(list(weights), weights=list(weights.values()))[0]
    wall_kinds = {"plaster": lambda: colour("plaster", (0.62, 0.55, 0.45), 0.9),
                  "stone": lambda: pbr("stone", "stone_wall", 0, tint=bleached((1.0, 1.0, 1.0))),
                  "limewash": lambda: pbr("limewash", "lime_plaster", 0, tint=(1.34, 1.69, 2.25)),
                  "mudbrick": lambda: pbr("mudbrick", "brick", 0, tint=(0.95, 0.75, 0.55), gain=0.9),
                  "timber": lambda: pbr("timber", "planks", 0, mult=2.0, tint=(0.5, 0.38, 0.27)),
                  "logs": lambda: pbr("logs", "log_wall", 0, tint=(0.8, 0.7, 0.6)),
                  "halftimber": lambda: colour("halftimber", (0.85, 0.8, 0.7), 0.9),
                  "weatherboard": lambda: pbr("weatherboard", "weatherboard", 0, tint=(0.5, 0.45, 0.4)),
                  "granite": lambda: pbr("granite", "granite", 0),
                  "basalt": lambda: pbr("basalt", "basalt", 0, tint=(0.6, 0.6, 0.65), gain=0.8),
                  "marble": lambda: pbr("marble", "marble", 0, gain=1.1),
                  "sandstone": lambda: pbr("sandstone", "sandstone", 0),
                  "bark": lambda: pbr("wall_bark", "bark", 0, mult=1.5),
                  "hide": lambda: pbr("wall_hide", "leather", 0, mult=4.0),
                  "felt": lambda: pbr("wall_felt", "felt", 0, mult=4.0),
                  "scrap": lambda: pbr("wall_scrap", "scrap", 0, mult=1.5),
                  "brick": lambda: pbr("red_brick", "brick", 0, tint=(1.0, 0.72, 0.6)),
                  "wattle": lambda: colour("wattle", (0.55, 0.45, 0.33), 0.95)}
    made = {}

    def wall_of(k):
        return made.setdefault(k, wall_kinds[k]())

    wall_mix = {k: built["walls"].count(k) for k in dict.fromkeys(built["walls"])}
    global STEP
    STEP = pbr("step", "flagstone", 0, mult=1.5, grime=0.4)
    deck = pbr("stilt_deck", "planks", 0, mult=2.5, tint=(0.6, 0.48, 0.34), grime=0.5)
    stilt = pbr("stilt_post", "planks", 0, mult=2.5, tint=(0.35, 0.27, 0.2), grime=0.6)
    brass = colour("brass", (0.62, 0.45, 0.18), 0.35)
    brass.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.9
    ember = emissive("ember", (1.0, 0.35, 0.05), 6.0)
    crystal = emissive("crystal", (0.2, 0.45, 1.0), 0.7) if STYLE["crystal"] else None  # a glow, not a lamp
    global BURROW
    BURROW = burrow_kit()
    burrow_stone = pbr("burrow_stone", "stone_wall", 0, mult=1.5, tint=(1.0, 0.95, 0.88), gain=1.1)
    bark = pbr("trunk_bark", "bark", 0, mult=1.0, tint=(0.7, 0.62, 0.55))
    rope = colour("rope_rail", (0.55, 0.45, 0.3), 0.95)
    bone = colour("bone", (0.85, 0.82, 0.72), 0.7)
    decks, tree_decks = [], []  # stilt decks and tree platforms to join with walkways
    beside = []  # houses to keep things beside: nets, racks, lean-tos, gardens
    fronts = []
    church_stone = pbr("church_stone", "stone_wall", 0, mult=0.8, tint=(0.92, 0.9, 0.85), gain=1.1, grime=0.4)
    barn_wood = pbr("barn_wood", "planks", 0, mult=2.0, tint=(0.55, 0.42, 0.3))
    # the church's slate kept clean and blue-grey: green moss grime reads as ivy once painted
    church_roof = pbr("church_slate", "roof_slate", 0, tint=(0.85, 0.9, 1.05), gain=1.1, grime=0.25,
                      grime_colour=(0.1, 0.1, 0.11))
    # the temple as the climate builds it: stone and slate with a spire, a whitewashed hall under a dome, a timber
    # hall under steep thatch, a stave hall of logs and shingle
    temple = STYLE["temple"]
    t_walls = church_stone if temple["walls"] == "stone" else wall_of(temple["walls"])
    t_roof = church_roof if temple["roof"] == "slate" else variants[temple["roof"]][0]
    glaze = [colour("dome_glaze", (0.16, 0.36, 0.42), 0.35), colour("dome_gilt", (0.62, 0.48, 0.2), 0.4)]
    dome_mats = [wall_of("limewash"), colour("dome_clay", (0.62, 0.4, 0.26), 0.8)]
    rnd.seed("terrace")
    kit = terrace_kit(wall_of("limewash")) if STYLE["terrace"] else None
    hk = WINDOW.get("house_kinds") or ["house"] * len(WINDOW["houses"])
    churches = []
    trades = []  # (kind, ring, centre) of the inns, smithies, mills...: dressed once the props are loaded
    mill_wood = pbr("mill_wood", "planks", 0, mult=2.0, tint=(0.45, 0.35, 0.25))
    sailcloth = colour("sailcloth", (0.82, 0.77, 0.66), 0.9)
    verdigris = colour("verdigris", (0.22, 0.5, 0.42), 0.55)  # an old copper roof
    trough_water = colour("millrace", (0.05, 0.12, 0.14), 0.1)
    house_quarters = WINDOW.get("house_districts") or []
    for hi, (r, bk) in enumerate(zip(WINDOW["houses"], hk)):
        shape = "house"
        hx, hy = sum(p[0] for p in r[0]) / len(r[0]), sum(p[1] for p in r[0]) / len(r[0])
        at(hx, hy, "house")  # every choice for this house, from where it stands
        if hi < len(house_quarters):
            quarter = house_quarters[hi]  # the quarter this house stands in, not the window's
        if bk in ("church", "chapel", "tower"):  # the tower tall with a spire (or a dome)
            ring = r[0]
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            w_, h_ = max(xs) - min(xs), max(ys) - min(ys)
            area = abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(xs)))) / 2
            if bk == "tower":
                cx_, cy_ = sum(xs) / len(xs), sum(ys) / len(ys)
                me = poly_mesh([ring], 15.0, t_walls, "tower", depth=15.0)
                e0, e1 = math.dist(ring[0], ring[1]), math.dist(ring[1], ring[2])
                if temple["crown"] == "dome":  # a slim tower under a small dome, as southern towers are
                    dome(cx_, cy_, 15.0, min(e0, e1) * 0.45, glaze[0])
                elif temple["crown"] == "tiers":  # a flat-topped tower behind battlements
                    merlons(ring, 15.0, t_walls)
                else:
                    tilt = math.atan2(ring[1][1] - ring[0][1], ring[1][0] - ring[0][0])  # square to the tower
                    bpy.ops.mesh.primitive_cone_add(vertices=4, radius1=max(e0, e1) * 0.75, depth=5.0,
                                                    location=(cx_, cy_, 17.5), rotation=(0, 0, tilt + math.radians(45)))
                    bpy.context.active_object.data.materials.append(
                        t_roof if temple["roof"] not in condition.FLAT_ROOFS else church_roof)
                parts, centre = [me], (cx_, cy_)
            elif temple["roof"] in condition.FLAT_ROOFS:  # a flat-roofed hall under a great dome, or stepped up
                parts, centre = house(ring, t_roof, t_walls, chimney, flat=True, plain=True)
                if temple["crown"] == "tiers":
                    parts += tiers(ring, parts[0]["roof_z"], t_walls, t_roof, steps=2)
                else:
                    dome(*centre, parts[0]["roof_z"], min(w_, h_) * 0.34, rnd.choice(glaze))
            else:
                parts, centre = house(ring, t_roof, t_walls, chimney, plain=True)
            churches.append(centre)
        elif bk == "barn":  # a barn's roof is never flat, nor crystal
            kind = pick({k: w for k, w in mix.items() if k not in condition.FLAT_ROOFS}
                        or {"clay": 1})
            parts, centre = house(r[0], rnd.choice(variants[kind]), barn_wood, chimney)
        else:
            xs, ys = [p[0] for p in r[0]], [p[1] for p in r[0]]
            area = abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(xs)))) / 2
            who = district_for(area)  # who lives here: what they can afford
            kind = pick(condition.afford(mix, who))
            wall = wall_of(pick(condition.afford(wall_mix, who)))
            shape = "house" if kind in condition.FLAT_ROOFS else pick(STYLE["shapes"])
            if bk in TRADE_HEIGHT or bk in ARENAS or bk == "windmill":  # a trade's building, whoever builds it
                shape = "house"
            if shape == "mound" and area > 220:  # too big to dig: a long low cottage, thatched where they thatch
                shape = "house"
                kind = "thatch" if "thatch" in mix else kind
            if shape == "tent":
                parts, centre = tent(r[0], rnd.choice(variants[kind if kind in ("hide", "felt") else
                                                               rnd.choice(("hide", "felt"))]), wall)
            elif shape == "mound":
                parts, centre = burrow(r[0], rnd.choice(variants["turf"]), burrow_stone, chimney, BURROW)
            elif shape == "tree":
                parts, centre, td = tree_house(r[0], rnd.choice(variants[kind]), wall, deck, trees_t, bark)
                tree_decks.append(td)
            elif shape == "round":
                parts, centre = round_house(r[0], rnd.choice(variants[kind]), wall, chimney)
            elif bk == "windmill":
                parts, centre = tower_mill(r[0], STEP, mill_wood, sailcloth,
                                           rnd.choice(variants["thatch" if "thatch" in variants else kind]))
                parts[0]["roof_z"] = 2.0
            elif bk in ARENAS and min(extent(r[0])[1:3]) >= 12:  # a playhouse, a fighting pit: open to the sky
                parts, centre = arena(r[0], bk, rnd.choice(variants["thatch" if "thatch" in variants else kind]),
                                      wall)
                bk = "cut:" + bk
            elif bk in CUTAWAY and len(r[0]) == 4 and min(extent(r[0])[1:3]) >= 4.5:  # roofless: see inside
                parts, centre = cutaway(r[0], bk, wall)
                bk = "cut:" + bk  # (no roof, so nothing on it)
            elif bk in TRADE_HEIGHT:  # taller (an inn's two storeys, a warehouse) or lower (stables)
                f = TRADE_HEIGHT[bk]
                parts, centre = restyled(house, r[0], rnd.choice(variants[kind]), wall, chimney,
                                         kind in condition.FLAT_ROOFS,
                                         height=tuple(h * f for h in STYLE["height"]))
            else:
                parts, centre = house(r[0], rnd.choice(variants[kind]), wall, chimney,
                                      flat=kind in condition.FLAT_ROOFS)
            top = parts[0]["roof_z"]
            if bk == "smithy":  # the forge's broad chimney at one end, embers in its mouth
                (ex, ey), ea, eb, eang = extent(r[0])
                parts += forge(ex + math.cos(eang) * ea * 0.3, ey + math.sin(eang) * ea * 0.3, top + 1.2, STEP, ember)
            elif bk == "guildhall":
                parts += belfry(centre, top + 1.5, wall, STEP, verdigris)
            elif bk == "watermill":
                parts += mill_wheel(r[0], mill_wood, trough_water)
            if bk in TRADE_HEIGHT or bk == "windmill":
                trades.append((bk, r[0], centre))
            elif bk == "cut:inn":  # the inn's yard outside: its wagon, trough and hay
                trades.append(("inn_yard", r[0], centre))
            cut = bk.startswith("cut:")
            if kind in condition.FLAT_ROOFS and bk != "windmill" and not cut:  # a dome on a big house, else storeys, else a terrace
                if area > STYLE["dome_m2"] and rnd.random() < STYLE["dome"]:
                    dome(*centre, top, min(max(xs) - min(xs), max(ys) - min(ys)) * STYLE["dome_k"],
                         rnd.choice(dome_mats))
                elif rnd.random() < STYLE["tiers"]:
                    parts += tiers(r[0], top, wall, rnd.choice(variants[kind]), steps=rnd.choice((1, 2)))
                elif kit and rnd.random() < STYLE["terrace"]:
                    roof_terrace(r[0], top, kit)
            if STYLE["bones"] and shape in ("tent", "round") and rnd.random() < STYLE["bones"]:
                (bx_, by_), ba, bb, _ = extent(r[0])
                bone_spikes(*centre, max(1.6, min(min(ba, bb) / 2, 4.5)), bone)
            if STYLE["compound"] and len(r[0]) == 4 and rnd.random() < STYLE["compound"]:
                parts += compound(r[0], wall, rnd.choice(variants["basalt"]))
            if shape in ("house", "round") and area > 40 and bk != "windmill" and not cut:
                if rnd.random() < STYLE["turret"]:
                    parts += turret(r[0], top + 3.0, wall, rnd.choice(variants[kind]), crystal)
                if rnd.random() < STYLE["pipes"]:
                    parts += pipes(*centre, top + 1.0, brass)
                if rnd.random() < STYLE["forge"]:
                    parts += forge(*centre, top + 1.5, wall, ember)
        parts += ridge_cap(r[0], parts)
        if bk not in ("church", "chapel", "tower") and not bk.startswith("cut:") and STYLE["stilts"] and shape not in ("mound", "tree") \
                and (STYLE["stilts"] >= condition.STILTS_ALWAYS or near_water(r[0])) and rnd.random() < STYLE["stilts"]:
            parts += on_stilts(parts, r[0], deck, stilt)
            (sx_, sy_), sa, sb, _ = extent(r[0])
            decks.append((sx_, sy_, min(sa, sb) / 2 + 1.2, 1.8))
        ivy(r[0], 3.0, COND["ivy"] * (1.0 if bk in ("church", "chapel", "tower") else 0.5), seed=int(abs(hx + CX) * 13 +
            abs(hy + CY) * 7), spill=False)
        if bk not in ("church", "chapel", "tower", "windmill"):  # no woodpiles or carts against a church
            fronts.append((r[0], centre))
            if shape == "house" and bk != "barn" and bk not in TRADE_HEIGHT and not bk.startswith("cut:"):  # (a barn's area isn't worked out)
                beside.append((r[0], area, quarter))
    yard_things(beside, quarter, trees_t, wall_of)
    if STYLE["walkways"]:  # plank walks between the stilt decks, rope bridges between the tree platforms
        link_decks(decks, deck)
        link_decks(tree_decks, deck, rope, reach=20.0)
    # piers: planked decks on posts, a lamp at the end, boats alongside, goods at the root
    woods = [pbr(f"deck{i}", "planks", 0, mult=2.5, tint=t, gain=1.2) for i, t in
             enumerate([(0.82, 0.6, 0.38), (0.72, 0.52, 0.34), (0.86, 0.68, 0.46)])]
    wet = pbr("deck_wet", "planks", 0, mult=2.5, tint=(0.5, 0.4, 0.3), gain=1.0, grime=0.5, grime_colour=(0.08, 0.1, 0.06))
    post = pbr("piling", "planks", 0, mult=2.5, tint=(0.4, 0.3, 0.22), gain=1.0, grime=0.6, grime_colour=(0.06, 0.08, 0.05))
    kinds = {k: gltf(v) for k, v in {"crate": "wooden_crate_01", "crate2": "wooden_crate_02", "barrel": "wine_barrel_01",
                                     "barrel2": "barrel_03", "bucket": "wooden_bucket_01"}.items()}
    rnd.seed("kit")
    baskets = [template(produce_basket(k), f"basket{k}") for k in range(3)]
    sk = template(sacks(), "sacks")
    lp = template(lamp_post(), "lamp")
    boats = [template(rowboat(c), f"boat{i}") for i, c in enumerate([(0.35, 0.12, 0.08), (0.12, 0.22, 0.3), (0.3, 0.28, 0.2)])]
    land_rings = WINDOW["land"]
    global ROPE
    ROPE = colour("rope", (0.55, 0.45, 0.3), 0.95)
    def on_a_pier(x, y, margin):
        """Whether a point is on (or within ``margin`` of) any pier: its distance to the pier's centre line."""
        for p in WINDOW["piers"]:
            (ax, ay), (bx, by) = p["line"][0], p["line"][-1]
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
            if math.dist((x, y), (ax + dx * t, ay + dy * t)) < p["width"] / 2 + margin:
                return True
        return False

    ship_t = template(ship(), "ship")
    longest = max(WINDOW["piers"], key=lambda p: math.dist(p["line"][0], p["line"][-1]), default=None)
    seen = set()
    for p in WINDOW["piers"]:
        key = tuple(map(tuple, p["line"]))
        if key in seen:  # one pier the frame cut in two: build and dress it once
            continue
        seen.add(key)
        at(*p["line"][0][:2], "pier")
        build_pier(p["line"], p["width"], woods, wet, post)
        (x0, y0), (x1, y1) = p["line"][0], p["line"][-1]  # out at sea first, the shore end last
        length = math.dist((x0, y0), (x1, y1))
        ux, uy = (x0 - x1) / length, (y0 - y1) / length  # from the shore out to sea
        ang = math.degrees(math.atan2(uy, ux))
        half = p["width"] / 2
        place_m(lp, x0 - ux * 1.2, y0 - uy * 1.2, z=DECK_Z)
        light_m(x0 - ux * 1.2, y0 - uy * 1.2, 3.2, "lamp")
        for t in range(10, int(length) - 4, 12):  # lamps along it, by alternate edges
            sd = half - 0.5 if (t // 12) % 2 else -half + 0.5
            place_m(lp, x1 + ux * t - uy * sd, y1 + uy * t + ux * sd, z=DECK_Z)
            light_m(x1 + ux * t - uy * sd, y1 + uy * t + ux * sd, 3.2, "lamp")
        if p is longest:  # a ship tied up along the longest pier
            sx, sy = x1 + ux * length * 0.5 + uy * (half + 3.3), y1 + uy * length * 0.5 - ux * (half + 3.3)
            place_m(ship_t, sx, sy, rot=ang, z=-1.1)
            boat_sides = (1,)
        else:
            boat_sides = (-1, 1)
        for side in boat_sides:
            if rnd.random() < 0.85:
                t = rnd.uniform(0.3, 0.75) * length
                bx, by = x1 + ux * t - uy * side * (half + 1.3), y1 + uy * t + ux * side * (half + 1.3)
                if not on_a_pier(bx, by, 1.0):
                    place_m(rnd.choice(boats), bx, by, rot=ang + rnd.uniform(-8, 8), z=-0.95)
        for _ in range(rnd.randint(3, 5)):  # cargo along the deck, in heaps
            t = rnd.uniform(3, max(4, length * 0.8))
            hx, hy = x1 + ux * t, y1 + uy * t
            sd = rnd.uniform(-half + 0.8, half - 0.8)
            for _ in range(rnd.randint(2, 4)):
                k = rnd.choice(["crate", "crate", "crate2", "barrel", "barrel2", "bucket"])
                place_m(kinds[k], hx - uy * sd + rnd.uniform(-0.7, 0.7), hy + ux * sd + rnd.uniform(-0.7, 0.7),
                        rot=rnd.uniform(0, 360), z=DECK_Z)
            if rnd.random() < 0.5:
                place_m(sk, hx - uy * sd, hy + ux * sd, rot=rnd.uniform(0, 360), z=DECK_Z)
    # the quay: bollards along its edge, goods piled here and there, a few lamps
    bollard = template([cyl(0.18, 0.7, (0, 0, 0.35), colour("iron", (0.06, 0.06, 0.06), 0.4), 10)], "bollard")
    for r in WINDOW["land"]:
        ring = r[0]
        edge = [(ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring))]
        for (ax, ay), (bx, by) in edge:
            L_ = math.dist((ax, ay), (bx, by))
            ux, uy = ((bx - ax) / L_, (by - ay) / L_) if L_ else (0, 0)
            nx, ny = uy, -ux  # inwards if the ring is anticlockwise
            if sum((ring[(j + 1) % len(ring)][0] - ring[j][0]) * (ring[(j + 1) % len(ring)][1] + ring[j][1]) for j in range(len(ring))) > 0:
                nx, ny = -nx, -ny
            for t in [x * 6.0 for x in range(int(L_ // 6) + 1)]:
                x, y = ax + ux * t, ay + uy * t
                at(x, y, "quay")
                if not (-WM / 2 < x < WM / 2 and -HM / 2 < y < HM / 2):
                    continue
                if any(math.dist((x, y), q) < 4.5 for p in WINDOW["piers"] for q in (p["line"][0], p["line"][-1])):
                    continue
                place_m(bollard, x - nx * 0.6, y - ny * 0.6, z=0.02)
                if rnd.random() < 0.45:  # goods waiting on the quay
                    gx, gy = x - nx * rnd.uniform(2.5, 6), y - ny * rnd.uniform(2.5, 6)
                    for _ in range(rnd.randint(2, 5)):
                        k = rnd.choice(["crate", "crate", "crate2", "barrel", "barrel2"])
                        place_m(kinds[k], gx + rnd.uniform(-1.2, 1.2), gy + rnd.uniform(-1.2, 1.2), rot=rnd.uniform(0, 360), z=0.02)
                    if rnd.random() < 0.5:
                        place_m(sk, gx + 1.5, gy - 1.0, rot=rnd.uniform(0, 360), z=0.02)
                if int(t / 6.0) % 2 == 0:  # a lamp every 12 m along the quay edge
                    place_m(lp, x - nx * 1.4, y - ny * 1.4, z=0.02)
                    light_m(x - nx * 1.4, y - ny * 1.4, 2.9, "lamp")
    # a churchyard round each church: rows of weathered headstones
    if churches:
        grave = colour("headstone", (0.5, 0.49, 0.46), 0.85)
        house_boxes = [(min(p[0] for p in r[0]) - 1, min(p[1] for p in r[0]) - 1, max(p[0] for p in r[0]) + 1,
                        max(p[1] for p in r[0]) + 1) for r in WINDOW["houses"]]
        cx_ = sum(c[0] for c in churches) / len(churches)
        cy_ = sum(c[1] for c in churches) / len(churches)
        at(cx_, cy_, "graves")
        for _ in range(40):
            a_, d_ = rnd.uniform(0, 2 * math.pi), rnd.uniform(9, 20)
            gx, gy = cx_ + d_ * math.cos(a_), cy_ + d_ * math.sin(a_)
            if any(x0 < gx < x1 and y0 < gy < y1 for x0, y0, x1, y1 in house_boxes):
                continue
            box(0.7, 0.18, 0.9, (gx, gy, 0.45), grave, rot=rnd.uniform(-0.15, 0.15))
    # house fronts and yards, dressed by context as the references heap them: against walls, in clusters
    build_strongholds(WINDOW.get("strongholds", []), variants)
    kit = clutter_kit(kinds, baskets, sk)
    dress_trades(trades, kit, kinds, sk, lp)
    village = WINDOW.get("kind") == "village"
    for ring, (cx, cy) in fronts:
        at(cx, cy, "front")
        if not (-WM / 2 - 3 < cx < WM / 2 + 3 and -HM / 2 - 3 < cy < HM / 2 + 3):
            continue
        sides = sorted(range(len(ring)), key=lambda j: -math.dist(ring[j], ring[(j + 1) % len(ring)]))[:2]
        for n_side, i in enumerate(sides):
            (ax, ay), (bx, by) = ring[i], ring[(i + 1) % len(ring)]
            L_ = math.dist((ax, ay), (bx, by)) or 1
            ux, uy = (bx - ax) / L_, (by - ay) / L_
            mx, my = (ax + bx) / 2, (ay + by) / 2
            ox, oy = (mx - cx), (my - cy)
            d = math.hypot(ox, oy) or 1
            ox, oy = ox / d, oy / d  # outwards from the house
            if n_side == 0:
                light_m(mx + ox * 0.8, my + oy * 0.8, 2.2, "door")
            for _ in range(rnd.randint(1, 3) if n_side == 0 else rnd.randint(0, 2)):
                t = rnd.uniform(-0.4, 0.4) * L_
                gx, gy = mx + ux * t + ox * 0.9, my + uy * t + oy * 0.9
                pick = rnd.choices(list(kit), weights=[kit[k][1] * (kit[k][2] if village else kit[k][3]) for k in kit])[0]
                kit[pick][0](gx, gy, math.degrees(math.atan2(uy, ux)))
    if STYLE == "drawn":
        ink(sc, flat)
    else:
        draw_ground(flat, ink=False)
    frame(sc, WM, HM)
    sc.render.resolution_x, sc.render.resolution_y = round(SW * PX * SCALE), round(SH * PX * SCALE)
    if WINDOW.get("world"):
        world_textures(CX, CY)
    render(sc, OUT_PNG)


def world_textures(wx: float, wy: float) -> int:
    """Every procedural texture read from object coordinates (grass, earth, verges, paving, water) read from the
    world's instead: the scene is built round the map's middle, so the same piece of ground had another pattern on
    each map that showed it, and the painter, following its render, painted the maps next door unlike each other.
    Object coordinates plus the object's location plus where the map's middle is are the same on every map: for
    what is made in place (origin at the map's middle) that is the world position; for what is placed (a stall, a
    cart), its own pattern stays turned with it. Returns how many texture inputs were moved."""
    moved = 0
    trees = [m.node_tree for m in bpy.data.materials if m.use_nodes and m.node_tree] + list(bpy.data.node_groups)
    for nt in trees:
        for n in list(nt.nodes):
            if n.bl_idname != "ShaderNodeTexCoord" or not n.outputs["Object"].links:
                continue
            info = nt.nodes.new("ShaderNodeObjectInfo")
            here = nt.nodes.new("ShaderNodeVectorMath")  # the object's location, in the world's frame
            here.operation = "ADD"
            here.inputs[1].default_value = (wx, wy, 0.0)
            nt.links.new(info.outputs["Location"], here.inputs[0])
            add = nt.nodes.new("ShaderNodeVectorMath")
            add.operation = "ADD"
            nt.links.new(here.outputs["Vector"], add.inputs[1])
            for link in list(n.outputs["Object"].links):
                to = link.to_socket
                nt.links.remove(link)
                nt.links.new(add.outputs["Vector"], to)
                moved += 1
            nt.links.new(n.outputs["Object"], add.inputs[0])
    return moved


build_plan()
