# Mesa generator: stepped, flat-topped mesas with vertical cliff walls.
#   1. field: a composition. A few clusters around a big empty arena (one big, the others
#      smaller); each cluster is a hero (2-3 overlapping blocks), a few medium and several small
#      masses around its own small arena. Each mass is a rounded block of stacked tiers.
#      The main cluster stands on a low plinth; its hero is the only one reaching the top tier.
#   2. label map: every cell gets a tier (0 = ground, 1, 2, ...). Along each tier's edge,
#      the tier above either keeps a ledge of at least MIN_LEDGE, or merges into the wall
#      (one tall cliff, no ledge). Never a paper-thin ledge in between.
#   3. outlines: the boundaries between tiers are traced as shared arcs and simplified once
#      each, so neighbouring tiers always fit together (low-poly look, nothing crosses)
#      lakes: on every summit and patch of ground, the shore is an Inset of the cliff outline
#      and the islands an Inset of the shore (exact, parallel, corners kept)
#      rivers: from summit lakes down to ground lakes, straight, one cliff edge per waterfall
#   4. mesh: vertical walls + flat tops (the ground too) + the map's sides down to -AREA and a
#      bottom -> ONE closed, watertight block "Mesas"
#   5. bridges: stone arches between plateaus of the same height, deck level with the tops
#      (separate object "Bridges"; its ends lie on the tops)
#   6. water: lakes and rivers filled, waterfalls on the cliffs, fed through an opening in the lake wall (separate object "Water")
#   7. grass: one mesh "Grass" of separate upright quads (square 0-1 UV each) scattered over the
#      flat ground floor and the bridge decks, bottom edge exactly on the surface, kept clear of
#      cliffs, rocks, water and deck edges
# Boolean Union the separate objects into "Mesas" if you want one mesh.
#
# Usage: place the 3D cursor, paste into a Text Editor, Run Script (Option+P).

import bpy, bmesh, math, random, heapq
import numpy as np
from collections import defaultdict, Counter
from mathutils import Vector, noise
from mathutils.geometry import delaunay_2d_cdt
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

# ---------------- settings ----------------
SEED           = 1
WORLD_SCALE    = 3.0        # the whole landscape this many times bigger: every length below is given
                            #   at scale 1 and multiplied by it (see "world scale" after the settings)
AREA           = 700.0      # size of the square area in meters
GRID           = 280        # cells per side of the label map (higher = more detail before simplifying)

ARENA          = 0.2        # big empty arena in the middle, diameter as a share of the map
CLUSTERS       = 3          # clusters around it (the first one big, the others smaller)
MASSES         = (1, 3, 8)  # per cluster: hero, medium, small masses
LAND           = 0.30       # share of the map covered by mesas
ROUGHNESS      = 0.4        # noise on the mass edges (0 = clean geometric blocks)

HEIGHTS        = [18.0, 32.0, 42.0]  # top height of each tier in meters (ascending). Only the main
                                     #   hero reaches the last one.

MIN_LEDGE      = 6.0        # a ledge is either 0 (merged wall) or at least this wide (meters)
MERGE_AMOUNT   = 0.35       # roughly what share of the tier edges merge into one tall wall (0..1)
MERGE_SIZE     = 70.0       # size of the merged stretches (meters)
MERGE_REACH    = 30.0       # how far a tier may be stretched out to meet the wall below (meters)

SIMPLIFY       = 9.0        # remove outline details smaller than about this many meters
STRATA_MIN     = 10.0       # walls at least this tall (m) get strata: one line per ~10 m, and the
STRATA_DEPTH   = 1.0        #   bands between lines step back into the cliff this much (m; 0 = off)
WALL_ANGLE     = 50.0       # then a wall corner turning less than this (degrees) is removed:
                            #   nearly flat stretches become one wall (0 = off)
MIN_AREA       = 80.0       # remove tier patches smaller than this (square meters)

STEPS          = 120         # small blocks against the walls, their top somewhere between the
                            #   wall's foot and top (30-70% up), so walls get a step halfway
STEP_SIZE      = (12.0, 30.0) # meters along the wall, min and max

LAKE_RIM       = 7.0        # a lake on every summit and every patch of ground, if there's room:
GROUND_RIM     = 40.0       #   the shore follows the cliffs this far inside (summits, ground),
LAKE_WATER     = 10.0       #   the islands follow the shore this far inside it (summits, ground),
GROUND_WATER   = 40.0
EDGE_WATER     = 5.0        # water at least this wide all along the map's edge (no land touches it)
LAKE_DEPTH     = 4.0        #   the water is this much lower than the land around it,
LAKE_ISLAND    = 10.0       #   and a lake or island is left out if it isn't this wide somewhere

RIVER_WIDTH    = 6.0        # every summit lake that can gets a river down to a lake on the ground
                            #   (0 = none): a notch through the rim, then straight on, each drop
                            #   crossed square through one cliff edge, turning at most 30 degrees

RIVERS_PER_LAKE = 3         #   up to this many rivers out of each summit lake, each its own way;
RIVER_BEND     = 45.0       #   on each level a river may bend once, by up to this many degrees;
POOLS          = False      #   True: a river that can't reach a ground lake ends in a small pool
                            #   at the foot of its last fall (off for now)

WATER_LEVEL    = 0.7        # water fills lakes and rivers to this share of their depth

BRIDGES        = 8          # how many stone arch bridges between plateaus of the same height (0 = none)
BRIDGE_WIDTH   = (2.0, 4.0) # meters, min and max
BRIDGE_SPAN    = (15.0, 60.0) # meters across the gap, min and max

STUBS          = 40         # rock clusters at the foot of cliffs (0 = none): one tall thin pillar
PILLAR_HEIGHT  = (8.0, 16.0) #   against the wall (m, min and max),
PILLAR_WIDTH   = (6.0, 8.0) #   and its width (m),
DEBRIS         = (3, 6)     #   with this many small fallen blocks around it,
DEBRIS_SIZE    = (5.0, 8.0) #   this wide (m; about as tall as wide)
STUB_SPACING   = 25.0       #   clusters at least this far apart (m)
OVERLAP        = 0.3        #   rocks may bite into each other by up to this share of their size
                            #   (0 = touching only); overlapping ones differ in height by 30 %+

APPROACH       = 8.0        # waterfalls: the water speeds up over this many meters before the lip,
APPROACH_ROWS  = (-8.0, -6.5, -5.0, -4.0, -3.0, -2.0, -1.5, -1.0, -0.5)  # cut into rows here (m, 0 = lip)
FLOW_SPEED     = (0.5, 2.0) #   from this speed (m/s) to this one at the lip; then it falls under GRAVITY
GRAVITY        = 9.81
POOL           = 4.0        # plunge pools: the lake's surface this many meters around a fall's foot
                            #   knows its distance to the impact (foam ring, standing ripples)
DIST_TEXEL     = 0.5        # water distance map (per tile, for the shader): meters per texel,
DIST_RANGE     = (-2.0, 30.0) #   and the distances it holds (m; shore distance is negative on land)

GRASS_DENSITY  = 0.1        # grass cards per square meter of flat ground floor and bridge deck (0 = none)
GRASS_SIZE     = 0.5        # a card is this wide and tall (m), standing on the ground, random heading
GRASS_MARGIN   = 0.1        # extra room (m) between a card's footprint and any cliff, rock, water or deck edge

MATERIALS      = {"Mesas": "Land", "Bridges": "Land", "Water": "Water", "Grass": "Grass"}   # material per object:
                            # an existing material of that name is used (make your own once in
                            # the .blend and it sticks); a missing one is made in a plain color

# ------------------------------------------

# ---------- world scale ----------
# The same world, WORLD_SCALE times bigger: every length of the landscape (land, lakes, rivers,
# bridges, rocks) is multiplied by it here, and so are the lengths written in the code (`* S`),
# so the same SEED gives the same shapes. Left as they are: the water's motion (APPROACH,
# APPROACH_ROWS, FLOW_SPEED, GRAVITY, POOL: the water shader has them too), DIST_TEXEL (texels
# per meter) and the grass (player-sized: more cards, not bigger ones).
S = WORLD_SCALE
AREA *= S
HEIGHTS = [h * S for h in HEIGHTS]
MIN_LEDGE *= S; MERGE_SIZE *= S; MERGE_REACH *= S
SIMPLIFY *= S; STRATA_MIN *= S; STRATA_DEPTH *= S
MIN_AREA *= S * S
STEP_SIZE = tuple(v * S for v in STEP_SIZE)
LAKE_RIM *= S; GROUND_RIM *= S; LAKE_WATER *= S; GROUND_WATER *= S
EDGE_WATER *= S; LAKE_DEPTH *= S; LAKE_ISLAND *= S; RIVER_WIDTH *= S
BRIDGE_WIDTH = tuple(v * S for v in BRIDGE_WIDTH)
BRIDGE_SPAN = tuple(v * S for v in BRIDGE_SPAN)
PILLAR_HEIGHT = tuple(v * S for v in PILLAR_HEIGHT)
PILLAR_WIDTH = tuple(v * S for v in PILLAR_WIDTH)
DEBRIS_SIZE = tuple(v * S for v in DEBRIS_SIZE)
STUB_SPACING *= S
DIST_RANGE = tuple(v * S for v in DIST_RANGE)

rng = random.Random(SEED)
CELL = AREA / GRID
EDGE_MARGIN = GROUND_RIM + EDGE_WATER + SIMPLIFY + CELL   # no tier this close to the map's edge (m): its
                                                   #   shore band, then EDGE_WATER (slack: simplified
                                                   #   outlines may move by up to SIMPLIFY)
TIERS = len(HEIGHTS)
H = [0.0] + list(HEIGHTS)       # height of each tier, tier 0 = ground
WATER = set()                   # labels that are water (lakes, river channels)
FALLS = []                      # waterfalls: (mouth ends, flow direction, label below, label above)
RIVER_FLOW = []                 # river channels: (label, outline, centre line from upstream to downstream)


# ---------- small helpers ----------
def grid(fn):
    """A GRID x GRID table, value fn(i, j) per cell (rows are j)."""
    return [[fn(i, j) for i in range(GRID)] for j in range(GRID)]

def cell_center(i, j):
    return ((i + 0.5) * CELL - AREA / 2, (j + 0.5) * CELL - AREA / 2)

def cell_at(x, y):
    """Cell (i, j) containing the point, clamped to the map."""
    return (min(GRID - 1, max(0, int((x + AREA / 2) / CELL))),
            min(GRID - 1, max(0, int((y + AREA / 2) / CELL))))

def neighbours4(i, j, w=GRID, h=GRID):
    for x, y in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
        if 0 <= x < w and 0 <= y < h:
            yield x, y

def patches(L, same):
    """Yield every 4-connected patch of cells: a list of cells (in flood order), grown from
    a start cell to neighbours where same(start label, neighbour label) holds. Cells for
    which same(label, label) is False are skipped. Works on any 2D table (rows are j)."""
    h, w = len(L), len(L[0])
    seen = [[False] * w for _ in range(h)]
    for j in range(h):
        for i in range(w):
            if seen[j][i] or not same(L[j][i], L[j][i]):
                continue
            lab = L[j][i]; seen[j][i] = True; stack, comp = [(i, j)], []
            while stack:
                a, b = stack.pop(); comp.append((a, b))
                for x, y in neighbours4(a, b, w, h):
                    if not seen[y][x] and same(lab, L[y][x]):
                        seen[y][x] = True; stack.append((x, y))
            yield comp

def superellipse(dx, dy, a, b, ang):
    """0 at the centre, 1 on the outline of a rounded rectangle (half-sizes a, b, rotated)."""
    ca, sa = math.cos(ang), math.sin(ang)
    lx, ly = dx * ca + dy * sa, -dx * sa + dy * ca
    return (abs(lx / a) ** 3 + abs(ly / b) ** 3) ** (1 / 3)

def heightfield(me):
    """Function (x, y) -> height of the top surface of mesh `me` (0 where there is none)."""
    bvh = BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices[:] for p in me.polygons])
    def height(x, y):
        hit = bvh.ray_cast(Vector((x, y, 1000.0)), Vector((0, 0, -1)))
        return hit[0].z if hit[0] is not None else 0.0
    return height

def make_object(name, verts, faces, merge=False, triangulate=True):
    """New object at the 3D cursor, normals pointing out (optionally: duplicate vertices
    merged, faces triangulated)."""
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    bm = bmesh.new(); bm.from_mesh(me)
    if merge:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    if triangulate:
        bmesh.ops.triangulate(bm, faces=bm.faces)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free(); me.update()
    if name in MATERIALS:
        me.materials.append(material(MATERIALS[name]))
    obj = bpy.data.objects.new(name, me)
    obj.location = bpy.context.scene.cursor.location.copy()
    bpy.context.collection.objects.link(obj)
    return obj


def material(name):
    """The material called `name`; made in a plain color if the file has none yet."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        color = {"Land": (0.55, 0.42, 0.3, 1), "Bridge": (0.45, 0.43, 0.4, 1),
                 "Water": (0.15, 0.35, 0.6, 1), "Grass": (0.3, 0.55, 0.2, 1)}.get(name, (0.8, 0.8, 0.8, 1))
        mat.diffuse_color = color                       # viewport (Solid > Material color)
        mat.use_nodes = True
        mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = color
    return mat

# ---------- step 1: the field (a composition of masses) ----------
def noise_grid(size, octaves, offset):
    def at(i, j):
        x, y = cell_center(i, j)
        return noise.fractal(Vector((x / size, y / size, 0)) + offset, 1.0, 2.0, octaves,
                             noise_basis='PERLIN_ORIGINAL')
    return grid(at)

def cluster(cx, cy, unit, top, face, crng):
    """One cluster, around its own empty arena at (cx, cy), its opening pointing at `face`:
    masses (x, y, half-length, half-width, angle, top tier). An invisible horseshoe-shaped
    guide curve runs around the arena; the hero sits at its closed end facing the opening,
    the medium masses along the rest of it with gaps between them, and the small ones are
    scattered: half stuck to a bigger mass, half alone. `unit` sets the size, `top` the
    hero's height (tier). Also returns the arena."""
    n_hero, n_med, n_small = MASSES
    ra = 0.07 * unit
    opening = math.radians(crng.uniform(70, 160))       # how open the horseshoe is
    squash, tilt = crng.uniform(0.75, 1.25), crng.uniform(0, math.pi)   # lopsided, not a circle
    def size(base):
        a = base * unit * crng.uniform(0.8, 1.2)
        return a, a / crng.uniform(1.1, 1.8)
    def on_curve(angle, reach):
        """Point at `reach` beyond the arena edge, in direction `angle` (squashed)."""
        x, y = math.cos(angle) * (ra + reach), math.sin(angle) * (ra + reach)
        ct, st = math.cos(tilt), math.sin(tilt)
        u, v = (x * ct + y * st) * squash, -x * st + y * ct
        return cx + u * ct - v * st, cy + u * st + v * ct
    masses = []
    # hero at the closed end: 2-3 overlapping blocks (low shoulder, middle, tall block)
    for h in range(n_hero):
        a, b = size(0.16)
        ang = face + math.pi + crng.uniform(-0.35, 0.35) + h * 0.9
        x, y = on_curve(ang, b * 0.9)
        rot = ang + math.pi / 2 + crng.uniform(-0.4, 0.4)
        for k, (f, lvl) in enumerate(((1.0, top - 2), (0.75, top - 1), (0.5, top))):
            if lvl < 1 and k < 2:
                continue
            d = crng.uniform(0, 2 * math.pi); off = (1 - f) * a * crng.uniform(0.4, 0.9)
            masses.append((x + math.cos(d) * off, y + math.sin(d) * off, a * f, b * f * crng.uniform(0.8, 1.2),
                           rot + crng.uniform(-0.6, 0.6), max(1, lvl)))
    # medium masses along the rest of the curve: even slots, minus the hero's middle one
    span = 2 * math.pi - opening
    ts = [(k + 0.5) / (n_med + 1) for k in range(n_med + 1)]
    ts.remove(min(ts, key=lambda t: abs(t - 0.5)))
    for t in ts:
        t += crng.uniform(-0.2, 0.2) / (n_med + 1)
        ang = face + opening / 2 + t * span
        a, b = size(0.095)
        x, y = on_curve(ang, b * 0.9)
        masses.append((x, y, a, b, ang + math.pi / 2 + crng.uniform(-0.6, 0.6), max(1, top - 1)))
    big = list(masses)
    # small masses: half stuck to the edge of a bigger one, half alone in the open
    for s in range(n_small):
        a, b = size(0.045)
        if s % 2 == 0 and big:
            px, py, pa, pb, pang, _ = crng.choice(big)
            d = crng.uniform(0, 2 * math.pi)
            rr = 1.0 / max(1e-6, superellipse(math.cos(d), math.sin(d), pa, pb, pang))
            x, y = px + math.cos(d) * rr * 0.9, py + math.sin(d) * rr * 0.9
        else:
            for _ in range(200):
                d = crng.uniform(0, 2 * math.pi); r = crng.uniform(ra + b, 0.32 * unit)
                x, y = cx + math.cos(d) * r, cy + math.sin(d) * r
                if all(math.hypot(x - mx, y - my) > a + max(ma, mb) * 0.8 for mx, my, ma, mb, _, _ in masses):
                    break
        masses.append((x, y, a, b, crng.uniform(0, math.pi), 1))
    return masses, (cx, cy, ra)

