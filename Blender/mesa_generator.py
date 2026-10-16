# Mesa generator: stepped, flat-topped mesas with vertical cliff walls, at the 3D cursor.
#   1. field: a few clusters around a big empty arena; each cluster is a hero (2-3 overlapping
#      blocks), medium and small masses around its own arena. A mass is a rounded block of
#      stacked tiers; the main cluster stands on a plinth and only its hero reaches the top tier.
#   2. label map: a tier per cell (0 = ground). Along each tier's edge the tier above keeps a
#      ledge of at least MIN_LEDGE or merges into one tall wall, never a paper-thin ledge.
#   3. outlines: tier boundaries traced as shared arcs and simplified once each (neighbours always
#      fit). Lakes: shores are Insets of the cliff outlines, islands Insets of the shores. Rivers:
#      zig-zagging from summit lakes down to ground lakes, one cliff edge per waterfall.
#   4. "Mesas": vertical walls, flat tops, the map's sides down to -AREA and a bottom: one closed,
#      watertight block. Rock clusters at the foot of cliffs are added to it.
#   5. "Bridges": stone arches between plateaus of the same height, deck level with the tops.
#   6. "Water": lakes and rivers filled, waterfalls over the cliffs. Face attributes for flow.py and
#      the water shader: `spring` = 1 on summit lakes (where rivers start), `lip` = the water's top at
#      a waterfall's lip on its faces (-1e4 elsewhere).
#   7. "Grass": separate upright quads (0-1 UV each) on the flat ground floor and bridge decks.
# Usage: place the 3D cursor, paste into a Text Editor, Run Script (world.py runs it per tile).

import bpy, bmesh, math, random, heapq
import numpy as np
from collections import defaultdict, Counter
from mathutils import Vector, noise
from mathutils.geometry import delaunay_2d_cdt
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

# ---------------- settings ----------------
SEED           = 1
WORLD_SCALE    = 3.0        # every length below is given at scale 1 and multiplied by this
AREA           = 700.0      # size of the square area in meters
GRID           = 280        # cells per side of the label map (higher = more detail before simplifying)

ARENA          = 0.2        # big empty arena in the middle, diameter as a share of the map
CLUSTERS       = 3          # clusters around it (the first one big, the others smaller)
MASSES         = (1, 3, 8)  # per cluster: hero, medium, small masses
LAND           = 0.30       # share of the map covered by mesas
ROUGHNESS      = 0.4        # noise on the mass edges (0 = clean geometric blocks)

HEIGHTS        = [18.0, 32.0, 42.0]  # top height of each tier (ascending); only the main hero
                                     #   reaches the last one

MIN_LEDGE      = 6.0        # a ledge is either 0 (merged wall) or at least this wide
MERGE_AMOUNT   = 0.35       # roughly what share of the tier edges merge into one tall wall (0..1)
MERGE_SIZE     = 70.0       # size of the merged stretches
MERGE_REACH    = 30.0       # how far a tier may be stretched out to meet the wall below

SIMPLIFY       = 9.0        # remove outline details smaller than about this
STRATA_MIN     = 10.0       # walls at least this tall get strata: one line per ~10 m, and the
STRATA_DEPTH   = 1.0        #   bands between lines step back into the cliff this much (0 = off)
WALL_ANGLE     = 50.0       # then wall corners turning less than this (degrees) are removed (0 = off)
MIN_AREA       = 80.0       # remove tier patches smaller than this (square meters)

STEPS          = 120        # small blocks against the walls, their top 30-70% up the wall
STEP_SIZE      = (12.0, 30.0) # along the wall, min and max

LAKE_RIM       = 7.0        # a lake on every summit and every patch of ground, if there's room:
GROUND_RIM     = 40.0       #   the shore follows the cliffs this far inside (summits, ground),
LAKE_WATER     = 10.0       #   the islands follow the shore this far inside it (summits, ground)
GROUND_WATER   = 40.0
EDGE_WATER     = 5.0        # water at least this wide all along the map's edge (no land touches it)
LAKE_DEPTH     = 4.0        # the water is this much lower than the land around it,
LAKE_ISLAND    = 10.0       #   and a lake or island is left out if it isn't this wide somewhere

RIVER_WIDTH    = 6.0        # rivers from summit lakes down to ground lakes (0 = none): a notch
                            #   through the rim, then straight, each drop crossed square through
                            #   one cliff edge, turning at most 30 degrees
RIVERS_PER_LAKE = 3         #   up to this many rivers out of each summit lake, each its own way
RIVER_BEND     = 45.0       #   on each level a river may bend once, by up to this many degrees
RIVER_ZIG      = 20.0       #   and zig-zags left and right about every this far, at the same width,
RIVER_SWAY     = 1.0        #   swinging this share of RIVER_WIDTH to each side (0 = straight)

WATER_LEVEL    = 0.7        # water fills lakes and rivers to this share of their depth

BRIDGES        = 8          # stone arch bridges between plateaus of the same height (0 = none)
BRIDGE_WIDTH   = (2.0, 4.0) # min and max
BRIDGE_SPAN    = (15.0, 60.0) # across the gap, min and max

STUBS          = 40         # rock clusters at the foot of cliffs (0 = none): one tall thin pillar
PILLAR_HEIGHT  = (8.0, 16.0) #   against the wall,
PILLAR_WIDTH   = (6.0, 8.0) #   this wide,
DEBRIS         = (3, 6)     #   with this many small fallen blocks around it,
DEBRIS_SIZE    = (5.0, 8.0) #   this wide (about as tall as wide)
STUB_SPACING   = 25.0       #   clusters at least this far apart
OVERLAP        = 0.3        #   rocks may bite into each other by up to this share of their size;
                            #   overlapping ones differ in height by 30 %+

GRASS_DENSITY  = 0.2        # grass cards per square meter in the densest patches of flat ground, plateau tops
                            #   and bridge decks (0 = none)
GRASS_SIZE     = (0.3, 0.7) # a card is this wide and tall, min and max (not scaled: player-sized)
GRASS_PATCH    = 12.0       # size in meters of the dense / scarce patches
GRASS_CONTRAST = 1.5        # 0 = even half density everywhere, higher = sharper bare patches and thicker ones
GRASS_MARGIN   = 0.1        # extra room between a card and any cliff, rock, water or deck edge

MATERIALS      = {"Mesas": "Land", "Bridges": "Land", "Grass": "Grass"}   # an existing material of
                            #   that name is used, a missing one is made in a plain color

# ---------- world scale and derived values ----------
# Lengths written in the code are scaled too (`* S`), so the same SEED gives the same shapes.
S = WORLD_SCALE
for _name in ("AREA HEIGHTS MIN_LEDGE MERGE_SIZE MERGE_REACH SIMPLIFY STRATA_MIN STRATA_DEPTH STEP_SIZE "
              "LAKE_RIM GROUND_RIM LAKE_WATER GROUND_WATER EDGE_WATER LAKE_DEPTH LAKE_ISLAND RIVER_WIDTH RIVER_ZIG "
              "BRIDGE_WIDTH BRIDGE_SPAN PILLAR_HEIGHT PILLAR_WIDTH DEBRIS_SIZE STUB_SPACING").split():
    _v = globals()[_name]
    globals()[_name] = type(_v)(x * S for x in _v) if isinstance(_v, (list, tuple)) else _v * S
MIN_AREA *= S * S

rng = random.Random(SEED)
CELL, HALF = AREA / GRID, AREA / 2
EDGE_MARGIN = GROUND_RIM + EDGE_WATER + SIMPLIFY + CELL   # no tier this close to the map's edge: its
                                                          #   shore band, EDGE_WATER, simplify slack
TIERS = len(HEIGHTS)
H = [0.0] + HEIGHTS             # height per label: tiers (0 = ground), then steps and water bodies
WATER = set()                   # labels that are water (lakes, river channels)
FALLS = []                      # waterfalls: (mouth ends, flow direction, label below, label above)
CX, CY = np.meshgrid(*[(np.arange(GRID) + 0.5) * CELL - HALF] * 2)        # cell centres [j, i]
_I, _J = np.meshgrid(np.arange(GRID), np.arange(GRID))
EDGE_CELLS = np.minimum(np.minimum(_I, _J), np.minimum(GRID - 1 - _I, GRID - 1 - _J))   # cells to the edge


# ---------- small helpers ----------
# Grid cells (i, j) have centres in map coordinates; grid nodes are their corners (i, j), may be
# fractional. Tables are indexed [j][i].
def grid(fn):
    return [[fn(i, j) for i in range(GRID)] for j in range(GRID)]

def cell_center(i, j):
    return ((i + 0.5) * CELL - HALF, (j + 0.5) * CELL - HALF)

def cell_at(x, y):
    """Cell (i, j) containing the point, clamped to the map."""
    return (min(GRID - 1, max(0, int((x + HALF) / CELL))), min(GRID - 1, max(0, int((y + HALF) / CELL))))

def cell_box(x0, y0, x1, y1):
    """Cells (i0, j0, i1, j1) covering a rectangle."""
    return cell_at(x0, y0) + cell_at(x1, y1)

def node_xy(n):
    return (n[0] * CELL - HALF, n[1] * CELL - HALF)

def xy_node(p):
    return ((p[0] + HALF) / CELL, (p[1] + HALF) / CELL)

def neighbours4(i, j, w=GRID, h=GRID):
    for x, y in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
        if 0 <= x < w and 0 <= y < h:
            yield x, y

def patches(L, same):
    """Every 4-connected patch of a 2D table as a list of cells (flood order), grown from a start
    cell to neighbours where same(start label, label) holds; cells where same(l, l) fails are skipped."""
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
    """0 at the centre, 1 on the outline of a rounded rectangle (half-sizes a, b, rotated).
    Works on numbers and numpy arrays."""
    ca, sa = math.cos(ang), math.sin(ang)
    lx, ly = dx * ca + dy * sa, -dx * sa + dy * ca
    return (abs(lx / a) ** 3 + abs(ly / b) ** 3) ** (1 / 3)

