# Tunnels: a maze of blocky tunnels through the whole cube (every tile), run by world.py once all
#   the tiles are made. Doorways at the foot of the mesa cliffs (framed by rough blocks, boulders
#   fallen around them) lead down a ramp into a 3D lattice of corridors (flat runs, gentle ramps
#   between levels; now and then a stretch of wide, tall corridor) winding from just under the ground
#   to near the cube's bottom, from tile to tile. Junctions open into rooms of a dozen styles (pillar
#   halls, chimneys, chasms with bridges, terraces, domes, caves, galleries, platforming rooms...),
#   a few huge halls (stepped mounds, pillars, hanging blocks) and two caverns, worlds of their own
#   (stepped hills, hanging ceiling, giant pillars, mesas, floating islands linked by stepping slabs).
#   Here and there they open onto the cube's outer sides, behind the rim waterfall. Some dead ends
#   drop down shafts, holes in floors fall straight into what lies below: one-way shortcuts; every
#   place can still be walked back from. Small rocks litter the floors, keeping the way clear.
#   1. heightfield of the land (the tops of every "Mesas n"): rock kept over the tunnels near it.
#   2. network: caverns and halls, then seeds (doorways, outer openings, hall doors) grown into a
#      maze on the lattice, each corridor in its own space (an occupancy grid); joined into one
#      network; every dead end looped back into it (or trimmed); rooms at junctions; the drops;
#      ramps in a row merged into one long ramp.
#   3. dig: corridors, rooms and halls as boxes (dug or solid) in a sparse grid of 1 m voxels, the
#      caverns' ground and ceiling as heightfields; then the holes; the faces between dug and solid
#      voxels merged into rectangles. The ramps are 4 quads each, sewn to the voxel corridors at
#      their ends; T-junctions split everywhere (watertight). Rocks and doorway frames are loose
#      blocks on top (`rock` = 1).
#   4. "Tunnels n" per tile (normals inward, textured like texture_apply.py); each "Mesas n" loses its
#      side walls between tiles and gets its doorways and openings cut (boolean), sewn to the tunnels.
# Usage: unused for now (world.py no longer runs it). It was run by world.py after append_tiles,
#   with the scene collection active: run("tunnels.py") (the tiles must exist: it cuts their Mesas).

import bpy, bmesh, math, random, heapq, re
import numpy as np
from bisect import bisect_left, bisect_right
from collections import defaultdict
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# ---------------- settings ----------------
SEED          = 1
WIDTH         = (3, 4)      # corridor width in m, each corridor one of them
HEIGHT        = 4.0         # corridor height
BIG, BIG_HEIGHT = 8, 8.0    # wide corridors: this wide and tall,
WIDEN, NARROW = 0.03, 0.12  #   a route widening at a new junction this often, back to normal this often
SLOPE         = 0.25        # the doorways' ramps rise this much per m (14 degrees)
G             = 32.0        # lattice: corridors run along lines this far apart,
D             = 16.0        #   on levels this far apart (a ramp between two levels runs 2 G - 4 m),
TOP           = 32.0        #   the first level this deep under the ground,
BOTTOM        = 48.0        #   the last at least this far above the cube's bottom,
SIDE          = 24.0        #   the lines at least this far from the cube's sides
COVER         = 8.0         # rock kept over a tunnel near the land (and 4 m around it)
LENGTH        = 60000.0     # corridors grown from the seeds (m), before they are joined into one network
NEWEST        = 0.5         # grow from the newest corridor end this often (long winding ways), else any (bushy)
STRAIGHT      = 4.0         # weight of going on the same way: same direction, flat or same slope (else 1)
DOWN, UP      = 1.2, 0.4    # weights of a ramp down, up (times the above)
FLIP          = 0.1         #   and of turning a way down into a way up or back (saw-tooth ramps)
LOOPS         = 0.3         # weight of a corridor joining its own network (a loop) instead of new ground
ROOMS         = 0.55        # share of the junctions opening into a room, of these styles (weights):
STYLES        = dict(plain=1.0, pillars=1.0, chimney=0.7, chasm=1.0, terraces=1.0, rubble=1.0, niches=0.8,
                     cross=0.8, dome=1.0, cave=1.2, gallery=0.8, parkour=0.7)
ROOM_SIZE     = (8, 24)     #   plain rooms this wide (x and y),
ROOM_HEIGHT   = (6, 12)     #   this tall
HOLES         = (150, 150)  # holes in room and hall floors, in corridor floors (a ledge kept beside),
HOLE_SIZE     = (3, 6)      #   this wide, straight down into what lies below,
HOLE_DEPTH    = 160         #   at most this far (m)
MOUTHS        = 8           # doorways per tile at the foot of cliffs (when there are as many good spots),
MOUTH_SPACING = 96.0        #   at least this far apart
OPENINGS      = 8           # openings on the cube's outer sides
DROPS         = 60          # one-way shafts from a dead end down into a corridor,
DROP_LEVELS   = (2, 12)     #   this many levels down
HALLS         = 5           # huge halls, from mid-depth to near the bottom:
HALL_SIZE     = (4, 7)      #   lattice lines across (x and y),
HALL_LEVELS   = (4, 9)      #   levels tall,
HALL_DOORS    = (4, 8)      #   doors at floor level,
BALCONIES     = (2, 5)      #   and high in the walls (you drop in)
MOUNDS        = (3, 7)      # per hall: stepped mounds (1 m steps),
PILLARS       = (6, 14)     #   blocky pillars (full height, stumps or hanging),
PILLAR_SIZE   = (4, 16)
HANGING       = (4, 10)     #   big blocks hanging from the ceiling
HALL_PATHS    = 4           #   balconies at most this many levels up get stepping slabs down to the floor
CAVERNS       = 2           # caverns, a world of their own:
CAVERN_SIZE   = (10, 15)    #   lattice lines across,
CAVERN_LEVELS = (7, 10)     #   levels tall,
CAVERN_DOORS  = (10, 16)    #   doors at floor level,
CAVERN_HIGH   = (6, 10)     #   and up to 5 levels higher, stepping slabs down from each
ROCK_DENSITY  = 0.03        # small rocks per m2 of floor
MOUTH_ROCKS   = (5, 10)     # boulders around each doorway

# ---------- derived ----------
rng = random.Random(SEED)
nrng = np.random.default_rng(SEED)
VX = VZ = 1.0                       # voxel size
CH = (16, 16, 16)                   # voxels per chunk
OCC = (8.0, 8.0, 4.0)               # occupancy cell
HF = 2.0                            # heightfield cell
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
assert G % OCC[0] == 0 and D % OCC[2] == 0 and TOP % OCC[2] == 0

TILES = sorted((o for o in bpy.data.objects if re.fullmatch(r"Mesas \d+", o.name)), key=lambda o: int(o.name.split()[1]))
_bb = np.array([o.matrix_world @ Vector(c) for o in TILES for c in o.bound_box])
X0, Y0, ZB = (round(v) for v in _bb.min(0))         # the cube
X1, Y1 = (round(v) for v in _bb.max(0)[:2])
SIZE = max(o.dimensions.x for o in TILES)           # a tile
LX0, LY0 = X0 + SIDE + 0.5, Y0 + SIDE + 0.5         # first lattice lines (corridors span c-1.5 .. c-1.5+w)
NI, NJ = int((X1 - SIDE - 2.5 - LX0) // G) + 1, int((Y1 - SIDE - 2.5 - LY0) // G) + 1
NK = int((-TOP - ZB - BOTTOM) // D) + 1
O = (LX0 - OCC[0] / 2, LY0 - OCC[1] / 2, -TOP)      # occupancy grid origin: lattice nodes at cell centres

def cx(i): return LX0 + G * i
def cy(j): return LY0 + G * j
def lz(k): return -TOP - D * k


# ---------- boxes and the occupancy grid ----------
# A box is (x0, y0, z0, x1, y1, z1) in world space. Every corridor claims the occupancy cells it
# touches (1 m around it): no other may use them, but for the nodes at its ends.
def tall(w): return BIG_HEIGHT if w >= BIG else HEIGHT

def corridor(axis, t0, t1, c, w, z0, z1=None):
    """Box along `axis` (0 x, 1 y) from t0 to t1 (any order), across [c-1.5, c-1.5+w], floor z0."""
    lo, hi, z1 = min(t0, t1), max(t0, t1), z0 + tall(w) if z1 is None else z1
    return (lo, c - 1.5, z0, hi, c - 1.5 + w, z1) if axis == 0 else (c - 1.5, lo, z0, c - 1.5 + w, hi, z1)

# A ramp is (axis, sg, t0, t1, c, w, z0, z1): from t0 to t1 (sg: the way along axis), across like a
# corridor, its floor from z0 to z1. Its ends are open, against voxel corridors of the same section.
def hull(r):
    """Boxes around a ramp, 1 m long each: its space, for the occupancy and the cover over it."""
    axis, sg, t0, t1, c, w, z0, z1 = r
    n = round(abs(t1 - t0))
    zs = [z0 + (z1 - z0) * s / n for s in range(n + 1)]
    return [corridor(axis, t0 + sg * s, t0 + sg * (s + 1), c, w, min(zs[s], zs[s + 1]), max(zs[s], zs[s + 1]) + tall(w)) for s in range(n)]

def ramp_ghosts(r):
    """A voxel slab against each end: the corridors there stay open (no face)."""
    axis, sg, t0, t1, c, w, z0, z1 = r
    return [corridor(axis, t0, t0 + sg, c, w, z0), corridor(axis, t1 - sg, t1, c, w, z1)]

def box_cells(b, m=1.0):
    r = [range(math.floor((b[a] - m - O[a]) / OCC[a]), math.floor((b[a + 3] + m - O[a]) / OCC[a] - 1e-9) + 1) for a in range(3)]
    return {(x, y, z) for x in r[0] for y in r[1] for z in r[2]}

widths = {}             # node -> corridor width of its route (its corridors and its own box)

def node_box(n, w=None):
    i, j, k = n
    w = w or widths.get(n, max(WIDTH))
    return (cx(i) - 1.5, cy(j) - 1.5, lz(k), cx(i) - 1.5 + w, cy(j) - 1.5 + w, lz(k) + tall(w))

def shift_cells(cells, n):
    """Cells moved from node (0, 0, 0) to node n (lattice nodes sit on occupancy cells)."""
    a, b, c = (n[0] * int(G / OCC[0]), n[1] * int(G / OCC[1]), -n[2] * int(D / OCC[2]))
    return {(x + a, y + b, z + c) for x, y, z in cells}

_NODE = {}
def node_cells(n, w=None):
    """A node's cells (its box `w` wide, else its own width): the same for every node, cached."""
    w = w or widths.get(n, max(WIDTH))
    if w not in _NODE: _NODE[w] = box_cells(node_box((0, 0, 0), w))
    return shift_cells(_NODE[w], n)

def in_lattice(n): return 0 <= n[0] < NI and 0 <= n[1] < NJ and 0 <= n[2] < NK

def lattice_edge(top, kind, di, w, own=True):
    """Edge 'h' (flat, one line further) or 's' (a ramp down a level, two lines further, between
    the two nodes' boxes, no wider than them; `own`: as wide as the nodes there, else w) from node
    `top` along DIRS[di]: (its other end, its boxes, its ramps)."""
    i, j, k = top
    dx, dy = DIRS[di]
    axis, sg = (0, dx) if dx else (1, dy)
    t, c = (cx(i), cy(j)) if axis == 0 else (cy(j), cx(i))
    if kind == 'h':
        end = (i + dx, j + dy, k)
        wa, wb = (widths.get(top, w), widths.get(end, w)) if own else (w, w)
        return end, [corridor(axis, t, t + sg * G, c, min(w, wa, wb), lz(k))], []
    end = (i + 2 * dx, j + 2 * dy, k + 1)
    wa, wb = (widths.get(top, w), widths.get(end, w)) if own else (w, w)
    t0, t1 = t - 1.5 + (wa if sg > 0 else 0), t + sg * 2 * G - 1.5 + (0 if sg > 0 else wb)
    return end, [], [(axis, sg, t0, t1, c, min(w, wa, wb), lz(k), lz(k + 1))]

_PATTERNS = {}
def edge_cells(top, kind, di, w):
    """The cells of a lattice edge w wide, but its ends' (the same for every node: cached)."""
    if (kind, di, w) not in _PATTERNS:
        o = (0, 0, 0)
        end, boxes, ramps = lattice_edge(o, kind, di, w, own=False)
        boxes += [b for r in ramps for b in hull(r)]
        _PATTERNS[kind, di, w] = set().union(*map(box_cells, boxes)) - node_cells(o, w) - node_cells(end, w)
    return shift_cells(_PATTERNS[kind, di, w], top)


# ---------- step 1: heightfield ----------
def heightfield():
    """Top of the land per HF cell (world z of the highest upward face), and the lowest of it
    within 4 m: the ceiling allowed there is that minus COVER."""
    nx, ny = int(math.ceil((X1 - X0) / HF)), int(math.ceil((Y1 - Y0) / HF))
    hf = np.full((ny, nx), -1e9)
    gx, gy = X0 + (np.arange(nx) + 0.5) * HF, Y0 + (np.arange(ny) + 0.5) * HF
    for o in TILES:
        me = o.data
        me.calc_loop_triangles()
        co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3) @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3]
        tri = np.empty(len(me.loop_triangles) * 3, int); me.loop_triangles.foreach_get('vertices', tri)
        P = co[tri.reshape(-1, 3)]
        n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        for (a, b, c) in P[n[:, 2] > 0.5 * np.linalg.norm(n, axis=1)]:
            i0, i1 = np.searchsorted(gx, min(a[0], b[0], c[0]) - 0.01), np.searchsorted(gx, max(a[0], b[0], c[0]) + 0.01)
            j0, j1 = np.searchsorted(gy, min(a[1], b[1], c[1]) - 0.01), np.searchsorted(gy, max(a[1], b[1], c[1]) + 0.01)
            if i0 >= i1 or j0 >= j1:
                continue
            X, Y = np.meshgrid(gx[i0:i1], gy[j0:j1])
            def side(p, q):
                return (q[0] - p[0]) * (Y - p[1]) - (q[1] - p[1]) * (X - p[0])
            s = np.stack([side(a, b), side(b, c), side(c, a)])
            inside = np.all(s >= -0.01 * HF, 0) | np.all(s <= 0.01 * HF, 0)
            sub = hf[j0:j1, i0:i1]
            sub[inside] = np.maximum(sub[inside], min(a[2], b[2], c[2]))
    lo = hf.copy()
    r = int(4 / HF)
    for dj in range(-r, r + 1):
        for di in range(-r, r + 1):
            lo = np.minimum(lo, np.roll(np.roll(hf, dj, 0), di, 1))
    return hf, lo - COVER

