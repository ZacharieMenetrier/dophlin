using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

// Bakes a procedural cumulus into two six-way lighting textures (Dophlin/SixWayCloud) and scatters cards of it
// around the island: Tools > Dophlin > Generate Clouds. A first pass meant for iteration, not final art.
public static class CloudFieldGenerator
{
    const string Root = "Assets/Dophlin";
    const string TexA = Root + "/Textures/CloudSixWayA.png", TexB = Root + "/Textures/CloudSixWayB.png";
    const string MaterialPath = Root + "/Materials/SixWayCloud.mat";
    const int N = 128;                       // volume and texture resolution
    const float ViewDensity = 0.12f;         // extinction per voxel towards the viewer
    const float LightDensity = 0.05f;        // softer towards the sun: cheap stand-in for multiple scattering

    [MenuItem("Tools/Dophlin/Generate Clouds")]
    public static void Generate()
    {
        Bake();
        BuildField();
    }

    static void Bake()
    {
        var density = new float[N * N * N];
        int Index(int x, int y, int z) => (z * N + y) * N + x;
        var rng = new System.Random(7);

        // Cumulus: overlapping spheres sitting on a flat base, eroded by noise.
        var blobs = new Vector4[9];
        for (int i = 0; i < blobs.Length; i++)
        {
            float r = Mathf.Lerp(0.14f, 0.28f, (float)rng.NextDouble());
            float x = Mathf.Lerp(0.25f, 0.75f, (float)rng.NextDouble());
            float y = 0.32f + r * Mathf.Lerp(0.3f, 1.1f, (float)rng.NextDouble());
            float z = Mathf.Lerp(0.4f, 0.6f, (float)rng.NextDouble());
            blobs[i] = new Vector4(x, y, z, r);
        }
        for (int z = 0; z < N; z++)
            for (int y = 0; y < N; y++)
                for (int x = 0; x < N; x++)
                {
                    var p = new Vector3((x + 0.5f) / N, (y + 0.5f) / N, (z + 0.5f) / N);
                    float d = 0;
                    foreach (var b in blobs) d = Mathf.Max(d, 1 - Vector3.Distance(p, b) / b.w);
                    float noise = Noise(p * 6) * 0.5f + Noise(p * 13) * 0.3f + Noise(p * 27) * 0.2f;
                    d = Mathf.Clamp01(d * 1.6f - 0.5f + (noise - 0.5f) * 0.9f);
                    d *= Mathf.Clamp01((p.y - 0.3f) * 25);     // flat base
                    density[Index(x, y, z)] = d;
                }

        // Optical depth from each voxel to the volume's border, towards each of the six light directions.
        var axes = new[] { new Vector3Int(1, 0, 0), new Vector3Int(-1, 0, 0), new Vector3Int(0, 1, 0), new Vector3Int(0, -1, 0), new Vector3Int(0, 0, 1), new Vector3Int(0, 0, -1) };
        var toLight = new float[6][];
        for (int k = 0; k < 6; k++)
        {
            var depth = toLight[k] = new float[N * N * N];
            var a = axes[k];
            for (int z0 = 0; z0 < N; z0++)
                for (int y0 = 0; y0 < N; y0++)
                    for (int x0 = 0; x0 < N; x0++)
                    {
                        // Walk from the border inwards so each voxel reuses its neighbour's sum.
                        int x = a.x > 0 ? N - 1 - x0 : x0, y = a.y > 0 ? N - 1 - y0 : y0, z = a.z > 0 ? N - 1 - z0 : z0;
                        int nx = x + a.x, ny = y + a.y, nz = z + a.z;
                        bool inside = nx >= 0 && nx < N && ny >= 0 && ny < N && nz >= 0 && nz < N;
                        depth[Index(x, y, z)] = inside ? depth[Index(nx, ny, nz)] + density[Index(nx, ny, nz)] : 0;
                    }
        }

        // Integrate front to back towards the viewer (+z): light let through for each direction, and opacity.
        var a1 = new Color[N * N];
        var b1 = new Color[N * N];
        for (int y = 0; y < N; y++)
            for (int x = 0; x < N; x++)
            {
                float t = 1;
                var lit = new float[6];
                for (int z = N - 1; z >= 0; z--)
                {
                    float d = density[Index(x, y, z)];
                    if (d <= 0) continue;
                    float absorbed = t * (1 - Mathf.Exp(-ViewDensity * d));
                    for (int k = 0; k < 6; k++) lit[k] += absorbed * Mathf.Exp(-LightDensity * toLight[k][Index(x, y, z)]);
                    t *= Mathf.Exp(-ViewDensity * d);
                }
                a1[y * N + x] = new Color(lit[0], lit[1], lit[2], 1 - t);
                b1[y * N + x] = new Color(lit[3], lit[4], lit[5], 1);
            }
        Save(TexA, a1);
        Save(TexB, b1);
    }

