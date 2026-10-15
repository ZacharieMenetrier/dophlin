using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Rendering;

// Sun shadow clipmap that is only re-rendered when it has to be. Nested cubic levels around the camera, each
// `ratio` times the side of the previous one, clipped to the world (plus room for long shadows), so the coarsest
// level holds the whole world and high slopes are covered. The world is static: a level stays valid until the sun
// turns past a threshold, the camera leaves its box, or the static geometry changes. Invalid levels are rendered
// at once, otherwise only the stalest level per frame. Casters are drawn instanced, one draw per mesh. Depth only,
// one slice per level, sampled with hardware comparison.
public class SunShadowCache
{
    public const int MaxLevels = 6;

    public RenderTexture depth;
    public int levelCount;
    public readonly Matrix4x4[] worldToShadow = new Matrix4x4[MaxLevels];     // world -> (u, v, depth01) per level
    public readonly Vector4[] levelParams = new Vector4[MaxLevels];           // depth bias (depth01), normal offset (m), valid, texel (m)

    class Level
    {
        public Matrix4x4 viewProj;
        public Vector3 sun, center;
        public Bounds box;              // receivers actually covered
        public float extent;
        public int casters = -1;
        public bool valid;
    }
    readonly Level[] levels = new Level[MaxLevels];
    static readonly Matrix4x4[] instances = new Matrix4x4[1023];

    public struct Request
    {
        public Vector3 sunForward;      // direction the light travels
        public Vector3 cameraPosition;
        public int resolution, levelCount;
        public float nearExtent, ratio; // side of level 0 (m), growth per level
        public float recenterFraction;
        public float angleThreshold;    // degrees
        public float bias, normalBias;  // metres, grown with each level's texel size
        public Casters casters;
    }

    // Static shadow casters, grouped by mesh for instanced drawing.
    public class Casters
    {
        public class Group { public Mesh mesh; public int submesh; public readonly List<Renderer> renderers = new List<Renderer>(); }
        public readonly List<Group> groups = new List<Group>();
        public readonly List<Renderer> others = new List<Renderer>();      // drawn one by one (static batches, no mesh)
        public Bounds bounds;
        public int version, count;

        public void Gather(LayerMask layers)
        {
            groups.Clear();
            others.Clear();
            count = 0;
            var byMesh = new Dictionary<(Mesh, int), Group>();
            foreach (var r in Object.FindObjectsByType<MeshRenderer>())
            {
                if (!r.enabled || r.shadowCastingMode == ShadowCastingMode.Off || (layers & (1 << r.gameObject.layer)) == 0 || Moves(r)) continue;
                if (count++ == 0) bounds = r.bounds;
                else bounds.Encapsulate(r.bounds);
                var mesh = r.TryGetComponent(out MeshFilter filter) ? filter.sharedMesh : null;
                if (!mesh || r.isPartOfStaticBatch) { others.Add(r); continue; }
                var materials = r.sharedMaterials;
                for (int s = 0; s < mesh.subMeshCount; s++)
                {
                    if (!CastsShadow(materials, s)) continue;
                    if (!byMesh.TryGetValue((mesh, s), out var group))
                    {
                        group = new Group { mesh = mesh, submesh = s };
                        byMesh[(mesh, s)] = group;
                        groups.Add(group);
                    }
                    group.renderers.Add(r);
                }
            }
            if (count == 0) bounds = new Bounds(Vector3.zero, Vector3.one);
            version++;
        }

        // A material that disables its ShadowCaster pass (grass) is left out of the cache, per submesh.
        public static bool CastsShadow(Material[] materials, int slot)
        {
            var m = materials.Length == 0 ? null : materials[Mathf.Min(slot, materials.Length - 1)];
            return !m || m.GetShaderPassEnabled("ShadowCaster");
        }

        // Moving objects cast realtime shadows instead (URP's, short range): never freeze them into the cache.
        static bool Moves(Renderer r) =>
            r.GetComponentInParent<Rigidbody>() || r.GetComponentInParent<CharacterController>() || r.GetComponentInParent<Animator>();
    }

    public SunShadowCache()
    {
        for (int i = 0; i < MaxLevels; i++) levels[i] = new Level();
    }

    // Distance from the camera (on each axis) below which level 0 is guaranteed to cover a point: its centre is
    // never further than recenterFraction * extent from the camera.
    public static float InnerRadius(in Request r) => (0.5f - r.recenterFraction) * r.nearExtent;

