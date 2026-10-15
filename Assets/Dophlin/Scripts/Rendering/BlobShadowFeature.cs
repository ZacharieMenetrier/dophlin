using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

// Uploads the BlobShadow of every character as shader globals; Dophlin/Atlas darkens the sun at each snapped texel
// (TexelLighting.hlsl, BlobShadowAt), so the blobs sit on the same texel grid as the world's other shadows.
public class BlobShadowFeature : ScriptableRendererFeature
{
    const int Max = 4;     // DOPHLIN_MAX_BLOBS in TexelLighting.hlsl

    static readonly int countID = Shader.PropertyToID("_DophlinBlobCount"), centerID = Shader.PropertyToID("_DophlinBlobCenter"),
        paramsID = Shader.PropertyToID("_DophlinBlobParams"), fadeID = Shader.PropertyToID("_DophlinBlobFade");
    static readonly Vector4[] centers = new Vector4[Max], parameters = new Vector4[Max], fades = new Vector4[Max];

    public override void Create() { }

    public override void AddRenderPasses(ScriptableRenderer renderer, ref RenderingData renderingData)
    {
        int n = Mathf.Min(BlobShadow.Active.Count, Max);
        for (int i = 0; i < n; i++)
        {
            var blob = BlobShadow.Active[i];
            var feet = blob.transform.position;
            centers[i] = new Vector4(feet.x, feet.y, feet.z, blob.radius);
            parameters[i] = new Vector4(blob.strength, 0, blob.heightAbove, blob.softness);
            fades[i] = new Vector4(Mathf.Min(blob.fadeStart, blob.fadeDepth - 0.01f), blob.fadeDepth, 0, 0);
        }
        Shader.SetGlobalInteger(countID, n);
        Shader.SetGlobalVectorArray(centerID, centers);
        Shader.SetGlobalVectorArray(paramsID, parameters);
        Shader.SetGlobalVectorArray(fadeID, fades);
    }
}
