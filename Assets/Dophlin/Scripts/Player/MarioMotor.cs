using System;
using UnityEngine;
using static MarioAction;

// Mario 64-style character motor, written clean-room from public descriptions of how the moves behave, not from
// the game's code. It is a pure step function over a small state struct (no Rigidbody, no simulation), so a tick
// can be replayed for prediction and the state sent over the network as is. Motion is a facing yaw plus a forward
// speed (turning and skids come from that), moved in quarter steps: walls push out horizontally, the floor is a ray
// under the feet, ceilings stop the rise.

public enum MarioAction : byte
{
    // Grounded (kept first: MotorState.Grounded relies on the order).
    Idle, Walk, Skid, Crouch, CrouchSlide, SteepSlide, GroundPoundLand,
    // Airborne.
    Jump, DoubleJump, TripleJump, Backflip, SideFlip, LongJump, Fall, WallContact, WallKick, GroundPound,
}

// One tick of input. Move is in world space (x, z), camera already applied, magnitude 0..1.
public struct InputFrame
{
    public Vector2 move;
    public bool jumpHeld, jumpPressed, crouchHeld, crouchPressed, attackPressed;
}

public struct MotorState
{
    public Vector3 position;    // feet
    public float yaw;           // facing, degrees
    public float forwardSpeed;  // along the facing (m/s), negative = backwards
    public float verticalSpeed; // airborne only (m/s)
    public MarioAction action;
    public float actionTime;    // time in the current action (s)
    public float landTime;      // time since the last landing, for the jump combo (s)
    public byte comboJump;      // combo jump a quick re-jump gives: 0 single, 1 double, 2 triple
    public float jumpBuffer;    // time a jump press stays valid (s)
    public bool walkedOff;      // airborne by walking off a ledge (coyote jump allowed)
    public bool jumpCut;        // the rise was already shortened by releasing jump
    public Vector3 floorNormal;
    public Vector3 wallNormal;  // horizontal
    public readonly bool Grounded => action <= GroundPoundLand;
}

[Serializable]
public sealed class MotorSettings
{
    [Header("Shape")]
    public float radius = 0.3f;
    public float height = 1.6f;
    [Tooltip("Ledges lower than this are stepped onto, not walls (m).")]
    public float stepHeight = 0.35f;
    [Tooltip("While walking, the feet stay on a floor dropping away by up to this per quarter step (m).")]
    public float snapDistance = 0.4f;
    [Tooltip("Floors whose normal.y is below this are too steep and slide.")]
    [Range(0f, 1f)] public float walkableNormalY = 0.6f;
    public LayerMask mask = ~0;

    [Header("Ground")]
    public float runSpeed = 7f;
    public float acceleration = 14f, deceleration = 28f;
    [Tooltip("Turn rate standing still and at full speed (deg/s): fast pivots, wide turns when running.")]
    public float turnRateSlow = 1080f, turnRateFast = 300f;
    [Tooltip("At over half speed, a stick this far from the facing starts a skid (deg).")]
    public float skidAngle = 120f;
    public float skidDeceleration = 30f;
    public float crouchSlideDeceleration = 10f;
    [Tooltip("Downhill acceleration on too-steep floors, scaled by the slope's steepness (m/s²).")]
    public float slopeAcceleration = 20f;

    [Header("Air")]
    public float gravity = 32f, maxFallSpeed = 30f;
    public float airAcceleration = 6f, airTurnRate = 150f;

    [Header("Jumps (take-off vertical speeds, m/s)")]
    public float jump = 10f, doubleJump = 12.5f, tripleJump = 15.5f;
    [Tooltip("Jumping again within this time after a landing chains the combo (s).")]
    public float comboWindow = 0.2f;
    public float tripleJumpMinSpeed = 5.5f;
    [Tooltip("Releasing jump while rising multiplies the vertical speed by this (single and double jumps).")]
    [Range(0f, 1f)] public float jumpCut = 0.5f;
    public float jumpBuffer = 0.1f, coyoteTime = 0.08f;
    public float backflip = 16f, backflipSpeed = -3f;
    public float sideFlip = 14.5f, sideFlipSpeed = 3f;
    [Tooltip("Long jump: crouch while running, then jump. The forward speed is boosted, up to a cap.")]
    public float longJump = 8f, longJumpBoost = 1.5f, longJumpMaxSpeed = 15f, longJumpMinSpeed = 3f;

