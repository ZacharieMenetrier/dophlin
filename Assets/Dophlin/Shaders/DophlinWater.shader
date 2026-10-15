// Opaque water, lit per texel like the land (WaterTexel.hlsl: 0.125 m texels on world xz for lakes, on the fall's
// (u, s) for falls and their approach strips): ripples, shadows, Fresnel and the sun are evaluated at the texel centre, and the sun's
// highlight is stepped into glints. Two copies of a normal map scrolling against each other give the ripples, shaded with a Fresnel
// mix of the physical sky's reflection over the water body colour plus a GGX highlight for the sun (casts no shadow,
// receives the same shadows as the land). Body colour keeps the land's height tint. It runs after the full-screen fog pass, so it
// applies the height fog and the sky's aerial perspective itself.
Shader "Dophlin/Water"
{
    Properties
    {
        _BaseColor ("Body colour (alpha unused: the water is opaque)", Color) = (0.15, 0.35, 0.7, 0.6)
        _ZLow ("Ground height", Float) = 0
        _ZHigh ("Highest top", Float) = 42.92
        _LowDark ("Brightness at the ground", Range(0, 1)) = 0.6
        [NoScaleOffset] _NormalMap ("Normal map", 2D) = "bump" {}
        _TileSize ("Normal map size (m)", Float) = 12
        _ScrollA ("Layer A velocity (m/s, xz)", Vector) = (0.35, 0.15, 0, 0)
        _ScrollB ("Layer B velocity (m/s, xz)", Vector) = (-0.25, -0.2, 0, 0)
        _TileRatioB ("Layer B size / layer A size", Range(0.3, 2)) = 0.7
        _NormalStrength ("Normal strength", Range(0, 2)) = 0.6
        _SpecNormalStrength ("Sun highlight: normal strength (the highlight only)", Range(0, 6)) = 2.5
        [NoScaleOffset] _FallNormalMap ("Waterfall: normal map", 2D) = "bump" {}
        _FallTileSize ("Waterfall: texture size (m)", Float) = 6
        _FallSpeed ("Waterfall: streak speed at the lip (m/s; stretches with the water's speed)", Float) = 2
        _FallWidth ("Waterfall: texture size across the fall / along it", Range(0.1, 1)) = 0.35
        _FallStrength ("Waterfall: normal strength", Range(0, 3)) = 1.5
        _LipFoam ("Waterfall: solid foam texels past the lip", Float) = 3
        _FoamColor ("Foam albedo", Color) = (0.92, 0.95, 0.97, 1)
        _FoamRate ("Foam: broken texels re-roll per second", Float) = 2
        _ShoreSolid ("Shore: solid foam texels", Float) = 2
        _ShoreBroken ("Shore: broken foam texels beyond", Float) = 2.5
        _PoolSolid ("Plunge pool: solid foam texels round the fall's foot", Float) = 1
        _PoolBroken ("Plunge pool: broken foam texels beyond", Float) = 5
        _PoolRipple ("Plunge pool: standing ripples, wavelength (m)", Float) = 0.75
        _PoolRippleStrength ("Plunge pool: standing ripples, strength", Range(0, 3)) = 1.2
        _PoolReach ("Plunge pool: ripples fade out over (m)", Float) = 4
        _Approach ("Approach: the water speeds up over this many meters before a lip", Float) = 8
        _ApproachSpeed ("Approach: speed far from the lip (m/s)", Float) = 0.5
        _RiverSpeed ("River: ripple speed along the flow (m/s)", Float) = 0.8
        _RiverStretch ("River: ripples stretched along the flow", Range(1, 4)) = 2
        [NoScaleOffset] _DistanceMap ("Distance map (R shore, G lip; set per tile by the import)", 2D) = "black" {}
        _DistanceArea ("Distance map: tile size (m)", Float) = 700
        _DistanceMin ("Distance map: distance at 0 (m)", Float) = -2
        _DistanceRange ("Distance map: distance range (m)", Float) = 32
        _Roughness ("Roughness", Range(0.02, 0.6)) = 0.08
        _F0 ("Reflectance at normal incidence", Range(0.01, 0.1)) = 0.02
        _SunSpecular ("Sun highlight strength", Range(0, 2)) = 1
        _GlintAt ("Glint: highlight where sparkles start", Float) = 0.05
        _CoreAt ("Glint: highlight where every texel sparkles", Float) = 3
        _GlintLevel ("Glint: brightness", Float) = 0.6
        _CoreLevel ("Glint core: brightness", Float) = 2
        _FacetRate ("Glint: re-rolls per second", Float) = 3
    }
    SubShader
    {
        Tags { "RenderType" = "Opaque" "RenderPipeline" = "UniversalPipeline" "Queue" = "Transparent" }
        Pass
        {
            Name "Unlit"
            Blend Off
            ZWrite On
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile _ _MAIN_LIGHT_SHADOWS _MAIN_LIGHT_SHADOWS_CASCADE _MAIN_LIGHT_SHADOWS_SCREEN
            #pragma multi_compile_fragment _ _SHADOWS_SOFT
            #pragma multi_compile_fragment _ DOPHLIN_UNLIT
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl"
            #include "HeightFog.hlsl"
            #include "TexelLighting.hlsl"
            #include "WaterTexel.hlsl"

            TEXTURE2D(_NormalMap);
            SAMPLER(sampler_NormalMap);
            TEXTURE2D(_FallNormalMap);
            SAMPLER(sampler_FallNormalMap);
            TEXTURE2D(_DistanceMap);
            SAMPLER(sampler_DistanceMap);

            CBUFFER_START(UnityPerMaterial)
                half4 _BaseColor, _FoamColor;
                float4 _ScrollA, _ScrollB;
                float _ZLow, _ZHigh, _LowDark;
                float _FallTileSize, _FallSpeed, _FallWidth, _FallStrength, _LipFoam;
                float _TileSize, _TileRatioB, _NormalStrength, _SpecNormalStrength, _Roughness, _F0, _SunSpecular;
                float _GlintAt, _CoreAt, _GlintLevel, _CoreLevel, _FacetRate;
                float _FoamRate, _ShoreSolid, _ShoreBroken, _PoolSolid, _PoolBroken, _PoolRipple, _PoolRippleStrength, _PoolReach;
                float _Approach, _ApproachSpeed, _RiverSpeed, _RiverStretch, _DistanceArea, _DistanceMin, _DistanceRange;
                float4 _DistanceMap_TexelSize;
            CBUFFER_END

            // Waterfalls and their approach strips (mesa_generator.py): uv = "Fall" (u meters across, s signed meters along
            // the water's way, 0 at the lip), fall = "FallTime" (τ seconds from the lip, negative upstream; 1 on fall
            // geometry, 0 on lakes and rivers).
            // Plunge pools: uv = (meters along the fall's foot, meters out from its front), fall = (the fall's width, 2).
            // flow = "Flow": the river's direction (unit, Blender xy), 0 on lakes.
            struct Attributes { float4 positionOS : POSITION; float2 uv : TEXCOORD0; float2 fall : TEXCOORD1; float2 flow : TEXCOORD2; };
            struct Varyings { float4 positionCS : SV_POSITION; float3 positionWS : TEXCOORD0; float2 uv : TEXCOORD1;
                              float2 fall : TEXCOORD2; float3 flow : TEXCOORD3; };

            Varyings vert(Attributes v)
            {
                Varyings o;
                o.positionWS = TransformObjectToWorld(v.positionOS.xyz);
                o.uv = v.uv;
                o.fall = v.fall;
                // Blender (x, y, z) is Unity object space (-x, z, -y).
                o.flow = float3(TransformObjectToWorldDir(float3(-v.flow.x, 0, -v.flow.y), false).xz, dot(v.flow, v.flow));
                o.positionCS = TransformWorldToHClip(o.positionWS);
                return o;
            }

            // The tile's distance map at a world position: (shore, lip) in meters, bilinear; and the largest lip distance
            // of the 4 texels around it, so a texel next to another water body (across a fall's mouth or foot) is
            // not taken for the approach to a lip.
            float2 DistanceUV(float3 positionWS)
            {
                float3 os = TransformWorldToObject(positionWS);
                return (float2(-os.x, -os.z) + _DistanceArea * 0.5) / _DistanceArea;
            }
            float2 Distances(float2 uv)
            {
                return SAMPLE_TEXTURE2D_LOD(_DistanceMap, sampler_DistanceMap, uv, 0).rg * _DistanceRange + _DistanceMin;
            }
            float LipReach(float2 uv)
            {
                float4 g = GATHER_GREEN_TEXTURE2D(_DistanceMap, sampler_DistanceMap, uv);
                return max(max(g.x, g.y), max(g.z, g.w)) * _DistanceRange + _DistanceMin;
            }

            // An attribute that is affine on the face (like uv), moved from the fragment to another point offset by dxz
            // (world xz): its gradient in xz from the screen derivatives. Returns the gradient (columns: d/dx, d/dz).
            float2x2 GradientXZ(float2 dv1, float2 dv2, float2 dxz1, float2 dxz2)
            {
                float det = dxz1.x * dxz2.y - dxz2.x * dxz1.y;
                if (abs(det) < 1e-12) return (float2x2)0;
                // [dv1 dv2] = G [dxz1 dxz2]  ->  G = [dv1 dv2] [dxz1 dxz2]^-1
                float2x2 inv = float2x2(dxz2.y, -dxz2.x, -dxz1.y, dxz1.x) / det;
                return mul(float2x2(dv1.x, dv2.x, dv1.y, dv2.y), inv);
            }

            // τ (s) on the approach, s <= 0 m from the lip: speed growing linearly from _ApproachSpeed to _FallSpeed at the
            // lip (as mesa_generator.py approach_tau).
            float ApproachTau(float s)
            {
                float a = _FallSpeed, b = (_FallSpeed - _ApproachSpeed) / max(_Approach, 1e-3);
                s = max(s, -_Approach);
                return b > 1e-5 ? -log(a / (a + b * s)) / b : s / a;
            }

            // One layer of the normal map in tangent space (x, y along world x, z), drifting at `velocity` m/s, read
            // at the texel centre xz; the mip follows the unsnapped footprint dxz/dx, dxz/dy.
            float3 SampleLayer(float2 xz, float2 dx, float2 dy, float2 velocity, float tileSize)
            {
                float2 uv = (xz + velocity * _Time.y) / tileSize;
                return UnpackNormal(SAMPLE_TEXTURE2D_GRAD(_NormalMap, sampler_NormalMap, uv, dx / tileSize, dy / tileSize));
            }

            // Trowbridge-Reitz (GGX) distribution, Smith-GGX visibility (height-correlated) and Schlick Fresnel.
            float GGX(float nh, float a2) { float d = nh * nh * (a2 - 1) + 1; return a2 / (PI * d * d); }
            float SmithVis(float nl, float nv, float a2)
            {
                float gv = nl * sqrt(nv * nv * (1 - a2) + a2), gl = nv * sqrt(nl * nl * (1 - a2) + a2);
                return 0.5 / max(gv + gl, 1e-5);
            }
            float Fresnel(float f0, float c) { float m = 1 - c; float m2 = m * m; return f0 + (1 - f0) * m2 * m2 * m; }

            // Smooth sun highlight (radiance / sun radiance, before shadow) seen at p with the highlight normal Ns.
            float SunHighlight(float3 p, float3 Ns, float3 L, float a2)
            {
                float3 V = normalize(_WorldSpaceCameraPos - p);
                float3 H = normalize(L + V);
                float nls = saturate(dot(Ns, L)), nvs = max(dot(Ns, V), 1e-3);
                return GGX(saturate(dot(Ns, H)), a2) * SmithVis(nls, nvs, a2) * Fresnel(_F0, saturate(dot(V, H))) * nls;
            }

            // Stepped glint of one grid cell `size` m wide (grid in `meters`): highlight evaluated at the cell centre,
            // one random roll per cell, re-rolled a few times per second at the cell's own phase.
            float CellGlint(float3 positionWS, float2 meters, float size, float level, float3 Ns, float3 L, float a2)
            {
                float2 cell = floor(meters / size);
                float3 centre = SnapToTexel(positionWS, meters / size, 1);
                float roll = floor(_Time.y * _FacetRate + WaterHash(float3(cell, level + 3)));
                float g = SunHighlight(centre, Ns, L, a2) * _SunSpecular;
                return StepGlint(g, WaterHash(float3(cell, roll + 31 * level)), _GlintAt, _CoreAt, _GlintLevel, _CoreLevel);
            }

            half4 frag(Varyings i) : SV_Target
            {
                // Falls: the faces flagged by the mesh (constant per face), so the texel grid is chosen per face: the
                // fall's (u, s) on falls and approach strips, world xz elsewhere.
                float3 dp1 = ddx(i.positionWS), dp2 = ddy(i.positionWS);
                float3 Ng = normalize(cross(dp1, dp2));
                Ng = dot(Ng, _WorldSpaceCameraPos - i.positionWS) < 0 ? -Ng : Ng;
                bool fallGrid = i.fall.y > 0.5;
                bool pool = i.fall.y > 1.5;
                fallGrid = fallGrid && !pool;
                float2 duv1 = ddx(i.uv), duv2 = ddy(i.uv), dtau = float2(ddx(i.fall.x), ddy(i.fall.x));
                float2 meters = fallGrid ? i.uv : i.positionWS.xz;
                float2 tuv = WaterTexelUV(meters);
                float fade = TexelFade(tuv);    // 0 once a texel is under a pixel: ripples flatten
                float3 texelWS = fallGrid ? SnapToTexel(i.positionWS, tuv, WATER_TEXELS)
                                          : float3(SnapMeters(i.positionWS.xz), i.positionWS.y).xzy;

                float3 toCam = _WorldSpaceCameraPos - texelWS;
                float dist = length(toCam);
                float3 V = toCam / max(dist, 1e-4);

                // The two layers run against each other at the texel centre; whiteout blend of their normals.
                // Rivers: both run downstream in the river's own frame, stretched along the flow.
                float2 xz = texelWS.xz, dxz = ddx(i.positionWS.xz), dyz = ddy(i.positionWS.xz);
                float2 rawSlope;
                bool river = !fallGrid && i.flow.z > 0.25;
                if (river)
                {
                    float2 along = normalize(i.flow.xy), across = float2(-along.y, along.x);
                    float2x2 toRiver = float2x2(along / _RiverStretch, across);
                    float2 q = mul(toRiver, xz), dq1 = mul(toRiver, dxz), dq2 = mul(toRiver, dyz);
                    float3 a = SampleLayer(q, dq1, dq2, float2(_RiverSpeed / _RiverStretch, 0.05), _TileSize);
                    float3 b = SampleLayer(q, dq1, dq2, float2(0.7 * _RiverSpeed / _RiverStretch, -0.08), _TileSize * _TileRatioB);
                    float2 r = a.xy + b.xy;
                    rawSlope = (along * r.x + across * r.y) * fade;
                }
                else
                {
                    float3 a = SampleLayer(xz, dxz, dyz, _ScrollA.xy, _TileSize);
                    float3 b = SampleLayer(xz, dxz, dyz, _ScrollB.xy, _TileSize * _TileRatioB);
                    rawSlope = (a.xy + b.xy) * fade;
                }

                // Lakes, rivers and approach strips (not the fall itself): the tile's distance map at the texel centre
                // (shore, lip).
                bool sheet = fallGrid && i.uv.y > 0;
                float2 duv = DistanceUV(texelWS);
                float2 edge = sheet ? _DistanceRange : Distances(duv);
                int2 cell = (int2)floor(meters * WATER_TEXELS / WATER_TILE);
                float texel = WATER_TILE / WATER_TEXELS;

                // Plunge pool: the distance to the fall's footprint (its foot, from the wall out to its front) at the
                // texel centre; standing rings round it, fading out over _PoolReach.
                float poolDist = 1e4;
                if (pool)
                {
                    float2x2 J = GradientXZ(duv1, duv2, dxz, dyz);    // d(uv)/d(xz)
                    float2 p = i.uv + mul(J, xz - i.positionWS.xz);
                    float2 out2 = float2(max(max(-p.x, p.x - i.fall.x), 0), max(p.y, 0));
                    poolDist = length(out2);
                    float2 dirUV = poolDist > 1e-4 ? out2 * float2(p.x < 0 ? -1 : 1, 1) / poolDist : float2(0, 1);
                    float2 dirWS = mul(dirUV, J);                     // the gradient of the distance in xz
                    float ring = cos(TWO_PI * poolDist / _PoolRipple - 0.5 * sin(_Time.y * 1.3));
                    rawSlope += dirWS * (-ring * _PoolRippleStrength * saturate(1 - poolDist / _PoolReach)) * fade;
                }
                float3 N = normalize(float3(rawSlope.x * _NormalStrength, 1, rawSlope.y * _NormalStrength));
                // The approach to a lip, beside the fall's strip: the strip's streaks, running towards the lip and speeding
                // up (the same τ), fading in over _Approach as on the strip.
                float lipW = 0;
                float3 Napp = 0;
                if (!fallGrid && !pool && edge.y < _Approach && LipReach(duv) < _Approach + 1)
                {
                    float2 e = float2(_DistanceMap_TexelSize.x, 0);
                    float2 grad = float2(Distances(duv - e.xy).y - Distances(duv + e.xy).y, Distances(duv - e.yx).y - Distances(duv + e.yx).y);
                    // Blender xy to world xz, as the flow
                    float2 toLip = TransformObjectToWorldDir(float3(-grad.x, 0, -grad.y), false).xz;
                    if (dot(toLip, toLip) > 1e-8)
                    {
                        toLip = normalize(toLip);
                        float2 side = float2(-toLip.y, toLip.x);
                        float speed = lerp(_FallSpeed, _ApproachSpeed, saturate(edge.y / _Approach));
                        float2 tile = _FallTileSize * float2(_FallWidth, 1);
                        float2 fuv = float2(dot(xz, side), (ApproachTau(-edge.y) - _Time.y) * _FallSpeed) / tile;
                        float2 g1 = float2(dot(dxz, side), dot(dxz, toLip) * _FallSpeed / speed) / tile;
                        float2 g2 = float2(dot(dyz, side), dot(dyz, toLip) * _FallSpeed / speed) / tile;
                        float2 s = UnpackNormal(SAMPLE_TEXTURE2D_GRAD(_FallNormalMap, sampler_FallNormalMap, fuv, g1, g2)).xy * fade;
                        float2 slope = (side * s.x + toLip * s.y) * _FallStrength;
                        Napp = normalize(float3(slope.x, 1, slope.y));
                        lipW = saturate(1 - edge.y / _Approach);
                    }
                }

                // The sun highlight sees the same ripples exaggerated, so it breaks into glints while the body and
                // the sky reflection keep the soft normal.
                float2 specSlope = rawSlope * _SpecNormalStrength;
                float3 Ns = normalize(float3(specSlope.x, 1, specSlope.y));
                N = normalize(lerp(N, Napp, lipW));
                Ns = normalize(lerp(Ns, Napp, lipW));

                // Waterfalls: the fall texture read in (u, τ - time) at the texel centre of the (u, s) grid, so it moves
                // with the water and stretches as the water speeds up (_FallSpeed m/s at the lip). Across the fall it
                // repeats _FallWidth times as often: streaks along the way, many across the sheet. On the approach it
                // takes over from the lake's ripples over the strip (s from -8 m to the lip).
                float foam = 0;
                if (fallGrid)
                {
                    float2 fm = SnapMeters(i.uv);
                    // τ at the texel centre: τ is linear on the face, its gradient in (u, s) from the screen derivatives.
                    float det = duv1.x * duv2.y - duv2.x * duv1.y;
                    float2 dtds = abs(det) > 1e-12
                        ? float2(dtau.x * duv2.y - dtau.y * duv1.y, dtau.y * duv1.x - dtau.x * duv2.x) / det
                        : 0;
                    float tau = i.fall.x + dot(dtds, fm - i.uv);
                    float2 tile = _FallTileSize * float2(_FallWidth, 1);
                    float2 fuv = float2(fm.x, (tau - _Time.y) * _FallSpeed) / tile;
                    float2 g1 = float2(duv1.x, dot(dtds, duv1) * _FallSpeed) / tile;
                    float2 g2 = float2(duv2.x, dot(dtds, duv2) * _FallSpeed) / tile;
                    float2 s = UnpackNormal(SAMPLE_TEXTURE2D_GRAD(_FallNormalMap, sampler_FallNormalMap, fuv, g1, g2)).xy * fade;
                    float fall = saturate(1 + i.uv.y / 8);
                    // Hard foam band over the lip, on the texel grid.
                    float lipTexels = fm.y * WATER_TEXELS / WATER_TILE;
                    foam = lipTexels > 0 ? FoamBand(lipTexels, floor(fm * WATER_TEXELS / WATER_TILE), _LipFoam, 0, 0) : 0;
                    float3 dp2perp = cross(dp2, Ng), dp1perp = cross(Ng, dp1);
                    float3 T = dp2perp * duv1.x + dp1perp * duv2.x;
                    float3 B = dp2perp * duv1.y + dp1perp * duv2.y;
                    float3 tb = (T * s.x + B * s.y) * rsqrt(max(max(dot(T, T), dot(B, B)), 1e-12));
                    float3 Nf = normalize(Ng + tb * _FallStrength);
                    float3 Nfs = normalize(Ng + tb * _FallStrength * (_SpecNormalStrength / max(_NormalStrength, 1e-3)) * 0.25);
                    N = normalize(lerp(N, Nf, fall));
                    Ns = normalize(lerp(Ns, Nfs, fall));
                }
                // Shore foam: solid along the walls, then broken; foam round the fall's foot in a pool.
                if (!sheet) foam = max(foam, FoamBand(edge.x / texel, cell, _ShoreSolid, _ShoreBroken, _FoamRate));
                if (pool) foam = max(foam, FoamBand(poolDist / texel, cell, _PoolSolid, _PoolBroken, _FoamRate));

            #if DOPHLIN_UNLIT
                // Unlit (DophlinLightingFeature): flat body or foam albedo, no reflection, glints or height tint.
                half3 col = (foam > 0 ? _FoamColor.rgb : _BaseColor.rgb) * UnlitLight();
            #else
                float nv = max(dot(N, V), 1e-3);
                float F = Fresnel(_F0, nv);

                // Sky reflection. A ripple can tilt the mirror direction below the horizon: fold it back up.
                float3 R = reflect(-V, N);
                R.y = abs(R.y);
                float3 sky = SkyActive() ? SkyRadiance(R) : SampleSH(R);

                // Body colour: as before (height tint and shadow); light that goes in and comes back out.
                float tint = lerp(_LowDark, 1, saturate((i.positionWS.y - _ZLow) / max(_ZHigh - _ZLow, 1e-3)));
                Light light = GetMainLight(TransformWorldToShadowCoord(texelWS), texelWS, half4(1, 1, 1, 1));
                // Shadows like the rest of the world: URP's cascades times the cached sun clipmap (high mountains included).
                float shadow = light.shadowAttenuation;
                if (dot(Ng, light.direction) > 0) shadow *= DophlinSurfaceShadow(texelWS, Ng);
                float3 sunColor = light.color * (SkyActive() ? _SkySunTint.rgb : 1);
                float3 ambient = SkyActive() ? SkyAmbient(float3(0, 1, 0)) : SampleSH(float3(0, 1, 0));
                float nl = saturate(dot(N, light.direction));
                // Lit like the land (Lambert on the sun direction plus sky ambient), so the water follows the sun's
                // angle, colour and shadows: dark at dusk, bright at noon.
                half3 body = _BaseColor.rgb * tint
                             * (sunColor * nl * shadow + ambient);

                // Sun highlight, stepped into glints on the texel grid; past the distance where texels go under 2 px the
                // grid coarsens (2, 4, 8... texels per cell) so glints stay pixel squares without shimmering, the
                // levels cross-fading cell by cell. URP light colours carry 1/pi, so physical irradiance is pi * colour.
                float a2 = pow(max(_Roughness, 0.02), 4);
                float lev = GlintLevel(tuv), l0 = floor(lev);
                float size0 = exp2(l0) * WATER_TILE / WATER_TEXELS;
                bool up = WaterHash(float3(floor(meters / (2 * size0)), 91)) < lev - l0;    // this cell already at l0 + 1
                float l = up ? l0 + 1 : l0;
                float g = CellGlint(i.positionWS, meters, size0 * (up ? 2 : 1), l, Ns, light.direction, a2);
                float3 spec = sunColor * PI * g * shadow;

                // Opaque: light transmitted into the water is (1 - F) of the body, reflected F of the sky; the highlight adds.
                float T = 1 - F;
                half3 col = T * body + F * sky + spec;
                // Foam: matte near-white, lit per texel like the land.
                col = foam > 0 ? _FoamColor.rgb * (sunColor * saturate(dot(Ng, light.direction)) * shadow + ambient) : col;
            #endif

                // Fog and air between the camera and the water surface, like the opaque world behind it.
                col = ApplyHeightFog(col, _WorldSpaceCameraPos, i.positionWS);
                return half4(col, 1);
            }
            ENDHLSL
        }
    }
}