def other(pair, k):
    return pair[1] if pair[0] == k else pair[0]

def new_water(k):
    """A new water label LAKE_DEPTH below label k."""
    H.append(H[k] - LAKE_DEPTH); WATER.add(len(H) - 1)
    return len(H) - 1

def bvh(me):
    return BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices[:] for p in me.polygons])

def cast_down(tree, x, y):
    return tree.ray_cast(Vector((x, y, 1000.0)), Vector((0, 0, -1)))

def heightfield(me):
    """Function (x, y) -> height of the top surface of mesh `me` (0 where there is none)."""
    tree = bvh(me)
    def height(x, y):
        p = cast_down(tree, x, y)[0]
        return 0.0 if p is None else p.z
    return height

def rock_layer(bm):
    """Face attribute `rock` (1 on rock faces, for texturing)."""
    return bm.faces.layers.int.get('rock') or bm.faces.layers.int.new('rock')

def material(name):
    """The material called `name`; made in a plain color if the file has none yet."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        color = {"Land": (0.55, 0.42, 0.3, 1), "Grass": (0.3, 0.55, 0.2, 1)}.get(name, (0.8, 0.8, 0.8, 1))
        mat.diffuse_color = color                       # viewport (Solid > Material color)
        mat.use_nodes = True
        mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = color
    return mat

def link_object(name, me):
    """New object of mesh `me` at the 3D cursor, with its material (MATERIALS)."""
    if name in MATERIALS:
        me.materials.append(material(MATERIALS[name]))
    obj = bpy.data.objects.new(name, me)
    obj.location = bpy.context.scene.cursor.location.copy()
    bpy.context.collection.objects.link(obj)
    return obj

def make_object(name, verts, faces, merge=False, attrs={}):
    """New triangulated object, normals pointing out (optionally duplicate vertices merged), with
    float face attributes {name: a value per face}."""
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    for k, vals in attrs.items():
        me.attributes.new(k, 'FLOAT', 'FACE').data.foreach_set('value', np.asarray(vals, np.float32))
    bm = bmesh.new(); bm.from_mesh(me)
    if merge:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free(); me.update()
    return link_object(name, me)


# ---------- step 1: the field (a composition of masses) ----------
def noise_grid(size, octaves, offset):
    def at(i, j):
        x, y = cell_center(i, j)
        return noise.fractal(Vector((x / size, y / size, 0)) + offset, 1.0, 2.0, octaves, noise_basis='PERLIN_ORIGINAL')
    return np.array(grid(at))

def cluster(cx, cy, unit, top, face, crng):
    """One cluster around its own empty arena at (cx, cy), opening towards `face`: masses
    (x, y, half-length, half-width, angle, top tier) and the arena. A lopsided horseshoe runs round
    the arena: the hero at its closed end, the medium masses along the rest with gaps between them;
    the small ones half stuck to a bigger mass, half alone. `unit` sets the size, `top` the hero's tier."""
    n_hero, n_med, n_small = MASSES
    ra = 0.07 * unit
    opening = math.radians(crng.uniform(70, 160))
    squash, tilt = crng.uniform(0.75, 1.25), crng.uniform(0, math.pi)
    def size(base):
        a = base * unit * crng.uniform(0.8, 1.2)
        return a, a / crng.uniform(1.1, 1.8)
    def on_curve(angle, reach):
        """Point `reach` beyond the arena edge in direction `angle` (squashed)."""
        x, y = math.cos(angle) * (ra + reach), math.sin(angle) * (ra + reach)
        ct, st = math.cos(tilt), math.sin(tilt)
        u, v = (x * ct + y * st) * squash, -x * st + y * ct
        return cx + u * ct - v * st, cy + u * st + v * ct
    masses = []
    for h in range(n_hero):             # hero: low shoulder, middle, tall block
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
    span = 2 * math.pi - opening        # medium: even slots along the curve, minus the hero's
    ts = [(k + 0.5) / (n_med + 1) for k in range(n_med + 1)]
    ts.remove(min(ts, key=lambda t: abs(t - 0.5)))
    for t in ts:
        t += crng.uniform(-0.2, 0.2) / (n_med + 1)
        ang = face + opening / 2 + t * span
        a, b = size(0.095)
        x, y = on_curve(ang, b * 0.9)
        masses.append((x, y, a, b, ang + math.pi / 2 + crng.uniform(-0.6, 0.6), max(1, top - 1)))
    big = list(masses)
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
    """CLUSTERS clusters around a big central arena, openings facing it. The first is big, on a
    low plinth (tier 1), its hero reaching the last tier; the others smaller and a tier lower.
    Centred in the map, shrunk if too big. Returns masses, arenas."""
    R = ARENA * HALF
    start = crng.uniform(0, 2 * math.pi)
    masses, arenas = [], [(0.0, 0.0, R)]
    for c in range(CLUSTERS):
        big = c == 0
        unit = AREA * scale * (0.62 if big else 0.42)
        ang = start + 2 * math.pi * c / CLUSTERS + (0 if big else crng.uniform(-0.3, 0.3))
        dist = R + 0.25 * unit
        m, ar = cluster(math.cos(ang) * dist, math.sin(ang) * dist, unit, max(1, TIERS - (0 if big else 1)), ang + math.pi, crng)
        if big:                         # plinth under the hero and medium masses
            core = m[:len(m) - MASSES[2]]
            mx = sum(q[0] for q in core) / len(core); my = sum(q[1] for q in core) / len(core)
            ex = max(abs(q[0] - mx) + q[2] for q in core) * 0.75
            ey = max(abs(q[1] - my) + q[2] for q in core) * 0.75
            m.append((mx, my, ex, ey, 0.0, 1))
        masses += m; arenas.append(ar)
    xs = [m[0] + s * max(m[2], m[3]) for m in masses for s in (-1, 1)]
    ys = [m[1] + s * max(m[2], m[3]) for m in masses for s in (-1, 1)]
    ox, oy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    k = min(1.0, 0.92 * AREA / max(max(xs) - min(xs), max(ys) - min(ys)))
    fit = lambda x, y: ((x - ox) * k, (y - oy) * k)
    return [fit(x, y) + (a * k, b * k, ang, top) for x, y, a, b, ang, top in masses], [fit(x, y) + (r * k,) for x, y, r in arenas]

def field_of(masses, arenas, rough):
    """Tier units: >= k means tier k. Each mass is a rounded block whose tiers step inwards evenly;
    masses combine by max; the arenas stay empty; the map border fades out."""
    f = np.full((GRID, GRID), -1.0)
    for mx, my, a, b, ang, top in masses:
        r = max(a, b)
        i0, j0, i1, j1 = cell_box(mx - r, my - r, mx + r, my + r)
        box = (slice(j0, min(GRID - 1, j1 + 1) + 1), slice(i0, min(GRID - 1, i1 + 1) + 1))   # one cell of margin
        f[box] = np.maximum(f[box], 1 + top * (1 - superellipse(CX[box] - mx, CY[box] - my, a, b, ang)))
    v = f + rough
    for cx, cy, ra in arenas:           # wobbly edge, not a perfect circle
        v = np.minimum(v, 1 + 4 * (np.hypot(CX - cx, CY - cy) / ra - 1 + rough * 0.6))
    edge = (EDGE_CELLS + 0.5) * CELL    # tiers start EDGE_MARGIN in, fading
    fade = 0.04 * AREA
    return np.where(edge > EDGE_MARGIN + fade, v, np.minimum(v, 1 + 4 * (edge - EDGE_MARGIN) / fade))

def build_field():
    """The field, with the clusters grown or shrunk until about LAND of the map is land."""
    noise.seed_set(SEED)
    crng = random.Random(SEED * 31 + 5)
    rough = ROUGHNESS * noise_grid(50.0 * S, 3, Vector((rng.uniform(0, 1000), rng.uniform(0, 1000), 0)))
    scale, prev = 0.7, None
    for _ in range(8):
        state = crng.getstate()
        masses, arenas = compose(scale, crng)
        crng.setstate(state)
        f = field_of(masses, arenas, rough)
        land = np.count_nonzero(f >= 1) / (GRID * GRID)
        if abs(land - LAND) < 0.01 or (prev is not None and land - prev < 0.005 and land < LAND):
            break                       # on target, or the map is full
        prev = land
        scale *= (LAND / max(land, 0.01)) ** 0.5
    return f


# ---------- step 2: label map with the ledge-or-merge rule ----------
# L is a numpy table of labels here; passes going cell by cell run on nested lists (on_lists).
def on_lists(fn):
    def run(L):
        M = L.tolist(); fn(M); L[:] = M
    return run

def distance_to(mask):
    """Distance in meters from every cell to the nearest cell where mask is True (two-pass
    chamfer, 0 on the mask). Row by row: from the row before (straight and diagonal), then along
    the row itself (a running minimum)."""
    d = np.where(np.asarray(mask, bool), 0.0, 1e9)
    s2 = math.sqrt(2) * CELL
    run = np.arange(GRID) * CELL
    for forward in (True, False):
        for n, j in enumerate(range(GRID) if forward else range(GRID - 1, -1, -1)):
            v = d[j]
            if n:
                p = d[j - 1] if forward else d[j + 1]
                v = np.minimum(v, p + CELL)
                v[1:] = np.minimum(v[1:], p[:-1] + s2)
                v[:-1] = np.minimum(v[:-1], p[1:] + s2)
            if forward:
                d[j] = np.minimum.accumulate(v - run) + run
            else:
                d[j] = np.minimum.accumulate((v + run)[::-1])[::-1] - run
    return d

def keep_ground(L):
    """Ground on every cell within EDGE_MARGIN of the map's edge."""
    L[EDGE_CELLS < math.ceil(EDGE_MARGIN / CELL)] = 0

