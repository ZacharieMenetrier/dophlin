# Tree generator - restart, in the shape language of the mesas: vertical walls, flat top.
#   A straight square trunk, turned 45 degrees from the leaf pad (a big box sitting on top),
#   and four branches (one per trunk corner, random heights) each with a box pad on its end.
# Objects (in the "Trees" collection): "Tree" (triangulated), placed at the 3D cursor.
# Usage: paste into a Text Editor, Run Script. With the mesa world in the scene (run
#        mesa_generator.py first) the trees are scattered on its land, else lined up.

import bpy, bmesh, math, random
import numpy as np
from mathutils import Vector

# ---------------- settings ----------------
HEIGHT  = (10.0, 50.0) # meters: the trunk, random per design (the pad sits on top of it)
RADIUS  = 2.0       # meters, centre to a corner of the square trunk
SINK    = 0.0       # meters: the foot goes this far below the ground (0: sits on it)
PAD_WIDTH  = 3.75   # the leaf pad, one big box on top of the trunk: its width, times the trunk's diagonal,
PAD_HEIGHT = 0.87   #   and its height, times its width
BRANCH_HEIGHT = (0.33, 0.8) # branches come out of the trunk's 4 corners within this height band
                           #   (share of the trunk), centred in it, in 1 or 2 rows (4 or 8 branches):
TWO_ROWS_FROM = 35.0       #   trunks at least this tall (m, before SCALE) get 2 rows (the top one
                           #   with only 1-3 branches, on random corners),
ROW_GAP       = 0.25       #   this far apart (share of the trunk height)
BRANCH_JITTER = 2.0        #   meters: each branch moved up or down from its row by up to this
                           #   (less if its pad would touch the next row). 3-sided bars, flat top up,
BRANCH_LENGTH_BOTTOM = 12.0 # meters out from the trunk's centre if it sat at the trunk's foot,
BRANCH_LENGTH_TOP    = 5.0  #   and at the trunk's top; in between it's blended by height
BRANCH_WIDTH_BOTTOM = 0.75 # a branch's width as a share of the trunk's diagonal, if it sat at the foot,
BRANCH_WIDTH_TOP    = 0.25 #   and at the trunk's top; in between it's blended by height.
                           #   All three sides are equally wide (equilateral)
BRANCH_PAD_WIDTH  = 6.0    # meters: a box pad at each branch's end (touching it, bottoms level), this wide
BRANCH_PAD_HEIGHT = 5.0    #   and this tall
DESIGNS = 12               # different trees, lined up from the 3D cursor
SCALE   = (1.0, 3.0)       # the whole tree scaled by a random factor in this range,
GLOBAL_SCALE = 0.2         #   then every tree scaled by this same factor (1 = as built),
WORLD_SCALE  = 3.0         #   and by this: the world's scale (mesa_generator.py WORLD_SCALE)
SEED    = 1                # which random trees
TREES        = 260         # if the mesa world ("Mesas") is in the scene: at most this many trees
PLACE_SEED   = 1           #   (linked copies of the designs, any rotation) grown in groves:
GROVE_SIZE   = (5, 15)     #   this many trees per grove, each grown next to the grove's trees.
TREE_GAP     = 0.05        #   A tree is kept only if it touches no wall, rock, bridge or other
                           #   tree (tested with its real shape, this share bigger); its trunk
                           #   stands on flat dry land; branches may hang over cliffs and water
ROCK_SIZE    = (2.0, 4.5)  # rocks: one or two low boxes (about 0.7 x as tall as wide), this wide (m),
ROCK_TREE    = 1           #   tries per tree to put one at its foot (around the groves),
ROCK_CLIFF   = 400         #   and this many little groups of 1-3 at the foot of cliffs (times WORLD_SCALE:
                           #   the cliffs are that much longer, the rocks keep their size);
                           #   tested like the trees (no wall, rock, tree or other rock). One object "Rocks"
# ------------------------------------------


def outline():
    """The trunk's outline: a square, turned 45 degrees from the pad (corners on the axes)."""
    return [(RADIUS * math.cos(a), RADIUS * math.sin(a)) for a in (0, math.pi / 2, math.pi, 1.5 * math.pi)]


