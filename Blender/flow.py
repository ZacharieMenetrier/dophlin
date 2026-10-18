# Flow: one top-down map of where the water goes, over the whole world (world.py runs it after the tiles).
#   Every upward face of the tiles' water ("Water 1", ...) is rasterized into a SIZE x SIZE grid over the
#   world's square. The current is potential flow: summit lakes are springs (face attribute `spring`, from
#   mesa_generator.py), the world's edge drains (the Rim Waterfall) and a basin with no way out seeps away
#   at its lowest level (solved by conjugate gradient with a multigrid preconditioner: aggregation of 2x2 texels,
#   as in Notay's AGMG). So it follows the channels, runs fast where they're narrow and slow where they're
#   wide, and passes over the falls into the water below (the tops of the waterfall slabs, "Waterfalls 1", ...,
#   are rasterized too: they bridge each lake's mouth to the hole cut in the water below).
#   Curl-noise eddies (Bridson et al., SIGGRAPH 2007), faded out at the shores so they slide along them,
#   keep still lakes moving.
#   Saved as Assets/Dophlin/Textures/flow_map.png: RG the flow along Blender x, y, encoded as 0.5 + 0.5 * dir * sqrt(|v| / vmax)
#   (finer steps for slow water); B the signed distance to the nearest shore (water side positive), A the
#   distance to the nearest waterfall's lip (its slab top's outline), both exact to the mesh's edges so they stay sharp between texels.
#   The square, vmax and the distances' ranges go on the scene (flow_rect, flow_vmax, flow_ranges) for the export.
#   Also bakes the water's ripples (Assets/Dophlin/Textures/water_ripples.png), which don't depend on the world: a tiling
#   height field of RIPPLE_TILE m, RIPPLE_PX texels a side, as RG its slope along
#   Blender x, y (0.5 + 0.5 * slope / max slope) and B its height.
# Usage: Run Script in Blender after world.py (it runs it by itself).

import bpy, bmesh, re, math
import numpy as np

SEED        = 1
SIZE        = 1024          # texels per side of the map (~4 m each on a 2x2 world)
RIVER_SPEED = 2.0           # m/s: the fastest 1 % of the water (rivers, lips) flows about this fast
MAX_SPEED   = 3.0           # m/s: and none faster (potential flow spikes round sharp corners)
EDDY_SPEED  = 0.25          # m/s: the eddies, at their fastest
EDDY_SIZE   = 80.0          # m: their size
EDDY_SHORE  = 24.0          # m: they fade out this close to a shore
MAX_ITER    = 300           # conjugate gradient iterations, at most,
TOLERANCE   = 1e-4          #   stopping once the residual is this share of the springs
SHORE_OUT   = 8.0           # m: the shore distance is stored from this far outside the water
SHORE_REACH = 56.0          #   to this far inside it (B: 0.25 m steps; beyond, the water is deep)
LIP_REACH   = 32.0          # m: the distance to a fall's lip, up to this far (A)
RIPPLE_TILE = 16.0          # m: the ripples repeat every this many metres,
RIPPLE_PX   = 128           #   in this many texels (8 per metre)
RIPPLE_WAVES = 28           # sine waves summed into the ripples,
RIPPLE_CYCLES = (3, 12)     #   each repeating this many times per tile (1.3 to 5 m long)
PATH        = "/Users/zac/Documents/dophlin/Assets/Dophlin/Textures/flow_map.png"
RIPPLE_PATH = "/Users/zac/Documents/dophlin/Assets/Dophlin/Textures/water_ripples.png"


def water_objects():
    return [o for o in bpy.data.objects if o.type == 'MESH' and re.fullmatch(r"Water( \d+)?", o.name)]

def fall_objects():
    return [o for o in bpy.data.objects if o.type == 'MESH' and re.fullmatch(r"Waterfalls( \d+)?", o.name)]

