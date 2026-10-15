using UnityEngine;
using UnityEngine.InputSystem;

// Third-person camera orbiting the player, offset over its right shoulder. Pulls in when geometry is in the way.
public sealed class OrbitCamera : MonoBehaviour
{
    public Transform target;
    public InputActionReference look;

    [Header("Framing")]
    [Tooltip("Pivot above the target's origin (m).")]
    public float pivotHeight = 0.4f;
    [Tooltip("Offset to the right of the pivot, in camera space (m).")]
    public float shoulderOffset = 0.6f;
    public float distance = 3.5f;

    [Header("Orbit")]
    [Tooltip("Degrees per unit of look input (mouse delta pixels).")]
    public float sensitivity = 0.12f;
    [Tooltip("Horizontal degrees per second at full stick deflection.")]
    public float stickSpeed = 200f;
    [Tooltip("Vertical degrees per second at full stick deflection.")]
    public float stickPitchSpeed = 120f;
    [Tooltip("Stick response curve: 1 = linear, higher = finer control near the centre.")]
    public float stickExponent = 2f;
    public float minPitch = -40f;
    public float maxPitch = 75f;

    [Header("Collision")]
    public float collisionRadius = 0.2f;
    public LayerMask collisionMask = ~0;

    float yaw, pitch = 15f;

    void Start()
    {
        yaw = target.eulerAngles.y;
        Cursor.lockState = CursorLockMode.Locked;
        Cursor.visible = false;
    }

    void OnEnable() => look.action.Enable();

    void LateUpdate()
    {
        Vector2 delta = look.action.ReadValue<Vector2>();
        // Mouse deltas are already per frame; stick values are rates.
        if (look.action.activeControl?.device is Pointer)
        {
            yaw += delta.x * sensitivity;
            pitch -= delta.y * sensitivity;
        }
        else
        {
            // Curve the deflection's magnitude, keeping its direction, so diagonals stay smooth.
            float m = Mathf.Clamp01(delta.magnitude);
            if (m > 0f) delta *= Mathf.Pow(m, stickExponent) / m;
            yaw += delta.x * stickSpeed * Time.deltaTime;
            pitch -= delta.y * stickPitchSpeed * Time.deltaTime;
        }
        pitch = Mathf.Clamp(pitch, minPitch, maxPitch);

        Quaternion rotation = Quaternion.Euler(pitch, yaw, 0f);
        Vector3 pivot = target.position + Vector3.up * pivotHeight;
        Vector3 shoulder = Unobstructed(pivot, pivot + rotation * Vector3.right * shoulderOffset);
        transform.SetPositionAndRotation(Unobstructed(shoulder, shoulder - rotation * Vector3.forward * distance), rotation);
    }

    // The point on the way from `from` to `to` where geometry stops the camera sphere.
    Vector3 Unobstructed(Vector3 from, Vector3 to)
    {
        Vector3 ray = to - from;
        return Physics.SphereCast(from, collisionRadius, ray.normalized, out RaycastHit hit, ray.magnitude, collisionMask, QueryTriggerInteraction.Ignore)
            ? from + ray.normalized * hit.distance : to;
    }
}
