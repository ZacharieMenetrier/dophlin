using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Rendering;
using UnityEngine.Rendering.RenderGraphModule;
using UnityEngine.Rendering.Universal;

// Physical sky (PhysicalSky volume override, PhysicalSky.hlsl). Its lookup tables only depend on the atmosphere,
// the sun and the camera's altitude, not on where the camera looks (the aerial perspective volume is aligned with
// the world and the sun), so they are only redrawn when one of those changes: a still sun costs nothing per frame.
// Binds the tables and the sun's transmittance for the skybox (a material using Dophlin/Sky), the fog and lit surfaces.
public class PhysicalSkyFeature : ScriptableRendererFeature
{
    public Shader lutShader;
    [Tooltip("The tables are redrawn when the sun has turned more than this (degrees).")]
    public float sunAngleThreshold = 0.02f;

    Material lutMaterial;
    SkyPass pass;
    readonly Dictionary<Camera, CameraState> states = new Dictionary<Camera, CameraState>();
    static RenderTexture transmittance, multiScatter;
    static Atmosphere builtAtmosphere;
    static bool atmosphereBuilt;

    const int TransmittancePass = 0, MultiScatterPass = 1, SkyViewPass = 2, AerialPass = 3, AmbientPass = 4;

    // Earth's atmosphere per km (Hillaire 2020).
    static readonly Vector3 EarthRayleigh = new Vector3(5.802e-3f, 13.558e-3f, 33.1e-3f);
    const float EarthMie = 3.996e-3f, EarthMieAbsorption = 4.4e-3f;
    static readonly Vector3 EarthOzone = new Vector3(0.650e-3f, 1.881e-3f, 0.085e-3f);

    struct Atmosphere : System.IEquatable<Atmosphere>
    {
        public float ground, top;
        public Vector4 rayleigh, mie, ozone, albedo;
        public bool Equals(Atmosphere o) => ground == o.ground && top == o.top && rayleigh == o.rayleigh && mie == o.mie && ozone == o.ozone && albedo == o.albedo;
    }

    class CameraState
    {
        public RenderTexture skyView, aerial, ambient;
        public Vector3 sun;
        public float radius, apDistance;
        public Vector4 sunColor;
        public bool valid;
        public void Release()
        {
            foreach (var rt in new[] { skyView, aerial, ambient }) if (rt) { rt.Release(); Object.DestroyImmediate(rt); }
            skyView = aerial = ambient = null;
            valid = false;
        }
    }

    public override void Create()
    {
        pass = new SkyPass(this) { renderPassEvent = RenderPassEvent.BeforeRenderingOpaques };
    }

    public override void AddRenderPasses(ScriptableRenderer renderer, ref RenderingData renderingData)
    {
        var type = renderingData.cameraData.cameraType;
        var sky = VolumeManager.instance.stack.GetComponent<PhysicalSky>();
        bool on = lutShader && sky != null && sky.IsActive() && RenderSettings.sun && (type == CameraType.Game || type == CameraType.SceneView);
        if (!on)
        {
            Shader.SetGlobalVector(IDs.sunTint, Vector4.zero);
            return;
        }
        if (!lutMaterial) lutMaterial = CoreUtils.CreateEngineMaterial(lutShader);
        renderer.EnqueuePass(pass);
    }

    protected override void Dispose(bool disposing)
    {
        foreach (var s in states.Values) s.Release();
        states.Clear();
        foreach (var rt in new[] { transmittance, multiScatter }) if (rt) { rt.Release(); Object.DestroyImmediate(rt); }
        transmittance = multiScatter = null;
        atmosphereBuilt = false;
        CoreUtils.Destroy(lutMaterial);
        Shader.SetGlobalVector(IDs.sunTint, Vector4.zero);
    }

    static RenderTexture Create2D(string name, int width, int height, GraphicsFormat format)
    {
        var rt = new RenderTexture(new RenderTextureDescriptor(width, height, format, GraphicsFormat.None))
            { name = name, filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp };
        rt.Create();
        return rt;
    }

    // Sun transmittance from the camera to space, on the CPU (same medium as PhysicalSky.hlsl): it tints the
    // sunlight of the whole scene, which the island is far too small to vary.
    static Vector3 SunTransmittance(float radius, Vector3 sunDir, in Atmosphere a)
    {
        var origin = new Vector3(0, radius, 0);
        if (RaySphere(origin, sunDir, a.ground) >= 0) return Vector3.zero;
        float tMax = Mathf.Max(RaySphere(origin, sunDir, a.top), 0);
        const int steps = 48;
        float dt = tMax / steps;
        Vector3 depth = Vector3.zero;
        for (int k = 0; k < steps; k++)
        {
            var p = origin + sunDir * ((k + 0.5f) * dt);
            float h = Mathf.Max(p.magnitude - a.ground, 0);
            float r = Mathf.Exp(-h / a.rayleigh.w), m = Mathf.Exp(-h / a.mie.z);
            float o = Mathf.Max(0, 1 - Mathf.Abs(h - a.ozone.w) / a.albedo.w);
            depth += (Vector3)a.rayleigh * r + Vector3.one * ((a.mie.x + a.mie.y) * m) + (Vector3)a.ozone * o;
        }
        depth *= dt;
        return new Vector3(Mathf.Exp(-depth.x), Mathf.Exp(-depth.y), Mathf.Exp(-depth.z));
    }

