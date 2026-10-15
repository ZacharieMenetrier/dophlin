"""Run in Blender (Scripting tab) AFTER mesa_generator.py: applies the debug atlas to Mesas and Bridges.
View it in Material Preview or Rendered shading."""

import bpy, bmesh, sys, numpy as np
from collections import defaultdict
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

TILE = 4.0          # metres per texture tile (the texel density: kept whatever WORLD_SCALE)
CELL = 32           # pixels per tile
COLS, ROWS = 4, 7
ROCK, WOOD, LEAF = 4, 5, 6   # their atlas rows (from the top)
WORLD_SCALE = 3.0   # the world's scale (mesa_generator.py WORLD_SCALE): the strata grow with the cliffs
BAND = 8.0 * WORLD_SCALE   # height of a colour stratum (m)
AO_HEIGHT = 2.5     # vertical occlusion: walls, rocks and trunks darken over this many m above their foot,
AO_MIN = 0.55       #   down to this brightness at the foot (1 = none)
LOW_DARK = 0.6      # everything darkens linearly with height: the highest top unchanged, down to this
                    #   brightness at ground level (and below), so a cliff's top stands out from the land below


bpy.context.view_layer.update()    # world matrices of objects just made (e.g. away from the origin)

# ---------- atlas ----------
# 4x7 tiles of 32 px; rows from the top: ground, cliff strata A, B, C, rocks (stubs + debris),
# tree wood (trunks + branches), leaves (tree pads + bushes)
ATLAS = "/Users/zac/Documents/dophlin/Blender/tex_atlas.png"
im = bpy.data.images.load(ATLAS, check_existing=True)

# ---------- UVs + kind per face ----------
def wall_panels(bm):
    """The wall faces grouped into panels: connected faces in one plane (a wall is cut into
    several triangles; they must darken alike)."""
    seen, panels = set(), []
    for f in bm.faces:
        if f in seen or abs(f.normal.z) > 0.7:
            continue
        n, d = f.normal, f.normal.dot(f.verts[0].co)
        panel, todo = [], [f]; seen.add(f)
        while todo:
            g = todo.pop(); panel.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h not in seen and h.normal.dot(n) > 0.999 and abs(n.dot(h.verts[0].co) - d) < 0.01:
                        seen.add(h); todo.append(h)
        panels.append(panel)
    return panels

def panel_foot(panel, mw, ground):
    """Object-space z of the land just below the panel's bottom, or None (a wall in the air:
    above a recess or an overhang). Rays go down just in front of the wall, from 0.5 m above
    each bottom corner (rocks and bushes are sunk), moved 0.3 m along the wall towards the
    panel's middle (not off its ends)."""
    verts = {v for f in panel for v in f.verts}
    lo = min(v.co.z for v in verts)
    mid = sum((v.co for v in verts), Vector()) / len(verts)
    n = Vector((panel[0].normal.x, panel[0].normal.y, 0)).normalized()
    hits = []
    for v in verts:
        if v.co.z > lo + 0.6:
            continue
        along = mid - v.co; along -= n * along.dot(n); along.z = 0
        p = v.co + (along.normalized() * min(0.3, along.length / 2) if along.length > 1e-6 else Vector())
        hit, hn, _, _ = ground.ray_cast(mw @ (p + n * 0.05 + Vector((0, 0, 0.5))), Vector((0, 0, -1)), AO_HEIGHT + 1.1)
        if hit is not None and hn.z > 0.7:
            hits.append((mw.inverted() @ hit).z)
    return min(hits) if hits else None