    static void Save(string path, Color[] pixels)
    {
        var tex = new Texture2D(N, N, TextureFormat.RGBA32, false, true);
        tex.SetPixels(pixels);
        File.WriteAllBytes(path, tex.EncodeToPNG());
        Object.DestroyImmediate(tex);
        AssetDatabase.ImportAsset(path);
        var importer = (TextureImporter)AssetImporter.GetAtPath(path);
        importer.sRGBTexture = false;
        importer.alphaIsTransparency = false;
        importer.wrapMode = TextureWrapMode.Clamp;
        importer.textureCompression = TextureImporterCompression.Uncompressed;
        importer.SaveAndReimport();
    }

    // Smooth value noise in [0, 1].
    static float Noise(Vector3 p)
    {
        int xi = Mathf.FloorToInt(p.x), yi = Mathf.FloorToInt(p.y), zi = Mathf.FloorToInt(p.z);
        float fx = p.x - xi, fy = p.y - yi, fz = p.z - zi;
        fx = fx * fx * (3 - 2 * fx); fy = fy * fy * (3 - 2 * fy); fz = fz * fz * (3 - 2 * fz);
        float H(int x, int y, int z) { uint h = (uint)(x * 73856093 ^ y * 19349663 ^ z * 83492791); h ^= h >> 13; h *= 0x5bd1e995; h ^= h >> 15; return (h & 0xffff) / 65535f; }
        float L(float a, float b, float t) => a + (b - a) * t;
        return L(L(L(H(xi, yi, zi), H(xi + 1, yi, zi), fx), L(H(xi, yi + 1, zi), H(xi + 1, yi + 1, zi), fx), fy),
                 L(L(H(xi, yi, zi + 1), H(xi + 1, yi, zi + 1), fx), L(H(xi, yi + 1, zi + 1), H(xi + 1, yi + 1, zi + 1), fx), fy), fz);
    }

    // A ring of cards around the world, low enough for their bases to sink into the fog.
    static void BuildField()
    {
        var mat = AssetDatabase.LoadAssetAtPath<Material>(MaterialPath);
        if (!mat)
        {
            mat = new Material(Shader.Find("Dophlin/SixWayCloud"));
            AssetDatabase.CreateAsset(mat, MaterialPath);
        }
        mat.SetTexture("_LightA", AssetDatabase.LoadAssetAtPath<Texture2D>(TexA));
        mat.SetTexture("_LightB", AssetDatabase.LoadAssetAtPath<Texture2D>(TexB));
        EditorUtility.SetDirty(mat);

        var world = GameObject.Find("World");
        var bounds = new Bounds(Vector3.zero, Vector3.one * 1000);
        if (world)
        {
            bool first = true;
            foreach (var r in world.GetComponentsInChildren<MeshRenderer>())
            {
                if (first) { bounds = r.bounds; first = false; }
                else bounds.Encapsulate(r.bounds);
            }
        }
        var old = GameObject.Find("Clouds");
        if (old) Object.DestroyImmediate(old);
        var parent = new GameObject("Clouds");
        var quad = Resources.GetBuiltinResource<Mesh>("Quad.fbx");
        var rng = new System.Random(3);
        float radius = Mathf.Max(bounds.extents.x, bounds.extents.z);
        for (int i = 0; i < 40; i++)
        {
            float angle = (float)rng.NextDouble() * Mathf.PI * 2;
            float dist = radius + Mathf.Lerp(250, 1800, (float)rng.NextDouble());
            float size = Mathf.Lerp(180, 480, (float)rng.NextDouble());
            var card = new GameObject("Cloud " + i);
            card.transform.SetParent(parent.transform, false);
            card.transform.position = new Vector3(bounds.center.x + Mathf.Cos(angle) * dist, Mathf.Lerp(0.1f, 0.35f, (float)rng.NextDouble()) * size, bounds.center.z + Mathf.Sin(angle) * dist);
            card.transform.localScale = Vector3.one * size;
            card.AddComponent<MeshFilter>().sharedMesh = quad;
            var mr = card.AddComponent<MeshRenderer>();
            mr.sharedMaterial = mat;
            mr.shadowCastingMode = ShadowCastingMode.Off;
            mr.receiveShadows = false;
        }
        // A few higher ones floating over the island itself.
        for (int i = 0; i < 15; i++)
        {
            float size = Mathf.Lerp(150, 350, (float)rng.NextDouble());
            var card = new GameObject("Cloud high " + i);
            card.transform.SetParent(parent.transform, false);
            card.transform.position = new Vector3(Mathf.Lerp(bounds.min.x, bounds.max.x, (float)rng.NextDouble()), Mathf.Lerp(250, 500, (float)rng.NextDouble()),
                Mathf.Lerp(bounds.min.z, bounds.max.z, (float)rng.NextDouble()));
            card.transform.localScale = Vector3.one * size;
            card.AddComponent<MeshFilter>().sharedMesh = quad;
            var mr = card.AddComponent<MeshRenderer>();
            mr.sharedMaterial = mat;
            mr.shadowCastingMode = ShadowCastingMode.Off;
            mr.receiveShadows = false;
        }
        foreach (var mr in parent.GetComponentsInChildren<MeshRenderer>()) mr.localBounds = new Bounds(Vector3.zero, Vector3.one);     // cards face the camera
        UnityEditor.SceneManagement.EditorSceneManager.MarkSceneDirty(parent.scene);
    }
}
