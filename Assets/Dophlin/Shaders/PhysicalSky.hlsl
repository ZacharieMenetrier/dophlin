// Physically based sky and aerial perspective after Hillaire, "A Scalable and Production Ready Sky and Atmosphere
// Rendering Technique" (EGSR 2020), set up by PhysicalSkyFeature.cs. Units are km; the planet's centre is below
// the world origin, and world up is the planet's up at the camera (the island is tiny next to the planet).
// The lookup tables hold light scattered per unit of physical sun illuminance; _SkySunColor brings them to URP
// light units (URP folds 1/pi into light intensities, so physical illuminance = pi * light colour * intensity).
#ifndef DOPHLIN_PHYSICAL_SKY_INCLUDED
#define DOPHLIN_PHYSICAL_SKY_INCLUDED

float4 _SkyRadii;           // ground radius, top radius, camera radius, maximum aerial perspective distance (km)
float4 _SkyRayleigh;        // scattering rgb (/km), scale height (km)
float4 _SkyMie;             // scattering (/km), absorption (/km), scale height (km), anisotropy
float4 _SkyOzone;           // absorption rgb (/km), centre altitude (km)
float4 _SkyGround;          // albedo rgb, ozone half width (km)
float4 _SkySunDir;          // towards the sun (world), angular radius (rad)
float4 _SkySunColor;        // physical sun illuminance in URP units (pi * colour * intensity * exposure), disk scale
float4 _SkySunTint;         // sun transmittance to the camera, w: 1 when the sky is active
float4 _SkyParams;          // active, metres -> km for aerial perspective (with the artistic scale), unused, unused

TEXTURE2D(_SkyTransmittanceLUT);
TEXTURE2D(_SkyMultiScatterLUT);
TEXTURE2D(_SkyViewLUT);
TEXTURE2D(_SkyAerialLUT);      // 32 slices of 32x32 side by side (one pass to draw, on any GPU)
TEXTURE2D(_SkyAmbientSH);
SAMPLER(sampler_DophlinLinearClamp);

#define SKY_PI 3.14159265
#define SKY_VIEW_SIZE float2(192, 108)

bool SkyActive() { return _SkySunTint.w > 0.5; }

// A sun colour (URP light units) dimmed by the atmosphere the sunlight crossed; unchanged without the physical sky.
float3 SkyDimSun(float3 color) { return SkyActive() ? color * _SkySunTint.rgb : color; }

// The physical sun in URP light units, dimmed by the atmosphere.
float3 SkySunLight() { return _SkySunColor.rgb / SKY_PI * _SkySunTint.rgb; }

// ---- Medium -------------------------------------------------------------------------------------------------

struct SkyMedium { float3 rayleigh; float mie; float3 extinction; };

SkyMedium SkySampleMedium(float altitude)
{
    SkyMedium m;
    float r = exp(-max(altitude, 0) / _SkyRayleigh.w);
    float d = exp(-max(altitude, 0) / _SkyMie.z);
    float ozone = max(0, 1 - abs(altitude - _SkyOzone.w) / _SkyGround.w);
    m.rayleigh = _SkyRayleigh.rgb * r;
    m.mie = _SkyMie.x * d;
    m.extinction = m.rayleigh + (_SkyMie.x + _SkyMie.y) * d + _SkyOzone.rgb * ozone;
    return m;
}

float SkyRayleighPhase(float c) { return 3.0 / (16.0 * SKY_PI) * (1 + c * c); }

float SkyMiePhase(float c, float g)     // Cornette-Shanks
{
    float g2 = g * g;
    return 3.0 / (8.0 * SKY_PI) * (1 - g2) * (1 + c * c) / ((2 + g2) * pow(max(1 + g2 - 2 * g * c, 1e-4), 1.5));
}

// Distance along a ray from inside or outside to a sphere centred at the origin: nearest hit ahead, or -1.
float SkyRaySphere(float3 origin, float3 dir, float radius)
{
    float b = dot(origin, dir), c = dot(origin, origin) - radius * radius;
    float disc = b * b - c;
    if (disc < 0) return -1;
    float s = sqrt(disc), t0 = -b - s, t1 = -b + s;
    return t0 >= 0 ? t0 : (t1 >= 0 ? t1 : -1);
}

// ---- Lookup parameterisations (Bruneton for transmittance, Hillaire for the others) ---------------------------

