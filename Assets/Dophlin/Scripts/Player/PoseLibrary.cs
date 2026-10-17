using System;
using System.Collections.Generic;
using UnityEngine;

// Hand-authored poses and the moves that sequence them, played by PosePlayer. Poses are Humanoid muscle values
// (captured from the posed character), so they blend linearly and would carry over to another Humanoid rig.
[CreateAssetMenu(menuName = "Dophlin/Pose Library")]
public sealed class PoseLibrary : ScriptableObject
{
    [Serializable]
    public sealed class Pose
    {
        public string name;
        public Vector3 bodyPosition;
        public Quaternion bodyRotation = Quaternion.identity;
        public float[] muscles;
    }

    [Serializable]
    public struct Key
    {
        public string pose;
        [Tooltip("How long this key lasts: eased towards the next key over it, or held when stepped (s).")]
        public float time;
    }

    [Serializable]
    public sealed class Move
    {
        public string name;
        [Tooltip("Motor actions this move plays for. A move named Land plays on touchdown at low speed; one named Jump (and Jump_B, alternated with it on each take-off) holds its first key until the peak.")]
        public MarioAction[] actions;
        public Key[] keys;
        public bool loop;
        [Tooltip("Hold each key instead of easing to the next.")]
        public bool stepped;
        [Tooltip("Playback rate = forward speed / this (m/s), so feet match the ground; 0 = real time.")]
        public float speedReference;
        [Tooltip("Cross-fade into this move (s).")]
        public float fadeIn = 0.08f;
        public float Duration { get { float d = 0f; foreach (var k in keys) d += Mathf.Max(k.time, 1e-3f); return d; } }
    }

    public List<Pose> poses = new();
    public List<Move> moves = new();

    public Pose Find(string poseName) => poses.Find(p => p.name == poseName);
}
