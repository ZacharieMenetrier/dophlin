// Water: lakes and rivers (Blender's WaterMat). Opaque.
// Flat water is a rippled mirror: the sky (PhysicalSky) reflected by Schlick's Fresnel over a body lit like the
// ground, light in the shallows and dark away from the shores, with the sun's highlight and foam:
//  - ripples: flow.py's tiling slope map, moved along flow.py's current by two-phase flow (Vlachos, "Water Flow in
//    Portal 2", SIGGRAPH 2010), each texel picking one phase by blue noise instead of crossfading, so it stays crisp;
//    the phases are offset by a smooth noise so the resets don't pulse together. Where texels shrink below a pixel
//    the ripples flatten and their slope goes into the highlight's roughness instead (as Toksvig, 2005), so far
//    water turns to a broad glint rather than noise.
//  - foam: near the shores (flow.py's distance to them), in fast water and toward a waterfall's lip (all white at
//    the lip, to meet the fall's foam top), on the ripples' crests first; pure white, moved the same way.
// Lake walls (and anything not flat) are a placeholder: the shallow colour, lit like the ground.
// Everything is computed at the texel's centre, so the reflection, highlight and foam step through the texels.
Shader "Dophlin/Water"
{
    Properties
    {
        [NoScaleOffset] _FlowMap ("Flow map (flow.py)", 2D) = "grey" {}
        [NoScaleOffset] _RippleMap ("Ripples (flow.py)", 2D) = "grey" {}
        [NoScaleOffset] _BlueNoise ("Blue noise", 2D) = "grey" {}
        _FlowRect ("Flow map square: x, y, 1 / size, top speed", Vector) = (0, 0, 1, 1)
        _ShoreRange ("Flow map distances: shore outside, inside, lip (m)", Vector) = (8, 56, 0, 0)
        _FlowPeriod ("Flow cycle (s)", Float) = 2
        _ShallowColor ("Shallow water", Color) = (0.13, 0.45, 0.42, 1)
        _DeepColor ("Deep water", Color) = (0.03, 0.12, 0.15, 1)
        _DeepDistance ("Deep this far from the shore (m)", Float) = 20
        _Ripple ("Ripple slope", Range(0, 1)) = 0.2
        _Roughness ("Sun highlight roughness", Range(0.01, 1)) = 0.06
        _FoamWidth ("Shore foam width (m)", Float) = 2
        _FastFoam ("Foam from this speed (m/s)", Float) = 1.5
        _LipFoam ("Foam toward a waterfall's lip (m)", Float) = 8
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

            TEXTURE2D(_FlowMap); SAMPLER(sampler_linear_clamp);
            TEXTURE2D(_RippleMap);
            TEXTURE2D(_BlueNoise);
            CBUFFER_START(UnityPerMaterial)
                float4 _FlowRect, _ShoreRange;
                half4 _ShallowColor, _DeepColor;
                float _FlowPeriod;
                float _DeepDistance, _Ripple, _Roughness, _FoamWidth, _FastFoam, _LipFoam;
            CBUFFER_END

            #define TEXELS 32.0   // texels per unit of uv
            #define TILE 4.0      // meters per unit of uv (Blender's box projection: x, y on flat faces, z up walls)
            #define RIPPLE_PX 128   // flow.py's ripple map: texels a side
            #define WATER_F0 0.02

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; };
            struct Varyings
            {
                float4 positionCS : SV_POSITION;
                float2 uv : TEXCOORD0;
                float3 positionWS : TEXCOORD1;
                float3 normalWS : TEXCOORD2;
            };

            Varyings vert(Attributes i)
            {
                Varyings o;
                o.positionWS = TransformObjectToWorld(i.positionOS.xyz);
                o.positionCS = TransformWorldToHClip(o.positionWS);
                o.uv = i.uv;
                o.normalWS = TransformObjectToWorldNormal(i.normalOS);
                return o;
            }

            float2 hash2(float3 p)
            {
                p = frac(p * float3(0.1031, 0.1030, 0.0973));
                p += dot(p, p.yzx + 33.33);
                return frac((p.xx + p.yz) * p.zy);
            }

            float ValueNoise(float2 p)
            {
                float2 i = floor(p), f = p - i;
                f = f * f * (3 - 2 * f);
                return lerp(lerp(hash2(float3(i, 7)).x, hash2(float3(i + float2(1, 0), 7)).x, f.x),
                            lerp(hash2(float3(i + float2(0, 1), 7)).x, hash2(float3(i + 1, 7)).x, f.x), f.y);
            }

            float Schlick(float c) { return WATER_F0 + (1 - WATER_F0) * pow(1 - c, 5); }

            // Flat water at a texel (texel: its centre in tiles, top-down; cell: its index), on a face of normal n.
            half4 Water(float2 texel, float2 cell, float3 texelWS, float3 n, float lod)
            {
                // flow.py's map at the texel: the current (m/s along Blender x, y), stored as dir * sqrt(|v| / top
                // speed), the distance to the nearest shore (negative on land) and to the nearest waterfall's lip.
                float4 m = SAMPLE_TEXTURE2D_LOD(_FlowMap, sampler_linear_clamp, (texel * TILE - _FlowRect.xy) * _FlowRect.z, 0);
                float2 e = m.rg * 2 - 1, flow = e * length(e) * _FlowRect.w;
                float shore = m.b * (_ShoreRange.x + _ShoreRange.y) - _ShoreRange.x;

                float t = _Time.y / _FlowPeriod + ValueNoise(texel * 0.5);
                float2 v = flow * (_FlowPeriod / TILE);                                  // tiles per cycle
                float p0 = frac(t), p1 = frac(t + 0.5);
                bool first = 1 - abs(1 - 2 * p0) > LOAD_TEXTURE2D(_BlueNoise, int2(cell) & 127).r;
                float2 uv = first ? texel - v * (p0 - 0.5) + floor(t) * float2(0.31, 0.23)
                                  : texel - v * (p1 - 0.5) + floor(t + 0.5) * float2(0.31, 0.23) + 0.5;

                // Ripples: slopes along Blender x, y, which are Unity -x, -z (uv = -xz / TILE), so n = (sx, 1, sy).
                float3 ripple = LOAD_TEXTURE2D(_RippleMap, int2(floor(uv * TEXELS)) & (RIPPLE_PX - 1)).rgb;
                float k = exp2(-lod);
                float2 slope = (ripple.rg * 2 - 1) * _Ripple * k;
                float3 N = normalize(n + float3(slope.x, 0, slope.y));

                float foam = max(max(1 - shore / _FoamWidth, 0.5 * (length(flow) - _FastFoam) / _FastFoam), 1 - m.a * _ShoreRange.z / _LipFoam);
                bool foamy = ripple.b >= 1 - saturate(foam);
                half3 body = foamy ? half3(1, 1, 1) : lerp(_ShallowColor.rgb, _DeepColor.rgb, smoothstep(0, 1, saturate(shore / _DeepDistance)));

            #if DOPHLIN_UNLIT
                return half4(body * UnlitLight(), 1);
            #else
                half3 diffuse = body * TexelLighting(texelWS, n);
                if (foamy) return half4(diffuse, 1);

                float3 V = normalize(GetCameraPositionWS() - texelWS);
                float F = Schlick(saturate(dot(N, V)));
                float3 R = reflect(-V, N);
                R.y = abs(R.y);                                                         // ripples never reflect the ground below
                float3 sky = SkyActive() ? SkyRadiance(R) : GlossyEnvironmentReflection(half3(R), 0, 1);

                // The sun's highlight: URP's GGX (Zioma, "Optimizing PBR for Mobile", SIGGRAPH 2015), with the slope variance
                // the far ripples lost added to its roughness, in the sun shadows.
                Light sun = GetMainLight(TransformWorldToShadowCoord(texelWS), texelWS, half4(1, 1, 1, 1));
                float3 L = sun.direction, H = normalize(L + V);
                float NoL = saturate(dot(N, L)), NoH = saturate(dot(N, H)), LoH = saturate(dot(L, H));
                float a2 = _Roughness * _Roughness + _Ripple * _Ripple * (1 - k * k), a = sqrt(a2);
                float d = NoH * NoH * (a2 - 1) + 1.0001;
                float spec = a2 / (d * d * max(0.1, LoH * LoH) * (4 * a + 2)) * Schlick(LoH) * NoL;
                float shadow = sun.shadowAttenuation * sun.distanceAttenuation;
                if (spec > 0) shadow *= DophlinSurfaceShadow(texelWS, n);

                return half4(diffuse * (1 - F) + sky * F + SkyDimSun(sun.color) * spec * shadow, 1);
            #endif
            }

            half4 frag(Varyings i) : SV_Target
            {
                float2 cell = floor(i.uv * TEXELS), texel = (cell + 0.5) / TEXELS;     // this texel's centre, in tiles
                float3 n = normalize(i.normalWS);
                bool flat = abs(n.y) >= max(abs(n.x), abs(n.z));                         // as Blender's box projection
                float2 dx = ddx(i.uv) * TEXELS, dy = ddy(i.uv) * TEXELS;
                float lod = clamp(0.5 * log2(max(max(dot(dx, dx), dot(dy, dy)), 1e-6)), 0, 4);
                float3 texelWS = SnapToTexel(i.positionWS, i.uv, TEXELS);

                if (!flat)      // lake walls: a placeholder
                {
                #if DOPHLIN_UNLIT
                    return half4(_ShallowColor.rgb * UnlitLight(), 1);
                #else
                    return half4(_ShallowColor.rgb * TexelLighting(texelWS, n), 1);
                #endif
                }
                return Water(texel, cell, texelWS, half3(0, 1, 0), lod);
            }
            ENDHLSL
        }
        Pass
        {
            Name "DepthOnly"
            Tags { "LightMode" = "DepthOnly" }
            ColorMask R
            HLSLPROGRAM
            #pragma vertex DepthOnlyVert
            #pragma fragment DepthOnlyFrag
            #include "DepthPasses.hlsl"
            ENDHLSL
        }
        Pass
        {
            Name "DepthNormals"
            Tags { "LightMode" = "DepthNormals" }
            HLSLPROGRAM
            #pragma vertex DepthNormalsVert
            #pragma fragment DepthNormalsFrag
            #include "DepthPasses.hlsl"
            ENDHLSL
        }
    }
}
