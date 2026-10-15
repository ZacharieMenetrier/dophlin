# World: a grid of mesa tiles, side by side, each one different (its own seeds).
#   For every tile: the 3D cursor goes to its centre, then mesa_generator.py, tree.py and
#   texture_apply.py run with that tile's seeds; its objects get the tile's number
#   ("Mesas 1", "Water 1", ...) and go in its own collection ("Tile 1", trees in "Trees 1").
#   All around the grid, the outer lakes spill over the edge: one waterfall per side
#   ("Rim Waterfall"), like the others (as thick as the water, curling over the lip in 6
#   vertices), plunging down the whole cube; mitred at the corners (one closed ring). Its UV
#   map "Flow" is like the other waterfalls': meters, U around the grid, V down the water's way.
#   Running it again replaces the tiles.
# Usage: Run Script in Blender (the other scripts must be in FOLDER).

import bpy, bmesh, math, re
import numpy as np
from mathutils import Vector

FOLDER = "/Users/zac/Documents/dophlin/Blender/"
GRID   = (2, 2)                 # tiles along x and y
WORLD_SCALE = 3.0              # the world this many times bigger (given to every script: their own
                               #   WORLD_SCALE settings are replaced by it)
SEEDS  = None                   # one per tile (mesa_generator SEED, tree.py SEED and PLACE_SEED);
                                #   None: 1, 2, 3, ... (every tile different, whatever the grid)


def run(name, **settings):
    """Run a script from FOLDER, with some of its settings (top-level `NAME = value` lines)
    replaced."""
    src = open(FOLDER + name).read()
    for k, v in settings.items():
        src, n = re.subn(rf"^{k}(\s*)=\s*[^#\n]*?(\s*#.*)?$", lambda m: f"{k}{m.group(1)}= {v!r}{m.group(2) or ''}", src, count=1, flags=re.M)
        assert n == 1, f"{name}: no setting {k}"
    exec(compile(src, name, "exec"), {"__name__": "__main__"})


def setting(name, key):
    return float(re.search(rf"^{key}\s*=\s*([\d.]+)", open(FOLDER + name).read(), re.M).group(1))


def remove(objs):
    meshes = {o.data for o in objs if o.type == 'MESH'}
    for o in objs:
        bpy.data.objects.remove(o)
    for me in meshes:
        if me.users == 0:
            bpy.data.meshes.remove(me)


def layer_collection(lc, col):
    if lc.collection == col:
        return lc
    for c in lc.children:
        found = layer_collection(c, col)
        if found:
            return found


def clear():
    """The tiles of an earlier run, and a single world made by the scripts on their own."""
    for col in [c for c in bpy.data.collections if re.fullmatch(r"(Tile|Trees) \d+|Trees", c.name)]:
        remove(list(col.objects))
        bpy.data.collections.remove(col)
    remove([o for o in bpy.data.objects if o.name in ("Mesas", "Bridges", "Water", "Grass", "Rim Waterfall")])


def rim_waterfall(size):
    """The waterfall all around the grid: the profile of the other waterfalls (across the lip:
    the cube's side, at the outer lakes' floor) swept around the grid's outline, one closed
    ring, mitred at the corners (the profile turns the corner along its diagonal)."""
    depth = setting("mesa_generator.py", "LAKE_DEPTH") * WORLD_SCALE
    deep = setting("mesa_generator.py", "WATER_LEVEL") * depth
    lip, bottom = -depth, -size                  # the outer lakes' floor; the cube's bottom
    prof = [(0.0, bottom), (deep, bottom)] + \
           [(deep * math.cos(a), lip + deep * math.sin(a)) for a in np.linspace(0, math.pi / 2, 6)]
    prof[-1] = (0.0, lip + deep)                 # on the cube's side, level with the water
    x0, y0 = -size / 2, -size / 2                # the grid's outline, counter-clockwise,
    x1, y1 = (GRID[0] - 0.5) * size, (GRID[1] - 0.5) * size   # with the outward diagonal at each
    corners = [((x0, y0), (-1, -1)), ((x1, y0), (1, -1)), ((x1, y1), (1, 1)), ((x0, y1), (-1, 1))]   # corner
    verts, faces, m = [], [], len(prof)
    for (cx, cy), (dx, dy) in corners:           # the profile at each corner: s out along both sides
        verts += [(cx + dx * s_, cy + dy * s_, z) for s_, z in prof]
    down = [0.0] * m                             # V: along the water's way from the top
    for i in range(m - 2, 0, -1):
        down[i] = down[i + 1] + math.dist(prof[i], prof[i + 1])
    down[0] = down[1]
    flow = []                                    # U: around the grid along the cube's side
    for c in range(4):                           # a band of quads between each two corners
        a_, b_ = c * m, (c + 1) % 4 * m
        u0 = sum(math.dist(corners[k][0], corners[(k + 1) % 4][0]) for k in range(c))
        u1 = u0 + math.dist(corners[c][0], corners[(c + 1) % 4][0])
        for i in range(m):
            j = (i + 1) % m
            faces.append((a_ + i, b_ + i, b_ + j, a_ + j))
            flow.append([(u0, down[i]), (u1, down[i]), (u1, down[j]), (u0, down[j])])
    me = bpy.data.meshes.new("Rim Waterfall")
    me.from_pydata(verts, [], faces)
    uv = me.uv_layers.new(name="Flow")
    for poly, corners_uv in zip(me.polygons, flow):
        for li, co in zip(poly.loop_indices, corners_uv):
            uv.data[li].uv = co
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    if bpy.data.materials.get("W"):
        me.materials.append(bpy.data.materials["W"])
    o = bpy.data.objects.new("Rim Waterfall", me)
    bpy.context.scene.collection.objects.link(o)
    return o


def world():
    clear()
    size = setting("mesa_generator.py", "AREA") * WORLD_SCALE
    scene = bpy.context.scene
    cursor = scene.cursor.location.copy()
    for t in range(GRID[0] * GRID[1]):
        n = t + 1
        seed = SEEDS[t % len(SEEDS)] if SEEDS else n
        i, j = t % GRID[0], t // GRID[0]
        tile = bpy.data.collections.new(f"Tile {n}")
        scene.collection.children.link(tile)
        bpy.context.view_layer.active_layer_collection = layer_collection(bpy.context.view_layer.layer_collection, tile)
        scene.cursor.location = Vector((i * size, j * size, 0))
        print(f"--- Tile {n}: seed {seed} at {tuple(scene.cursor.location)}")
        run("mesa_generator.py", SEED=seed, WORLD_SCALE=WORLD_SCALE)
        run("tree.py", SEED=seed, PLACE_SEED=seed, WORLD_SCALE=WORLD_SCALE)
        run("texture_apply.py", WORLD_SCALE=WORLD_SCALE)
        for name in ("Mesas", "Bridges", "Water", "Grass"):
            o = bpy.data.objects.get(name)
            if o:
                o.name = o.data.name = f"{name} {n}"
        trees = bpy.data.collections.get("Trees")
        if trees:
            scene.collection.children.unlink(trees)
            tile.children.link(trees)
            trees.name = f"Trees {n}"
    rim_waterfall(size)
    scene.cursor.location = cursor
    bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection


if __name__ == "__main__":
    world()
