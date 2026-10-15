using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class PaletteRecolor
{
    const string PalettePath = "Assets/LOSPEC/tex_atlas.png";
    const string Suffix = "_recolored";
    const string MenuPath = "Assets/Recolor with Palette";

    [MenuItem(MenuPath, true)]
    static bool Validate()
    {
        foreach (var o in Selection.objects)
            if (o is Texture2D && o != null && AssetDatabase.GetAssetPath(o) != PalettePath)
                return true;
        return false;
    }

    [MenuItem(MenuPath)]
    static void Run()
    {
        if (!File.Exists(PalettePath))
        {
            Debug.LogError($"[PaletteRecolor] Palette introuvable : {PalettePath}");
            return;
        }

        var palette = LoadPalette(PalettePath);
        if (palette.Count == 0)
        {
            Debug.LogError("[PaletteRecolor] La palette ne contient aucune couleur opaque.");
            return;
        }

        var paletteLab = new Vector3[palette.Count];
        for (int i = 0; i < palette.Count; i++)
            paletteLab[i] = ToOklab(palette[i]);

        var created = new List<string>();
        try
        {
            AssetDatabase.StartAssetEditing();
            foreach (var obj in Selection.objects)
            {
                if (!(obj is Texture2D)) continue;
                var path = AssetDatabase.GetAssetPath(obj);
                if (path == PalettePath || path.EndsWith(Suffix + ".png")) continue;

                var outPath = RecolorFile(path, palette, paletteLab);
                if (outPath != null) created.Add(outPath);
            }
        }
        finally
        {
            AssetDatabase.StopAssetEditing();
        }

        AssetDatabase.Refresh();

        foreach (var p in created)
        {
            var imp = AssetImporter.GetAtPath(p) as TextureImporter;
            if (imp == null) continue;
            imp.filterMode = FilterMode.Point;
            imp.textureCompression = TextureImporterCompression.Uncompressed;
            imp.SaveAndReimport();
        }

        Debug.Log($"[PaletteRecolor] {created.Count} texture(s) recolorée(s) avec {palette.Count} couleurs.");
    }

    static string RecolorFile(string assetPath, List<Color32> palette, Vector3[] paletteLab)
    {
        // Lecture directe du fichier : indépendant des réglages Read/Write de l'import.
        var tex = new Texture2D(2, 2, TextureFormat.RGBA32, false);
        if (!tex.LoadImage(File.ReadAllBytes(assetPath)))
        {
            Debug.LogWarning($"[PaletteRecolor] Format non supporté : {assetPath}");
            Object.DestroyImmediate(tex);
            return null;
        }

        var pixels = tex.GetPixels32();
        var cache = new Dictionary<int, Color32>();

        for (int i = 0; i < pixels.Length; i++)
        {
            var c = pixels[i];
            int key = (c.r << 16) | (c.g << 8) | c.b;
            if (!cache.TryGetValue(key, out var mapped))
            {
                var lab = ToOklab(c);
                float best = float.MaxValue;
                int bestIdx = 0;
                for (int p = 0; p < paletteLab.Length; p++)
                {
                    float d = (lab - paletteLab[p]).sqrMagnitude;
                    if (d < best) { best = d; bestIdx = p; }
                }
                mapped = palette[bestIdx];
                cache[key] = mapped;
            }
            pixels[i] = new Color32(mapped.r, mapped.g, mapped.b, c.a);
        }

        tex.SetPixels32(pixels);
        tex.Apply();

        var dir = Path.GetDirectoryName(assetPath);
        var outPath = Path.Combine(dir, Path.GetFileNameWithoutExtension(assetPath) + Suffix + ".png").Replace('\\', '/');
        File.WriteAllBytes(outPath, tex.EncodeToPNG());
        Object.DestroyImmediate(tex);
        return outPath;
    }

    static List<Color32> LoadPalette(string path)
    {
        var tex = new Texture2D(2, 2, TextureFormat.RGBA32, false);
        tex.LoadImage(File.ReadAllBytes(path));
        var set = new HashSet<int>();
        var list = new List<Color32>();
        foreach (var c in tex.GetPixels32())
        {
            if (c.a < 128) continue;
            int key = (c.r << 16) | (c.g << 8) | c.b;
            if (set.Add(key)) list.Add(new Color32(c.r, c.g, c.b, 255));
        }
        Object.DestroyImmediate(tex);
        return list;
    }

    // sRGB -> Oklab : distance perceptuelle bien meilleure que le RGB brut.
    static Vector3 ToOklab(Color32 c)
    {
        float r = Linear(c.r / 255f), g = Linear(c.g / 255f), b = Linear(c.b / 255f);
        float l = Mathf.Pow(0.4122214708f * r + 0.5363325363f * g + 0.0514459929f * b, 1f / 3f);
        float m = Mathf.Pow(0.2119034982f * r + 0.6806995451f * g + 0.1073969566f * b, 1f / 3f);
        float s = Mathf.Pow(0.0883024619f * r + 0.2817188376f * g + 0.6299787005f * b, 1f / 3f);
        return new Vector3(
            0.2104542553f * l + 0.7936177850f * m - 0.0040720468f * s,
            1.9779984951f * l - 2.4285922050f * m + 0.4505937099f * s,
            0.0259040371f * l + 0.7827717662f * m - 0.8086757660f * s);
    }

    static float Linear(float v) => v <= 0.04045f ? v / 12.92f : Mathf.Pow((v + 0.055f) / 1.055f, 2.4f);
}