def triangles(o):
    """World-space triangles (n, 3, 3) of an object and the `spring` value of each."""
    me = o.data; me.calc_loop_triangles()
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
    mw = np.array(o.matrix_world)
    co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    tri = np.empty(len(me.loop_triangles) * 3, int); me.loop_triangles.foreach_get('vertices', tri)
    poly = np.empty(len(me.loop_triangles), int); me.loop_triangles.foreach_get('polygon_index', poly)
    spring = np.zeros(len(me.polygons), np.float32)
    a = me.attributes.get('spring')
    if a and a.domain == 'FACE':
        a.data.foreach_get('value', spring)
    return co[tri.reshape(-1, 3)], spring[poly] > 0.5

def rasterize(objs, x0, y0, h):
    """Per cell: wet, the surface height and spring, from every upward water face covering its centre."""
    wet = np.zeros((SIZE, SIZE), bool); z = np.zeros((SIZE, SIZE)); spring = np.zeros((SIZE, SIZE), bool)
    for o in objs:
        T, S = triangles(o)
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        up = n[:, 2] > 0.05 * np.linalg.norm(n, axis=1)
        for t, s, nn in zip(T[up], S[up], n[up]):
            lo = np.clip(np.floor((t[:, :2].min(0) - (x0, y0)) / h - 0.5).astype(int), 0, SIZE - 1)
            hi = np.clip(np.ceil((t[:, :2].max(0) - (x0, y0)) / h - 0.5).astype(int), 0, SIZE - 1)
            I, J = np.meshgrid(np.arange(lo[0], hi[0] + 1), np.arange(lo[1], hi[1] + 1))
            px, py = x0 + (I + 0.5) * h, y0 + (J + 0.5) * h
            e = lambda a, b: (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0])
            inside = (e(t[0], t[1]) >= -1e-9) & (e(t[1], t[2]) >= -1e-9) & (e(t[2], t[0]) >= -1e-9)
            I, J, px, py = I[inside], J[inside], px[inside], py[inside]
            wet[J, I] = True; spring[J, I] |= s
            z[J, I] = t[0, 2] - (nn[0] * (px - t[0, 0]) + nn[1] * (py - t[0, 1])) / nn[2]
    return wet, z, spring

def bodies(wet):
    """Connected bodies of water: a body number per cell (-1 dry). Runs of wet cells along x, joined
    where they touch across y (union-find over the runs)."""
    start = wet & ~np.pad(wet, ((0, 0), (1, 0)))[:, :-1]
    run = (np.cumsum(start) - 1).reshape(wet.shape)
    both = wet[:-1] & wet[1:]
    pairs = np.unique(np.stack([run[:-1][both], run[1:][both]], 1), axis=0)
    parent = list(range(int(run.max()) + 1))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a, b in pairs.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return np.where(wet, np.array([find(x) for x in range(len(parent))])[run], -1)

def sources(wet, z, spring):
    """Springs, and for each body that doesn't reach the world's edge an even sink over its lowest
    level as strong as its springs (else it has no steady flow)."""
    body = bodies(wet)
    edge = np.zeros(wet.shape, bool); edge[[0, -1]] = True; edge[:, [0, -1]] = True
    open_ = set(np.unique(body[edge & wet]).tolist())
    b = spring.astype(float)
    for c in set(np.unique(body[spring]).tolist()) - open_:
        m = body == c
        low = m & (z <= z[m].min() + 0.5)
        b[low] -= b[m].sum() / low.sum()
    return b