    static float RaySphere(Vector3 origin, Vector3 dir, float radius)
    {
        float b = Vector3.Dot(origin, dir), c = origin.sqrMagnitude - radius * radius;
        float disc = b * b - c;
        if (disc < 0) return -1;
        float s = Mathf.Sqrt(disc), t0 = -b - s, t1 = -b + s;
        return t0 >= 0 ? t0 : (t1 >= 0 ? t1 : -1);
    }

    class SkyPass : ScriptableRenderPass
    {
        readonly PhysicalSkyFeature feature;
        readonly MaterialPropertyBlock props = new MaterialPropertyBlock();
        public SkyPass(PhysicalSkyFeature feature) { this.feature = feature; }

        class PassData
        {
            public Material material;
            public CameraState state;
            public bool buildAtmosphere, buildView;
            public Vector4 radii, rayleigh, mie, ozone, ground, sunDir, sunColor, sunTint, parameters, halo;
        }

        public override void RecordRenderGraph(RenderGraph renderGraph, ContextContainer frameData)
        {
            var cameraData = frameData.Get<UniversalCameraData>();
            var camera = cameraData.camera;
            var sky = VolumeManager.instance.stack.GetComponent<PhysicalSky>();
            var sun = RenderSettings.sun;

            float ground = sky.planetRadius.value, top = ground + sky.atmosphereHeight.value;
            var atmosphere = new Atmosphere
            {
                ground = ground, top = top,
                rayleigh = new Vector4(EarthRayleigh.x, EarthRayleigh.y, EarthRayleigh.z, 0) * sky.rayleigh.value + new Vector4(0, 0, 0, 8),
                mie = new Vector4(EarthMie * sky.mie.value, EarthMieAbsorption * sky.mie.value, 1.2f, sky.mieAnisotropy.value),
                ozone = new Vector4(EarthOzone.x, EarthOzone.y, EarthOzone.z, 0) * sky.ozone.value + new Vector4(0, 0, 0, 25),
                albedo = new Vector4(sky.groundAlbedo.value.r, sky.groundAlbedo.value.g, sky.groundAlbedo.value.b, 15),
            };
            if (!feature.states.TryGetValue(camera, out var state))
            {
                var dead = new List<Camera>();
                foreach (var c in feature.states.Keys) if (!c) dead.Add(c);
                foreach (var c in dead) { feature.states[c].Release(); feature.states.Remove(c); }
                feature.states[camera] = state = new CameraState();
            }

            float radius = ground + sky.worldAltitude.value + camera.transform.position.y * 0.001f;
            var sunDir = -sun.transform.forward;
            var light = sun.color.linear * sun.intensity * Mathf.PI * sky.exposure.value;
            var sunColor = new Vector4(light.r, light.g, light.b, sky.sunDiskIntensity.value / Mathf.PI);
            float apDistance = 32f;     // km covered by the aerial perspective volume
            var tint = SunTransmittance(radius, sunDir, atmosphere);

            bool buildAtmosphere = !atmosphereBuilt || !builtAtmosphere.Equals(atmosphere) || !transmittance;
            bool buildView = buildAtmosphere || !state.valid || !state.skyView || Vector3.Angle(sunDir, state.sun) > feature.sunAngleThreshold
                || Mathf.Abs(radius - state.radius) > 0.005f || sunColor != state.sunColor || apDistance != state.apDistance;
            if (buildAtmosphere) { builtAtmosphere = atmosphere; atmosphereBuilt = true; }
            if (buildView) { state.sun = sunDir; state.radius = radius; state.sunColor = sunColor; state.apDistance = apDistance; state.valid = true; }

            using (var builder = renderGraph.AddUnsafePass<PassData>("Dophlin Physical Sky", out var data))
            {
                data.material = feature.lutMaterial;
                data.state = state;
                data.buildAtmosphere = buildAtmosphere;
                data.buildView = buildView;
                data.radii = new Vector4(ground, top, radius, apDistance);
                data.rayleigh = atmosphere.rayleigh;
                data.mie = atmosphere.mie;
                data.ozone = atmosphere.ozone;
                data.ground = atmosphere.albedo;
                float diskRadius = 0.004675f * sky.sunDiskSize.value;     // the real sun: 0.2679 degrees
                data.sunDir = new Vector4(sunDir.x, sunDir.y, sunDir.z, diskRadius);
                data.sunColor = sunColor;
                data.sunTint = new Vector4(tint.x, tint.y, tint.z, 1);
                data.parameters = new Vector4(1, 0.001f * sky.aerialPerspective.value, 0, 0);
                data.halo = new Vector4(sky.sunHalo.value, sky.sunHaloTightness.value, 0, 0);
                builder.AllowPassCulling(false);
                builder.AllowGlobalStateModification(true);
                builder.SetRenderFunc((PassData d, UnsafeGraphContext context) => Execute(CommandBufferHelpers.GetNativeCommandBuffer(context.cmd), d));
            }
        }

