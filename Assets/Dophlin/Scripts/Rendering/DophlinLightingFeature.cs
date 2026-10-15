using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.RenderGraphModule;
using UnityEngine.Rendering.Universal;

// Global lighting switches for the Dophlin shaders (Atlas, Lit, Water).
//   Unlit: surfaces show their albedo under the sun's colour dimmed by the atmosphere (raw albedo without the physical
//   sky): no N·L, no shadows, no ambient, no baked occlusion or height tint. The sky, the height fog (its volumetric
//   shadows included), the aerial perspective and the clouds are unchanged. URP's realtime shadow map is skipped.
// The DOPHLIN_UNLIT keyword is turned on at the start of each camera and off at its end, so a camera rendered
// without this feature (or with it inactive) always gets the lit shaders.
public class DophlinLightingFeature : ScriptableRendererFeature
{
    public bool unlit;

    // Created in Create(): Unity refuses it in a ScriptableObject's static or field initializers.
    static GlobalKeyword unlitKeyword;

    KeywordPass beginPass, endPass;

    public override void Create()
    {
        unlitKeyword = GlobalKeyword.Create("DOPHLIN_UNLIT");
        beginPass = new KeywordPass(true) { renderPassEvent = RenderPassEvent.BeforeRendering };
        endPass = new KeywordPass(false) { renderPassEvent = RenderPassEvent.AfterRendering };
    }

    // Before culling: no shadow distance means URP neither culls nor renders main light shadows, as with the camera's
    // own Render Shadows toggle off.
    public override void OnCameraPreCull(ScriptableRenderer renderer, in CameraData cameraData)
    {
        if (unlit) cameraData.maxShadowDistance = 0f;
    }

    public override void AddRenderPasses(ScriptableRenderer renderer, ref RenderingData renderingData)
    {
        if (!unlit) return;
        renderer.EnqueuePass(beginPass);
        renderer.EnqueuePass(endPass);
    }

    protected override void Dispose(bool disposing)
    {
        if (unlitKeyword.name != null) Shader.SetKeyword(unlitKeyword, false);
    }

    class KeywordPass : ScriptableRenderPass
    {
        readonly bool enable;
        public KeywordPass(bool enable) { this.enable = enable; }

        class PassData { public bool enable; }

        public override void RecordRenderGraph(RenderGraph renderGraph, ContextContainer frameData)
        {
            using (var builder = renderGraph.AddUnsafePass<PassData>(enable ? "Dophlin Unlit On" : "Dophlin Unlit Off", out var data))
            {
                data.enable = enable;
                builder.AllowPassCulling(false);
                builder.AllowGlobalStateModification(true);
                builder.SetRenderFunc((PassData d, UnsafeGraphContext context) => context.cmd.SetKeyword(unlitKeyword, d.enable));
            }
        }
    }
}