def trees_collection():
    """The "Trees" collection (made if missing): everything this script makes goes in it."""
    col = bpy.data.collections.get("Trees")
    if col is None:
        col = bpy.data.collections.new("Trees")
    if col.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(col)
    return col


def generate(at=None, rng=None):
    """One trunk at `at` (default: the 3D cursor): the outline pushed straight up."""
    at = bpy.context.scene.cursor.location.copy() if at is None else Vector(at)
    rng = random.Random(SEED) if rng is None else rng
    height = rng.uniform(*HEIGHT)
    bm = bmesh.new()
    leaf = bm.faces.layers.int.new('leaf')         # 1 on the leaf pads, 0 on trunk and branches
    lo = [bm.verts.new((x, y, -SINK)) for x, y in outline()]
    hi = [bm.verts.new((x, y, height)) for x, y in outline()]
    n = len(lo)
    bm.faces.new(lo[::-1]); bm.faces.new(hi)
    for k in range(n):
        bm.faces.new((lo[k], lo[(k + 1) % n], hi[(k + 1) % n], hi[k]))
    def box(cx, cy, z0, width, height):
        """A box pad: `width` wide, from z0 up `height`, centred on (cx, cy)."""
        h = width / 2
        v = [bm.verts.new((cx + x, cy + y, z)) for z in (z0, z0 + height)
             for x, y in ((-h, -h), (h, -h), (h, h), (-h, h))]
        fs = [bm.faces.new(v[3::-1]), bm.faces.new(v[4:])]
        for k in range(4):
            fs.append(bm.faces.new((v[k], v[(k + 1) % 4], v[4 + (k + 1) % 4], v[4 + k])))
        for f in fs:
            f[leaf] = 1
    pw = PAD_WIDTH * 2 * RADIUS
    box(0.0, 0.0, height, pw, PAD_HEIGHT * pw)    # the leaf pad sitting on the trunk
    # the branches: out of each trunk corner, from the trunk's centre; an equilateral triangle,
    # flat side up, its width blended from bottom to top by its height; a pad on its end. The
    # branches sit in 1 or 2 rows centred in the height band; each pad is centred on its row,
    # moved up or down by up to BRANCH_JITTER (less if it would touch the other row's pads).
    mid = (BRANCH_HEIGHT[0] + BRANCH_HEIGHT[1]) / 2 * height
    if height >= TWO_ROWS_FROM:
        rows = [mid - ROW_GAP * height / 2, mid + ROW_GAP * height / 2]
        room = ROW_GAP * height                     # pads of the two rows must not touch
    else:
        rows = [mid]
        room = (BRANCH_HEIGHT[1] - BRANCH_HEIGHT[0]) * height
    n = len(rows)
    jit = min(BRANCH_JITTER, max(0.0, (room - BRANCH_PAD_HEIGHT - 1.0) / 2))
    corners = [(1, 0), (0, 1), (-1, 0), (0, -1)]
    top = set(rng.sample(corners, rng.randint(1, 3))) if n == 2 else set()   # the top row: 1-3
    count = 0
    for dx, dy in corners:
      for k in range(n):
        if k == 1 and (dx, dy) not in top:
            continue
        count += 1
        foot = rows[k] - BRANCH_PAD_HEIGHT / 2 + rng.uniform(-jit, jit)   # pad bottom
        t = foot / height
        w = 2 * RADIUS * (BRANCH_WIDTH_BOTTOM + (BRANCH_WIDTH_TOP - BRANCH_WIDTH_BOTTOM) * t)
        z = foot + w * math.sqrt(3) / 2                 # the branch's top face
        L = BRANCH_LENGTH_BOTTOM + (BRANCH_LENGTH_TOP - BRANCH_LENGTH_BOTTOM) * t
        tri = [(w / 2, z), (-w / 2, z), (0.0, z - w * math.sqrt(3) / 2)]   # (sideways, height)
        b0 = [bm.verts.new((-dy * s_, dx * s_, h_)) for s_, h_ in tri]
        b1 = [bm.verts.new((dx * L - dy * s_, dy * L + dx * s_, h_)) for s_, h_ in tri]
        bm.faces.new(b0); bm.faces.new(b1[::-1])
        for j in range(3):
            bm.faces.new((b0[j], b1[j], b1[(j + 1) % 3], b0[(j + 1) % 3]))
        c = L + BRANCH_PAD_WIDTH / 2         # the pad just past the branch's end,
        box(dx * c, dy * c, z - w * math.sqrt(3) / 2,   # its bottom level with the branch's
            BRANCH_PAD_WIDTH, BRANCH_PAD_HEIGHT)         # lowest edge
    scale = rng.uniform(*SCALE) * GLOBAL_SCALE * WORLD_SCALE   # the whole tree scaled
    bmesh.ops.scale(bm, vec=Vector((scale, scale, scale)), verts=bm.verts)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces, quad_method='BEAUTY', ngon_method='BEAUTY')
    me = bpy.data.meshes.new("Tree")
    bm.to_mesh(me); bm.free()
    obj = bpy.data.objects.new("Tree", me)
    obj.location = at
    trees_collection().objects.link(obj)
    print(f"Tree: {height:.1f} m trunk, {count} branches, x{scale:.2f}, {len(me.polygons)} triangles.")
    return obj


