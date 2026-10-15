// The water's visual language (water_plan.md, step 0): the same texel grid as the land, a fade by texel
// footprint on screen, stepped sun glints and hard-edged foam bands.
#ifndef DOPHLIN_WATER_TEXEL_INCLUDED
#define DOPHLIN_WATER_TEXEL_INCLUDED

#define WATER_TILE 4.0      // m per texel tile, as the land (texture_apply.py TILE)
#define WATER_TEXELS 32.0   // texels per tile, as the land (DophlinAtlas TEXELS): 0.125 m per texel

// Texel UV (tile units) of a meters coordinate: world xz on lakes, the fall's flow (u, v) on falls.
float2 WaterTexelUV(float2 meters) { return meters / WATER_TILE; }

// Snap a meters coordinate to its texel centre.
float2 SnapMeters(float2 meters)
{
    float t = WATER_TILE / WATER_TEXELS;
    return (floor(meters / t) + 0.5) * t;
}

// 1 while a texel covers >= 2 px on screen, 0 once it is <= 1 px: patterns on the texel grid flatten before
// they shimmer. tuv is the (unsnapped) texel UV.
float TexelsPerPixel(float2 tuv)
{
    float2 t = tuv * WATER_TEXELS;
    return max(length(ddx(t)), length(ddy(t)));
}
float TexelFade(float2 tuv) { return saturate(1 / max(TexelsPerPixel(tuv), 1e-4) - 1); }

// Glint grid level: cells of 2^level texels, so a cell covers >= 2 px (0 while texels do). The fraction is
// the cross-fade to the next level.
float GlintLevel(float2 tuv) { return max(0, log2(2 * TexelsPerPixel(tuv))); }

float WaterHash(float3 p)
{
    p = frac(p * float3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yzx + 33.33);
    return frac((p.x + p.y) * p.z);
}

// Sun glints as texel sparkles: g is the smooth highlight (radiance / sun radiance), h a per-texel random
// number. A texel glints with a chance that grows with g (none below glintAt, certain from coreAt), and the
// strongest of those become cores; so the highlight's round lobe only sets where sparkles are dense.
float StepGlint(float g, float h, float glintAt, float coreAt, float glintLevel, float coreLevel)
{
    float p = saturate((g - glintAt) / max(coreAt - glintAt, 1e-4));
    return h < p * p * 0.5 ? coreLevel : (h < p ? glintLevel : 0);
}

// Hard-edged foam band. d: distance (texels) from the band's origin to the texel centre; cell: the texel's
// integer coordinates. Solid for `solid` texels, then `broken` texels where each texel is foam with a chance
// falling off outward, re-rolled `rate` times per second (per texel, never per screen pixel).
float FoamBand(float d, float2 cell, float solid, float broken, float rate)
{
    if (d < solid) return 1;
    float k = (d - solid) / max(broken, 1e-3);
    if (k >= 1) return 0;
    float h = WaterHash(float3(cell, floor(_Time.y * rate + WaterHash(float3(cell, 7)))));
    return h > k ? 1 : 0;
}

#endif
