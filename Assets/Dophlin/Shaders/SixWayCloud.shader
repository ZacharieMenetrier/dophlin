// Cumulus card with six-way lighting: two textures hold how much light the cloud lets through towards the viewer
// when lit from +X, -X, +Y (first) and -Y, +Z, -Z (second) in the card's frame (x right, y up, z towards the
// viewer), plus its opacity. The card faces the camera; the sun's direction in that frame blends the six maps.
// Lit by the physical sky (sun and ambient), then fogged like the world. Baked by CloudFieldGenerator.
Shader "Dophlin/SixWayCloud"
{
    Properties
    {
        _LightA ("+X -X +Y, opacity", 2D) = "black" {}
        _LightB ("-Y +Z -Z", 2D) = "black" {}
        _Brightness ("Brightness", Float) = 1
    }
    SubShader
    {
        Tags { "RenderType" = "Transparent" "Queue" = "Transparent" "RenderPipeline" = "UniversalPipeline" "IgnoreProjector" = "True" }
        Pass
        {
            Name "Cloud"
            Tags { "LightMode" = "UniversalForward" }
            Blend One OneMinusSrcAlpha
            ZWrite Off Cull Off
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            #include "HeightFog.hlsl"

            TEXTURE2D(_LightA); TEXTURE2D(_LightB); SAMPLER(sampler_LightA);
            CBUFFER_START(UnityPerMaterial)
                float4 _LightA_ST;
                float _Brightness;
            CBUFFER_END

            struct Attributes { float4 positionOS : POSITION; float2 uv : TEXCOORD0; };
            struct Varyings
            {
                float4 positionCS : SV_POSITION;
                float2 uv : TEXCOORD0;
                float3 positionWS : TEXCOORD1;
                float3 sunCard : TEXCOORD2;     // sun direction in the card's frame
            };

            Varyings vert(Attributes i)
            {
                Varyings o;
                float3 center = TransformObjectToWorld(float3(0, 0, 0));
                float size = length(TransformObjectToWorldDir(float3(1, 0, 0), false));
                float3 right = UNITY_MATRIX_V[0].xyz, up = UNITY_MATRIX_V[1].xyz, toViewer = UNITY_MATRIX_V[2].xyz;
                // Mirror every other card so the field does not repeat one shape.
                float flip = frac(sin(dot(center, float3(12.9898, 78.233, 37.719))) * 43758.5453) > 0.5 ? -1 : 1;
                o.positionWS = center + (right * i.positionOS.x * flip + up * i.positionOS.y) * size;
                o.positionCS = TransformWorldToHClip(o.positionWS);
                o.uv = i.uv;
                o.sunCard = float3(dot(_SkySunDir.xyz, right) * flip, dot(_SkySunDir.xyz, up), dot(_SkySunDir.xyz, toViewer));
                return o;
            }

            half4 frag(Varyings i) : SV_Target
            {
                float4 a = SAMPLE_TEXTURE2D(_LightA, sampler_LightA, i.uv);
                float4 b = SAMPLE_TEXTURE2D(_LightB, sampler_LightA, i.uv);
                float alpha = a.a;
                if (alpha < 0.003) discard;
                float3 s = i.sunCard;
                float3 pos = max(s, 0), neg = max(-s, 0);
                float lit = a.r * pos.x + a.g * neg.x + a.b * pos.y + b.r * neg.y + b.g * pos.z + b.b * neg.z;

                float3 sunLight = SkyActive() ? _SkySunColor.rgb / SKY_PI * _SkySunTint.rgb : _MainLightColor.rgb;
                float3 ambient = SkyActive() ? SkyAmbient(float3(0, 1, 0)) : _GlossyEnvironmentColor.rgb;
                float3 color = (sunLight * lit + ambient * alpha) * _Brightness;      // premultiplied

                // Fog and air between the camera and the card, like the opaque world.
                float3 fogged = ApplyHeightFog(color / alpha, _WorldSpaceCameraPos, i.positionWS);
                return half4(fogged * alpha, alpha);
            }
            ENDHLSL
        }
    }
}