def levels(wet):
    """The Laplacian over the wet cells (off the map p = 0), as (diagonal, couplings to the +x and +y
    neighbours, damped Jacobi weights), and coarser and coarser versions of it, each summing 2x2 blocks of
    the one before (aggregation; Galerkin, so nothing leaks across a dry gap)."""
    pad = np.pad(wet, 1, constant_values=True)
    deg = (pad[1:-1, 2:].astype(float) + pad[1:-1, :-2] + pad[2:, 1:-1] + pad[:-2, 1:-1]) * wet
    L = [(deg, (wet[:, :-1] & wet[:, 1:]).astype(float), (wet[:-1] & wet[1:]).astype(float))]
    rows, cols = lambda a: a[0::2] + a[1::2], lambda a: a[:, 0::2] + a[:, 1::2]
    while len(L[-1][0]) > 8 and len(L[-1][0]) % 2 == 0:
        d, wx, wy = L[-1]
        L.append((cols(rows(d)) - 2 * (rows(wx[:, 0::2]) + cols(wy[0::2])), rows(wx[:, 1::2]), cols(wy[1::2])))
    return [(d, wx, wy, np.where(d > 0, 0.8 / np.maximum(d, 1e-12), 0)) for d, wx, wy in L]

def laplacian(p, lv):
    d, wx, wy, _ = lv
    q = d * p
    q[:, :-1] -= wx * p[:, 1:]; q[:, 1:] -= wx * p[:, :-1]
    q[:-1] -= wy * p[1:]; q[1:] -= wy * p[:-1]
    return q

def vcycle(r, L, k=0):
    """An approximate inverse of level k (symmetric, so it can precondition CG): 2 Jacobi sweeps, the
    coarser level's correction (over-weighted: aggregation under-corrects), 2 sweeps; the coarsest just
    sweeps."""
    lv, inv = L[k], L[k][3]
    x = inv * r
    for _ in range(60 if k == len(L) - 1 else 1):
        x += inv * (r - laplacian(x, lv))
    if k < len(L) - 1:
        e = r - laplacian(x, lv)
        c = vcycle(e[0::2, 0::2] + e[1::2, 0::2] + e[0::2, 1::2] + e[1::2, 1::2], L, k + 1)
        x += 1.8 * np.repeat(np.repeat(c, 2, 0), 2, 1) * (lv[0] > 0)
        for _ in range(2):
            x += inv * (r - laplacian(x, lv))
    return x

def solve(wet, b):
    """Potential p with -laplacian(p) = b over the wet cells: zero-flux shores, p = 0 off the map.
    Conjugate gradient preconditioned by a multigrid V-cycle (the system is symmetric; closed bodies
    are consistent)."""
    L = levels(wet)
    x, r, bb = np.zeros(wet.shape), b.copy(), (b * b).sum()
    if bb == 0:
        return x
    z = vcycle(r, L); p = z.copy(); rz = (r * z).sum()
    for it in range(MAX_ITER):
        Ap = laplacian(p, L[0]); a = rz / (p * Ap).sum()
        x += a * p; r -= a * Ap
        rr = (r * r).sum()
        if rr < TOLERANCE ** 2 * bb:
            break
        z = vcycle(r, L); rzn = (r * z).sum()
        p = z + (rzn / rz) * p; rz = rzn
    print(f"Flow: solved in {it + 1} iterations (residual {math.sqrt(rr / bb):.1e}).")
    return x

def gradient(wet, p, h):
    """-grad p per wet cell: across a shore the neighbour counts as the cell itself, off the map as 0."""
    q, w = np.pad(p, 1), np.pad(wet, 1, constant_values=True)
    J, I = wet.shape
    nb = lambda dj, di: np.where(w[1 + dj:J + 1 + dj, 1 + di:I + 1 + di], q[1 + dj:J + 1 + dj, 1 + di:I + 1 + di], p)
    return -(nb(0, 1) - nb(0, -1)) / (2 * h) * wet, -(nb(1, 0) - nb(-1, 0)) / (2 * h) * wet

