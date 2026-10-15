using UnityEngine;
using UnityEngine.InputSystem;

// Floating-capsule character driven only by forces on a dynamic rigidbody: a spring-damper (PD) holds the capsule
// at a fixed height above the ground, another one keeps it upright and turns it towards its movement, and the
// movement force ramps the planar velocity to its target in a fixed time. Velocities are never written directly.
[RequireComponent(typeof(Rigidbody), typeof(CapsuleCollider))]
public sealed class PlayerController : MonoBehaviour
{
    [Header("Input")]
    public InputActionReference move;
    public InputActionReference jump;
    [Tooltip("Movement is relative to this camera's yaw (main camera when empty).")]
    public Transform cameraTransform;

    [Header("Hover")]
    [Tooltip("Gap kept between the bottom of the capsule and the ground (m).")]
    public float hoverHeight = 0.5f;
    [Tooltip("Extra probe length below the hover height: while walking, the player stays magnetised to the ground within it (m).")]
    public float snapDistance = 0.4f;
    [Tooltip("Natural frequency of the height spring (Hz). Higher = stiffer.")]
    public float hoverFrequency = 5f;
    [Tooltip("Damping ratio of the height spring (1 = critically damped, no bounce).")]
    public float hoverDamping = 1f;
    [Tooltip("Max speed at which the spring lifts the player onto higher ground (steps, ledge caught low) (m/s).")]
    public float maxStepUpSpeed = 4f;
    [Tooltip("Radius of the ground probe; smaller than the capsule so it does not catch on walls (m).")]
    public float probeRadius = 0.2f;
    public LayerMask groundMask = ~0;

    [Header("Movement")]
    public float maxSpeed = 6f;
    [Tooltip("Time to reach max speed from rest, and to stop from max speed once the input is released (s).")]
    public float accelerationTime = 0.2f;
    [Tooltip("Fraction of the movement acceleration available in the air.")]
    [Range(0f, 1f)] public float airControl = 0.3f;

    [Header("Jump")]
    [Tooltip("Height of the jump apex above the hover height (m).")]
    public float jumpHeight = 1.5f;
    [Tooltip("Grace time after walking off a ledge during which a jump is still allowed (s).")]
    public float coyoteTime = 0.1f;
    [Tooltip("A jump pressed this long before landing still triggers on landing (s).")]
    public float jumpBuffer = 0.1f;

    [Header("Rotation")]
    [Tooltip("Natural frequency of the upright/facing spring (Hz).")]
    public float turnFrequency = 4f;
    public float turnDamping = 1f;

    public bool IsGrounded { get; private set; }
    public Vector3 GroundNormal { get; private set; } = Vector3.up;
    public bool IsJumping { get; private set; }
    // Live input state (read from the action, not the physics step), independent of the actual velocity.
    public bool HasMoveInput => move != null && move.action.ReadValue<Vector2>().sqrMagnitude > 1e-4f;

    Rigidbody body;
    CapsuleCollider capsule;
    Quaternion targetRotation;
    float lastGroundedTime = float.NegativeInfinity;
    float jumpPressedTime = float.NegativeInfinity;

    void Awake()
    {
        body = GetComponent<Rigidbody>();
        capsule = GetComponent<CapsuleCollider>();
        body.interpolation = RigidbodyInterpolation.Interpolate;
        body.collisionDetectionMode = CollisionDetectionMode.ContinuousDynamic;
        // Rotation is driven by our own spring; the inertia tensor of a 1 m capsule is tiny, so fix it to a
        // sensible value that keeps the torque spring stable.
        body.inertiaTensor = Vector3.one * body.mass * 0.1f;
        body.inertiaTensorRotation = Quaternion.identity;
        targetRotation = Quaternion.Euler(0f, transform.eulerAngles.y, 0f);
        if (cameraTransform == null && Camera.main != null) cameraTransform = Camera.main.transform;
    }

    void OnEnable()
    {
        if (move != null) move.action.Enable();
        if (jump != null) jump.action.Enable();
    }

    // Presses are caught per frame and consumed by the physics step (buffered by jumpBuffer).
    void Update()
    {
        if (jump != null && jump.action.WasPressedThisFrame()) jumpPressedTime = Time.time;
    }

