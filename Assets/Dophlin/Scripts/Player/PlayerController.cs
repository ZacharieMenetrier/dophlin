using UnityEngine;
using UnityEngine.InputSystem;

// Local player: reads input, ticks the MarioMotor at a fixed rate and renders the transform between the last two
// ticks. The capsule collider is only the motor's wall-test shape (and what other queries see of the player).
[RequireComponent(typeof(CapsuleCollider))]
public sealed class PlayerController : MonoBehaviour
{
    public const float TickRate = 60f;

    [Header("Input")]
    public InputActionReference move;
    public InputActionReference jump;
    public InputActionReference crouch;
    public InputActionReference attack;
    [Tooltip("Movement is relative to this camera's yaw (main camera when empty).")]
    public Transform cameraTransform;

    public MotorSettings settings = new();

    public MotorState State => state;
    public bool HasMoveInput => move.action.ReadValue<Vector2>().sqrMagnitude > 1e-4f;

    MarioMotor motor;
    MotorState state, previous;
    float accumulator;
    bool jumpPressed, crouchPressed, attackPressed;

    void Awake()
    {
        var capsule = GetComponent<CapsuleCollider>();
        capsule.radius = settings.radius;
        capsule.height = settings.height - settings.stepHeight;
        capsule.center = Vector3.up * (settings.stepHeight + capsule.height * 0.5f);
        motor = new MarioMotor(settings, capsule);
        if (!cameraTransform) cameraTransform = Camera.main.transform;
        state = previous = new MotorState { position = transform.position, yaw = transform.eulerAngles.y, floorNormal = Vector3.up, action = MarioAction.Fall };
    }

    void OnEnable()
    {
        move.action.Enable();
        jump.action.Enable();
        crouch.action.Enable();
        attack.action.Enable();
    }

    // Presses are latched per frame and handed to the next tick, so none is lost between ticks.
    void Update()
    {
        jumpPressed |= jump.action.WasPressedThisFrame();
        crouchPressed |= crouch.action.WasPressedThisFrame();
        attackPressed |= attack.action.WasPressedThisFrame();

        const float dt = 1f / TickRate;
        accumulator = Mathf.Min(accumulator + Time.deltaTime, 0.25f);
        while (accumulator >= dt)
        {
            accumulator -= dt;
            previous = state;
            motor.Step(ref state, ReadInput(), dt);
            jumpPressed = crouchPressed = attackPressed = false;
        }
        float t = accumulator * TickRate;
        transform.SetPositionAndRotation(Vector3.Lerp(previous.position, state.position, t), Quaternion.Euler(0f, Mathf.LerpAngle(previous.yaw, state.yaw, t), 0f));
    }

    InputFrame ReadInput()
    {
        Vector2 stick = Vector2.ClampMagnitude(move.action.ReadValue<Vector2>(), 1f);
        Vector3 forward = Vector3.ProjectOnPlane(cameraTransform.forward, Vector3.up).normalized;
        Vector3 wish = forward * stick.y + Vector3.Cross(Vector3.up, forward) * stick.x;
        return new InputFrame
        {
            move = new Vector2(wish.x, wish.z),
            jumpHeld = jump.action.IsPressed(), jumpPressed = jumpPressed,
            crouchHeld = crouch.action.IsPressed(), crouchPressed = crouchPressed,
            attackPressed = attackPressed,
        };
    }
}
