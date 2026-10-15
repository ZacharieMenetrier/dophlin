// Bodies of the DepthOnly and DepthNormals passes shared by the opaque shaders (Dophlin/Atlas, Dophlin/Lit).
#ifndef DOPHLIN_DEPTH_PASSES_INCLUDED
#define DOPHLIN_DEPTH_PASSES_INCLUDED

#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

struct DepthAttributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; UNITY_VERTEX_INPUT_INSTANCE_ID };
struct DepthNormalsVaryings { float4 positionCS : SV_POSITION; float3 normalWS : TEXCOORD0; };

float4 DepthOnlyVert(DepthAttributes i) : SV_POSITION
{
    UNITY_SETUP_INSTANCE_ID(i);
    return TransformObjectToHClip(i.positionOS.xyz);
}

half DepthOnlyFrag() : SV_Target { return 0; }

DepthNormalsVaryings DepthNormalsVert(DepthAttributes i)
{
    UNITY_SETUP_INSTANCE_ID(i);
    DepthNormalsVaryings o;
    o.positionCS = TransformObjectToHClip(i.positionOS.xyz);
    o.normalWS = TransformObjectToWorldNormal(i.normalOS);
    return o;
}

// Back faces (Cull Off) report their own side.
half4 DepthNormalsFrag(DepthNormalsVaryings i, FRONT_FACE_TYPE face : FRONT_FACE_SEMANTIC) : SV_Target
{
    return half4(normalize(i.normalWS) * IS_FRONT_VFACE(face, 1, -1), 0);
}

#endif