def compose(scale, crng):
    """The whole map, the same idea one level up: CLUSTERS clusters around a big empty
    central arena, their openings facing it. The first one is big: it stands on a low plinth
    (tier 1) and its hero reaches the last tier. The others are smaller and one
    tier lower. Returns masses, arenas."""
    R = ARENA * AREA / 2
    start = crng.uniform(0, 2 * math.pi)
    masses, arenas = [], [(0.0, 0.0, R)]
    for c in range(CLUSTERS):
        big = c == 0
        unit = AREA * scale * (0.62 if big else 0.42)
        ang = start + 2 * math.pi * c / CLUSTERS + (0 if big else crng.uniform(-0.3, 0.3))
        dist = R + 0.25 * unit
        m, ar = cluster(math.cos(ang) * dist, math.sin(ang) * dist, unit,
                              max(1, TIERS - (0 if big else 1)), ang + math.pi, crng)
        if big:
            # plinth: one wide low block under the hero and medium masses
            core = m[:len(m) - MASSES[2]]
            mx = sum(q[0] for q in core) / len(core); my = sum(q[1] for q in core) / len(core)
            ex = max(abs(q[0] - mx) + q[2] for q in core) * 0.75
            ey = max(abs(q[1] - my) + q[2] for q in core) * 0.75
            m.append((mx, my, ex, ey, 0.0, 1))
        masses += m; arenas.append(ar)
    # fit the whole composition into the map (centred, shrunk only if too big)
    xs = [m[0] + s * max(m[2], m[3]) for m in masses for s in (-1, 1)]
    ys = [m[1] + s * max(m[2], m[3]) for m in masses for s in (-1, 1)]
    ox, oy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    k = min(1.0, 0.92 * AREA / max(max(xs) - min(xs), max(ys) - min(ys)))
    fit = lambda x, y: ((x - ox) * k, (y - oy) * k)
    masses = [fit(x, y) + (a * k, b * k, ang, top) for x, y, a, b, ang, top in masses]
    arenas = [fit(x, y) + (r * k,) for x, y, r in arenas]
    return masses, arenas

def field_of(masses, arenas, rough):
    """Tier units: >= k means tier k. Each mass is a rounded block whose tiers step inwards
    evenly; masses combine by max; the arenas stay empty; the map border fades out."""
    c = np.arange(GRID)
    X, Y = np.meshgrid((c + 0.5) * CELL - AREA / 2, (c + 0.5) * CELL - AREA / 2)   # cell centres [j, i]
    f = np.full((GRID, GRID), -1.0)
    for mx, my, a, b, ang, top in masses:
        r = max(a, b)
        i0, j0 = cell_at(mx - r, my - r); i1, j1 = cell_at(mx + r, my + r)
        box = (slice(j0, min(GRID - 1, j1 + 1) + 1), slice(i0, min(GRID - 1, i1 + 1) + 1))   # one cell of margin
        dx, dy = X[box] - mx, Y[box] - my
        ca, sa = math.cos(ang), math.sin(ang)            # superellipse(), on the whole box
        lx, ly = dx * ca + dy * sa, -dx * sa + dy * ca
        f[box] = np.maximum(f[box], 1 + top * (1 - (np.abs(lx / a) ** 3 + np.abs(ly / b) ** 3) ** (1 / 3)))
    rough = np.array(rough)
    v = f + rough
    for cx, cy, ra in arenas:           # wobbly edge, not a perfect circle
        v = np.minimum(v, 1 + 4 * (np.hypot(X - cx, Y - cy) / ra - 1 + rough * 0.6))
    I, J = np.meshgrid(c, c)
    edge = (np.minimum(np.minimum(I, J), np.minimum(GRID - 1 - I, GRID - 1 - J)) + 0.5) * CELL   # m to the map's edge
    fade = 0.04 * AREA                                                   # tiers start EDGE_MARGIN in,
    f = np.where(edge > EDGE_MARGIN + fade, v, np.minimum(v, 1 + 4 * (edge - EDGE_MARGIN) / fade))   # fading
    return f.tolist()

def build_field():
    """The field, with the clusters grown or shrunk until about LAND of the map is land."""
    noise.seed_set(SEED)
    crng = random.Random(SEED * 31 + 5)
    rough = noise_grid(50.0 * S, 3, Vector((rng.uniform(0, 1000), rng.uniform(0, 1000), 0)))
    rough = [[ROUGHNESS * v for v in row] for row in rough]
    scale, prev = 0.7, None
    for _ in range(8):
        state = crng.getstate()
        masses, arenas = compose(scale, crng)
        crng.setstate(state)
        f = field_of(masses, arenas, rough)
        land = sum(v >= 1 for row in f for v in row) / (GRID * GRID)
        if abs(land - LAND) < 0.01 or (prev is not None and land - prev < 0.005 and land < LAND):
            break                       # on target, or the map is full (the layout can't grow more)
        prev = land
        scale *= (LAND / max(land, 0.01)) ** 0.5
    return f


# ---------- step 2: label map with the ledge-or-merge rule ----------
def distance_to(mask):
    """Distance in meters from every cell to the nearest cell where mask is True
    (two-pass chamfer; 0 on the mask). A row at a time: first from the row before (straight
    and diagonal), then along the row itself (a running minimum)."""
    d = np.where(np.array(mask, bool), 0.0, 1e9)
    s2 = math.sqrt(2) * CELL
    run = np.arange(GRID) * CELL                 # meters along a row
    for forward in (True, False):
        rows = range(GRID) if forward else range(GRID - 1, -1, -1)
        for n, j in enumerate(rows):
            v = d[j]
            if n:
                p = d[j - 1] if forward else d[j + 1]
                v = np.minimum(v, p + CELL)
                v[1:] = np.minimum(v[1:], p[:-1] + s2)
                v[:-1] = np.minimum(v[:-1], p[1:] + s2)
            if forward:                          # from the left
                d[j] = np.minimum.accumulate(v - run) + run
            else:                                # from the right
                d[j] = np.minimum.accumulate((v + run)[::-1])[::-1] - run
    return d.tolist()

def tier_mask(L, k):
    """True where the tier is k or higher."""
    return grid(lambda i, j: L[j][i] >= k)

def remove_small_patches(L):
    """Patches (4-connected, same tier) smaller than MIN_AREA take their neighbours' tier."""
    for _ in range(3):
        changed = False
        for comp in patches(L, lambda a, b: a == b):
            if len(comp) * CELL * CELL >= MIN_AREA:
                continue
            lab = L[comp[0][1]][comp[0][0]]
            nb = Counter(L[y][x] for a, b in comp for x, y in neighbours4(a, b) if L[y][x] != lab)
            if nb:
                new = nb.most_common(1)[0][0]
                for a, b in comp:
                    L[b][a] = new
                changed = True
        if not changed:
            break

def smooth_tiers(L):
    """Remove bits of any tier thinner than MIN_LEDGE (thin fins, slivers, narrow notches):
    on a cliff they become spiky zigzag walls. Per tier: open (shrink, grow) then close."""
    r = MIN_LEDGE / 2
    def grow(mask):
        d = distance_to(mask)
        return grid(lambda i, j: d[j][i] <= r)
    def shrink(mask):
        d = distance_to(grid(lambda i, j: not mask[j][i]))
        return grid(lambda i, j: d[j][i] > r)
    for k in range(1, TIERS + 1):
        m = shrink(grow(grow(shrink(tier_mask(L, k)))))   # open, then close
        for j in range(1, GRID - 1):
            for i in range(1, GRID - 1):
                if m[j][i] and L[j][i] < k: L[j][i] = k
                elif not m[j][i] and L[j][i] >= k: L[j][i] = k - 1

def drop_small_peaks(L):
    """Upper tiers (2 and up) should be solid tops, not scattered towers: pieces smaller than
    (4 x MIN_LEDGE)^2 drop to the tier below. Top tier first."""
    min_cells = (4 * MIN_LEDGE) ** 2 / (CELL * CELL)
    for k in range(TIERS, 1, -1):
        for comp in patches(L, lambda a, b: b >= k):
            if len(comp) < min_cells:
                for a, b in comp:
                    L[b][a] = k - 1

def remove_pinches(L):
    """Two patches of the same tier touching only at a corner (checkerboard) would give a
    pinched, non-manifold wall. Connect them by filling one of the other two cells."""
    for _ in range(20):
        changed = False
        for j in range(GRID - 1):
            for i in range(GRID - 1):
                a, b, c, d = L[j][i], L[j][i + 1], L[j + 1][i], L[j + 1][i + 1]
                if a == d and b != a and c != a:
                    L[j][i + 1] = a; changed = True
                elif b == c and a != b and d != b:
                    L[j][i] = b; changed = True
        if not changed:
            break

def add_steps(L):
    """Small blocks against the middle of walls (away from corners and other tiers), on the
    wall's lower side, top between the wall's foot and top. Each gets its own label, with its
    height appended to H (so bridges never join them)."""
    srng = random.Random(SEED * 13 + 1)
    walls = [(i, j, L[j][i], L[y][x], x - i, y - j) for j in range(GRID) for i in range(GRID)
             for x, y in neighbours4(i, j) if TIERS >= L[y][x] > L[j][i]]   # main tiers only
    if not walls:
        return
    placed = []
    for _ in range(STEPS):
        for _ in range(50):
            i, j, lo, hi, ni, nj = srng.choice(walls)
            a = srng.uniform(*sorted(STEP_SIZE)) / 2                # along the wall
            b = max(MIN_LEDGE + CELL, a * srng.uniform(0.5, 0.9))   # out from it
            x0, y0 = cell_center(i, j)
            if any(math.hypot(x0 - x, y0 - y) < a + r + MIN_LEDGE for x, y, r in placed):
                continue
            ang = math.atan2(nj, ni) + math.pi / 2                  # along the wall
            reach = a + MIN_LEDGE                                    # only these two tiers nearby
            i0, j0 = cell_at(x0 - reach, y0 - reach); i1, j1 = cell_at(x0 + reach, y0 + reach)
            near = [(ii, jj) for jj in range(j0, j1 + 1) for ii in range(i0, i1 + 1)]
            if any(L[jj][ii] not in (lo, hi) for ii, jj in near):
                continue
            H.append(H[lo] + (H[hi] - H[lo]) * srng.uniform(0.3, 0.7))
            for ii, jj in near:
                x, y = cell_center(ii, jj)
                if L[jj][ii] == lo and superellipse(x - x0, y - y0, a, b, ang) <= 1:
                    L[jj][ii] = len(H) - 1
            placed.append((x0, y0, a))
            break
    print(f"Steps: {len(placed)} of {STEPS} placed.")

def build_labels(f):
    L = grid(lambda i, j: sum(f[j][i] >= k for k in range(1, TIERS + 1)))
    keep_ground(L)
    # merge zones: smooth noise, thresholded so about MERGE_AMOUNT of the map is "merge"
    mz = noise_grid(MERGE_SIZE, 2, Vector((rng.uniform(0, 1000), rng.uniform(0, 1000), 7)))
    flat = sorted(v for row in mz for v in row)
    thr = flat[min(len(flat) - 1, int((1 - MERGE_AMOUNT) * len(flat)))] if MERGE_AMOUNT > 0 else float("inf")
    merge = grid(lambda i, j: mz[j][i] >= thr)
    spacing = MIN_LEDGE + 0.5 * SIMPLIFY   # slack so simplification can straighten walls
    for k in range(1, TIERS):
        d_edge = distance_to(grid(lambda i, j: L[j][i] < k))     # distance to below tier k
        d_up = distance_to(tier_mask(L, k + 1))                  # distance to tier k+1 and up
        for j in range(GRID):
            for i in range(GRID):
                if L[j][i] == k and merge[j][i] and d_up[j][i] + d_edge[j][i] <= MERGE_REACH:
                    L[j][i] = k + 1            # stretch the upper tier out to the wall below
        for j in range(GRID):
            for i in range(GRID):
                if L[j][i] > k and not merge[j][i] and d_edge[j][i] < spacing:
                    L[j][i] = k                # keep a proper ledge
        # a ledge still too narrow (e.g. where it runs out next to a merged stretch)
        # becomes merged wall: ledges are either 0 or at least `spacing` wide
        for _ in range(2):
            d_edge = distance_to(grid(lambda i, j: L[j][i] < k))
            d_up = distance_to(tier_mask(L, k + 1))
            for j in range(GRID):
                for i in range(GRID):
                    if L[j][i] == k and d_up[j][i] < 1e8 and d_edge[j][i] + d_up[j][i] < spacing:
                        L[j][i] = k + 1
        remove_small_patches(L)
    smooth_tiers(L)
    drop_small_peaks(L)
    add_steps(L)
    remove_small_patches(L)
    remove_pinches(L)
    keep_ground(L)
    return L

def keep_ground(L):
    """Ground (no tier) on every cell within EDGE_MARGIN of the map's edge."""
    m = math.ceil(EDGE_MARGIN / CELL)
    for j in range(GRID):
        for i in range(GRID):
            if min(i, j, GRID - 1 - i, GRID - 1 - j) < m:
                L[j][i] = 0

# ---------- step 3a: boundaries between tiers as shared arcs ----------
def node_xy(n):
    return (n[0] * CELL - AREA / 2, n[1] * CELL - AREA / 2)

def trace_arcs(L):
    """Cell-edge boundaries between different tiers, joined into arcs that run between
    junctions (points where 3+ tiers meet). Each arc knows the two tiers it separates."""
    edges = defaultdict(list)   # node -> list of (other node, label pair)
    def link(n0, n1, a, b):
        pair = tuple(sorted((a, b)))
        edges[n0].append((n1, pair)); edges[n1].append((n0, pair))
    for j in range(GRID):
        for i in range(GRID):
            if i + 1 < GRID and L[j][i + 1] != L[j][i]:
                link((i + 1, j), (i + 1, j + 1), L[j][i], L[j][i + 1])
            if j + 1 < GRID and L[j + 1][i] != L[j][i]:
                link((i, j + 1), (i + 1, j + 1), L[j][i], L[j + 1][i])
    def is_junction(n):
        e = edges[n]
        return len(e) != 2 or e[0][1] != e[1][1]
    used = set(); arcs = []
    def walk(start, nxt):
        pts = [start, nxt]; used.add(frozenset((start, nxt)))
        prev, cur = start, nxt
        while not is_junction(cur) and cur != start:
            (o0, _), (o1, _) = edges[cur]
            n = o1 if o0 == prev else o0
            if frozenset((cur, n)) in used:
                break
            used.add(frozenset((cur, n))); pts.append(n); prev, cur = cur, n
        return pts
    # arcs from junctions first, then closed loops without any junction
    for junctions_only in (True, False):
        for n in list(edges):
            if junctions_only and not is_junction(n):
                continue
            for m, pair in edges[n]:
                if frozenset((n, m)) not in used:
                    arcs.append({"pts": walk(n, m), "pair": pair})
    return arcs


