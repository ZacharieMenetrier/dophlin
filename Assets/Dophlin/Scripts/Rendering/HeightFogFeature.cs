using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Rendering;
using UnityEngine.Rendering.RenderGraphModule;
using UnityEngine.Rendering.Universal;

// Height fog (HeightFog volume override) with volumetric sun shadows, applied after the sky, before transparents.
//   Analytic: one full-screen pass, unshadowed.
//   Volumetric: the cached sun shadow clipmap (SunShadowCache), a full-resolution raymarch of the sun visibility
//   with samples at equal steps of fog opacity and blue-noise jitter, then a temporal resolve of that visibility only.
// The clipmap also shadows surfaces up to the horizon (SunShadow.hlsl, used by Dophlin/Atlas).
public class HeightFogFeature : ScriptableRendererFeature
{
    public enum Quality { Analytic, Volumetric }
    public enum DebugView { None, Visibility, RawVisibility, SunShadow, Reprojection, Opacity, HistoryUse, ShadowLevels }

    [System.Serializable]
    public class Settings
    {
        public Quality quality = Quality.Volumetric;
        [Range(1, 32)] public int samples = 8;
        [Tooltip("Share of the new frame in the accumulated visibility. 1 turns temporal accumulation off.")]
        [Range(0.02f, 1f)] public float temporalBlend = 0.1f;
        [Tooltip("The history is clamped to this frame's filtered estimate ± this many of its standard deviations: lower is less ghosting, more noise in motion.")]
        [Range(0.5f, 4f)] public float clampWidth = 1.5f;

        [Header("Sun shadow cache")]
        [Tooltip("Resolution of each level of the shadow clipmap.")]
        public int shadowResolution = 2048;
        [Tooltip("Levels of the clipmap: each covers `levelGrowth` times the side of the previous one.")]
        [Range(1, SunShadowCache.MaxLevels)] public int shadowLevels = 4;
        [Tooltip("Side of the finest level, around the camera (m).")]
        public float nearExtent = 256f;
        [Range(2f, 8f)] public float levelGrowth = 4f;
        [Tooltip("Layers of the static world that cast into the cached shadows. Keep moving objects (the player) on other layers.")]
        public LayerMask staticCasterLayers = 1;
        [Tooltip("The map is recentred when the camera has travelled this share of its extent.")]
        [Range(0.05f, 0.45f)] public float recenterFraction = 0.15f;
        [Tooltip("The map is re-rendered when the sun has turned more than this (degrees).")]
        public float sunAngleThreshold = 0.1f;
        [Tooltip("Depth bias of the shadow test (m).")]
        public float shadowBias = 0.1f;
        [Tooltip("Surfaces using Dophlin/Atlas also receive the cached sun shadows.")]
        public bool surfaceShadows = true;
        public float surfaceNormalBias = 0.08f;

        public DebugView debugView;
    }

    public Settings settings = new Settings();
    public Shader shader, depthShader;
    public Texture2D blueNoise;

    Material material, depthMaterial;
    SunShadowPass shadowPass;
    FogPass fogPass;
    readonly Dictionary<Camera, CameraState> states = new Dictionary<Camera, CameraState>();

    static readonly SunShadowCache.Casters casters = new SunShadowCache.Casters();
    static bool castersDirty = true;
    static int gatheredLayers = -1;

    // Call when static geometry changes (the editor does it on hierarchy changes).
    public static void MarkCastersDirty() => castersDirty = true;

    class CameraState
    {
        public readonly SunShadowCache shadow = new SunShadowCache();
        public readonly List<int> shadowLevels = new List<int>();
        // One block per pass: a block keeps its textures, and each pass must only see its own.
        public readonly MaterialPropertyBlock analyticProps = new MaterialPropertyBlock(), rayProps = new MaterialPropertyBlock(), resolveProps = new MaterialPropertyBlock();
        public RTHandle historyA, historyB;
        public bool flip, historyValid;
        public Matrix4x4 prevViewProj;
        public Vector3 prevCameraPos;
        public int frame;
        public float lastTime;

        public void Release()
        {
            shadow.Release();
            historyA?.Release(); historyB?.Release();
            historyA = historyB = null;
        }
    }

    public override void Create()
    {
        shadowPass = new SunShadowPass(this) { renderPassEvent = RenderPassEvent.BeforeRenderingOpaques };
        fogPass = new FogPass(this) { renderPassEvent = RenderPassEvent.AfterRenderingSkybox };
#if UNITY_EDITOR
        UnityEditor.EditorApplication.hierarchyChanged -= MarkCastersDirty;
        UnityEditor.EditorApplication.hierarchyChanged += MarkCastersDirty;
#endif
        UnityEngine.SceneManagement.SceneManager.sceneLoaded -= OnSceneLoaded;
        UnityEngine.SceneManagement.SceneManager.sceneLoaded += OnSceneLoaded;
    }

