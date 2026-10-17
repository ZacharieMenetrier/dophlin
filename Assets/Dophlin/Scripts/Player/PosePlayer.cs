using System.Collections.Generic;
using UnityEngine;

// Plays PoseLibrary moves on the Humanoid model from the motor state (the Animator is disabled), sampled at a low
// frame rate for the PS1 look. On top, a procedural layer moves the model root: lean into turns, squash and
// stretch on take-off and landing, the flips' spins. Also captures and applies poses in the
// editor (see PosePlayerEditor).
[RequireComponent(typeof(PlayerController))]
public sealed class PosePlayer : MonoBehaviour
{
    public PoseLibrary library;
    [Tooltip("Humanoid model (its Animator only provides the avatar).")]
    public Animator model;
    [Tooltip("Pose updates per second; 0 = every frame.")]
    public float frameRate = 15f;

    [Header("Lean")]
    [Tooltip("Roll per turn rate at full speed (deg per deg/s).")]
    public float leanPerTurnRate = 0.04f;
    public float maxLean = 20f;
    public float leanSmoothTime = 0.1f;

    [Header("Squash & stretch")]
    public float stretchOnJump = 0.25f, squashOnLand = 0.3f;
    public float squashFrequency = 3f;
    [Range(0f, 1f)] public float squashDamping = 0.3f;

    [Header("Spins")]
    [Tooltip("Height of the rotation centre for flips and tilts (m).")]
    public float pivotHeight = 0.8f;
    public float tripleJumpSpin = 0.6f, backflipSpin = 0.7f, sideFlipSpin = 0.6f;

    PlayerController player;
    HumanPoseHandler handler;
    HumanPose output, from, sample;
    readonly Dictionary<MarioAction, PoseLibrary.Move> byAction = new();
    PoseLibrary.Move current, land, jump, jumpB;
    float moveTime, fadeTime, frameTimer, landHold, lean, leanVelocity, squash, squashVelocity, lastYaw;
    bool wasGrounded = true, altJump;

    HumanPoseHandler Handler => handler ??= new HumanPoseHandler(model.avatar, model.transform);

    void Awake()
    {
        player = GetComponent<PlayerController>();
        if (!model) model = GetComponentInChildren<Animator>();
        model.enabled = false;
        Handler.GetHumanPose(ref output);
        from = output;
        from.muscles = (float[])output.muscles.Clone();
        sample.muscles = new float[output.muscles.Length];
        foreach (var m in library.moves)
        {
            if (m.name == "Land") land = m;
            if (m.name == "Jump") jump = m;
            if (m.name == "Jump_B") jumpB = m;
            foreach (var a in m.actions) byAction[a] = m;
        }
        lastYaw = player.State.yaw;
    }

    void OnDestroy() => handler?.Dispose();

    void LateUpdate()
    {
        MotorState s = player.State;
        float dt = Time.deltaTime;

        // Touchdown at low speed plays the landing move before going back to the action's own.
        if (s.Grounded && !wasGrounded)
        {
            if (land != null && Mathf.Abs(s.forwardSpeed) < 2f && s.action == MarioAction.Walk) landHold = land.Duration;
            squashVelocity -= squashOnLand * Omega(squashFrequency);
        }
        if (!s.Grounded && wasGrounded && s.verticalSpeed > 0f) { squashVelocity += stretchOnJump * Omega(squashFrequency); altJump = !altJump; }
        wasGrounded = s.Grounded;
        landHold = s.Grounded && s.forwardSpeed < 2f ? landHold - dt : 0f;

        var want = landHold > 0f ? land : Pick(s);
        if (want != current)
        {
            from.bodyPosition = output.bodyPosition;
            from.bodyRotation = output.bodyRotation;
            output.muscles.CopyTo(from.muscles, 0);
            current = want;
            moveTime = fadeTime = 0f;
            frameTimer = float.PositiveInfinity; // show the new move's first frame now
        }
        if (current != null)
        {
            // The jump move holds its first key until the peak, so the take-off pose lasts the whole rise.
            if ((current != jump && current != jumpB) || s.verticalSpeed <= 0f) moveTime += dt * (current.speedReference > 0f ? Mathf.Abs(s.forwardSpeed) / current.speedReference : 1f);
            fadeTime += dt;
            frameTimer += dt;
            if (frameRate <= 0f || frameTimer >= 1f / frameRate)
            {
                frameTimer = frameRate <= 0f ? 0f : Mathf.Min(frameTimer - 1f / frameRate, 1f / frameRate);
                Sample(current, moveTime, ref sample);
                Blend(from, sample, current.fadeIn > 0f ? Mathf.Clamp01(fadeTime / current.fadeIn) : 1f, ref output);
                Handler.SetHumanPose(ref output);
            }
        }
        Procedural(s, dt);
    }

    // Successive take-offs alternate between the Jump move and Jump_B, when there is one.
    PoseLibrary.Move Pick(MotorState s)
    {
        var m = byAction.TryGetValue(s.action, out var a) ? a : byAction.GetValueOrDefault(s.Grounded ? MarioAction.Idle : MarioAction.Fall);
        return m == jump && altJump && jumpB != null ? jumpB : m;
    }

