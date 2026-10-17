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
    const string GrassMatPath = Root + "/Materials/Grass.mat";
    const string WaterMatPath = Root + "/Materials/Water.mat";
    const string WaterfallMatPath = Root + "/Materials/Waterfall.mat";
    const string PlacementsPath = Root + "/Data/tree_placements.json";
    const string FlowPath = Root + "/Textures/flow_map.png";
    const string RipplePath = Root + "/Textures/water_ripples.png";
    const string BlueNoisePath = Root + "/Textures/BlueNoise128.png";

    [System.Serializable] class Placement { public int tile; public string name; public string mesh; public float[] p; public float rz; }
    [System.Serializable] class Placements { public Placement[] items; }
    // The stratum height Blender's AtlasMat uses, and flow.py's map: its square (Blender x, y, size), top speed and
    // distances' ranges (shore outside, inside, fall lip). Written by the export.
    [System.Serializable] class Shading { public float band = 8, flowMax = 1; public float[] flowRect = { 0, 0, 1 }, flowRanges = { 8, 56, 32 }; }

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
        var atlas = GetOrCreateMaterial(AtlasMatPath, "Dophlin/Atlas");
        atlas.SetTexture("_BaseMap", AssetDatabase.LoadAssetAtPath<Texture2D>(AtlasPath));
        atlas.SetFloat("_Band", shading.band);
        var water = GetOrCreateMaterial(WaterMatPath, "Dophlin/Water");
        SetupDataTexture(FlowPath, FilterMode.Bilinear, TextureWrapMode.Clamp);
        SetupDataTexture(RipplePath, FilterMode.Point, TextureWrapMode.Repeat);
        water.SetTexture("_FlowMap", AssetDatabase.LoadAssetAtPath<Texture2D>(FlowPath));
        water.SetTexture("_RippleMap", AssetDatabase.LoadAssetAtPath<Texture2D>(RipplePath));
        water.SetVector("_FlowRect", new Vector4(shading.flowRect[0], shading.flowRect[1], 1 / shading.flowRect[2], shading.flowMax));
        water.SetVector("_ShoreRange", new Vector4(shading.flowRanges[0], shading.flowRanges[1], shading.flowRanges[2]));
        water.SetTexture("_BlueNoise", AssetDatabase.LoadAssetAtPath<Texture2D>(BlueNoisePath));
        var waterfall = GetOrCreateMaterial(WaterfallMatPath, "Dophlin/Waterfall");
        waterfall.SetTexture("_RippleMap", AssetDatabase.LoadAssetAtPath<Texture2D>(RipplePath));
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
        grass.SetFloat("_Cutout", 1);                                             // cards are alpha-cut by the _CutoutMap texture (R)
        grass.EnableKeyword("DOPHLIN_CUTOUT");                                    // (assign it on Grass.mat: white = opaque)
        EditorUtility.SetDirty(grass);
        foreach (var guid in AssetDatabase.FindAssets("t:Model", new[] { Root + "/Models" }))
            RemapMaterials(AssetDatabase.GUIDToAssetPath(guid), atlas, grass, water, waterfall);

        var old = GameObject.Find("World");
        if (old) Object.DestroyImmediate(old);
        var world = new GameObject("World");
        var tiles = new Dictionary<int, Transform>();
        for (int t = 1; t <= 4; t++)
        {
            var tile = Instantiate($"{Root}/Models/Tile{t}.fbx", world.transform);
            tile.name = $"Tile {t}";
            AddColliders(tile, "Water", "Grass");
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
        return (GameObject)PrefabUtility.InstantiatePrefab(asset, parent);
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

    // flow.py's maps: data, not colour, uncompressed (the shore distance needs every bit). The flow map is smooth
    // between texels; the ripples are read per texel and tile.
    static void SetupDataTexture(string path, FilterMode filter, TextureWrapMode wrap)
    {
        if (AssetImporter.GetAtPath(path) is not TextureImporter ti) return;     // not baked yet
        if (!ti.sRGBTexture && ti.filterMode == filter && ti.wrapMode == wrap && !ti.mipmapEnabled && ti.textureCompression == TextureImporterCompression.Uncompressed) return;
        ti.sRGBTexture = false;
        ti.filterMode = filter;
        ti.mipmapEnabled = false;
        ti.wrapMode = wrap;
        ti.alphaSource = TextureImporterAlphaSource.FromInput;
        ti.alphaIsTransparency = false;
        ti.textureCompression = TextureImporterCompression.Uncompressed;
        ti.SaveAndReimport();
    }

    static Material GetOrCreateMaterial(string path, string shader)
    {
        var mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (!mat)
        {
            mat = new Material(Shader.Find(shader));
            AssetDatabase.CreateAsset(mat, path);
        }
        mat.shader = Shader.Find(shader);
        EditorUtility.SetDirty(mat);
        return mat;
    }

    // Blender materials "Grass", "WaterMat" and "WaterfallMat" get their own; everything else (AtlasMat) gets the atlas.
    static void RemapMaterials(string path, Material atlas, Material grass, Material water, Material waterfall)
    {
        var mi = (ModelImporter)AssetImporter.GetAtPath(path);
        bool changed = mi.materialImportMode != ModelImporterMaterialImportMode.ImportStandard;
        mi.materialImportMode = ModelImporterMaterialImportMode.ImportStandard;
        var existing = mi.GetExternalObjectMap();
        var ids = new HashSet<AssetImporter.SourceAssetIdentifier>(existing.Keys);      // remapped materials no longer load as assets
        foreach (var src in AssetDatabase.LoadAllAssetsAtPath(path))
            if (src is Material m) ids.Add(new AssetImporter.SourceAssetIdentifier(m));
        foreach (var id in ids)
        {
            if (id.type != typeof(Material)) continue;
            var target = id.name == "Grass" ? grass : id.name == "WaterMat" ? water : id.name == "WaterfallMat" ? waterfall : atlas;
            if (existing.TryGetValue(id, out var cur) && cur == target) continue;
            mi.AddRemap(id, target);
            changed = true;
        }
        if (changed) mi.SaveAndReimport();
    }
}
