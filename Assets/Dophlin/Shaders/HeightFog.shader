// Passes of HeightFogFeature. Each pixel's world position is rebuilt from depth; sky pixels use a very long ray.
//   0 Analytic: unshadowed fog in one pass (lowest quality level).
//   1 Raymarch: sun visibility averaged over samples placed at equal steps of fog opacity, at full resolution.
//      Out: visibility and the fog's median distance, packed as two halves in one uint.
//   2 Resolve: accumulates the visibility over frames (reprojected, neighbourhood-clamped) and composites the fog.
//      Out: colour, history (visibility, median distance, packed the same way).
// Packing lets one gather read four neighbours with both values: the resolve's texture reads are its main cost.
// Only the sun visibility is sampled, noisy and filtered over time: transmittance, phase and the sun's dimming
// through the fog stay exact per pixel.
Shader "Hidden/Dophlin/HeightFog"
{
    HLSLINCLUDE
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
    #include "Packages/com.unity.render-pipelines.core/Runtime/Utilities/Blit.hlsl"
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/DeclareDepthTexture.hlsl"
    #include "HeightFog.hlsl"
    #include "SunShadow.hlsl"

    #define SKY_DISTANCE 100000.0

    TEXTURE2D(_VolBlueNoise);
    Texture2D<uint> _VolRaw;
    Texture2D<uint> _VolHistory;
    float4 _FogCamera;          // camera height, fog integral above it, density at it
    float4 _VolSize;            // width, height, 1 / width, 1 / height
    float4 _VolParams;          // samples, frame, temporal blend, clamp width
    float4 _VolHistoryParams;   // history valid, debug view
    float4x4 _VolPrevViewProj;
    float4 _VolPrevCameraPos;

    struct FogRay { float3 dir; float dist; float transmittance; };

    // Camera ray through the pixel (to the surface, or far away for the sky) and the fog's transmittance along it.
    FogRay GetFogRay(float2 uv)
    {
        FogRay r;
        float depth = SampleSceneDepth(uv);
        float3 ray = ComputeWorldSpacePosition(uv, depth, UNITY_MATRIX_I_VP) - _WorldSpaceCameraPos;
        r.dist = length(ray);
        r.dir = ray / max(r.dist, 1e-6);
    #if UNITY_REVERSED_Z
        if (depth <= 0) r.dist = SKY_DISTANCE;
    #else
        if (depth >= 1) r.dist = SKY_DISTANCE;
    #endif
        r.transmittance = exp(-FogOpticalDepth(_FogCamera.x, _FogCamera.y, r.dir.y, r.dist));
        return r;
    }

    float MedianDistance(FogRay r)
    {
        return FogMedianDistance(_FogCamera.x, _FogCamera.y, r.dir.y, r.dist, r.transmittance);
    }

    uint PackSample(float visibility, float dist) { return f32tof16(visibility) | (f32tof16(min(dist, 60000)) << 16); }
    float2 UnpackSample(uint p) { return float2(f16tof32(p & 0xffff), f16tof32(p >> 16)); }
    ENDHLSL

    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        ZWrite Off ZTest Always Cull Off Blend Off

        Pass
        {
            Name "Analytic"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag

            half4 frag(Varyings i) : SV_Target
            {
                half4 color = SAMPLE_TEXTURE2D_X(_BlitTexture, sampler_PointClamp, i.texcoord);
                FogRay ray = GetFogRay(i.texcoord);
                float median = MedianDistance(ray);
                half3 fogged = HeightFogComposite(color.rgb, ray.dir, ray.dist, ray.transmittance, 1, median, _FogCamera.x + ray.dir.y * median, ray.dist >= SKY_DISTANCE);
                return half4(fogged, color.a);
            }
            ENDHLSL
        }

        Pass
        {
            Name "Raymarch"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag

            uint frag(Varyings i) : SV_Target
            {
                FogRay ray = GetFogRay(i.texcoord);
                float median = MedianDistance(ray);
                float opacity = 1 - ray.transmittance;
                uint2 pixel = uint2(i.positionCS.xy);
                if (opacity < 1e-3) return PackSample(1, median);

                // Thin fog gets fewer samples: its noise is scaled down by its opacity in the composite.
                int samples = max(1, (int)ceil(_VolParams.x * opacity));
                float jitter = frac(LOAD_TEXTURE2D(_VolBlueNoise, pixel & 127).r + _VolParams.y * 0.61803399);

                // Shadow lookups start in the finest level and move to coarser ones as samples get further away.
                // The distance to the camera on the largest axis grows linearly along the ray, so each level ends at
                // a fixed distance; within a level, its map coordinates are affine in world space and move linearly.
                float3 cam = _WorldSpaceCameraPos;
                int level = 0, levelCount = (int)_DophlinSunShadowParams.x;
                float3 axes = abs(ray.dir);
                float levelEnd = _DophlinSunShadowParams.z / max(max(axes.x, max(axes.y, axes.z)), 1e-4);
                float3 coord0 = mul(_DophlinSunMatrices[0], float4(cam, 1)).xyz;
                float3 coordStep = mul((float3x3)_DophlinSunMatrices[0], ray.dir);

                // Sample k sits at opacity (k + jitter) / samples of the total, so each owns an equal share of the
                // fog's opacity and none is wasted in empty or hidden fog. 1 - opacity is linear in k.
                float y0 = _FogCamera.x, g0 = _FogCamera.y, dy = ray.dir.y;
                float share = opacity / samples, remaining = 1 - share * jitter;
                bool flat = abs(dy) < 1e-5;
                float invDy = flat ? 0 : 1 / dy, invSigma = 1 / max(_FogCamera.z, 1e-9);
                float sum = 0;
                [loop] for (int k = 0; k < samples; k++)
                {
                    float tau = -log(max(remaining - share * k, 1e-6));
                    float s;
                    if (flat) s = tau * invSigma;
                    else
                    {
                        float target = g0 - dy * tau;
                        s = target > 0 ? (FogGInverse(target) - y0) * invDy : SKY_DISTANCE;
                    }
                    s = clamp(s, 0, ray.dist);
                    while (s > levelEnd && level < levelCount)
                    {
                        level++;
                        levelEnd *= _DophlinSunShadowParams.w;
                        int m = min(level, DOPHLIN_SUN_MAX_LEVELS - 1);
                        coord0 = mul(_DophlinSunMatrices[m], float4(cam, 1)).xyz;
                        coordStep = mul((float3x3)_DophlinSunMatrices[m], ray.dir);
                    }
                    sum += DophlinSunSample(coord0 + coordStep * s, level);
                }
                return PackSample(sum / samples, median);
            }
            ENDHLSL
        }

        Pass
        {
            Name "Resolve"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag

            struct Output { half4 color : SV_Target0; uint history : SV_Target1; };

            // Neighbour (dx, dy) of a 3x3 window, from the four gathers that cover it (gather order: (0,1) (1,1) (1,0) (0,0)).
            void Accumulate(uint packed, int dx, int dy, float centerDist, inout float m1, inout float m2, inout float current, inout float weightSum)
            {
                float2 n = UnpackSample(packed);
                m1 += n.x; m2 += n.x * n.x;
                float w = (2 - abs(dx)) * (2 - abs(dy)) * saturate(1 - abs(n.y - centerDist) / (0.05 * centerDist + 0.25));
                current += w * n.x; weightSum += w;
            }

            Output frag(Varyings i)
            {
                Output o;
                half4 color = SAMPLE_TEXTURE2D_X(_BlitTexture, sampler_PointClamp, i.texcoord);
                FogRay ray = GetFogRay(i.texcoord);
                float2 pixel = floor(i.positionCS.xy);
                float3 cam = _WorldSpaceCameraPos;
                int view = (int)_VolHistoryParams.y;

                // Four gathers at the corners of 2x2 blocks cover the 3x3 window around the pixel.
                uint4 g00 = _VolRaw.GatherRed(sampler_PointClamp, pixel * _VolSize.zw);                    // (-1..0, -1..0)
                uint4 g10 = _VolRaw.GatherRed(sampler_PointClamp, (pixel + float2(2, 0)) * _VolSize.zw);   // (1..2, -1..0)
                uint4 g01 = _VolRaw.GatherRed(sampler_PointClamp, (pixel + float2(0, 2)) * _VolSize.zw);   // (-1..0, 1..2)
                uint4 g11 = _VolRaw.GatherRed(sampler_PointClamp, (pixel + float2(2, 2)) * _VolSize.zw);   // (1..2, 1..2)
                float2 raw = UnpackSample(g00.y);
                bool sky = ray.dist >= SKY_DISTANCE;
                if (ray.transmittance > 0.999 && view == 0)     // no fog here: only the air, if any
                {
                    o.color = half4(HeightFogComposite(color.rgb, ray.dir, ray.dist, 1, 1, raw.y, _FogCamera.x, sky), color.a);
                    o.history = g00.y;
                    return o;
                }

                // Statistics to clamp the history, and a binomial mean weighted by fog distance (no bleeding across
                // silhouettes) as this frame's estimate.
                float m1 = 0, m2 = 0, current = 0, weightSum = 0;
                Accumulate(g00.w, -1, -1, raw.y, m1, m2, current, weightSum);
                Accumulate(g00.z,  0, -1, raw.y, m1, m2, current, weightSum);
                Accumulate(g10.w,  1, -1, raw.y, m1, m2, current, weightSum);
                Accumulate(g00.x, -1,  0, raw.y, m1, m2, current, weightSum);
                Accumulate(g00.y,  0,  0, raw.y, m1, m2, current, weightSum);
                Accumulate(g10.x,  1,  0, raw.y, m1, m2, current, weightSum);
                Accumulate(g01.w, -1,  1, raw.y, m1, m2, current, weightSum);
                Accumulate(g01.z,  0,  1, raw.y, m1, m2, current, weightSum);
                Accumulate(g11.w,  1,  1, raw.y, m1, m2, current, weightSum);
                m1 /= 9; m2 /= 9;
                current /= weightSum;
                // Clamp window around this frame's filtered estimate: the noise of that estimate (the 3x3 binomial
                // averages ~7 pixels, so the raw spread / 2.67), plus a floor for windows of identical sparse
                // samples, which would otherwise crush the history.
                float samples = max(1, ceil(_VolParams.x * (1 - ray.transmittance)));
                float spread = _VolParams.w * 0.375 * sqrt(max(m2 - m1 * m1, 0)) + 0.19 * rsqrt(samples);

                // Reproject the fog's median point, and keep only history texels that saw it at the same distance.
                float visibility = current, historyUsed = 0;
                float3 fogPoint = cam + ray.dir * raw.y;
                float2 prevUV = ComputeNormalizedDeviceCoordinates(fogPoint, _VolPrevViewProj);
                if (_VolHistoryParams.x > 0.5 && all(prevUV > 0) && all(prevUV < 1))
                {
                    float expected = distance(fogPoint, _VolPrevCameraPos.xyz);
                    float2 tc = prevUV * _VolSize.xy - 0.5;
                    float2 f = frac(tc);
                    uint4 h = _VolHistory.GatherRed(sampler_PointClamp, (floor(tc) + 1) * _VolSize.zw);
                    float2 h0 = UnpackSample(h.x), h1 = UnpackSample(h.y), h2 = UnpackSample(h.z), h3 = UnpackSample(h.w);
                    float4 hv = float4(h0.x, h1.x, h2.x, h3.x), hd = float4(h0.y, h1.y, h2.y, h3.y);
                    float4 w = float4((1 - f.x) * f.y, f.x * f.y, f.x * (1 - f.y), (1 - f.x) * (1 - f.y));    // gather order
                    w *= step(abs(hd - expected), 0.05 * expected + 0.5);
                    float total = dot(w, 1);
                    if (total > 0.01)
                    {
                        float history = clamp(dot(w, hv) / total, current - spread, current + spread);
                        visibility = lerp(history, current, _VolParams.z);
                        historyUsed = 1 - _VolParams.z;
                    }
                }

                o.history = PackSample(visibility, raw.y);
                o.color = half4(HeightFogComposite(color.rgb, ray.dir, ray.dist, ray.transmittance, visibility, raw.y, _FogCamera.x + ray.dir.y * raw.y, sky), color.a);

                if (view == 1) o.color = half4(visibility.xxx, 1);
                else if (view == 2) o.color = half4(raw.xxx, 1);
                else if (view == 3) o.color = half4(DophlinSunVisibility(cam + ray.dir * min(ray.dist, 20000)).xxx, 1);
                else if (view == 4)     // reprojection with last frame's matrix: black when the camera is still
                {
                    float2 sameUV = ComputeNormalizedDeviceCoordinates(cam + ray.dir * min(ray.dist, 5000), _VolPrevViewProj);
                    o.color = half4(abs(sameUV - i.texcoord) * 1000, 0, 1);
                }
                else if (view == 5) o.color = half4((1 - ray.transmittance).xxx, 1);
                else if (view == 6) o.color = half4(historyUsed.xxx, 1);      // history kept (black: rejected)
                else if (view == 7)     // shadow level of the surface, tinted over its shadow
                {
                    float3 p = cam + ray.dir * min(ray.dist, 20000);
                    int lv = (int)max(0, ceil(DophlinSunLevelOf(p)));
                    float3 tint = lv == 0 ? float3(1, 0.3, 0.3) : lv == 1 ? float3(0.3, 1, 0.3) : lv == 2 ? float3(0.3, 0.5, 1) : lv == 3 ? float3(1, 1, 0.3) : float3(1, 0.3, 1);
                    o.color = half4(tint * (0.3 + 0.7 * DophlinSunVisibility(p)), 1);
                }
                return o;
            }
            ENDHLSL
        }
    }
}