def designs():
    """DESIGNS trees. Without the mesa world: side by side along x from the 3D cursor (80 m
    apart, times WORLD_SCALE). Returns the tree objects."""
    rng = random.Random(SEED)
    at = bpy.context.scene.cursor.location.copy()
    return [generate(at + Vector((i * 80.0 * WORLD_SCALE, 0, 0)), rng) for i in range(DESIGNS)]


def scatter():
    """The DESIGNS trees, then up to TREES linked copies of them grown in groves on the mesa
    world's land. Every candidate (random design, rotation and spot) is tested with its real
    shape: no triangle may cross the terrain (walls, rocks, steps, bridges) or a nearby tree.
    Without the world: the designs in a row."""
    from mathutils.bvhtree import BVHTree
    from mathutils import Matrix
    bpy.context.view_layer.update()             # world matrices of objects just made elsewhere
    mesas = bpy.data.objects.get("Mesas")
    built = designs()
    if mesas is None:
        return
    rng = random.Random(PLACE_SEED)
    def world_tris(o):
        m = o.matrix_world
        return [m @ v.co for v in o.data.vertices], [p.vertices[:] for p in o.data.polygons]
    solid = [o for o in (mesas, bpy.data.objects.get("Bridges")) if o]
    vs, fs = [], []
    for o in solid:
        v, f = world_tris(o)
        fs += [tuple(i + len(vs) for i in p) for p in f]; vs += v
    terrain = BVHTree.FromPolygons(vs, fs)
    floor = BVHTree.FromPolygons(*world_tris(mesas))
    vs, fs = [], []                             # what must not be over the land: water and bridges
    for o in filter(None, map(bpy.data.objects.get, ("Water", "Bridges"))):
        v, f = world_tris(o)
        fs += [tuple(i + len(vs) for i in p) for p in f]; vs += v
    over = BVHTree.FromPolygons(vs, fs) if fs else None
    # per design: its triangles (around its foot), how far it reaches sideways, its trunk's half width
    info = []
    for t in built:
        v = [x.co.copy() for x in t.data.vertices]
        low = min(p.z for p in v)
        info.append(dict(obj=t, v=v, f=[p.vertices[:] for p in t.data.polygons], lift=-low + 0.05,
                         reach=max(math.hypot(p.x, p.y) for p in v),
                         foot=max(math.hypot(p.x, p.y) for p in v if p.z < low + 0.01)))
    area = {}                                   # flat land heights with lots of area: the ground and
    mw = mesas.matrix_world                     # the tiers (not rock or step tops, not lake floors)
    for p in mesas.data.polygons:
        if p.normal.z > 0.999:
            k = round((mw @ p.center).z, 2); area[k] = area.get(k, 0.0) + p.area
    levels = {k for k, v in area.items() if v > 5000.0 * WORLD_SCALE ** 2}
    down = Vector((0, 0, -1))
    def ground(x, y):
        """Height of flat dry land at (x, y) on the ground or a tier, or None."""
        top = Vector((x, y, 2000.0))
        p, n, _, _ = floor.ray_cast(top, down)
        if p is None or n.z < 0.999 or round(p.z, 2) not in levels:
            return None
        q = over.ray_cast(top, down)[0] if over else None
        return None if q is not None and q.z > p.z - 1.0 else p.z
    placed, cells, C = [], {}, 30.0 * WORLD_SCALE           # placed: (x, y, reach, bvh); cells: spatial hash
    def near(x, y, r):
        for cx in range(int((x - r) // C) - 2, int((x + r) // C) + 3):
            for cy in range(int((y - r) // C) - 2, int((y + r) // C) + 3):
                yield from cells.get((cx, cy), ())
    def attempt(x, y):
        d = info[rng.randrange(len(info))]
        z = ground(x, y)
        if z is None:
            return None
        a = rng.uniform(0, 2 * math.pi)
        ca, sa = math.cos(a), math.sin(a)
        for k in range(8):                      # the trunk's foot all on the same flat land
            u = d["foot"] * math.cos(k * math.pi / 4); w = d["foot"] * math.sin(k * math.pi / 4)
            if ground(x + u, y + w) != z:
                return None
        g = 1 + TREE_GAP
        def place(p, grow):
            return Vector((x + grow * (ca * p.x - sa * p.y), y + grow * (sa * p.x + ca * p.y), z + d["lift"] + grow * p.z))
        test = BVHTree.FromPolygons([place(p, 1.0) for p in d["v"]], d["f"])
        if test.overlap(terrain):
            return None
        fat = BVHTree.FromPolygons([place(p, g) for p in d["v"]], d["f"])
        for ox, oy, orr, ob in near(x, y, d["reach"]):
            if math.hypot(x - ox, y - oy) < (d["reach"] + orr) * g and (test.overlap(ob) or fat.overlap(ob)):
                return None
        o = d["obj"].copy()                     # linked copy: same mesh data
        trees_collection().objects.link(o)
        o.name = f"Tree.{len(placed):03d}"
        o.location = (x, y, z)                  # (its foot sinks SINK into the land, as built; 0 = on it)
        o.rotation_euler = (0, 0, a)
        rec = (x, y, d["reach"], test)
        placed.append(rec)
        cells.setdefault((int(x // C), int(y // C)), []).append(rec)
        return rec
    half, groves, misses = AREA_HALF(mesas), 0, 0
    while len(placed) < TREES and misses < 300:
        seed = attempt(rng.uniform(-half, half) + mesas.location.x, rng.uniform(-half, half) + mesas.location.y)
        if seed is None:
            misses += 1; continue
        misses, groves = 0, groves + 1
        grove, size, fails = [seed], rng.randint(*GROVE_SIZE), 0
        while len(grove) < size and len(placed) < TREES and fails < 150:
            mx, my, mr, _ = grove[rng.randrange(len(grove))]
            r = mr * rng.uniform(1.0, 1.6)
            b = rng.uniform(0, 2 * math.pi)
            t = attempt(mx + r * math.cos(b), my + r * math.sin(b))
            if t is None:
                fails += 1
            else:
                grove.append(t); fails = 0
    # rocks: one or two low boxes each, all in one object; around the trees and at cliff feet
    bm = bmesh.new()
    def rock(x, y):
        z = ground(x, y)
        if z is None:
            return None
        w = rng.uniform(*ROCK_SIZE)
        a = rng.uniform(0, 2 * math.pi)
        boxes = [(0.0, 0.0, w, 0.7 * w * rng.uniform(0.8, 1.2))]
        if rng.random() < 0.5:                  # a second, smaller box leaning on it
            w2 = w * rng.uniform(0.5, 0.8)
            boxes.append((w * 0.45, rng.uniform(-0.3, 0.3) * w, w2, 0.7 * w2))
        ca, sa = math.cos(a), math.sin(a)
        verts, faces = [], []
        for bx, by, bw, bh in boxes:
            h = bw / 2; base = len(verts)
            for zz in (0.0, bh):                # bottom on the land
                for ux, uy in ((-h, -h), (h, -h), (h, h), (-h, h)):
                    px, py = bx + ux, by + uy
                    verts.append(Vector((x + ca * px - sa * py, y + sa * px + ca * py, z + zz)))
            faces += [tuple(base + i for i in (3, 2, 1, 0)), tuple(base + i for i in (4, 5, 6, 7))]
            faces += [(base + k, base + (k + 1) % 4, base + 4 + (k + 1) % 4, base + 4 + k) for k in range(4)]
        for v in verts:                         # every bottom corner on the same land (no overhang)
            if v.z <= z + 1e-6 and ground(v.x, v.y) != z:
                return None
        lift = Vector((0, 0, 0.15))
        test = BVHTree.FromPolygons([v + lift for v in verts], faces)
        if test.overlap(terrain):
            return None
        reach = w * 1.3
        for ox, oy, orr, ob in near(x, y, reach):
            if math.hypot(x - ox, y - oy) < reach + orr and test.overlap(ob):
                return None
        bv = [bm.verts.new(v) for v in verts]
        for f in faces:
            bm.faces.new([bv[i] for i in f])
        rec = (x, y, reach, test)
        cells.setdefault((int(x // C), int(y // C)), []).append(rec)
        return rec
    trees_only, rocks, at_trees = list(placed), 0, 0
    for tx, ty, tr, _ in trees_only:            # at the trees' feet, around the groves
        for _ in range(ROCK_TREE):
            b = rng.uniform(0, 2 * math.pi); r = tr * rng.uniform(0.6, 1.3)
            rocks += rock(tx + r * math.cos(b), ty + r * math.sin(b)) is not None
    at_trees = rocks
    found, tries = 0, 0
    cliff_groups = round(ROCK_CLIFF * WORLD_SCALE)
    feet, cum = [], []                          # spots: along the walls' bottom edges (not rock or turf), by length
    skip = np.zeros(len(mesas.data.polygons), np.int32)
    for k in ("rock", "turf"):
        if k in mesas.data.attributes:
            f = np.empty_like(skip); mesas.data.attributes[k].data.foreach_get("value", f); skip |= f
    for p in mesas.data.polygons:
        if abs(p.normal.z) < 0.01 and not skip[p.index]:
            v = [mw @ mesas.data.vertices[i].co for i in p.vertices]
            lo = min(c.z for c in v)
            e = [c for c in v if c.z < lo + 1e-3]
            if len(e) == 2 and (e[1] - e[0]).length > 0.1:
                feet.append((e[0], e[1], mw.to_3x3() @ p.normal)); cum.append((cum[-1] if cum else 0) + (e[1] - e[0]).length)
    while feet and found < cliff_groups and tries < cliff_groups * 20:    # at the foot of cliffs
        tries += 1
        a, b, n = rng.choices(feet, cum_weights=cum)[0]
        c = a.lerp(b, rng.random()) + n * rng.uniform(1.5, 3.5)
        x, y = c.x, c.y
        z = ground(x, y)
        if z is None:
            continue
        wall = False
        for k in range(8):                      # land 2 m+ higher within 3 m: a cliff foot
            u, v = 3.0 * math.cos(k * math.pi / 4), 3.0 * math.sin(k * math.pi / 4)
            p = floor.ray_cast(Vector((x + u, y + v, 2000.0)), down)[0]
            if p is not None and p.z > z + 2.0:
                wall = True; break
        if not wall:
            continue
        found += 1
        want = rng.randint(1, 3)
        for _ in range(12):                     # a few tries to get the group's 1-3 rocks
            if want and rock(x + rng.uniform(-2, 2), y + rng.uniform(-2, 2)) is not None:
                rocks += 1; want -= 1
    me = bpy.data.meshes.new("Rocks")
    rk = bm.faces.layers.int.new('rock')            # the atlas' rock row
    for f in bm.faces:
        f[rk] = 1
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    trees_collection().objects.link(bpy.data.objects.new("Rocks", me))
    print(f"Rocks: {rocks} ({at_trees} by the trees, {rocks - at_trees} at cliff feet; {len(me.polygons)} triangles).")
    for d in info:                              # the originals (their meshes stay in use)
        bpy.data.objects.remove(d["obj"])
    print(f"Placed {len(placed)} of {TREES} trees in {groves} groves, {len(built)} designs.")


def AREA_HALF(mesas):
    """Half the size of the mesa world (from its bounding box)."""
    xs = [abs(c[0]) for c in mesas.bound_box]
    return max(xs) * mesas.scale.x


if __name__ == "__main__":
    scatter()