def project(me, mw, tree=False, ground=None):
    """Box-project UVs (TILE m per tile) from `mw @` the mesh's coordinates and set `kind`
    (0 top, 1-3 wall stratum). Trees: their linked copies share the mesh, so the mesh's own
    coordinates (mw = identity), and `wood` = 1 on faces that are not leaves.
    `foot`: where vertical occlusion starts. Tree designs: their own ground (local z = 0).
    Else per wall panel, from the land just below it (`ground`, a BVH in world space)."""
    bm = bmesh.new(); bm.from_mesh(me)
    uv = bm.loops.layers.uv.verify()
    kind = bm.faces.layers.float.get('kind') or bm.faces.layers.float.new('kind')
    foot = bm.faces.layers.float.get('foot') or bm.faces.layers.float.new('foot')   # object-space z
    if tree:
        leaf = bm.faces.layers.int.get('leaf') or bm.faces.layers.int.new('leaf')
        wood = bm.faces.layers.int.get('wood') or bm.faces.layers.int.new('wood')
    for f in bm.faces:
        nx, ny, nz = (abs(v) for v in f.normal)
        if nz >= max(nx, ny): ax = (0, 1)
        elif nx >= ny: ax = (1, 2)
        else: ax = (0, 2)
        for l in f.loops:
            co = mw @ l.vert.co
            l[uv].uv = (co[ax[0]] / TILE, co[ax[1]] / TILE)
        z = (mw @ f.calc_center_median()).z
        f[kind] = 0 if f.normal.z > 0.7 else 1 + int(z // BAND) % 3
        if tree:
            f[wood] = 0 if f[leaf] else 1
        f[foot] = -1e4                                  # none (flat faces, walls in the air)
        if tree and ground is None and abs(f.normal.z) <= 0.7:
            f[foot] = 0.0
    if ground is not None:
        for panel in wall_panels(bm):
            z = panel_foot(panel, mw, ground)
            if z is not None:
                for f in panel:
                    f[foot] = z
    bm.to_mesh(me); bm.free()

land = None                                     # the land, for vertical occlusion
mesas = bpy.data.objects.get('Mesas')
if mesas:
    mw = mesas.matrix_world
    land = BVHTree.FromPolygons([mw @ v.co for v in mesas.data.vertices], [p.vertices[:] for p in mesas.data.polygons])
for name in ('Mesas', 'Bridges'):
    o = bpy.data.objects.get(name)
    if o: project(o.data, o.matrix_world, ground=land)
trees = bpy.data.collections.get('Trees')
tree_objs = [o for o in trees.all_objects if o.type == 'MESH'] if trees else []
tree_meshes = {o.data for o in tree_objs}
z_low = z_high = 0.0                            # the ground and the highest top, for the height tint
if mesas:
    wo = bpy.data.objects.get('Water')            # dry land only: not under the water
    wet = BVHTree.FromPolygons([wo.matrix_world @ v.co for v in wo.data.vertices], [p.vertices[:] for p in wo.data.polygons]) if wo else None
    area = defaultdict(float)
    for p in mesas.data.polygons:
        if p.normal.z > 0.999:
            c = mesas.matrix_world @ p.center
            if wet and wet.ray_cast(c + Vector((0, 0, 0.01)), Vector((0, 0, 1)), 50.0)[0] is not None:
                continue
            area[round(c.z, 2)] += p.area
    z_low = max(area, key=area.get)              # the ground: the dry level with the most flat area
    z_high = max(area)
for o in tree_objs:
    if o.data.users == 1:                       # placed once (the bushes): world land below
        project(o.data, o.matrix_world, tree=True, ground=land)
for me in {o.data for o in tree_objs if o.data.users > 1}:   # tree designs, shared by copies
    project(me, Matrix(), tree=True)

# ---------- material ----------
m = bpy.data.materials.get('AtlasMat') or bpy.data.materials.new('AtlasMat'); m.use_nodes = True
m['band'] = BAND                                 # for the Unity export (the shader's _Band)
N, L =m.node_tree.nodes, m.node_tree.links
N.clear()
def node(t, **kw):
    n = N.new(t)
    for k, v in kw.items(): setattr(n, k, v)
    return n
def math(op, a, b=None):
    n = node('ShaderNodeMath', operation=op)
    for i, x in enumerate((a, b)):
        if x is None: continue
        if isinstance(x, (int, float)): n.inputs[i].default_value = x
        else: L.new(x, n.inputs[i])
    return n.outputs[0]
uvn = node('ShaderNodeUVMap')
sep = node('ShaderNodeSeparateXYZ'); L.new(uvn.outputs[0], sep.inputs[0])
u, v = sep.outputs[0], sep.outputs[1]
tu, tv = math('FLOOR', u), math('FLOOR', v)
fu, fv = math('SUBTRACT', u, tu), math('SUBTRACT', v, tv)
att = node('ShaderNodeAttribute', attribute_name='kind', attribute_type='GEOMETRY')
geo = node('ShaderNodeNewGeometry'); gs = node('ShaderNodeSeparateXYZ'); L.new(geo.outputs['Position'], gs.inputs[0])
band = math('ADD', 1, math('MODULO', math('ADD', math('FLOOR', math('DIVIDE', gs.outputs[2], BAND)), 300), 3))   # +300 (a multiple of 3): MODULO truncates, walls below z=0 would fall to row 0
kz = math('MULTIPLY', band, math('GREATER_THAN', att.outputs['Fac'], 0.5))   # per pixel: strata follow world height
rk = node('ShaderNodeAttribute', attribute_name='rock', attribute_type='GEOMETRY')   # 0 where missing
isr = math('GREATER_THAN', rk.outputs['Fac'], 0.5)
wd = node('ShaderNodeAttribute', attribute_name='wood', attribute_type='GEOMETRY')   # trees only
lf = node('ShaderNodeAttribute', attribute_name='leaf', attribute_type='GEOMETRY')   # trees + bushes
cmb = node('ShaderNodeCombineXYZ'); L.new(tu, cmb.inputs[0]); L.new(tv, cmb.inputs[1]); L.new(kz, cmb.inputs[2])
wn = node('ShaderNodeTexWhiteNoise', noise_dimensions='3D'); L.new(cmb.outputs[0], wn.inputs[0])
sc = node('ShaderNodeSeparateColor'); L.new(wn.outputs['Color'], sc.inputs[0])
var = math('FLOOR', math('MULTIPLY', sc.outputs[0], COLS))
rot = math('FLOOR', math('MULTIPLY', sc.outputs[1], 4))
# walls only mirror horizontally (keep strata horizontal): rot in {0, mirror}
isw = math('GREATER_THAN', att.outputs['Fac'], 0.5)
def sel(a, b, t):          # t ? b : a
    return math('ADD', a, math('MULTIPLY', math('SUBTRACT', b, a), t))
def eq(x, k): return math('COMPARE', x, k) if False else _cmp(x, k)
def _cmp(x, k):
    n = node('ShaderNodeMath', operation='COMPARE'); L.new(x, n.inputs[0]); n.inputs[1].default_value = k; n.inputs[2].default_value = 0.1
    return n.outputs[0]
iu, iv = math('SUBTRACT', 1, fu), math('SUBTRACT', 1, fv)
# top: 4 rotations
ru = sel(sel(sel(fu, iv, eq(rot, 1)), iu, eq(rot, 2)), fv, eq(rot, 3))
rv = sel(sel(sel(fv, fu, eq(rot, 1)), iv, eq(rot, 2)), iu, eq(rot, 3))
# walls: mirror u when rot is odd
mu = sel(fu, iu, math('MODULO', rot, 2))
fu2, fv2 = sel(ru, mu, isw), sel(rv, fv, isw)
kz = sel(kz, ROCK, isr)                          # rocks: own row, tops and walls
kz = sel(kz, WOOD, math('GREATER_THAN', wd.outputs['Fac'], 0.5))
kz = sel(kz, LEAF, math('GREATER_THAN', lf.outputs['Fac'], 0.5))
eps = 0.999
au = math('DIVIDE', math('ADD', var, math('MULTIPLY', fu2, eps)), COLS)
av = math('DIVIDE', math('ADD', math('SUBTRACT', ROWS - 1, kz), math('MULTIPLY', fv2, eps)), ROWS)
c2 = node('ShaderNodeCombineXYZ'); L.new(au, c2.inputs[0]); L.new(av, c2.inputs[1])
tex = node('ShaderNodeTexImage', image=im, interpolation='Closest', extension='EXTEND')
L.new(c2.outputs[0], tex.inputs[0])
# vertical occlusion, per pixel: height above the face's foot -> darker near the foot
tc = node('ShaderNodeTexCoord'); ts = node('ShaderNodeSeparateXYZ'); L.new(tc.outputs['Object'], ts.inputs[0])
ft = node('ShaderNodeAttribute', attribute_name='foot', attribute_type='GEOMETRY')
ao = node('ShaderNodeMapRange', interpolation_type='SMOOTHSTEP')
L.new(math('SUBTRACT', ts.outputs[2], ft.outputs['Fac']), ao.inputs['Value'])
ao.inputs['From Min'].default_value, ao.inputs['From Max'].default_value = 0.0, AO_HEIGHT
ao.inputs['To Min'].default_value, ao.inputs['To Max'].default_value = AO_MIN, 1.0
shade = node('ShaderNodeMix', data_type='RGBA', blend_type='MULTIPLY'); shade.inputs['Factor'].default_value = 1.0
# height tint, everything (world height): linear from the ground (LOW_DARK) to the highest top (1)
tint = node('ShaderNodeMapRange', clamp=True)
L.new(gs.outputs[2], tint.inputs['Value'])
tint.inputs['From Min'].default_value, tint.inputs['From Max'].default_value = z_low, max(z_high, z_low + 1e-3)
tint.inputs['To Min'].default_value, tint.inputs['To Max'].default_value = LOW_DARK, 1.0
light = math('MULTIPLY', ao.outputs['Result'], tint.outputs['Result'])
L.new(tex.outputs[0], shade.inputs[6]); L.new(light, shade.inputs[7])   # colour A, B
unlit = node('ShaderNodeEmission'); L.new(shade.outputs[2], unlit.inputs[0])   # unlit: the texture as is
outn = node('ShaderNodeOutputMaterial'); L.new(unlit.outputs[0], outn.inputs[0])
for me in [o.data for o in map(bpy.data.objects.get, ('Mesas', 'Bridges')) if o] + list(tree_meshes):
    me.materials.clear(); me.materials.append(m)
w = bpy.data.objects.get('Water')
if w:
    wm = bpy.data.materials.get('W') or bpy.data.materials.new('W'); wm.diffuse_color = (0.2, 0.45, 0.8, 1); wm.use_nodes = True
    wn_, wl = wm.node_tree.nodes, wm.node_tree.links
    wn_.clear()                                                     # unlit too
    we = wn_.new('ShaderNodeEmission'); we.inputs[0].default_value = (0.15, 0.35, 0.7, 1)
    wg = wn_.new('ShaderNodeNewGeometry'); wz = wn_.new('ShaderNodeSeparateXYZ'); wl.new(wg.outputs['Position'], wz.inputs[0])
    wt = wn_.new('ShaderNodeMapRange'); wt.clamp = True               # the same height tint
    wl.new(wz.outputs[2], wt.inputs['Value'])
    wt.inputs['From Min'].default_value, wt.inputs['From Max'].default_value = z_low, max(z_high, z_low + 1e-3)
    wt.inputs['To Min'].default_value, wt.inputs['To Max'].default_value = LOW_DARK, 1.0
    wl.new(wt.outputs['Result'], we.inputs['Strength'])
    wl.new(we.outputs[0], wn_.new('ShaderNodeOutputMaterial').inputs[0])
    w.data.materials.clear(); w.data.materials.append(wm)

