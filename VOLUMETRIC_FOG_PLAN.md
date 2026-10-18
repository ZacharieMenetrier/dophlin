# Volumetric fog: plan to make it much cheaper

Handoff for a Claude instance working in this repo. Read `CLAUDE.md` first: for rendering work like this
you **research, present the approach with citations and trade-offs, and wait for the user's go** before
writing code. The user verifies every step in Unity themselves.

## TL;DR

The volumetric height fog (`HeightFogFeature`, `Assets/Dophlin/Shaders/HeightFog.shader`) costs ~36% of the
GPU frame at ground level. Its cost is **not** the shadow samples. It is the two extra full-screen passes
and their traffic: a raymarch pass that writes a 32-bit texture, and a resolve pass that reads it back with
four gathers, re-reads depth, recomputes the fog ray, reads the scene colour and writes a new full-screen colour
texture plus the history.

The plan, in order of value:

1. **Composite by blending (prerequisite, small win).** The fog composite is affine in the scene colour
   (`out = color * A + B`). So the fog passes can blend onto the camera colour (`Blend One SrcAlpha`)
   instead of sampling it and writing a separate full-screen copy.
2. **Single-pass volumetric with quad sharing (the big win).** Raymarch, spatial filter, history reprojection
   and composite all happen in one full-screen pass. The spatial neighbourhood comes from the other three pixels
   of the hardware 2x2 quad, exchanged with fine derivatives (or SM6 quad intrinsics). There is no intermediate
   raw texture, no gathers, and no second pass. The four pixels of a quad take interleaved (stratified) jitter
   offsets, so the quad average is a 4x-sample estimate.
3. **Small ALU trims in the composite.** Share the sky-view UV between the two aerial-perspective lookups.

All three keep the user's constraints: full resolution, effect-local temporal accumulation, crisp
point-filtered texels, no global TAA, no new packages.

## Project context you need

- Unity 6000.4, URP 17.4 Render Graph, Metal on an M1 Pro, but it must run on "any computer".
  Low poly, point-filtered pixel textures, rendered at full screen resolution (PS1 look).
- User preferences, from memory:
  - Noisy effects are sampled at **full resolution** with fewer samples, blue-noise jitter and an effect-local
    history with neighbourhood clamping.
  - No half/quarter-resolution with upsampling: the user tried it and rejected the halos.
  - No URP TAA: it blurs the texels.
  - For low-end machines, keep an analytic fallback rather than a low-res mode. The Analytic quality already
    exists.
- Code style:
  - Sparse comments that say why, with a header per file and per non-obvious function.
  - Compact code, no defensive checks.
  - Units in metres.
  - Match `HeightFog.shader` / `HeightFogFeature.cs`.
- World: a ~1.4 km floating island growing to ~6 km. Horizon views from summits matter, so the fog must
  hold up over kilometres.

### Files

- `Assets/Dophlin/Scripts/Rendering/HeightFogFeature.cs`: the renderer feature. `SunShadowPass` updates
  and binds the cached sun shadow clipmap. `FogPass` records the Analytic pass, or Raymarch + Resolve.
  `FogUniforms` packs the fog profile; `CameraState` holds the per-camera history ping-pong.
- `Assets/Dophlin/Shaders/HeightFog.shader`: the passes. 0 Analytic, 1 Raymarch, 2 Resolve.
- `Assets/Dophlin/Shaders/HeightFog.hlsl`:
  - The closed-form fog: `FogG`, `FogGInverse`, `FogOpticalDepth`, `FogDistanceAt`, `FogMedianDistance`.
  - The phase model: `FogPhaseOrders`, `FogSunOrders`.
  - `HeightFogComposite`, the function step 1 changes.
- `Assets/Dophlin/Shaders/SunShadow.hlsl`: clipmap sampling (`DophlinSunSample`, hardware comparison).
- `Assets/Dophlin/Shaders/PhysicalSky.hlsl`: `SkyAerialPerspective`, `SkyViewUV`, `SkyLightViewCos`
  (step 3).

