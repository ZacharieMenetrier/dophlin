using System.IO;
using UnityEditor;
using UnityEngine;

// Generates a tileable blue-noise texture with Ulichney's void-and-cluster algorithm (Gaussian energy, toroidal).
// Used to jitter the volumetric fog samples per pixel: Tools > Dophlin > Generate Blue Noise.
public static class BlueNoiseGenerator
{
    const string OutputPath = "Assets/Dophlin/Textures/BlueNoise128.png";
    const int Size = 128;
    const float Sigma = 1.9f;

    [MenuItem("Tools/Dophlin/Generate Blue Noise")]
    public static void Generate()
    {
        var ranks = VoidAndCluster(Size, Sigma, 12345);
        var tex = new Texture2D(Size, Size, TextureFormat.R8, false, true);
        var pixels = new Color32[Size * Size];
        for (int i = 0; i < pixels.Length; i++)
        {
            byte v = (byte)Mathf.Clamp(Mathf.FloorToInt(ranks[i] * 256f / pixels.Length), 0, 255);
            pixels[i] = new Color32(v, v, v, 255);
        }
        tex.SetPixels32(pixels);
        File.WriteAllBytes(OutputPath, tex.EncodeToPNG());
        Object.DestroyImmediate(tex);
        AssetDatabase.ImportAsset(OutputPath);

        var importer = (TextureImporter)AssetImporter.GetAtPath(OutputPath);
        importer.textureType = TextureImporterType.SingleChannel;
        importer.sRGBTexture = false;
        importer.mipmapEnabled = false;
        importer.filterMode = FilterMode.Point;
        importer.wrapMode = TextureWrapMode.Repeat;
        importer.textureCompression = TextureImporterCompression.Uncompressed;
        var settings = new TextureImporterSettings();
        importer.ReadTextureSettings(settings);
        settings.singleChannelComponent = TextureImporterSingleChannelComponent.Red;
        importer.SetTextureSettings(settings);
        importer.SaveAndReimport();
    }

    // Returns the rank (0..n-1) of every pixel: thresholding the ranks at any level gives a blue-noise point set.
    static int[] VoidAndCluster(int size, float sigma, int seed)
    {
        int n = size * size;
        var kernel = new float[n];    // toroidal Gaussian, indexed by wrapped offset
        for (int y = 0; y < size; y++)
            for (int x = 0; x < size; x++)
            {
                int dx = Mathf.Min(x, size - x), dy = Mathf.Min(y, size - y);
                kernel[y * size + x] = Mathf.Exp(-(dx * dx + dy * dy) / (2 * sigma * sigma));
            }

        var energy = new float[n];
        var on = new bool[n];
        int radius = Mathf.CeilToInt(4 * sigma);    // the Gaussian is negligible beyond 4 sigma
        void Splat(int p, float sign)
        {
            int px = p % size, py = p / size;
            for (int oy = -radius; oy <= radius; oy++)
            {
                int y = ((py + oy) % size + size) % size, ky = (oy + size) % size;
                for (int ox = -radius; ox <= radius; ox++)
                {
                    int x = ((px + ox) % size + size) % size, kx = (ox + size) % size;
                    energy[y * size + x] += sign * kernel[ky * size + kx];
                }
            }
        }
        int TightestCluster() { int best = -1; float e = float.MinValue; for (int i = 0; i < n; i++) if (on[i] && energy[i] > e) { e = energy[i]; best = i; } return best; }
        int LargestVoid() { int best = -1; float e = float.MaxValue; for (int i = 0; i < n; i++) if (!on[i] && energy[i] < e) { e = energy[i]; best = i; } return best; }

        // Initial pattern: 10% random points, relaxed by moving the tightest cluster into the largest void.
        var rng = new System.Random(seed);
        int initial = n / 10;
        for (int placed = 0; placed < initial;)
        {
            int p = rng.Next(n);
            if (on[p]) continue;
            on[p] = true; Splat(p, 1); placed++;
        }
        for (int iter = 0; iter < n; iter++)
        {
            int c = TightestCluster();
            on[c] = false; Splat(c, -1);
            int v = LargestVoid();
            if (v == c) { on[c] = true; Splat(c, 1); break; }
            on[v] = true; Splat(v, 1);
        }

        var rank = new int[n];
        var initialOn = (bool[])on.Clone();
        var initialEnergy = (float[])energy.Clone();

        // Phase 1: rank the initial points by removing tightest clusters.
        for (int r = initial - 1; r >= 0; r--)
        {
            int c = TightestCluster();
            on[c] = false; Splat(c, -1);
            rank[c] = r;
        }
        // Phases 2 and 3: fill the largest voids until every pixel has a rank.
        System.Array.Copy(initialOn, on, n);
        System.Array.Copy(initialEnergy, energy, n);
        for (int r = initial; r < n; r++)
        {
            int v = LargestVoid();
            on[v] = true; Splat(v, 1);
            rank[v] = r;
        }
        return rank;
    }
}