def eddies(wet, x0, y0, h):
    """Divergence-free eddies: the curl of a smooth noise that fades to 0 at the shores."""
    rng = np.random.default_rng(SEED)
    pos = (np.arange(SIZE) + 0.5) * h
    E = np.zeros((SIZE, SIZE))
    for size, amp in ((EDDY_SIZE, 1.0), (EDDY_SIZE / 2, 0.5)):
        g = rng.uniform(-1, 1, (int(SIZE * h / size) + 2,) * 2)
        u = pos / size; k = np.floor(u).astype(int); f = u - k; f = f * f * (3 - 2 * f)
        rows = g[k] * (1 - f)[:, None] + g[k + 1] * f[:, None]           # along y
        E += amp * (rows[:, k] * (1 - f) + rows[:, k + 1] * f)           # along x
    d, cur = np.zeros((SIZE, SIZE)), wet.copy()      # distance to the shore, in cells (up to the fade)
    for _ in range(int(math.ceil(EDDY_SHORE / h))):
        q = np.pad(cur, 1, constant_values=True)
        cur = cur & q[2:, 1:-1] & q[:-2, 1:-1] & q[1:-1, 2:] & q[1:-1, :-2]
        d += cur
    t = np.clip(d * h / EDDY_SHORE, 0, 1)
    gy, gx = np.gradient(E * t * t * (3 - 2 * t), h)
    vx, vy = gy * wet, -gx * wet
    speed = np.hypot(vx, vy)[wet]
    s = EDDY_SPEED / max(speed.max(), 1e-9)
    return vx * s, vy * s

def edges(objs, falls):
    """The water's edges, as Blender (x, y) segments: shores, where its surface meets a side wall, and
    lips, the outlines of the falls' slab tops (the lake's mouth and the slab's rim)."""
    shore, lips = [], []
    for o in objs:
        bm = bmesh.new(); bm.from_mesh(o.data); bm.transform(o.matrix_world); bm.normal_update()
        lip = bm.faces.layers.float.get("lip")
        fall = lambda f: lip is not None and f[lip] > -1e3
        for e in bm.edges:
            fs = e.link_faces
            if sum(f.normal.z > 0.05 and not fall(f) for f in fs) == 1 and any(abs(f.normal.z) < 0.5 and not fall(f) for f in fs):
                a, b = e.verts[0].co, e.verts[1].co
                shore.append((a.x, a.y, b.x, b.y))
        bm.free()
    for o in falls:
        for f in o.data.polygons:
            if f.normal.z > 0.5:
                p = [o.matrix_world @ o.data.vertices[i].co for i in f.vertices]
                lips += [(a.x, a.y, b.x, b.y) for a, b in zip(p, p[1:] + p[:1])]
    return np.array(shore).reshape(-1, 4), np.array(lips).reshape(-1, 4)

def distance(segs, x0, y0, h, reach):
    """Per cell, the distance from its centre to the nearest segment, up to reach."""
    D = np.full((SIZE, SIZE), reach)
    r = reach / h + 1
    for ax, ay, bx, by in segs:
        lo = np.clip(np.floor((np.minimum((ax, ay), (bx, by)) - (x0, y0)) / h - r).astype(int), 0, SIZE)
        hi = np.clip(np.ceil((np.maximum((ax, ay), (bx, by)) - (x0, y0)) / h + r).astype(int), 0, SIZE)
        if (hi <= lo).any():
            continue
        px = x0 + (np.arange(lo[0], hi[0]) + 0.5) * h
        py = y0 + (np.arange(lo[1], hi[1]) + 0.5) * h
        dx, dy = bx - ax, by - ay
        t = np.clip(((px[None, :] - ax) * dx + (py[:, None] - ay) * dy) / max(dx * dx + dy * dy, 1e-12), 0, 1)
        d = np.hypot(px[None, :] - ax - t * dx, py[:, None] - ay - t * dy)
        D[lo[1]:hi[1], lo[0]:hi[0]] = np.minimum(D[lo[1]:hi[1], lo[0]:hi[0]], d)
    return D

