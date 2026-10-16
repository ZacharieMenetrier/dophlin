// Water: lakes, rivers and falls (Blender's WaterMat). Opaque.
// Flat water is a rippled mirror: the sky (PhysicalSky) reflected by Schlick's Fresnel over a body lit like the
// ground, light in the shallows and dark away from the shores, with the sun's highlight and foam:
//  - ripples: flow.py's tiling slope map, moved along flow.py's current by two-phase flow (Vlachos, "Water Flow in
//    Portal 2", SIGGRAPH 2010), each texel picking one phase by blue noise instead of crossfading, so it stays crisp;
//    the phases are offset by a smooth noise so the resets don't pulse together. Where texels shrink below a pixel
//    the ripples flatten and their slope goes into the highlight's roughness instead (as Toksvig, 2005), so far
//    water turns to a broad glint rather than noise.
//  - foam: near the shores, below the falls (flow.py's distances to them) and in fast water, on the ripples'
//    crests first; coloured by the atlas' water tile, moved the same way.
// Walls and waterfalls keep the atlas' water row (a 32 px tile per 4 m square, a variant and rotation per tile; walls
// only mirror); waterfalls scroll down in time of flight from their lip: falling with air drag, the pattern speeds
// up and stretches into streaks as it drops, up to a terminal speed.
// Everything is computed at the texel's centre, so the reflection, highlight and foam step through the texels.
// Per-face data from Blender's export (dophlin_unity_export.py): vertex colour r = wall, uv1.y = lip height.
Shader "Dophlin/Water"
{
    Properties
    {
        [NoScaleOffset] _BaseMap ("Atlas", 2D) = "white" {}
        [NoScaleOffset] _FlowMap ("Flow map (flow.py)", 2D) = "grey" {}
        [NoScaleOffset] _RippleMap ("Ripples (flow.py)", 2D) = "grey" {}
        [NoScaleOffset] _BlueNoise ("Blue noise", 2D) = "grey" {}
        _FlowRect ("Flow map square: x, y, 1 / size, top speed", Vector) = (0, 0, 1, 1)
        _ShoreRange ("Flow map distances: shore outside, inside, fall foot (m)", Vector) = (8, 56, 32, 0)
        _FlowPeriod ("Flow cycle (s)", Float) = 2
        _FallStart ("Waterfall speed at the lip (m/s)", Float) = 1.5
        _FallTerminal ("Waterfall terminal speed (m/s)", Float) = 12
        _ShallowColor ("Shallow water", Color) = (0.13, 0.45, 0.42, 1)
        _DeepColor ("Deep water", Color) = (0.03, 0.12, 0.15, 1)
        _DeepDistance ("Deep this far from the shore (m)", Float) = 20
        _Ripple ("Ripple slope", Range(0, 1)) = 0.2
        _Roughness ("Sun highlight roughness", Range(0.01, 1)) = 0.06
        _FoamWidth ("Shore foam width (m)", Float) = 2
        _FootFoam ("Foam below falls (m)", Float) = 14
        _FastFoam ("Foam from this speed (m/s)", Float) = 1.5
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
            TEXTURE2D(_FlowMap); SAMPLER(sampler_linear_clamp);
            TEXTURE2D(_RippleMap);
            TEXTURE2D(_BlueNoise);
            CBUFFER_START(UnityPerMaterial)
                float4 _FlowRect, _ShoreRange;
                half4 _ShallowColor, _DeepColor;
                float _FlowPeriod, _FallStart, _FallTerminal, _Band, _ZLow, _ZHigh, _LowDark;
                float _DeepDistance, _Ripple, _Roughness, _FoamWidth, _FootFoam, _FastFoam;
            CBUFFER_END

            #define COLS 4.0
            #define ROWS 7.0
            #define WATER 3.0     // the atlas row (from the top)
            #define TEXELS 32.0   // texels per atlas tile, i.e. per unit of uv
            #define TILE 4.0      // meters per unit of uv (Blender's box projection: x, y on flat faces, z up walls)
            #define GRAVITY 9.81
            #define RIPPLE_PX 128   // flow.py's ripple map: texels a side, at the atlas' texel size
            #define WATER_F0 0.02

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; float2 uv1 : TEXCOORD1; float4 flags : COLOR; };
            struct Varyings
            {
                float4 positionCS : SV_POSITION;
                float2 uv : TEXCOORD0;
                float3 positionWS : TEXCOORD1;
                nointerpolation float wall : TEXCOORD2;
                float3 normalWS : TEXCOORD3;
                nointerpolation float lip : TEXCOORD4;
            };

            Varyings vert(Attributes i)
            {
                Varyings o;
                o.positionWS = TransformObjectToWorld(i.positionOS.xyz);
                o.positionCS = TransformWorldToHClip(o.positionWS);
                o.uv = i.uv;
                o.wall = i.flags.r;
                o.normalWS = TransformObjectToWorldNormal(i.normalOS);
                o.lip = i.uv1.y;
                return o;
            }

            float2 hash2(float3 p)      // as Dophlin/Atlas: a variant + a rotation per tile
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

            // The atlas' water tile at uv: tile variant and rotation hashed from the tile (and the wall stratum s).
            half4 Atlas(float2 uv, bool wall, float s, float lod)
            {
                float2 t = floor(uv), f = uv - t;
                float2 n = hash2(float3(t, wall ? 1 + (s - 2 * floor(s / 2)) : 0));
                float variant = floor(n.x * COLS), rot = floor(n.y * 4);
                float2 g = 1 - f, r;
                if (wall) r = float2(fmod(rot, 2) >= 1 ? g.x : f.x, f.y);
                else if (rot < 1) r = f;
                else if (rot < 2) r = float2(g.y, f.x);
                else if (rot < 3) r = g;
                else r = float2(f.y, g.x);
                float2 atlas = float2((variant + r.x * 0.999) / COLS, (ROWS - 1 - WATER + r.y * 0.999) / ROWS);
                return SAMPLE_TEXTURE2D_LOD(_BaseMap, sampler_point_clamp, atlas, lod);
            }

            // Seconds to fall d meters from the lip, leaving it at _FallStart, with quadratic drag (terminal
            // speed _FallTerminal): t = vt/g (acosh(cosh(a) e^(g d / vt^2)) - a), a = atanh(v0 / vt); acosh(e^y)
            // written so that it doesn't overflow on the rim's 2 km drop.
            float FallTime(float d)
            {
                float vt = _FallTerminal, r = min(_FallStart / vt, 0.99), a = 0.5 * log((1 + r) / (1 - r));
                float y = log(cosh(a)) + GRAVITY * d / (vt * vt);
                return vt / GRAVITY * (y + log(1 + sqrt(max(1 - exp(-2 * y), 0))) - a);
            }

            float Schlick(float c) { return WATER_F0 + (1 - WATER_F0) * pow(1 - c, 5); }

            half4 frag(Varyings i) : SV_Target
            {
                float2 cell = floor(i.uv * TEXELS), texel = (cell + 0.5) / TEXELS;     // this texel's centre, in tiles
                float3 n = normalize(i.normalWS);
                bool flat = abs(n.y) >= max(abs(n.x), abs(n.z));                         // as Blender's box projection
                bool wall = i.wall > 0.5;
                bool fall = !flat && i.lip > -1e3;
                float s = fall ? 0 : floor(i.positionWS.y / _Band);    // hashed with the wall stratum, as Dophlin/Atlas (not on falls: their tiles move)
                float2 dx = ddx(i.uv) * TEXELS, dy = ddy(i.uv) * TEXELS;
                float lod = clamp(0.5 * log2(max(max(dot(dx, dx), dot(dy, dy)), 1e-6)), 0, 4);
                float tint = lerp(_LowDark, 1, saturate((i.positionWS.y - _ZLow) / max(_ZHigh - _ZLow, 1e-3)));
                float3 texelWS = SnapToTexel(i.positionWS, i.uv, TEXELS);

                if (!flat)      // walls and falls
                {
                    float2 uv = texel;
                    if (fall) uv.y = (_Time.y - FallTime(max(i.lip - texel.y * TILE, 0))) * _FallStart / TILE;
                    half3 c = Atlas(uv, wall, s, lod).rgb;
                #if DOPHLIN_UNLIT
                    return half4(c * UnlitLight(), 1);
                #else
                    return half4(c * tint * TexelLighting(texelWS, n), 1);
                #endif
                }

                // flow.py's map at the texel: the current (m/s along Blender x, y), stored as dir * sqrt(|v| / top
                // speed), and the distances to the nearest shore (negative on land) and fall's foot.
                float4 m = SAMPLE_TEXTURE2D_LOD(_FlowMap, sampler_linear_clamp, (texel * TILE - _FlowRect.xy) * _FlowRect.z, 0);
                float2 e = m.rg * 2 - 1, flow = e * length(e) * _FlowRect.w;
                float shore = m.b * (_ShoreRange.x + _ShoreRange.y) - _ShoreRange.x, foot = m.a * _ShoreRange.z;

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
                float3 N = normalize(float3(slope.x, 1, slope.y));

                float foam = max(max(1 - shore / _FoamWidth, 1 - foot / _FootFoam), 0.5 * (length(flow) - _FastFoam) / _FastFoam);
                bool foamy = ripple.b > 1 - saturate(foam);
                half3 body = foamy ? Atlas(uv, false, 0, lod).rgb : lerp(_ShallowColor.rgb, _DeepColor.rgb, smoothstep(0, 1, saturate(shore / _DeepDistance)));

            #if DOPHLIN_UNLIT
                return half4(body * UnlitLight(), 1);
            #else
                half3 up = half3(0, 1, 0);
                half3 diffuse = body * tint * TexelLighting(texelWS, up);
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
                if (spec > 0) shadow *= DophlinSurfaceShadow(texelWS, up);

                return half4(diffuse * (1 - F) + sky * F + SkyDimSun(sun.color) * spec * shadow, 1);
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