    [Header("Wall kick")]
    [Tooltip("Hitting a wall head-on faster than this freezes against it for the kick window, then bonks.")]
    public float wallKickMinSpeed = 3f;
    public float wallKickWindow = 0.15f, wallKick = 13f, wallKickSpeed = 6f;

    [Header("Ground pound")]
    public float poundHangTime = 0.3f, poundSpeed = 30f, poundLandTime = 0.3f;
}

public sealed class MarioMotor
{
    const int QuarterSteps = 4;
    readonly MotorSettings s;
    readonly CapsuleCollider body; // wall-test shape, from step height to the top of the head
    readonly Collider[] overlaps = new Collider[16];
    readonly RaycastHit[] hits = new RaycastHit[8];

    public MarioMotor(MotorSettings settings, CapsuleCollider body) { s = settings; this.body = body; }

    public void Step(ref MotorState m, in InputFrame input, float dt)
    {
        m.actionTime += dt;
        m.landTime += dt;
        m.jumpBuffer = input.jumpPressed ? s.jumpBuffer : Mathf.Max(m.jumpBuffer - dt, 0f);
        float stick = Mathf.Min(input.move.magnitude, 1f);
        float stickYaw = Mathf.Atan2(input.move.x, input.move.y) * Mathf.Rad2Deg;
        if (m.Grounded) Ground(ref m, input, stick, stickYaw, dt); else Air(ref m, input, stick, stickYaw, dt);
        Move(ref m, dt);
    }

    // --- Actions ------------------------------------------------------------------------------------------

    void Ground(ref MotorState m, in InputFrame input, float stick, float stickYaw, float dt)
    {
        if (m.floorNormal.y < s.walkableNormalY && m.action != SteepSlide) EnterSteepSlide(ref m);
        switch (m.action)
        {
            case Idle: case Walk:
                if (TakeJump(ref m)) { GroundJump(ref m); return; }
                if (input.crouchHeld) { Set(ref m, m.forwardSpeed > s.longJumpMinSpeed ? CrouchSlide : Crouch); return; }
                if (stick > 0.1f && m.forwardSpeed > 0.5f * s.runSpeed && Mathf.Abs(Mathf.DeltaAngle(m.yaw, stickYaw)) > s.skidAngle) { Set(ref m, Skid); return; }
                float speed01 = Mathf.Clamp01(m.forwardSpeed / s.runSpeed);
                if (stick > 0.1f) m.yaw = Mathf.MoveTowardsAngle(m.yaw, stickYaw, Mathf.Lerp(s.turnRateSlow, s.turnRateFast, speed01) * dt);
                float target = stick * s.runSpeed;
                m.forwardSpeed = Mathf.MoveTowards(m.forwardSpeed, target, (target > m.forwardSpeed ? s.acceleration : s.deceleration) * dt);
                MarioAction moving = stick > 0.1f || m.forwardSpeed != 0f ? Walk : Idle;
                if (m.action != moving) Set(ref m, moving);
                break;
            case Skid:
                // Jumping out of a skid is the side flip, towards the stick.
                if (TakeJump(ref m)) { if (stick > 0.1f) m.yaw = stickYaw; Launch(ref m, SideFlip, s.sideFlip, s.sideFlipSpeed); return; }
                m.forwardSpeed = Mathf.MoveTowards(m.forwardSpeed, 0f, s.skidDeceleration * dt);
                if (m.forwardSpeed == 0f) { if (stick > 0.1f) m.yaw = stickYaw; Set(ref m, Walk); }
                break;
            case Crouch:
                if (TakeJump(ref m)) { Launch(ref m, Backflip, s.backflip, s.backflipSpeed); return; }
                m.forwardSpeed = Mathf.MoveTowards(m.forwardSpeed, 0f, s.deceleration * dt);
                if (!input.crouchHeld) Set(ref m, Idle);
                break;
            case CrouchSlide:
                if (TakeJump(ref m)) { Launch(ref m, LongJump, s.longJump, Mathf.Min(m.forwardSpeed * s.longJumpBoost, s.longJumpMaxSpeed)); return; }
                m.forwardSpeed = Mathf.MoveTowards(m.forwardSpeed, 0f, s.crouchSlideDeceleration * dt);
                if (m.forwardSpeed < 0.5f * s.longJumpMinSpeed) Set(ref m, input.crouchHeld ? Crouch : Walk);
                break;
            case SteepSlide:
                if (TakeJump(ref m)) { Launch(ref m, Jump, s.jump, m.forwardSpeed); return; }
                if (m.floorNormal.y >= s.walkableNormalY) { Set(ref m, Walk); break; }
                m.yaw = DownhillYaw(m.floorNormal);
                m.forwardSpeed += s.slopeAcceleration * Mathf.Sqrt(1f - m.floorNormal.y * m.floorNormal.y) * dt;
                break;
            case GroundPoundLand:
                m.forwardSpeed = 0f;
                if (m.actionTime > s.poundLandTime) Set(ref m, Idle);
                break;
        }
    }

