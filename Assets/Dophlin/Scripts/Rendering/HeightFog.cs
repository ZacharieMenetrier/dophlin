using UnityEngine;
using UnityEngine.Rendering;

// Volume override for the height fog (HeightFogFeature): a low fog layer plus an optional haze above it, both
// uniform horizontally, lit by an ambient colour and by the sun. Both densities at 0 turn it off.
[System.Serializable, VolumeComponentMenu("Dophlin/Height Fog")]
public sealed class HeightFog : VolumeComponent
{
    [Header("Fog layer")]
    [Tooltip("World height where the fog ends (m).")]
    public FloatParameter top = new FloatParameter(6f);
    [Tooltip("Thickness of the soft fade below the top (m).")]
    public MinFloatParameter softness = new MinFloatParameter(4f, 0.01f);
    [Tooltip("Extinction inside the layer (per m).")]
    public MinFloatParameter density = new MinFloatParameter(0f, 0f);

    [Header("Haze above")]
    [Tooltip("Thin haze that makes sun shafts visible above the fog layer (per m).")]
    public MinFloatParameter hazeDensity = new MinFloatParameter(0f, 0f);
    public FloatParameter hazeTop = new FloatParameter(60f);
    public MinFloatParameter hazeSoftness = new MinFloatParameter(60f, 0.01f);

    [Header("Light")]
    [Tooltip("Ambient light scattered by the fog: its colour in shadow (without the physical sky).")]
    public ColorParameter color = new ColorParameter(new Color(0.72f, 0.76f, 0.82f), true, false, true);
    [Tooltip("With the physical sky active, how much of the fog's ambient light comes from the sky instead of the colour above.")]
    public ClampedFloatParameter skyColors = new ClampedFloatParameter(1f, 0f, 1f);
    [Tooltip("Multiplier on the sun light scattered by the fog.")]
    public MinFloatParameter sunScattering = new MinFloatParameter(1f, 0f);
    [Tooltip("How tightly light scatters forward: glow around the sun and brighter shafts towards it.")]
    public ClampedFloatParameter anisotropy = new ClampedFloatParameter(0.6f, 0f, 0.95f);
    [Tooltip("Share of a backward lobe: shafts stay visible with the sun behind the camera.")]
    public ClampedFloatParameter backScatter = new ClampedFloatParameter(0.15f, 0f, 1f);
    public ClampedFloatParameter backAnisotropy = new ClampedFloatParameter(0.3f, 0f, 0.95f);
    [Tooltip("Approximate multiple scattering: softer, brighter fog deep inside the layer.")]
    public ClampedFloatParameter multipleScattering = new ClampedFloatParameter(0.5f, 0f, 1f);
    [Tooltip("How much the fog dims sunlight on its way down through the layer (1 = physical).")]
    public MinFloatParameter sunExtinction = new MinFloatParameter(1f, 0f);

    public bool IsActive() => density.value > 0f || hazeDensity.value > 0f;
}