### State of the code (2026-10-18, uncommitted at the time of writing)

- The fog samples the camera's **depth attachment directly**: `resources.activeDepthTexture`, bound as
  `_CameraDepthTexture` through the property block. URP no longer copies depth. MSAA falls back to the copy.
- `FogPass` sets `requiresIntermediateTexture = true`. Without it, cameras rendering into a RenderTexture get no
  intermediate colour texture, and the pass's `isActiveTargetBackBuffer` early-out silently skips the fog.
  Keep this.
- URP realtime shadows are off (`PC_RPAsset`), and the shaders no longer have shadow variants.

## How the volumetric fog works now

Per camera and per frame, at full resolution:

**Raymarch (pass 1)** writes `_VolRaw`, `R32_UInt`.

- `GetFogRay(uv)`: samples depth, rebuilds the world ray, and gets the transmittance `T` in closed form.
- `MedianDistance`: where the fog reaches half its opacity.
- Up to `samples` (8) sun-visibility samples, placed at equal steps of fog opacity with blue-noise + golden-ratio
  jitter. Each sample costs a `log`, a `FogGInverse` and one clipmap comparison sample; it walks the clipmap levels.
- Output: visibility and median distance, packed as two halves in one uint.

**Resolve (pass 2)** writes the fog colour into a new `_HeightFogColor` (MRT 0) and the history (MRT 1,
`R32_UInt`, ping-pong).

- Reads the scene colour (`_BlitTexture`) and depth again, and recomputes `GetFogRay`.
- Four `GatherRed` cover a 3x3 window of `_VolRaw`: the mean and variance for the clamp, and a binomial,
  median-distance-weighted estimate as "current".
- Reprojects the fog's median point with last frame's view-projection. One `GatherRed` of the history,
  bilinear weights, rejection by median distance, clamp to `current ± spread`, then `lerp` by `temporalBlend`
  (0.1).
- `HeightFogComposite(color, dir, dist, T, visibility, median, medianY, sky)`.
- `resources.cameraColor = target`.

**Analytic (pass 0)**: `GetFogRay` + median + `HeightFogComposite` with visibility 1, into a new texture.

## Where the time goes (measured)

Measurements were taken on the M1 Pro, plugged in, through `RenderPipeline.SubmitRenderRequest` at 5120x2880
into a BGRA8 target, interleaved over three rounds (the method is in Claude's project memory,
`gpu-benchmark-method`).

| Player view, frame at 5K | ms |
|---|---|
| Baseline (volumetric, 8 samples) | 13.7 |
| Analytic quality | 8.8 |
| Volumetric with 4 samples | 13.1 |
| Clipmap surface shadows off | 12.4 |

From the summit the baseline is 10.2 ms and Analytic 8.3 ms.

- **Volumetric costs ~4.9 ms over Analytic at ground level (36% of the frame).** The camera sits inside the
  fog there, so no pixel takes the cheap path.
- Halving the samples saves only ~0.5 ms. So roughly 1 ms is the sample loop, and **~4 ms is fixed per-pixel
  cost**:
  - the extra full-screen pass;
  - re-reading depth and recomputing `GetFogRay` / median;
  - the 32-bit raw write and its four gathers;
  - the separate colour target.
- Scaled to the native 3024x1730 game view, the GPU frame is ~4.8 ms and the volumetric fog ~1.7 ms of it.
  Weaker GPUs scale this up.

The isolated numbers I took for each pass were throttled (battery) and are not trustworthy, so use only the
table above.

## The plan

### Step 1: composite by blending onto the camera colour

`HeightFogComposite` (HeightFog.hlsl) is affine in `color`:

```
fog   = (ambient + sun * phase * FogSunOrders(weights, medianY) * visibility) * (1 - T)
no physical sky:          out = color * T                 + fog
physical sky, sky pixel:  out = color * T                 + fog * front.a + front.rgb * (1 - T)
physical sky, surface:    out = color * (air.a * T)       + air.rgb * T + fog * front.a + front.rgb * (1 - T)
      (front = SkyAerialPerspective(dir, median), air = SkyAerialPerspective(dir, dist))
```

So:

- Return `half4(B, A)` from a variant of the composite, e.g. `HeightFogCompositeTerms`. Keep
  `ApplyHeightFog` for the transparent shaders (clouds), which fog themselves.
- Blend it with `Blend One SrcAlpha` onto `resources.activeColorTexture`, attached with read-write access.
  The source alpha is the shader's output, so the R11G11B10 colour target having no alpha channel doesn't matter.
- Stop sampling `_BlitTexture`. Stop creating `_HeightFogColor` and reassigning `resources.cameraColor`.
- Resolve MRT: set per-target blend states, `Blend 0 One SrcAlpha` and `Blend 1 Off`. The uint history target
  must not blend.
- Debug views write `half4(debugColor, 0)`, so they replace the colour.

Value: modest on its own. On tile-based GPUs a blended load/store moves about as much data as sample + write.
It does drop a full-screen allocation and lets Render Graph merge the fog pass with the transparent pass that
follows. Its main purpose is to make step 2 a single pass that never reads the scene colour.

### Step 2: single-pass volumetric with quad sharing (the big gain)

Fold Raymarch and Resolve into one pass. The 3x3 gather window becomes the 2x2 hardware quad.

1. **Ray and median, once.** Call `GetFogRay` and `MedianDistance` once per pixel. Don't return early before
   the exchange: compute everything, then pick the result.
2. **Stratified jitter across the quad.**
   - Each pixel's lane index `q = (x & 1) + 2 * (y & 1)` offsets its blue-noise jitter by `q / 4` of one
     sample's opacity share.
   - Together the four pixels place `4 * samples` stratified samples along nearly the same ray. This is
     Keller & Heidrich's interleaved sampling (EGWR 2001).
   - Keep the per-frame golden-ratio rotation for the temporal side.
   - Keep the existing per-pixel adaptive count (`ceil(samples * opacity)`), but make the loop bound
     quad-uniform: the max over the quad, obtainable through the same exchange, or simply `samples`. That keeps
     derivatives valid.
3. **Quad exchange.**
   - Fine derivatives return the difference between the two pixels of a row or column of the quad.
     Neighbour across x: `vx = v + ddx_fine(v) * (x odd ? -1 : 1)`. Across y: likewise with `ddy_fine`.
     Diagonal: the x-exchange applied to `vy`.
   - Exchange both the visibility and the median distance.
   - This needs **uniform control flow** at the exchange (no `discard`, no early `return` above it). A
     full-screen triangle has no partial quads.
   - Alternative: SM6 `QuadReadAcrossX/Y/Diagonal` (Microsoft wave intrinsics). In Unity that needs DXC
     (`#pragma use_dxc`) and the matching `#pragma require`. Research whether Unity 6.4 supports it on Metal
     and on low-end targets.
   - **Check that `ddx_fine` really is per-row on Metal.** Unity's HLSL to MSL conversion maps it to `dfdx`. If
     the hardware gives coarse derivatives, the x-exchange is wrong on odd rows. A debug view that shows
     `abs(vx - trueNeighbour)` against a two-pass reference settles it.
4. **Current estimate and clamp from the quad.**
   - Mean and variance come from the four values.
   - The current estimate weights the own pixel above its neighbours (e.g. 2:1:1:0.5 for own, the two edge
     neighbours, and the diagonal), times the existing median-distance weight. Neighbours across a silhouette
     drop out, and the result is not identical over the quad.
   - Retune the `spread` formula (currently written for a 9-tap binomial):
     `0.375 * sigma * clampWidth + 0.19 / sqrt(samples)`.
