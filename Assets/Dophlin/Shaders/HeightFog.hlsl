// Height fog whose density depends only on world height: the low fog layer plus an optional haze above it, each at
// full density below (top - softness) and fading linearly to zero at its top. The profile is therefore piecewise
// linear in height, so the optical depth along any straight ray and its inverse have closed forms: no step size,
// and the volumetric pass can place its samples at equal steps of opacity (HeightFogFeature.cs).
#ifndef DOPHLIN_HEIGHT_FOG_INCLUDED
#define DOPHLIN_HEIGHT_FOG_INCLUDED

#include "PhysicalSky.hlsl"

// Profile, prepared on the CPU from the two layers: breakpoint heights (ascending), the density at each,
// the integral of the density from each breakpoint up to the sky, and the density gained per metre going down
// inside each interval. Below the lowest breakpoint the density is constant (_FogS.x).
float4 _FogB, _FogS, _FogG, _FogM;
float4 _FogColor;           // ambient light scattered by the fog
float4 _FogSunColor;        // sun light scattered by the fog
float4 _FogSunDir;          // towards the sun
float4 _FogPhase;           // forward anisotropy, back-scatter weight, back anisotropy, multiple-scattering strength
float4 _FogSunExtinction;   // x: how much the fog itself dims the sun on the way down, y: lowest sun height used
float4 _FogSky;             // x: share of the ambient light taken from the physical sky (when active)

float FogSigma(float y)
{
    if (y >= _FogB.w) return 0;
    if (y < _FogB.x) return _FogS.x;
    if (y < _FogB.y) return _FogS.y + _FogM.x * (_FogB.y - y);
    if (y < _FogB.z) return _FogS.z + _FogM.y * (_FogB.z - y);
    return _FogS.w + _FogM.z * (_FogB.w - y);
}

// Integral of the density from y up to the sky.
float FogG(float y)
{
    if (y >= _FogB.w) return 0;
    if (y < _FogB.x) return _FogG.x + _FogS.x * (_FogB.x - y);
    float top = _FogB.w, density = 0, above = 0, slope = 0;
    if (y < _FogB.y) { top = _FogB.y; density = _FogS.y; above = _FogG.y; slope = _FogM.x; }
    else if (y < _FogB.z) { top = _FogB.z; density = _FogS.z; above = _FogG.z; slope = _FogM.y; }
    else { top = _FogB.w; density = _FogS.w; above = _FogG.w; slope = _FogM.z; }
    float u = top - y;
    return above + u * (density + 0.5 * slope * u);
}

// Height where FogG reaches g (FogG decreases with height).
float FogGInverse(float g)
{
    if (g <= 0) return _FogB.w;
    if (g > _FogG.x) return _FogB.x - (g - _FogG.x) / max(_FogS.x, 1e-9);
    float top = _FogB.w, density = 0, above = 0, slope = 0;
    if (g > _FogG.y) { top = _FogB.y; density = _FogS.y; above = _FogG.y; slope = _FogM.x; }
    else if (g > _FogG.z) { top = _FogB.z; density = _FogS.z; above = _FogG.z; slope = _FogM.y; }
    else { top = _FogB.w; density = _FogS.w; above = _FogG.w; slope = _FogM.z; }
    float d = g - above;
    return top - 2 * d / max(density + sqrt(max(density * density + 2 * slope * d, 0)), 1e-9);     // stable quadratic root
}

// Optical depth over distance s along a ray leaving height y0 (g0 = FogG(y0)) with vertical component dy.
float FogOpticalDepth(float y0, float g0, float dy, float s)
{
    float tau;
    if (abs(dy) < 1e-5) tau = FogSigma(y0 + 0.5 * dy * s) * s;     // horizontal: density barely changes
    else tau = max((g0 - FogG(y0 + dy * s)) / dy, 0);
    return tau;
}

// Distance along the same ray where the optical depth reaches tau.
float FogDistanceAt(float y0, float g0, float dy, float tau)
{
    float s, target = g0 - dy * tau;
    if (abs(dy) < 1e-5) s = tau / max(FogSigma(y0), 1e-9);
    else if (target <= 0) s = 1e9;     // rising ray leaves the fog first
    else s = max((FogGInverse(target) - y0) / dy, 0);
    return s;
}