def ripples():
    """The tiling ripples: a sum of sine waves, each a whole number of times across the tile."""
    rng = np.random.default_rng(SEED)
    u = (np.arange(RIPPLE_PX) + 0.5) / RIPPLE_PX
    X, Y = np.meshgrid(u, u)
    hgt, gx, gy, n = np.zeros_like(X), np.zeros_like(X), np.zeros_like(X), 0
    while n < RIPPLE_WAVES:
        k = rng.integers(-RIPPLE_CYCLES[1], RIPPLE_CYCLES[1] + 1, 2)
        c = math.hypot(*k)
        if not RIPPLE_CYCLES[0] <= c <= RIPPLE_CYCLES[1]:
            continue
        a = rng.uniform(0.5, 1) / c                         # equal slopes: the long waves are higher
        ph = 2 * math.pi * (k[0] * X + k[1] * Y) + rng.uniform(0, 2 * math.pi)
        hgt += a * np.sin(ph)
        w = a * np.cos(ph) * 2 * math.pi / RIPPLE_TILE      # d/dx per metre
        gx += w * k[0]; gy += w * k[1]; n += 1
    g = max(np.abs(gx).max(), np.abs(gy).max())
    hgt = (hgt - hgt.min()) / (hgt.max() - hgt.min())
    rgba = np.stack([0.5 + 0.5 * gx / g, 0.5 + 0.5 * gy / g, hgt, np.ones_like(hgt)], -1)
    save(rgba, RIPPLE_PX, RIPPLE_PATH, "Water Ripples")

def save(rgba, size, path, name):
    img = bpy.data.images.new(name, size, size, alpha=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'STRAIGHT'
    img.pixels.foreach_set(rgba.astype(np.float32).ravel())
    img.filepath_raw, img.file_format = path, 'PNG'
    img.save(); bpy.data.images.remove(img)

def bake():
    objs = water_objects()
    lo = np.min([np.min([o.matrix_world @ v.co for v in o.data.vertices], 0) for o in objs], 0)
    hi = np.max([np.max([o.matrix_world @ v.co for v in o.data.vertices], 0) for o in objs], 0)
    x0, y0, size = lo[0], lo[1], max(hi[0] - lo[0], hi[1] - lo[1])
    h = size / SIZE
    falls = fall_objects()
    wet, z, spring = rasterize(objs + falls, x0, y0, h)
    gx, gy = gradient(wet, solve(wet, sources(wet, z, spring)), h)
    scale = RIVER_SPEED / max(np.percentile(np.hypot(gx, gy)[wet], 99), 1e-12)
    vx, vy = eddies(wet, x0, y0, h)
    vx += gx * scale; vy += gy * scale
    v = np.hypot(vx, vy); k = np.minimum(1, MAX_SPEED / np.maximum(v, 1e-12))
    vx, vy, v = vx * k, vy * k, v * k
    vmax = float(v.max()) or 1.0
    e = np.sqrt(v / vmax) / np.maximum(v, 1e-12)
    shore, lips = edges(objs, falls)
    ds = distance(shore, x0, y0, h, max(SHORE_OUT, SHORE_REACH)) * np.where(wet, 1, -1)
    dl = distance(lips, x0, y0, h, LIP_REACH)
    rgba = np.stack([0.5 + 0.5 * vx * e, 0.5 + 0.5 * vy * e,
                     np.clip((ds + SHORE_OUT) / (SHORE_OUT + SHORE_REACH), 0, 1), dl / LIP_REACH], -1)
    save(rgba, SIZE, PATH, "Flow Map")
    ripples()
    sc = bpy.context.scene
    sc["flow_rect"], sc["flow_vmax"] = [float(x0), float(y0), float(size)], vmax
    sc["flow_ranges"] = [SHORE_OUT, SHORE_REACH, LIP_REACH]
    print(f"Flow: {wet.sum()} wet texels of {h:.2f} m, {int(spring.sum())} springs, fastest {vmax:.2f} m/s, "
          f"{len(shore)} shore and {len(lips)} fall lip edges -> {PATH}")


if __name__ == "__main__":
    bake()