# ---------- step 3b: topology-safe simplification ----------
def seg_dist(a, b, c, d):
    """Minimum distance between segments ab and cd (0 if they cross)."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
        return 0.0
    def pd(p, s0, s1):
        vx, vy = s1[0] - s0[0], s1[1] - s0[1]
        L2 = vx * vx + vy * vy
        t = 0 if L2 == 0 else max(0, min(1, ((p[0] - s0[0]) * vx + (p[1] - s0[1]) * vy) / L2))
        return math.hypot(p[0] - s0[0] - t * vx, p[1] - s0[1] - t * vy)
    return min(pd(a, c, d), pd(b, c, d), pd(c, a, b), pd(d, a, b))

def in_triangle(p, a, b, c):
    def s(p1, p2, p3):
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
    if abs(s(a, b, c)) < 1e-9:
        return False        # a flat triangle has no inside (overlaps are caught by the distance test)
    d1, d2, d3 = s(p, a, b), s(p, b, c), s(p, c, a)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))

def simplify_arcs(arcs):
    """Visvalingam simplification of every arc (junction ends stay fixed). A point is only
    removed if the new edge does not cross or touch other arcs, does not swallow other
    points, and does not bring other arcs closer than MIN_LEDGE (unless they already were)."""
    B = max(SIMPLIFY, MIN_LEDGE) * 2
    grid_ = {}                  # spatial hash: cell -> segments (arc, index)
    def cells(p, q):
        x0, x1 = sorted((p[0], q[0])); y0, y1 = sorted((p[1], q[1]))
        for cx in range(int(math.floor((x0 - MIN_LEDGE) / B)), int(math.floor((x1 + MIN_LEDGE) / B)) + 1):
            for cy in range(int(math.floor((y0 - MIN_LEDGE) / B)), int(math.floor((y1 + MIN_LEDGE) / B)) + 1):
                yield (cx, cy)
    for A in arcs:
        n = len(A["pts"])
        A["xy"] = [node_xy(p) for p in A["pts"]]
        A["nx"] = list(range(1, n)) + [None]
        A["pv"] = [None] + list(range(n - 1))
        A["alive"] = [True] * n
        A["count"] = n
        A["loop"] = A["pts"][0] == A["pts"][-1]
    def seg(ai, i):
        A = arcs[ai]; return A["xy"][i], A["xy"][A["nx"][i]], A["pts"][i], A["pts"][A["nx"][i]]
    def index(ai, i, add):
        p, q, _, _ = seg(ai, i)
        for c in cells(p, q):
            if add:
                grid_.setdefault(c, set()).add((ai, i))
            else:
                grid_.get(c, set()).discard((ai, i))
    for ai, A in enumerate(arcs):
        for i in range(len(A["pts"]) - 1):
            index(ai, i, True)
    ends = [{A["pts"][0], A["pts"][-1]} for A in arcs]
    def tri_area(A, i):
        a, b, c = A["xy"][A["pv"][i]], A["xy"][i], A["xy"][A["nx"][i]]
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2
    def can_remove(ai, i):
        A = arcs[ai]; pv, nx = A["pv"][i], A["nx"][i]
        a, b, c = A["xy"][pv], A["xy"][i], A["xy"][nx]
        ka, kc = A["pts"][pv], A["pts"][nx]
        x0, x1 = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
        y0, y1 = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
        far = max(MIN_LEDGE, 0.5 * S)         # beyond this, no test below can say no
        seen = set()
        for cc in cells(a, c):
            for (aj, j) in grid_.get(cc, ()):
                if (aj, j) in seen or (aj == ai and j in (pv, i)):
                    continue                  # already checked, or one of the edges being replaced
                seen.add((aj, j))
                p, q, kp, kq = seg(aj, j)
                if min(p[0], q[0]) - x1 > far or x0 - max(p[0], q[0]) > far or \
                   min(p[1], q[1]) - y1 > far or y0 - max(p[1], q[1]) > far:
                    continue                  # too far from the triangle to matter
                shared = {ka, kc} & {kp, kq}
                if len(shared) == 2:
                    return False              # would lie exactly on another edge
                if in_triangle(p, a, b, c) and kp not in (ka, kc) or \
                   in_triangle(q, a, b, c) and kq not in (ka, kc):
                    return False              # would swallow another point
                if shared:
                    # touching at a shared end: only forbid folding onto it
                    s = next(iter(shared))
                    o1 = c if s == ka else a; o2 = q if s == kp else p
                    s_xy = a if s == ka else c
                    v1 = (o1[0] - s_xy[0], o1[1] - s_xy[1]); v2 = (o2[0] - s_xy[0], o2[1] - s_xy[1])
                    l1, l2 = math.hypot(*v1), math.hypot(*v2)
                    if l1 and l2 and (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2) > math.cos(math.radians(8)):
                        return False
                    continue
                d_new = seg_dist(a, c, p, q)
                if d_new == 0.0:
                    return False
                # arcs meeting at a junction are naturally close near it: keep ledge widths
                # only away from shared junctions
                if aj != ai and any(seg_dist(a, c, node_xy(J), node_xy(J)) < MIN_LEDGE * 1.5 and
                                    seg_dist(p, q, node_xy(J), node_xy(J)) < MIN_LEDGE * 1.5
                                    for J in ends[ai] & ends[aj]):
                    continue
                d_old = min(seg_dist(a, b, p, q), seg_dist(b, c, p, q))
                # may eat a little into a gap (the label map left that slack on purpose)
                if d_new < max(0.5 * S, min(MIN_LEDGE, d_old) - 0.35 * SIMPLIFY):
                    return False
        return True
    def turn(A, i):
        """How many degrees the wall turns at point i."""
        a, b, c = A["xy"][A["pv"][i]], A["xy"][i], A["xy"][A["nx"][i]]
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if not lu or not lv:
            return 0.0
        return math.degrees(math.acos(max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))))
    # two passes, smallest first: Visvalingam (small details), then the limited dissolve
    # (corners turning less than WALL_ANGLE: nearly flat stretches become one wall)
    for key, limit in ((tri_area, 0.5 * SIMPLIFY * SIMPLIFY), (turn, WALL_ANGLE)):
        heap = [(key(A, i), ai, i) for ai, A in enumerate(arcs) for i in range(1, len(A["pts"]) - 1) if A["alive"][i]]
        heapq.heapify(heap)
        while heap:
            ar, ai, i = heapq.heappop(heap)
            A = arcs[ai]
            if not A["alive"][i] or A["count"] <= (5 if A["loop"] else 2):
                continue
            cur = key(A, i)
            if abs(cur - ar) > 1e-9:
                heapq.heappush(heap, (cur, ai, i)); continue
            if cur > limit:
                break
            if not can_remove(ai, i):
                continue
            pv, nx = A["pv"][i], A["nx"][i]
            index(ai, pv, False); index(ai, i, False)
            A["alive"][i] = False; A["count"] -= 1
            A["nx"][pv] = nx; A["pv"][nx] = pv
            index(ai, pv, True)
            for k in (pv, nx):
                if A["pv"][k] is not None and A["nx"][k] is not None:
                    heapq.heappush(heap, (key(A, k), ai, k))
    for A in arcs:
        out, i = [], 0
        while i is not None:
            out.append(A["pts"][i]); i = A["nx"][i]
        A["pts"] = out


# ---------- step 3c: lakes (an Inset of the final outlines) ----------
def edges_of(loops):
    """The segments of closed loops (lists of points)."""
    return [(p, q) for lp in loops for p, q in zip(lp, lp[1:] + lp[:1])]

def inside_mask(px, py, segs):
    """Which points (numpy arrays) lie inside the closed loops made of segs (even-odd)."""
    inside = np.zeros(np.shape(px), bool)
    with np.errstate(divide='ignore', invalid='ignore'):
        for (ax, ay), (bx, by) in segs:
            if ay != by:
                inside ^= ((ay > py) != (by > py)) & (px < ax + (py - ay) * (bx - ax) / (by - ay))
    return inside

def nearest(px, py, segs):
    """Distance from every point (numpy arrays) to the nearest of segs, that seg's index,
    and where along it the nearest point is (0 = its start, 1 = its end)."""
    best, owner, where = np.full(np.shape(px), np.inf), np.zeros(np.shape(px), int), np.zeros(np.shape(px))
    for n, ((ax, ay), (bx, by)) in enumerate(segs):
        dx, dy = bx - ax, by - ay
        t = np.clip(((px - ax) * dx + (py - ay) * dy) / max(dx * dx + dy * dy, 1e-12), 0, 1)
        d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
        closer = d2 < best
        best[closer] = d2[closer]; owner[closer] = n; where[closer] = t[closer]
    return np.sqrt(best), owner, where

def is_simple(pts):
    """True if the closed polygon doesn't cross or touch itself."""
    e = list(zip(pts, pts[1:] + pts[:1])); n = len(e)
    return all(seg_dist(*e[a], *e[b]) > 1e-6
               for a in range(n) for b in range(a + 2, n) if not (a == 0 and b == n - 1))

def boundary_loops(cells):
    """Outline of a set of grid cells as closed loops of (corner, cell) steps, cells on the
    left. Cells that touch only at a corner count as apart."""
    edges = {}
    for i, j in cells:
        c = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        for a, b in zip(c, c[1:] + c[:1]):
            if edges.pop((b, a), None) is None:
                edges[(a, b)] = (i, j)
    out = defaultdict(list)
    for a, b in edges:
        out[a].append(b)
    def succ(a, b):                     # at a corner shared by two pieces: sharpest left turn
        dx, dy = b[0] - a[0], b[1] - a[1]
        return b, max(out[b], key=lambda n: dx * (n[1] - b[1]) - dy * (n[0] - b[0]))
    loops, seen = [], set()
    for e in edges:
        loop = []
        while e not in seen:
            seen.add(e); loop.append((e[0], edges[e])); e = succ(*e)
        if loop:
            loops.append(loop)
    return loops

def smooth_mask(mask, n):
    """Open then close a boolean grid by n cells (as smooth_tiers does for the tiers): parts
    thinner than 2n cells vanish, gaps thinner than that between parts are filled."""
    def grow(m, n):
        for k in range(n):
            g = m.copy()
            g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
            if k % 2:                   # diagonals every other step: roughly round
                g[1:, 1:] |= m[:-1, :-1]; g[:-1, :-1] |= m[1:, 1:]; g[1:, :-1] |= m[:-1, 1:]; g[:-1, 1:] |= m[1:, :-1]
            m = g
        return m
    def shrink(m, n):
        return ~grow(~m, n)
    return shrink(grow(grow(shrink(mask, n), n), n), n)