float2 SkyTransmittanceUV(float r, float mu)
{
    float rg = _SkyRadii.x, rt = _SkyRadii.y;
    float h = sqrt(max(rt * rt - rg * rg, 0));
    float rho = sqrt(max(r * r - rg * rg, 0));
    float disc = r * r * (mu * mu - 1) + rt * rt;
    float d = max(0, -r * mu + sqrt(max(disc, 0)));
    float dMin = rt - r, dMax = rho + h;
    return float2((d - dMin) / max(dMax - dMin, 1e-6), rho / h);
}

void SkyTransmittanceRMu(float2 uv, out float r, out float mu)
{
    float rg = _SkyRadii.x, rt = _SkyRadii.y;
    float h = sqrt(rt * rt - rg * rg);
    float rho = h * uv.y;
    r = sqrt(rho * rho + rg * rg);
    float dMin = rt - r, dMax = rho + h;
    float d = dMin + uv.x * (dMax - dMin);
    mu = d == 0 ? 1 : clamp((h * h - rho * rho - d * d) / (2 * r * d), -1, 1);
}

float3 SkyTransmittance(float r, float mu)
{
    return SAMPLE_TEXTURE2D_LOD(_SkyTransmittanceLUT, sampler_DophlinLinearClamp, SkyTransmittanceUV(r, mu), 0).rgb;
}

// Sun light reaching a point: transmittance, zero in the planet's shadow.
float3 SkySunTransmittance(float3 position, float3 sunDir)
{
    float r = length(position);
    float mu = dot(position, sunDir) / r;
    if (SkyRaySphere(position, sunDir, _SkyRadii.x) >= 0) return 0;
    return SkyTransmittance(r, mu);
}

float3 SkyMultiScatter(float r, float muSun)
{
    float2 uv = float2(muSun * 0.5 + 0.5, saturate((r - _SkyRadii.x) / (_SkyRadii.y - _SkyRadii.x)));
    return SAMPLE_TEXTURE2D_LOD(_SkyMultiScatterLUT, sampler_DophlinLinearClamp, uv, 0).rgb;
}

// Keep lookups inside the texel centres of a table of `size` texels.
float SkyToSubUV(float u, float size) { return (u + 0.5 / size) * (size / (size + 1)); }
float SkyFromSubUV(float u, float size) { return (u - 0.5 / size) * (size / (size - 1)); }

// Sky view directions: v splits at the horizon with more resolution near it, u is the azimuth from the sun's,
// with more resolution towards the sun (the scene is symmetric about the sun's vertical plane).
float2 SkyViewUV(float r, float viewZenithCos, float lightViewCos)
{
    float rg = _SkyRadii.x;
    float vHorizon = sqrt(max(r * r - rg * rg, 0));
    float beta = acos(clamp(vHorizon / r, -1, 1));
    float zenithHorizon = SKY_PI - beta;
    float zenith = acos(clamp(viewZenithCos, -1, 1));
    float2 uv;
    if (zenith < zenithHorizon) uv.y = 0.5 * (1 - sqrt(max(1 - zenith / zenithHorizon, 0)));
    else uv.y = 0.5 + 0.5 * sqrt(saturate((zenith - zenithHorizon) / max(beta, 1e-6)));
    uv.x = sqrt(saturate(0.5 - 0.5 * lightViewCos));
    return uv;
}

void SkyViewAngles(float2 uv, float r, out float viewZenithCos, out float lightViewCos)
{
    float rg = _SkyRadii.x;
    float vHorizon = sqrt(max(r * r - rg * rg, 0));
    float beta = acos(clamp(vHorizon / r, -1, 1));
    float zenithHorizon = SKY_PI - beta;
    float zenith;
    if (uv.y < 0.5) { float c = 1 - 2 * uv.y; zenith = zenithHorizon * (1 - c * c); }
    else { float c = 2 * uv.y - 1; zenith = zenithHorizon + beta * c * c; }
    viewZenithCos = cos(zenith);
    lightViewCos = 1 - 2 * uv.x * uv.x;
}

// Cosine of the azimuth between a world direction and the sun.
float SkyLightViewCos(float3 dir)
{
    float2 a = dir.xz, b = _SkySunDir.xz;
    float la = dot(a, a), lb = dot(b, b);
    return (la < 1e-8 || lb < 1e-8) ? 1 : dot(a, b) * rsqrt(la * lb);
}

// ---- Integration ----------------------------------------------------------------------------------------------

