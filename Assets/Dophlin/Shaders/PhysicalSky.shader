// Skybox of the physical sky (PhysicalSky.hlsl): one lookup in the sky view table, the sun disk and an artistic
// halo dimmed by the atmosphere. Used by the scene's skybox material.
Shader "Dophlin/Sky"
{
    SubShader
    {
        Tags { "Queue" = "Background" "RenderType" = "Background" "PreviewType" = "Skybox" "RenderPipeline" = "UniversalPipeline" }
        Cull Off ZWrite Off
        Pass
        {
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            #include "PhysicalSky.hlsl"

            float4 _SkySunHalo;     // halo intensity, halo tightness (exponent)

            struct Attributes { float4 positionOS : POSITION; };
            struct Varyings { float4 positionCS : SV_POSITION; float3 dir : TEXCOORD0; };

            Varyings vert(Attributes i)
            {
                Varyings o;
                o.positionCS = TransformObjectToHClip(i.positionOS.xyz);
                o.dir = i.positionOS.xyz;
                return o;
            }

            half4 frag(Varyings i) : SV_Target
            {
                float3 dir = normalize(i.dir);
                if (!SkyActive()) return half4(0.4, 0.5, 0.65, 1);
                float3 color = SkyRadiance(dir);
                float3 sunLight = _SkySunColor.rgb / SKY_PI * _SkySunTint.rgb;     // URP light units
                float c = dot(dir, _SkySunDir.xyz);

                // Halo: a soft corona around the sun, on top of the physical glow.
                color += sunLight * _SkySunHalo.x * pow(saturate(c), _SkySunHalo.y);

                // Sun disk with limb darkening, gone below the horizon.
                float angle = acos(clamp(c, -1, 1));
                if (angle < _SkySunDir.w)
                {
                    float x = angle / _SkySunDir.w;
                    color += _SkySunColor.rgb * _SkySunColor.w * _SkySunTint.rgb * (1 - 0.6 * (1 - sqrt(saturate(1 - x * x))));
                }
                return half4(color, 1);
            }
            ENDHLSL
        }
    }
}
