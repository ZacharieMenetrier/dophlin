"""Blender add-on: a one-click "Export to Unity" button (3D View > sidebar (N) > Dophlin tab).
Exports the world to the Unity project; Unity then rebuilds its "World" and saves the scene by itself
(Assets/Dophlin/Editor/DophlinImport.cs). Run after world.py + texture_apply.py."""

bl_info = {
    "name": "Dophlin: Export to Unity",
    "blender": (4, 0, 0),
    "category": "Import-Export",
    "location": "3D View > Sidebar > Dophlin",
}

import bpy, os, json, math, subprocess, time
import numpy as np

PROJECT = "/Users/zac/Documents/dophlin"
A = PROJECT + "/Assets/Dophlin"
SCRIPTS = PROJECT + "/Blender"      # world.py, mesa_generator.py, tree.py, texture_apply.py, flow.py
TILES = 4
GRASS_CELL = 128.0      # m: each tile's grass goes to Unity cut into square cells this wide, so cells out of view are culled
UNITY_CLI = os.path.expanduser("~/.unity/bin/unity")


def export_fbx(objs, path):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs: o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.fbx(filepath=path, use_selection=True, object_types={'MESH'},
                             apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
                             bake_space_transform=True, mesh_smooth_type='FACE', path_mode='STRIP',
                             embed_textures=False, add_leaf_bones=False, bake_anim=False,
                             colors_type='LINEAR')


# ---------- what texture_apply.py's shader reads, as data FBX carries ----------
# Per face attributes (kind, rock, wood, leaf, lip, base) -> per corner:
#   colour "UnityFlags": r wall (kind > 0.5), g rock, b wood, a leaf
#   UV map  "UnityLip": u = lip (water: the water's top at a waterfall's lip, -1e4 elsewhere),
#                     v = base (water: the water's top where a waterfall lands)
# Added before the export, removed after: the Blender meshes are left as they were.
FLAGS, LIP = "UnityFlags", "UnityLip"

def face_values(me, name, default):
    a = me.attributes.get(name)
    v = np.full(len(me.polygons), default, dtype=np.float32)
    if a and a.domain == 'FACE':
        a.data.foreach_get("value", v)
    return v