@on_lists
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
    """Per tier, open then close by MIN_LEDGE / 2: fins, slivers and notches thinner than
    MIN_LEDGE would become spiky zigzag walls."""
    grow = lambda m: distance_to(m) <= MIN_LEDGE / 2
    shrink = lambda m: distance_to(~m) > MIN_LEDGE / 2
    inner = np.zeros(L.shape, bool); inner[1:-1, 1:-1] = True
    for k in range(1, TIERS + 1):
        m = shrink(grow(grow(shrink(L >= k))))
        up, down = inner & m & (L < k), inner & ~m & (L >= k)
        L[up] = k; L[down] = k - 1

@on_lists
def drop_small_peaks(L):
    """Upper tiers (2 and up) should be solid tops, not scattered towers: pieces smaller than
    (4 x MIN_LEDGE)^2 drop to the tier below. Top tier first."""
    min_cells = (4 * MIN_LEDGE) ** 2 / (CELL * CELL)
    for k in range(TIERS, 1, -1):
        for comp in patches(L, lambda a, b: b >= k):
            if len(comp) < min_cells:
                for a, b in comp:
                    L[b][a] = k - 1

@on_lists
def remove_pinches(L):
    """Patches of the same tier touching only at a corner would give a non-manifold wall:
    connect them by filling one of the other two cells."""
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

@on_lists
def add_steps(L):
    """Small blocks against the middle of walls (only the wall's two tiers nearby), on its lower
    side, top between the wall's foot and top. Each gets its own label and height in H."""
    srng = random.Random(SEED * 13 + 1)
    walls = [(i, j, L[j][i], L[y][x], x - i, y - j) for j in range(GRID) for i in range(GRID)
             for x, y in neighbours4(i, j) if TIERS >= L[y][x] > L[j][i]]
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
            ang = math.atan2(nj, ni) + math.pi / 2
            reach = a + MIN_LEDGE
            i0, j0, i1, j1 = cell_box(x0 - reach, y0 - reach, x0 + reach, y0 + reach)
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
    L = sum((f >= k).astype(int) for k in range(1, TIERS + 1))
    keep_ground(L)
    # merge zones: smooth noise, thresholded so about MERGE_AMOUNT of the map is "merge"
    mz = noise_grid(MERGE_SIZE, 2, Vector((rng.uniform(0, 1000), rng.uniform(0, 1000), 7)))
    thr = np.sort(mz, None)[min(mz.size - 1, int((1 - MERGE_AMOUNT) * mz.size))] if MERGE_AMOUNT > 0 else np.inf
    merge = mz >= thr
    spacing = MIN_LEDGE + 0.5 * SIMPLIFY   # slack so simplification can straighten walls
    for k in range(1, TIERS):
        d_edge, d_up = distance_to(L < k), distance_to(L > k)
        L[(L == k) & merge & (d_up + d_edge <= MERGE_REACH)] = k + 1     # stretch the upper tier to the wall
        L[(L > k) & ~merge & (d_edge < spacing)] = k                     # keep a proper ledge
        for _ in range(2):              # ledges still too narrow (next to a merged stretch) merge
            d_edge, d_up = distance_to(L < k), distance_to(L > k)
            L[(L == k) & (d_up < 1e8) & (d_edge + d_up < spacing)] = k + 1
        remove_small_patches(L)
    smooth_tiers(L)
    drop_small_peaks(L)
    add_steps(L)
    remove_small_patches(L)
    remove_pinches(L)
    keep_ground(L)
    return L.tolist()


# ---------- step 3a: boundaries between tiers as shared arcs ----------
def trace_arcs(L):
    """Cell-edge boundaries between different labels, joined into arcs (node lists) running
    between junctions (where 3+ labels meet). Each arc knows the label pair it separates."""
    edges = defaultdict(list)           # node -> [(other node, label pair)]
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
    for junctions_only in (True, False):    # arcs from junctions first, then closed loops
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
    """Simplify every arc (junction ends fixed) in two passes, smallest first: Visvalingam
    (details under SIMPLIFY), then a limited dissolve (corners turning less than WALL_ANGLE).
    A point is only removed if the new edge does not cross or touch other arcs, does not swallow
    other points, and does not bring other arcs closer than MIN_LEDGE (unless they already were).
    Arcs are linked lists (nx, pv) during the passes, with a spatial hash of their segments."""
    B = max(SIMPLIFY, MIN_LEDGE) * 2
    buckets = {}                        # cell -> segments (arc, index)
    def cells(p, q):
        x0, x1 = sorted((p[0], q[0])); y0, y1 = sorted((p[1], q[1]))
        for cx in range(int(math.floor((x0 - MIN_LEDGE) / B)), int(math.floor((x1 + MIN_LEDGE) / B)) + 1):
            for cy in range(int(math.floor((y0 - MIN_LEDGE) / B)), int(math.floor((y1 + MIN_LEDGE) / B)) + 1):
                yield (cx, cy)
    for A in arcs:
        n = len(A["pts"])
        A.update(xy=[node_xy(p) for p in A["pts"]], nx=list(range(1, n)) + [None], pv=[None] + list(range(n - 1)),
                 alive=[True] * n, count=n, loop=A["pts"][0] == A["pts"][-1])
    def seg(ai, i):
        A = arcs[ai]; return A["xy"][i], A["xy"][A["nx"][i]], A["pts"][i], A["pts"][A["nx"][i]]
    def index(ai, i, add):
        p, q, _, _ = seg(ai, i)
        for c in cells(p, q):
            if add:
                buckets.setdefault(c, set()).add((ai, i))
            else:
                buckets.get(c, set()).discard((ai, i))
    for ai, A in enumerate(arcs):
        for i in range(len(A["pts"]) - 1):
            index(ai, i, True)
    ends = [{A["pts"][0], A["pts"][-1]} for A in arcs]
    def corner(A, i):
        return A["xy"][A["pv"][i]], A["xy"][i], A["xy"][A["nx"][i]]
    def tri_area(A, i):
        a, b, c = corner(A, i)
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2
    def turn(A, i):
        """How many degrees the wall turns at point i."""
        a, b, c = corner(A, i)
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if not lu or not lv:
            return 0.0
        return math.degrees(math.acos(max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))))
    def can_remove(ai, i):
        A = arcs[ai]; pv, nx = A["pv"][i], A["nx"][i]
        a, b, c = corner(A, i)
        ka, kc = A["pts"][pv], A["pts"][nx]
        x0, x1 = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
        y0, y1 = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
        far = max(MIN_LEDGE, 0.5 * S)         # beyond this, no test below can say no
        seen = set()
        for cc in cells(a, c):
            for (aj, j) in buckets.get(cc, ()):
                if (aj, j) in seen or (aj == ai and j in (pv, i)):
                    continue                  # already checked, or one of the edges being replaced
                seen.add((aj, j))
                p, q, kp, kq = seg(aj, j)
                if min(p[0], q[0]) - x1 > far or x0 - max(p[0], q[0]) > far or \
                   min(p[1], q[1]) - y1 > far or y0 - max(p[1], q[1]) > far:
                    continue
                shared = {ka, kc} & {kp, kq}
                if len(shared) == 2:
                    return False              # would lie exactly on another edge
                if in_triangle(p, a, b, c) and kp not in (ka, kc) or \
                   in_triangle(q, a, b, c) and kq not in (ka, kc):
                    return False              # would swallow another point
                if shared:                    # touching at a shared end: only forbid folding onto it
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
                # arcs meeting at a junction are naturally close near it: ledge widths only away from it
                if aj != ai and any(seg_dist(a, c, node_xy(J), node_xy(J)) < MIN_LEDGE * 1.5 and
                                    seg_dist(p, q, node_xy(J), node_xy(J)) < MIN_LEDGE * 1.5
                                    for J in ends[ai] & ends[aj]):
                    continue
                d_old = min(seg_dist(a, b, p, q), seg_dist(b, c, p, q))
                # may eat a little into a gap (the label map left that slack on purpose)
                if d_new < max(0.5 * S, min(MIN_LEDGE, d_old) - 0.35 * SIMPLIFY):
                    return False
        return True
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
    """Distance from every point (numpy arrays) to the nearest of segs, that seg's index, and
    where along it the nearest point is (0 = its start, 1 = its end)."""
    best, owner, where = np.full(np.shape(px), np.inf), np.zeros(np.shape(px), int), np.zeros(np.shape(px))
    for n, ((ax, ay), (bx, by)) in enumerate(segs):
        dx, dy = bx - ax, by - ay
        t = np.clip(((px - ax) * dx + (py - ay) * dy) / max(dx * dx + dy * dy, 1e-12), 0, 1)
        d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
        closer = d2 < best
        best[closer] = d2[closer]; owner[closer] = n; where[closer] = t[closer]
    return np.sqrt(best), owner, where

def crossings(pts):
    """Pairs of non-neighbouring edges of the closed polygon pts that cross or touch."""
    e = list(zip(pts, pts[1:] + pts[:1])); n = len(e)
    return [(a, b) for a in range(n) for b in range(a + 2, n)
            if not (a == 0 and b == n - 1) and seg_dist(*e[a], *e[b]) <= 1e-6]

def boundary_loops(cells):
    """Outline of a set of grid cells as closed loops of (corner, cell) steps, cells on the left.
    Cells touching only at a corner count as apart."""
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
    """Open then close a boolean grid by n cells: parts thinner than 2n cells vanish, gaps
    thinner than that between parts are filled."""
    def grow(m, n):
        for k in range(n):
            g = m.copy()
            g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
            if k % 2:                   # diagonals every other step: roughly round
                g[1:, 1:] |= m[:-1, :-1]; g[:-1, :-1] |= m[1:, 1:]; g[1:, :-1] |= m[:-1, 1:]; g[:-1, 1:] |= m[1:, :-1]
            m = g
        return m
    shrink = lambda m, n: ~grow(~m, n)
    return shrink(grow(grow(shrink(mask, n), n), n), n)

