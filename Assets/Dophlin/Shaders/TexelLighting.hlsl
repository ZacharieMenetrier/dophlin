// Per-texel lighting: lighting is evaluated at the world position of the texel centre, so shadow edges and
// light gradients land on the texture's pixel grid while the screen itself stays high resolution.
// Based on "The Quest for Efficient Per-Texel Lighting" (Unity Discussions).
#ifndef DOPHLIN_TEXEL_LIGHTING_INCLUDED
#define DOPHLIN_TEXEL_LIGHTING_INCLUDED

#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl"
#include "SunShadow.hlsl"
#include "PhysicalSky.hlsl"

// uv: the UV whose integer lattice / texelsPerUnit is the texel grid (e.g. tile UV with 32 texels per tile).
// Screen derivatives give dPos/dUV on the triangle plane; the position is moved by the UV offset to the texel centre.
float3 SnapToTexel(float3 positionWS, float2 uv, float texelsPerUnit)
{
    float2 uvT = uv * texelsPerUnit;
    float2 delta = (floor(uvT) + 0.5 - uvT) / texelsPerUnit;

    float2 duvdx = ddx(uv), duvdy = ddy(uv);
    float3 dpdx = ddx(positionWS), dpdy = ddy(positionWS);
    float det = duvdx.x * duvdy.y - duvdx.y * duvdy.x;
    if (abs(det) < 1e-12) return positionWS;    // UVs degenerate on screen (edge-on face)
    // Invert the 2x2 UV Jacobian: dPos/du and dPos/dv.
    float3 dpdu = (dpdx * duvdy.y - dpdy * duvdx.y) / det;
    float3 dpdv = (dpdy * duvdx.x - dpdx * duvdy.x) / det;
    return positionWS + dpdu * delta.x + dpdv * delta.y;
}

// Blob shadows (BlobShadow.cs, uploaded by BlobShadowFeature): soft discs under characters, evaluated at the snapped texel
// position so they step on the texture grid like the other shadows. Only shaders that ask for them (Dophlin/Atlas) get them.
#define DOPHLIN_MAX_BLOBS 4
#define DOPHLIN_BLOB_AMBIENT 0.4     // share of the ambient light a full blob also removes, so it shows in shadow too
int _DophlinBlobCount;
float4 _DophlinBlobCenter[DOPHLIN_MAX_BLOBS];     // feet (world), disc radius (m)
float4 _DophlinBlobParams[DOPHLIN_MAX_BLOBS];     // strength, -, height above the feet (m), soft edge (share of the radius)
float4 _DophlinBlobFade[DOPHLIN_MAX_BLOBS];       // full strength down to this depth below the feet (m), gone at this depth (m)

// Share of the sun removed at a surface point. Upright surfaces (the world's cliffs) never take the blob.
half BlobShadowAt(float3 positionWS, half3 normalWS)
{
    half upright = smoothstep(0.2, 0.5, normalWS.y);
    half keep = 1;
    for (int i = 0; i < _DophlinBlobCount; i++)
    {
        float3 d = positionWS - _DophlinBlobCenter[i].xyz;
        if (d.y > _DophlinBlobParams[i].z) continue;
        float r = length(d.xz) / _DophlinBlobCenter[i].w;
        float fade = saturate((_DophlinBlobFade[i].y + d.y) / (_DophlinBlobFade[i].y - _DophlinBlobFade[i].x));
        keep *= 1 - _DophlinBlobParams[i].x * upright * smoothstep(1, 1 - _DophlinBlobParams[i].w, r) * fade;
    }
    return 1 - keep;
}

// Main light (sun) with its shadows (URP's cascades if enabled, and the cached sun shadow clipmap of
// HeightFogFeature), plus ambient light so shade is never pure black. With the physical sky, the sunlight is
// dimmed by the atmosphere and the ambient light comes from the sky.
half3 TexelLighting(float3 snappedWS, half3 normalWS, half blob = 0)
{
    float4 shadowCoord = TransformWorldToShadowCoord(snappedWS);
    Light sun = GetMainLight(shadowCoord, snappedWS, half4(1, 1, 1, 1));
    half ndotl = saturate(dot(normalWS, sun.direction));
    half shadow = sun.shadowAttenuation;
    if (ndotl > 0) shadow *= DophlinSurfaceShadow(snappedWS, normalWS);
    half3 sunColor = sun.color;
    half3 ambient;
    if (SkyActive()) { sunColor *= _SkySunTint.rgb; ambient = SkyAmbient(normalWS); }
    else ambient = SampleSH(normalWS);
    return sunColor * ndotl * shadow * sun.distanceAttenuation * (1 - blob) + ambient * (1 - blob * DOPHLIN_BLOB_AMBIENT);
}

// Flat lighting for low-poly characters (DOPHLIN_FLAT on Dophlin/Lit): no N·L and no self-shadow, only the shadows
// cast by the static world (the sun shadow clipmap, which never holds moving objects) and a direction-independent
// ambient. The clipmap sample is offset toward the sun rather than along the normal, so it is the same on every face.
half3 FlatLighting(float3 positionWS)
{
    Light sun = GetMainLight();
    half shadow = DophlinSurfaceShadow(positionWS, sun.direction);
    half3 sunColor = sun.color;
    half3 ambient;
    if (SkyActive()) { sunColor *= _SkySunTint.rgb; ambient = SkyAverageRadiance(); }
    else ambient = SampleSH(half3(0, 0, 0));
    return sunColor * shadow + ambient;
}

// Unlit mode (DOPHLIN_UNLIT, DophlinLightingFeature): albedo under the sun's colour dimmed by the atmosphere, with no
// N·L, shadow or ambient, so it still follows the time of day. Raw albedo without the physical sky.
half3 UnlitLight()
{
    return SkyActive() ? _MainLightColor.rgb * _SkySunTint.rgb : 1;
}

#endif