    static void OnSceneLoaded(UnityEngine.SceneManagement.Scene scene, UnityEngine.SceneManagement.LoadSceneMode mode) => castersDirty = true;

    public override void AddRenderPasses(ScriptableRenderer renderer, ref RenderingData renderingData)
    {
        var type = renderingData.cameraData.cameraType;
        if (!shader || !depthShader || (type != CameraType.Game && type != CameraType.SceneView)) return;
        if (!material) material = CoreUtils.CreateEngineMaterial(shader);
        if (!depthMaterial) { depthMaterial = CoreUtils.CreateEngineMaterial(depthShader); depthMaterial.enableInstancing = true; }

        var fog = VolumeManager.instance.stack.GetComponent<HeightFog>();
        var sky = VolumeManager.instance.stack.GetComponent<PhysicalSky>();
        bool fogOn = fog != null && fog.IsActive();
        bool skyOn = sky != null && sky.IsActive();
        bool volumetric = fogOn && settings.quality == Quality.Volumetric;
        if (RenderSettings.sun && (volumetric || settings.surfaceShadows)) renderer.EnqueuePass(shadowPass);
        else Shader.SetGlobalVector(SunShadowCache.ShaderIDs.parameters, Vector4.zero);
        if (fogOn || skyOn)     // the sky's aerial perspective is applied by the same pass
        {
            fogPass.ConfigureInput(ScriptableRenderPassInput.Depth);
            renderer.EnqueuePass(fogPass);
        }
    }

    protected override void Dispose(bool disposing)
    {
        foreach (var s in states.Values) s.Release();
        states.Clear();
        CoreUtils.Destroy(material);
        CoreUtils.Destroy(depthMaterial);
        Shader.SetGlobalVector(SunShadowCache.ShaderIDs.parameters, Vector4.zero);
    }

    CameraState GetState(Camera camera)
    {
        if (!states.TryGetValue(camera, out var state))
        {
            // Forget cameras that were destroyed.
            var dead = new List<Camera>();
            foreach (var c in states.Keys) if (!c) dead.Add(c);
            foreach (var c in dead) { states[c].Release(); states.Remove(c); }
            states[camera] = state = new CameraState();
        }
        return state;
    }

    // Re-renders the levels of the sun shadow clipmap that need it and binds it for every later pass of this camera.
    class SunShadowPass : ScriptableRenderPass
    {
        readonly HeightFogFeature feature;
        public SunShadowPass(HeightFogFeature feature) { this.feature = feature; }

        class PassData
        {
            public SunShadowCache cache;
            public List<int> levels;
            public Material material;
            public Vector4 parameters;
        }

        public override void RecordRenderGraph(RenderGraph renderGraph, ContextContainer frameData)
        {
            var cameraData = frameData.Get<UniversalCameraData>();
            var s = feature.settings;
            var state = feature.GetState(cameraData.camera);
            if (castersDirty || s.staticCasterLayers.value != gatheredLayers) { casters.Gather(s.staticCasterLayers); gatheredLayers = s.staticCasterLayers.value; castersDirty = false; }

            var request = new SunShadowCache.Request
            {
                sunForward = RenderSettings.sun.transform.forward,
                cameraPosition = cameraData.camera.transform.position,
                resolution = Mathf.Clamp(Mathf.ClosestPowerOfTwo(s.shadowResolution), 256, 8192),
                levelCount = s.shadowLevels,
                nearExtent = Mathf.Max(s.nearExtent, 1f),
                ratio = Mathf.Max(s.levelGrowth, 1.5f),
                recenterFraction = s.recenterFraction,
                angleThreshold = s.sunAngleThreshold,
                bias = s.shadowBias,
                normalBias = s.surfaceNormalBias,
                casters = casters,
            };
            state.shadow.Schedule(request, state.shadowLevels);
            foreach (int k in state.shadowLevels) state.shadow.Prepare(k, request);

            using (var builder = renderGraph.AddUnsafePass<PassData>("Dophlin Sun Shadow", out var data))
            {
                data.cache = state.shadow;
                data.levels = state.shadowLevels;
                data.material = feature.depthMaterial;
                data.parameters = new Vector4(state.shadow.levelCount, s.surfaceShadows ? 1 : 0, SunShadowCache.InnerRadius(request), request.ratio);
                builder.AllowPassCulling(false);
                builder.AllowGlobalStateModification(true);
                builder.SetRenderFunc((PassData d, UnsafeGraphContext context) =>
                {
                    var cmd = CommandBufferHelpers.GetNativeCommandBuffer(context.cmd);
                    foreach (int k in d.levels) d.cache.Render(cmd, k, casters, d.material);
                    cmd.SetGlobalTexture(SunShadowCache.ShaderIDs.map, d.cache.depth);
                    cmd.SetGlobalMatrixArray(SunShadowCache.ShaderIDs.worldToShadow, d.cache.worldToShadow);
                    cmd.SetGlobalVectorArray(SunShadowCache.ShaderIDs.levelParams, d.cache.levelParams);
                    cmd.SetGlobalVector(SunShadowCache.ShaderIDs.parameters, d.parameters);
                });
            }
        }
    }