// Henyey-Greenstein, scaled so an isotropic phase is 1.
float FogPhaseHG(float cosTheta, float g)
{
    float r = rsqrt(max(1 + g * g - 2 * g * cosTheta, 1e-4));
    return (1 - g * g) * r * r * r;
}

// Three scattering orders (Wrenninge's approximation): each order is weaker, more isotropic and less dimmed by the
// fog above. Order 0 has the forward and backward lobes, order 1 half the forward anisotropy, order 2 is isotropic.
// Returns the total phase; weights receives each order's share of it.
float FogPhaseOrders(float cosTheta, out float3 weights)
{
    float b = _FogPhase.w;
    float3 p = float3(lerp(FogPhaseHG(cosTheta, _FogPhase.x), FogPhaseHG(cosTheta, -_FogPhase.z), _FogPhase.y),
                      b * FogPhaseHG(cosTheta, 0.5 * _FogPhase.x),
                      b * b);
    float total = p.x + p.y + p.z;
    weights = p / max(total, 1e-6);
    return total;
}

// The orders see the sun's transmittance down to height y raised to 1, 1/2 and 1/4.
float FogSunOrders(float3 weights, float y)
{
    float e = exp(-0.25 * FogG(y) * _FogSunExtinction.x / max(_FogSunDir.y, _FogSunExtinction.y)), e2 = e * e;
    return weights.x * e2 * e2 + weights.y * e2 + weights.z * e;
}

// Distance where the fog seen through a pixel reaches half its opacity: where the sun's dimming is taken, and the
// point the volumetric pass reprojects.
float FogMedianDistance(float y0, float g0, float dy, float dist, float transmittance)
{
    return min(FogDistanceAt(y0, g0, dy, -log(0.5 + 0.5 * transmittance)), dist);
}

// Fog over a ray of length dist, composited over colour: its transmittance, the sun visibility averaged over it
// (1 when unshadowed), and its median point. With the physical sky, the fog's ambient light comes from the sky,
// its sunlight is dimmed by the atmosphere, and the aerial perspective joins in: the atmosphere in front of the
// fog's median point tints it, and the fog hides the atmosphere behind it. Sky pixels already hold their air.
half3 HeightFogComposite(half3 color, float3 dir, float dist, float transmittance, float visibility, float medianDist, float medianY, bool sky)
{
    float3 weights;
    float phase = FogPhaseOrders(dot(dir, _FogSunDir.xyz), weights);
    float3 ambient = _FogColor.rgb, sun = _FogSunColor.rgb;
    bool atmosphere = SkyActive();
    if (atmosphere)
    {
        ambient = lerp(ambient, SkyAverageRadiance(), _FogSky.x);
        sun *= _SkySunTint.rgb;
    }
    half3 fog = (ambient + sun * (phase * FogSunOrders(weights, medianY) * visibility)) * (1 - transmittance);
    if (!atmosphere) return color * transmittance + fog;
    float4 front = SkyAerialPerspective(dir, medianDist);
    half3 behind = color;
    if (!sky)
    {
        float4 air = SkyAerialPerspective(dir, dist);
        behind = color * air.a + air.rgb;
    }
    return behind * transmittance + fog * front.a + front.rgb * (1 - transmittance);
}

// Unshadowed fog between the camera and a point.
half3 ApplyHeightFog(half3 color, float3 cameraWS, float3 positionWS)
{
    float3 ray = positionWS - cameraWS;
    float dist = length(ray);
    float3 dir = ray / max(dist, 1e-6);
    float g0 = FogG(cameraWS.y);
    float transmittance = exp(-FogOpticalDepth(cameraWS.y, g0, dir.y, dist));
    float median = FogMedianDistance(cameraWS.y, g0, dir.y, dist, transmittance);
    return HeightFogComposite(color, dir, dist, transmittance, 1, median, cameraWS.y + dir.y * median, false);
}

#endif
