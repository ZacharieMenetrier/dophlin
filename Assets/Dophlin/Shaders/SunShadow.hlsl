// Cached sun shadow clipmap (SunShadowCache.cs): nested orthographic depth maps around the camera, the coarsest
// holding the whole world, re-rendered only when the sun turns or the camera travels, since the world is static.
// Sampled with hardware comparison: the depth test and the bilinear filtering of its result happen in the
// texture unit. A level is picked from the distance to the camera on the largest axis (levels are cubes).
#ifndef DOPHLIN_SUN_SHADOW_INCLUDED
#define DOPHLIN_SUN_SHADOW_INCLUDED

#define DOPHLIN_SUN_MAX_LEVELS 6

TEXTURE2D_ARRAY_SHADOW(_DophlinSunShadowMap);
SAMPLER_CMP(sampler_DophlinLinearClampCompare);
float4x4 _DophlinSunMatrices[DOPHLIN_SUN_MAX_LEVELS];    // world -> (u, v, depth01 along the sun)
float4 _DophlinSunLevelParams[DOPHLIN_SUN_MAX_LEVELS];       // depth bias (depth01), normal offset (m), valid, texel (m)
float4 _DophlinSunShadowParams;    // level count (0: no map), surface shadows on, level 0 radius (m), growth per level

// Continuous level of a point: level k covers up to radius * growth^k from the camera on each axis.
float DophlinSunLevelOf(float3 positionWS)
{
    float3 d = abs(positionWS - _WorldSpaceCameraPos);
    return log2(max(max(d.x, max(d.y, d.z)), 1e-3) / _DophlinSunShadowParams.z) / log2(_DophlinSunShadowParams.w);
}

// Visibility from one level, coordinates already in that level's map. 1 = lit; outside the maps everything is lit.
float DophlinSunSample(float3 coord, int level)
{
    if (level >= (int)_DophlinSunShadowParams.x) return 1;
    float4 params = _DophlinSunLevelParams[level];
    float2 border = abs(coord.xy - 0.5);
    if (max(border.x, border.y) >= 0.5 || params.z < 0.5) return 1;
    coord.z = min(coord.z, 1);      // below the level's box: lit unless a caster is above, like at its far plane
#if UNITY_REVERSED_Z
    float reference = 1 - coord.z + params.x;
#else
    float reference = coord.z - params.x;
#endif
    return SAMPLE_TEXTURE2D_ARRAY_SHADOW(_DophlinSunShadowMap, sampler_DophlinLinearClampCompare, float3(coord.xy, reference), level);
}

float DophlinSunVisibilityAt(float3 positionWS, int level)
{
    if (level >= (int)_DophlinSunShadowParams.x) return 1;
    return DophlinSunSample(mul(_DophlinSunMatrices[level], float4(positionWS, 1)).xyz, level);
}

// Visibility of a point in the air (the volumetric fog), from the finest level that covers it.
float DophlinSunVisibility(float3 positionWS)
{
    return DophlinSunVisibilityAt(positionWS, (int)max(0, ceil(DophlinSunLevelOf(positionWS))));
}

// Surface shadow, offset along the normal by each level's texel size against self-shadowing, and blended into
// the next level over the last fifth of a level so its coarser texels never appear as a seam. 1 when off.
float DophlinSurfaceShadow(float3 positionWS, float3 normalWS)
{
    if (_DophlinSunShadowParams.y < 0.5 || _DophlinSunShadowParams.x < 0.5) return 1;
    float continuous = DophlinSunLevelOf(positionWS);
    int level = (int)max(0, ceil(continuous));
    float blend = saturate((continuous - (level - 0.2)) * 5);
    float shadow = DophlinSunVisibilityAt(positionWS + normalWS * _DophlinSunLevelParams[min(level, DOPHLIN_SUN_MAX_LEVELS - 1)].y, level);
    if (blend > 0)
    {
        int next = min(level + 1, DOPHLIN_SUN_MAX_LEVELS - 1);
        shadow = lerp(shadow, DophlinSunVisibilityAt(positionWS + normalWS * _DophlinSunLevelParams[next].y, level + 1), blend);
    }
    return shadow;
}

#endif
