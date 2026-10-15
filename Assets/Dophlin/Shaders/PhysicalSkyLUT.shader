// Lookup tables of the physical sky (PhysicalSky.hlsl), drawn by PhysicalSkyFeature only when the sun, the camera
// altitude or the atmosphere change.
//   0 Transmittance (256x64): to the top of the atmosphere, by altitude and view zenith.
//   1 Multiple scattering (32x32): Hillaire's isotropic infinite-order term, by altitude and sun zenith.
//   2 Sky view (192x108): light scattered towards the camera for every direction.
//   3 Aerial perspective (1024x32: 32 slices of 32x32 side by side): light and transmittance from the camera to a
//     distance, all slices in one pass.
//   4 Ambient (3x1): first spherical harmonics bands of the sky for diffuse lighting, one channel per texel.
Shader "Hidden/Dophlin/PhysicalSkyLUT"
{
    HLSLINCLUDE
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
    #include "PhysicalSky.hlsl"


    struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; };

    Varyings Vert(uint id : SV_VertexID)
    {
        Varyings o;
        o.positionCS = GetFullScreenTriangleVertexPosition(id);
        o.uv = GetFullScreenTriangleTexCoord(id);
        return o;
    }

    float3 CameraPosition() { return float3(0, _SkyRadii.z, 0); }

    // View direction for sky-view angles, in world space: sun azimuth along +x of a frame turned to the sun.
    float3 SkyViewDirection(float viewZenithCos, float lightViewCos)
    {
        float sinZenith = sqrt(saturate(1 - viewZenithCos * viewZenithCos));
        float2 sunXZ = _SkySunDir.xz;
        float len = length(sunXZ);
        float2 forward = len > 1e-5 ? sunXZ / len : float2(1, 0);
        float2 side = float2(-forward.y, forward.x);
        float2 xz = forward * lightViewCos + side * sqrt(saturate(1 - lightViewCos * lightViewCos));
        return float3(xz.x * sinZenith, viewZenithCos, xz.y * sinZenith);
    }
    ENDHLSL

    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        ZWrite Off ZTest Always Cull Off Blend Off

        Pass
        {
            Name "Transmittance"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag
            float4 frag(Varyings i) : SV_Target
            {
                float r, mu;
                SkyTransmittanceRMu(i.uv, r, mu);
                float3 origin = float3(0, r, 0), dir = float3(sqrt(saturate(1 - mu * mu)), mu, 0);
                float tMax = max(SkyRaySphere(origin, dir, _SkyRadii.y), 0);
                float3 depth = 0;
                const int steps = 40;
                for (int k = 0; k < steps; k++)
                {
                    float3 p = origin + dir * ((k + 0.5) / steps * tMax);
                    depth += SkySampleMedium(length(p) - _SkyRadii.x).extinction;
                }
                return float4(exp(-depth * tMax / steps), 1);
            }
            ENDHLSL
        }

        Pass
        {
            Name "MultipleScattering"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag
            float4 frag(Varyings i) : SV_Target
            {
                float muSun = i.uv.x * 2 - 1;
                float r = _SkyRadii.x + i.uv.y * (_SkyRadii.y - _SkyRadii.x) + 1e-3;
                float3 origin = float3(0, r, 0), sunDir = float3(sqrt(saturate(1 - muSun * muSun)), muSun, 0);
                const float isotropic = 1.0 / (4.0 * SKY_PI);
                float3 second = 0, transfer = 0;
                const int side = 8, steps = 20;
                for (int a = 0; a < side; a++)
                    for (int b = 0; b < side; b++)
                    {
                        // Uniform directions over the sphere.
                        float theta = 2 * SKY_PI * (a + 0.5) / side, cosPhi = 1 - 2 * (b + 0.5) / side;
                        float sinPhi = sqrt(saturate(1 - cosPhi * cosPhi));
                        float3 dir = float3(cos(theta) * sinPhi, cosPhi, sin(theta) * sinPhi);
                        float tGround = SkyRaySphere(origin, dir, _SkyRadii.x);
                        float tMax = tGround >= 0 ? tGround : max(SkyRaySphere(origin, dir, _SkyRadii.y), 0);
                        float3 t = 1, light = 0, f = 0;
                        float dt = tMax / steps;
                        for (int k = 0; k < steps; k++)
                        {
                            float3 p = origin + dir * ((k + 0.5) * dt);
                            SkyMedium m = SkySampleMedium(length(p) - _SkyRadii.x);
                            float3 scattering = m.rayleigh + m.mie;
                            float3 stepT = exp(-m.extinction * dt);
                            float3 integral = (1 - stepT) / max(m.extinction, 1e-7);
                            light += t * scattering * isotropic * SkySunTransmittance(p, sunDir) * integral;
                            f += t * scattering * integral;
                            t *= stepT;
                        }
                        if (tGround >= 0)       // light bounced off the ground (Lambertian)
                        {
                            float3 p = origin + dir * tGround, n = normalize(p);
                            light += t * _SkyGround.rgb / SKY_PI * saturate(dot(n, sunDir)) * SkySunTransmittance(p, sunDir);
                        }
                        second += light;
                        transfer += f;
                    }
                second /= side * side;
                transfer = transfer / (side * side) * 4 * SKY_PI * isotropic;
                return float4(second / max(1 - transfer, 1e-3), 1);     // all orders: geometric series
            }
            ENDHLSL
        }

        Pass
        {
            Name "SkyView"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag
            float4 frag(Varyings i) : SV_Target
            {
                float2 uv = float2(SkyFromSubUV(i.uv.x, SKY_VIEW_SIZE.x), SkyFromSubUV(i.uv.y, SKY_VIEW_SIZE.y));
                float viewZenithCos, lightViewCos;
                SkyViewAngles(saturate(uv), _SkyRadii.z, viewZenithCos, lightViewCos);
                float3 dir = SkyViewDirection(viewZenithCos, lightViewCos);
                float3 origin = CameraPosition();
                float3 light, transmittance;
                SkyIntegrate(origin, dir, SkyRayLength(origin, dir), _SkySunDir.xyz, 32, light, transmittance);
                return float4(light, 1);
            }
            ENDHLSL
        }

        Pass
        {
            Name "AerialPerspective"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag
            float4 frag(Varyings i) : SV_Target
            {
                float slice = floor(i.positionCS.x / 32);
                float2 uv = float2(SkyFromSubUV((i.positionCS.x - slice * 32) / 32, 32), SkyFromSubUV(i.uv.y, 32));
                float w = SkyFromSubUV((slice + 0.5) / 32, 32);
                float viewZenithCos, lightViewCos;
                SkyViewAngles(saturate(uv), _SkyRadii.z, viewZenithCos, lightViewCos);
                float3 dir = SkyViewDirection(viewZenithCos, lightViewCos);
                float3 origin = CameraPosition();
                float dist = min(saturate(w) * saturate(w) * _SkyRadii.w, SkyRayLength(origin, dir));
                float3 light, transmittance;
                SkyIntegrate(origin, dir, dist, _SkySunDir.xyz, 12, light, transmittance);
                return float4(light, dot(transmittance, 1.0 / 3));
            }
            ENDHLSL
        }

        Pass
        {
            Name "Ambient"
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment frag
            float4 frag(Varyings i) : SV_Target
            {
                int channel = (int)i.positionCS.x;
                // Project the sky (lower half: its own scattering plus light bounced off the ground) onto the
                // first two spherical harmonics bands, over equal-area cells.
                const int nPhi = 32, nTheta = 16;
                float3 ground = _SkyGround.rgb * _SkySunColor.rgb * _SkySunTint.rgb * saturate(_SkySunDir.y) / SKY_PI;
                float c0 = 0;
                float3 c1 = 0;
                float cell = (2 * SKY_PI / nPhi) * (2.0 / nTheta);
                for (int b = 0; b < nTheta; b++)
                    for (int a = 0; a < nPhi; a++)
                    {
                        float cosT = 1 - 2 * (b + 0.5) / nTheta, sinT = sqrt(saturate(1 - cosT * cosT));
                        float phi = 2 * SKY_PI * (a + 0.5) / nPhi;
                        float3 dir = float3(cos(phi) * sinT, cosT, sin(phi) * sinT);
                        float3 radiance = SkyRadiance(dir);
                        if (cosT < 0) radiance += ground;
                        float value = radiance[channel];
                        c0 += value * 0.282095 * cell;
                        c1 += value * 0.488603 * dir * cell;
                    }
                return float4(0.325735 * c1, c0 * 0.282095);
            }
            ENDHLSL
        }
    }
}