    void FixedUpdate()
    {
        float dt = Time.fixedDeltaTime;
        Vector3 gravity = Physics.gravity;
        Vector3 up = -gravity.normalized;

        // --- Hover spring ---------------------------------------------------------------------------------
        // Distance from the capsule centre to its bottom, and the target distance from the centre to the ground.
        float halfHeight = Mathf.Max(capsule.height * 0.5f, capsule.radius) * transform.lossyScale.y;
        float rideHeight = halfHeight + hoverHeight;
        Vector3 origin = transform.TransformPoint(capsule.center);
        float probeLength = rideHeight + snapDistance - probeRadius;

        bool hasHit = Physics.SphereCast(origin, probeRadius, -up, out RaycastHit hit, probeLength, groundMask,
                                         QueryTriggerInteraction.Ignore);
        float height = hasHit ? hit.distance + probeRadius : float.PositiveInfinity;
        Rigidbody groundBody = hasHit ? hit.rigidbody : null;
        Vector3 groundVelocity = groundBody != null ? groundBody.GetPointVelocity(hit.point) : Vector3.zero;
        float relVel = Vector3.Dot(body.linearVelocity - groundVelocity, up);

        // The spring is off while rising from a jump. Then it only grabs the ground within the hover height when
        // falling (it cushions the landing), and within the longer snap distance when already walking (stairs,
        // slopes), so a fall is never pulled down early.
        if (IsJumping && relVel <= 0f) IsJumping = false;
        bool wasGrounded = IsGrounded;
        IsGrounded = hasHit && !IsJumping && (wasGrounded || height <= rideHeight);
        GroundNormal = IsGrounded ? hit.normal : up;
        if (!IsGrounded) groundVelocity = Vector3.zero;
        if (IsGrounded) lastGroundedTime = Time.time;

        if (IsGrounded)
        {
            // Spring-damper with stiffness and damping derived from frequency/ratio (mass-independent), plus
            // gravity compensation so the rest height is exactly the ride height. Solved implicitly (on the
            // state at the end of the step): an explicit spring blows up once 2*damping*w*dt > 2, i.e. with a
            // stiff spring or a hard landing, and catapults the player. This one is stable at any setting.
            float w = 2f * Mathf.PI * hoverFrequency;
            float k = w * w, c = 2f * hoverDamping * w;
            float x = height - rideHeight;
            float springAccel = (-k * (x + relVel * dt) - c * relVel) / (1f + c * dt + k * dt * dt);
            // Never cross the ride height within one step (no overshoot), and climb onto higher ground at a
            // bounded speed: a ledge caught well below the ride height would otherwise launch the player.
            float maxRise = Mathf.Max(Mathf.Min(-x / dt, maxStepUpSpeed), 0f);
            float newVel = Mathf.Min(relVel + springAccel * dt, maxRise);
            float accel = (newVel - relVel) / dt + gravity.magnitude;
            // Never pull down harder than gravity would: lets the player leave ledges naturally.
            accel = Mathf.Max(accel, 0f);
            Vector3 force = up * (accel * body.mass);
            body.AddForce(force);
            if (groundBody != null) groundBody.AddForceAtPosition(-force, hit.point);
        }

        // --- Jump -----------------------------------------------------------------------------------------
        // Velocity-change impulse that replaces the current vertical speed with the one reaching jumpHeight.
        bool jumpBuffered = Time.time - jumpPressedTime <= jumpBuffer;
        bool canJump = !IsJumping && Time.time - lastGroundedTime <= coyoteTime;
        if (jumpBuffered && canJump)
        {
            float jumpSpeed = Mathf.Sqrt(2f * gravity.magnitude * jumpHeight);
            float currentUp = Vector3.Dot(body.linearVelocity - groundVelocity, up);
            body.AddForce(up * (jumpSpeed - currentUp), ForceMode.VelocityChange);
            IsJumping = true;
            IsGrounded = false;
            jumpPressedTime = float.NegativeInfinity;
            lastGroundedTime = float.NegativeInfinity;
        }

        // --- Movement -------------------------------------------------------------------------------------
        Vector2 input = move != null ? Vector2.ClampMagnitude(move.action.ReadValue<Vector2>(), 1f) : Vector2.zero;
        Vector3 forward = cameraTransform != null ? cameraTransform.forward : transform.forward;
        forward = Vector3.ProjectOnPlane(forward, up).normalized;
        Vector3 right = Vector3.Cross(up, forward);
        Vector3 wish = forward * input.y + right * input.x;

        // Planar velocity relative to the ground, moving along the slope when grounded.
        Vector3 relative = body.linearVelocity - groundVelocity;
        Vector3 planar = Vector3.ProjectOnPlane(relative, up);
        Vector3 targetVel = wish * maxSpeed;
        if (IsGrounded) targetVel = Vector3.ProjectOnPlane(targetVel, GroundNormal).normalized * targetVel.magnitude;
        Vector3 targetPlanar = Vector3.ProjectOnPlane(targetVel, up);

        // Constant acceleration of maxSpeed / accelerationTime: 0 -> max and max -> 0 both take accelerationTime.
        float maxAccel = maxSpeed / Mathf.Max(accelerationTime, 1e-3f) * (IsGrounded ? 1f : airControl);
        Vector3 needed = Vector3.ClampMagnitude((targetPlanar - planar) / dt, maxAccel);
        body.AddForce(needed * body.mass);

        // --- Upright + facing torque ----------------------------------------------------------------------
        if (wish.sqrMagnitude > 1e-4f) targetRotation = Quaternion.LookRotation(Vector3.ProjectOnPlane(wish, up), up);
        Quaternion delta = targetRotation * Quaternion.Inverse(body.rotation);
        if (delta.w < 0f) { delta.x = -delta.x; delta.y = -delta.y; delta.z = -delta.z; delta.w = -delta.w; }
        delta.ToAngleAxis(out float angleDeg, out Vector3 axis);
        if (float.IsFinite(axis.x) && angleDeg > 1e-3f)
        {
            float tw = 2f * Mathf.PI * turnFrequency;
            Vector3 angularAccel = tw * tw * (angleDeg * Mathf.Deg2Rad) * axis.normalized
                                   - 2f * turnDamping * tw * body.angularVelocity;
            body.AddTorque(angularAccel, ForceMode.Acceleration);
        }
        else
        {
            float tw = 2f * Mathf.PI * turnFrequency;
            body.AddTorque(-2f * turnDamping * tw * body.angularVelocity, ForceMode.Acceleration);
        }
    }

    void OnDrawGizmosSelected()
    {
        var c = GetComponent<CapsuleCollider>();
        if (c == null) return;
        Vector3 origin = transform.TransformPoint(c.center);
        float rideHeight = Mathf.Max(c.height * 0.5f, c.radius) * transform.lossyScale.y + hoverHeight;
        Gizmos.color = Color.green;
        Gizmos.DrawLine(origin, origin + Vector3.down * rideHeight);
        Gizmos.color = Color.yellow;
        Gizmos.DrawLine(origin + Vector3.down * rideHeight, origin + Vector3.down * (rideHeight + snapDistance));
    }
}