    class FogPass : ScriptableRenderPass
    {
        readonly HeightFogFeature feature;
        public FogPass(HeightFogFeature feature) { this.feature = feature; }

        class PassData
        {
            public Material material;
            public MaterialPropertyBlock props;
            public int shaderPass;
            public TextureHandle source, raw, history;
        }

        public override void RecordRenderGraph(RenderGraph renderGraph, ContextContainer frameData)
        {
            var resources = frameData.Get<UniversalResourceData>();
            var cameraData = frameData.Get<UniversalCameraData>();
            if (resources.isActiveTargetBackBuffer) return;
            var s = feature.settings;
            var fog = VolumeManager.instance.stack.GetComponent<HeightFog>();
            var camera = cameraData.camera;
            var state = feature.GetState(camera);

            var source = resources.activeColorTexture;
            var desc = renderGraph.GetTextureDesc(source);
            desc.name = "_HeightFogColor";
            desc.clearBuffer = false;
            var target = renderGraph.CreateTexture(desc);

            if (s.quality == Quality.Analytic || !fog.IsActive())
            {
                var analytic = FogUniforms.From(fog, RenderSettings.sun, camera.transform.position);
                analytic.Apply(state.analyticProps);
                analytic.ApplyGlobal();
                using (var builder = renderGraph.AddRasterRenderPass<PassData>("Dophlin Height Fog", out var data))
                {
                    data.material = feature.material; data.props = state.analyticProps; data.shaderPass = 0; data.source = source;
                    builder.UseTexture(source);
                    builder.UseTexture(resources.cameraDepthTexture);
                    builder.SetRenderAttachment(target, 0);
                    builder.SetRenderFunc((PassData d, RasterGraphContext context) => Draw(context.cmd, d));
                }
                resources.cameraColor = target;
                return;
            }

            // History: reset after a pause (scene view idle), a jump, or a resize.
            int width = desc.width, height = desc.height;
            EnsureHistory(state, width, height);
            var cameraPos = camera.transform.position;
            float now = Time.realtimeSinceStartup;
            if (now - state.lastTime > 0.5f || (cameraPos - state.prevCameraPos).sqrMagnitude > 400f) state.historyValid = false;
            state.lastTime = now;

            var fogUniforms = FogUniforms.From(fog, RenderSettings.sun, cameraPos);
            fogUniforms.ApplyGlobal();
            void Fill(MaterialPropertyBlock props)
            {
                fogUniforms.Apply(props);
                props.SetVector(IDs.size, new Vector4(width, height, 1f / width, 1f / height));
                props.SetVector(IDs.parameters, new Vector4(s.samples, state.frame % 4096, s.temporalBlend, s.clampWidth));
                props.SetVector(IDs.historyParams, new Vector4(state.historyValid ? 1 : 0, (float)s.debugView, 0, 0));
                props.SetMatrix(IDs.prevViewProj, state.historyValid ? state.prevViewProj : Matrix4x4.zero);
                props.SetVector(IDs.prevCameraPos, state.prevCameraPos);
            }
            Fill(state.rayProps);
            Fill(state.resolveProps);
            state.rayProps.SetTexture(IDs.blueNoise, feature.blueNoise ? feature.blueNoise : Texture2D.grayTexture);

            var rawDesc = new TextureDesc(width, height)
            {
                format = GraphicsFormat.R32_UInt, name = "_VolRaw", clearBuffer = false, filterMode = FilterMode.Point,
            };
            var raw = renderGraph.CreateTexture(rawDesc);
            using (var builder = renderGraph.AddRasterRenderPass<PassData>("Dophlin Volumetric Raymarch", out var data))
            {
                data.material = feature.material; data.props = state.rayProps; data.shaderPass = 1;
                builder.UseTexture(resources.cameraDepthTexture);
                builder.SetRenderAttachment(raw, 0);
                builder.SetRenderFunc((PassData d, RasterGraphContext context) => Draw(context.cmd, d));
            }

            var prev = renderGraph.ImportTexture(state.flip ? state.historyA : state.historyB);
            var next = renderGraph.ImportTexture(state.flip ? state.historyB : state.historyA);
            using (var builder = renderGraph.AddRasterRenderPass<PassData>("Dophlin Volumetric Resolve", out var data))
            {
                data.material = feature.material; data.props = state.resolveProps; data.shaderPass = 2;
                data.source = source; data.raw = raw; data.history = prev;
                builder.UseTexture(source);
                builder.UseTexture(resources.cameraDepthTexture);
                builder.UseTexture(raw);
                builder.UseTexture(prev);
                builder.SetRenderAttachment(target, 0);
                builder.SetRenderAttachment(next, 1);
                builder.SetRenderFunc((PassData d, RasterGraphContext context) => Draw(context.cmd, d));
            }
            resources.cameraColor = target;

            state.flip = !state.flip;
            state.prevViewProj = GL.GetGPUProjectionMatrix(cameraData.GetProjectionMatrix(), true) * cameraData.GetViewMatrix();
            state.prevCameraPos = cameraPos;
            state.historyValid = true;
            state.frame++;
        }

