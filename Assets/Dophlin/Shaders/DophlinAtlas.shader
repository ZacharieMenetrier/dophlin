// Port of AtlasMat (Blender/texture_apply.py): picks a 32 px tile of the 4x7 atlas per 4 m square.
// Rows from the top: ground, cliff strata A, B, C (by world height), rocks, tree wood, leaves.
// Per-face data comes from Blender's export (dophlin_unity_export.py):
//   vertex colour: r wall, g rock, b wood, a leaf.
// Lit per texel (TexelLighting.hlsl): sun and shadows are sampled at the centre of each 32 px tile texel.
// No ShadowCaster pass: the static world casts into HeightFogFeature's cached clipmap, URP's realtime shadows
// only hold moving objects.
Shader "Dophlin/Atlas"
{
    Properties
    {
        [NoScaleOffset] _BaseMap ("Atlas", 2D) = "white" {}
        _Band ("Stratum height (m)", Float) = 8
        _ZLow ("Ground height", Float) = 0
        _ZHigh ("Highest top", Float) = 42.92
        _LowDark ("Brightness at the ground", Range(0, 1)) = 0.6
    }
    SubShader
    {
        Tags { "RenderType" = "Opaque" "RenderPipeline" = "UniversalPipeline" "Queue" = "Geometry" }
        Pass
        {
            Name "ForwardLit"
            Tags { "LightMode" = "UniversalForward" }
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile _ _MAIN_LIGHT_SHADOWS _MAIN_LIGHT_SHADOWS_CASCADE _MAIN_LIGHT_SHADOWS_SCREEN
            #pragma multi_compile_fragment _ _SHADOWS_SOFT _SHADOWS_SOFT_LOW _SHADOWS_SOFT_MEDIUM _SHADOWS_SOFT_HIGH
            #pragma multi_compile_fragment _ DOPHLIN_UNLIT
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            #include "TexelLighting.hlsl"

            TEXTURE2D(_BaseMap); SAMPLER(sampler_point_clamp);
            CBUFFER_START(UnityPerMaterial)
                float _Band, _ZLow, _ZHigh, _LowDark;
            CBUFFER_END

            #define COLS 4.0
            #define ROWS 7.0
            #define ROCK 4.0
            #define WOOD 5.0
            #define LEAF 6.0
            #define TEXELS 32.0    // texels per atlas tile, i.e. per unit of uv

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; float4 flags : COLOR; };
            struct Varyings
            {
                float4 positionCS : SV_POSITION;
                float2 uv : TEXCOORD0;
                float3 positionWS : TEXCOORD1;
                nointerpolation float4 flags : TEXCOORD4;
                float3 normalWS : TEXCOORD5;
            };

            Varyings vert(Attributes i)
            {
                Varyings o;
                o.positionWS = TransformObjectToWorld(i.positionOS.xyz);
                o.positionCS = TransformWorldToHClip(o.positionWS);
                o.uv = i.uv;
                o.flags = i.flags;
                o.normalWS = TransformObjectToWorldNormal(i.normalOS);
                return o;
            }

            float2 hash2(float3 p)      // stands in for Blender's white noise: a variant + a rotation per tile
            {
                p = frac(p * float3(0.1031, 0.1030, 0.0973));
                p += dot(p, p.yzx + 33.33);
                return frac((p.xx + p.yz) * p.zy);
            }

            half4 frag(Varyings i) : SV_Target
            {
                float2 t = floor(i.uv), f = i.uv - t;
                bool wall = i.flags.r > 0.5;
                float s = floor(i.positionWS.y / _Band);
                float band = 1 + (s - 3 * floor(s / 3));    // floored modulo: fmod goes negative below y=0    // strata follow world height
                float row = wall ? band : 0;
                float2 n = hash2(float3(t, row));
                float variant = floor(n.x * COLS), rot = floor(n.y * 4);

                float2 g = 1 - f, uv;
                if (wall) uv = float2(fmod(rot, 2) >= 1 ? g.x : f.x, f.y);  // walls only mirror: strata stay level
                else if (rot < 1) uv = f;
                else if (rot < 2) uv = float2(g.y, f.x);
                else if (rot < 3) uv = g;
                else uv = float2(f.y, g.x);

                if (i.flags.g > 0.5) row = ROCK;
                if (i.flags.b > 0.5) row = WOOD;
                if (i.flags.a > 0.5) row = LEAF;
                float2 atlas = float2((variant + uv.x * 0.999) / COLS, (ROWS - 1 - row + uv.y * 0.999) / ROWS);
                // Point-sampled, but pick the mip from the screen footprint (in 32 px tile texels) so distant ground is averaged, not aliased.
                // Capped at mip 4 (2 px per tile) so the mips of neighbouring atlas tiles barely bleed.
                float2 dx = ddx(i.uv) * 32, dy = ddy(i.uv) * 32;
                float lod = clamp(0.5 * log2(max(max(dot(dx, dx), dot(dy, dy)), 1e-6)), 0, 4);
                half4 c = SAMPLE_TEXTURE2D_LOD(_BaseMap, sampler_point_clamp, atlas, lod);

            #if DOPHLIN_UNLIT
                return half4(c.rgb * UnlitLight(), 1);
            #else
                float tint = lerp(_LowDark, 1, saturate((i.positionWS.y - _ZLow) / max(_ZHigh - _ZLow, 1e-3)));
                float3 texelWS = SnapToTexel(i.positionWS, i.uv, TEXELS);
                half3 normalWS = normalize(i.normalWS);
                half3 light = TexelLighting(texelWS, normalWS, BlobShadowAt(texelWS, normalWS));
                return half4(c.rgb * tint * light, 1);
            #endif
            }
            ENDHLSL
        }
        Pass
        {
            Name "DepthOnly"
            Tags { "LightMode" = "DepthOnly" }
            ColorMask R
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            float4 vert(float4 positionOS : POSITION) : SV_POSITION { return TransformObjectToHClip(positionOS.xyz); }
            half frag() : SV_Target { return 0; }
            ENDHLSL
        }
        Pass
        {
            Name "DepthNormals"
            Tags { "LightMode" = "DepthNormals" }
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; };
            struct Varyings { float4 positionCS : SV_POSITION; float3 normalWS : TEXCOORD0; };
            Varyings vert(Attributes i)
            {
                Varyings o;
                o.positionCS = TransformObjectToHClip(i.positionOS.xyz);
                o.normalWS = TransformObjectToWorldNormal(i.normalOS);
                return o;
            }
            half4 frag(Varyings i) : SV_Target { return half4(normalize(i.normalWS), 0); }
            ENDHLSL
        }
    }
}