def simplify_line(P, tol):
    """Douglas-Peucker: the fewest points of polyline P (n x 2) with no dropped point further
    than tol from the result."""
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
    """Inset of the region inside `loops` (closed polygons, holes allowed), like Blender's Inset:
    a line exactly d inside the outline, parallel to every edge, sharp corners where it can; it
    may split where the region is narrower than 2 d. Pieces without room for a disk `core` wide
    are dropped, as are pieces crossing a bigger one. Returns the loops of each piece.
    How: the cells of a fine grid at least d inside give the pieces and their outlines; those
    are moved onto the exact line, then rebuilt from straight runs along each edge."""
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
    pt = lambda q: tuple(map(float, q))

    def in_piece(x, y):
        """Which points (arrays) lie inside the region, at least d from its outline."""
        return inside_mask(x, y, segs) & (nearest(x, y, segs)[0] >= d - 0.01 * S)

    def outline(loop):
        P = np.array([(lo[0] + (i - 0.5) * s, lo[1] + (j - 0.5) * s) for (i, j), cell in loop])
        on = np.abs(nearest(P[:, 0], P[:, 1], segs)[0] - d) < 1.5 * s   # (not where smoothing cut)
        for _ in range(3):              # onto the line exactly d inside
            dd, o, t = nearest(P[:, 0], P[:, 1], segs)
            Q = a[o] + (b[o] - a[o]) * t[:, None]
            P = np.where(on[:, None], Q + (P - Q) * (d / np.maximum(dd, 1e-9))[:, None], P)
        # runs of points following one edge; corners are where neighbouring runs' lines meet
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
        corners = []                    # per corner: the sharp point (or None), the ends, the turn
        for (e1, f1, l1), (e2, f2, l2) in zip(runs[-1:] + runs[:-1], runs):
            p1, p2 = P[l1 % n], P[f2 % n]
            v1 = u[e1] * np.sign(np.dot(u[e1], P[(l1 + 1) % n] - P[(l1 - 1) % n]) or 1)
            v2 = u[e2] * np.sign(np.dot(u[e2], P[(f2 + 1) % n] - P[(f2 - 1) % n]) or 1)
            cr = v1[0] * v2[1] - v1[1] * v2[0]
            M = p1 + v1 * (((p2 - p1)[0] * v2[1] - (p2 - p1)[1] * v2[0]) / cr) if abs(cr) > 1e-3 else None
            ahead = M is not None and np.dot(M - p1, v1) > -0.5 * S and np.dot(p2 - M, v2) > -0.5 * S
            arc = P[[k % n for k in range(l1, f2 + 1 if f2 >= l1 else f2 + n + 1)]]
            corners.append((M if ahead else None, p1, p2, simplify_line(arc, d / 4)))   # a turn: a few straight cuts
        # sharp where the lines meet ahead and both its edges stay d inside (no spike into another
        # cliff); elsewhere, and where the result crosses itself, keep the turn
        f = np.linspace(0, 1, 12)[:, None]
        probe = np.array([np.vstack([p1 + (m - p1) * f, m + (p2 - m) * f]) if m is not None else np.full((24, 2), np.nan)
                          for m, p1, p2, arc in corners]).reshape(-1, 2)
        sharp = in_piece(probe[:, 0], probe[:, 1]).reshape(-1, 24).all(1)
        for _ in range(10):
            c, src = [], []
            for k, (m, p1, p2, arc) in enumerate(corners):
                for q in ([m] if sharp[k] else arc):
                    if not c or math.dist(q, c[-1]) > 0.05 * S:
                        c.append(pt(q)); src.append(k)
            if len(c) > 1 and math.dist(c[0], c[-1]) <= 0.05 * S:
                c.pop(); src.pop()
            ne = len(c)
            bad = {k for x, y in crossings(c) for k in (src[x], src[(x + 1) % ne], src[y], src[(y + 1) % ne])}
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
            c = [pt(p) for p in list(simplify_line(Pc[:far + 1], tl)) + list(simplify_line(Pc[far:], tl)[1:-1])]
            if len(c) >= 3 and not crossings(c):
                return c
        return None

    def chop(c):
        """No long thin spikes: a corner of the piece sharper than 90 degrees is cut straight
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
            if not (cos > 0 and in_piece(q[:1], q[1:])[0]):
                out.append(c[k]); continue
            x = min(MIN_LEDGE / (2 * math.sqrt((1 - cos) / 2)), 0.45 * la, 0.45 * lb)
            out += [pt(V + da * x), pt(V + db * x)]
        return c if crossings(out) else out

    pieces = []
    for comp in patches(deep.tolist(), lambda a, b: a and b):
        if max(dist[j, i] for i, j in comp) < d + core / 2:
            continue
        piece = [outline(loop) for loop in boundary_loops(comp)]
        if all(piece):
            pieces.append((len(comp), piece))
    kept = []
    for size, piece in sorted(pieces, key=lambda x: -x[0]):
        mine = edges_of(piece)
        if not any(seg_dist(*e, *f) <= 1e-6 for other_ in kept for f in edges_of(other_) for e in mine):
            kept.append(piece)
    return kept

def patch_sides(arcs, L):
    """Tag every arc with the two patches (4-connected, same label) it separates; needs the arcs
    before simplification (their first step is one cell edge). Returns the patches and the one
    along the map border."""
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
    """A closed polygon cut to the square of half-size h around the map's centre
    (Sutherland-Hodgman): the parts outside become stretches exactly on its edge."""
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
    stretches along the edge of the square lo..hi (node coordinates; those are dropped)."""
    on = lambda a, b: any(a[i] == b[i] and a[i] in (lo, hi) for i in (0, 1))
    n = len(pts)
    edge = [on(pts[k], pts[(k + 1) % n]) for k in range(n)]
    if not any(edge):
        return [pts + pts[:1]]
    if all(edge):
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

def add_shores(arcs, loops, pair, lo=0, hi=GRID):
    """Shore walls along closed loops (map coordinates), not along the square lo..hi (nodes)."""
    for lp in loops:
        arcs += [{"pts": run, "pair": pair} for run in off_border([xy_node(p) for p in lp], lo, hi)]

def fill(L, mask, label, i0=0, j0=0):
    """Label the cells where mask is True (mask's corner at cell i0, j0)."""
    for j, i in zip(*np.nonzero(mask)):
        L[j0 + j][i0 + i] = label

def add_lakes(arcs, L, comps, outer):
    """Every summit (nothing higher around it) and every patch of ground gets a lake if there's
    room: the shore is an Inset of the cliff outline by the rim, the water LAKE_DEPTH lower, its
    islands an Inset of the shore by the water band (back at full height). Adds the shores and
    islands as arcs and marks the water in L. Returns the lakes as (level, water label)."""
    by_patch = defaultdict(list)
    for A in arcs:
        for p in A.pop("sides"):
            by_patch[p].append(A)
    lakes, islands = [], 0
    for n, comp in enumerate(comps):
        k = L[comp[0][1]][comp[0][0]]
        if not (k == 0 or k <= TIERS and all(H[L[y][x]] <= H[k] for a, b in comp for x, y in neighbours4(a, b))):
            continue
        loops = chain(by_patch[n])
        if loops is None:
            continue
        # the map border is no cliff: the outer ground's shore lands outside the map
        e = HALF + GROUND_RIM + 5 * CELL
        loops = [[node_xy(p) for p in lp] for lp in loops] + ([[(-e, -e), (e, -e), (e, e), (-e, e)]] if n == outer else [])
        if not loops:
            continue
        rim, water = (GROUND_RIM, GROUND_WATER) if k == 0 else (LAKE_RIM, LAKE_WATER)
        pieces = inset(loops, rim, LAKE_ISLAND)
        if n == outer:
            pieces, basin = outer_water(pieces, k, arcs, L)
            lakes.append((k, basin))
        for shore in pieces:
            # no islands in the outer ground's lakes: they would be straight-edged along the map's edge
            isles = [] if n == outer else inset(shore, water, LAKE_ISLAND)
            wet = shore + [lp for piece in isles for lp in piece]
            basin = new_water(k)
            add_shores(arcs, wet, (k, basin))
            segs = edges_of(wet)        # the water: inside the shore, outside the islands
            i0, j0, i1, j1 = cell_box(min(p[0] for p, q in segs), min(p[1] for p, q in segs),
                                      max(p[0] for p, q in segs), max(p[1] for p, q in segs))
            box = (slice(j0, j1 + 1), slice(i0, i1 + 1))
            fill(L, inside_mask(CX[box], CY[box], segs), basin, i0, j0)
            lakes.append((k, basin)); islands += len(isles)
    print(f"Lakes: {len(lakes)}, islands: {islands}.")
    return lakes