        static void Draw(RasterCommandBuffer cmd, PassData d)
        {
            if (d.source.IsValid()) d.props.SetTexture(IDs.blitTexture, (RTHandle)d.source);
            if (d.raw.IsValid()) d.props.SetTexture(IDs.raw, (RTHandle)d.raw);
            if (d.history.IsValid()) d.props.SetTexture(IDs.history, (RTHandle)d.history);
            cmd.DrawProcedural(Matrix4x4.identity, d.material, d.shaderPass, MeshTopology.Triangles, 3, 1, d.props);
        }

        static void EnsureHistory(CameraState state, int width, int height)
        {
            if (state.historyA != null && state.historyA.rt.width == width && state.historyA.rt.height == height) return;
            state.historyA?.Release(); state.historyB?.Release();
            state.historyA = AllocHistory("_VolHistoryA", width, height);
            state.historyB = AllocHistory("_VolHistoryB", width, height);
            state.historyValid = false;
        }

        static RTHandle AllocHistory(string name, int width, int height)
        {
            var rt = new RenderTexture(new RenderTextureDescriptor(width, height, GraphicsFormat.R32_UInt, GraphicsFormat.None))
                { name = name, filterMode = FilterMode.Point, wrapMode = TextureWrapMode.Clamp };
            rt.Create();
            return RTHandles.Alloc(rt, true);
        }
    }

    // Fog profile from the two layers, plus lighting, computed once per frame. See HeightFog.hlsl for each vector.
    struct FogUniforms
    {
        Vector4 breaks, density, above, slope, camera, sunColor, sunDir, phase, extinction, sky;
        Color color;

        public static FogUniforms From(HeightFog fog, Light sun, Vector3 cameraPos)
        {
            float topA = fog.top.value, softA = Mathf.Max(fog.softness.value, 0.01f), densityA = fog.density.value;
            float topB = fog.hazeTop.value, softB = Mathf.Max(fog.hazeSoftness.value, 0.01f), densityB = fog.hazeDensity.value;
            float Sigma(float y) => densityA * Mathf.Clamp01((topA - y) / softA) + densityB * Mathf.Clamp01((topB - y) / softB);

            var b = new Vector4(topA - softA, topA, topB - softB, topB);
            for (int i = 1; i < 4; i++)     // sort the four breakpoints
                for (int j = i; j > 0 && b[j - 1] > b[j]; j--) { float t = b[j]; b[j] = b[j - 1]; b[j - 1] = t; }
            Vector4 s = default, g = default, m = default;
            for (int i = 0; i < 4; i++) s[i] = Sigma(b[i]);
            for (int k = 2; k >= 0; k--) g[k] = g[k + 1] + 0.5f * (s[k] + s[k + 1]) * (b[k + 1] - b[k]);
            for (int k = 0; k < 3; k++)
            {
                float width = b[k + 1] - b[k];
                m[k] = width > 1e-5f ? (s[k] - s[k + 1]) / width : 0;
            }

            // Terms of the camera's height, the same for every pixel (FogG in HeightFog.hlsl).
            float y = cameraPos.y, fogAbove;
            if (y >= b[3]) fogAbove = 0;
            else if (y < b[0]) fogAbove = g[0] + s[0] * (b[0] - y);
            else
            {
                int k = y < b[1] ? 0 : y < b[2] ? 1 : 2;
                float d = b[k + 1] - y;
                fogAbove = g[k + 1] + d * (s[k + 1] + 0.5f * m[k] * d);
            }

            bool lit = sun && sun.isActiveAndEnabled;
            var c = lit ? sun.color.linear * sun.intensity * fog.sunScattering.value : Color.black;
            return new FogUniforms
            {
                breaks = b, density = s, above = g, slope = m,
                camera = new Vector4(y, fogAbove, Sigma(y), 0),
                color = fog.color.value,
                sunColor = new Vector4(c.r, c.g, c.b, 0),
                sunDir = lit ? -sun.transform.forward : Vector3.up,
                phase = new Vector4(fog.anisotropy.value, fog.backScatter.value, fog.backAnisotropy.value, fog.multipleScattering.value),
                extinction = new Vector4(fog.sunExtinction.value, 0.05f, 0, 0),
                sky = new Vector4(fog.skyColors.value, 0, 0, 0),
            };
        }