def add_shading_data(me):
    if me.attributes.get(FLAGS) or not me.uv_layers:
        return False
    n = len(me.polygons)
    per_face = np.stack([face_values(me, "kind", 0) > 0.5, face_values(me, "rock", 0) > 0.5,
                         face_values(me, "wood", 0) > 0.5, face_values(me, "leaf", 0) > 0.5], 1).astype(np.float32)
    totals = np.empty(n, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    face_of_loop = np.repeat(np.arange(n), totals)
    col = me.color_attributes.new(FLAGS, 'BYTE_COLOR', 'CORNER')
    col.data.foreach_set("color", per_face[face_of_loop].ravel())
    uv = me.uv_layers.new(name=LIP)
    lip = face_values(me, "lip", -1e4)[face_of_loop]
    base = face_values(me, "base", 0)[face_of_loop]
    uv.data.foreach_set("uv", np.stack([lip, base], 1).ravel())
    me.color_attributes.active_color = col
    return True

def remove_shading_data(me):
    if me.attributes.get(FLAGS): me.color_attributes.remove(me.color_attributes[FLAGS])
    if me.uv_layers.get(LIP): me.uv_layers.remove(me.uv_layers[LIP])

def shading_settings():
    """The values texture_apply.py baked into AtlasMat: the stratum height."""
    s = {"band": 8.0}
    m = bpy.data.materials.get("AtlasMat")
    if m and "band" in m: s["band"] = float(m["band"])
    sc = bpy.context.scene                       # flow.py's map: its square (Blender x, y, size), top speed
    if "flow_rect" in sc: s["flowRect"], s["flowMax"] = list(sc["flow_rect"]), float(sc["flow_vmax"])
    if "flow_ranges" in sc: s["flowRanges"] = list(sc["flow_ranges"])   # and its distances' ranges
    return s


def grass_cells(g):
    """Grass object g cut into temporary objects, one per GRASS_CELL square of the world (by each card's centre),
    named "<g> <i>": the Blender scene keeps one grass object per tile. Cards keep their UVs and material."""
    me = g.data
    n = len(me.polygons)
    if not n: return []
    st, tot, cen = np.empty(n, int), np.empty(n, int), np.empty(n * 3)
    me.polygons.foreach_get("loop_start", st); me.polygons.foreach_get("loop_total", tot); me.polygons.foreach_get("center", cen)
    vi = np.empty(len(me.loops), int); me.loops.foreach_get("vertex_index", vi)
    uv = np.empty(len(me.loops) * 2, np.float32); me.uv_layers[0].data.foreach_get("uv", uv)
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(g.matrix_world)
    xy = cen.reshape(-1, 3) @ mw[:2, :3].T + mw[:2, 3]
    cell = np.floor(xy / GRASS_CELL).astype(np.int64)
    key = cell[:, 0] * 1000003 + cell[:, 1]
    order = np.argsort(key, kind="stable")
    cells = []
    for i, faces in enumerate(np.split(order, np.flatnonzero(np.diff(key[order])) + 1)):
        t = tot[faces]
        loops = np.repeat(st[faces] - (np.cumsum(t) - t), t) + np.arange(t.sum())
        verts, inv = np.unique(vi[loops], return_inverse=True)
        c = bpy.data.meshes.new(f"{me.name} {i}")
        c.vertices.add(len(verts)); c.vertices.foreach_set("co", co.reshape(-1, 3)[verts].ravel())
        c.loops.add(len(loops)); c.loops.foreach_set("vertex_index", inv)
        c.polygons.add(len(faces)); c.polygons.foreach_set("loop_start", np.cumsum(t) - t)
        if not c.polygons[0].is_property_readonly("loop_total"):
            c.polygons.foreach_set("loop_total", t)
        c.update(calc_edges=True)
        c.uv_layers.new(name="UVMap").data.foreach_set("uv", uv.reshape(-1, 2)[loops].ravel())
        for m in me.materials: c.materials.append(m)
        o = bpy.data.objects.new(f"{g.name} {i}", c)
        o.matrix_world = g.matrix_world
        bpy.context.scene.collection.objects.link(o)
        cells.append(o)
    return cells

def remove_objects(objs):
    for o in objs:
        me = o.data
        bpy.data.objects.remove(o); bpy.data.meshes.remove(me)


def export_world():
    for d in ("Models/Trees", "Textures", "Data"):
        os.makedirs(f"{A}/{d}", exist_ok=True)
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    selected, active = list(bpy.context.selected_objects), bpy.context.view_layer.objects.active
    meshes = {o.data for o in bpy.data.objects if o.type == 'MESH'}
    added = [me for me in meshes if add_shading_data(me)]
    try:
        return export_all()
    finally:
        for me in added: remove_shading_data(me)
        bpy.ops.object.select_all(action='DESELECT')
        for o in selected: o.select_set(True)
        bpy.context.view_layer.objects.active = active


def export_all():
    # tiles: land, tunnels, bridges, water, grass (in cells) and the rocks (placed once)
    for t in range(1, TILES + 1):
        rocks = [o for o in bpy.data.collections[f"Trees {t}"].objects if o.name.startswith("Rocks")]
        grass = [c for o in list(bpy.data.collections[f"Tile {t}"].objects) if o.name.startswith("Grass") for c in grass_cells(o)]
        try:
            export_fbx([o for n in ("Mesas", "Tunnels", "Bridges", "Water", "Waterfalls") if (o := bpy.data.objects.get(f"{n} {t}"))] + grass + rocks, f"{A}/Models/Tile{t}.fbx")
        finally:
            remove_objects(grass)
    export_fbx([bpy.data.objects["Rim Waterfall"]], f"{A}/Models/RimWaterfall.fbx")

    # trees: each design once, at the origin, + where its copies go
    trees = [o for t in range(1, TILES + 1) for o in bpy.data.collections[f"Trees {t}"].objects
             if not o.name.startswith("Rocks")]
    for f in os.listdir(f"{A}/Models/Trees"):            # designs from a previous run
        if f.endswith(".fbx"):
            os.remove(f"{A}/Models/Trees/{f}")
    def design(me): return "Tree_" + me.name.replace(".", "_")
    for me in {o.data for o in trees}:
        tmp = bpy.data.objects.new(design(me), me); bpy.context.scene.collection.objects.link(tmp)
        export_fbx([tmp], f"{A}/Models/Trees/{tmp.name}.fbx")
        bpy.data.objects.remove(tmp)
    place = [{"tile": int(o.users_collection[0].name.split()[-1]), "name": o.name, "mesh": design(o.data),
              "p": list(o.location), "rz": math.degrees(o.rotation_euler.z)} for o in trees]
    json.dump(place, open(f"{A}/Data/tree_placements.json", "w"))
    json.dump(shading_settings(), open(f"{A}/Data/shading.json", "w"))
    # written last, always different: Unity rebuilds the World when it sees this file change
    open(f"{A}/Data/last_export.txt", "w").write(time.strftime("%Y-%m-%d %H:%M:%S"))
    return len({p["mesh"] for p in place}), len(place)


def poke_unity():
    """Ask the open Unity Editor to import and rebuild now (else it does when you click into it)."""
    try:
        r = subprocess.run([UNITY_CLI, "command", "eval", "--project-path", PROJECT, "--no-banner",
                            "--timeout", "300", "--code", "UnityEditor.AssetDatabase.Refresh(); DophlinImport.RebuildAndSave(); return \"ok\";"],
                           capture_output=True, text=True, timeout=330)
        return r.returncode == 0
    except Exception:
        return False


class DOPHLIN_OT_export_unity(bpy.types.Operator):
    bl_idname = "dophlin.export_unity"
    bl_label = "Export to Unity"
    bl_description = "Export the tiles, trees and atlas to the Unity project; Unity rebuilds its World"

    def execute(self, context):
        try:
            designs, trees = export_world()
        except KeyError as e:
            self.report({'ERROR'}, f"Missing {e} - generate the world first")
            return {'CANCELLED'}
        live = poke_unity()
        self.report({'INFO'}, f"Exported {TILES} tiles, {designs} tree designs, {trees} trees"
                    + (" - Unity is rebuilding" if live else " - click into Unity to rebuild"))
        return {'FINISHED'}


KEEP = {'texts', 'screens', 'workspaces', 'window_managers', 'scenes', 'brushes', 'palettes',
        'fonts', 'cache_files', 'libraries'}     # the UI, the scripts themselves, the scene container

def wipe_scene():
    """Delete every datablock (objects, meshes, materials, images, collections, node groups, ...)."""
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for sc in bpy.data.scenes:                      # collections hold the objects: clear their links first
        for o in list(sc.collection.objects): sc.collection.objects.unlink(o)
        for c in list(sc.collection.children): sc.collection.children.unlink(c)
    for name in dir(bpy.data):
        coll = getattr(bpy.data, name, None)
        if name in KEEP or not isinstance(coll, bpy.types.bpy_prop_collection) or not hasattr(coll, 'remove'): continue
        for idb in list(coll):
            try: coll.remove(idb, do_unlink=True)
            except (TypeError, RuntimeError, ReferenceError, AttributeError): pass
    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)