    // Single, double or triple jump: a quick re-jump after landing from the previous one chains the combo.
    void GroundJump(ref MotorState m)
    {
        int combo = m.landTime <= s.comboWindow && m.forwardSpeed > 1f ? m.comboJump : 0;
        if (combo == 2 && m.forwardSpeed < s.tripleJumpMinSpeed) combo = 1;
        Launch(ref m, combo == 0 ? Jump : combo == 1 ? DoubleJump : TripleJump, combo == 0 ? s.jump : combo == 1 ? s.doubleJump : s.tripleJump, m.forwardSpeed);
    }

    // Keeps the part of the speed already going downhill, and faces downhill.
    void EnterSteepSlide(ref MotorState m)
    {
        float downhill = DownhillYaw(m.floorNormal);
        m.forwardSpeed = Mathf.Max(m.forwardSpeed * Mathf.Cos(Mathf.DeltaAngle(m.yaw, downhill) * Mathf.Deg2Rad), 0f);
        m.yaw = downhill;
        Set(ref m, SteepSlide);
    }

    void Air(ref MotorState m, in InputFrame input, float stick, float stickYaw, float dt)
    {
        switch (m.action)
        {
            case WallContact:
                // Frozen against the wall: jump in the window kicks off it, mirrored, otherwise bonk and fall back.
                if (TakeJump(ref m))
                {
                    Vector3 f = Vector3.Reflect(Facing(m.yaw), m.wallNormal);
                    m.yaw = Mathf.Atan2(f.x, f.z) * Mathf.Rad2Deg;
                    Launch(ref m, WallKick, s.wallKick, s.wallKickSpeed);
                }
                else if (m.actionTime > s.wallKickWindow) { m.forwardSpeed = -2f; Set(ref m, Fall); }
                return;
            case GroundPound:
                // Hangs in the air while flipping, then drops straight down.
                m.forwardSpeed = 0f;
                m.verticalSpeed = m.actionTime < s.poundHangTime ? 0f : -s.poundSpeed;
                return;
        }
        if (m.action == Fall && m.walkedOff && m.actionTime <= s.coyoteTime && TakeJump(ref m)) { GroundJump(ref m); return; }
        if (input.crouchPressed) { m.forwardSpeed = m.verticalSpeed = 0f; Set(ref m, GroundPound); return; }

        if (!input.jumpHeld && !m.jumpCut && m.verticalSpeed > 0f && m.action is Jump or DoubleJump) { m.verticalSpeed *= s.jumpCut; m.jumpCut = true; }

        // Steering: the facing turns slowly, and the stick along the facing speeds up or brakes, never past what
        // it asks for (a long jump keeps its speed while the stick is held forward).
        if (stick > 0.1f && m.action != Backflip) m.yaw = Mathf.MoveTowardsAngle(m.yaw, stickYaw, s.airTurnRate * dt);
        float along = stick * Mathf.Cos(Mathf.DeltaAngle(m.yaw, stickYaw) * Mathf.Deg2Rad), target = along * s.runSpeed;
        if (along > 0f ? m.forwardSpeed < target : m.forwardSpeed > target)
            m.forwardSpeed = Mathf.MoveTowards(m.forwardSpeed, target, s.airAcceleration * Mathf.Abs(along) * dt);

        m.verticalSpeed = Mathf.Max(m.verticalSpeed - s.gravity * dt, -s.maxFallSpeed);
    }

    // --- Collision ----------------------------------------------------------------------------------------

    void Move(ref MotorState m, float dt)
    {
        float h = dt / QuarterSteps;
        for (int i = 0; i < QuarterSteps; i++)
        {
            Vector3 velocity = Facing(m.yaw) * m.forwardSpeed;
            velocity.y = m.Grounded ? 0f : m.verticalSpeed;
            m.position += velocity * h;
            PushOutOfWalls(ref m);
            if (m.Grounded) SnapToFloor(ref m);
            else if (m.verticalSpeed <= 0f) TryLand(ref m);
        }
    }

