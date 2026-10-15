# Water rework: to do

## Context
- Water is one closed "Water" object from `Blender/mesa_generator.py` (`add_water`), FBX to Unity URP (Metal). Lakes/rivers at many heights, linked by straight rivers and waterfalls; falls are a slab with a quarter-circle curl, `open_fall_feet` cuts the lake under them. Only UV: `Flow` (meters, falls only).
- Shader `DophlinWater.shader` + `WaterTexel.hlsl` is texel-lit like the land (0.125 m texels; world xz on lakes, `Flow` on falls), fades patterns by texel footprint, steps sun glints. `FoamBand()` exists but nothing feeds it a distance yet.
- Foam style: shore 2 solid + 2–3 broken texels, fall lip 3 solid, landing ring 4–6 broken outward. One near-white foam albedo, lit per texel.

## Constraints
- No tessellation, no low-res rendering, no global TAA, no screen-space dither: every pattern lives on a world/UV texel grid and fades before a texel gets under a pixel.

## Falls that come from somewhere
- [x] Fall attributes (generator: UV maps "Fall", "FallTime"; UV1.y = 1 flags fall geometry), on fall geometry only (lake vertices carry none): UV0 = (`u` meters across, `s` signed meters along the path, 0 at the lip), UV1.x = `τ` travel time from the lip (negative upstream).
- [x] Replace the `Flow` UV and the `ddx/ddy` fall detection with these (flag in UV1.y or a `τ` sentinel); texel grid on (u, s).
- [x] Approach strip ~8 m upstream of the lip (rows of 0.5–1 m), welded to the lake/river surface.
- [x] Shader: faster, stretched, smoother streaks toward the lip (scroll with `τ - time`); hard foam band at the lip; sheet streaks along `u`.

## Shore and landing foam
- [x] Check that water bodies only overlap in XZ at fall slabs. (Seeds 1–4: no up-facing faces overlap anywhere, falls included, because the curl sits exactly over the hole cut by `open_fall_feet`. So the distance texture works without the fallback.)
- [x] Per-tile shore distance texture (RG16, ~0.5 m) from the simplified shore polygons; walls only (not map edges, not fall mouths). (Blender `water_distances()` → mesh property → `WaterDistances{t}.bytes` → `Water Tile {t}.mat` variants of Water.mat.)
- [x] Plunge pool patch replacing the `open_fall_feet` hole, with distance to the impact (foam ring, standing ripples).
- [x] Second channel: distance to the nearest lip, for the calm-to-fast transition outside the fall strip.
- [x] River flow direction (UV2, or per river in the material) for flow-aligned ripples.

## Parabolic lip
- [ ] Replace the quarter-circle with x = v·t, y = -g·t²/2 (~12 rows), detaching from the cliff; `τ` from the same equation.
- [ ] Move the pool patch, impact distance and cut to the new landing point.
- [ ] Decide the sheet's back: slab, or single surface with `Cull Off`.

## Optional
- [ ] Fraying at the bottom: texel-space clip in (u, τ), hashed per cell (any depth pass clips the same way).
- [ ] Thinning as the sheet accelerates.
- [ ] Silhouette wobble by vertex displacement (~600–1000 triangles per fall).
- [ ] Spray/mist at the impact (separate system).

## Pipeline
- [x] Extra UV sets through FBX export and Unity import.
- [x] Vertex Compression off for the TexCoord channels used (half precision breaks `s` and `τ`).