        // Also as globals, for transparent shaders that fog themselves (ApplyHeightFog), like clouds.
        public void ApplyGlobal()
        {
            Shader.SetGlobalVector(IDs.fogB, breaks);
            Shader.SetGlobalVector(IDs.fogS, density);
            Shader.SetGlobalVector(IDs.fogG, above);
            Shader.SetGlobalVector(IDs.fogM, slope);
            Shader.SetGlobalColor(IDs.fogColor, color);
            Shader.SetGlobalVector(IDs.fogSunColor, sunColor);
            Shader.SetGlobalVector(IDs.fogSunDir, sunDir);
            Shader.SetGlobalVector(IDs.fogPhase, phase);
            Shader.SetGlobalVector(IDs.fogSunExtinction, extinction);
            Shader.SetGlobalVector(IDs.fogSky, sky);
        }

        public void Apply(MaterialPropertyBlock p)
        {
            p.SetVector(IDs.fogB, breaks);
            p.SetVector(IDs.fogS, density);
            p.SetVector(IDs.fogG, above);
            p.SetVector(IDs.fogM, slope);
            p.SetVector(IDs.fogCamera, camera);
            p.SetColor(IDs.fogColor, color);
            p.SetVector(IDs.fogSunColor, sunColor);
            p.SetVector(IDs.fogSunDir, sunDir);
            p.SetVector(IDs.fogPhase, phase);
            p.SetVector(IDs.fogSunExtinction, extinction);
            p.SetVector(IDs.fogSky, sky);
            p.SetVector(IDs.blitScaleBias, new Vector4(1, 1, 0, 0));
        }
    }

    static class IDs
    {
        public static readonly int fogB = Shader.PropertyToID("_FogB");
        public static readonly int fogS = Shader.PropertyToID("_FogS");
        public static readonly int fogG = Shader.PropertyToID("_FogG");
        public static readonly int fogM = Shader.PropertyToID("_FogM");
        public static readonly int fogCamera = Shader.PropertyToID("_FogCamera");
        public static readonly int fogColor = Shader.PropertyToID("_FogColor");
        public static readonly int fogSunColor = Shader.PropertyToID("_FogSunColor");
        public static readonly int fogSunDir = Shader.PropertyToID("_FogSunDir");
        public static readonly int fogPhase = Shader.PropertyToID("_FogPhase");
        public static readonly int fogSunExtinction = Shader.PropertyToID("_FogSunExtinction");
        public static readonly int fogSky = Shader.PropertyToID("_FogSky");
        public static readonly int blueNoise = Shader.PropertyToID("_VolBlueNoise");
        public static readonly int raw = Shader.PropertyToID("_VolRaw");
        public static readonly int history = Shader.PropertyToID("_VolHistory");
        public static readonly int size = Shader.PropertyToID("_VolSize");
        public static readonly int parameters = Shader.PropertyToID("_VolParams");
        public static readonly int historyParams = Shader.PropertyToID("_VolHistoryParams");
        public static readonly int prevViewProj = Shader.PropertyToID("_VolPrevViewProj");
        public static readonly int prevCameraPos = Shader.PropertyToID("_VolPrevCameraPos");
        public static readonly int blitTexture = Shader.PropertyToID("_BlitTexture");
        public static readonly int blitScaleBias = Shader.PropertyToID("_BlitScaleBias");
    }
}