    // Resolves overlaps of the wall shape. Walls push horizontally only (so slopes and steps are left to the
    // floor ray); surfaces facing down are ceilings and stop the rise.
    void PushOutOfWalls(ref MotorState m)
    {
        for (int iteration = 0; iteration < 3; iteration++)
        {
            Vector3 a = m.position + Vector3.up * (s.stepHeight + s.radius), b = m.position + Vector3.up * (s.height - s.radius);
            int n = Physics.OverlapCapsuleNonAlloc(a, b, s.radius, overlaps, s.mask, QueryTriggerInteraction.Ignore);
            bool pushed = false;
            for (int i = 0; i < n; i++)
            {
                Collider c = overlaps[i];
                if (c == body || !Physics.ComputePenetration(body, m.position, Quaternion.identity, c, c.transform.position, c.transform.rotation, out Vector3 dir, out float dist)) continue;
                pushed = true;
                if (dir.y < -0.7f) { m.position += dir * dist; m.verticalSpeed = Mathf.Min(m.verticalSpeed, 0f); continue; }
                if (dir.y > 0.7f) { m.position += dir * dist; continue; }
                Vector3 flat = new(dir.x, 0f, dir.z);
                float len = flat.magnitude;
                flat /= len;
                m.position += flat * Mathf.Min(dist / len, s.radius);
                HitWall(ref m, flat);
            }
            if (!pushed) break;
        }
    }

    // Airborne and fast into a wall head-on: freeze against it for the wall kick window.
    void HitWall(ref MotorState m, Vector3 normal)
    {
        m.wallNormal = normal;
        if (m.Grounded || m.action is WallContact or GroundPound || m.forwardSpeed < s.wallKickMinSpeed || Vector3.Dot(Facing(m.yaw), normal) > -0.7f) return;
        m.forwardSpeed = m.verticalSpeed = 0f;
        Set(ref m, WallContact);
    }

    void SnapToFloor(ref MotorState m)
    {
        if (Floor(m.position, s.stepHeight + s.snapDistance, out RaycastHit hit)) { m.position.y = hit.point.y; m.floorNormal = hit.normal; return; }
        m.verticalSpeed = 0f;
        m.walkedOff = true;
        Set(ref m, Fall);
    }

    // Lands when the feet sink below a floor (within step height, which also pops the player onto ledges).
    void TryLand(ref MotorState m)
    {
        if (!Floor(m.position, s.stepHeight, out RaycastHit hit)) return;
        MarioAction from = m.action;
        m.position.y = hit.point.y;
        m.floorNormal = hit.normal;
        m.verticalSpeed = 0f;
        m.landTime = 0f;
        m.comboJump = (byte)(from == Jump ? 1 : from == DoubleJump ? 2 : 0);
        if (from == Backflip) m.forwardSpeed = 0f;
        Set(ref m, from == GroundPound ? GroundPoundLand : Walk);
    }

    // Nearest floor under the feet, from step height above them down `distance`, ignoring the player itself.
    bool Floor(Vector3 feet, float distance, out RaycastHit floor)
    {
        int n = Physics.RaycastNonAlloc(feet + Vector3.up * s.stepHeight, Vector3.down, hits, distance, s.mask, QueryTriggerInteraction.Ignore);
        floor = default;
        float best = float.PositiveInfinity;
        for (int i = 0; i < n; i++)
            if (hits[i].collider != body && hits[i].distance < best) { best = hits[i].distance; floor = hits[i]; }
        return best < float.PositiveInfinity;
    }

    // --- Helpers ------------------------------------------------------------------------------------------

    bool TakeJump(ref MotorState m)
    {
        if (m.jumpBuffer <= 0f) return false;
        m.jumpBuffer = 0f;
        return true;
    }

    static void Launch(ref MotorState m, MarioAction action, float verticalSpeed, float forwardSpeed)
    {
        m.verticalSpeed = verticalSpeed;
        m.forwardSpeed = forwardSpeed;
        m.jumpCut = m.walkedOff = false;
        Set(ref m, action);
    }

    static void Set(ref MotorState m, MarioAction action) { m.action = action; m.actionTime = 0f; }
    static Vector3 Facing(float yaw) => Quaternion.Euler(0f, yaw, 0f) * Vector3.forward;
    static float DownhillYaw(Vector3 normal) => Mathf.Atan2(normal.x, normal.z) * Mathf.Rad2Deg;
}