def outer_water(pieces, k, arcs, L):
    """The outer ground's lake: water all along the map's edge, EDGE_WATER wide at least. Shore
    pieces reaching the inner square (EDGE_WATER inside the edge) are cut to it and, with the strip
    beyond it, form one lake; where land reaches the inner square, a straight wall runs along it.
    Adds that lake; returns the other pieces (ordinary lakes) and its label."""
    inner = HALF - EDGE_WATER
    lo, hi = EDGE_WATER / CELL, GRID - EDGE_WATER / CELL       # the inner square, node coordinates
    rest, edge_loops = [], []
    for shore in pieces:
        clipped = [c for c in (clip_to_square(lp, inner) for lp in shore) if len(c) >= 3]
        on_inner = any(abs(abs(x) - inner) < 1e-6 or abs(abs(y) - inner) < 1e-6 for lp in clipped for x, y in lp)
        (edge_loops if on_inner else rest).append(clipped if on_inner else shore)
    basin = new_water(k)
    loops = [lp for shore in edge_loops for lp in shore]
    segs = edges_of(loops)
    add_shores(arcs, loops, (k, basin), lo, hi)
    cuts = defaultdict(lambda: {lo, hi})         # every shore point on each side of the inner square
    for a in (xy_node(p) for lp in loops for p in lp):
        for ax in (0, 1):
            if a[ax] in (lo, hi):
                cuts[(ax, a[ax])].add(a[1 - ax])
    for ax in (0, 1):                            # a wall along the inner square between two shore
        for c in (lo, hi):                       #   points, where there's land just inside it
            ts = sorted(cuts[(ax, c)])
            for t0, t1 in zip(ts, ts[1:]):
                ends = [(c, t0), (c, t1)] if ax == 0 else [(t0, c), (t1, c)]
                m = list(node_xy(((ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2)))
                m[ax] -= 0.1 * CELL * np.sign(m[ax])
                if not inside_mask(np.array([[m[0]]]), np.array([[m[1]]]), segs)[0][0]:
                    arcs.append({"pts": ends, "pair": (k, basin)})
    wet = np.maximum(abs(CX), abs(CY)) > inner   # the strip, and inside the clipped shores (even-odd:
    if segs:                                     #   a stretch along the inner square may hold land)
        wet |= inside_mask(CX, CY, segs)
    fill(L, wet, basin)
    return rest, basin


# ---------- step 3d: rivers (from summit lakes down to the ground lakes) ----------
def cut(arcs, P, Q, pair):
    """The arc running through points P and Q (map coordinates): the stretch between them becomes
    its own arc with `pair`, or is removed if pair is None (the shorter stretch, if the arc is a
    closed loop). Returns False if no arc runs through both."""
    def put(pts, P):                     # insert P into the polyline it lies on
        for k in range(len(pts) - 1):
            a, b = node_xy(pts[k]), node_xy(pts[k + 1])
            if seg_dist(a, b, P, P) < 1e-6:
                if math.dist(a, P) < 1e-6 or math.dist(b, P) < 1e-6:
                    return pts, True
                return pts[:k + 1] + [xy_node(P)] + pts[k + 1:], True
        return pts, False
    index = lambda pts, P: next(k for k, p in enumerate(pts) if math.dist(node_xy(p), P) < 1e-6)
    for n, A in enumerate(arcs):
        pts, ok = put(A["pts"], P)
        if not ok:
            continue
        pts, ok = put(pts, Q)
        if not ok:
            continue
        i, j = index(pts, P), index(pts, Q)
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
    """From every summit lake, up to RIVERS_PER_LAKE rivers down to a lake on the ground: out
    through a notch in the rim, square to one cliff edge (away from its corners), then straight
    on over each level, bending at most once per level; every further drop is crossed the same
    way, turning at most 30 degrees. The channel is RIVER_WIDTH wide and LAKE_DEPTH deep on each
    level; where it drops, the wall stays (a waterfall in FALLS)."""
    if RIVER_WIDTH <= 0:
        return
    W = RIVER_WIDTH
    water = {b for k, b in lakes}
    segs = [(np.array(node_xy(p)), np.array(node_xy(q)), A) for A in arcs for p, q in zip(A["pts"], A["pts"][1:])]
    a, b = np.array([s[0] for s in segs]), np.array([s[1] for s in segs])
    seglen = np.hypot(*(b - a).T)
    placed = []                          # sides of the rivers already chosen
    rrng = random.Random(SEED * 17 + 3)

    def hit(o, v):
        """First segment the ray o + t v meets: (t, index, where on it), or None."""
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

    def rays(P1, P2, v):                 # 5 rays across the mouth P1-P2
        return [hit(P1 + (P2 - P1) * f, v) for f in np.linspace(0, 1, 5)]

    def gap(pts, skip):
        """Distance from the points to the nearest outline segment (but `skip`) or river side."""
        sa, sb = np.delete(a, list(skip), 0), np.delete(b, list(skip), 0)
        if placed:
            sa, sb = np.vstack([sa, [p for p, q in placed]]), np.vstack([sb, [q for p, q in placed]])
        e = sb - sa
        t = np.clip(((pts[:, None] - sa) * e).sum(2) / np.maximum((e * e).sum(1), 1e-12), 0, 1)
        return np.hypot(*(pts[:, None] - sa - e * t[..., None]).transpose(2, 0, 1)).min()

    def clear(P1, Q1, P2, Q2, skip):     # the channel P1-Q1 / P2-Q2 keeps MIN_LEDGE / 2 from the rest
        f = np.linspace(0, 1, max(2, int(math.dist(P1, Q1) / S) + 1))[:, None]
        pts = np.vstack([P1 + (Q1 - P1) * f, P2 + (Q2 - P2) * f, (P1 + P2) / 2 + ((Q1 + Q2) / 2 - (P1 + P2) / 2) * f])
        return gap(pts, skip) >= MIN_LEDGE / 2

    def stretch(P1, P2, v, cur, entry):
        """Straight on from the mouth P1-P2 along v over level `cur`: ('end' | 'fall', where the
        sides arrive, what's beyond, the arc or segment met), or None."""
        hs = rays(P1, P2, v)
        if None in hs:
            return None
        A = segs[hs[0][1]][2]
        if any(segs[i][2] is not A for t, i, s in hs) or cur not in A["pair"]:
            return None                  # rays across the width must all meet the same thing
        beyond = other(A["pair"], cur)
        Q1, Q2 = P1 + v * hs[0][0], P2 + v * hs[-1][0]
        if beyond in water:              # a lake at this level: the river ends
            if abs(H[beyond] - (H[cur] - LAKE_DEPTH)) > 1e-6:
                return None
            skip, kind = {entry} | {i for i, s in enumerate(segs) if s[2] is A}, 'end'
        else:                            # a drop: one edge, away from its corners
            i = hs[0][1]
            if any(j != i for t, j, s in hs) or H[beyond] >= H[cur] or \
               min(s for t, j, s in hs) * seglen[i] < MIN_LEDGE or max(s for t, j, s in hs) * seglen[i] > seglen[i] - MIN_LEDGE:
                return None
            skip, kind = {entry, i}, 'fall'
        if not clear(P1, Q1, P2, Q2, skip):
            return None
        return kind, Q1, Q2, beyond, (A if kind == 'end' else hs[0][1])

    def bend(P1, P2, v, cur, entry):
        """From the mouth P1-P2: a short straight leg, then a turn of up to RIVER_BEND degrees
        (smallest first) and straight on. (the bend's two corners, new direction, stretch) or None."""
        leg = W * 1.5
        if any(h_ is None or h_[0] < leg + MIN_LEDGE for h_ in rays(P1, P2, v)):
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
        """The best river from summit lake `lake` (level k), not starting on an edge in `used`:
        the one with the most falls, then the shortest. None if none."""
        best = None
        for i, (p, q, A) in enumerate(segs):
            if i in used or k not in A["pair"] or seglen[i] < W + 2 * MIN_LEDGE:
                continue
            low = other(A["pair"], k)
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
                if st is None:           # no way straight on: one bend on this level
                    bent = bend(P1, P2, v, cur, entry)
                    if bent:
                        B1, B2, v, st = bent
                        bends[len(mouths)] = (B1, B2)
                        length += math.dist(P1, B1); P1, P2 = B1, B2
                if st is None:
                    break
                kind, Q1, Q2, beyond, met = st
                length += math.dist(P1, Q1)
                if kind == 'end':
                    end = (Q1, Q2, beyond); break
                e = b[met] - a[met]; n = np.array([-e[1], e[0]]) / seglen[met]
                n = n if np.dot(n, v) > 0 else -n
                if np.dot(n, v) < math.cos(math.radians(30)):
                    break
                mouths.append((Q1, Q2, met)); levels.append(beyond)
                P1, P2, v, cur, entry = Q1, Q2, n, beyond, met
            if end:
                score = (-len(mouths), length)
                if best is None or score < best[0]:
                    best = (score, back, mouths, levels, end, i, bends)
        return best

    def sides(ends, bends, j, side):
        """One side of the channel on level j, between ends[j] and ends[j + 1] (through its bend)."""
        return [ends[j][side]] + ([bends[j][side]] if j in bends else []) + [ends[j + 1][side]]

    def zigzag(ends, bends, j):
        """Both sides of the channel on level j, zig-zagging: each straight leg of the centre line is
        cut every ~RIVER_ZIG and its points pushed left and right in turn, the first and last piece
        kept straight (falls stay square to their edge); corners on the mitre line keep the width.
        Half the sway, then straight, if it would come too close to anything."""
        straight = (sides(ends, bends, j, 0), sides(ends, bends, j, 1))
        if RIVER_SWAY <= 0:
            return straight
        mid = lambda e: (np.array(e[0]) + e[1]) / 2
        normal = lambda d: np.array([-d[1], d[0]]) / np.linalg.norm(d)
        route = [mid(ends[j])] + ([mid(bends[j])] if j in bends else []) + [mid(ends[j + 1])]
        for scale in (1.0, 0.5):
            c, flip, zigs = [route[0]], rrng.choice((-1, 1)), 0
            for A, B in zip(route, route[1:]):
                n, side = int(math.dist(A, B) / RIVER_ZIG), normal(B - A)
                for k in range(1, n):
                    if 1 < k < n - 1:            # inner points: jittered along, pushed sideways
                        flip, zigs = -flip, zigs + 1
                        c.append(A + (B - A) * (k + rrng.uniform(-0.2, 0.2)) / n +
                                 side * flip * scale * RIVER_SWAY * W * rrng.uniform(0.7, 1.3))
                    else:
                        c.append(A + (B - A) * k / n)
                c.append(B)
            if not zigs:
                return straight
            o = 1 if np.dot(normal(c[1] - c[0]), ends[j][0] - c[0]) > 0 else -1
            S0, S1 = [ends[j][0]], [ends[j][1]]
            for i in range(1, len(c) - 1):
                n0, n1 = normal(c[i] - c[i - 1]), normal(c[i + 1] - c[i])
                m = (n0 + n1) / np.linalg.norm(n0 + n1); off = o * m * (W / 2) / np.dot(m, n0)
                S0.append(c[i] + off); S1.append(c[i] - off)
            S0.append(ends[j + 1][0]); S1.append(ends[j + 1][1])
            pts = [P + (Q - P) * f for s in (S0, S1) for P, Q in zip(s[1:-2], s[2:-1])
                   for f in np.linspace(0, 1, max(2, int(math.dist(P, Q) / S) + 1))]
            if gap(np.array(pts), set()) >= MIN_LEDGE / 2:
                return S0, S1
        return straight

    rivers, used = [], set()
    for _ in range(RIVERS_PER_LAKE):
        for k, lake in lakes:
            best = search(k, lake, used) if k else None     # rivers start at summit lakes
            if not best:
                continue
            score, back, mouths, levels, end, first, bends = best
            used.add(first)
            ends = [(back[1], back[2])] + [(m[0], m[1]) for m in mouths] + [(end[0], end[1])]
            banks = [zigzag(ends, bends, j) for j in range(len(ends) - 1)]
            rivers.append((lake, back, mouths, levels, end, bends, ends, banks))
            for s in sum(map(list, banks), []):
                placed += zip(s, s[1:])
    # carve them: a notch through the rim, a channel on each level, open into the ground lake;
    # where it drops, the wall stays, its top cut down to the water
    for lake, back, mouths, levels, end, bends, ends, banks in rivers:
        wet = [lake] + [new_water(lev) for lev in levels[1:-1]] + [end[2]]
        cut(arcs, back[1], back[2], None)
        for j, (M1, M2, seg) in enumerate(mouths):
            cut(arcs, M1, M2, (wet[j], wet[j + 1]))
            v = np.array([M2[1] - M1[1], M1[0] - M2[0]]) / max(math.dist(M1, M2), 1e-9)
            nxt = bends[j + 1] if j + 1 in bends else ends[j + 2]
            ahead = (np.array(nxt[0]) + nxt[1]) / 2 - (M1 + M2) / 2
            FALLS.append((M1, M2, v if np.dot(v, ahead) > 0 else -v, wet[j + 1], wet[j]))
        cut(arcs, end[0], end[1], None)
        for j in range(len(ends) - 1):   # the channel's sides on each level
            for side in (0, 1):
                arcs.append({"pts": [xy_node(p) for p in banks[j][side]], "pair": tuple(sorted((levels[j], wet[j])))})
    print(f"Rivers: {len(rivers)} ({sum(len(r[5]) for r in rivers)} bends), {sum(len(r[2]) for r in rivers)} falls.")


# ---------- step 4: mesh ----------
def label_regions(nodes, arc_edges, edge_pair, L):
    """Constrained Delaunay of all arcs; triangles flood-filled into regions bounded by arcs, each
    given its label. Returns [(triangle as node keys, label)]."""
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
                on_hull |= len(edge_faces[e]) == 1      # outside the map border
                for fj in edge_faces[e]:
                    if region[fj] == -1:
                        region[fj] = start; stack.append(fj)
        if on_hull:
            continue
        # the label shared by all bounding arcs, else the area-weighted majority of the cells below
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
    """Vertical walls along the arcs, flat tops for every label (ground included), the map's four
    sides down to -AREA and a bottom: one closed block. Every vertical face is split wherever
    another height meets its corners, so everything stays watertight."""
    heights = defaultdict(set)          # heights present at every outline node
    arc_edges, edge_pair = [], []
    for A in arcs:
        for p in A["pts"]:
            heights[p] |= {H[A["pair"][0]], H[A["pair"][1]]}
        for a, b in zip(A["pts"], A["pts"][1:]):
            arc_edges.append((a, b)); edge_pair.append(A["pair"])
    # strata: on walls at least STRATA_MIN tall, every other band between strata lines (one per
    # ~10 m) steps back into the cliff by STRATA_DEPTH; foot, top and the arc's ends stay put
    strng = random.Random(SEED * 7 + 11)
    bands = {}                          # arc index -> [(z from, z to, offset)]
    for ai, A in enumerate(arcs):
        lo, hi = sorted((H[A["pair"][0]], H[A["pair"][1]]))
        if STRATA_DEPTH <= 0 or hi - lo < STRATA_MIN or len(A["pts"]) < 3:
            continue
        n = max(2, int((hi - lo) // (10 * S)))
        zs = [lo] + [lo + (hi - lo) * (k + strng.uniform(-0.25, 0.25)) / (n + 1) for k in range(1, n + 1)] + [hi]
        offs = [0.0] + [-STRATA_DEPTH if k % 2 else 0.0 for k in range(1, n)] + [0.0]
        bands[ai] = list(zip(zs, zs[1:], offs))
        for p in (A["pts"][0], A["pts"][-1]):
            heights[p] |= set(zs[1:-1])
    # the map's edge, split where arcs end on it; each stretch takes the label next to it inside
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
    def wall(p, q, z0, z1, dp=(0.0, 0.0), dq=(0.0, 0.0)):
        """Vertical face p-q from z0 to z1, split at the heights met at its corners."""
        return tuple([V(p, z0, dp), V(q, z0, dq)] + [V(q, z, dq) for z in sorted(heights[q]) if z0 < z < z1] +
                     [V(q, z1, dq), V(p, z1, dp)] + [V(p, z, dp) for z in sorted(heights[p], reverse=True) if z0 < z < z1])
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
    for ai, A in enumerate(arcs):       # walls: per arc segment and strata band
        lo, hi = sorted((H[A["pair"][0]], H[A["pair"][1]]))
        P = A["pts"]
        if ai in bands:                 # which side of the arc is the lower label
            (ax, ay), (bx, by) = node_xy(P[0]), node_xy(P[1])
            l = math.hypot(bx - ax, by - ay)
            i, j = cell_at((ax + bx) / 2 - (by - ay) / l * 1.5 * CELL, (ay + by) / 2 + (bx - ax) / l * 1.5 * CELL)
            A["low"] = 1.0 if H[L[j][i]] == lo else -1.0
        segs = bands.get(ai, [(lo, hi, 0.0)])
        for k in range(len(P) - 1):
            p, q = P[k], P[k + 1]
            for b, (z0, z1, off) in enumerate(segs):
                dp, dq = shift(A, k, off), shift(A, k + 1, off)
                faces.append(wall(p, q, z0, z1, dp, dq))
                if b + 1 < len(segs) and segs[b + 1][2] != off:        # the ledge at the strata line
                    o2 = segs[b + 1][2]
                    ring = [V(p, z1, dp), V(q, z1, dq), V(q, z1, shift(A, k + 1, o2)), V(p, z1, shift(A, k, o2))]
                    ring = [v for i_, v in enumerate(ring) if v not in ring[:i_]]
                    if len(ring) >= 3:
                        faces.append(tuple(ring))
    tops = label_regions(list(heights), arc_edges + border, edge_pair + border_pair, L)
    faces += [tuple(V(n, H[lab]) for n in tri) for tri, lab in tops]
    faces += [wall(p, q, -AREA, H[lab]) for (p, q), (_, lab) in zip(border, border_pair)]   # the map's sides
    faces.append(tuple(V(p, -AREA) for p, q in reversed(border)))                          # and bottom
    return make_object("Mesas", verts, faces), tops


# ---------- step 5: bridges ----------
def arch_under(s, s0, span, h, depth, crown=1.5 * S):
    """Height of a bridge's underside at s: an arch between the cliffs at s0 and s0 + span."""
    x = min(1.0, max(-1.0, 2 * (s - s0) / span - 1))
    return h - depth + (depth - crown) * math.sqrt(1 - x * x)

def find_bridges(L, height, brng):
    """Spots for arch bridges between two plateau tops of the same height across one gap, the
    cliffs roughly square to it, with room under the arch. Returns (w, h, s0, span, depth, a, u, n):
    width, deck height, where the gap starts and how long it is along the line from a in direction
    u (n: sideways), arch depth."""
    EXT, CROWN, ARCH, CLEAR, TESTS = 3.0 * S, 1.5 * S, 0.35, 2.0 * S, 3000
    STEP = 0.5 * S                      # sampling along a bridge's line
    by_tier = defaultdict(list)         # every other edge cell of every plateau top, per tier
    for c, comp in enumerate(patches(L, lambda a, b: a > 0 and a == b)):
        k = L[comp[0][1]][comp[0][0]]
        for a, b in comp:
            if (a + b) % 2 == 0 and any(L[y][x] < k for x, y in neighbours4(a, b)):
                by_tier[k].append((c, cell_center(a, b)))
    smin, smax = sorted(BRIDGE_SPAN)
    pairs = [(p[1], q[1], H[k]) for k, cells in by_tier.items() for x, p in enumerate(cells) for q in cells[x + 1:]
             if p[0] != q[0] and smin <= math.dist(p[1], q[1]) <= smax + 2 * SIMPLIFY]
    brng.shuffle(pairs)

    def gap(a, u, length, h):
        """Along a line from a (direction u): the one gap in the top at height h, as (start, end,
        heights in between), or None."""
        n = int(length / STEP) + 1
        hs = [height(a[0] + u[0] * i * STEP, a[1] + u[1] * i * STEP) for i in range(n)]
        low = [z < h - 0.01 for z in hs]
        if low[0] or low[-1] or not any(low):
            return None
        i0 = low.index(True); i1 = n - 1 - low[::-1].index(True)
        if not all(low[i0:i1 + 1]):
            return None
        def edge(s_top, s_low):         # bisect the exact cliff edge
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
        lines = []                      # the gap along the middle and both sides of the bridge
        for off in (0.0, -w / 2, w / 2):
            g = gap(at(-EXT * 2, off), u, d + EXT * 4, h)
            if g is None:
                break
            lines.append((g[0] - EXT * 2, g[1] - EXT * 2, g[2]))
        if len(lines) < 3:
            continue
        c0, c1 = lines[0][0], lines[0][1]
        if any(abs(l[0] - c0) > max(1.5 * S, w / 2) or abs(l[1] - c1) > max(1.5 * S, w / 2) for l in lines):
            continue                    # the cliffs are too slanted to the bridge
        s0, s1 = min(l[0] for l in lines), max(l[1] for l in lines)   # arch feet in the rock
        span = s1 - s0
        if not smin <= span <= smax:
            continue
        if any(abs(height(*at(s, off)) - h) > 0.01         # the deck's ends rest on the tops
               for s in (s0 - EXT, s0 - EXT / 2, s1 + EXT / 2, s1 + EXT) for off in (0.0, -w / 2, w / 2)):
            continue
        depth = max(CROWN + 1.0 * S, min(ARCH * span, h - 2.0 * S))
        lo_s, hi_s = max(l[0] for l in lines) + STEP, min(l[1] for l in lines) - STEP
        if any(lo_s <= l[0] + STEP / 2 + i * STEP <= hi_s and z > arch_under(l[0] + STEP / 2 + i * STEP, s0, span, h, depth, CROWN) - CLEAR
               for l in lines for i, z in enumerate(l[2])):
            continue                    # no room under the arch
        p0, p1 = at(s0 - EXT, 0), at(s1 + EXT, 0)
        if any(seg_dist(p0, p1, q0, q1) < (w + ww) / 2 + 4.0 * S for q0, q1, ww, _ in found):
            continue                    # keep bridges apart
        found.append((p0, p1, w, (w, h, s0, span, depth, a, u, n)))
    return [f[3] for f in found]

def add_bridges(height, L):
    """Stone arch bridges, one object: a flat deck level with the tops (its ends lie 3 m onto
    them), an arched underside, and a narrower waist at a random ring."""
    if BRIDGES <= 0:
        return None
    brng = random.Random(SEED * 104729 + 7)
    EXT, NSEG = 3.0 * S, 8
    bridges = find_bridges(L, height, brng)
    if not bridges:
        return None
    verts, faces = [], []
    for w, h, s0, span, depth, a, u, n in bridges:
        # side profile (s along the bridge, z): deck, then the arch back, through the waist ring at sp
        sp = s0 + span * brng.uniform(0.3, 0.7)
        w_mid = min(w, max(1.5 * S, w * brng.uniform(0.5, 0.7)))
        lo_s, hi_s = s0 - EXT, s0 + span + EXT
        arch = [s0 + span / 2 * (1 + math.cos(math.pi * i / NSEG)) for i in range(NSEG + 1)]
        arch = sorted([q for q in arch if abs(q - sp) > 0.3 * S] + [sp], reverse=True)
        prof = [(lo_s, h), (sp, h), (hi_s, h), (hi_s, h - depth)] + \
               [(q, arch_under(q, s0, span, h, depth)) for q in arch] + [(lo_s, h - depth)]
        m = len(prof); ia = 4 + arch.index(sp)
        def width(s):                   # full at the deck ends, narrowest at the ring
            t = (s - lo_s) / (sp - lo_s) if s <= sp else (hi_s - s) / (hi_s - sp)
            return w_mid + (w - w_mid) * (1 - max(0.0, min(1.0, t)))
        base = len(verts)
        for side in (-1, 1):
            for s, z in prof:
                hw = side * width(s) / 2
                verts.append((a[0] + u[0] * s + n[0] * hw, a[1] + u[1] * s + n[1] * hw, z))
        for part in (list(range(1, ia + 1)), list(range(ia, m)) + [0, 1]):   # each side: two faces
            faces.append(tuple(base + i for i in part))
            faces.append(tuple(base + m + i for i in reversed(part)))
        faces += [(base + i, base + m + i, base + m + (i + 1) % m, base + (i + 1) % m) for i in range(m)]
    obj = make_object("Bridges", verts, faces, merge=True)
    print(f"Bridges: {len(bridges)} bridges, {len(obj.data.polygons)} triangles.")
    return obj


# ---------- step 6: water ----------
def open_fall_feet(obj, deep):
    """Cut the water surface away exactly under each waterfall (from the mouth out to the fall's
    front, `deep` wide) so the fall runs into the lake. Only faces are removed."""
    bm = bmesh.new(); bm.from_mesh(obj.data)
    for M1, M2, v, lo, hi in FALLS:
        zs = H[lo] + deep
        along = (M2 - M1) / np.linalg.norm(M2 - M1); length = float(np.linalg.norm(M2 - M1))
        def local(co):
            d = np.array(co[:2]) - M1
            return float(np.dot(d, along)), float(np.dot(d, v))
        def surface():                  # up-facing water faces overlapping the hole's bounds
            out = []
            for f in bm.faces:
                if f.normal.z > 0.9 and all(abs(w.co.z - zs) < 1e-4 for w in f.verts):
                    a, d = zip(*(local(w.co) for w in f.verts))
                    if max(a) > 1e-3 and min(a) < length - 1e-3 and max(d) > 1e-3 and min(d) < deep - 1e-3:
                        out.append(f)
            return out
        for point, normal in ((M1, along), (M2, along), (M1 + v * deep, v), (M1, v)):
            fs = surface()
            geom = list(fs) + list({e for f in fs for e in f.edges}) + list({w for f in fs for w in f.verts})
            bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6, plane_co=(float(point[0]), float(point[1]), zs),
                                   plane_no=(float(normal[0]), float(normal[1]), 0.0))
        def in_hole(f):
            a, d = local(f.calc_center_median())
            return 0 < a < length and 0 < d < deep
        bmesh.ops.delete(bm, geom=[f for f in surface() if in_hole(f)], context='FACES_ONLY')
    bm.to_mesh(obj.data); bm.free(); obj.data.update()

def add_water(tops, summits):
    """One closed object "Water": every lake and channel filled to WATER_LEVEL of its depth
    (bottom on the floor, sides on the walls, islands left out; open along the map's edge so tiles'
    water joins, and open into each waterfall). Each waterfall is a slab as thick as the water,
    curling over the lip in 6 vertices and plunging down to the water below. The tops of the
    `summits` water labels get `spring`, the waterfalls' faces `lip`."""
    deep = WATER_LEVEL * LAKE_DEPTH
    verts, faces, spring, lips = [], [], [], []
    def V(x, y, z):
        verts.append((float(x), float(y), float(z))); return len(verts) - 1
    by = defaultdict(list)
    for tri, lab in tops:
        if lab in WATER:
            P = [node_xy(n) for n in tri]
            if (P[1][0] - P[0][0]) * (P[2][1] - P[0][1]) - (P[2][0] - P[0][0]) * (P[1][1] - P[0][1]) < 0:
                tri = tri[::-1]          # counter-clockwise
            by[lab].append(tri)
    def at_mouth(lab, a, b):
        """True if the rim edge a-b of water `lab` lies along the mouth of a fall it feeds."""
        for M1, M2, v, lo, hi in FALLS:
            if hi != lab:
                continue
            e = M2 - M1; el = float(np.dot(e, e))
            def on(p):
                p = np.array(p); t = float(np.dot(p - M1, e)) / el
                return -1e-6 <= t <= 1 + 1e-6 and np.linalg.norm(M1 + e * t - p) < 1e-3
            if on(node_xy(a)) and on(node_xy(b)):
                return True
        return False
    def on_map_edge(a, b):
        (a, b) = node_xy(a), node_xy(b)
        return any(abs(abs(a[ax]) - HALF) < 1e-6 and abs(abs(b[ax]) - HALF) < 1e-6 and a[ax] * b[ax] > 0 for ax in (0, 1))
    for lab, tris in by.items():
        count = Counter(frozenset(ed) for t in tris for ed in zip(t, t[1:] + t[:1]))
        top, bot = {}, {}
        for n in {n for t in tris for n in t}:
            top[n], bot[n] = V(*node_xy(n), H[lab] + deep), V(*node_xy(n), H[lab])
        for t in tris:
            faces.append(tuple(top[n] for n in t)); faces.append(tuple(bot[n] for n in t[::-1]))
            spring += [float(lab in summits), 0.0]
        rim = [(a, b) for t in tris for a, b in zip(t, t[1:] + t[:1]) if count[frozenset((a, b))] == 1]
        for a, b in rim:
            if not on_map_edge(a, b) and not at_mouth(lab, a, b):
                faces.append((bot[a], bot[b], top[b], top[a])); spring.append(0.0)
    lips = [-1e4] * len(faces)
    for M1, M2, v, lo, hi in FALLS:     # waterfalls: the profile across the lip, swept along it
        lip = H[hi]                     # the notch floor, at the wall's new top
        prof = [(0.0, H[lo] + deep), (deep, H[lo] + deep)] + \
               [(deep * math.cos(a), lip + deep * math.sin(a)) for a in np.linspace(0, math.pi / 2, 6)]
        prof[-1] = (0.0, lip + deep)    # on the cliff face, level with the water above
        prof.append((0.0, lip))         # the lake's depth at the cliff: left open below
        ring = [[V(*(M + v * s), z) for s, z in prof] for M in (M1, M2)]
        m = len(prof)
        faces.append(tuple(ring[0][::-1])); faces.append(tuple(ring[1]))
        faces += [(ring[0][i], ring[0][(i + 1) % m], ring[1][(i + 1) % m], ring[1][i]) for i in range(m)
                  if i not in (0, m - 2)]   # (not across the lake's mouth, nor the underside)
        spring += [0.0] * (len(faces) - len(spring)); lips += [lip + deep] * (len(faces) - len(lips))
    if not faces:
        return None
    obj = make_object("Water", verts, faces, attrs={"spring": spring, "lip": lips})
    open_fall_feet(obj, deep)
    print(f"Water: {len(by)} bodies, {len(FALLS)} waterfalls, {len(obj.data.polygons)} triangles.")
    return obj


# ---------- rocks: stubs at cliff feet, rock lake floors ----------
def add_stubs(obj, others):
    """STUBS rock clusters at the foot of cliffs, as if fallen: a tall thin pillar against the
    wall and a few small blocks around it. Mini mesas (4-6 corner outline, flat top) on flat dry
    land, sunk a little into it, added to the Mesas mesh with `rock` = 1."""
    if STUBS <= 0:
        return
    me = obj.data
    land, block = bvh(me), [bvh(o.data) for o in others if o is not None]
    levels = H[:TIERS + 1]
    def top(x, y):
        p = cast_down(land, x, y)[0]
        return None if p is None else p.z
    def ground(x, y):
        """Height of flat land at (x, y), or None (slope, water, bridge, step, lake floor)."""
        p, n, _, d = cast_down(land, x, y)
        if p is None or n.z < 0.999 or min(abs(p.z - h) for h in levels) > 0.01:
            return None
        for b in block:
            q = cast_down(b, x, y)[0]
            if q is not None and q.z > p.z - 1.0 * S:
                return None
        return p.z
    srng = random.Random(SEED * 7919 + 3)
    bm = bmesh.new(); bm.from_mesh(me)
    is_rock = rock_layer(bm)
    def rock(x, y, z, r, h):
        """One mini mesa: an irregular 4-6 corner outline about r wide around (x, y), h tall."""
        n = srng.randint(4, 6)
        cuts = sorted(srng.uniform(0, 2 * math.pi) for _ in range(n))
        while min((cuts[(k + 1) % n] - cuts[k]) % (2 * math.pi) for k in range(n)) < 0.6:
            cuts = sorted(srng.uniform(0, 2 * math.pi) for _ in range(n))
        ring = [(x + r * srng.uniform(0.7, 1.0) * math.cos(t), y + r * srng.uniform(0.7, 1.0) * math.sin(t)) for t in cuts]
        lo = [bm.verts.new((px, py, z - 0.3 * S)) for px, py in ring]
        hi = [bm.verts.new((px, py, z + h)) for px, py in ring]
        for f in [bm.faces.new(lo[::-1]), bm.faces.new(hi)] + \
                 [bm.faces.new((lo[k], lo[(k + 1) % n], hi[(k + 1) % n], hi[k])) for k in range(n)]:
            f[is_rock] = 1
    made, rocks = [], 0
    dirs = [(math.cos(k * math.pi / 6), math.sin(k * math.pi / 6)) for k in range(12)]
    for _ in range(STUBS * 400):
        if len(made) == STUBS:
            break
        x, y = srng.uniform(-HALF, HALF), srng.uniform(-HALF, HALF)
        if any(math.hypot(x - a, y - b) < STUB_SPACING for a, b in made):
            continue
        z = ground(x, y)
        if z is None:
            continue
        r = srng.uniform(*PILLAR_WIDTH) / 2
        # a wall (land 3 m higher) just behind the pillar, open flat land in front for the blocks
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
        while want and tries < 100:                    # small blocks, mostly away from the wall
            tries += 1
            a = math.atan2(-dy, -dx) + srng.uniform(-1.6, 1.6)
            br = srng.uniform(*DEBRIS_SIZE) / 2
            d = r + br * srng.uniform(0.4, 3.0)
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
    """Lake and river beds are rock, not grass: flat faces at a water floor's height get `rock` = 1."""
    floors = {round(H[b], 3) for b in WATER} - {round(h, 3) for i, h in enumerate(H) if i not in WATER}
    bm = bmesh.new(); bm.from_mesh(obj.data)
    is_rock = rock_layer(bm)
    n = 0
    for f in bm.faces:
        if f.normal.z > 0.999 and round(f.verts[0].co.z, 3) in floors:
            f[is_rock] = 1; n += 1
    bm.to_mesh(obj.data); bm.free(); obj.data.update()
    print(f"Lake floors: {n} rock faces.")


# ---------- step 7: grass cards ----------
def add_grass(obj, bridges):
    """One object "Grass": up to GRASS_DENSITY upright square cards per m2 on flat, non-`rock` ground
    at any height (the floor, plateau tops) and on the bridge decks, thinned by Perlin noise into
    dense and scarce patches, each its own quad (UV 0-1) of random size, bottom edge on the
    surface, random heading. A card is dropped if it could come within half a card plus GRASS_MARGIN
    of the surface's edge (cliff foot, shore, deck side) or a rock outline, or if it's inside a
    rock or under something lower than the card is tall."""
    if GRASS_DENSITY <= 0:
        return None
    grng = np.random.default_rng(SEED * 3571 + 11)
    smax = GRASS_SIZE[1]
    reach = smax / 2 + GRASS_MARGIN + 0.05                 # (+ half the outline sample spacing)

    def mesh_arrays(me):
        """Vertices, triangles (vertex indices) and per triangle: rock, area, normal z."""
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
        return co, tri, rock[poly], area, cr[:, 2] / np.maximum(2 * area, 1e-12)

    def welded_edges(co, tri, pick):
        """Edges (xy pairs) of the chosen triangles and how many of them use each (vertices at
        the same place count as one)."""
        uc, ids = np.unique(np.round(co * 1e4).astype(np.int64), axis=0, return_inverse=True)
        t = ids.ravel()[tri[pick]]
        e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        e, used = np.unique(e, axis=0, return_counts=True)
        return (uc[:, :2] / 1e4)[e], used                        # (n, 2, 2), (n,)

    def samples(seg, step=0.1):
        """Points every `step` m along segments (n, 2, 2), ends included."""
        d = seg[:, 1] - seg[:, 0]
        k = np.maximum(1, np.ceil(np.hypot(d[:, 0], d[:, 1]) / step)).astype(int)
        own = np.repeat(np.arange(len(seg)), k + 1)
        first = np.cumsum(k + 1) - (k + 1)
        t = (np.arange(len(own)) - first[own]) / k[own]
        return seg[own, 0] + d[own] * t[:, None]

    def scatter(co, tri, area, pick):
        """Random points on the chosen triangles, GRASS_DENSITY per m2, kept with a Perlin-noise chance."""
        idx = np.flatnonzero(pick)
        if not len(idx):
            return np.empty((0, 3))
        n = grng.poisson(area[idx].sum() * GRASS_DENSITY)
        t = co[tri[grng.choice(idx, n, p=area[idx] / area[idx].sum())]]
        r, s = np.sqrt(grng.random(n))[:, None], grng.random(n)[:, None]
        p = (1 - r) * t[:, 0] + r * (1 - s) * t[:, 1] + r * s * t[:, 2]
        keep = [0.5 + GRASS_CONTRAST * noise.noise(Vector((x / GRASS_PATCH, y / GRASS_PATCH, 3.7))) > grng.random()
                for x, y in p[:, :2].tolist()]
        return p[keep]

    sets = []                                                    # per surface: points, outline samples
    co, tri, rock, area, nz = mesh_arrays(obj.data)
    zmax = np.abs(co[tri][:, :, 2]).max(1)
    ground = (nz > 0.999) & (rock == 0)
    seg, used = welded_edges(co, tri, ground)
    rseg, _ = welded_edges(co, tri, (zmax < 0.5 * S) & (rock == 1))   # rocks standing on the ground
    outline = np.concatenate([seg[used == 1], rseg])
    sets.append((scatter(co, tri, area, ground), samples(outline) if len(outline) else None))
    trees = [bvh(obj.data)]
    if bridges is not None:
        bco, btri, _, barea, bnz = mesh_arrays(bridges.data)
        deck = bnz > 0.999
        seg, used = welded_edges(bco, btri, deck)
        sets.append((scatter(bco, btri, barea, deck), samples(seg[used == 1])))
        trees.append(bvh(bridges.data))

    def blocked(x, y, z):
        """Inside a solid (a rock), or something above within the card's height."""
        for tr in trees:
            loc, nrm, _, dist = tr.ray_cast(Vector((x, y, z + 0.02)), Vector((0, 0, 1)))
            if loc is not None and (nrm.z > 0 or dist < smax + GRASS_MARGIN):
                return True
        return False

    def near_outline(pts, smp):
        """Which points may lie within reach of an outline sample (a coarse grid of cells `reach`
        wide around the samples); only these need the exact KDTree test."""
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
        edge = None
        if near.any():
            edge = KDTree(max(1, len(smp)))
            for i, (x, y) in enumerate(smp.tolist()):
                edge.insert((x, y, 0.0), i)
            edge.balance()
        for (x, y, z), nr in zip(pts.tolist(), near.tolist()):
            if (not nr or edge.find((x, y, 0.0))[2] >= reach) and not blocked(x, y, z):
                base.append((x, y, z))
    n = len(base)
    if not n:
        print("Grass: no room for any card.")
        return None
    base = np.array(base)
    ang = grng.uniform(0, math.pi, n)
    size = grng.uniform(*GRASS_SIZE, n)[:, None]
    along = np.stack([np.cos(ang), np.sin(ang), np.zeros(n)], 1) * (size / 2)
    up = np.zeros((n, 3)); up[:, 2] = size[:, 0]
    verts = np.stack([base - along, base + along, base + along + up, base - along + up], 1)   # (n, 4, 3)
    me = bpy.data.meshes.new("Grass")
    me.vertices.add(4 * n); me.vertices.foreach_set('co', verts.ravel())
    me.loops.add(4 * n); me.loops.foreach_set('vertex_index', np.arange(4 * n))
    me.polygons.add(n); me.polygons.foreach_set('loop_start', np.arange(n) * 4)
    if hasattr(me.polygons[0], 'loop_total') and not me.polygons[0].is_property_readonly('loop_total'):
        me.polygons.foreach_set('loop_total', np.full(n, 4))
    me.update(calc_edges=True)
    me.uv_layers.new(name="UVMap").data.foreach_set('uv', np.tile([0, 0, 1, 0, 1, 1, 0, 1], n).astype(np.float32))
    print(f"Grass: {n} cards.")
    return link_object("Grass", me)


def generate():
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    L = build_labels(build_field())
    arcs = trace_arcs(L)
    comps, outer = patch_sides(arcs, L)
    simplify_arcs(arcs)
    lakes = add_lakes(arcs, L, comps, outer)
    add_rivers(arcs, lakes)
    obj, tops = build_mesh(arcs, L)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True); bpy.context.view_layer.objects.active = obj
    print(f"Mesas: {len(arcs)} outline arcs, {len(obj.data.polygons)} triangles.")
    mark_lake_floors(obj)
    bridges = add_bridges(heightfield(obj.data), L)
    water = add_water(tops, {b for k, b in lakes if k})
    add_stubs(obj, [bridges, water])
    add_grass(obj, bridges)

generate()