// Light scattered towards the origin along a ray of length tMax, per unit sun illuminance, with Hillaire's
// multiple scattering; and the ray's transmittance. `steps` samples, denser near the start.
void SkyIntegrate(float3 origin, float3 dir, float tMax, float3 sunDir, int steps, out float3 light, out float3 transmittance)
{
    light = 0;
    transmittance = 1;
    float c = dot(dir, sunDir);
    float phaseR = SkyRayleighPhase(c), phaseM = SkyMiePhase(c, _SkyMie.w);
    float tPrev = 0;
    [loop] for (int i = 0; i < steps; i++)
    {
        float f = (i + 0.3) / steps;
        float t = tMax * f * f;
        float dt = t - tPrev;
        tPrev = t;
        float3 p = origin + dir * t;
        float r = length(p);
        SkyMedium m = SkySampleMedium(r - _SkyRadii.x);
        float3 up = p / r;
        float muSun = dot(up, sunDir);
        float3 sun = SkySunTransmittance(p, sunDir);
        float3 ms = SkyMultiScatter(r, muSun);
        float3 scattering = m.rayleigh * (phaseR * sun + ms) + m.mie * (phaseM * sun + ms);
        float3 stepT = exp(-m.extinction * dt);
        // Integrate the scattering over the step analytically against the step's own extinction.
        light += transmittance * (scattering - scattering * stepT) / max(m.extinction, 1e-7);
        transmittance *= stepT;
    }
}

// Distance from the camera to the end of the atmosphere (or the ground) along dir.
float SkyRayLength(float3 origin, float3 dir)
{
    float tGround = SkyRaySphere(origin, dir, _SkyRadii.x);
    float tTop = SkyRaySphere(origin, dir, _SkyRadii.y);
    return tGround >= 0 ? tGround : max(tTop, 0);
}

// ---- Lookups for shading --------------------------------------------------------------------------------------

// Sky radiance along a world direction, in URP light units (without the sun disk).
float3 SkyRadiance(float3 dir)
{
    float r = _SkyRadii.z;
    float2 uv = SkyViewUV(r, dir.y, SkyLightViewCos(dir));
    uv = float2(SkyToSubUV(uv.x, SKY_VIEW_SIZE.x), SkyToSubUV(uv.y, SKY_VIEW_SIZE.y));
    return SAMPLE_TEXTURE2D_LOD(_SkyViewLUT, sampler_DophlinLinearClamp, uv, 0).rgb * _SkySunColor.rgb;
}

// Aerial perspective from the camera to a point dist metres away along dir: in-scattered light (URP units) and
// transmittance. The volume is aligned with the world and the sun, not the camera, so it only changes with them.
// Its slices sit side by side in a 2D texture: interpolate between the two nearest by hand.
float4 SkyAerialPerspective(float3 dir, float dist)
{
    float km = dist * _SkyParams.y;
    float2 uv = SkyViewUV(_SkyRadii.z, dir.y, SkyLightViewCos(dir));
    float z = SkyToSubUV(sqrt(saturate(km / _SkyRadii.w)), 32) * 32 - 0.5;
    float slice = clamp(floor(z), 0, 31), f = saturate(z - slice);
    float x = clamp(SkyToSubUV(uv.x, 32) * 32, 0.5, 31.5);
    float v = SkyToSubUV(uv.y, 32);
    float4 a = SAMPLE_TEXTURE2D_LOD(_SkyAerialLUT, sampler_DophlinLinearClamp, float2((slice * 32 + x) / 1024, v), 0);
    float4 b = SAMPLE_TEXTURE2D_LOD(_SkyAerialLUT, sampler_DophlinLinearClamp, float2((min(slice + 1, 31) * 32 + x) / 1024, v), 0);
    float4 ap = lerp(a, b, f);
    return float4(ap.rgb * _SkySunColor.rgb, ap.a);
}

// Diffuse sky light on a surface of normal n (irradiance / pi, URP's ambient convention), from the sky's first
// spherical harmonics bands; and the sky's average radiance (what an isotropic medium scatters).
float3 SkyAmbient(float3 n)
{
    float4 r = LOAD_TEXTURE2D(_SkyAmbientSH, int2(0, 0)), g = LOAD_TEXTURE2D(_SkyAmbientSH, int2(1, 0)), b = LOAD_TEXTURE2D(_SkyAmbientSH, int2(2, 0));
    return max(float3(dot(r.xyz, n) + r.w, dot(g.xyz, n) + g.w, dot(b.xyz, n) + b.w), 0);
}

float3 SkyAverageRadiance()
{
    return float3(LOAD_TEXTURE2D(_SkyAmbientSH, int2(0, 0)).w, LOAD_TEXTURE2D(_SkyAmbientSH, int2(1, 0)).w, LOAD_TEXTURE2D(_SkyAmbientSH, int2(2, 0)).w);
}

#endif
