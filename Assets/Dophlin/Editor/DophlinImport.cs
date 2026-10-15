using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

// Sets up the meshes exported from Blender (Assets/Dophlin/Models) and builds the "World" in the open scene.
// Re-run after every Blender export: Tools > Dophlin > Rebuild World.
public static class DophlinImport
{
    const string Root = "Assets/Dophlin";
    const string AtlasPath = Root + "/Textures/tex_atlas.png";
    const string AtlasMatPath = Root + "/Materials/Atlas.mat";
    const string WaterMatPath = Root + "/Materials/Water.mat";
    const string GrassMatPath = Root + "/Materials/Grass.mat";
    const string PlacementsPath = Root + "/Data/tree_placements.json";

    [System.Serializable] class Placement { public int tile; public string name; public string mesh; public float[] p; public float rz; }
    [System.Serializable] class Placements { public Placement[] items; }
    // The values Blender's AtlasMat uses (written by the export): vertical occlusion and height tint.
    // The water distance maps (Blender's mesa_generator.py water_distances(), one per tile): texels per side, the
    // tile's size (m) and the distances' range (m).
    [System.Serializable] class WaterDistances { public int size; public float area, min, range; }
    [System.Serializable] class Shading { public float band = 8, aoHeight = 2.5f, aoMin = 0.55f, zLow, zHigh = 1, lowDark = 0.6f; }

    // Blender's "Export to Unity" writes this last, with the time: when it changes, rebuild and save.
    class AutoRebuild : AssetPostprocessor
    {
        static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
        {
            if (System.Array.IndexOf(imported, Root + "/Data/last_export.txt") < 0) return;
            EditorApplication.delayCall += RebuildAndSave;
        }
    }

    // Called by Blender's button; runs once even if the import also queued it.
    static string builtFor;
    public static void RebuildAndSave()
    {
        var stamp = File.ReadAllText(Root + "/Data/last_export.txt");
        if (stamp == builtFor) return;
        builtFor = stamp;
        RebuildWorld();
        UnityEditor.SceneManagement.EditorSceneManager.SaveScene(GameObject.Find("World").scene);
    }

    [MenuItem("Tools/Dophlin/Rebuild World")]
    public static void RebuildWorld()
    {
        SetupAtlasTexture();
        var shadingPath = Root + "/Data/shading.json";
        var shading = File.Exists(shadingPath) ? JsonUtility.FromJson<Shading>(File.ReadAllText(shadingPath)) : new Shading();
        var atlas = GetOrCreateMaterial(AtlasMatPath, "Dophlin/Atlas", shading);
        atlas.SetTexture("_BaseMap", AssetDatabase.LoadAssetAtPath<Texture2D>(AtlasPath));
        atlas.SetFloat("_Band", shading.band);
        var water = GetOrCreateMaterial(WaterMatPath, "Dophlin/Water", shading);
        var grass = AssetDatabase.LoadAssetAtPath<Material>(GrassMatPath);
        if (!grass)
        {
            grass = new Material(Shader.Find("Dophlin/Lit")) { color = new Color(0.3f, 0.55f, 0.2f) };
            AssetDatabase.CreateAsset(grass, GrassMatPath);
        }
        grass.SetFloat("_Cull", (float)UnityEngine.Rendering.CullMode.Off);      // blades render both faces
        grass.SetShaderPassEnabled("ShadowCaster", false);                        // and never cast shadows (realtime or cached clipmap)
        grass.SetFloat("_Flat", 1);                                               // lit like characters: albedo under world shadows,
        grass.EnableKeyword("DOPHLIN_FLAT");                                      // no N·L shading or self-shadow
        EditorUtility.SetDirty(grass);
        foreach (var guid in AssetDatabase.FindAssets("t:Model", new[] { Root + "/Models" }))
            RemapMaterials(AssetDatabase.GUIDToAssetPath(guid), atlas, water, grass);
        var tileWater = WaterTileMaterials(water);

        var old = GameObject.Find("World");
        if (old) Object.DestroyImmediate(old);
        var world = new GameObject("World");
        var tiles = new Dictionary<int, Transform>();
        for (int t = 1; t <= 4; t++)
        {
            var tile = Instantiate($"{Root}/Models/Tile{t}.fbx", world.transform);
            tile.name = $"Tile {t}";
            AddColliders(tile, "Water", "Grass");
            if (tileWater != null)
                foreach (var r in tile.GetComponentsInChildren<MeshRenderer>())
                    if (r.name.StartsWith("Water")) r.sharedMaterial = tileWater[t - 1];
            var trees = new GameObject($"Trees {t}").transform;
            trees.SetParent(tile.transform, false);
            tiles[t] = trees;
        }
        Instantiate($"{Root}/Models/RimWaterfall.fbx", world.transform).name = "Rim Waterfall";

        // Blender (x, y, z), Z up -> Unity (-x, z, -y), Y up; a spin of rz about Blender Z is -rz about Unity Y.
        var json = File.ReadAllText(PlacementsPath);
        var items = JsonUtility.FromJson<Placements>("{\"items\":" + json + "}").items;
        foreach (var p in items)
        {
            var tree = Instantiate($"{Root}/Models/Trees/{p.mesh}.fbx", tiles[p.tile]);
            tree.name = p.name;
            tree.transform.SetLocalPositionAndRotation(new Vector3(-p.p[0], p.p[2], -p.p[1]), Quaternion.Euler(0, -p.rz, 0));
            AddColliders(tree);
        }
        UnityEditor.SceneManagement.EditorSceneManager.MarkSceneDirty(world.scene);
        Debug.Log($"Dophlin: built World with 4 tiles and {items.Length} trees");
    }

