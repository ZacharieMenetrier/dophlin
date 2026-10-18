# World: a grid of mesa tiles, side by side, each one different (its own seeds).
#   For every tile: the 3D cursor goes to its centre, then mesa_generator.py, tree.py and
#   texture_apply.py run with that tile's seeds; its objects get the tile's number
#   ("Mesas 1", "Water 1", ...) and go in its own collection ("Tile 1", trees in "Trees 1").
#   All around the grid, the outer lakes spill over the edge: one waterfall per side
#   ("Rim Waterfall"), like the others (as thick as the water, curling over the lip in 6
#   vertices), plunging down the whole cube; mitred at the corners (one closed ring). Made
#   first, so texture_apply.py textures it like the tiles' water. Then flow.py bakes where all
#   the water goes, over the whole grid. (tunnels.py, which dug tunnels through the whole cube, is
#   set aside for now: not run.)
#   Running it again replaces the tiles.
#   Fast: the tiles are made all at once, each in its own background Blender (on a copy of this file), then
#   appended here in order; flow.py runs in another one as soon as every tile's water is made.
# Usage: Run Script in Blender (the other scripts must be in FOLDER).

import bpy, bmesh, math, re, os, sys, json, shutil, subprocess, tempfile, time
import numpy as np
from mathutils import Vector

FOLDER = "/Users/zac/Documents/dophlin/Blender/"
GRID   = (2, 2)                 # tiles along x and y
WORLD_SCALE = 3.0              # the world this many times bigger (given to every script: their own
                               #   WORLD_SCALE settings are replaced by it)
SEEDS  = None                   # one per tile (mesa_generator SEED, tree.py SEED and PLACE_SEED);
                                #   None: 1, 2, 3, ... (every tile different, whatever the grid)


def run(name, main=True, **settings):
    """Run a script from FOLDER, with some of its settings (top-level `NAME = value` lines)
    replaced. Returns its globals; main=False runs it as a module (its `__main__` part skipped)."""
    src = open(FOLDER + name).read()
    for k, v in settings.items():
        src, n = re.subn(rf"^{k}(\s*)=\s*[^#\n]*?(\s*#.*)?$", lambda m: f"{k}{m.group(1)}= {v!r}{m.group(2) or ''}", src, count=1, flags=re.M)
        assert n == 1, f"{name}: no setting {k}"
    g = {"__name__": "__main__" if main else name[:-3]}
    exec(compile(src, name, "exec"), g)
    return g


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
    remove([o for o in bpy.data.objects if o.name in ("Mesas", "Bridges", "Water", "Waterfalls", "Grass", "Rim Waterfall")])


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
    for c in range(4):                           # a band of quads between each two corners
        a_, b_ = c * m, (c + 1) % 4 * m
        for i in range(m):
            j = (i + 1) % m
            faces.append((a_ + i, b_ + i, b_ + j, a_ + j))
    me = bpy.data.meshes.new("Rim Waterfall")
    me.from_pydata(verts, [], faces)
    me.attributes.new("lip", 'FLOAT', 'FACE').data.foreach_set('value', [lip + deep] * len(faces))   # as mesa_generator's falls
    me.attributes.new("base", 'FLOAT', 'FACE').data.foreach_set('value', [bottom] * len(faces))
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new("Rim Waterfall", me)
    bpy.context.scene.collection.objects.link(o)
    return o


def blender(blend, log, job, *args):
    """A background Blender on `blend` running a job of this script (tile_job, flow_job), its output in `log`."""
    with open(log, "w") as f:
        p = subprocess.Popen([bpy.app.binary_path, "-b", "--factory-startup", blend, "--python-exit-code", "1",
                              "--python", FOLDER + "world.py", "--", "--dophlin-job", job, *map(str, args)],
                             stdout=f, stderr=subprocess.STDOUT)
    p.log = log
    return p


def finish(p):
    """Wait for a background Blender and print its output."""
    p.wait()
    print(open(p.log).read())
    if p.returncode:
        raise RuntimeError(f"Background Blender failed, see {p.log}")