def simplify_line(P, tol):
    """Douglas-Peucker: the fewest points of polyline P (n x 2) such that no dropped point
    is further than tol from the result."""
    keep, stack = {0, len(P) - 1}, [(0, len(P) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        ab, rest = P[j] - P[i], P[i + 1:j] - P[i]
        L = np.hypot(*ab)
        dd = np.abs(ab[0] * rest[:, 1] - ab[1] * rest[:, 0]) / L if L > 1e-9 else np.hypot(*rest.T)
        k = int(np.argmax(dd))
        if dd[k] > tol:
            keep.add(i + 1 + k); stack += [(i, i + 1 + k), (i + 1 + k, j)]
    return P[sorted(keep)]

def inset(loops, d, core, tol=0.5 * S):
    """Inset of the region inside `loops` (closed polygons in map coordinates, holes
    allowed): a line exactly d inside the outline everywhere, so it follows every edge in
    parallel, turns around corners d away, and may split in pieces where the region is
    narrower than 2 d. Pieces without room for a disk `core` wide are dropped. Low-poly:
    straight wherever it can be, never off by more than tol. Returns the loops of each piece.
    How: sample the distance to the outline on a fine grid; the cells at least d inside give
    the pieces and their outlines; those outlines are moved onto the exact line d inside,
    then simplified."""
    segs = edges_of(loops)
    a, b = np.array([p for p, q in segs], float), np.array([q for p, q in segs], float)
    lo, hi = np.minimum(a, b).min(0), np.maximum(a, b).max(0)
    s = max(1.0 * S, (hi - lo).max() / 300)                         # sample spacing
    px, py = np.meshgrid(np.arange(lo[0], hi[0] + s, s), np.arange(lo[1], hi[1] + s, s))
    dist = nearest(px, py, segs)[0]
    inside = inside_mask(px, py, segs)
    # like the tiers: no part thinner than MIN_LEDGE, no gap thinner than that between parts
    deep = inside & smooth_mask(inside & (dist >= d), round(MIN_LEDGE / 2 / s))

    u = (b - a) / np.maximum(np.hypot(*(b - a).T), 1e-9)[:, None]   # edge directions

    def outline(loop):
        P = np.array([(lo[0] + (i - 0.5) * s, lo[1] + (j - 0.5) * s) for (i, j), cell in loop])
        on = np.abs(nearest(P[:, 0], P[:, 1], segs)[0] - d) < 1.5 * s   # (not where smoothing cut)
        for _ in range(3):              # onto the line exactly d inside
            dd, o, t = nearest(P[:, 0], P[:, 1], segs)
            Q = a[o] + (b[o] - a[o]) * t[:, None]
            P = np.where(on[:, None], Q + (P - Q) * (d / np.maximum(dd, 1e-9))[:, None], P)
        # Blender Inset: each stretch runs parallel to the edge it follows; corners are where
        # neighbouring stretches' lines meet (no rounding around the outline's corners)
        dd, o, t = nearest(P[:, 0], P[:, 1], segs)
        t = np.where(np.abs(dd - d) < 0.05 * S, t, 0)       # only points on the line follow an edge
        n = len(P)
        runs = []                       # [edge followed, its first point, its last point]
        for k in range(n):
            if 0 < t[k] < 1:
                if runs and runs[-1][0] == o[k] and runs[-1][2] == k - 1:
                    runs[-1][2] = k
                else:
                    runs.append([o[k], k, k])
        if len(runs) > 1 and runs[0][0] == runs[-1][0] and runs[-1][2] == n - 1 and runs[0][1] == 0:
            runs[0][1] = runs[-1][1] - n; runs.pop()
        corners = []                    # per corner: the sharp point (or None), and the turn
        for (e1, f1, l1), (e2, f2, l2) in zip(runs[-1:] + runs[:-1], runs):
            p1, p2 = P[l1 % n], P[f2 % n]
            v1 = u[e1] * np.sign(np.dot(u[e1], P[(l1 + 1) % n] - P[(l1 - 1) % n]) or 1)
            v2 = u[e2] * np.sign(np.dot(u[e2], P[(f2 + 1) % n] - P[(f2 - 1) % n]) or 1)
            cr = v1[0] * v2[1] - v1[1] * v2[0]
            M = p1 + v1 * (((p2 - p1)[0] * v2[1] - (p2 - p1)[1] * v2[0]) / cr) if abs(cr) > 1e-3 else None
            ahead = M is not None and np.dot(M - p1, v1) > -0.5 * S and np.dot(p2 - M, v2) > -0.5 * S
            arc = P[[k % n for k in range(l1, f2 + 1 if f2 >= l1 else f2 + n + 1)]]
            corners.append((M if ahead else None, p1, p2, simplify_line(arc, d / 4)))   # a turn: a few straight cuts
        # a sharp corner where the lines meet ahead, unless its two edges would come closer
        # than d to the outline (a spike into another cliff); there, where they don't meet,
        # and where the result crosses itself, keep the turn
        f = np.linspace(0, 1, 12)[:, None]
        probe = np.array([np.vstack([p1 + (m - p1) * f, m + (p2 - m) * f]) if m is not None else np.full((24, 2), np.nan)
                      for m, p1, p2, arc in corners]).reshape(-1, 2)
        sharp = (inside_mask(probe[:, 0], probe[:, 1], segs) & (nearest(probe[:, 0], probe[:, 1], segs)[0] >= d - 0.01 * S)).reshape(-1, 24).all(1)
        for _ in range(10):
            c, src = [], []
            for k, (m, p1, p2, arc) in enumerate(corners):
                for q in ([m] if sharp[k] else arc):
                    if not c or math.dist(q, c[-1]) > 0.05 * S:
                        c.append(tuple(map(float, q))); src.append(k)
            if len(c) > 1 and math.dist(c[0], c[-1]) <= 0.05 * S:
                c.pop(); src.pop()
            e = list(zip(c, c[1:] + c[:1])); ne = len(e)
            bad = {k for x in range(ne) for y in range(x + 2, ne) if not (x == 0 and y == ne - 1)
                   and seg_dist(*e[x], *e[y]) <= 1e-6 for k in (src[x], src[(x + 1) % ne], src[y], src[(y + 1) % ne])}
            if len(c) >= 3 and not bad:
                return chop(c)
            if not any(sharp[k] for k in bad):
                break
            for k in bad:
                sharp[k] = False
        far = int(np.argmax(np.hypot(*(P - P[0]).T)))
        Pc = np.vstack([P, P[:1]])
        print("Inset: a loop fell back to rounded corners (the sharp ones crossed).")
        for tl in (tol, tol / 2, tol / 4):   # simplify; less if that makes it cross itself
            c = [tuple(map(float, p)) for p in
                 list(simplify_line(Pc[:far + 1], tl)) + list(simplify_line(Pc[far:], tl)[1:-1])]
            if len(c) >= 3 and is_simple(c):
                return c
        return None

    def chop(c):
        """No long thin spikes: a pointed corner sharper than 90 degrees is cut straight
        across where it is MIN_LEDGE wide (unless that makes the loop cross itself)."""
        out, n = [], len(c)
        for k in range(n):
            V, A, B = np.array(c[k]), np.array(c[k - 1]), np.array(c[(k + 1) % n])
            la, lb = np.hypot(*(A - V)), np.hypot(*(B - V))
            if la < 1e-6 or lb < 1e-6:
                out.append(c[k]); continue
            da, db = (A - V) / la, (B - V) / lb
            cos = float(np.dot(da, db))
            q = V + (da + db) * 0.05 * S            # just inside the corner: is it the piece's side?
            spike = cos > 0 and inside_mask(q[:1], q[1:], segs)[0] and nearest(q[:1], q[1:], segs)[0][0] >= d - 0.01 * S
            if not spike:
                out.append(c[k]); continue
            x = min(MIN_LEDGE / (2 * math.sqrt((1 - cos) / 2)), 0.45 * la, 0.45 * lb)
            out += [tuple(map(float, V + da * x)), tuple(map(float, V + db * x))]
        return out if is_simple(out) else c

    pieces = []
    for comp in patches(deep.tolist(), lambda a, b: a and b):
        if max(dist[j, i] for i, j in comp) < d + core / 2:
            continue                     # no room for a disk `core` wide
        piece = [outline(loop) for loop in boundary_loops(comp)]
        if all(piece):
            pieces.append((len(comp), piece))
    kept = []                           # biggest first; a piece crossing a kept one is dropped
    for size, piece in sorted(pieces, key=lambda x: -x[0]):
        mine = edges_of(piece)
        if not any(seg_dist(*e, *f) <= 1e-6 for other in kept for f in edges_of(other) for e in mine):
            kept.append(piece)
    return kept

def patch_sides(arcs, L):
    """Tag every arc with the two patches (4-connected, same label) it separates; needs the
    arcs before simplification (their first step is one cell edge). Returns the patches and
    the one along the map border."""
    pid = grid(lambda i, j: -1); comps = []
    for n, comp in enumerate(patches(L, lambda a, b: a == b)):
        for a, b in comp:
            pid[b][a] = n
        comps.append(comp)
    for A in arcs:
        (i0, j0), (i1, j1) = A["pts"][:2]
        i, j = min(i0, i1), min(j0, j1)
        A["sides"] = [pid[b][a] for a, b in (((i, j - 1), (i, j)) if j0 == j1 else ((i - 1, j), (i, j)))]
    return comps, pid[0][0]

def chain(arcs):
    """Join arcs into closed loops of nodes (None if they don't close)."""
    ends = defaultdict(list)
    for A in arcs:
        ends[A["pts"][0]].append(A); ends[A["pts"][-1]].append(A)
    loops, used = [], set()
    for A in arcs:
        if id(A) in used:
            continue
        used.add(id(A)); loop = list(A["pts"])
        while loop[-1] != loop[0]:
            B = next((B for B in ends[loop[-1]] if id(B) not in used), None)
            if B is None:
                return None
            used.add(id(B))
            loop += (B["pts"] if B["pts"][0] == loop[-1] else B["pts"][::-1])[1:]
        loops.append(loop[:-1])
    return loops

def clip_to_square(loop, h):
    """A closed polygon (map coordinates) cut to the square of half-size h around the map's
    centre (Sutherland-Hodgman): the parts outside are replaced by stretches of its edge,
    exactly on it."""
    for axis, side in ((0, -1), (0, 1), (1, -1), (1, 1)):
        inside = lambda p: p[axis] * side <= h
        out = []
        for k, p in enumerate(loop):
            q = loop[k - 1]
            if inside(p) != inside(q):
                t = (side * h - q[axis]) / (p[axis] - q[axis])
                c = [q[0] + t * (p[0] - q[0]), q[1] + t * (p[1] - q[1])]
                c[axis] = side * h
                out.append(tuple(c))
            if inside(p):
                out.append(tuple(p))
        loop = [p for k, p in enumerate(out) if math.dist(p, out[k - 1]) > 1e-6]
        if len(loop) < 3:
            return []
    return loop

def off_border(pts, lo=0, hi=GRID):
    """A closed loop of nodes as arcs: the whole loop (closed), or the open runs between its
    stretches along the edge of the square lo..hi (node coordinates; dropped)."""
    on = lambda a, b: any(a[i] == b[i] and a[i] in (lo, hi) for i in (0, 1))
    n = len(pts)
    edge = [on(pts[k], pts[(k + 1) % n]) for k in range(n)]
    if not any(edge):
        return [pts + pts[:1]]
    if all(edge):                        # all along the edge: no wall at all
        return []
    start = next(k for k in range(n) if edge[k - 1] and not edge[k])
    runs, cur = [], [pts[start]]
    for d in range(n):
        k = (start + d) % n
        if edge[k]:
            if len(cur) > 1:
                runs.append(cur)
            cur = [pts[(k + 1) % n]]
        else:
            cur.append(pts[(k + 1) % n])
    if len(cur) > 1:
        runs.append(cur)
    return runs

def add_lakes(arcs, L, comps, outer):
    """Every summit (a plateau with nothing higher around it) and every patch of ground gets
    a lake if there's room: its shore is an Inset of the cliff outline by the rim, the
    water is LAKE_DEPTH lower, and its islands are an Inset of the shore by the water band
    (back at full height). For the ground the map border counts as cliff. Adds the shores
    and islands as arcs, and marks the water in L (it decides which side is which)."""
    by_patch = defaultdict(list)
    for A in arcs:
        for p in A.pop("sides"):
            by_patch[p].append(A)
    h = AREA / 2
    lakes, islands = [], 0
    for n, comp in enumerate(comps):
        k = L[comp[0][1]][comp[0][0]]
        if not (k == 0 or k <= TIERS and all(H[L[y][x]] <= H[k] for a, b in comp for x, y in neighbours4(a, b))):
            continue
        loops = chain(by_patch[n])
        if loops is None:
            continue
        e = h + GROUND_RIM + 5 * CELL   # the map border is no cliff: the outer ground's shore
        loops = [[node_xy(p) for p in lp] for lp in loops] + ([[(-e, -e), (e, -e), (e, e), (-e, e)]] if n == outer else [])
        #   lands outside the map; clipped to it, its water runs out to the map's edge
        if not loops:
            continue
        rim, water = (GROUND_RIM, GROUND_WATER) if k == 0 else (LAKE_RIM, LAKE_WATER)
        pieces = inset(loops, rim, LAKE_ISLAND)
        if n == outer:
            pieces, basin = outer_water(pieces, k, arcs, L)
            lakes.append((k, basin))
        for shore in pieces:
            isles = [] if n == outer else inset(shore, water, LAKE_ISLAND)   # no straight-edged
            #   islands along the map's edge: the outer ground is water beyond its shore band
            wet = shore + [lp for piece in isles for lp in piece]
            H.append(H[k] - LAKE_DEPTH); basin = len(H) - 1; WATER.add(basin)
            for lp in wet:              # shore walls (not along the map's edge: the sides are there)
                pts = [((x + h) / CELL, (y + h) / CELL) for x, y in lp]
                for run in off_border(pts):
                    arcs.append({"pts": run, "pair": (k, basin)})
            segs = edges_of(wet)        # mark the water (inside the shore, outside the islands)
            i0, j0 = cell_at(min(p[0] for p, q in segs), min(p[1] for p, q in segs))
            i1, j1 = cell_at(max(p[0] for p, q in segs), max(p[1] for p, q in segs))
            cx, cy = np.meshgrid((np.arange(i0, i1 + 1) + 0.5) * CELL - h, (np.arange(j0, j1 + 1) + 0.5) * CELL - h)
            for j, i in zip(*np.nonzero(inside_mask(cx, cy, segs))):
                L[j0 + j][i0 + i] = basin
            lakes.append((k, basin)); islands += len(isles)
    print(f"Lakes: {len(lakes)}, islands: {islands}.")
    return lakes

def outer_water(pieces, k, arcs, L):
    """The outer ground's lake: water all along the map's edge, EDGE_WATER wide at least.
    Its shore pieces are cut to the inner square (EDGE_WATER inside the edge); the pieces
    reaching that square and the strip beyond it are one lake. Where land reaches the inner
    square (rare: tiers stay EDGE_MARGIN away), a straight shore wall runs along it. Adds that
    lake (arcs, water in L); returns the other pieces (ordinary lakes) and its label."""
    h = AREA / 2
    inner = h - EDGE_WATER
    lo, hi = EDGE_WATER / CELL, GRID - EDGE_WATER / CELL       # the inner square, node coordinates
    rest, edge_loops = [], []
    for shore in pieces:
        clipped = [c for c in (clip_to_square(lp, inner) for lp in shore) if len(c) >= 3]
        on_inner = any(abs(abs(x) - inner) < 1e-6 or abs(abs(y) - inner) < 1e-6 for lp in clipped for x, y in lp)
        (edge_loops if on_inner else rest).append(clipped if on_inner else shore)
    H.append(H[k] - LAKE_DEPTH); basin = len(H) - 1; WATER.add(basin)
    segs = edges_of([lp for shore in edge_loops for lp in shore])
    def water_inside(a, b, ax):
        """Is there water just inside the inner square at the middle of a-b (on its side)?"""
        m = [(a[0] + b[0]) / 2 * CELL - h, (a[1] + b[1]) / 2 * CELL - h]
        m[ax] -= 0.1 * CELL * np.sign(m[ax])
        return bool(inside_mask(np.array([[m[0]]]), np.array([[m[1]]]), segs)[0][0])
    cuts = defaultdict(lambda: {lo, hi})         # every shore point on each side of the inner square
    for shore in edge_loops:
        for lp in shore:
            pts = [((x + h) / CELL, (y + h) / CELL) for x, y in lp]
            for run in off_border(pts, lo, hi):
                arcs.append({"pts": run, "pair": (k, basin)})
            for a in pts:
                for ax in (0, 1):
                    if a[ax] in (lo, hi):
                        cuts[(ax, a[ax])].add(a[1 - ax])
    for ax in (0, 1):                            # land just inside the inner square: a wall along it,
        for c in (lo, hi):                       #   one piece between each two shore points
            ts = sorted(cuts[(ax, c)])
            for t0, t1 in zip(ts, ts[1:]):
                ends = [(c, t0), (c, t1)] if ax == 0 else [(t0, c), (t1, c)]
                if not water_inside(*ends, ax):
                    arcs.append({"pts": ends, "pair": (k, basin)})
    cx, cy = np.meshgrid((np.arange(GRID) + 0.5) * CELL - h, (np.arange(GRID) + 0.5) * CELL - h)
    wet = np.maximum(abs(cx), abs(cy)) > inner   # the water: the strip, and inside the clipped shores
    if segs:   # (a clipped shore's stretch along the inner square may hold land inside: even-odd says so)
        wet |= inside_mask(cx, cy, segs)
    for j, i in zip(*np.nonzero(wet)):
        L[j][i] = basin
    return rest, basin


# ---------- step 3d: rivers (from summit lakes down to the ground lakes) ----------
def cut(arcs, P, Q, pair):
    """The arc running through points P and Q (map coordinates): the stretch between them
    becomes its own arc with `pair`, or is removed if pair is None (the shorter stretch, if
    the arc is a closed loop). Returns False if no arc runs through both."""
    h = AREA / 2
    nd = lambda p: ((p[0] + h) / CELL, (p[1] + h) / CELL)
    def put(pts, P):                     # insert P into the polyline it lies on; its index
        for k in range(len(pts) - 1):
            a, b = node_xy(pts[k]), node_xy(pts[k + 1])
            if seg_dist(a, b, P, P) < 1e-6:
                if math.dist(a, P) < 1e-6:
                    return pts, k
                if math.dist(b, P) < 1e-6:
                    return pts, k + 1
                return pts[:k + 1] + [nd(P)] + pts[k + 1:], k + 1
        return pts, None
    for n, A in enumerate(arcs):
        pts, i = put(A["pts"], P)
        if i is None:
            continue
        pts, j = put(pts, Q)
        if j is None:
            continue
        i = [k for k, p in enumerate(pts) if math.dist(node_xy(p), P) < 1e-6][0]
        j = [k for k, p in enumerate(pts) if math.dist(node_xy(p), Q) < 1e-6][0]
        if pts[0] == pts[-1]:            # a loop: start it at P, take the shorter way to Q
            body = pts[:-1]; body = body[i:] + body[:i]; j = (j - i) % len(body)
            ring = body + body[:1]
            one, two = ring[:j + 1], ring[j:]
            length = lambda q: sum(math.dist(node_xy(a), node_xy(b)) for a, b in zip(q, q[1:]))
            mid, rest = (one, [two]) if length(one) <= length(two) else (two[::-1], [one[::-1]])
        else:
            i, j = min(i, j), max(i, j)
            mid, rest = pts[i:j + 1], [pts[:i + 1], pts[j:]]
        arcs[n:n + 1] = [{"pts": q, "pair": A["pair"]} for q in rest if len(q) > 1] + \
                        ([{"pts": mid, "pair": tuple(sorted(pair))}] if pair else [])
        return True
    return False

def add_rivers(arcs, lakes):
    """From every summit lake that can, the shortest river down to a lake on the ground: out
    through a notch in the rim square to one cliff edge (through its middle, at least
    MIN_LEDGE from its corners), then straight on over each level; every further drop is
    crossed the same way, one edge, turning at most 30 degrees. The channel is RIVER_WIDTH
    wide and LAKE_DEPTH deep on each level; the walls are not carved."""
    if RIVER_WIDTH <= 0:
        return
    h, W = AREA / 2, RIVER_WIDTH
    water = {b for k, b in lakes}
    segs = [(np.array(node_xy(p)), np.array(node_xy(q)), A) for A in arcs for p, q in zip(A["pts"], A["pts"][1:])]
    a, b = np.array([s[0] for s in segs]), np.array([s[1] for s in segs])
    seglen = np.hypot(*(b - a).T)
    placed = []                          # segments of the rivers already chosen

    def hit(o, v):                       # first segment the ray o + t v meets: (t, index, where on it)
        e, w = b - a, a - o
        den = v[0] * e[:, 1] - v[1] * e[:, 0]
        with np.errstate(divide='ignore', invalid='ignore'):
            t = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / den
            s = (w[:, 0] * v[1] - w[:, 1] * v[0]) / den
        ok = (np.abs(den) > 1e-12) & (t > 0.01 * S) & (s >= 0) & (s <= 1)
        if not ok.any():
            return None
        i = int(np.argmin(np.where(ok, t, np.inf)))
        return t[i], i, s[i]

    def clear(P1, Q1, P2, Q2, skip):     # no other outline (or river) closer than MIN_LEDGE / 2
        f = np.linspace(0, 1, max(2, int(math.dist(P1, Q1) / S) + 1))[:, None]
        pts = np.vstack([P1 + (Q1 - P1) * f, P2 + (Q2 - P2) * f, (P1 + P2) / 2 + ((Q1 + Q2) / 2 - (P1 + P2) / 2) * f])
        sa, sb = np.delete(a, list(skip), 0), np.delete(b, list(skip), 0)
        if placed:
            sa, sb = np.vstack([sa, [p for p, q in placed]]), np.vstack([sb, [q for p, q in placed]])
        e = sb - sa
        t = np.clip((((pts[:, None] - sa) * e).sum(2)) / np.maximum((e * e).sum(1), 1e-12), 0, 1)
        return np.hypot(*(pts[:, None] - sa - e * t[..., None]).transpose(2, 0, 1)).min() >= MIN_LEDGE / 2

    def stretch(P1, P2, v, cur, entry):
        """Straight on from the mouth P1-P2 along v over level `cur`: ('end' | 'fall', where
        the sides arrive, what's beyond, the segment or arc met), or None."""
        hs = [hit(P1 + (P2 - P1) * f, v) for f in np.linspace(0, 1, 5)]
        if None in hs:
            return None
        A = segs[hs[0][1]][2]
        if any(segs[i][2] is not A for t, i, s in hs) or cur not in A["pair"]:
            return None                  # rays across the width must all meet the same thing
        other = A["pair"][1] if A["pair"][0] == cur else A["pair"][0]
        Q1, Q2 = P1 + v * hs[0][0], P2 + v * hs[-1][0]
        if other in water:               # a lake at this level: the river ends
            if abs(H[other] - (H[cur] - LAKE_DEPTH)) > 1e-6:
                return None
            skip = {entry} | {i for i, s in enumerate(segs) if s[2] is A}
            kind = 'end'
        else:                            # a drop: one edge, away from its corners
            i = hs[0][1]
            if any(j != i for t, j, s in hs) or H[other] >= H[cur] or \
               min(s for t, j, s in hs) * seglen[i] < MIN_LEDGE or max(s for t, j, s in hs) * seglen[i] > seglen[i] - MIN_LEDGE:
                return None
            skip, kind = {entry, i}, 'fall'
        if not clear(P1, Q1, P2, Q2, skip):
            return None
        return kind, Q1, Q2, other, (A if kind == 'end' else hs[0][1])

    prng = random.Random(SEED * 17 + 5)
    def pool(P1, P2, v, cur, entry):
        """A basin at the foot of the fall P1-P2 on level `cur`: the channel goes on a few
        meters, then opens into an irregular 5-7 corner pool about 1.1-1.6 river widths across
        each way. (Q1, Q2, the pool's outline from Q1 round to Q2) if there's room, else None."""
        R = W * prng.uniform(1.1, 1.6)
        Q1, Q2 = P1 + v * 3.0 * S, P2 + v * 3.0 * S
        C = (Q1 + Q2) / 2 + v * R * 0.8
        reach = 3.0 * S + R * 1.8
        hs = [hit(P1 + (P2 - P1) * f, v) for f in np.linspace(0, 1, 5)]
        if any(h_ is not None and h_[0] < reach + MIN_LEDGE for h_ in hs):
            return None
        sa, sb = np.delete(a, [entry], 0), np.delete(b, [entry], 0)
        if placed:
            sa, sb = np.vstack([sa, [p for p, q in placed]]), np.vstack([sb, [q for p, q in placed]])
        e = sb - sa                          # nothing else within the pool (plus half a ledge)
        t = np.clip(((C - sa) * e).sum(1) / np.maximum((e * e).sum(1), 1e-12), 0, 1)
        if np.hypot(*(C - sa - e * t[:, None]).T).min() < R * 1.2 + MIN_LEDGE / 2:
            return None
        a1 = math.atan2(*(Q1 - C)[::-1]); a2 = math.atan2(*(Q2 - C)[::-1])
        span = (a2 - a1) % (2 * math.pi)     # round the far side, from Q1 to Q2
        if span < math.pi:
            span -= 2 * math.pi
        n = prng.randint(4, 6)
        far = []
        for j in range(1, n + 1):           # corners spread round the far side, never past Q2
            ang = a1 + span * (j - 0.5 + prng.uniform(-0.25, 0.25)) / n
            far.append(C + R * prng.uniform(0.85, 1.15) * np.array([math.cos(ang), math.sin(ang)]))
        return Q1, Q2, [Q1] + far + [Q2]

    def sides(ends, bends, j, side):
        """One side of the channel on the level between ends[j] and ends[j + 1] (through the
        bend there, if any)."""
        return [ends[j][side]] + ([bends[j][side]] if j in bends else []) + [ends[j + 1][side]]

    def bend(P1, P2, v, cur, entry):
        """From the mouth P1-P2 on level `cur`: a short straight leg, then a turn of up to
        RIVER_BEND degrees (smallest first) and straight on. (the bend's two corners, the new
        direction, the stretch after it) or None."""
        leg = W * 1.5
        hs = [hit(P1 + (P2 - P1) * f, v) for f in np.linspace(0, 1, 5)]
        if any(h_ is None or h_[0] < leg + MIN_LEDGE for h_ in hs):
            return None
        C = (P1 + P2) / 2 + v * leg
        for deg in (15, -15, 30, -30, 45, -45):
            if abs(deg) > RIVER_BEND:
                continue
            t = math.radians(deg)
            v2 = np.array([v[0] * math.cos(t) - v[1] * math.sin(t), v[0] * math.sin(t) + v[1] * math.cos(t)])
            mid = (v + v2) / np.linalg.norm(v + v2)          # the bend's corners: on the mitre line
            side = np.array([-mid[1], mid[0]])
            side = side if np.dot(side, P2 - P1) > 0 else -side
            B1 = C - side * (W / 2) / math.cos(t / 2); B2 = C + side * (W / 2) / math.cos(t / 2)
            if not clear(P1, B1, P2, B2, {entry}):
                continue
            st = stretch(B1, B2, v2, cur, entry)
            if st is not None:
                return B1, B2, v2, st
        return None

    def search(k, lake, used):
        """The best river from summit lake `lake` (level k) not starting on an edge in `used`:
        the shortest one down to a ground lake, else the one with the most falls ending in a
        basin. None if there's none."""
        best = None
        for i, (p, q, A) in enumerate(segs):
            if i in used or k not in A["pair"] or seglen[i] < W + 2 * MIN_LEDGE:
                continue
            low = A["pair"][1] if A["pair"][0] == k else A["pair"][0]
            if low in water or H[low] >= H[k]:
                continue
            u = (q - p) / seglen[i]; mid = (p + q) / 2
            E1, E2 = mid - u * W / 2, mid + u * W / 2
            for out in (np.array([-u[1], u[0]]), np.array([u[1], -u[0]])):
                back = stretch(E1, E2, -out, k, i)       # back from the edge into the lake
                if back and back[0] == 'end' and back[3] == lake:
                    break
            else:
                continue
            levels, mouths, v, cur, length, end = [k, low], [(E1, E2, i)], out, low, math.dist(E1, back[1]), None
            P1, P2, entry, bends = E1, E2, i, {}
            for _ in range(8):
                st = stretch(P1, P2, v, cur, entry)
                if st is None and len(mouths) > 0:  # no way straight on: one bend on this level
                    bent = bend(P1, P2, v, cur, entry)
                    if bent:
                        B1, B2, v, st = bent
                        bends[len(mouths)] = (B1, B2)
                        length += math.dist(P1, B1); P1, P2 = B1, B2
                if st is None:
                    bas = pool(P1, P2, v, cur, entry) if POOLS else None   # a basin at the fall's foot
                    if bas:
                        end = (bas[0], bas[1], None, bas[2])
                    break
                kind, Q1, Q2, other, met = st
                length += math.dist(P1, Q1)
                if kind == 'end':
                    end = (Q1, Q2, other); break
                e = b[met] - a[met]; n = np.array([-e[1], e[0]]) / seglen[met]
                n = n if np.dot(n, v) > 0 else -n
                if np.dot(n, v) < math.cos(math.radians(30)):
                    break                # would turn more than 30 degrees
                mouths.append((Q1, Q2, met)); levels.append(other)
                P1, P2, v, cur, entry = Q1, Q2, n, other, met
            if end:                      # a ground lake beats a basin, then more falls, then shorter
                score = (end[2] is None, -len(mouths), length)
                if best is None or score < best[0]:
                    best = (score, back, mouths, levels, end, i, bends)
        return best

    rivers, used = [], set()
    for _ in range(RIVERS_PER_LAKE):     # each summit lake: up to RIVERS_PER_LAKE outlets
      for k, lake in lakes:
        if k == 0:
            continue                     # rivers start at summit lakes
        best = search(k, lake, used)
        if best:
            score, back, mouths, levels, end, first, bends = best
            used.add(first)
            rivers.append((k, lake, back, mouths, levels, end, bends))
            ends = [(back[1], back[2])] + [(m[0], m[1]) for m in mouths] + [(end[0], end[1])]
            path = [seg for j in range(len(ends) - 1) for side in (0, 1)
                    for seg in zip(sides(ends, bends, j, side), sides(ends, bends, j, side)[1:])]
            if end[2] is None:           # the pool's outline: keep other rivers away from it too
                path += list(zip(end[3], end[3][1:])) + [(end[3][-1], end[3][0])]
            placed += path
    # carve them: notch through the rim into the lake, a channel on each level, open into
    # the ground lake; where it drops, the wall stays, its top cut down to the water
    for k, lake, back, mouths, levels, end, bends in rivers:
        wet = [lake]
        for lev in (levels[1:] if end[2] is None else levels[1:-1]):   # (a basin: its last level too)
            H.append(H[lev] - LAKE_DEPTH); wet.append(len(H) - 1); WATER.add(len(H) - 1)
        if end[2] is not None:
            wet.append(end[2])
        cut(arcs, back[1], back[2], None)
        ends = [(back[1], back[2])] + [(m[0], m[1]) for m in mouths] + [(end[0], end[1])]
        for j in range(len(ends) - 1):   # the channel on each level, for the water's flow direction
            s0, s1 = sides(ends, bends, j, 0), sides(ends, bends, j, 1)
            RIVER_FLOW.append((wet[j], [tuple(map(float, p)) for p in s0 + s1[::-1]],
                               [tuple((np.array(p) + q) / 2) for p, q in zip(s0, s1)]))
        for j, (M1, M2, seg) in enumerate(mouths):
            cut(arcs, M1, M2, (wet[j], wet[j + 1]))
            v = np.array([M2[1] - M1[1], M1[0] - M2[0]]) / max(math.dist(M1, M2), 1e-9)
            nxt = bends[j + 1] if j + 1 in bends else ends[j + 2]
            ahead = (np.array(nxt[0]) + nxt[1]) / 2 - (M1 + M2) / 2
            FALLS.append((M1, M2, v if np.dot(v, ahead) > 0 else -v, wet[j + 1], wet[j]))
        nd = lambda p: ((p[0] + h) / CELL, (p[1] + h) / CELL)
        if end[2] is None:               # a basin: the pool's outline, a wall down to the water
            arcs.append({"pts": [nd(tuple(p)) for p in end[3]], "pair": tuple(sorted((levels[-1], wet[-1])))})
        else:
            cut(arcs, end[0], end[1], None)
        for j in range(len(ends) - 1):   # the channel's sides on each level
            lev = levels[j]
            for side in (0, 1):
                arcs.append({"pts": [nd(tuple(p)) for p in sides(ends, bends, j, side)], "pair": tuple(sorted((lev, wet[j])))})
    print(f"Rivers: {len(rivers)} ({sum(r[5][2] is None for r in rivers)} ending in a basin, "
          f"{sum(len(r[6]) for r in rivers)} bends), "
          f"{sum(len(r[3]) for r in rivers)} falls.")


# ---------- step 4: mesh ----------
def label_regions(nodes, arc_edges, edge_pair, L):
    """Constrained Delaunay of all arcs; flood-fill triangles into regions bounded by arcs;
    give each region its tier. Returns list of (triangle as node keys, tier)."""
    idx = {n: k for k, n in enumerate(nodes)}
    out_co, out_edges, out_faces, orig_verts, orig_edges, _ = delaunay_2d_cdt(
        [Vector(node_xy(n)) for n in nodes], [(idx[a], idx[b]) for a, b in arc_edges], [], 0, 1e-9)
    vmap = [nodes[o[0]] if o else None for o in orig_verts]
    constraint = {frozenset(e): edge_pair[oe[0]] for e, oe in zip(out_edges, orig_edges) if oe}
    edge_faces = defaultdict(list)
    for fi, f in enumerate(out_faces):
        for k in range(3):
            edge_faces[frozenset((f[k], f[(k + 1) % 3]))].append(fi)
    region = [-1] * len(out_faces); result = []
    for start in range(len(out_faces)):
        if region[start] != -1:
            continue
        comp, stack, pairs, on_hull = [], [start], [], False
        region[start] = start
        while stack:
            fi = stack.pop(); comp.append(fi); f = out_faces[fi]
            for k in range(3):
                e = frozenset((f[k], f[(k + 1) % 3]))
                if e in constraint:
                    pairs.append(constraint[e]); continue
                on_hull |= len(edge_faces[e]) == 1      # reaches the outer border
                for fj in edge_faces[e]:
                    if region[fj] == -1:
                        region[fj] = start; stack.append(fj)
        if on_hull:                      # the map border is always ground
            continue
        # tier: the one shared by all bounding arcs, else the area-weighted majority below
        cand = set(pairs[0]) if pairs else set()
        for p in pairs[1:]:
            cand &= set(p)
        votes = Counter()
        for fi in comp:
            (ax, ay), (bx, by), (qx, qy) = [out_co[v] for v in out_faces[fi]]
            i, j = cell_at((ax + bx + qx) / 3, (ay + by + qy) / 3)
            votes[L[j][i]] += abs((bx - ax) * (qy - ay) - (qx - ax) * (by - ay))
        if len(cand) == 1:
            lab = next(iter(cand))
        else:
            ranked = [l for l, _ in votes.most_common() if not cand or l in cand]
            lab = ranked[0] if ranked else votes.most_common(1)[0][0]
        result += [(tuple(vmap[v] for v in out_faces[fi]), lab) for fi in comp
                   if all(vmap[v] is not None for v in out_faces[fi])]
    return result

def build_mesh(arcs, L):
    """Vertical walls along the arcs, flat tops for every tier (ground included), and the
    map's four sides down to -AREA with a bottom: one closed block."""
    heights = defaultdict(set)      # heights present at every outline point
    arc_edges, edge_pair = [], []
    for A in arcs:
        for p in A["pts"]:
            heights[p] |= {H[A["pair"][0]], H[A["pair"][1]]}
        for a, b in zip(A["pts"], A["pts"][1:]):
            arc_edges.append((a, b)); edge_pair.append(A["pair"])
    # strata: on walls at least STRATA_MIN tall, a band of the wall between two strata lines
    # (one line per ~10 m, times WORLD_SCALE) steps back into the cliff by STRATA_DEPTH; the foot, the top and the
    # arc's ends stay on the outline, so every wall still meets its neighbours exactly
    strng = random.Random(SEED * 7 + 11)
    bands = {}                      # arc index -> [(z from, z to, offset)], offset >0 = sticks out
    for ai, A in enumerate(arcs):
        lo, hi = sorted((H[A["pair"][0]], H[A["pair"][1]]))
        if STRATA_DEPTH <= 0 or hi - lo < STRATA_MIN or len(A["pts"]) < 3:
            continue
        n = max(2, int((hi - lo) // (10 * S)))                       # strata lines
        zs = [lo] + [lo + (hi - lo) * (k + strng.uniform(-0.25, 0.25)) / (n + 1) for k in range(1, n + 1)] + [hi]
        offs = [0.0]
        for k in range(1, n):                                  # the bands between the lines
            offs.append(0.0 if offs[-1] else -STRATA_DEPTH)    # in, flush, in, ... (never out)
        offs.append(0.0)
        if any(offs):
            bands[ai] = list(zip(zs, zs[1:], offs))
            for p in (A["pts"][0], A["pts"][-1]):              # the ends: split there too
                heights[p] |= set(zs[1:-1])
    # the map's edge: split where arcs end on it; each stretch has the tier next to it inside
    # (ground, or the outer lake's floor), and the map's side below it rises to that height
    corners = [(0, 0), (GRID, 0), (GRID, GRID), (0, GRID)]
    ends = {p for A in arcs for p in (A["pts"][0], A["pts"][-1]) if p[0] in (0, GRID) or p[1] in (0, GRID)}
    border, border_pair = [], []
    for c0, c1 in zip(corners, corners[1:] + corners[:1]):
        ax = 0 if c0[1] == c1[1] else 1                         # the coordinate running along it
        on = sorted((p for p in ends if p[1 - ax] == c0[1 - ax] and p not in corners),
                    key=lambda p: p[ax] * (1 if c1[ax] > c0[ax] else -1))
        run = [c0] + on + [c1]
        for p, q in zip(run, run[1:]):
            (px, py), (qx, qy) = node_xy(p), node_xy(q)
            mx, my = (px + qx) / 2, (py + qy) / 2
            i, j = cell_at(mx - 0.5 * CELL * np.sign(mx) * (ax == 1), my - 0.5 * CELL * np.sign(my) * (ax == 0))
            lab = L[j][i]
            border.append((p, q)); border_pair.append((-1, lab))
            heights[p].add(H[lab]); heights[q].add(H[lab])
    verts, faces, vid = [], [], {}
    def V(n, z, d=(0.0, 0.0)):
        if (n, z, d) not in vid:
            x, y = node_xy(n)
            vid[(n, z, d)] = len(verts); verts.append((x + d[0], y + d[1], z))
        return vid[(n, z, d)]
    def shift(A, k, off):
        """2D offset of point k of arc A, `off` towards the lower side (0 at the arc's ends)."""
        P = A["pts"]
        if off == 0 or k in (0, len(P) - 1):
            return (0.0, 0.0)
        (ax, ay), (bx, by), (cx, cy) = node_xy(P[k - 1]), node_xy(P[k]), node_xy(P[k + 1])
        n1, n2 = (-(by - ay), bx - ax), (-(cy - by), cx - bx)
        l1, l2 = math.hypot(*n1), math.hypot(*n2)
        n1, n2 = (n1[0] / l1, n1[1] / l1), (n2[0] / l2, n2[1] / l2)
        m = (n1[0] + n2[0], n1[1] + n2[1]); lm = math.hypot(*m)
        m = (m[0] / lm, m[1] / lm) if lm > 1e-9 else n1
        k_ = off * A["low"] / max(0.5, m[0] * n1[0] + m[1] * n1[1])
        return (round(m[0] * k_, 6), round(m[1] * k_, 6))
    # walls: one vertical face per arc segment, from the lower tier to the higher one,
    # split wherever another tier's height meets that corner (keeps everything watertight)
    for ai, A in enumerate(arcs):
        lo, hi = sorted((H[A["pair"][0]], H[A["pair"][1]]))
        if ai in bands:                 # which side of the arc is the lower tier
            P = A["pts"]; (ax, ay), (bx, by) = node_xy(P[0]), node_xy(P[1])
            l = math.hypot(bx - ax, by - ay)
            i, j = cell_at((ax + bx) / 2 - (by - ay) / l * 1.5 * CELL, (ay + by) / 2 + (bx - ax) / l * 1.5 * CELL)
            A["low"] = 1.0 if H[L[j][i]] == lo else -1.0
        segs = bands.get(ai, [(lo, hi, 0.0)])
        P = A["pts"]
        for k in range(len(P) - 1):
            p, q = P[k], P[k + 1]
            for b, (z0, z1, off) in enumerate(segs):
                dp, dq = shift(A, k, off), shift(A, k + 1, off)
                f = [V(p, z0, dp), V(q, z0, dq)] + [V(q, z, dq) for z in sorted(heights[q]) if z0 < z < z1] + \
                    [V(q, z1, dq), V(p, z1, dp)] + [V(p, z, dp) for z in sorted(heights[p], reverse=True) if z0 < z < z1]
                faces.append(tuple(f))
                if b + 1 < len(segs) and segs[b + 1][2] != off:        # the ledge at the strata line
                    o2 = segs[b + 1][2]
                    ring = [V(p, z1, dp), V(q, z1, dq), V(q, z1, shift(A, k + 1, o2)), V(p, z1, shift(A, k, o2))]
                    ring = [v for i_, v in enumerate(ring) if v not in ring[:i_]]
                    if len(ring) >= 3:
                        faces.append(tuple(ring))
    # flat tops of every tier, the ground too; the map border closes them (-1 = outside)
    tops = label_regions(list(heights), arc_edges + border, edge_pair + border_pair, L)
    for tri, lab in tops:
        faces.append(tuple(V(n, H[lab]) for n in tri))
    # the map's sides down to -AREA (each stretch up to its tier, split at every height met
    # at its ends: watertight with the walls ending there), and the bottom
    for (p, q), (_, lab) in zip(border, border_pair):
        top = H[lab]
        faces.append(tuple([V(p, -AREA), V(q, -AREA)] + [V(q, z) for z in sorted(heights[q]) if -AREA < z < top] +
                           [V(q, top), V(p, top)] + [V(p, z) for z in sorted(heights[p], reverse=True) if -AREA < z < top]))
    faces.append(tuple(V(p, -AREA) for p, q in reversed(border)))
    return make_object("Mesas", verts, faces), tops


# ---------- step 5: bridges ----------
def find_bridges(L, height, brng):
    """Spots for stone arch bridges between two plateau tops of the same height, across a
    gap. Returns (w, h, s0, span, depth, a, u, n): width, deck height, where the gap starts
    and how long it is along the line from a in direction u (n: sideways), arch depth."""
    EXT, CROWN, ARCH, CLEAR, TESTS = 3.0 * S, 1.5 * S, 0.35, 2.0 * S, 3000
    STEP = 0.5 * S                   # sampling along a bridge's line
    # edge cells of every plateau top (every other one is enough)
    edge_cells = []
    for c, comp in enumerate(patches(L, lambda a, b: a > 0 and a == b)):
        k = L[comp[0][1]][comp[0][0]]
        for a, b in comp:
            if (a + b) % 2 == 0 and any(L[y][x] < k for x, y in neighbours4(a, b)):
                edge_cells.append((c, k, cell_center(a, b)))
    smin, smax = sorted(BRIDGE_SPAN)
    by_tier = defaultdict(list)
    for e in edge_cells:
        by_tier[e[1]].append(e)
    pairs = [(p[2], q[2], H[k]) for k, cells in by_tier.items() for x, p in enumerate(cells) for q in cells[x + 1:]
             if p[0] != q[0] and smin <= math.dist(p[2], q[2]) <= smax + 2 * SIMPLIFY]
    brng.shuffle(pairs)

    def gap(a, u, length, h):
        """Along a line from a (direction u): where the top at height h ends and starts again.
        Returns (s_start, s_end, heights in between) of the one gap, or None."""
        n = int(length / STEP) + 1
        hs = [height(a[0] + u[0] * i * STEP, a[1] + u[1] * i * STEP) for i in range(n)]
        low = [z < h - 0.01 for z in hs]
        if low[0] or low[-1] or not any(low):
            return None
        i0 = low.index(True); i1 = n - 1 - low[::-1].index(True)
        if not all(low[i0:i1 + 1]):
            return None             # more than one gap (or a plateau in between)
        def edge(s_top, s_low):     # exact cliff edge between a top sample and a low one
            for _ in range(12):
                m = (s_top + s_low) / 2
                if height(a[0] + u[0] * m, a[1] + u[1] * m) < h - 0.01:
                    s_low = m
                else:
                    s_top = m
            return (s_top + s_low) / 2
        return edge((i0 - 1) * STEP, i0 * STEP), edge((i1 + 1) * STEP, i1 * STEP), hs[i0:i1 + 1]

    found = []
    for a, b, h in pairs[:TESTS]:
        if len(found) >= BRIDGES:
            break
        d = math.dist(a, b); u = ((b[0] - a[0]) / d, (b[1] - a[1]) / d); n = (-u[1], u[0])
        at = lambda s, off: (a[0] + u[0] * s + n[0] * off, a[1] + u[1] * s + n[1] * off)
        w = brng.uniform(*sorted(BRIDGE_WIDTH))
        lines = []                  # the gap along the middle and both sides of the bridge
        for off in (0.0, -w / 2, w / 2):
            g = gap(at(-EXT * 2, off), u, d + EXT * 4, h)
            if g is None:
                break
            lines.append((g[0] - EXT * 2, g[1] - EXT * 2, g[2]))
        if len(lines) < 3:
            continue
        c0, c1 = lines[0][0], lines[0][1]
        if any(abs(l[0] - c0) > max(1.5 * S, w / 2) or abs(l[1] - c1) > max(1.5 * S, w / 2) for l in lines):
            continue                # the cliffs are too slanted to the bridge
        # the arch springs from the furthest-back cliff edge on each side (feet in the rock)
        s0, s1 = min(l[0] for l in lines), max(l[1] for l in lines)
        span = s1 - s0
        if not smin <= span <= smax:
            continue
        # the deck's ends must rest on the tops for EXT meters
        if any(abs(height(*at(s, off)) - h) > 0.01
               for s in (s0 - EXT, s0 - EXT / 2, s1 + EXT / 2, s1 + EXT) for off in (0.0, -w / 2, w / 2)):
            continue
        depth = max(CROWN + 1.0 * S, min(ARCH * span, h - 2.0 * S))
        # room under the arch (for walking under it too)
        lo_s, hi_s = max(l[0] for l in lines) + STEP, min(l[1] for l in lines) - STEP
        if any(lo_s <= l[0] + STEP / 2 + i * STEP <= hi_s and z > arch_under(l[0] + STEP / 2 + i * STEP, s0, span, h, depth, CROWN) - CLEAR
               for l in lines for i, z in enumerate(l[2])):
            continue
        p0, p1 = at(s0 - EXT, 0), at(s1 + EXT, 0)
        if any(seg_dist(p0, p1, q0, q1) < (w + ww) / 2 + 4.0 * S for q0, q1, ww, _ in found):
            continue                # keep bridges apart
        found.append((p0, p1, w, (w, h, s0, span, depth, a, u, n)))
    return [f[3] for f in found]

def arch_under(s, s0, span, h, depth, crown=1.5 * S):
    """Height of a bridge's underside at s: an arch between the cliffs at s0 and s0 + span."""
    x = min(1.0, max(-1.0, 2 * (s - s0) / span - 1))
    return h - depth + (depth - crown) * math.sqrt(1 - x * x)

def add_bridges(height, L):
    """Stone arch bridges, one closed object: a flat deck level with the tops (its ends lie
    3 m onto them), an arched underside, and a narrower waist at a random ring."""
    if BRIDGES <= 0:
        return None
    brng = random.Random(SEED * 104729 + 7)
    EXT, NSEG = 3.0 * S, 8
    bridges = find_bridges(L, height, brng)
    if not bridges:
        return None
    verts, faces = [], []
    for w, h, s0, span, depth, a, u, n in bridges:
        # side profile (s along the bridge, z): deck on top, arch below, plus one ring
        # somewhere along the span where the bridge is pinched narrower
        sp = s0 + span * brng.uniform(0.3, 0.7)
        w_mid = min(w, max(1.5 * S, w * brng.uniform(0.5, 0.7)))
        lo_s, hi_s = s0 - EXT, s0 + span + EXT
        arch = [s0 + span / 2 * (1 + math.cos(math.pi * i / NSEG)) for i in range(NSEG + 1)]   # right to left
        arch = sorted([q for q in arch if abs(q - sp) > 0.3 * S] + [sp], reverse=True)
        prof = [(lo_s, h), (sp, h), (hi_s, h), (hi_s, h - depth)] + \
               [(q, arch_under(q, s0, span, h, depth)) for q in arch] + [(lo_s, h - depth)]
        m = len(prof); ia = 4 + arch.index(sp)
        def width(s):               # full at the deck ends, narrowest at the ring
            t = (s - lo_s) / (sp - lo_s) if s <= sp else (hi_s - s) / (hi_s - sp)
            return w_mid + (w - w_mid) * (1 - max(0.0, min(1.0, t)))
        base = len(verts)
        for side in (-1, 1):
            for s, z in prof:
                hw = side * width(s) / 2
                verts.append((a[0] + u[0] * s + n[0] * hw, a[1] + u[1] * s + n[1] * hw, z))
        # each side is two flat faces split at the ring; quads all round between the sides
        for part in (list(range(1, ia + 1)), list(range(ia, m)) + [0, 1]):
            faces.append(tuple(base + i for i in part))
            faces.append(tuple(base + m + i for i in reversed(part)))
        faces += [(base + i, base + m + i, base + m + (i + 1) % m, base + (i + 1) % m) for i in range(m)]
    obj = make_object("Bridges", verts, faces, merge=True)
    print(f"Bridges: {len(bridges)} bridges, {len(obj.data.polygons)} triangles.")
    return obj


# ---------- step 6: water ----------
def flow_v(prof):
    """s and τ of each point of a waterfall's profile: the distance along the water's way from
    the lip (the last point) over the curl and down, and the time the water takes to get there,
    leaving the lip at FLOW_SPEED[1] and speeding up under GRAVITY (exact on straight segments).
    The first point, under the fall, gets the bottom's."""
    s, tau = [0.0] * len(prof), [0.0] * len(prof)
    top = prof[-1][1]
    speed = lambda z: math.sqrt(FLOW_SPEED[1] ** 2 + 2 * GRAVITY * max(top - z, 0.0))
    for i in range(len(prof) - 2, 0, -1):
        ds = math.dist(prof[i], prof[i + 1]); dz = prof[i + 1][1] - prof[i][1]
        v0, v1 = speed(prof[i + 1][1]), speed(prof[i][1])
        s[i] = s[i + 1] + ds
        tau[i] = tau[i + 1] + (ds * (v1 - v0) / (GRAVITY * dz) if abs(dz) > 1e-6 else ds / v0)
    s[0], tau[0] = s[1], tau[1]
    return s, tau


def approach_tau(s):
    """τ upstream of the lip (s <= 0, negative): the speed grows linearly in s from FLOW_SPEED[0]
    APPROACH meters up to FLOW_SPEED[1] at the lip."""
    a, b = FLOW_SPEED[1], (FLOW_SPEED[1] - FLOW_SPEED[0]) / APPROACH
    s = max(s, -APPROACH)
    return -math.log(a / (a + b * s)) / b if b else s / a


def cut_approaches(obj, deep):
    """Upstream of each lip, the water above is cut into rows across the fall (APPROACH_ROWS) and
    along its sides, so the approach strip has its own vertices welded into the surface.
    Vertices keep their indices (new ones are added)."""
    bm = bmesh.new(); bm.from_mesh(obj.data)
    for M1, M2, v, lo, hi in FALLS:
        zs = H[hi] + deep
        along = (M2 - M1) / np.linalg.norm(M2 - M1); length = float(np.linalg.norm(M2 - M1))
        def surface():                      # up-facing faces of the water just above the lip
            out = []
            for f in bm.faces:              # (its bounds across and along the fall overlap the strip's)
                if f.normal.z > 0.9 and all(abs(w.co.z - zs) < 1e-4 for w in f.verts):
                    a = [float(np.dot(np.array(w.co[:2]) - M1, along)) for w in f.verts]
                    d = [float(np.dot(np.array(w.co[:2]) - M1, v)) for w in f.verts]
                    if max(a) > 1e-3 and min(a) < length - 1e-3 and max(d) > -APPROACH + 1e-3 and min(d) < -1e-3:
                        out.append(f)
            return out
        cuts = [(M1, along), (M2, along)] + [(M1 + v * r, v) for r in APPROACH_ROWS]
        for point, normal in cuts:
            fs = surface()
            geom = list(fs) + list({e for f in fs for e in f.edges}) + list({w for f in fs for w in f.verts})
            bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6, plane_co=(float(point[0]), float(point[1]), zs),
                                   plane_no=(float(normal[0]), float(normal[1]), 0.0))
    bm.to_mesh(obj.data); bm.free(); obj.data.update()


def approach_face(f, M1, along, length, v):
    """True if face f's centre lies in the approach strip of the fall at M1 (along, length, v)."""
    c = np.array(f.calc_center_median()[:2]) - M1
    return 0 < np.dot(c, along) < length and -APPROACH < np.dot(c, v) < 0


def plunge_pools(obj, deep):
    """Where a waterfall lands, the water below is open to it: its surface is cut away exactly
    under the fall (the rectangle from the mouth out to the fall's front, `deep` wide) so the fall
    runs into the lake. Around that hole the surface is cut out to POOL meters (beside and in front
    of the fall): the plunge pool, whose faces pool_face() finds. Vertices keep their indices
    (new ones are added, only faces are removed)."""
    bm = bmesh.new(); bm.from_mesh(obj.data)
    for M1, M2, v, lo, hi in FALLS:
        zs = H[lo] + deep
        along = (M2 - M1) / np.linalg.norm(M2 - M1); length = float(np.linalg.norm(M2 - M1))
        def local(co):
            d = np.array(co[:2]) - M1
            return float(np.dot(d, along)), float(np.dot(d, v))
        def surface():                      # up-facing faces of the water at the fall's foot
            out = []                        # (their bounds overlap the pool's)
            for f in bm.faces:
                if f.normal.z > 0.9 and all(abs(w.co.z - zs) < 1e-4 for w in f.verts):
                    a, d = zip(*(local(w.co) for w in f.verts))
                    if max(a) > -POOL - 1e-3 and min(a) < length + POOL + 1e-3 and max(d) > -1e-3 and min(d) < deep + POOL + 1e-3:
                        out.append(f)
            return out
        cuts = ((M1, along), (M2, along), (M1 + v * deep, v), (M1, v),
                (M1 - along * POOL, along), (M2 + along * POOL, along), (M1 + v * (deep + POOL), v))
        for point, normal in cuts:
            fs = surface()
            geom = list(fs) + list({e for f in fs for e in f.edges}) + list({w for f in fs for w in f.verts})
            bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6, plane_co=(float(point[0]), float(point[1]), zs),
                                   plane_no=(float(normal[0]), float(normal[1]), 0.0))
        inside = []
        for f in surface():
            c = f.calc_center_median(); a, d = local(c)
            if 0 < a < length and 0 < d < deep:
                inside.append(f)
        bmesh.ops.delete(bm, geom=inside, context='FACES_ONLY')
    bm.to_mesh(obj.data); bm.free(); obj.data.update()


def pool_face(c, z, deep):
    """The fall whose plunge pool holds the up-facing face with centre c (xy) at height z:
    (M1, along, length, v), or None."""
    for M1, M2, v, lo, hi in FALLS:
        if abs(z - (H[lo] + deep)) > 1e-4:
            continue
        along = (M2 - M1) / np.linalg.norm(M2 - M1); length = float(np.linalg.norm(M2 - M1))
        a, d = float(np.dot(c - M1, along)), float(np.dot(c - M1, v))
        if -POOL < a < length + POOL and 0 < d < deep + POOL:
            return M1, along, length, v
    return None


def round_falls(obj, round_n):
    """Custom normals: the waterfalls' curved faces (front, curl) get the smooth normal of the
    profile at each vertex, so the bend shades as round; everything else keeps its flat face normal,
    so the rest of the water looks the same."""
    me = obj.data
    if hasattr(me, "use_auto_smooth"):          # Blender < 4.1 needs this for custom normals
        me.use_auto_smooth = True
    normals = [None] * len(me.loops)
    for poly in me.polygons:
        curved = all(vi in round_n for vi in poly.vertices) and \
                 abs(poly.normal.dot(Vector((*round_n[poly.vertices[0]][1], 0.0)))) < 0.1   # (not the end caps)
        for li, vi in zip(poly.loop_indices, poly.vertices):
            normals[li] = round_n[vi][0] if curved else poly.normal
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.normals_split_custom_set(normals)
    me.update()

def water_distances(by, walls):
    """The water's distance map, one texel per DIST_TEXEL meters over the whole tile (rows along +y),
    two distances in meters packed as 16 bits each over DIST_RANGE (R low half, G high half):
    R: to the shore of the water body the texel lies in (its walls only: not the map's edge, the
       waterfalls' mouths or their feet); outside the water, minus the distance to the nearest
       shore, so the distance stays linear across it.
    G: to the nearest waterfall lip of the body the texel lies in (DIST_RANGE[1] if none).
    Returns (the packed texels, uint32, row by row, texels per side)."""
    n = int(round(AREA / DIST_TEXEL))
    c = (np.arange(n) + 0.5) * DIST_TEXEL - AREA / 2
    X, Y = np.meshgrid(c, c)                    # [row j (y), column i (x)]
    body = np.full((n, n), -1, int)
    for lab, tris in by.items():                # which body each texel lies in
        for tri in tris:
            P = np.array([node_xy(p) for p in tri])
            i0, j0 = np.clip(np.floor((P.min(0) + AREA / 2) / DIST_TEXEL).astype(int), 0, n - 1)
            i1, j1 = np.clip(np.ceil((P.max(0) + AREA / 2) / DIST_TEXEL).astype(int), 0, n - 1)
            x, y = X[j0:j1 + 1, i0:i1 + 1], Y[j0:j1 + 1, i0:i1 + 1]
            ins = np.ones(x.shape, bool)
            for k in range(3):                  # counter-clockwise: left of every edge
                (ax, ay), (bx, by_) = P[k], P[(k + 1) % 3]
                ins &= (bx - ax) * (y - ay) - (by_ - ay) * (x - ax) >= 0
            body[j0:j1 + 1, i0:i1 + 1][ins] = lab
    lips = defaultdict(list)
    for M1, M2, v, lo, hi in FALLS:
        lips[hi].append((tuple(M1), tuple(M2)))
    lo_d, hi_d = DIST_RANGE
    def arr(segs):                              # segments as an (n, 2, 2) array, with their bounds
        sg = np.array(segs, float).reshape(-1, 2, 2)
        return sg, sg.min(1), sg.max(1)
    every = arr([s for ws in walls.values() for s in ws])
    walls = defaultdict(lambda: arr([]), {lab: arr(ws) for lab, ws in walls.items()})
    lips = defaultdict(lambda: arr([]), {lab: arr(ls) for lab, ls in lips.items()})
    def dist(px, py, sg):                       # distance from the points to the nearest of segs
        if not len(sg):
            return np.full(px.shape, np.inf)
        A, E = sg[:, 0], sg[:, 1] - sg[:, 0]
        P = np.stack([px, py], -1)[:, None]
        t = np.clip(((P - A) * E).sum(-1) / np.maximum((E * E).sum(-1), 1e-12), 0, 1)
        return np.linalg.norm(P - A - E * t[..., None], axis=-1).min(1)
    def near(segs, x0, y0, x1, y1, reach):      # the segments within reach of a box
        sg, lo, hi = segs
        return sg[(lo[:, 0] < x1 + reach) & (hi[:, 0] > x0 - reach) & (lo[:, 1] < y1 + reach) & (hi[:, 1] > y0 - reach)]
    R, G = np.full((n, n), hi_d), np.full((n, n), hi_d)
    B = 50                                       # blocks of B x B texels
    for j in range(0, n, B):
        for i in range(0, n, B):
            bx, by_, bb = X[j:j + B, i:i + B].ravel(), Y[j:j + B, i:i + B].ravel(), body[j:j + B, i:i + B].ravel()
            box = (bx.min(), by_.min(), bx.max(), by_.max())
            r, g = np.full(bx.shape, hi_d), np.full(bx.shape, hi_d)
            out = bb < 0
            if out.any():                        # outside the water: minus the nearest shore
                r[out] = -np.minimum(dist(bx[out], by_[out], near(every, *box, -lo_d)), -lo_d)
            for lab in set(bb[~out].tolist()):
                m = bb == lab
                r[m] = dist(bx[m], by_[m], near(walls[lab], *box, hi_d))
                g[m] = dist(bx[m], by_[m], near(lips[lab], *box, hi_d))
            R[j:j + B, i:i + B] = r.reshape(R[j:j + B, i:i + B].shape)
            G[j:j + B, i:i + B] = g.reshape(G[j:j + B, i:i + B].shape)
    enc = lambda d: np.round(np.clip((d - lo_d) / (hi_d - lo_d), 0, 1) * 65535).astype(np.uint32)
    return (enc(R) | enc(G) << 16).ravel(), n


def add_water(tops):
    """The water, one closed object "Water": every lake and river channel filled to WATER_LEVEL
    of its depth, exactly: bottom on the floor, sides on the walls, islands left out (no side
    face along the map's edge: where tiles meet, the water runs on instead of ending in a wall).
    Each waterfall is a slab as thick as the water, lying on the cliff face across the whole notch:
    it curls over the lip in 6 vertices and plunges straight down to the surface of the water
    below. The lake's wall at the notch is left open, so the lake runs straight into the fall.
    Waterfall attributes, on the falls and their approach strips only (APPROACH meters of the water
    above, cut into rows): UV0 "Fall" = (u meters across, s signed meters along the water's way,
    0 at the lip, growing downstream), UV1 "FallTime" = (τ seconds from the lip, negative upstream;
    1 on fall geometry, 0 on every other face).
    Plunge pools (POOL meters around each fall's foot): UV0 "Fall" = (u meters along the foot,
    meters out from the fall's front), UV1 "FallTime" = (the fall's width, 2).
    UV2 "Flow": the river channels' flow direction (unit xy), 0 on lakes.
    Mesh property "water_distances": the distance map (water_distances()), its size, the map's
    size and DIST_RANGE in "water_distances_info"."""
    deep = WATER_LEVEL * LAKE_DEPTH
    verts, faces, flow, ends = [], [], {}, []
    round_n = {}                         # fall vertex -> (smooth normal, direction along the lip)
    def V(x, y, z):
        verts.append((float(x), float(y), float(z))); return len(verts) - 1
    by, walls = defaultdict(list), defaultdict(list)
    for tri, lab in tops:
        if lab in WATER:
            P = [node_xy(n) for n in tri]
            if (P[1][0] - P[0][0]) * (P[2][1] - P[0][1]) - (P[2][0] - P[0][0]) * (P[1][1] - P[0][1]) < 0:
                tri = tri[::-1]          # counter-clockwise
            by[lab].append(tri)
    def at_mouth(lab, a, b, feet=False):
        """True if the rim edge a-b of lake `lab` lies along the mouth of a waterfall it feeds
        (feet: or at the foot of one falling into it)."""
        for M1, M2, v, lo, hi in FALLS:
            if hi != lab and not (feet and lo == lab):
                continue
            e = M2 - M1; el = float(np.dot(e, e))
            def on(p):
                p = np.array(p); t = float(np.dot(p - M1, e)) / el
                return -1e-6 <= t <= 1 + 1e-6 and np.linalg.norm(M1 + e * t - p) < 1e-3
            if on(node_xy(a)) and on(node_xy(b)):
                return True
        return False
    for lab, tris in by.items():
        count = Counter(frozenset(ed) for t in tris for ed in zip(t, t[1:] + t[:1]))
        rim = [(a, b) for t in tris for a, b in zip(t, t[1:] + t[:1]) if count[frozenset((a, b))] == 1]
        top, bot = {}, {}
        for n in {n for t in tris for n in t}:
            top[n], bot[n] = V(*node_xy(n), H[lab] + deep), V(*node_xy(n), H[lab])
        for t in tris:
            faces.append(tuple(top[n] for n in t)); faces.append(tuple(bot[n] for n in t[::-1]))
        for a, b in rim:
            if any(abs(abs(node_xy(a)[ax]) - AREA / 2) < 1e-6 and abs(abs(node_xy(b)[ax]) - AREA / 2) < 1e-6
                   and node_xy(a)[ax] * node_xy(b)[ax] > 0 for ax in (0, 1)):
                continue                 # on the map's edge: left open, so tiled maps' water joins
            if at_mouth(lab, a, b):
                continue                 # the lake opens into the waterfall here
            faces.append((bot[a], bot[b], top[b], top[a]))
            if not at_mouth(lab, a, b, feet=True):
                walls[lab].append((node_xy(a), node_xy(b)))   # a shore (not under a fall)
    for M1, M2, v, lo, hi in FALLS:          # waterfalls: the profile across the lip, swept along it
        lip = H[hi]                      # the notch floor, at the wall's new top
        prof = [(0.0, H[lo] + deep), (deep, H[lo] + deep)] + \
               [(deep * math.cos(a), lip + deep * math.sin(a)) for a in np.linspace(0, math.pi / 2, 6)]
        prof[-1] = (0.0, lip + deep)                     # on the cliff face, level with the water above
        down, tau = flow_v(prof)
        prof.append((0.0, lip)); down.append(down[-1]); tau.append(tau[-1])   # the lake's depth at the cliff: left open below
        ring = [[V(*(M + v * s), z) for s, z in prof] for M in (M1, M2)]
        m = len(prof)
        # normals of the curl: the front and the curl's vertices (1..7) point away from the arc's
        # centre (0, lip), so the bend shades as a quarter cylinder and meets the front and the lake flat
        along = (M2 - M1) / np.linalg.norm(M2 - M1)
        for r in ring:
            for i in range(1, m - 1):
                ns, nz = (1.0, 0.0) if i == 1 else (prof[i][0] / deep, (prof[i][1] - lip) / deep)
                round_n[r[i]] = (Vector((v[0] * ns, v[1] * ns, nz)), along)
        for u, r in zip((0.0, float(np.linalg.norm(M2 - M1))), ring):
            for i, vi in enumerate(r):
                flow[vi] = (u, down[i], tau[i], len(ends))
        faces.append(tuple(ring[0][::-1])); faces.append(tuple(ring[1]))
        ends.append((M1, M2, v))
        faces += [(ring[0][i], ring[0][(i + 1) % m], ring[1][(i + 1) % m], ring[1][i]) for i in range(m)
                  if i not in (0, m - 2)]                # (not the face across the lake's mouth, nor the underside)
    if not faces:
        return None
    obj = make_object("Water", verts, faces)
    plunge_pools(obj, deep)
    cut_approaches(obj, deep)
    round_falls(obj, round_n)
    me = obj.data
    while me.uv_layers:
        me.uv_layers.remove(me.uv_layers[0])
    uv0 = me.uv_layers.new(name="Fall"); uv1 = me.uv_layers.new(name="FallTime"); uv2 = me.uv_layers.new(name="Flow")
    for l in me.loops:                   # lakes: no attributes, flag 0, no flow
        uv0.data[l.index].uv = uv1.data[l.index].uv = uv2.data[l.index].uv = (0.0, 0.0)
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    for poly in me.polygons:
        co = [np.array(me.vertices[vi].co[:2]) for vi in poly.vertices]
        if all(vi in flow for vi in poly.vertices):          # the fall's slab
            M1, M2, v = ends[flow[poly.vertices[0]][3]]
            along = (M2 - M1) / np.linalg.norm(M2 - M1)
            # The fall's sides (the end caps, in a plane across the fall) would have one u for the whole
            # face: smeared. There u is the distance out from the wall, so they keep the front's texel density.
            cap = any(all(abs(np.dot(c - M, along)) < 1e-4 for c in co) for M in (M1, M2))
            for li, vi, c in zip(poly.loop_indices, poly.vertices, co):
                u, s, t, _ = flow[vi]
                uv0.data[li].uv = (float(np.dot(c - M1, v)) if cap else u, s)
                uv1.data[li].uv = (t, 1.0)
            continue
        if poly.normal.z < 0.9:
            continue
        z = me.vertices[poly.vertices[0]].co.z
        for M1, M2, v, lo, hi in FALLS:                     # an approach strip
            along = (M2 - M1) / np.linalg.norm(M2 - M1)
            if abs(z - (H[hi] + deep)) < 1e-4 and \
                    approach_face(bm.faces[poly.index], M1, along, float(np.linalg.norm(M2 - M1)), v):
                for li, c in zip(poly.loop_indices, co):
                    s = float(np.dot(c - M1, v))
                    uv0.data[li].uv = (float(np.dot(c - M1, along)), s)
                    uv1.data[li].uv = (approach_tau(s), 1.0)
                break
        else:
            pool = pool_face(np.array(poly.center[:2]), z, deep)
            if pool:                                        # a plunge pool
                M1, along, length, v = pool
                for li, c in zip(poly.loop_indices, co):
                    uv0.data[li].uv = (float(np.dot(c - M1, along)), float(np.dot(c - M1, v)) - deep)
                    uv1.data[li].uv = (length, 2.0)
        c = np.array(poly.center[:2])                       # a river channel: its flow direction
        for lab, outline, centre in RIVER_FLOW:
            if abs(z - (H[lab] + deep)) < 1e-4 and inside_mask(np.array([c[0]]), np.array([c[1]]), edges_of([outline]))[0]:
                k = min(range(len(centre) - 1), key=lambda k: seg_dist(centre[k], centre[k + 1], c, c))
                d = np.array(centre[k + 1]) - centre[k]; d = d / np.linalg.norm(d)
                for li in poly.loop_indices:
                    uv2.data[li].uv = (float(d[0]), float(d[1]))
                break
    bm.free()
    dist, n = water_distances(by, walls)
    me["water_distances"] = dist.view(np.int32)
    me["water_distances_info"] = [float(n), AREA, DIST_RANGE[0], DIST_RANGE[1]]
    print(f"Water: {len(by)} bodies, {len(FALLS)} waterfalls, {len(obj.data.polygons)} triangles.")
    return obj


def add_stubs(obj, others):
    """STUBS rock clusters at the foot of cliffs, as if fallen: one tall thin pillar against
    the wall, with a few small blocks scattered around it. All mini mesas (4-6 corner outline,
    vertical walls, flat top), on flat dry land (not steps, water, bridges or lake floors).
    Added to the Mesas mesh as separate closed blocks, sunk a little into the land; their faces
    get the face attribute `rock` = 1 (for texturing)."""
    if STUBS <= 0:
        return
    me = obj.data
    def tree(m):
        return BVHTree.FromPolygons([v.co for v in m.vertices], [p.vertices[:] for p in m.polygons])
    land, block = tree(me), [tree(o.data) for o in others if o is not None]
    levels = [0.0] + list(HEIGHTS)
    def top(x, y):
        p = land.ray_cast(Vector((x, y, 1000.0)), Vector((0, 0, -1)))[0]
        return None if p is None else p.z
    def ground(x, y):
        """Height of flat land at (x, y), or None (slope, water, bridge, step, lake floor)."""
        p, n, _, d = land.ray_cast(Vector((x, y, 1000.0)), Vector((0, 0, -1)))
        if p is None or n.z < 0.999 or min(abs(p.z - h) for h in levels) > 0.01:
            return None
        for b in block:
            q = b.ray_cast(Vector((x, y, 1000.0)), Vector((0, 0, -1)))[0]
            if q is not None and q.z > p.z - 1.0 * S:
                return None
        return p.z
    srng = random.Random(SEED * 7919 + 3)
    bm = bmesh.new(); bm.from_mesh(me)
    is_rock = bm.faces.layers.int.get('rock') or bm.faces.layers.int.new('rock')   # 1 on rock faces
    def rock(x, y, z, r, h):
        """One mini mesa: an irregular 4-6 corner outline about r wide around (x, y), h tall."""
        n = srng.randint(4, 6)
        cuts = sorted(srng.uniform(0, 2 * math.pi) for _ in range(n))
        while min((cuts[(k + 1) % n] - cuts[k]) % (2 * math.pi) for k in range(n)) < 0.6:
            cuts = sorted(srng.uniform(0, 2 * math.pi) for _ in range(n))
        ring = [(x + r * srng.uniform(0.7, 1.0) * math.cos(t), y + r * srng.uniform(0.7, 1.0) * math.sin(t)) for t in cuts]
        lo = [bm.verts.new((px, py, z - 0.3 * S)) for px, py in ring]  # sunk 0.3 m (x WORLD_SCALE) into the land
        hi = [bm.verts.new((px, py, z + h)) for px, py in ring]
        faces = [bm.faces.new(lo[::-1]), bm.faces.new(hi)]
        for k in range(n):
            faces.append(bm.faces.new((lo[k], lo[(k + 1) % n], hi[(k + 1) % n], hi[k])))
        for f in faces:
            f[is_rock] = 1
    half, made, rocks = AREA / 2, [], 0
    dirs = [(math.cos(k * math.pi / 6), math.sin(k * math.pi / 6)) for k in range(12)]
    for _ in range(STUBS * 400):
        if len(made) == STUBS:
            break
        x, y = srng.uniform(-half, half), srng.uniform(-half, half)
        if any(math.hypot(x - a, y - b) < STUB_SPACING for a, b in made):
            continue
        z = ground(x, y)
        if z is None:
            continue
        r = srng.uniform(*PILLAR_WIDTH) / 2
        # at the foot of a cliff: a wall (land 3 m+ higher, x WORLD_SCALE) just behind the pillar,
        # and open flat land on the other side for the fallen blocks
        wall = [(dx, dy) for dx, dy in dirs if (t := top(x + dx * (r + S), y + dy * (r + S))) is not None and t > z + 3 * S]
        if not wall:
            continue
        dx, dy = wall[0]
        if any(ground(x - dx * k * S, y - dy * k * S) != z for k in (2, 5, 8)):
            continue
        made.append((x, y))
        ph = srng.uniform(*PILLAR_HEIGHT)
        rock(x, y, z, r, ph); rocks += 1
        here = [(x, y, r, ph)]                         # this cluster's rocks: centre, size, height
        want, tries = srng.randint(*DEBRIS), 0
        while want and tries < 100:                    # small blocks around, mostly away from the wall
            tries += 1
            a = math.atan2(-dy, -dx) + srng.uniform(-1.6, 1.6)
            br = srng.uniform(*DEBRIS_SIZE) / 2
            d = r + br * srng.uniform(0.4, 3.0)       # out from the pillar, by its own size
            bx, by = x + d * math.cos(a), y + d * math.sin(a)
            if all(ground(bx + br * ex, by + br * ey) == z for ex, ey in dirs[::3] + [(0, 0)]):
                bh = srng.uniform(0.6, 1.2) * br * 2
                near = [(ox, oy, orr, oh) for ox, oy, orr, oh in here if math.hypot(bx - ox, by - oy) < br + orr]
                if any(math.hypot(bx - ox, by - oy) < (1 - OVERLAP) * (br + orr) or
                       abs(bh - oh) < 0.3 * max(bh, oh) for ox, oy, orr, oh in near):
                    continue                           # too deep into another rock, or as high
                rock(bx, by, z, br, bh); rocks += 1; want -= 1
                here.append((bx, by, br, bh))
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free(); me.update()
    print(f"Rock clusters: {len(made)} of {STUBS} ({rocks} rocks).")

def mark_lake_floors(obj):
    """Flat faces at the height of a lake or river floor get `rock` = 1: the beds are rock
    like the stubs, not grass."""
    floors = {round(H[b], 3) for b in WATER} - {round(h, 3) for i, h in enumerate(H) if i not in WATER}
    bm = bmesh.new(); bm.from_mesh(obj.data)
    is_rock = bm.faces.layers.int.get('rock') or bm.faces.layers.int.new('rock')
    n = 0
    for f in bm.faces:
        if f.normal.z > 0.999 and round(f.verts[0].co.z, 3) in floors:
            f[is_rock] = 1; n += 1
    bm.to_mesh(obj.data); bm.free(); obj.data.update()
    print(f"Lake floors: {n} rock faces.")

# ---------- step 7: grass cards ----------
def add_grass(obj, bridges):
    """One object "Grass": GRASS_DENSITY upright square cards (GRASS_SIZE) per m2 on the flat ground
    floor (height 0, not `rock`) of `obj` and on the top of the bridge decks. Each card is its own
    quad (4 vertices, UV (0,0) (1,0) (1,1) (0,1)), its bottom edge on the surface, random heading.
    A card is dropped if its footprint could come within half a card plus GRASS_MARGIN of the edge
    of the surface (cliff foot, shore, deck side), of a rock outline, or if it's inside a rock or
    under something lower than the card is tall."""
    if GRASS_DENSITY <= 0:
        return None
    grng = np.random.default_rng(SEED * 3571 + 11)
    reach = GRASS_SIZE / 2 + GRASS_MARGIN + 0.05                 # (+ half the spacing of the outline samples)
    UP = Vector((0, 0, 1))

    def mesh_arrays(me):
        me.calc_loop_triangles()
        n = len(me.loop_triangles)
        co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
        tri = np.empty(n * 3, int); me.loop_triangles.foreach_get('vertices', tri)
        poly = np.empty(n, int); me.loop_triangles.foreach_get('polygon_index', poly)
        rock = np.zeros(len(me.polygons), np.int32)
        if 'rock' in me.attributes:
            me.attributes['rock'].data.foreach_get('value', rock)
        co, tri = co.reshape(-1, 3), tri.reshape(-1, 3)
        t = co[tri]
        cr = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        area = np.linalg.norm(cr, axis=1) / 2
        nz = cr[:, 2] / np.maximum(2 * area, 1e-12)
        return co, tri, rock[poly], area, nz

    def welded_edges(co, tri, pick):
        """Edges (xy pairs) of the chosen triangles, with how many chosen triangles use each:
        vertices at the same place count as one."""
        uc, ids = np.unique(np.round(co * 1e4).astype(np.int64), axis=0, return_inverse=True)
        t = ids.ravel()[tri[pick]]
        e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        e, used = np.unique(e, axis=0, return_counts=True)
        xy = uc[:, :2] / 1e4
        return xy[e], used                                       # (n, 2, 2), (n,)

    def samples(seg, step=0.1):
        """Points every `step` m along segments (n, 2, 2), ends included."""
        d = seg[:, 1] - seg[:, 0]
        k = np.maximum(1, np.ceil(np.hypot(d[:, 0], d[:, 1]) / step)).astype(int)
        own = np.repeat(np.arange(len(seg)), k + 1)
        first = np.cumsum(k + 1) - (k + 1)
        t = (np.arange(len(own)) - first[own]) / k[own]
        return seg[own, 0] + d[own] * t[:, None]

    def tree_of(pts):
        t = KDTree(max(1, len(pts)))
        for i, (x, y) in enumerate(pts.tolist()):
            t.insert((x, y, 0.0), i)
        t.balance()
        return t

    def scatter(co, tri, area, pick):
        """Random points on the chosen triangles, GRASS_DENSITY per m2."""
        idx = np.flatnonzero(pick)
        if not len(idx):
            return np.empty((0, 3))
        n = grng.poisson(area[idx].sum() * GRASS_DENSITY)
        t = co[tri[grng.choice(idx, n, p=area[idx] / area[idx].sum())]]
        r, s = np.sqrt(grng.random(n))[:, None], grng.random(n)[:, None]
        return (1 - r) * t[:, 0] + r * (1 - s) * t[:, 1] + r * s * t[:, 2]

    sets = []                                                    # per surface: points to try
    co, tri, rock, area, nz = mesh_arrays(obj.data)
    flat = nz > 0.999
    ground = flat & (np.abs(co[tri][:, :, 2]).max(1) < 0.01) & (rock == 0)
    seg, used = welded_edges(co, tri, ground)
    low = (np.abs(co[tri][:, :, 2]).max(1) < 0.5 * S) & (rock == 1)  # rocks standing on the ground (sunk 0.3 * S)
    rseg, _ = welded_edges(co, tri, low)
    outline = np.concatenate([seg[used == 1], rseg])
    sets.append((scatter(co, tri, area, ground), samples(outline) if len(outline) else None))
    trees = [BVHTree.FromPolygons([v.co for v in obj.data.vertices], [p.vertices[:] for p in obj.data.polygons])]
    if bridges is not None:
        bco, btri, _, barea, bnz = mesh_arrays(bridges.data)
        deck = bnz > 0.999
        seg, used = welded_edges(bco, btri, deck)
        sets.append((scatter(bco, btri, barea, deck), samples(seg[used == 1])))
        trees.append(BVHTree.FromPolygons([v.co for v in bridges.data.vertices],
                                          [p.vertices[:] for p in bridges.data.polygons]))

    def blocked(x, y, z):
        """Inside a solid (a rock), or something above within the card's height."""
        for tr in trees:
            loc, nrm, _, dist = tr.ray_cast(Vector((x, y, z + 0.02)), UP)
            if loc is not None and (nrm.z > 0 or dist < GRASS_SIZE + GRASS_MARGIN):
                return True
        return False

    def near_outline(pts, smp):
        """Which points may lie within reach of an outline sample: a grid of cells `reach` wide,
        marked around every sample's cell (only these points need the exact KDTree test)."""
        if smp is None or not len(smp) or not len(pts):
            return np.zeros(len(pts), bool)
        lo = smp.min(0)
        k = np.floor((smp - lo) / reach).astype(int) + 1
        marked = np.zeros(tuple(k.max(0) + 2), bool)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                marked[k[:, 0] + dx, k[:, 1] + dy] = True
        q = np.floor((pts[:, :2] - lo) / reach).astype(int) + 1
        ok = (q >= 0).all(1) & (q < marked.shape).all(1)
        out = np.zeros(len(pts), bool)
        out[ok] = marked[q[ok, 0], q[ok, 1]]
        return out

    base = []
    for pts, smp in sets:
        near = near_outline(pts, smp)
        edge = tree_of(smp) if near.any() else None
        for (x, y, z), nr in zip(pts.tolist(), near.tolist()):
            if (not nr or edge.find((x, y, 0.0))[2] >= reach) and not blocked(x, y, z):
                base.append((x, y, z))
    n = len(base)
    if not n:
        print("Grass: no room for any card.")
        return None
    base = np.array(base)
    ang = grng.uniform(0, math.pi, n)
    along = np.stack([np.cos(ang), np.sin(ang), np.zeros(n)], 1) * (GRASS_SIZE / 2)
    up = np.array([0, 0, GRASS_SIZE])
    verts = np.stack([base - along, base + along, base + along + up, base - along + up], 1)   # (n, 4, 3)
    me = bpy.data.meshes.new("Grass")
    me.vertices.add(4 * n); me.vertices.foreach_set('co', verts.ravel())
    me.loops.add(4 * n); me.loops.foreach_set('vertex_index', np.arange(4 * n))
    me.polygons.add(n); me.polygons.foreach_set('loop_start', np.arange(n) * 4)
    if hasattr(me.polygons[0], 'loop_total') and not me.polygons[0].is_property_readonly('loop_total'):
        me.polygons.foreach_set('loop_total', np.full(n, 4))
    me.update(calc_edges=True)
    me.uv_layers.new(name="UVMap").data.foreach_set('uv', np.tile([0, 0, 1, 0, 1, 1, 0, 1], n).astype(np.float32))
    me.materials.append(material(MATERIALS["Grass"]))
    grass = bpy.data.objects.new("Grass", me)
    grass.location = bpy.context.scene.cursor.location.copy()
    bpy.context.collection.objects.link(grass)
    print(f"Grass: {n} cards.")
    return grass

def generate():
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    L = build_labels(build_field())
    arcs = trace_arcs(L)
    comps, outer = patch_sides(arcs, L)
    simplify_arcs(arcs)
    add_rivers(arcs, add_lakes(arcs, L, comps, outer))
    obj, tops = build_mesh(arcs, L)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True); bpy.context.view_layer.objects.active = obj
    print(f"Mesas: {len(arcs)} outline arcs, {len(obj.data.polygons)} triangles.")
    mark_lake_floors(obj)
    height = heightfield(obj.data)
    bridges = add_bridges(height, L)
    water = add_water(tops)
    add_stubs(obj, [bridges, water])
    add_grass(obj, bridges)
    return obj, arcs

generate()
