// Waterfalls: the rectangular slabs of mesa_generator.py's "Waterfalls" object, apart from the rest of the water.
// For now a flat colour lit like the ground (TexelLighting.hlsl): sun, shadows and sky ambient,
// per 32 px texel of a 4 m tile. The tile grid is Blender's box projection rebuilt from the world position, on the
// same lattice as the terrain. Fog is HeightFogFeature's, from the depth passes below.
// The sun's highlight has a fixed strength, no Fresnel: a slab's side faces, seen edge-on, would otherwise light up
// although they stand against the cliff. Its normal is tilted per texel by the water's ripple map (flow.py), stretched
// into vertical streaks and falling: on the walls, each texel reads the ripple row of the water that went over the lip
// (the face attribute "lip", carried in UV1.x) a free-fall time ago, so the streaks speed up and lengthen downward.
// Lighter dashes ride the same fall in the albedo, so the motion shows out of the sun too. The colour turns from
// _BaseColor where the fall lands (the face attribute "base", UV1.y) to _Color over _BaseFade meters up. The top is
// pure foam, lit without a highlight like Dophlin/Water's foam, to hide its seam with the river's foam; the foam goes on
// over the lip, solid for _LipSolid meters, then as the same falling dashes thinning to none _LipFoam meters further down.
Shader "Dophlin/Waterfall"
{
    Properties
    {
        _Color ("Colour", Color) = (1, 1, 1, 1)
        _BaseColor ("Colour at the base", Color) = (1, 1, 1, 1)
        _BaseFade ("Base colour fade height (m)", Float) = 4
        _Specular ("Sun highlight strength", Range(0, 1)) = 0.5
        _Roughness ("Sun highlight roughness", Range(0.01, 1)) = 0.3
        [NoScaleOffset] _RippleMap ("Ripples (flow.py)", 2D) = "grey" {}
        _Ripple ("Ripple slope", Range(0, 1)) = 0.2
        _Stretch ("Streak stretch at the lip", Float) = 4
        _LipSpeed ("Speed over the lip (m/s)", Float) = 2
        _Gravity ("Gravity (m/s²)", Float) = 9.81
        _StreakColor ("Streak colour", Color) = (1, 1, 1, 1)
        _StreakSpacing ("Streak spacing (m)", Float) = 3
        _StreakDuty ("Streak length (fraction of spacing)", Range(0, 1)) = 0.3
        _LipSolid ("Solid foam down from the lip (m)", Float) = 0.5
        _LipFoam ("Then foam dashes for (m)", Float) = 1.5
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

            TEXTURE2D(_RippleMap);
            CBUFFER_START(UnityPerMaterial)
                half4 _Color, _BaseColor, _StreakColor;
                float _BaseFade, _StreakSpacing, _StreakDuty, _LipSolid, _LipFoam;
                float _Specular, _Roughness, _Ripple, _Stretch, _LipSpeed, _Gravity;
            CBUFFER_END

            #define TEXELS 32.0     // texels per tile
            #define TILE 4.0        // meters per tile
            #define RIPPLE_PX 128   // flow.py's ripple map: texels a side

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 fall : TEXCOORD1; };
            struct Varyings { float4 positionCS : SV_POSITION; float3 positionWS : TEXCOORD0; float3 normalWS : TEXCOORD1; float2 fall : TEXCOORD2; };   // fall: lip, base heights

            Varyings vert(Attributes i)
            {
                Varyings o;
                o.positionWS = TransformObjectToWorld(i.positionOS.xyz);
                o.positionCS = TransformWorldToHClip(o.positionWS);
                o.normalWS = TransformObjectToWorldNormal(i.normalOS);
                o.fall = i.fall;
                return o;
            }

            half4 frag(Varyings i) : SV_Target
            {
            #if DOPHLIN_UNLIT
                return half4(_Color.rgb * UnlitLight(), 1);
            #else
                half3 n = normalize(i.normalWS);
                float3 a = abs(n);
                float3 p = i.positionWS / TILE;
                // Box projection, as texture_apply.py: the face's tile uv and the world axes it runs along.
                bool top = a.y >= max(a.x, a.z), side = a.x >= a.z;
                float2 uv = top ? p.xz : side ? p.zy : p.xy;
                float3 T = side && !top ? float3(0, 0, 1) : float3(1, 0, 0), B = top ? float3(0, 0, 1) : float3(0, 1, 0);
                float3 texelWS = SnapToTexel(i.positionWS, uv, TEXELS);

                // The water's ripple slopes, one per texel, tilt the highlight's normal along the face's axes. On the walls
                // the rows fall: h below the lip the water falls at v, having left the lip (v - v0) / g ago; the row is where
                // that water was on the lip's conveyor (moving at v0), in streak-stretched texels. Stretched by k, the
                // ripples' vertical slope flattens by k too.
                float2 cell = floor(uv * TEXELS), stretch = 1;
                half3 albedo = _Color.rgb;
                bool foam = top;
                if (!top && i.fall.x > -1e3)
                {
                    albedo = lerp(_BaseColor.rgb, _Color.rgb, saturate((texelWS.y - i.fall.y) / _BaseFade));
                    float v0 = _LipSpeed, v = sqrt(v0 * v0 + 2 * _Gravity * max(i.fall.x - texelWS.y, 0));
                    float s = v0 * (_Time.y - (v - v0) / _Gravity);     // meters along the lip's conveyor
                    cell.y = floor(s * TEXELS / (TILE * _Stretch));
                    stretch.y = _Stretch * v / v0;
                    // Cartoon streaks: lighter dashes falling down each texel column, out of phase per column, in the
                    // albedo so they show in the shade too. They ride the same conveyor, so they stretch as they fall.
                    float phase = frac(sin(cell.x * 12.9898 + floor(uv.x) * 78.233) * 43758.5453);
                    float dash = frac(s / _StreakSpacing + phase);
                    if (dash < _StreakDuty) albedo = _StreakColor.rgb;
                    if (dash < 1 - (i.fall.x - texelWS.y - _LipSolid) / _LipFoam) foam = true;
                }
                if (foam) albedo = 1;
                half3 diffuse = albedo * TexelLighting(texelWS, n);
                if (foam) return half4(diffuse, 1);
                float2 slope = (LOAD_TEXTURE2D(_RippleMap, int2(cell) & (RIPPLE_PX - 1)).rg * 2 - 1) * _Ripple / stretch;
                float3 N = normalize(n + T * slope.x + B * slope.y);

                // The sun's highlight: URP's GGX as on Dophlin/Water, in the sun shadows, with a constant F instead of Schlick's.
                Light sun = GetMainLight(TransformWorldToShadowCoord(texelWS), texelWS, half4(1, 1, 1, 1));
                float3 L = sun.direction, V = normalize(GetCameraPositionWS() - texelWS), H = normalize(L + V);
                float NoL = saturate(dot(N, L)), NoH = saturate(dot(N, H)), LoH = saturate(dot(L, H));
                float a2 = _Roughness * _Roughness, d = NoH * NoH * (a2 - 1) + 1.0001;
                float spec = a2 / (d * d * max(0.1, LoH * LoH) * (4 * _Roughness + 2)) * _Specular * NoL;
                float shadow = sun.shadowAttenuation * sun.distanceAttenuation;
                if (spec > 0) shadow *= DophlinSurfaceShadow(texelWS, n);
                return half4(diffuse + SkyDimSun(sun.color) * spec * shadow, 1);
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
