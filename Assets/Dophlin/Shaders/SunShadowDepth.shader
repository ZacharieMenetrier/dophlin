// Renders the static world into the cached sun shadow clipmap (SunShadowCache.cs): depth only, instanced.
Shader "Hidden/Dophlin/SunShadowDepth"
{
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        Pass
        {
            Name "SunDepth"
            ZWrite On ZTest LEqual Cull Off ColorMask 0
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

            float4x4 _DophlinSunViewProj;       // GPU clip matrix of the level's orthographic view

            struct Attributes { float4 positionOS : POSITION; UNITY_VERTEX_INPUT_INSTANCE_ID };

            float4 vert(Attributes i) : SV_POSITION
            {
                UNITY_SETUP_INSTANCE_ID(i);
                return mul(_DophlinSunViewProj, float4(TransformObjectToWorld(i.positionOS.xyz), 1));
            }

            half4 frag() : SV_Target { return 0; }
            ENDHLSL
        }
    }
}