    // Fills `toRender` with the levels to re-render this frame: every invalid level, plus the stalest valid one.
    public void Schedule(in Request r, List<int> toRender)
    {
        toRender.Clear();
        Allocate(r.resolution, r.levelCount);
        int stalest = -1;
        float worst = 1;
        for (int k = 0; k < levelCount; k++)
        {
            var level = levels[k];
            float extent = r.nearExtent * Mathf.Pow(r.ratio, k);
            if (!level.valid || level.extent != extent || level.casters != r.casters.version)
            {
                toRender.Add(k);
                continue;
            }
            float stale = Vector3.Angle(r.sunForward, level.sun) / Mathf.Max(r.angleThreshold, 1e-3f);
            if (Box(r, k, r.cameraPosition) != level.box)       // clipped to the world: may not move at all
                stale = Mathf.Max(stale, Vector3.Distance(r.cameraPosition, level.center) / (extent * r.recenterFraction));
            if (stale > worst) { worst = stale; stalest = k; }
        }
        if (stalest >= 0) toRender.Add(stalest);
    }

    // Receiver box of level k: a cube around the camera, clipped horizontally to the world plus the length of the
    // longest shadow, above to the highest caster (nothing higher can be shadowed), below to a little under the
    // world. Coarse levels then stop wasting texels on the void.
    static Bounds Box(in Request r, int k, Vector3 center)
    {
        float half = 0.5f * r.nearExtent * Mathf.Pow(r.ratio, k);
        var b = r.casters.bounds;
        float margin = Mathf.Min(b.size.y / Mathf.Max(-r.sunForward.y, 0.1f), half);
        float xMin = Mathf.Max(center.x - half, b.min.x - margin), xMax = Mathf.Min(center.x + half, b.max.x + margin);
        float zMin = Mathf.Max(center.z - half, b.min.z - margin), zMax = Mathf.Min(center.z + half, b.max.z + margin);
        float yMin = Mathf.Max(center.y - half, b.min.y - 200), yMax = Mathf.Min(center.y + half, b.max.y + 1);
        if (xMax <= xMin || zMax <= zMin || yMax <= yMin) return new Bounds(center, Vector3.one * 2 * half);
        var box = new Bounds();
        box.SetMinMax(new Vector3(xMin, yMin, zMin), new Vector3(xMax, yMax, zMax));
        return box;
    }

    public void Prepare(int k, in Request r)
    {
        var level = levels[k];
        var f = r.sunForward.normalized;
        var right = Vector3.Cross(Vector3.up, f);
        right = right.sqrMagnitude < 1e-6f ? Vector3.right : right.normalized;
        var up = Vector3.Cross(f, right);

        // Footprint of the receiver box in light space. Unclipped, its size only depends on the sun, so the texel
        // grid stays fixed while the centre moves (snapped below): no shimmering when a level is recentred.
        var box = Box(r, k, r.cameraPosition);
        Vector2 min = new Vector2(float.MaxValue, float.MaxValue), max = -min;
        float zMax = float.MinValue;
        for (int i = 0; i < 8; i++)
        {
            var p = new Vector3((i & 1) == 0 ? box.min.x : box.max.x, (i & 2) == 0 ? box.min.y : box.max.y, (i & 4) == 0 ? box.min.z : box.max.z);
            var l = new Vector2(Vector3.Dot(right, p), Vector3.Dot(up, p));
            min = Vector2.Min(min, l); max = Vector2.Max(max, l);
            zMax = Mathf.Max(zMax, Vector3.Dot(f, p));
        }
        var size = max - min;
        var texel = size / r.resolution;
        min = new Vector2(Mathf.Floor(min.x / texel.x) * texel.x, Mathf.Floor(min.y / texel.y) * texel.y);
        max = min + size;

        // Near plane: everything between the sun and the receivers can cast, so take the casters' highest point.
        float zMin = float.MaxValue;
        var b = r.casters.bounds;
        for (int i = 0; i < 8; i++)
        {
            var p = new Vector3((i & 1) == 0 ? b.min.x : b.max.x, (i & 2) == 0 ? b.min.y : b.max.y, (i & 4) == 0 ? b.min.z : b.max.z);
            zMin = Mathf.Min(zMin, Vector3.Dot(f, p));
        }
        zMin = Mathf.Min(zMin, zMax - 1) - 1;
        float depthRange = zMax - zMin;

        var rows = Matrix4x4.identity;
        rows.SetRow(0, new Vector4(right.x, right.y, right.z, 0));
        rows.SetRow(1, new Vector4(up.x, up.y, up.z, 0));
        rows.SetRow(2, new Vector4(f.x, f.y, f.z, 0));
        var toUnit = Matrix4x4.identity;
        toUnit.SetRow(0, new Vector4(1 / size.x, 0, 0, -min.x / size.x));
        toUnit.SetRow(1, new Vector4(0, 1 / size.y, 0, -min.y / size.y));
        toUnit.SetRow(2, new Vector4(0, 0, 1 / depthRange, -zMin / depthRange));
        worldToShadow[k] = toUnit * rows;

        // Same box as a camera: view space looks down -Z, so flip the light's forward axis.
        var view = Matrix4x4.Scale(new Vector3(1, 1, -1)) * rows;
        var ortho = Matrix4x4.Ortho(min.x, max.x, min.y, max.y, zMin, zMax);
        level.viewProj = GL.GetGPUProjectionMatrix(ortho, true) * view;

        // Coarser levels need more bias: their texels cover more ground.
        float texelSize = Mathf.Max(texel.x, texel.y);
        levelParams[k] = new Vector4((r.bias + texelSize) / depthRange, r.normalBias + 0.5f * texelSize, 0, texelSize);

        level.sun = f;
        level.center = r.cameraPosition;
        level.box = box;
        level.extent = r.nearExtent * Mathf.Pow(r.ratio, k);
        level.casters = r.casters.version;
    }