class DOPHLIN_OT_generate_world(bpy.types.Operator):
    bl_idname = "dophlin.generate_world"
    bl_label = "Generate World"
    bl_description = "Run world.py: for every tile the mesas, then the trees, then the textures (deletes everything in the scene first)"

    def execute(self, context):
        wipe_scene()
        path = os.path.join(SCRIPTS, "world.py")
        try:
            exec(compile(open(path).read(), path, "exec"), {"__name__": "__main__"})
        except Exception as e:
            self.report({'ERROR'}, f"World generation failed: {e}")
            raise
        self.report({'INFO'}, "World generated (mesas, trees, textures)")
        return {'FINISHED'}


class DOPHLIN_PT_unity(bpy.types.Panel):
    bl_space_type, bl_region_type = 'VIEW_3D', 'UI'
    bl_category, bl_label = "Dophlin", "Unity"

    def draw(self, context):
        self.layout.operator(DOPHLIN_OT_generate_world.bl_idname, icon='WORLD')
        self.layout.operator(DOPHLIN_OT_export_unity.bl_idname, icon='EXPORT')


classes = (DOPHLIN_OT_generate_world, DOPHLIN_OT_export_unity, DOPHLIN_PT_unity)

def register():
    for c in classes: bpy.utils.register_class(c)

def unregister():
    for c in reversed(classes): bpy.utils.unregister_class(c)

if __name__ == "__main__":      # run from the Scripting tab: just export
    print("Exported %d tree designs, %d trees" % export_world())
