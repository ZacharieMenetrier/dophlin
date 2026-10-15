using System.Collections.Generic;
using UnityEngine;

// Soft round shadow on the ground under a character, in place of its cast shadow (BlobShadowFeature uploads it, Dophlin/Atlas draws it).
// The transform is the character's feet. Turn the character's own shadow casting off.
[ExecuteAlways]
public class BlobShadow : MonoBehaviour
{
    public static readonly List<BlobShadow> Active = new List<BlobShadow>();

    [Tooltip("Radius of the disc (m).")]
    public float radius = 0.45f;
    [Tooltip("Share of the sun removed at the centre: 1 is as dark as the world's own shadows.")]
    [Range(0f, 1f)] public float strength = 1f;
    [Tooltip("Soft edge, as a share of the radius.")]
    [Range(0.01f, 1f)] public float softness = 0.6f;
    [Tooltip("The blob is at full strength down to this distance below the feet (m), when jumping or over a drop.")]
    public float fadeStart = 10f;
    [Tooltip("The blob is gone at this distance below the feet (m).")]
    public float fadeDepth = 15f;
    [Tooltip("Surfaces up to this height above the feet are darkened (m).")]
    public float heightAbove = 0.3f;

    void OnEnable() => Active.Add(this);
    void OnDisable() => Active.Remove(this);

    void OnDrawGizmosSelected()
    {
        Gizmos.color = new Color(0, 0, 0, 0.5f);
        Gizmos.DrawWireSphere(transform.position, radius);
    }
}
