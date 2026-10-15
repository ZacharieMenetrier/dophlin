using UnityEngine;
using UnityEngine.Rendering;

// Volume override for the physical sky and aerial perspective (PhysicalSkyFeature). Defaults are Earth's
// atmosphere; the multipliers push it out of the real for dreamlike skies.
[System.Serializable, VolumeComponentMenu("Dophlin/Physical Sky")]
public sealed class PhysicalSky : VolumeComponent
{
    public BoolParameter enable = new BoolParameter(false);

    [Header("Planet")]
    [Tooltip("Planet radius (km). Smaller planets curve the horizon.")]
    public MinFloatParameter planetRadius = new MinFloatParameter(6360f, 10f);
    [Tooltip("Thickness of the atmosphere (km).")]
    public MinFloatParameter atmosphereHeight = new MinFloatParameter(100f, 1f);
    [Tooltip("Altitude of the world's origin above the planet's ground (km).")]
    public MinFloatParameter worldAltitude = new MinFloatParameter(1.5f, 0f);
    public ColorParameter groundAlbedo = new ColorParameter(new Color(0.3f, 0.3f, 0.3f), false, false, true);

    [Header("Air")]
    [Tooltip("Multiplier on Earth's Rayleigh scattering: the blue of the sky.")]
    public MinFloatParameter rayleigh = new MinFloatParameter(1f, 0f);
    [Tooltip("Multiplier on Earth's aerosols (Mie): haze and the glow around the sun.")]
    public MinFloatParameter mie = new MinFloatParameter(1f, 0f);
    public ClampedFloatParameter mieAnisotropy = new ClampedFloatParameter(0.8f, 0f, 0.99f);
    [Tooltip("Multiplier on Earth's ozone: the deep blue at twilight.")]
    public MinFloatParameter ozone = new MinFloatParameter(1f, 0f);

    [Header("Look")]
    public MinFloatParameter exposure = new MinFloatParameter(1f, 0f);
    [Tooltip("Sun disk size, relative to the real sun.")]
    public MinFloatParameter sunDiskSize = new MinFloatParameter(4f, 0f);
    public MinFloatParameter sunDiskIntensity = new MinFloatParameter(30f, 0f);
    [Tooltip("Artistic corona around the sun, on top of the physical glow.")]
    public MinFloatParameter sunHalo = new MinFloatParameter(0.6f, 0f);
    [Tooltip("Tightness of the corona: higher is smaller.")]
    public MinFloatParameter sunHaloTightness = new MinFloatParameter(64f, 1f);

    [Tooltip("Multiplier on distances for the aerial perspective: above 1, the island feels larger and hazier.")]
    public MinFloatParameter aerialPerspective = new MinFloatParameter(1f, 0f);

    public bool IsActive() => enable.value;
}
