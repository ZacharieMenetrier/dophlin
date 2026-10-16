// Bodies of the DepthOnly and DepthNormals passes shared by the opaque shaders (Dophlin/Atlas, Dophlin/Lit).
// DOPHLIN_CUTOUT (Dophlin/Lit only, declares _CutoutMap and _Cutoff) alpha-clips them like the color pass.
#ifndef DOPHLIN_DEPTH_PASSES_INCLUDED
#define DOPHLIN_DEPTH_PASSES_INCLUDED

#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

struct DepthAttributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
struct DepthOnlyVaryings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; };
struct DepthNormalsVaryings { float4 positionCS : SV_POSITION; float3 normalWS : TEXCOORD0; float2 uv : TEXCOORD1; };

DepthOnlyVaryings DepthOnlyVert(DepthAttributes i)
{
    UNITY_SETUP_INSTANCE_ID(i);
    DepthOnlyVaryings o;
    o.positionCS = TransformObjectToHClip(i.positionOS.xyz);
    o.uv = i.uv;
    return o;
}

half DepthOnlyFrag(DepthOnlyVaryings i) : SV_Target
{
#if DOPHLIN_CUTOUT
    clip(SAMPLE_TEXTURE2D(_CutoutMap, sampler_CutoutMap, TRANSFORM_TEX(i.uv, _CutoutMap)).r - _Cutoff);
#endif
    return 0;
}

DepthNormalsVaryings DepthNormalsVert(DepthAttributes i)
{
    UNITY_SETUP_INSTANCE_ID(i);
    DepthNormalsVaryings o;
    o.positionCS = TransformObjectToHClip(i.positionOS.xyz);
    o.normalWS = TransformObjectToWorldNormal(i.normalOS);
    o.uv = i.uv;
    return o;
}

// Back faces (Cull Off) report their own side.
half4 DepthNormalsFrag(DepthNormalsVaryings i, FRONT_FACE_TYPE face : FRONT_FACE_SEMANTIC) : SV_Target
{
#if DOPHLIN_CUTOUT
    clip(SAMPLE_TEXTURE2D(_CutoutMap, sampler_CutoutMap, TRANSFORM_TEX(i.uv, _CutoutMap)).r - _Cutoff);
#endif
    return half4(normalize(i.normalWS) * IS_FRONT_VFACE(face, 1, -1), 0);
}

#endif