def tile_job(out, n, seed):
    """Tile n, alone in a background Blender: mesa_generator.py, tree.py and texture_apply.py with its
    seed at its place, its objects numbered; its collection and the (textured) Rim Waterfall saved to out,
    its water and falls to water{n}.blend as soon as they're final (flow.py can start)."""
    n, seed = int(n), int(seed)
    size = setting("mesa_generator.py", "AREA") * WORLD_SCALE
    scene = bpy.context.scene
    tile = bpy.data.collections.new(f"Tile {n}")
    scene.collection.children.link(tile)
    bpy.context.view_layer.active_layer_collection = layer_collection(bpy.context.view_layer.layer_collection, tile)
    scene.cursor.location = Vector(((n - 1) % GRID[0] * size, (n - 1) // GRID[0] * size, 0))
    print(f"--- Tile {n}: seed {seed} at {tuple(scene.cursor.location)}")
    def water_ready(*objs):
        bpy.data.libraries.write(out + ".water", {o for o in objs if o})
        os.replace(out + ".water", f"{os.path.dirname(out)}/water{n}.blend")
    run("mesa_generator.py", False, SEED=seed, WORLD_SCALE=WORLD_SCALE)["generate"](water_ready)
    run("tree.py", SEED=seed, PLACE_SEED=seed, WORLD_SCALE=WORLD_SCALE)
    run("texture_apply.py", WORLD_SCALE=WORLD_SCALE)
    for name in ("Mesas", "Bridges", "Water", "Waterfalls", "Grass"):
        o = bpy.data.objects.get(name)
        if o:
            o.name = o.data.name = f"{name} {n}"
    trees = bpy.data.collections.get("Trees")
    if trees:
        scene.collection.children.unlink(trees)
        tile.children.link(trees)
        trees.name = f"Trees {n}"
    bpy.data.libraries.write(out, {tile, bpy.data.objects["Rim Waterfall"]})


def flow_job(tmp, tiles):
    """flow.py alone in a background Blender, on the tiles' water and falls (numbered as in the tiles);
    the scene values it sets saved to flow.json."""
    for n in range(1, int(tiles) + 1):
        with bpy.data.libraries.load(f"{tmp}/water{n}.blend") as (src, dst):
            dst.objects = src.objects
        for o in dst.objects:
            o.name = f"{o.name} {n}"
            bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    run("flow.py")
    sc = bpy.context.scene
    json.dump({k: sc[k].to_list() if hasattr(sc[k], "to_list") else sc[k] for k in ("flow_rect", "flow_vmax", "flow_ranges")},
              open(f"{tmp}/flow.json", "w"))


def append_tiles(tmp, tiles, rim):
    """The tiles' collections, appended in order (clashing names, the trees', get Blender's next free
    number), and the textured Rim Waterfall. Each tile brought its own copy of the materials and images: merged into one
    each, the materials as the last tile left them (texture_apply.py rebuilds them every tile)."""
    kinds = ("materials", "images")
    groups = {k: {} for k in kinds}
    for d in (d for k in kinds for d in getattr(bpy.data, k)):
        groups[d.id_type.lower() + "s"].setdefault(re.sub(r"\.\d{3,}$", "", d.name), []).append(d)
    for n in range(1, tiles + 1):
        old = {k: set(getattr(bpy.data, k)) for k in kinds}
        with bpy.data.libraries.load(f"{tmp}/tile{n}.blend") as (src, dst):
            dst.collections, dst.objects = [f"Tile {n}"], ["Rim Waterfall"]
        bpy.context.scene.collection.children.link(dst.collections[0])
        new_rim = dst.objects[0]
        if n == tiles:
            rim.data, new_rim.data = new_rim.data, rim.data
        me = new_rim.data
        bpy.data.objects.remove(new_rim); bpy.data.meshes.remove(me)
        for k in kinds:
            for d in getattr(bpy.data, k):
                if d not in old[k]:
                    groups[k].setdefault(re.sub(r"\.\d{3,}$", "", d.name), []).append(d)
    rim.data.name = "Rim Waterfall"
    for k in kinds:
        for base, ds in groups[k].items():
            keep = ds[-1] if k == "materials" else ds[0]
            for d in ds:
                if d != keep:
                    d.user_remap(keep); getattr(bpy.data, k).remove(d)
            keep.name = base
    bpy.context.view_layer.update()             # the appended objects' world matrices (not saved in files)


def world():
    clear()
    size = setting("mesa_generator.py", "AREA") * WORLD_SCALE
    scene = bpy.context.scene
    rim = rim_waterfall(size)
    tmp = tempfile.mkdtemp(prefix="dophlin_world_")
    base = f"{tmp}/base.blend"
    bpy.ops.wm.save_as_mainfile(filepath=base, copy=True, check_existing=False)
    tiles, running = GRID[0] * GRID[1], []
    for n in range(1, tiles + 1):
        if len(running) >= (os.cpu_count() or 4):
            finish(running.pop(0))
        running.append(blender(base, f"{tmp}/tile{n}.log", "tile", f"{tmp}/tile{n}.blend", n, SEEDS[(n - 1) % len(SEEDS)] if SEEDS else n))
    while not all(os.path.exists(f"{tmp}/water{n}.blend") for n in range(1, tiles + 1)) and \
            all(p.poll() is None for p in running):  # (a tile that stopped: finish() says why)
        time.sleep(0.05)
    flow = blender(base, f"{tmp}/flow.log", "flow", tmp, tiles)
    for p in running:
        finish(p)
    append_tiles(tmp, tiles, rim)
    bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection
    finish(flow)
    for k, v in json.load(open(f"{tmp}/flow.json")).items():
        scene[k] = v
    shutil.rmtree(tmp)


if __name__ == "__main__":
    if "--dophlin-job" in sys.argv:            # a background Blender started by world()
        job, *args = sys.argv[sys.argv.index("--dophlin-job") + 1:]
        {"tile": tile_job, "flow": flow_job}[job](*args)
    else:
        world()