    // Pose at time t of a move: each key lasts its time, eased (or held, when stepped) towards the next one.
    void Sample(PoseLibrary.Move m, float t, ref HumanPose result)
    {
        int n = m.keys.Length, i = 0;
        if (m.loop) t = Mathf.Repeat(t, m.Duration);
        while (i < n - 1 && t >= Mathf.Max(m.keys[i].time, 1e-3f)) t -= Mathf.Max(m.keys[i++].time, 1e-3f);
        var a = library.Find(m.keys[i].pose);
        var b = library.Find(m.keys[m.loop ? (i + 1) % n : Mathf.Min(i + 1, n - 1)].pose) ?? a;
        float u = m.stepped ? 0f : Mathf.SmoothStep(0f, 1f, t / Mathf.Max(m.keys[i].time, 1e-3f));
        result.bodyPosition = Vector3.Lerp(a.bodyPosition, b.bodyPosition, u);
        result.bodyRotation = Quaternion.Slerp(a.bodyRotation, b.bodyRotation, u);
        for (int k = 0; k < result.muscles.Length; k++) result.muscles[k] = Mathf.Lerp(a.muscles[k], b.muscles[k], u);
    }

    void Blend(HumanPose a, HumanPose b, float u, ref HumanPose result)
    {
        result.bodyPosition = Vector3.Lerp(a.bodyPosition, b.bodyPosition, u);
        result.bodyRotation = Quaternion.Slerp(a.bodyRotation, b.bodyRotation, u);
        for (int i = 0; i < result.muscles.Length; i++) result.muscles[i] = Mathf.Lerp(a.muscles[i], b.muscles[i], u);
    }

    // Model root offsets: lean, volume-preserving squash, and spins about a pivot at mid-body.
    void Procedural(MotorState s, float dt)
    {
        float yawRate = dt > 0f ? Mathf.DeltaAngle(lastYaw, s.yaw) / dt : 0f;
        lastYaw = s.yaw;
        float speed01 = Mathf.Clamp01(Mathf.Abs(s.forwardSpeed) / player.settings.runSpeed);
        float targetLean = s.Grounded ? Mathf.Clamp(-yawRate * leanPerTurnRate * speed01, -maxLean, maxLean) : 0f;
        lean = Mathf.SmoothDamp(lean, targetLean, ref leanVelocity, leanSmoothTime);

        float w = Omega(squashFrequency);
        squashVelocity += (-w * w * squash - 2f * squashDamping * w * squashVelocity) * dt;
        squash += squashVelocity * dt;

        float t = s.actionTime;
        Quaternion spin = s.action switch
        {
            MarioAction.TripleJump => Quaternion.Euler(360f * Mathf.SmoothStep(0f, 1f, t / tripleJumpSpin), 0f, 0f),
            MarioAction.Backflip => Quaternion.Euler(-360f * Mathf.SmoothStep(0f, 1f, t / backflipSpin), 0f, 0f),
            MarioAction.SideFlip => Quaternion.Euler(360f * Mathf.SmoothStep(0f, 1f, t / sideFlipSpin), 0f, 0f),
            MarioAction.GroundPound => Quaternion.Euler(360f * Mathf.SmoothStep(0f, 1f, t / player.settings.poundHangTime), 0f, 0f),
            _ => Quaternion.identity,
        };
        Quaternion rotation = spin * Quaternion.Euler(0f, 0f, lean);
        Vector3 pivot = Vector3.up * pivotHeight;
        float sy = Mathf.Max(1f + squash, 0.2f);
        model.transform.SetLocalPositionAndRotation(pivot - rotation * pivot, rotation);
        model.transform.localScale = new Vector3(1f / Mathf.Sqrt(sy), sy, 1f / Mathf.Sqrt(sy));
    }

    static float Omega(float hertz) => 2f * Mathf.PI * hertz;

    // --- Editor posing ------------------------------------------------------------------------------------

    // Stores the model's current pose under that name (replacing a pose of the same name).
    public void CapturePose(string poseName)
    {
        HumanPose pose = default;
        Handler.GetHumanPose(ref pose);
        var p = library.Find(poseName);
        if (p == null) library.poses.Add(p = new PoseLibrary.Pose { name = poseName });
        p.bodyPosition = pose.bodyPosition;
        p.bodyRotation = pose.bodyRotation;
        p.muscles = pose.muscles;
    }

    // Puts the model in a stored pose, or the neutral muscle pose when null.
    // Puts the model at time t of a move, stepped at the frame rate like in play (editor preview).
    public void PreviewMove(PoseLibrary.Move m, float t)
    {
        HumanPose pose = default;
        Handler.GetHumanPose(ref pose);
        if (frameRate > 0f) t = Mathf.Floor(t * frameRate) / frameRate;
        Sample(m, t, ref pose);
        Handler.SetHumanPose(ref pose);
    }

    public void ApplyPose(string poseName)
    {
        HumanPose pose = default;
        Handler.GetHumanPose(ref pose);
        var p = poseName != null ? library.Find(poseName) : null;
        if (p != null) { pose.bodyPosition = p.bodyPosition; pose.bodyRotation = p.bodyRotation; pose.muscles = (float[])p.muscles.Clone(); }
        else System.Array.Clear(pose.muscles, 0, pose.muscles.Length);
        Handler.SetHumanPose(ref pose);
    }
}