    public void Render(CommandBuffer cmd, int k, Casters casters, Material material)
    {
        var level = levels[k];
        cmd.SetRenderTarget(depth, 0, CubemapFace.Unknown, k);
        cmd.ClearRenderTarget(true, false, Color.clear);
        cmd.SetGlobalMatrix(ShaderIDs.viewProj, level.viewProj);
        var toMap = worldToShadow[k];
        foreach (var group in casters.groups)
        {
            int n = 0;
            foreach (var r in group.renderers)
            {
                if (!r || !r.enabled || !r.gameObject.activeInHierarchy || !InFootprint(toMap, r.bounds)) continue;
                instances[n++] = r.localToWorldMatrix;
                if (n == instances.Length) { cmd.DrawMeshInstanced(group.mesh, group.submesh, material, 0, instances, n); n = 0; }
            }
            if (n > 0) cmd.DrawMeshInstanced(group.mesh, group.submesh, material, 0, instances, n);
        }
        foreach (var r in casters.others)
        {
            if (!r || !r.enabled || !r.gameObject.activeInHierarchy || !InFootprint(toMap, r.bounds)) continue;
            // One draw per material slot: also right for statically batched renderers.
            var materials = r.sharedMaterials;
            for (int s = 0; s < materials.Length; s++)
                if (Casters.CastsShadow(materials, s)) cmd.DrawRenderer(r, material, s, 0);
        }
        level.valid = true;
        levelParams[k].z = 1;
    }

    // Whether bounds can project into a level's map (normalised map units), as a bounding sphere.
    static bool InFootprint(in Matrix4x4 toMap, in Bounds b)
    {
        var c = new Vector4(b.center.x, b.center.y, b.center.z, 1);
        float radius = b.extents.magnitude;
        Vector4 rowU = toMap.GetRow(0), rowV = toMap.GetRow(1);
        float u = Vector4.Dot(rowU, c), v = Vector4.Dot(rowV, c);
        float ru = radius * new Vector3(rowU.x, rowU.y, rowU.z).magnitude, rv = radius * new Vector3(rowV.x, rowV.y, rowV.z).magnitude;
        return u + ru >= 0 && u - ru <= 1 && v + rv >= 0 && v - rv <= 1;
    }

    void Allocate(int resolution, int count)
    {
        count = Mathf.Clamp(count, 1, MaxLevels);
        if (depth && depth.width == resolution && levelCount == count) return;
        Release();
        var desc = new RenderTextureDescriptor(resolution, resolution, GraphicsFormat.None, GraphicsFormat.D16_UNorm)
        {
            dimension = TextureDimension.Tex2DArray, volumeDepth = count, shadowSamplingMode = ShadowSamplingMode.CompareDepths,
        };
        depth = new RenderTexture(desc) { name = "DophlinSunShadow", filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp };
        depth.Create();
        levelCount = count;
    }

    public void Release()
    {
        if (depth) { depth.Release(); Object.DestroyImmediate(depth); }
        depth = null;
        for (int k = 0; k < MaxLevels; k++) { levels[k].valid = false; levelParams[k] = Vector4.zero; }
    }

    public static class ShaderIDs
    {
        public static readonly int map = Shader.PropertyToID("_DophlinSunShadowMap");
        public static readonly int worldToShadow = Shader.PropertyToID("_DophlinSunMatrices");
        public static readonly int levelParams = Shader.PropertyToID("_DophlinSunLevelParams");
        public static readonly int viewProj = Shader.PropertyToID("_DophlinSunViewProj");
        public static readonly int parameters = Shader.PropertyToID("_DophlinSunShadowParams");
    }
}
