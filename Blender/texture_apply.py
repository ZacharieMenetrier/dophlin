"""Run in Blender (Scripting tab) AFTER mesa_generator.py: applies the debug atlas to Mesas, Bridges,
Water (and the Rim Waterfall when world.py made it) and the trees.
View it in Material Preview or Rendered shading."""

import bpy, bmesh, re, numpy as np
from mathutils import Matrix

TILE = 4.0          # metres per texture tile (the texel density: kept whatever WORLD_SCALE)
CELL = 32           # pixels per tile
COLS, ROWS = 4, 7
ROCK, WOOD, LEAF = 4, 5, 6   # their atlas rows (from the top)
WORLD_SCALE = 3.0   # the world's scale (mesa_generator.py WORLD_SCALE): the strata grow with the cliffs
BAND = 8.0 * WORLD_SCALE   # height of a colour stratum (m)


bpy.context.view_layer.update()    # world matrices of objects just made (e.g. away from the origin)

# ---------- atlas ----------
# 4x7 tiles of 32 px; rows from the top: ground, cliff strata A, B, unused (was water), rocks (stubs + debris),
# tree wood (trunks + branches), leaves (tree pads)
ATLAS = "/Users/zac/Documents/dophlin/Assets/Dophlin/Textures/tex_atlas.png"
im = bpy.data.images.load(ATLAS, check_existing=True)

# ---------- UVs + kind per face ----------
def project(me, mw, tree=False):
    """Box-project UVs (TILE m per tile) from `mw @` the mesh's coordinates and set `kind`
    (0 top or turf, 1-3 wall stratum). Trees: their linked copies share the mesh, so the mesh's own
    coordinates (mw = identity), and `wood` = 1 on faces that are not leaves."""
    bm = bmesh.new(); bm.from_mesh(me)
    uv = bm.loops.layers.uv.verify()
    kind = bm.faces.layers.float.get('kind') or bm.faces.layers.float.new('kind')
    turf = bm.faces.layers.int.get('turf')     # turf hanging over the walls' top edges: like the ground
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
        f[kind] = 0 if f.normal.z > 0.7 or turf and f[turf] else 1 + int(z // BAND) % 2
        if tree:
            f[wood] = 0 if f[leaf] else 1
    bm.to_mesh(me); bm.free()

for name in ('Mesas', 'Bridges'):
    o = bpy.data.objects.get(name)
    if o: project(o.data, o.matrix_world)
for name in ('Water', 'Rim Waterfall', 'Waterfalls'):
    o = bpy.data.objects.get(name)
    if o: project(o.data, o.matrix_world)
trees = bpy.data.collections.get('Trees')
tree_objs = [o for o in trees.all_objects if o.type == 'MESH'] if trees else []
tree_meshes = {o.data for o in tree_objs}
for o in tree_objs:
    if o.data.users == 1:                       # placed once (the rocks)
        project(o.data, o.matrix_world)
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
band = math('ADD', 1, math('MODULO', math('ADD', math('FLOOR', math('DIVIDE', gs.outputs[2], BAND)), 300), 2))   # +300 (even): MODULO truncates, walls below z=0 would fall to row 0
kz = math('MULTIPLY', band, math('GREATER_THAN', att.outputs['Fac'], 0.5))   # per pixel: strata follow world height
rk = node('ShaderNodeAttribute', attribute_name='rock', attribute_type='GEOMETRY')   # 0 where missing
isr = math('GREATER_THAN', rk.outputs['Fac'], 0.5)
wd = node('ShaderNodeAttribute', attribute_name='wood', attribute_type='GEOMETRY')   # trees only
lf = node('ShaderNodeAttribute', attribute_name='leaf', attribute_type='GEOMETRY')   # trees
cmb = node('ShaderNodeCombineXYZ'); L.new(tu, cmb.inputs[0]); L.new(tv, cmb.inputs[1]); L.new(kz, cmb.inputs[2])
wn = node('ShaderNodeTexWhiteNoise', noise_dimensions='3D'); L.new(cmb.outputs[0], wn.inputs[0])
sc = node('ShaderNodeSeparateColor'); L.new(wn.outputs['Color'], sc.inputs[0])
var = math('FLOOR', math('MULTIPLY', sc.outputs[0], COLS))
rot = math('FLOOR', math('MULTIPLY', sc.outputs[1], 4))
# walls only mirror horizontally (keep strata horizontal): rot in {0, mirror}
isw = math('GREATER_THAN', att.outputs['Fac'], 0.5)
def sel(a, b, t):          # t ? b : a
    return math('ADD', a, math('MULTIPLY', math('SUBTRACT', b, a), t))
def eq(x, k):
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
unlit = node('ShaderNodeEmission'); L.new(tex.outputs[0], unlit.inputs[0])   # unlit: the texture as is
outn = node('ShaderNodeOutputMaterial'); L.new(unlit.outputs[0], outn.inputs[0])
for me in [o.data for o in map(bpy.data.objects.get, ('Mesas', 'Bridges')) if o] + list(tree_meshes):
    me.materials.clear(); me.materials.append(m)
# water: its own material (Dophlin/Water in Unity), a flat colour here
w = bpy.data.materials.get('WaterMat')
if w: bpy.data.materials.remove(w)
w = bpy.data.materials.new('WaterMat'); w.use_nodes = True
w.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.13, 0.45, 0.42, 1)
for o in bpy.data.objects:                     # every tile's water (world.py runs this per tile: "Water 1", ...)
    if o.type == 'MESH' and re.fullmatch(r"Water( \d+)?|Rim Waterfall", o.name):
        o.data.materials.clear(); o.data.materials.append(w)
f = bpy.data.materials.get('WaterfallMat') or bpy.data.materials.new('WaterfallMat')   # the waterfalls' own (Dophlin/Waterfall in Unity)
f.use_nodes = True
f.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.2, 0.78, 0.95, 1)
for o in bpy.data.objects:
    if o.type == 'MESH' and re.fullmatch(r"Waterfalls( \d+)?", o.name):
        o.data.materials.clear(); o.data.materials.append(f)