        static void Execute(CommandBuffer cmd, PassData d)
        {
            cmd.SetGlobalVector(IDs.radii, d.radii);
            cmd.SetGlobalVector(IDs.rayleigh, d.rayleigh);
            cmd.SetGlobalVector(IDs.mie, d.mie);
            cmd.SetGlobalVector(IDs.ozone, d.ozone);
            cmd.SetGlobalVector(IDs.ground, d.ground);
            cmd.SetGlobalVector(IDs.sunDir, d.sunDir);
            cmd.SetGlobalVector(IDs.sunColor, d.sunColor);
            cmd.SetGlobalVector(IDs.sunTint, d.sunTint);
            cmd.SetGlobalVector(IDs.parameters, d.parameters);
            cmd.SetGlobalVector(IDs.halo, d.halo);

            if (d.buildAtmosphere)
            {
                if (!transmittance) transmittance = Create2D("SkyTransmittance", 256, 64, GraphicsFormat.R16G16B16A16_SFloat);
                if (!multiScatter) multiScatter = Create2D("SkyMultiScatter", 32, 32, GraphicsFormat.R16G16B16A16_SFloat);
                Draw(cmd, transmittance, d.material, TransmittancePass);
                cmd.SetGlobalTexture(IDs.transmittance, transmittance);
                Draw(cmd, multiScatter, d.material, MultiScatterPass);
            }
            cmd.SetGlobalTexture(IDs.transmittance, transmittance);
            cmd.SetGlobalTexture(IDs.multiScatter, multiScatter);

            var s = d.state;
            if (d.buildView)
            {
                if (!s.skyView) s.skyView = Create2D("SkyView", 192, 108, GraphicsFormat.R16G16B16A16_SFloat);
                if (!s.ambient) s.ambient = Create2D("SkyAmbient", 3, 1, GraphicsFormat.R32G32B32A32_SFloat);
                if (!s.aerial) s.aerial = Create2D("SkyAerial", 32 * 32, 32, GraphicsFormat.R16G16B16A16_SFloat);
                Draw(cmd, s.skyView, d.material, SkyViewPass);
                Draw(cmd, s.aerial, d.material, AerialPass);
                cmd.SetGlobalTexture(IDs.skyView, s.skyView);
                Draw(cmd, s.ambient, d.material, AmbientPass);
            }
            cmd.SetGlobalTexture(IDs.skyView, s.skyView);
            cmd.SetGlobalTexture(IDs.aerial, s.aerial);
            cmd.SetGlobalTexture(IDs.ambient, s.ambient);
        }

        static void Draw(CommandBuffer cmd, RenderTexture target, Material material, int shaderPass)
        {
            cmd.SetRenderTarget(target);
            cmd.DrawProcedural(Matrix4x4.identity, material, shaderPass, MeshTopology.Triangles, 3, 1);
        }
    }

    static class IDs
    {
        public static readonly int radii = Shader.PropertyToID("_SkyRadii");
        public static readonly int rayleigh = Shader.PropertyToID("_SkyRayleigh");
        public static readonly int mie = Shader.PropertyToID("_SkyMie");
        public static readonly int ozone = Shader.PropertyToID("_SkyOzone");
        public static readonly int ground = Shader.PropertyToID("_SkyGround");
        public static readonly int sunDir = Shader.PropertyToID("_SkySunDir");
        public static readonly int sunColor = Shader.PropertyToID("_SkySunColor");
        public static readonly int sunTint = Shader.PropertyToID("_SkySunTint");
        public static readonly int parameters = Shader.PropertyToID("_SkyParams");
        public static readonly int halo = Shader.PropertyToID("_SkySunHalo");
        public static readonly int transmittance = Shader.PropertyToID("_SkyTransmittanceLUT");
        public static readonly int multiScatter = Shader.PropertyToID("_SkyMultiScatterLUT");
        public static readonly int skyView = Shader.PropertyToID("_SkyViewLUT");
        public static readonly int aerial = Shader.PropertyToID("_SkyAerialLUT");
        public static readonly int ambient = Shader.PropertyToID("_SkyAmbientSH");
    }
}