    // Each tile's water: a variant of Water.mat (so it follows every change made to it) with the tile's distance map.
    // The map's size and range go on Water.mat. Null if the export wrote no maps.
    static Material[] WaterTileMaterials(Material water)
    {
        var infoPath = Root + "/Data/water_distances.json";
        if (!File.Exists(infoPath)) return null;
        var info = JsonUtility.FromJson<WaterDistances>(File.ReadAllText(infoPath));
        water.SetFloat("_DistanceArea", info.area);
        water.SetFloat("_DistanceMin", info.min);
        water.SetFloat("_DistanceRange", info.range);
        var mats = new Material[4];
        for (int t = 1; t <= 4; t++)
        {
            var texPath = $"{Root}/Textures/WaterDistances{t}.asset";
            var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(texPath);
            if (!tex || tex.width != info.size || tex.format != TextureFormat.RG32)
            {
                if (tex) AssetDatabase.DeleteAsset(texPath);
                tex = new Texture2D(info.size, info.size, TextureFormat.RG32, false, true);
                AssetDatabase.CreateAsset(tex, texPath);
            }
            tex.wrapMode = TextureWrapMode.Clamp;
            tex.filterMode = FilterMode.Bilinear;
            tex.LoadRawTextureData(File.ReadAllBytes($"{Root}/Data/WaterDistances{t}.bytes"));
            tex.Apply(false, false);
            EditorUtility.SetDirty(tex);

            var matPath = $"{Root}/Materials/Water Tile {t}.mat";
            var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
            if (!mat)
            {
                mat = new Material(water);
                AssetDatabase.CreateAsset(mat, matPath);
            }
            mat.parent = water;
            mat.SetTexture("_DistanceMap", tex);
            EditorUtility.SetDirty(mat);
            mats[t - 1] = mat;
        }
        AssetDatabase.SaveAssets();
        return mats;
    }

    // Static mesh colliders for the player on every mesh below root, except those whose name starts with one of skip.
    static void AddColliders(GameObject root, params string[] skip)
    {
        foreach (var mf in root.GetComponentsInChildren<MeshFilter>())
            if (!System.Array.Exists(skip, s => mf.name.StartsWith(s)))
                mf.gameObject.AddComponent<MeshCollider>().sharedMesh = mf.sharedMesh;
    }

    static GameObject Instantiate(string path, Transform parent)
    {
        var asset = AssetDatabase.LoadAssetAtPath<GameObject>(path);
        if (!asset) throw new FileNotFoundException("Missing model " + path);
        var go = (GameObject)PrefabUtility.InstantiatePrefab(asset, parent);
        return go;
    }

    // Pixel art atlas: point filtering (mips picked in the shader), no compression.
    static void SetupAtlasTexture()
    {
        var ti = (TextureImporter)AssetImporter.GetAtPath(AtlasPath);
        if (ti.filterMode == FilterMode.Point && ti.mipmapEnabled && ti.textureCompression == TextureImporterCompression.Uncompressed) return;
        ti.filterMode = FilterMode.Point;
        ti.mipmapEnabled = true;
        ti.textureCompression = TextureImporterCompression.Uncompressed;
        ti.wrapMode = TextureWrapMode.Repeat;
        ti.SaveAndReimport();
    }

    // Unlit, like the Blender materials (emission only); both share the height tint.
    static Material GetOrCreateMaterial(string path, string shader, Shading shading)
    {
        var mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (!mat)
        {
            mat = new Material(Shader.Find(shader));
            AssetDatabase.CreateAsset(mat, path);
        }
        mat.shader = Shader.Find(shader);
        mat.SetFloat("_ZLow", shading.zLow);
        mat.SetFloat("_ZHigh", shading.zHigh);
        mat.SetFloat("_LowDark", shading.lowDark);
        EditorUtility.SetDirty(mat);
        return mat;
    }

    // Blender material "W" is the water, "Grass" the grass; everything else (AtlasMat) gets the atlas.
    static void RemapMaterials(string path, Material atlas, Material water, Material grass)
    {
        var mi = (ModelImporter)AssetImporter.GetAtPath(path);
        bool changed = mi.materialImportMode != ModelImporterMaterialImportMode.ImportStandard;
        mi.materialImportMode = ModelImporterMaterialImportMode.ImportStandard;
        var existing = mi.GetExternalObjectMap();
        foreach (var src in AssetDatabase.LoadAllAssetsAtPath(path))
        {
            if (src is not Material m) continue;
            var target = m.name == "W" || m.name == "Water" ? water : m.name == "Grass" ? grass : atlas;
            var id = new AssetImporter.SourceAssetIdentifier(m);
            if (existing.TryGetValue(id, out var cur) && cur == target) continue;
            mi.AddRemap(id, target);
            changed = true;
        }
        if (changed) mi.SaveAndReimport();
    }
}