5. **History as today.** Reproject the median point, one `GatherRed` of the previous history, distance
   rejection, clamp, `lerp`. Write the packed history to MRT 1. Composite with step 1's blend into MRT 0.
6. **C# changes.** `FogPass` records one raster pass instead of two:
   - `_VolRaw`, `rayProps` and the second property block go away;
   - the history ping-pong and `CameraState` stay;
   - keep the debug views (`RawVisibility` becomes the pixel's own visibility before filtering).

Why this is the big one: it removes, per pixel:

- a full-screen pass launch;
- the second depth read and `GetFogRay` / median recomputation;
- the 32-bit raw write;
- four gathers;
- the scene-colour read (step 1).

What remains is the sample loop (~1 ms of the 4.9 at 5K), one history gather and the history write.

### Step 3: ALU trims in the composite

- `HeightFogComposite` calls `SkyAerialPerspective` twice with the same `dir`. Each call recomputes
  `SkyViewUV` (two `acos`, `sqrt`) and `SkyLightViewCos`. Split out a function that takes a precomputed
  `(x, v)` and only redoes the distance slice.
- `FogPhaseOrders` evaluates three Henyey-Greenstein lobes with `rsqrt`. That's fine, but it's per pixel twice
  today (analytic and resolve); after step 2 it runs once.

## Trade-offs and risks to present to the user

- **2x2 structure.** A quad-wide filter can leave faint 2x2 patterns in fog shadow shafts when the camera is
  still. The own-pixel weighting and per-frame jitter rotation mitigate it, and the history averages over
  frames. Compare against the current 3x3 window. If it shows, a fallback is to keep the two-pass layout but
  slim the raw texture (e.g. visibility only in R16, with the median distance recomputed from a depth gather).
- **Noise versus the 3x3 window.** The 3x3 binomial averages ~7 pixels × 8 samples. The quad gives 4 pixels ×
  8 stratified samples. Stratification makes up part of the difference; expect slightly more temporal noise in
  motion, controlled by `clampWidth` and `temporalBlend`.
- **Derivative exchange portability.** Fine derivatives are SM5-level and run everywhere ("any computer"). Quad
  intrinsics are cleaner but need DXC and newer hardware. Prefer derivatives, with a correctness check on Metal.
- **Analytic quality** benefits from step 1 too and stays the low-end fallback.
- Rejected directions: lower-resolution raymarch with upsampling, URP TAA, froxel/compute volumes (the fog is
  height-only and closed-form, so a froxel grid adds memory and aliasing for no gain here), new packages.

## References to research and cite when presenting

- Keller, Heidrich, *Interleaved Sampling*, EGWR 2001: stratifying samples across neighbouring pixels.
- Karis, *High Quality Temporal Supersampling*, SIGGRAPH 2014 Advances: neighbourhood clamping.
- Salvi, *An Excursion in Temporal Supersampling*, GDC 2016: variance-based clipping, i.e. the mean and
  variance clamp used here.
- Microsoft, HLSL Shader Model 6 wave intrinsics, `QuadReadAcrossX/Y/Diagonal`.
- Hillaire, *A Scalable and Production Ready Sky and Atmosphere Rendering Technique*, EGSR 2020: already
  used for the aerial perspective.
- Look for recent (2023-2026) write-ups on quad-level sharing via derivatives and on single-pass stochastic
  volumetrics, and on the Smolder volumetrics talk (IO Interactive, SIGGRAPH 2026) that the user referenced
  before.

## Workflow for the next instance

1. Read the files above and confirm the current state (step 1 of "State of the code").
2. Research, then present steps 1-3 with their trade-offs and citations. **Wait for the go.**
3. Implement step 1, then step 2, each as a self-contained change the user can try in Play mode (they press
   Play and judge). Step 3 can ride along with step 2.
4. Don't touch generated assets (models, `SampleScene.unity`), `Blender/*.py` or third-party folders.