def hf_slice(a, b):
    """Index slices of the heightfield cells under a box."""
    return (slice(max(0, int((b[1] - Y0) // HF)), int(math.ceil((b[4] - Y0) / HF))),
            slice(max(0, int((b[0] - X0) // HF)), int(math.ceil((b[3] - X0) / HF))))

def covered(b):
    return LIMIT[hf_slice(LIMIT, b)].min() >= b[5]


# ---------- step 2: the network ----------
nodes = {}              # node -> union-find parent
occ = {}                # occupancy cell -> owner: a node, an edge index, or ('hall', h)
edges = []              # dicts: ends, boxes, cells (+ ghost, cut for doorways and openings); None when dropped
halls = []              # dicts: box, fills, seeds

def find(n):
    while nodes[n] != n:
        nodes[n] = nodes[nodes[n]]; n = nodes[n]
    return n

def free(cells, own=()):
    """No cell taken, but by `own` (the owners allowed: nodes, edge indices)."""
    return not any(c in occ and occ[c] not in own for c in cells)

def add_node(n, w):
    nodes[n], widths[n] = n, w
    for c in node_cells(n): occ.setdefault(c, n)

def remove_edge(ei):
    for c in edges[ei]['cells']:
        if occ.get(c) == ei: del occ[c]
    edges[ei] = None

def remove_node(n):
    for c in node_cells(n):
        if occ.get(c) == n: del occ[c]
    del nodes[n], widths[n]

def incident():
    inc = defaultdict(set)
    for ei, e in enumerate(edges):
        if e:
            for n in e['ends']: inc[n].add(ei)
    return inc

def add_edge(ends, boxes, cells, **kw):
    for c in cells: occ.setdefault(c, len(edges))
    edges.append(dict(ends=ends, boxes=boxes, cells=cells, **kw))
    if len(ends) == 2:
        nodes[find(ends[0])] = find(ends[1])

def moves(A, last=None):
    """Candidate edges from A: (weight, edge top, kind, direction, new end, way); the way is
    (travel direction, 'h' / 'down' / 'up'), and going on the `last` way is favoured."""
    i, j, k = A
    for t, (dx, dy) in enumerate(DIRS):
        up = (i + 2 * dx, j + 2 * dy, k - 1)
        for wgt, top, kind, di, new, sense in ((1.0, A, 'h', t, (i + dx, j + dy, k), 'h'),
                                               (DOWN, A, 's', t, (i + 2 * dx, j + 2 * dy, k + 1), 'down'),
                                               (UP, up, 's', DIRS.index((-dx, -dy)), up, 'up')):
            if last == (t, sense): wgt *= STRAIGHT
            elif last and {last[1], sense} == {'down', 'up'}: wgt *= FLIP
            yield wgt, top, kind, di, new, (t, sense)

def check(A, top, kind, di, new, w):
    """The cells of an edge w wide from A to new (top: its upper end), or None if its space (or
    new's, w wide) is taken."""
    if not in_lattice(new):
        return None
    cells = edge_cells(top, kind, di, w)
    if not free(cells, (A, new)) or (new not in nodes and not free(node_cells(new, w), (A,))):
        return None
    return cells

def seed(n, w, boxes, cells, **kw):
    """A seed's own corridor (a doorway, opening, hall door; w wide) ending at lattice node n;
    False if its space is taken."""
    if not in_lattice(n) or not free(cells, (n,)) or (n not in nodes and not free(node_cells(n, w))) or widths.get(n, w) < w:
        return False
    if n not in nodes:
        add_node(n, w)
    add_edge((n,), boxes, cells, **kw)
    return True

def clear_of(r, rects, gap=0):
    """xy rect r (x0, y0, x1, y1) more than gap away from all of rects."""
    return not any(r[0] < k[2] + gap and k[0] < r[2] + gap and r[1] < k[3] + gap and k[1] < r[3] + gap for k in rects)

def slab_walk(bounds, x, y, d, z, dz, stop, put, placed):
    """Floating slabs (platforming: 1 m thick, 2-3 m across), one hop of 3-4 m and dz (1 m up or
    down) at a time from (x, y) at floor z, way d, turning at the sides of bounds, round what `put`
    refuses and away from the slabs `placed` less than 4 m above or below, until stop(x, y, z).
    Returns the last slab's centre and top, or None."""
    last = None
    while True:
        z += dz
        heads = [d, (d[1], -d[0]), (-d[1], d[0])]
        if rng.random() < 0.2: heads[0], heads[1] = heads[1], heads[0]
        for h in heads:
            hop, s = rng.uniform(3.0, 4.0), rng.choice((2, 3))
            nx, ny = x + h[0] * hop, y + h[1] * hop
            b = (round(nx - s / 2), round(ny - s / 2), z - 1, round(nx - s / 2) + s, round(ny - s / 2) + s, z)
            if not (bounds[0] <= b[0] and b[3] <= bounds[2] and bounds[1] <= b[1] and b[4] <= bounds[3]):
                continue
            if any(b[0] < p[3] and p[0] < b[3] and b[1] < p[4] and p[1] < b[4] and abs(p[5] - z) < 4 for p in placed):
                continue
            if stop(nx, ny, z):
                return last
            if put(b):
                break
        else:
            return last
        placed.append(b); x, y, d, last = nx, ny, h, (nx, ny, z)

def slab_line(a, b, put):
    """Floating slabs between two platforms' edges a and b ((x, y, top z) each): hops of at most
    3.6 m, 1 m up or down. False if too steep."""
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(math.ceil(d / 3.6), abs(round(b[2] - a[2])) + 1)
    if n > 1 and d / n < 2.6:
        return False
    for i in range(1, n):
        f, s = i / n, rng.choice((2, 3))
        x, y, zt = round(a[0] + (b[0] - a[0]) * f - s / 2), round(a[1] + (b[1] - a[1]) * f - s / 2), round(a[2] + (b[2] - a[2]) * f)
        put((x, y, zt - 1, x + s, y + s, zt))
    return True

def ledges(r, z0, z1, inside, put):
    """Ledges (1 m thick, 2 m deep, 3 m long) round the rect r, against its walls inside or its sides
    outside, each one hop (3-4 m) further round and 1 m higher, from z0 up to z1 (round what `put`
    refuses). Returns the last one and its wall's outward way."""
    x0, y0, x1, y1 = r
    Lx, Ly = x1 - x0, y1 - y0
    P, L, D = 2 * (Lx + Ly), 3, 2
    s, z, last = rng.uniform(0, P), z0, None
    def at(u):
        if u < Lx:
            a = min(x0 + u, x1 - L); return ((a, y0, a + L, y0 + D) if inside else (a, y0 - D, a + L, y0)), (0, -1)
        if u < Lx + Ly:
            a = min(y0 + u - Lx, y1 - L); return ((x1 - D, a, x1, a + L) if inside else (x1, a, x1 + D, a + L)), (1, 0)
        if u < 2 * Lx + Ly:
            a = max(x1 - (u - Lx - Ly), x0 + L); return ((a - L, y1 - D, a, y1) if inside else (a - L, y1, a, y1 + D)), (0, 1)
        a = max(y1 - (u - 2 * Lx - Ly), y0 + L); return ((x0, a - L, x0 + D, a) if inside else (x0 - D, a - L, x0, a)), (-1, 0)
    while z <= z1:
        s += rng.uniform(3.0, 4.0)
        for _ in range(int(P)):
            q, side = at(s % P)
            b = (round(q[0]), round(q[1]), z - 1, round(q[2]), round(q[3]), z)
            if put(b):
                last = (b, side); break
            s += 1.0
        z += 1
    return last

def place_hall(size, levels, depth, below=0):
    """A lattice-aligned box `size` lines across (x and y), `levels` tall, its floor at the level
    depth() (and `below` m lower), its cells reserved: (hall, i0, j0, n, m, kf, kt) or None."""
    for _ in range(100):
        n, m = rng.randint(*size), rng.randint(*size)
        kf = int(depth() * (NK - 1))
        kt = kf - rng.randint(*levels) + 1
        if NI - n - 2 < 2 or NJ - m - 2 < 2:
            return None
        i0, j0 = rng.randint(2, NI - n - 2), rng.randint(2, NJ - m - 2)
        box = (cx(i0) - 5.5, cy(j0) - 5.5, lz(kf) - below, cx(i0 + n - 1) + 6.5, cy(j0 + m - 1) + 6.5, lz(kt) + HEIGHT + 8)
        res = box_cells(box, 4.0)
        if kt >= 1 and free(res):
            for c in res: occ[c] = ('hall', len(halls))
            hall = dict(box=box, fills=[], res=res, floor=lz(kf), keep=[], placed=[])
            halls.append(hall)
            return hall, i0, j0, n, m, kf, kt
    return None

def hall_put(hall):
    def put(b):
        hall['fills'].append(b); hall['keep'].append((b[0] - 2, b[1] - 2, b[3] + 2, b[4] + 2))
        return True
    return put

def hall_doors(hall, i0, j0, n, m, kf, kt, floor, high, top, paths, ground, big=0.0):
    """Doors from the node just outside a wall to 1 m into the hall: `floor` of them on its floor
    (kept clear 40 m in), `high` higher up (levels top .. kf - 1); those at most `paths` levels up
    get stepping slabs down to the ground. A floor door is BIG wide this often."""
    box = hall['box']
    doors = []
    for k in range(max(kt, top), kf + 1):
        for j in range(j0, j0 + m):
            doors += [((i0 - 1, j, k), 0, -1, j), ((i0 + n, j, k), 0, 1, j)]
        for i in range(i0, i0 + n):
            doors += [((i, j0 - 1, k), 1, -1, i), ((i, j0 + m, k), 1, 1, i)]
    rng.shuffle(doors)
    bounds = (box[0] + 3, box[1] + 3, box[3] - 3, box[4] - 3)
    for nd, axis, side, line in doors:
        if (nd[2] == kf and floor <= 0) or (nd[2] != kf and high <= 0):
            continue
        c = cy(line) if axis == 0 else cx(line)
        t = cx(nd[0]) if axis == 0 else cy(nd[1])
        wall = box[axis] if side < 0 else box[axis + 3]
        w = BIG if nd[2] == kf and rng.random() < big else rng.choice(WIDTH)
        b = corridor(axis, t, wall - side, c, w, lz(nd[2]))
        if not seed(nd, w, [b], box_cells(b) - node_cells(nd) - hall['res']):
            continue
        p, d = [0.0, 0.0], [0, 0]
        p[axis], p[1 - axis], d[axis] = wall - side, c - 1.5 + w / 2, -side
        if nd[2] == kf:
            floor -= 1
            lane = corridor(axis, wall - side, wall - side * 40, c - 4, w + 8, 0)
            hall['keep'].append((lane[0], lane[1], lane[3], lane[4]))
        else:
            high -= 1
            if kf - nd[2] <= paths:
                slab_walk(bounds, *p, tuple(d), lz(nd[2]), -1, lambda x, y, z: z <= ground(x, y), hall_put(hall), hall['placed'])

def add_halls():
    """Huge halls, lattice-aligned, from mid-depth to near the bottom; their doors seed the maze."""
    for h in range(HALLS):
        r = place_hall(HALL_SIZE, HALL_LEVELS, lambda: 0.3 + 0.65 * (h + rng.random()) / HALLS)
        if not r:
            continue
        hall, i0, j0, n, m, kf, kt = r
        x0, y0, zf, x1, y1, zc = hall['box']
        hall_doors(hall, i0, j0, n, m, kf, kt, rng.randint(*HALL_DOORS), rng.randint(*BALCONIES), kt, HALL_PATHS, lambda x, y: zf)
        # inside, at least 12 m from the walls, clear of the doors and slabs: stepped mounds, pillars, hanging blocks
        ix0, iy0, ix1, iy1 = int(x0 + 12.5), int(y0 + 12.5), int(x1 - 12.5), int(y1 - 12.5)
        def rect(lo, hi):
            for _ in range(10):
                w, d = rng.randint(lo, hi), rng.randint(lo, hi)
                if ix1 - ix0 <= w or iy1 - iy0 <= d:
                    return None
                x, y = rng.randint(ix0, ix1 - w), rng.randint(iy0, iy1 - d)
                if clear_of((x, y, x + w, y + d), hall['keep']):
                    return x, y, x + w, y + d
        for _ in range(rng.randint(*MOUNDS)):
            r, z = rect(16, 64), 1.0
            while r and r[2] - r[0] > 4 and r[3] - r[1] > 4:
                hall['fills'].append((r[0], r[1], zf, r[2], r[3], zf + z))
                s = [rng.randint(3, 8) for _ in range(4)]
                r, z = (r[0] + s[0], r[1] + s[1], r[2] - s[2], r[3] - s[3]), z + 1.0
                if rng.random() < 0.3:
                    break
        for _ in range(rng.randint(*PILLARS)):
            r = rect(*PILLAR_SIZE)
            if not r: continue
            u = rng.random()
            z0, z1 = (zf, zc) if u < 0.5 else (zf, zf + rng.randint(4, 24)) if u < 0.75 else (zc - rng.randint(8, 40), zc)
            hall['fills'].append((r[0], r[1], z0, r[2], r[3], z1))
        for _ in range(rng.randint(*HANGING)):
            r = rect(8, 40)
            if r: hall['fills'].append((r[0], r[1], zc - rng.randint(4, 24), r[2], r[3], zc))

def fbm(nx, ny, cells=(96, 48, 24)):
    """Smooth value noise over ny x nx 1 m cells, octaves this coarse: about -1 .. 1."""
    out, amp = np.zeros((ny, nx)), 1.0
    for c in cells:
        g = nrng.random((ny // c + 2, nx // c + 2))
        u, v = np.arange(nx) / c, np.arange(ny) / c
        i, j = u.astype(int), v.astype(int)
        su, sv = (u - i) ** 2 * (3 - 2 * (u - i)), ((v - j) ** 2 * (3 - 2 * (v - j)))[:, None]
        a = g[np.ix_(j, i)] * (1 - su) + g[np.ix_(j, i + 1)] * su
        b = g[np.ix_(j + 1, i)] * (1 - su) + g[np.ix_(j + 1, i + 1)] * su
        out += amp * (2 * (a * (1 - sv) + b * sv) - 1)
        amp /= 2
    return np.clip(1.6 * out / (2 - 2 * amp), -1, 1)

def add_caverns():
    """Caverns: huge halls with a ground of stepped hills and dales (1 m steps, walkable all over,
    flat at the walls for the doors), a ceiling hanging in blocks, and in them: giant hourglass
    pillars, mesas (some with stairs), spires with ledges spiralling up, floating islands, linked
    by stepping slabs. Balconies have slabs down to the ground."""
    for v in range(CAVERNS):
        r = place_hall(CAVERN_SIZE, CAVERN_LEVELS, lambda: 0.35 + 0.5 * (v + rng.random()) / CAVERNS, 16)
        if not r:
            continue
        hall, i0, j0, n, m, kf, kt = r
        x0, y0, zb, x1, y1, zc = hall['box']
        nx, ny = round(x1 - x0), round(y1 - y0)
        ax, ay = np.arange(nx), np.arange(ny)
        dist = np.minimum.outer(np.minimum(ay, ny - 1 - ay), np.minimum(ax, nx - 1 - ax))
        def ease(a, b):
            t = np.clip((dist - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)
        def blocky(a, s):                           # a held over s x s m blocks
            return np.kron(a[::s, ::s], np.ones((s, s)))[:ny, :nx]
        f = fbm(nx, ny)
        fl = blocky(np.round((16 + ease(10, 60) * np.where(f < 0, 14, 44) * f) / 3) * 3, 4)   # terraces 3 m apart
        for _ in range(64):                                                          # their sides 1 m steps
            p = np.pad(fl, 4, mode='edge')
            fl = np.minimum(fl, np.minimum.reduce([p[:-8, 4:-4], p[8:, 4:-4], p[4:-4, :-8], p[4:-4, 8:]]) + 1)
        hang = ease(20, 80) * (np.clip(fbm(nx, ny), 0, 1) * 60 + np.clip(fbm(nx, ny, (16, 8)) - 0.3, 0, 1) * 70)
        hang = np.clip(np.minimum(blocky(np.round(hang / 4) * 4, 8), (zc - zb) - fl - 40), 0, None)
        fl, hang = fl.astype(int), hang.astype(int)
        hall['ground'] = (fl, hang)
        def ground(x, y): return zb + fl[min(ny - 1, max(0, int(y - y0))), min(nx - 1, max(0, int(x - x0)))]
        def sub(a, r): return a[int(r[1] - y0):int(r[3] - y0), int(r[0] - x0):int(r[2] - x0)]
        hall_doors(hall, i0, j0, n, m, kf, kt, rng.randint(*CAVERN_DOORS), rng.randint(*CAVERN_HIGH), kf - 5, 5, ground, 0.3)
        fills, put, taken, tops = hall['fills'], hall_put(hall), [], []
        inner = (int(x0) + 30, int(y0) + 30, int(x1) - 30, int(y1) - 30)
        def spot(lo, hi, gap=8):
            for _ in range(40):
                sx, sy = rng.randint(lo, hi), rng.randint(lo, hi)
                if inner[2] - inner[0] <= sx or inner[3] - inner[1] <= sy:
                    return None
                x, y = rng.randint(inner[0], inner[2] - sx), rng.randint(inner[1], inner[3] - sy)
                r = (x, y, x + sx, y + sy)
                if clear_of(r, hall['keep']) and clear_of(r, taken, gap):
                    taken.append(r); return r
        for _ in range(rng.randint(3, 6)):                  # hourglass pillars, ground to ceiling
            r = spot(12, 36)
            if not r: continue
            segs = rng.randint(3, 6)
            zs = np.round(np.linspace(zb, zc, segs + 1))
            for s in range(segs):
                k = 1 - abs(s - (segs - 1) / 2) / ((segs - 1) / 2 + 1)
                i = round(k * rng.uniform(0.1, 0.3) * min(r[2] - r[0], r[3] - r[1]))
                fills.append((r[0] + i, r[1] + i, zs[s], r[2] - i, r[3] - i, zs[s + 1]))
        for _ in range(rng.randint(4, 8)):                  # mesas: stairs up one side, or tiers
            r = spot(20, 56)
            if not r: continue
            T = int(sub(fl, r).max()) + zb + rng.randint(10, 36)
            g0 = ground(r[0], r[1] - 1.5)
            if rng.random() < 0.6 and 0 < T - g0 <= r[2] - r[0]:
                fills.append((*r[:2], zb, *r[2:], T))
                for i in range(1, round(T - g0) + 1):
                    fills.append((r[0] + i - 1, r[1] - 3, zb, r[0] + i, r[1], g0 + i))
                taken.append((r[0], r[1] - 3, r[2], r[1]))
            else:                                       # tiers 4-8 m tall, each a little smaller
                q, z, z1 = r, zb, int(sub(fl, r).max()) + zb + rng.randint(4, 8)
                while q[2] - q[0] > 4 and q[3] - q[1] > 4:
                    top = min(z1, T)
                    fills.append((*q[:2], z, *q[2:], top)); last = q
                    if top >= T: break
                    s = [rng.randint(0, 2) for _ in range(4)]
                    q, z, z1 = (q[0] + s[0], q[1] + s[1], q[2] - s[2], q[3] - s[3]), top, top + rng.randint(4, 8)
                r, T = last, top
            tops.append((r, T))
        for _ in range(rng.randint(1, 3)):                  # spires, ledges round them
            r = spot(6, 10, 14)
            if not r: continue
            g = int(sub(fl, r).max()) + zb
            T = g + rng.randint(30, 60)
            if T > zc - int(sub(hang, r).max()) - 8: continue
            fills.append((*r[:2], zb, *r[2:], T))
            ledges(r, g + 1, T - 1, False, put)
            tops.append((r, T))
        for _ in range(rng.randint(6, 12)):                 # floating islands, narrowing downwards
            r = spot(8, 20, 10)
            if not r: continue
            g = int(sub(fl, r).max()) + zb
            T = g + rng.randint(14, 40)
            if T > zc - int(sub(hang, r).max()) - 8: continue
            q, z = r, T
            while z > g + 6 and q[2] - q[0] >= 2 and q[3] - q[1] >= 2:
                th = rng.randint(2, 3)
                fills.append((*q[:2], z - th, *q[2:], z))
                s = [rng.randint(1, 3) for _ in range(4)]
                q, z = (q[0] + s[0], q[1] + s[1], q[2] - s[2], q[3] - s[3]), z - th
            tops.append((r, T))
        # stepping slabs from every platform to its nearest one (a mesa reached by stairs leads on)
        for r, T in tops:
            mid = ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
            others = sorted((math.hypot((o[0] + o[2]) / 2 - mid[0], (o[1] + o[3]) / 2 - mid[1]), o, U) for o, U in tops if o is not r)
            for _, o, U in others[:1]:
                a = (min(max(mid[0], o[0]), o[2]), min(max(mid[1], o[1]), o[3]))   # o's edge nearest r
                b = (min(max(a[0], r[0]), r[2]), min(max(a[1], r[1]), r[3]))       # r's nearest that
                if math.hypot(a[0] - b[0], a[1] - b[1]) < 80:
                    slab_line((*b, T), (*a, U), put)

def tile_of(x, y):
    return min(TILES, key=lambda o: max(abs(x - o.matrix_world[0][3]), abs(y - o.matrix_world[1][3])))

def add_mouths(bvh, trees):
    """Doorways at the foot of cliffs, where a lattice line meets the cliff square enough (within
    35 degrees), dry flat ground before it and no tree in the way. A flat stretch at ground level,
    then a ramp down to the first level, then flat to the next lattice node. Its frame and
    boulders are made later (doorway_rocks)."""
    made = defaultdict(list)                        # tile -> doorway positions
    cands = []
    for axis in (0, 1):                             # corridor along x (lines of constant y), along y
        for line in range(NJ if axis == 0 else NI):
            c = cy(line) if axis == 0 else cx(line)
            r0 = int((c - 2 - (Y0 if axis == 0 else X0)) // HF)
            p = HFIELD[r0:r0 + 3].min(0) if axis == 0 else HFIELD[:, r0:r0 + 3].min(1)
            ground, high = np.abs(p) < 0.01, p >= HEIGHT + 30
            for sg in (1, -1):
                q = np.arange(len(p))
                ok = np.ones(len(p), bool)
                for d in range(1, 5): ok &= np.roll(ground, sg * d)          # 8 m of ground before
                for d in range(1, 13): ok &= np.roll(high, -sg * d)          # 24 m of mesa after
                cands += [(axis, sg, c, (X0 if axis == 0 else Y0) + (t + 0.5) * HF) for t in q[ok][::2]]
    rng.shuffle(cands)
    tw_axis = lambda axis, t, c, z: Vector((t, c, z) if axis == 0 else (c, t, z))
    for axis, sg, c, tw in cands:
        w = rng.choice(WIDTH)
        lat = (c - 1.5, c - 1.5 + w)
        x, y = (tw, c) if axis == 0 else (c, tw)
        o = tile_of(x, y)
        if len(made[o]) >= MOUTHS or any(math.hypot(x - u, y - v) < MOUTH_SPACING for u, v in made[o]):
            continue
        hits = []
        for l in (lat[0] + 0.05, c + 0.5 * (w - 3), lat[1] - 0.05):
            for z in (0.2, 2.0, HEIGHT - 0.2):
                d = Vector((sg, 0, 0) if axis == 0 else (0, sg, 0))
                loc, nrm, _, _ = bvh[o].ray_cast(tw_axis(axis, tw - sg * 10, l, z), d, 20.0)
                if loc is None or nrm.dot(-d) < math.cos(math.radians(35)):
                    break
                hits.append(loc[axis])
            else:
                continue
            break
        if len(hits) < 9:
            continue
        near, far = min(h * sg for h in hits), max(h * sg for h in hits)
        if far - near > 4:
            continue
        cut = sg * math.ceil(far + 1)                # voxel plane behind the wall: the tunnel starts there
        out = sg * (near - 2)
        appr = corridor(axis, sg * (near - 8), sg * (near - 1), c, w, 0.0)
        a = (min(appr[0], appr[3]) - 1, min(appr[1], appr[4]) - 1, max(appr[0], appr[3]) + 1, max(appr[1], appr[4]) + 1)
        if np.abs(HFIELD[hf_slice(HFIELD, appr)]).max() > 0.01:
            continue
        if len(trees) and np.any((trees[:, 0] < a[2]) & (a[0] < trees[:, 2]) & (trees[:, 1] < a[3]) & (a[1] < trees[:, 3])):
            continue
        flat = corridor(axis, cut, cut + sg * 4, c, w, 0.0)
        end = cut + sg * (4 + TOP / SLOPE)
        ramp = (axis, sg, cut + sg * 4, end, c, w, 0.0, -TOP)
        start = LX0 if axis == 0 else LY0
        n_a = math.ceil((end + 4 - start) / G) if sg > 0 else math.floor((end - 4 - start) / G)   # its box clear of the ramp
        n = (n_a, line_of(axis, c), 0) if axis == 0 else (line_of(axis, c), n_a, 0)
        t_n = start + G * n_a
        boxes = [flat, corridor(axis, end, t_n, c, w, -TOP)]
        if not all(covered(b) for b in boxes[1:] + hull(ramp)):
            continue
        cells = set().union(*map(box_cells, boxes + hull(ramp))) - node_cells(n)
        ghost = corridor(axis, cut - sg, cut, c, w, 0.0)
        cutbox = corridor(axis, out, cut, c, w, 0.0)
        if seed(n, w, boxes, cells, ramps=[ramp], ghost=[ghost], cut=dict(box=cutbox, axis=axis, plane=cut, lat=lat, z=(0.0, HEIGHT)),
                frame=dict(axis=axis, sg=sg, near=near, far=far, lat=lat)):
            made[o].append((x, y))
    return sum(map(len, made.values()))

def line_of(axis, c):
    return round((c - (LY0 if axis == 0 else LX0)) / G)

def add_openings():
    """Openings on the cube's outer sides at random depths: a corridor from the side's nearest
    lattice node to the side."""
    made = 0
    for _ in range(OPENINGS * 30):
        if made >= OPENINGS:
            break
        axis, sg = rng.choice(((0, 1), (0, -1), (1, 1), (1, -1)))        # sg: inwards
        line = rng.randrange(NJ if axis == 0 else NI)
        k = rng.randint(int(NK * 0.1), NK - 1)
        c = cy(line) if axis == 0 else cx(line)
        face = (X0 if sg > 0 else X1) if axis == 0 else (Y0 if sg > 0 else Y1)
        first = 0 if sg > 0 else (NI - 1 if axis == 0 else NJ - 1)
        n = (first, line, k) if axis == 0 else (line, first, k)
        t = cx(n[0]) if axis == 0 else cy(n[1])
        lat, z = (c - 1.5, c - 1.5 + max(WIDTH)), lz(k)
        if any(abs(lat[0] - s) < 4 or abs(lat[1] - s) < 4 or lat[0] < s < lat[1]
               for s in np.arange((X0 if axis else Y0) + SIZE, (X1 if axis else Y1), SIZE)):
            continue                                # across a seam between tiles
        cut = face + sg
        b = corridor(axis, cut, t, c, max(WIDTH), z)
        if seed(n, max(WIDTH), [b], box_cells(b) - node_cells(n), ghost=[corridor(axis, face, cut, c, max(WIDTH), z)],
                cut=dict(box=corridor(axis, face - sg * 2, cut, c, max(WIDTH), z), axis=axis, plane=cut, lat=lat, z=(z, z + HEIGHT))):
            made += 1
    return made

def grow():
    """Growing tree from every seed at once, until LENGTH of corridors."""
    frontier, last, grown = list(nodes), {}, 0.0
    while grown < LENGTH and frontier:
        x = len(frontier) - 1 if rng.random() < NEWEST else rng.randrange(len(frontier))
        A = frontier[x]
        w = widths[A]                               # the way on: wider now and then, back to normal
        if w < BIG and rng.random() < WIDEN: w = BIG
        elif w >= BIG and rng.random() < NARROW: w = rng.choice(WIDTH)
        opts = []
        for wgt, top, kind, di, new, travel in moves(A, last.get(A)):
            cells = check(A, top, kind, di, new, w)
            if cells is None:
                continue
            if new in nodes:
                wgt *= LOOPS if find(new) == find(A) else 4.0
            opts.append((wgt, top, kind, di, new, travel, cells))
        if not opts:
            frontier.pop(x)
            continue
        _, top, kind, di, new, travel, cells = rng.choices(opts, [o[0] for o in opts])[0]
        if new not in nodes:
            add_node(new, w); frontier.append(new); last[new] = travel
        _, boxes, ramps = lattice_edge(top, kind, di, w)
        add_edge((A, new), boxes, cells, ramps=ramps)
        grown += G if kind == 'h' else 2 * G
    return grown

def components():
    comp = defaultdict(list)
    for n in nodes: comp[find(n)].append(n)
    return list(comp.values())

def drop_component(ns):
    ns = set(ns)
    for ei, e in enumerate(edges):
        if e and ns & set(e['ends']):
            for c in e['cells']:
                if occ.get(c) == ei: del occ[c]
            edges[ei] = None
    for n in ns:
        for c in node_cells(n):
            if occ.get(c) == n: del occ[c]
        del nodes[n]

def astar(a, b, goal, w, limit=60000):
    """Lattice path (w wide) from a to any node that is a `goal` (aiming at b), through new nodes
    only: its steps, or None."""
    def h(n): return max(abs(n[0] - b[0]) * G + abs(n[1] - b[1]) * G, abs(n[2] - b[2]) * 2 * G)
    heap, came, cost = [(h(a), 0.0, a)], {a: None}, {a: 0.0}
    for _ in range(limit):
        if not heap:
            return None
        _, g, n = heapq.heappop(heap)
        if g > cost[n]:
            continue
        if n != a and n in nodes:
            path = []
            while came[n]:
                path.append(came[n][1:]); n = came[n][0]
            return path[::-1]
        recent, p = set(), n                        # the path's own last steps: not to be crossed
        for _ in range(6):
            if not came[p]: break
            q, top, kind, di, _ = came[p]
            recent |= edge_cells(top, kind, di, w) | node_cells(q)
            p = q
        recent -= node_cells(n)
        for _, top, kind, di, new, _ in moves(n):
            if new in nodes and not goal(new):
                continue
            cells = check(n, top, kind, di, new, w)
            if cells is None or not recent.isdisjoint(cells) or (new not in nodes and not recent.isdisjoint(node_cells(new))):
                continue
            g2 = g + (G if kind == 'h' else 2.4 * G)
            if g2 < cost.get(new, 1e18):
                cost[new] = g2; came[new] = (n, top, kind, di, new)
                heapq.heappush(heap, (g2 + 1.5 * h(new), g2, new))
    return None

def join():
    """Join the networks: the smallest to its nearest other one, until one is left (a network that
    can't be joined is dropped)."""
    tries = defaultdict(int)
    while True:
        comps = components()
        if len(comps) <= 1:
            return
        ns = min(comps, key=len)
        X = find(ns[0])
        others = [n for n in nodes if find(n) != X]
        P, Q = np.array(ns, float), np.array(others, float)
        d = (np.abs(P[:, None, :2] - Q[None, :, :2]).sum(2) * G + np.abs(P[:, None, 2] - Q[None, :, 2]) * 2 * G)
        ia, ib = np.unravel_index(np.argmin(d), d.shape)
        path = astar(ns[ia], others[ib], lambda n: find(n) != X, widths[ns[ia]]) if tries[X] < 3 else None
        tries[X] += 1
        if path is None:
            if tries[X] > 3:
                drop_component(ns)
            continue
        commit(path, widths[ns[ia]])

def commit(path, w):
    """Add a path's corridors (w wide); a path crossing itself stops short."""
    for top, kind, di, new in path:
        end, boxes, ramps = lattice_edge(top, kind, di, w)
        cells = edge_cells(top, kind, di, w)
        if not free(cells, (top, end)) or (new not in nodes and not free(node_cells(new, w), (top, end))):
            return False
        if new not in nodes:
            add_node(new, w)
        add_edge((top, end), boxes, cells, ramps=ramps)
    return True

def no_dead_ends():
    """Every junction with a single corridor gets a second way: a lattice path to another junction
    nearby (a loop). If none fits it is trimmed, with its corridor, and so on back."""
    for n in nodes: nodes[n] = n                # one network now: no more union-find
    looped = trimmed = 0
    tried = set()
    while True:
        inc = incident()
        dead = [n for n in nodes if len(inc[n]) <= 1]
        if not dead:
            return looped, trimmed
        for A in dead:
            if A not in nodes or len(inc[A]) > 1:
                continue
            near = {m for ei in inc[A] for m in edges[ei]['ends']} | {A}
            if A not in tried:
                tried.add(A)
                others = [n for n in nodes if n not in near]
                Q = np.array(others, float)
                d = np.abs(Q[:, :2] - np.array(A[:2], float)).sum(1) * G + np.abs(Q[:, 2] - A[2]) * 2 * G
                path = astar(A, others[int(np.argmin(d))], lambda n: n not in near, widths[A], 4000)
                if path:                                # (cut short: its far end is the next dead end)
                    looped += commit(path, widths[A])
                    break                               # degrees changed: count again
            for ei in inc[A]:
                for m in edges[ei]['ends']:
                    if m != A: inc[m].discard(ei)
                remove_edge(ei)
            remove_node(A)
            trimmed += 1

def room_limits(n, inc):
    """How far a room at n may reach (x and y): inside the cube, and not past the ends of the ramps
    there (ramps meet plain corridor ends)."""
    c = (cx(n[0]), cy(n[1]))
    lo, hi = [X0 + 6, Y0 + 6], [X1 - 6, Y1 - 6]
    for ei in inc[n]:
        for r in edges[ei].get('ramps', []):
            a = r[0]
            for t in (r[2], r[3]):
                if abs(t - c[a]) < G:
                    if t > c[a]: hi[a] = min(hi[a], t)
                    else: lo[a] = max(lo[a], t)
    return lo, hi

def make_room(style, n, lim):
    """A room of a style around junction n, its floor level with the corridors: a list of (box,
    dug) painted in order, and its quarters (where a hole may open). The lanes (the node's lines
    across the room, 1 m wider than its corridors) stay clear up to head height, so every corridor
    gets through; what stands there is higher up, or the floor around them is lowered (chasm)."""
    w, z = widths[n], lz(n[2])
    t, c = tall(w), (cx(n[0]) - 1.5, cy(n[1]) - 1.5)         # the node box's low corner
    ops, qs = [], []
    lanes = [(-1e9, c[1] - 1, 1e9, c[1] + w + 1), (c[0] - 1, -1e9, c[0] + w + 1, 1e9)]
    def clamp(r):
        r = (max(r[0], lim[0][0]), max(r[1], lim[0][1]), min(r[2], lim[1][0]), min(r[3], lim[1][1]))
        return r if r[2] > r[0] and r[3] > r[1] else None
    def dig(r, z0, z1):
        r = clamp(r)
        if r and z1 > z0: ops.append(((r[0], r[1], z0, r[2], r[3], z1), True))
        return r
    def in_lanes(r): return not clear_of(r, lanes)
    def blocks(b): return b[2] < z + t + 1 and in_lanes((b[0], b[1], b[3], b[4]))
    def fill(b):
        if blocks(b): return False
        ops.append((b, False)); return True
    def foot(W):
        """A footprint about the node, W = (lo, hi) m across (or one such per axis)."""
        Ws, r = (W if isinstance(W[0], tuple) else (W, W)), []
        for a in (0, 1):
            L = rng.randint(*Ws[a]); o = rng.randint(0, max(0, L - w))
            r.append((c[a] - o, c[a] - o + L))
        return clamp((r[0][0], r[1][0], r[0][1], r[1][1]))
    def quads(r):
        """The footprint's quarters around the lanes (at least 2 m across), and their way from the lanes."""
        xs = ((r[0], c[0] - 1, -1), (c[0] + w + 1, r[2], 1))
        ys = ((r[1], c[1] - 1, -1), (c[1] + w + 1, r[3], 1))
        return [(x0, y0, x1, y1, sx, sy) for x0, x1, sx in xs for y0, y1, sy in ys if x1 - x0 >= 2 and y1 - y0 >= 2]
    def alcove(b, side, r):
        """A niche 3 m deep through the wall behind ledge b, its floor level with it."""
        q = {(0, -1): (b[0], r[1] - 3, b[3], r[1]), (0, 1): (b[0], r[3], b[3], r[3] + 3),
             (1, 0): (r[2], b[1], r[2] + 3, b[4]), (-1, 0): (r[0] - 3, b[1], r[0], b[4])}[side]
        dig(q, b[5], b[5] + 3)

    if style == 'plain':
        r = foot(ROOM_SIZE); dig(r, z, z + rng.randint(*ROOM_HEIGHT)); qs = quads(r)
    elif style == 'pillars':                                 # a grid of pillars, floor to ceiling
        r = foot((16, 36)); H = rng.randint(6, 14); dig(r, z, z + H); qs = quads(r)
        p, s = rng.randint(1, 3), rng.randint(4, 7)
        for x0, y0, x1, y1, sx, sy in qs:
            for x in range(int(x0) + 1, int(x1) - p, p + s):
                for y in range(int(y0) + 1, int(y1) - p, p + s):
                    fill((x, y, z, x + p, y + p, z + H))
    elif style == 'chimney':                                 # narrow and tall, ledges up its walls to a niche
        r = foot((10, 16)); H = rng.randint(20, 40); dig(r, z, z + H); qs = quads(r)
        last = ledges(r, z + 1, z + H - 4, True, fill)
        if last: alcove(*last, r)
    elif style == 'chasm':                                   # the quarters sunk, the lanes left as bridges
        r = foot((16, 32)); dig(r, z, z + rng.randint(6, 12))
        d, stones = rng.randint(5, 12), rng.random() < 0.5
        for x0, y0, x1, y1, sx, sy in quads(r):
            dq = min(d, int(x1 - x0) + 1)                    # stairs out, along the bridge beside
            dig((x0, y0, x1, y1), z - dq, z)
            ys = (y1 - 2, y1) if sy < 0 else (y0, y0 + 2)
            for i in range(1, dq):
                fill((x0 + i - 1, ys[0], z - dq, x0 + i, ys[1], z - dq + i))
            if stones:                                       # stepping stones out to the far corner
                stones = False
                fx, fy = (x0 if sx < 0 else x1), (y0 if sy < 0 else y1)
                bx, by = (x1 if sx < 0 else x0), (y1 if sy < 0 else y0)
                k = int(math.hypot(fx - bx, fy - by) // 3.5)
                for i in range(1, k + 1):
                    px, py = bx + (fx - bx) * i / (k + 0.5), by + (fy - by) * i / (k + 0.5)
                    s = 3 if i == k else 2
                    x, y = round(px - s / 2), round(py - s / 2)
                    fill((x, y, z - dq, x + s, y + s, z))
    elif style == 'terraces':                                # quarters rising in 1 m steps away from the lanes
        r = foot((14, 32)); dig(r, z, z + rng.randint(7, 12)); qs = quads(r)
        S, sw = rng.randint(2, 5), rng.randint(2, 4)
        for x0, y0, x1, y1, sx, sy in qs:
            for s in range(1, S + 1):
                g = (s - 1) * sw
                q = (x0 + g * (sx > 0), y0 + g * (sy > 0), x1 - g * (sx < 0), y1 - g * (sy < 0))
                if q[2] - q[0] < 2 or q[3] - q[1] < 2: break
                fill((q[0], q[1], z, q[2], q[3], z + s))
    elif style == 'rubble':                                  # blocks fallen everywhere but the lanes
        r = foot((12, 30)); dig(r, z, z + rng.randint(6, 12)); qs = quads(r)
        for x0, y0, x1, y1, _, _ in qs:
            for _ in range(int((x1 - x0) * (y1 - y0)) // 10):
                a, b = rng.randint(1, 4), rng.randint(1, 4)
                if x1 - x0 <= a or y1 - y0 <= b: continue
                x, y = rng.randint(int(x0), int(x1) - a), rng.randint(int(y0), int(y1) - b)
                fill((x, y, z, x + a, y + b, z + rng.choice((1, 1, 2, 2, 3, 5))))
    elif style == 'niches':                                  # a crypt: niches in the walls, a row higher up
        r = foot((12, 28)); H = rng.randint(5, 10); dig(r, z, z + H); qs = quads(r)
        nw, nd, sp = rng.randint(2, 3), rng.randint(2, 3), rng.randint(4, 6)
        for zz in [z] + ([z + 5] if H >= 9 else []):
            for s in range(int(r[0]) + 1, int(r[2]) - nw, sp):
                for q in ((s, r[1] - nd, s + nw, r[1]), (s, r[3], s + nw, r[3] + nd)):
                    if not in_lanes(q): dig(q, zz, zz + 3)
            for s in range(int(r[1]) + 1, int(r[3]) - nw, sp):
                for q in ((r[0] - nd, s, r[0], s + nw), (r[2], s, r[2] + nd, s + nw)):
                    if not in_lanes(q): dig(q, zz, zz + 3)
    elif style == 'cross':                                   # two long arms along the lanes, a tall crossing
        H, m = rng.randint(6, 12), rng.randint(1, 4)
        dig((c[0] - rng.randint(6, 20), c[1] - m, c[0] + w + rng.randint(6, 20), c[1] + w + m), z, z + H)
        dig((c[0] - m, c[1] - rng.randint(6, 20), c[0] + w + m, c[1] + w + rng.randint(6, 20)), z, z + H)
        dig((c[0] - m - 2, c[1] - m - 2, c[0] + w + m + 2, c[1] + w + m + 2), z, z + H + rng.randint(3, 10))
    elif style == 'dome':                                    # a stepped vault, maybe a shaft up from its top
        r = foot((14, 32)); H0 = rng.randint(5, 7); dig(r, z, z + H0); qs = quads(r)
        inset, hs, s, q = rng.randint(2, 4), rng.randint(2, 4), 1, r
        while True:
            q2 = (r[0] + s * inset, r[1] + s * inset, r[2] - s * inset, r[3] - s * inset)
            if q2[2] - q2[0] < 3 or q2[3] - q2[1] < 3: break
            dig(q2, z + H0 + (s - 1) * hs, z + H0 + s * hs); q, s = q2, s + 1
        if rng.random() < 0.3: dig(q, z + H0 + (s - 1) * hs, z + H0 + (s - 1) * hs + rng.randint(6, 14))
    elif style == 'cave':                                    # boxes heaped together, some floors 1 m lower
        nb = (c[0], c[1], c[0] + w, c[1] + w)
        bb = list(dig((c[0] - rng.randint(1, 5), c[1] - rng.randint(1, 5), c[0] + w + rng.randint(1, 5),
                       c[1] + w + rng.randint(1, 5)), z, z + rng.randint(5, 9)))
        for _ in range(rng.randint(4, 8)):
            a, b = rng.randint(5, 14), rng.randint(5, 14)
            x, y = rng.randint(int(bb[0]) - a + 2, int(bb[2]) - 2), rng.randint(int(bb[1]) - b + 2, int(bb[3]) - 2)
            q = (x, y, x + a, y + b)
            q = dig(q, z - (rng.random() < 0.3 and clear_of(q, [nb], 1)), z + rng.randint(4, 12))
            if q: bb = [min(bb[0], q[0]), min(bb[1], q[1]), max(bb[2], q[2]), max(bb[3], q[3])]
    elif style == 'gallery':                                 # long, two rows of pillars, a walkway up one wall
        a = rng.randrange(2); b = 1 - a
        Ws = [None, None]; Ws[a], Ws[b] = (28, 44), (12, 18)
        r = foot(tuple(Ws)); H = rng.randint(9, 13); dig(r, z, z + H); qs = quads(r)
        def R(s0, s1, l0, l1): return (s0, l0, s1, l1) if a == 0 else (l0, s0, l1, s1)
        lo_a, hi_a, lo_b, hi_b = r[a], r[a + 2], r[b], r[b + 2]
        p = rng.randint(1, 2)
        for s in range(int(lo_a) + 2, int(hi_a) - 2 - p, rng.randint(5, 7)):
            for l in (c[b] - 3 - p, c[b] + w + 3):
                q = R(s, s + p, l, l + p)
                if lo_b < q[b] and q[b + 2] < hi_b: fill((q[0], q[1], z, q[2], q[3], z + H))
        Tg, ns = z + t + 2, int(t) + 1
        for e, dn in ((lo_a, 1), (hi_a, -1)):              # stairs up at an end clear of the lanes
            steps = [R(*sorted((e + dn * (i - 1), e + dn * i)), lo_b, lo_b + 2) for i in range(1, ns + 1)]
            boxes = [(q[0], q[1], z, q[2], q[3], z + i) for i, q in enumerate(steps, 1)]
            if not any(map(blocks, boxes)):
                for x in boxes: fill(x)
                g = R(*sorted((e + dn * ns, hi_a if dn > 0 else lo_a)), lo_b, lo_b + 2)
                fill((g[0], g[1], Tg - 1, g[2], g[3], Tg))
                for s in range(int(min(g[a], g[a + 2])) + 2, int(max(g[a], g[a + 2])) - 3, 6):
                    dig(R(s, s + 2, lo_b - 2, lo_b), Tg, Tg + 3)
                break
    elif style == 'parkour':                                 # stepping slabs up to a ledge and a niche
        r = foot((16, 30)); H = rng.randint(14, 22); dig(r, z, z + H); qs = quads(r)
        if not qs: return None
        q, top = rng.choice(qs), z + H - 5
        last = slab_walk((r[0] + 1, r[1] + 1, r[2] - 1, r[3] - 1), (q[0] + q[2]) / 2, (q[1] + q[3]) / 2,
                         rng.choice(DIRS), z, 1, lambda x, y, zz: zz > top, fill, [])
        if last:
            x, y, zl = last
            _, side = min((x - r[0], (-1, 0)), (r[2] - x, (1, 0)), (y - r[1], (0, -1)), (r[3] - y, (0, 1)))
            if side[0]:
                lx = (r[0], r[0] + 3) if side[0] < 0 else (r[2] - 3, r[2])
                ly = (max(r[1], round(y) - 4), min(r[3], round(y) + 4))
                tgt = (lx[1] if side[0] < 0 else lx[0], y, zl)
            else:
                ly = (r[1], r[1] + 3) if side[1] < 0 else (r[3] - 3, r[3])
                lx = (max(r[0], round(x) - 4), min(r[2], round(x) + 4))
                tgt = (x, ly[1] if side[1] < 0 else ly[0], zl)
            ledge = (lx[0], ly[0], zl - 1, lx[1], ly[1], zl)
            if fill(ledge):
                slab_line(last, tgt, fill)
                alcove(ledge, side, r)
    if not ops:
        return None
    return dict(ops=ops, quads=[q[:4] for q in qs], style=style)

def add_rooms():
    """Rooms around some junctions, of the STYLES (another style tried when one doesn't fit)."""
    inc, rooms = incident(), {}
    names, weights = zip(*STYLES.items())
    for n in rng.sample(sorted(nodes), int(ROOMS * len(nodes))):
        lim = room_limits(n, inc)
        for style in rng.choices(names, weights, k=3):
            room = make_room(style, n, lim)
            if room is None:
                continue
            dug = [b for b, v in room['ops'] if v]
            cells = set().union(*map(box_cells, dug))
            if free(cells, (n, *inc[n])) and all(map(covered, dug)):
                for x in cells: occ.setdefault(x, ('room', n))
                rooms[n] = room
                break
    return rooms

def merge_ramps(rooms):
    """Ramps in a row, through a junction with nothing else (no other corridor, no room), become
    one long ramp: no landing between. Returns the junctions ramped through (not dug)."""
    inc, through = incident(), set()
    for n in sorted(nodes):                         # (a merged pair is a single ramp again: chains go on)
        if n in rooms or len(inc[n]) != 2:
            continue
        (i1, e1), (i2, e2) = ((ei, edges[ei]) for ei in inc[n])
        if not all(len(e['ends']) == 2 and not e['boxes'] and len(e.get('ramps', [])) == 1 for e in (e1, e2)):
            continue
        r1, r2 = e1['ramps'][0], e2['ramps'][0]
        if r1[6] == lz(n[2]):                       # r1: the one coming down into n
            i1, e1, r1, i2, e2, r2 = i2, e2, r2, i1, e1, r1
        if r1[7] != lz(n[2]) or r2[6] != lz(n[2]) or r1[:2] != r2[:2] or r1[4:6] != r2[4:6]:
            continue                                # not one straight way down through n
        a, b = next(m for m in e1['ends'] if m != n), next(m for m in e2['ends'] if m != n)
        edges[i1] = dict(ends=(a, b), boxes=[], cells=e1['cells'] | e2['cells'],
                         ramps=[(*r1[:3], r2[3], *r1[4:7], r2[7])])
        for x in e2['cells']: occ[x] = i1
        edges[i2] = None
        inc[b].discard(i2); inc[b].add(i1); del inc[n]
        through.add(n)
    return through

def add_drops():
    """Shafts: from a node, one line further at the same level, then straight down onto a node
    some levels below."""
    made, tries = 0, [(A, di, m) for A in nodes for di in range(4) for m in range(DROP_LEVELS[0], DROP_LEVELS[1] + 1)]
    rng.shuffle(tries)
    for A, di, m in tries:
        if made >= DROPS:
            break
        dx, dy = DIRS[di]
        col = (A[0] + dx, A[1] + dy)
        B = (*col, A[2] + m)
        if B not in nodes or (*col, A[2]) in nodes:
            continue
        axis, sg = (0, dx) if dx else (1, dy)
        t, c = (cx(A[0]), cy(A[1])) if axis == 0 else (cy(A[1]), cx(A[0]))
        w = min(widths[A], widths[B])               # no wider than the box it lands in (a ramp may end there)
        boxes = [corridor(axis, t, t + sg * G - 1.5 + (w if sg > 0 else 0), c, w, lz(A[2])),   # to the shaft's far side
                 (cx(col[0]) - 1.5, cy(col[1]) - 1.5, lz(B[2]), cx(col[0]) - 1.5 + w, cy(col[1]) - 1.5 + w, lz(A[2]) + tall(w))]
        cells = set().union(*map(box_cells, boxes)) - node_cells(A) - node_cells(B)
        if free(cells):
            add_edge((A, B), boxes, cells)
            made += 1
    return made


# ---------- step 3: voxels ----------
def paint(grid, b, val):
    """Set the voxels of box b (dug or not)."""
    lo = (round((b[0] - X0) / VX), round((b[1] - Y0) / VX), round((b[2] - ZB) / VZ))
    hi = (round((b[3] - X0) / VX), round((b[4] - Y0) / VX), round((b[5] - ZB) / VZ))
    if any(h <= l for l, h in zip(lo, hi)):
        return
    for kx in range(lo[0] // CH[0], (hi[0] - 1) // CH[0] + 1):
        for ky in range(lo[1] // CH[1], (hi[1] - 1) // CH[1] + 1):
            for kz in range(lo[2] // CH[2], (hi[2] - 1) // CH[2] + 1):
                key = (kx, ky, kz)
                arr = grid.get(key)
                if arr is None:
                    if not val: continue
                    arr = grid[key] = np.zeros(CH, bool)
                o = (kx * CH[0], ky * CH[1], kz * CH[2])
                arr[tuple(slice(max(0, lo[a] - o[a]), min(CH[a], hi[a] - o[a])) for a in range(3))] = val

def merge(L, U0, U1, V0, V1):
    """Rectangles side by side along v (same u span), then along u (same v span), merged."""
    for _ in range(2):
        o = np.lexsort((V0, U1, U0, L))
        L, U0, U1, V0, V1 = L[o], U0[o], U1[o], V0[o], V1[o]
        new = np.ones(len(L), bool)
        new[1:] = (L[1:] != L[:-1]) | (U0[1:] != U0[:-1]) | (U1[1:] != U1[:-1]) | (V0[1:] != V1[:-1])
        idx = np.flatnonzero(new)
        L, U0, U1, V0, V1 = L[idx], U0[idx], U1[idx], V0[idx], np.maximum.reduceat(V1, idx)
        L, U0, U1, V0, V1 = L, V0, V1, U0, U1                         # swap u and v for the next pass
    return L, U0, U1, V0, V1

def faces_of(dug, ghost):
    """Rectangles between dug and solid voxels (ghost voxels count as open: no face), per
    (axis, side): global voxel indices (layer, u0, u1, v0, v1), u and v the other two axes in order.
    All chunks at once: stacked, each next to its neighbour's facing layer (a missing chunk: solid)."""
    keys = list(dug) + [k for k in ghost if k not in dug]
    at, none, n = {k: i for i, k in enumerate(keys)}, np.zeros(CH, bool), len(dug)
    D = np.stack([dug.get(k, none) for k in keys] + [none])
    G = np.stack([ghost.get(k, none) for k in keys] + [none])
    K = np.array(keys[:n]).reshape(-1, 3)
    base = K * np.array(CH)
    rects = {}
    for a in range(3):
        b, c = [x for x in range(3) if x != a]
        Da, Ga = np.moveaxis(D, a + 1, 1), np.moveaxis(G, a + 1, 1)
        for s in (1, -1):
            nk = K.copy(); nk[:, a] += s
            nb = np.array([at.get(k, len(keys)) for k in map(tuple, nk.tolist())], int)
            def shifted(X):                         # each voxel's neighbour along a, s
                return np.concatenate([X[:n, 1:], X[nb, :1]], 1) if s > 0 else np.concatenate([X[nb, -1:], X[:n, :-1]], 1)
            F = Da[:n] & ~shifted(Da) & ~shifted(Ga)
            P = np.pad(F, ((0, 0), (0, 0), (0, 0), (1, 1)))
            st = np.flatnonzero(F & ~P[..., :-2]); en = np.flatnonzero(F & ~P[..., 2:])   # runs along v
            del F, P
            v0, v1 = st % CH[c], en % CH[c] + 1
            st //= CH[c]; u = st % CH[b]; st //= CH[b]; l = st % CH[a]; k = st // CH[a]
            o = np.lexsort((u, v1, v0, l, k))
            k, l, u, v0, v1 = k[o], l[o], u[o], v0[o], v1[o]
            new = np.ones(len(l), bool)
            new[1:] = (k[1:] != k[:-1]) | (l[1:] != l[:-1]) | (v0[1:] != v0[:-1]) | (v1[1:] != v1[:-1]) | (u[1:] != u[:-1] + 1)
            idx = np.flatnonzero(new)
            if len(idx):
                o = base[k[idx]]
                rects[a, s] = merge(l[idx] + o[:, a], u[idx] + o[:, b], np.maximum.reduceat(u, idx) + 1 + o[:, b],
                                    v0[idx] + o[:, c], v1[idx] + o[:, c])
    return rects

def carve_terrain(grid, box, floor, ceil):
    """A cavern's ground and ceiling: solid below box's floor + `floor` and above its top - `ceil`
    (m per 1 m column, [y, x])."""
    lo = [round((box[0] - X0) / VX), round((box[1] - Y0) / VX), round((box[2] - ZB) / VZ)]
    hi = [round((box[3] - X0) / VX), round((box[4] - Y0) / VX), round((box[5] - ZB) / VZ)]
    F, C = (lo[2] + floor).T, (hi[2] - ceil).T                  # [x, y], voxel z
    for kx in range(lo[0] // CH[0], (hi[0] - 1) // CH[0] + 1):
        for ky in range(lo[1] // CH[1], (hi[1] - 1) // CH[1] + 1):
            xs, ys = np.arange(kx * CH[0], (kx + 1) * CH[0]), np.arange(ky * CH[1], (ky + 1) * CH[1])
            inx, iny = (xs >= lo[0]) & (xs < hi[0]), (ys >= lo[1]) & (ys < hi[1])
            ix, iy = np.clip(xs - lo[0], 0, hi[0] - lo[0] - 1), np.clip(ys - lo[1], 0, hi[1] - lo[1] - 1)
            f, c = F[np.ix_(ix, iy)][:, :, None], C[np.ix_(ix, iy)][:, :, None]
            m = (inx[:, None] & iny[None, :])[:, :, None]
            for kz in range(lo[2] // CH[2], (hi[2] - 1) // CH[2] + 1):
                arr = grid.get((kx, ky, kz))
                if arr is None: continue
                zs = np.arange(kz * CH[2], (kz + 1) * CH[2])[None, None, :]
                arr[m & ((zs < f) | (zs >= c)) & (zs >= lo[2]) & (zs < hi[2])] = False

def is_dug(dug, ix, iy, iz):
    arr = dug.get((ix // CH[0], iy // CH[1], iz // CH[2]))
    return arr is not None and arr[ix % CH[0], iy % CH[1], iz % CH[2]]

def column(dug, ix, iy, iz0, iz1):
    """Dug or not, the voxels of column (ix, iy) from iz0 up to iz1."""
    out = np.zeros(iz1 - iz0, bool)
    for kz in range(iz0 // CH[2], (iz1 - 1) // CH[2] + 1):
        arr = dug.get((ix // CH[0], iy // CH[1], kz))
        if arr is None: continue
        a, b = max(iz0, kz * CH[2]), min(iz1, (kz + 1) * CH[2])
        out[a - iz0:b - iz0] = arr[ix % CH[0], iy % CH[1], a - kz * CH[2]:b - kz * CH[2]]
    return out

def probe(dug, v, fa, depth):
    """Under the floor (voxel z fa, 3 m clear above) of voxel rect v: the rock's thickness down to
    a space below with 3 m of room and a flat floor, the same for every column (no pillar, no
    step), or None."""
    sig = None
    mid = ((v[0] + v[2]) // 2, (v[1] + v[3]) // 2)          # (the middle first: most fail there)
    for ix, iy in [mid] + [(x, y) for x in range(v[0], v[2]) for y in range(v[1], v[3])]:
        col = column(dug, ix, iy, fa - depth, fa + 3)
        if not col[depth:].all() or col[depth - 1]:
            return None
        s = col[:depth][::-1]                           # from fa - 1 down
        top = np.flatnonzero(s)
        if not len(top) or top[0] < 2: return None
        bot = np.flatnonzero(~s[top[0]:])
        if not len(bot) or bot[0] < 3: return None
        if sig is None: sig = (top[0], bot[0])
        elif sig != (top[0], bot[0]): return None
    return sig[0]

def add_holes(dug, rooms):
    """Holes straight down: in room and hall floors (a square), in corridor floors (beside a
    ledge at least 1 m wide), into whatever lies below (a room, a hall, a corridor), through rock
    no ramp crosses. Dug as they are made."""
    rc, cc = [], []
    for n, rm in rooms.items():
        rc += [(q, lz(n[2])) for q in rm['quads']] * 4
    for h in halls:
        if 'ground' not in h:
            x0, y0, _, x1, y1, _ = h['box']
            rc += [((x0 + 14, y0 + 14, x1 - 14, y1 - 14), h['floor'])] * 8
    for e in edges:
        if e and len(e['ends']) == 2 and len(e['boxes']) == 1 and not e.get('ramps'):
            cc.append(e['boxes'][0])
    rng.shuffle(rc); rng.shuffle(cc)
    def ramp_free(b):
        return not any(isinstance(o := occ.get(c), int) and edges[o] and edges[o].get('ramps') for c in box_cells(b, 0.0))
    made = []
    for cands, want in ((rc, HOLES[0]), (cc, HOLES[1])):
        got = 0
        for item in cands:
            if got >= want: break
            if len(item) == 2:                              # a square in a room's quarter, a hall's floor
                (x0, y0, x1, y1), z = item
                s = rng.randint(*HOLE_SIZE)
                if x1 - x0 < s or y1 - y0 < s: continue
                x, y = rng.randint(math.ceil(x0), math.floor(x1) - s), rng.randint(math.ceil(y0), math.floor(y1) - s)
                r = (x, y, x + s, y + s)
            else:                                           # across a corridor, beside a ledge
                b, z = item, item[2]
                a = 0 if b[3] - b[0] > b[4] - b[1] else 1
                w, L = b[4 - a] - b[1 - a], rng.randint(2, 4)
                if b[a + 3] - b[a] < 12 + L: continue
                t = rng.randint(int(b[a]) + 6, int(b[a + 3]) - 6 - L)
                l = b[1 - a] + 2 if w >= BIG else b[1 - a] + rng.choice((0, 1))
                hw = w - 4 if w >= BIG else w - 1
                r = (t, l, t + L, l + hw) if a == 0 else (l, t, l + hw, t + L)
            fa = round((z - ZB) / VZ)
            v = (round(r[0] - X0), round(r[1] - Y0), round(r[2] - X0), round(r[3] - Y0))
            k = probe(dug, v, fa, HOLE_DEPTH)
            if k is None: continue
            shaft = (r[0], r[1], z - k * VZ, r[2], r[3], z)
            if ramp_free(shaft):
                paint(dug, shaft, True); made.append(shaft); got += 1
    return made

def scatter_rocks(rects, dug):
    """Small rocks on the floors (rects of at least 3 x 4 m: no slab, ledge or step), sunk into
    them: most against a wall, no bigger than leaves 2.2 m of way beside them; in the open only
    pebbles, only where it is 6 m wide. (x, y, z, r, h) each, world."""
    out = []
    if (2, -1) not in rects: return out
    L, U0, U1, V0, V1 = rects[2, -1]
    def reach(ix, iy, l, dx, dy):
        k = 0
        while k < 8 and is_dug(dug, ix + dx * (k + 1), iy + dy * (k + 1), l): k += 1
        return k
    for l, u0, u1, v0, v1 in zip(L.tolist(), U0.tolist(), U1.tolist(), V0.tolist(), V1.tolist()):
        a, b = u1 - u0, v1 - v0
        if min(a, b) < 3 or a * b < 12: continue
        for _ in range(int(a * b * ROCK_DENSITY + rng.random())):
            fx, fy = rng.uniform(u0, u1), rng.uniform(v0, v1)
            ix, iy = int(fx), int(fy)
            if not (is_dug(dug, ix, iy, l + 1) and is_dug(dug, ix, iy, l + 2)): continue
            px, nx_, py, ny_ = reach(ix, iy, l, 1, 0), reach(ix, iy, l, -1, 0), reach(ix, iy, l, 0, 1), reach(ix, iy, l, 0, -1)
            walls = [(ix + 1 + px - fx, (1, 0)), (fx - ix + nx_, (-1, 0)), (iy + 1 + py - fy, (0, 1)), (fy - iy + ny_, (0, -1))]
            W = min(walls[0][0] + walls[1][0], walls[2][0] + walls[3][0])
            e, (dx, dy) = min(walls)
            if e < 1.0:
                dmax = min(1.8, (W - 2.2) / 2)
                if dmax < 0.4: continue
                r = rng.uniform(0.2, dmax / 2)
                fx, fy = fx + dx * (e - 0.8 * r), fy + dy * (e - 0.8 * r)     # against the wall
                h = min(1.2, r * rng.uniform(0.7, 1.5))
            else:
                if W < 6 or rng.random() > 0.35: continue
                r = rng.uniform(0.1, 0.25); h = r * rng.uniform(0.6, 1.2)
            out.append((X0 + fx * VX, Y0 + fy * VX, ZB + l * VZ, r, h))
            if rng.random() < 0.3:                                          # a smaller one beside it
                q = rng.choice((-1, 1)) * 1.3 * r
                out.append((X0 + (fx + dy * q) * VX, Y0 + (fy + dx * q) * VX, ZB + l * VZ, 0.5 * r, 0.6 * h))
    return out

def ramp_quads(r):
    """A ramp's floor, ceiling and sides (voxel index corners, facing in), with polygons()' info."""
    axis, sg, t0, t1, c, w, z0, z1 = r
    la, org = 1 - axis, (X0, Y0)
    def P(t, l, z):
        p = [0, 0, round((z - ZB) / VZ)]
        p[axis], p[la] = round((t - org[axis]) / VX), round((l - org[la]) / VX)
        return tuple(p)
    l0, l1, h = c - 1.5, c - 1.5 + w, tall(w)
    out = []
    for q, a, s in (([P(t0, l0, z0), P(t1, l0, z1), P(t1, l1, z1), P(t0, l1, z0)], 2, 1),
                    ([P(t0, l0, z0 + h), P(t1, l0, z1 + h), P(t1, l1, z1 + h), P(t0, l1, z0 + h)], 2, -1),
                    ([P(t0, l0, z0), P(t1, l0, z1), P(t1, l0, z1 + h), P(t0, l0, z0 + h)], la, 1),
                    ([P(t0, l1, z0), P(t1, l1, z1), P(t1, l1, z1 + h), P(t0, l1, z0 + h)], la, -1)):
        if np.cross(np.subtract(q[1], q[0]), np.subtract(q[2], q[0]))[a] * s < 0:
            q.reverse()
        out.append((q, (a, s)))
    return out

def polygons(rects, extra):
    """Watertight polygons (voxel index corners, every vertex lying on an edge included), and per
    polygon: normal axis and sign (inwards). `extra`: more (quad, info), the ramps."""
    quads, info = [q for q, _ in extra], [i for _, i in extra]
    for (a, s), (L, U0, U1, V0, V1) in rects.items():
        b, c = [x for x in range(3) if x != a]
        P = L + (1 if s > 0 else 0)
        flip = (1 if a != 1 else -1) != -s
        for l, p, u0, u1, v0, v1 in zip(L.tolist(), P.tolist(), U0.tolist(), U1.tolist(), V0.tolist(), V1.tolist()):
            cs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            if flip: cs.reverse()
            q = []
            for u, v in cs:
                pt = [0, 0, 0]; pt[a], pt[b], pt[c] = p, u, v
                q.append(tuple(pt))
            quads.append(q)
            info.append((a, -s))
    V = np.unique(np.array(quads, dtype=np.int64).reshape(-1, 3), axis=0)
    lines = []
    for b in range(3):                              # the vertices on every axis-aligned line
        o1, o2 = [x for x in range(3) if x != b]
        Vs = V[np.lexsort((V[:, b], V[:, o2], V[:, o1]))]
        keys = Vs[:, [o1, o2]]
        brk = np.flatnonzero(np.any(keys[1:] != keys[:-1], axis=1)) + 1
        starts, ends = np.r_[0, brk], np.r_[brk, len(Vs)]
        d = {}
        for s0, e0 in zip(starts[ends - starts > 2].tolist(), ends[ends - starts > 2].tolist()):
            d[tuple(keys[s0].tolist())] = Vs[s0:e0, b].tolist()
        lines.append(d)
    polys = []
    for q in quads:
        poly = []
        for p, r in zip(q, q[1:] + q[:1]):
            poly.append(p)
            diff = [x for x in range(3) if p[x] != r[x]]
            if len(diff) != 1:                      # a ramp's sloping edge: nothing lies on it
                continue
            b = diff[0]
            o1, o2 = [x for x in range(3) if x != b]
            vals = lines[b].get((p[o1], p[o2]))
            if vals:
                lo, hi = sorted((p[b], r[b]))
                mid = vals[bisect_right(vals, lo):bisect_left(vals, hi)]
                for x in (mid if r[b] > p[b] else reversed(mid)):
                    pt = list(p); pt[b] = x; poly.append(tuple(pt))
        polys.append(poly)
    return polys, info, V


# ---------- step 4: objects ----------
def world_co(v): return (X0 + v[0] * VX, Y0 + v[1] * VX, ZB + v[2] * VZ)

def texture(me, mw, kinds, rocks):
    """Box-projected UVs (from world positions, TILE m a tile) and the face attributes of
    texture_apply.py: kind (0 flat top, 1-2 wall stratum), rock."""
    TILE = 4.0
    uv = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
    nl = len(me.loops)
    vi = np.empty(nl, int); me.loops.foreach_get('vertex_index', vi)
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)[vi] + np.array(mw.translation)
    nrm = np.empty(len(me.polygons) * 3); me.polygons.foreach_get('normal', nrm)
    nrm = np.abs(nrm.reshape(-1, 3))
    tot = np.empty(len(me.polygons), int); me.polygons.foreach_get('loop_total', tot)
    nf = np.repeat(nrm, tot, 0)
    top, xw = nf[:, 2] >= np.maximum(nf[:, 0], nf[:, 1]), nf[:, 0] >= nf[:, 1]
    u = np.where(top, co[:, 0], np.where(xw, co[:, 1], co[:, 0]))
    v = np.where(top, co[:, 1], co[:, 2])
    uv.data.foreach_set('uv', (np.stack([u, v], 1) / TILE).ravel())
    set_attrs(me, kinds, rocks)

def set_attrs(me, kinds, rocks):
    for name, vals, kind in (('kind', kinds, 'FLOAT'), ('rock', rocks, 'INT')):
        at = me.attributes.get(name) or me.attributes.new(name, kind, 'FACE')
        at.data.foreach_set('value', np.asarray(vals, int if at.data_type == 'INT' else float))

def band():
    m = bpy.data.materials.get('AtlasMat')
    return float(m['band']) if m and 'band' in m else 24.0

def rock_prism(x, y, z, r, h):
    """A blocky rock (like mesa_generator.py's stubs): an irregular 4-6 corner outline about r
    wide around (x, y), sunk 0.15 m under z, h tall, its top a little smaller and off centre: its
    polygons (world, facing out, no bottom)."""
    n = rng.randint(4, 6)
    a0 = rng.uniform(0, 2 * math.pi)
    lo = []
    for k in range(n):
        a, d = a0 + 2 * math.pi * (k + rng.uniform(-0.25, 0.25)) / n, r * rng.uniform(0.75, 1.0)
        lo.append((x + d * math.cos(a), y + d * math.sin(a), z - 0.15))
    s, ox, oy = rng.uniform(0.55, 0.85), rng.uniform(-0.15, 0.15) * r, rng.uniform(-0.15, 0.15) * r
    hi = [(x + ox + (p[0] - x) * s, y + oy + (p[1] - y) * s, z + h) for p in lo]
    return [hi] + [[lo[k], lo[(k + 1) % n], hi[(k + 1) % n], hi[k]] for k in range(n)]

def rough_block(b, fixed, j=0.35):
    """A box roughened: its corners moved up to j along x and y but on the `fixed` planes
    ((axis, value)): its polygons (world, facing out, no bottom)."""
    P = {}
    for i in range(8):
        p = []
        for a in range(3):
            v = b[a + 3] if i >> a & 1 else b[a]
            p.append(v if a == 2 or (a, v) in fixed else v + rng.uniform(-j, j))
        P[i] = tuple(p)
    return [[P[q] for q in f] for f in ((0, 4, 6, 2), (1, 3, 7, 5), (0, 1, 5, 4), (2, 6, 7, 3), (4, 5, 7, 6))]

def doorway_rocks(f, trees):
    """A doorway's frame out of the cliff (two jambs of two rough blocks each, a lintel, maybe a
    capstone) and boulders fallen on the ground around it, clear of its approach and the trees:
    their polygons and xy boxes (for the grass)."""
    axis, sg, near, far, lat = f['axis'], f['sg'], f['near'], f['far'], f['lat']
    la = 1 - axis
    def box(d0, d1, l0, l1, z0, z1):                # d: depth into the cliff, l: across
        b = [0.0] * 6
        b[axis], b[axis + 3] = sorted((sg * d0, sg * d1))
        b[la], b[la + 3], b[2], b[5] = l0, l1, z0, z1
        return b
    J, Lh, P = rng.uniform(1.2, 2.2), rng.uniform(1.4, 2.4), rng.uniform(0.8, 1.8)
    hs = HEIGHT * rng.uniform(0.4, 0.6)
    blocks = []
    e = 0.03                                        # (over the cut's walls, not in their planes)
    for inner, l0, l1 in ((lat[0] + e, lat[0] - J, lat[0] + e), (lat[1] - e, lat[1] - e, lat[1] + J)):
        blocks += [(box(near - P - rng.uniform(0, 0.5), far + 1, l0, l1, -0.4, hs), {(la, inner)}),
                   (box(near - P + rng.uniform(-0.3, 0.3), far + 1, l0, l1, hs, HEIGHT), {(la, inner)})]
    blocks.append((box(near - P - 0.3, far + 1, lat[0] - J - 0.6, lat[1] + J + 0.6, HEIGHT - e, HEIGHT + Lh), set()))
    if rng.random() < 0.6:
        m = (lat[0] + lat[1]) / 2 + rng.uniform(-0.5, 0.5)
        blocks.append((box(near - P - 0.6, near + 1, m - rng.uniform(0.8, 1.4), m + rng.uniform(0.8, 1.4), HEIGHT + Lh - 0.3, HEIGHT + Lh + rng.uniform(0.6, 1.4)), set()))
    polys, boxes = [], []
    for b, fixed in blocks:
        polys += rough_block(b, fixed); boxes.append((b[0], b[1], b[3], b[4]))
    def ground(x, y):
        i, j = int((y - Y0) // HF), int((x - X0) // HF)
        return 0 <= i < HFIELD.shape[0] and 0 <= j < HFIELD.shape[1] and abs(HFIELD[i, j]) < 0.01
    want = rng.randint(*MOUTH_ROCKS)
    for _ in range(want * 4):
        if len(boxes) - len(blocks) >= want: break
        out = rng.uniform(0.3, 10)
        r = rng.uniform(1.0, 2.2) if out < 3 else rng.uniform(0.4, 1.3)
        side = rng.choice((-1, 1))
        l = lat[1] + J + rng.uniform(0.3, 7) + r if side > 0 else lat[0] - J - rng.uniform(0.3, 7) - r
        t = sg * (near - out)
        x, y = (t, l) if axis == 0 else (l, t)
        bb = (x - r, y - r, x + r, y + r)
        if not ground(x, y) or not clear_of(bb, boxes[len(blocks):], -0.3 * r) or \
                (len(trees) and ((bb[0] < trees[:, 2]) & (trees[:, 0] < bb[2]) & (bb[1] < trees[:, 3]) & (trees[:, 1] < bb[3])).any()):
            continue
        polys += rock_prism(x, y, 0.0, r, r * rng.uniform(0.8, 1.6)); boxes.append(bb)
    return polys, boxes

def clear_grass(o, boxes):
    """Grass cards of tile o standing in boxes (xy, world): removed."""
    g = bpy.data.objects.get(o.name.replace("Mesas", "Grass"))
    if not g or not boxes: return
    me = g.data
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3) @ np.array(g.matrix_world)[:3, :3].T + np.array(g.matrix_world)[:3, 3]
    inside = np.zeros(len(co), bool)
    order = np.argsort(co[:, 0], kind='stable'); xs = co[order, 0]
    for b in boxes:                                 # the vertices in x range (sorted), then in y
        i = order[np.searchsorted(xs, b[0] - 0.3, 'right'):np.searchsorted(xs, b[2] + 0.3, 'left')]
        inside[i[(co[i, 1] > b[1] - 0.3) & (co[i, 1] < b[3] + 0.3)]] = True
    vi = np.empty(len(me.loops), int); me.loops.foreach_get('vertex_index', vi)
    st = np.empty(len(me.polygons), int); me.polygons.foreach_get('loop_start', st)
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.flatnonzero(np.logical_or.reduceat(inside[vi], st))], context='FACES')
    bm.to_mesh(me); bm.free()

def tunnel_objects(polys, info, loose):
    """One "Tunnels n" per tile (its own collection "Tile n"), by each polygon's middle; with the
    tile's `loose` blocks (polygons in world space: rocks, frames). All polygons at once (numpy)."""
    B = band()
    lens = np.array([len(p) for p in polys]); st = np.cumsum(lens) - lens
    C = np.array([v for p in polys for v in p], np.int64).reshape(-1, 3)
    W = np.array([X0, Y0, ZB]) + C * np.array([VX, VX, VZ])           # world_co
    mid = (W[st, :2] + W[st + lens // 2, :2]) / 2
    T = np.array([[o.matrix_world[0][3], o.matrix_world[1][3]] for o in TILES])
    tile = np.maximum(np.abs(mid[:, None, 0] - T[:, 0]), np.abs(mid[:, None, 1] - T[:, 1])).argmin(1)   # tile_of
    a, s = np.array([i[0] for i in info]), np.array([i[1] for i in info])
    zc = ZB + VZ * np.add.reduceat(C[:, 2], st) / lens
    floor = (a == 2) & (s > 0)
    kind = np.where(floor, 0.0, 1.0 + np.floor_divide(zc, B) % 2)
    out = []
    for o in sorted({TILES[k] for k in np.unique(tile).tolist()} | set(loose), key=lambda o: o.name):
        n = o.name.split()[1]
        name = f"Tunnels {n}"
        old = bpy.data.objects.get(name)
        if old:
            me = old.data; bpy.data.objects.remove(old); bpy.data.meshes.remove(me)
        t = np.array(o.matrix_world.translation)
        sel = tile == TILES.index(o)
        corners = np.repeat(sel, lens)
        U, first, inv = np.unique(C[corners], axis=0, return_index=True, return_inverse=True)
        rank = np.argsort(first)                    # the vertices in first-seen order
        new = np.empty(len(U), np.int64); new[rank] = np.arange(len(U))
        verts, ids, flens = W[corners][first[rank]] - t, new[inv.ravel()], lens[sel]
        kinds, rocks = kind[sel], floor[sel].astype(int)
        lp = loose.get(o, [])
        if lp:
            ll = np.array([len(p) for p in lp]); ls = np.cumsum(ll) - ll
            P = np.array([c for p in lp for c in p], float)
            nz = np.cross(P[ls + 1] - P[ls], P[ls + 2] - P[ls])
            nz = nz[:, 2] / (np.linalg.norm(nz, axis=1) + 1e-12)
            ids = np.concatenate([ids, len(verts) + np.arange(len(P))]); verts = np.concatenate([verts, P - t])
            flens = np.concatenate([flens, ll])
            kinds = np.concatenate([kinds, np.where(nz > 0.7, 0.0, 1.0 + np.floor_divide(np.add.reduceat(P[:, 2], ls) / ll, B) % 2)])
            rocks = np.concatenate([rocks, np.ones(len(lp), int)])
        ids, fs = ids.tolist(), (np.cumsum(flens) - flens).tolist()
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts.tolist(), [], [ids[i:i + l] for i, l in zip(fs, flens.tolist())])
        me.update()
        texture(me, o.matrix_world, kinds, rocks)
        m = bpy.data.materials.get('AtlasMat')
        if m: me.materials.append(m)
        ob = bpy.data.objects.new(name, me)
        ob.matrix_world = o.matrix_world.copy()
        bpy.data.collections[f"Tile {n}"].objects.link(ob)
        out.append(ob)
    return out

def carve_mesas(o, cuts, V):
    """Remove the side walls between tiles, cut the doorways and openings, open their far ends
    and sew them to the tunnels (their rims get the tunnel's vertices)."""
    t = Vector(o.matrix_world.translation)
    if cuts:                                        # (while the block is still closed: Exact needs it)
        boolean(o, cuts, t)
    me = o.data
    bm = bmesh.new(); bm.from_mesh(me)
    half = SIZE / 2
    inner = [(a, t[a] + sg * half) for a in (0, 1) for sg in (1, -1)
             if (X0 if a == 0 else Y0) + 1 < t[a] + sg * half < (X1 if a == 0 else Y1) - 1]
    seam = [f for f in bm.faces if any(all(abs(v.co[a] + t[a] - p) < 1e-3 for v in f.verts) for a, p in inner)]
    bmesh.ops.delete(bm, geom=seam, context='FACES')
    for c in cuts:                                  # the cut's far face: the tunnel's open end
        a, p = c['axis'], c['plane'] - t[c['axis']]
        la = 1 - a
        lat = (c['lat'][0] - t[la], c['lat'][1] - t[la])
        def within(q): return lat[0] - 1e-4 <= q[la] <= lat[1] + 1e-4 and c['z'][0] - 1e-4 <= q.z <= c['z'][1] + 1e-4
        end = [f for f in bm.faces if all(abs(v.co[a] - p) < 1e-4 for v in f.verts) and within(f.calc_center_median())]
        bmesh.ops.delete(bm, geom=end, context='FACES_ONLY')
        # the tunnel's vertices on the rim of that hole, split into the rim's edges
        rim = [e for e in bm.edges if e.is_boundary and all(abs(v.co[a] - p) < 1e-4 for v in e.verts)]
        pa = round((c['plane'] - (X0 if a == 0 else Y0)) / VX)
        for v in V[V[:, a] == pa].tolist():
            P = Vector(world_co(v)) - t
            if not within(P) or any((w.co - P).length < 1e-4 for e in rim for w in e.verts):
                continue
            for e in rim:
                A, AB = e.verts[0].co.copy(), e.verts[1].co - e.verts[0].co
                f = (P - A).dot(AB) / AB.length_squared
                if 1e-6 < f < 1 - 1e-6 and (A + AB * f - P).length < 1e-4:
                    ne, nv = bmesh.utils.edge_split(e, e.verts[0], f)
                    nv.co = P
                    rim.append(ne)
                    break
    bm.to_mesh(me); bm.free()
    if cuts:
        texture_cuts(o, me)


def boolean(o, cuts, t):
    """Subtract the cut boxes (Exact); their faces are marked `cutface`."""
    cme = bpy.data.meshes.new("Tunnel Cuts")
    bm = bmesh.new()
    for c in cuts:
        b = c['box']
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r['verts']:
            v.co = Vector([(b[a] if v.co[a] < 0 else b[a + 3]) - t[a] for a in range(3)])
    bm.to_mesh(cme); bm.free()
    cme.attributes.new("cutface", 'FLOAT', 'FACE').data.foreach_set('value', [1.0] * len(cme.polygons))
    cutter = bpy.data.objects.new("Tunnel Cuts", cme)
    cutter.matrix_world = o.matrix_world.copy()
    bpy.context.scene.collection.objects.link(cutter)
    mod = o.modifiers.new("Tunnels", 'BOOLEAN')
    mod.operation, mod.solver, mod.object = 'DIFFERENCE', 'EXACT', cutter
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    o.modifiers.remove(mod)
    bpy.data.objects.remove(cutter); bpy.data.meshes.remove(cme)
    old, name = o.data, o.data.name
    o.data = me; bpy.data.meshes.remove(old); me.name = name


def texture_cuts(o, me):
    """The cut faces, textured like the tunnels (rock floor)."""
    cf = me.attributes['cutface']
    new = np.zeros(len(me.polygons)); cf.data.foreach_get('value', new)
    kinds, rocks = np.zeros(len(me.polygons)), np.zeros(len(me.polygons), int)
    for name, arr in (('kind', kinds), ('rock', rocks)):
        if name in me.attributes: me.attributes[name].data.foreach_get('value', arr)
    B = band()
    uv = me.uv_layers.active
    for p in me.polygons:
        if new[p.index] < 0.5:
            continue
        c = o.matrix_world @ p.center
        nz = p.normal.z
        floor = nz > 0.7
        kinds[p.index] = 0.0 if floor else 1.0 + int(c.z // B) % 2
        rocks[p.index] = 1 if floor else 0
        n = [abs(x) for x in p.normal]
        ax = (0, 1) if n[2] >= max(n[0], n[1]) else (1, 2) if n[0] >= n[1] else (0, 2)
        for li in p.loop_indices:
            w = o.matrix_world @ me.vertices[me.loops[li].vertex_index].co
            uv.data[li].uv = (w[ax[0]] / 4.0, w[ax[1]] / 4.0)
    set_attrs(me, kinds, rocks)
    me.attributes.remove(me.attributes['cutface'])


def obstacles():
    """xy boxes of what stands on the ground near a doorway: the polygons of trees and rocks
    reaching below head height (a canopy above is no obstacle)."""
    out = [np.zeros((0, 4))]
    for col in bpy.data.collections:
        if re.fullmatch(r"Trees \d+", col.name):
            for t in col.objects:
                me = t.data
                co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
                co = co.reshape(-1, 3) @ np.array(t.matrix_world)[:3, :3].T + np.array(t.matrix_world)[:3, 3]
                vi = np.empty(len(me.loops), int); me.loops.foreach_get('vertex_index', vi)
                st = np.empty(len(me.polygons), int); me.polygons.foreach_get('loop_start', st)
                lo, hi = np.minimum.reduceat(co[vi], st), np.maximum.reduceat(co[vi], st)
                low = lo[:, 2] < HEIGHT + 2
                out.append(np.hstack([lo[low, :2], hi[low, :2]]))
    return np.vstack(out)


def generate():
    global HFIELD, LIMIT
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    HFIELD, LIMIT = heightfield()
    bvh = {o: BVHTree.FromPolygons([o.matrix_world @ v.co for v in o.data.vertices], [p.vertices[:] for p in o.data.polygons]) for o in TILES}
    add_caverns()
    add_halls()
    mouths, openings = add_mouths(bvh, obstacles()), add_openings()
    grown = grow()
    join()
    looped, trimmed = no_dead_ends()
    rooms = add_rooms()
    drops = add_drops()
    through = merge_ramps(rooms)
    live = [e for e in edges if e]
    styles = defaultdict(int)
    for r in rooms.values(): styles[r['style']] += 1
    print(f"Tunnels: lattice {NI}x{NJ}x{NK}, {sum('ground' in h for h in halls)} caverns, {sum('ground' not in h for h in halls)} halls, "
          f"{mouths} doorways, {openings} openings, {len(nodes)} nodes ({sum(w >= BIG for w in widths.values())} wide), "
          f"{len(live)} corridors ({grown / 1000:.1f} km grown), dead ends: {looped} looped, {trimmed} trimmed, "
          f"{len(rooms)} rooms ({', '.join(f'{v} {k}' for k, v in sorted(styles.items()))}), {drops} drops, {len(through)} ramps merged")
    dug, ghost = {}, {}
    for n in nodes:
        if n not in through: paint(dug, node_box(n), True)
    for r in rooms.values():
        for b, v in r['ops']: paint(dug, b, v)
    for h in halls:
        paint(dug, h['box'], True)
        if 'ground' in h: carve_terrain(dug, h['box'], *h['ground'])
        for b in h['fills']: paint(dug, b, False)
    for e in live:
        for b in e['boxes']: paint(dug, b, True)
        for b in e.get('ghost', []) + [g for r in e.get('ramps', []) for g in ramp_ghosts(r)]: paint(ghost, b, True)
    holes = add_holes(dug, rooms)
    rects = faces_of(dug, ghost)
    polys, info, V = polygons(rects, [q for e in live for r in e.get('ramps', []) for q in ramp_quads(r)])
    loose, grass = defaultdict(list), defaultdict(list)
    rocks = scatter_rocks(rects, dug)
    for x, y, z, r, h in rocks:
        loose[tile_of(x, y)] += rock_prism(x, y, z, r, h)
    trees = obstacles()
    for e in live:
        if 'frame' in e:
            b = e['cut']['box']
            o = tile_of((b[0] + b[3]) / 2, (b[1] + b[4]) / 2)
            p, bx = doorway_rocks(e['frame'], trees)
            loose[o] += p; grass[o] += bx
    for o, bx in grass.items(): clear_grass(o, bx)
    objs = tunnel_objects(polys, info, loose)
    cuts = defaultdict(list)
    for e in live:
        if 'cut' in e:
            b = e['cut']['box']
            cuts[tile_of((b[0] + b[3]) / 2, (b[1] + b[4]) / 2)].append(e['cut'])
    for o in TILES:
        carve_mesas(o, cuts.get(o, []), V)
    print(f"Tunnels: {len(holes)} holes, {len(rocks)} rocks, {len(dug)} chunks, {len(polys)} faces in {len(objs)} objects")

generate()
