using UnityEngine;

// Drives the Animator's Moving parameter from the player's movement input (idle <-> run), not from its velocity.
[RequireComponent(typeof(PlayerController))]
public sealed class PlayerAnimator : MonoBehaviour
{
    [SerializeField] Animator animator;

    static readonly int MovingHash = Animator.StringToHash("Moving");
    PlayerController player;

    void Awake()
    {
        player = GetComponent<PlayerController>();
        if (animator == null) animator = GetComponentInChildren<Animator>();
    }

    void Update()
    {
        animator.SetBool(MovingHash, player.HasMoveInput);
    }
}
