using System.Collections.Generic;
using System.Linq;
using UnityEditor;
using UnityEngine;

// Posing tools on PosePlayer, in edit mode. Pose Mode adds Scene view handles: drag hands and feet (two-bone IK;
// the small ball sets where the elbow or knee points), the hips (feet stay put when locked) and the head's look
// target. The inspector adds style dials that move several muscles at once, mirror/copy, plant feet, a blend of
// two stored poses, per-limb reset and raw muscle sliders. All undoable; Overwrite/Capture stores the result.
[CustomEditor(typeof(PosePlayer))]
public sealed class PosePlayerEditor : Editor
{
    delegate void PoseEdit(ref HumanPose pose);

    // Style dials: muscle spec ("L x" / "R x" one side, otherwise both sides or the central muscle) and weight.
    static readonly (string name, (string muscle, float weight)[] muscles)[] Styles =
    {
        ("Crouch", new[] { ("Upper Leg Front-Back", 0.6f), ("Lower Leg Stretch", -1f), ("Foot Up-Down", 0.3f), ("Spine Front-Back", 0.2f) }),
        ("Body lean", new (string, float)[0]), // special: tilts the whole body at the hips, feet planted
        ("Lean", new[] { ("Spine Front-Back", 0.5f), ("Chest Front-Back", 0.3f) }),
        ("Side lean", new[] { ("Spine Left-Right", 0.5f), ("Chest Left-Right", 0.3f) }),
        ("Twist", new[] { ("Spine Twist Left-Right", 0.5f), ("Chest Twist Left-Right", 0.4f), ("Head Turn Left-Right", -0.3f) }),
        ("Stride", new[] { ("L Upper Leg Front-Back", 0.8f), ("R Upper Leg Front-Back", -0.8f), ("R Lower Leg Stretch", -0.4f), ("L Arm Front-Back", -0.6f), ("R Arm Front-Back", 0.6f) }),
        ("Arm swing", new[] { ("L Arm Front-Back", 0.8f), ("R Arm Front-Back", -0.8f), ("Forearm Stretch", -0.3f) }),
        ("Arms up", new[] { ("Arm Down-Up", 1f) }),
        ("Tuck", new[] { ("Upper Leg Front-Back", 0.8f), ("Lower Leg Stretch", -0.8f), ("Spine Front-Back", 0.3f), ("Arm Front-Back", 0.3f) }),
        ("Head nod", new[] { ("Head Nod Down-Up", 0.6f), ("Neck Nod Down-Up", 0.3f) }),
    };

    static readonly (string name, string[] prefixes)[] Limbs =
    {
        ("Body", new[] { "Spine", "Chest", "UpperChest", "Neck", "Head" }),
        ("Left Arm", new[] { "Left Shoulder", "Left Arm", "Left Forearm", "Left Hand" }),
        ("Right Arm", new[] { "Right Shoulder", "Right Arm", "Right Forearm", "Right Hand" }),
        ("Left Leg", new[] { "Left Upper Leg", "Left Lower Leg", "Left Foot", "Left Toes" }),
        ("Right Leg", new[] { "Right Upper Leg", "Right Lower Leg", "Right Foot", "Right Toes" }),
    };

    // Lazy: Unity forbids HumanTrait calls from an Editor's static initializer.
    static string[] muscleNames;
    static Dictionary<string, int> muscleIndex;
    static string[] MuscleNames => muscleNames ??= HumanTrait.MuscleName;
    static Dictionary<string, int> MuscleIndex => muscleIndex ??= MuscleNames.Select((n, i) => (n, i)).ToDictionary(e => e.n, e => e.i);

    static bool poseMode, lockFeet = true, showMuscles;
    int selected, blendA, blendB = 1;
    string newName = "NewPose";
    float blendT;
    readonly float[] dials = new float[Styles.Length];
    PosePlayer player;
    HumanPoseHandler handler;
    Vector3 headLocalForward;
    readonly Dictionary<Transform, Vector3> hinges = new();

    // Preview: plays a move on the model in edit mode; the filmstrip draws its keys as silhouettes beside it.
    int previewMove;
    bool previewing, filmstrip;
    float previewTime, previewSpeed = 7f;
    double lastTick;
    HumanPose beforePreview;
    readonly List<(Mesh mesh, Matrix4x4 matrix, int key)> strip = new();
    PoseLibrary.Move stripMove;
    Material silhouette;

    Animator Model => player.model;
    Transform Bone(HumanBodyBones b) => Model.GetBoneTransform(b);

    void OnEnable()
    {
        player = (PosePlayer)target;
        if (!player.model || !player.model.avatar) return;
        handler = new HumanPoseHandler(Model.avatar, Model.transform);
        headLocalForward = Quaternion.Inverse(Bone(HumanBodyBones.Head).rotation) * Model.transform.forward;
        LearnHinges();
        EditorApplication.update += Tick;
    }

    void OnDisable()
    {
        EditorApplication.update -= Tick;
        if (previewing) StopPreview();
        ClearStrip();
        if (silhouette) DestroyImmediate(silhouette);
        handler?.Dispose();
    }

    // --- Inspector ----------------------------------------------------------------------------------------

    public override void OnInspectorGUI()
    {
        DrawDefaultInspector();
        if (!player.library || handler == null) return;
        if (Application.isPlaying) { EditorGUILayout.HelpBox("Posing works in Edit mode.", MessageType.Info); return; }
        var lib = player.library;

        Header("Library");
        string[] names = lib.poses.Select(p => p.name).ToArray();
        if (names.Length > 0)
        {
            selected = Mathf.Clamp(EditorGUILayout.Popup("Pose", selected, names), 0, names.Length - 1);
            using (new EditorGUILayout.HorizontalScope())
            {
                if (GUILayout.Button("Apply to model")) { Record("Apply Pose"); player.ApplyPose(names[selected]); ZeroDials(); }
                if (GUILayout.Button("Overwrite with model")) Capture(names[selected]);
            }
        }
        using (new EditorGUILayout.HorizontalScope())
        {
            newName = EditorGUILayout.TextField(newName);
            if (GUILayout.Button("Capture as new")) { Capture(newName); selected = lib.poses.FindIndex(p => p.name == newName); }
        }
        if (GUILayout.Button("Reset to T-pose")) ResetToTPose();

        if (lib.moves.Count > 0) PreviewGUI(lib);

        Header("Pose Mode");
        using (new EditorGUILayout.HorizontalScope())
        {
            bool mode = GUILayout.Toggle(poseMode, poseMode ? "Pose Mode: ON" : "Pose Mode: OFF", "Button");
            if (mode != poseMode) { poseMode = mode; SceneView.RepaintAll(); }
            lockFeet = GUILayout.Toggle(lockFeet, "Lock feet to hips moves", "Button");
        }
        if (poseMode) EditorGUILayout.HelpBox("Scene view: drag the big balls (hands, feet), the small balls to aim elbows and knees, " +
            "the yellow cube to move the hips, the yellow ring to tilt the body forward, the white one to aim the head.", MessageType.None);

        Header("Style");
        for (int k = 0; k < Styles.Length; k++)
        {
            EditorGUI.BeginChangeCheck();
            float v = EditorGUILayout.Slider(Styles[k].name, dials[k], -1f, 1f);
            if (!EditorGUI.EndChangeCheck()) continue;
            float delta = v - dials[k];
            dials[k] = v;
            var style = Styles[k];
            if (style.name == "Body lean") { Record("Body Lean"); ChangeHips(h => h.rotation = Quaternion.AngleAxis(delta * 45f, Model.transform.right) * h.rotation, true); SceneView.RepaintAll(); continue; }
            Edit("Style " + style.name, (ref HumanPose p) => { foreach (var (m, w) in style.muscles) foreach (int i in Indices(m)) p.muscles[i] += delta * w; });
            if (style.name == "Crouch") PlantFeet();
        }
        if (GUILayout.Button("Zero the dials (keeps the pose)")) ZeroDials();

        Header("Helpers");
        using (new EditorGUILayout.HorizontalScope())
        {
            if (GUILayout.Button("Mirror")) Edit("Mirror Pose", Mirror);
            if (GUILayout.Button("Left → Right")) Edit("Copy Left to Right", (ref HumanPose p) => CopySide(ref p, "Left ", "Right "));
            if (GUILayout.Button("Right → Left")) Edit("Copy Right to Left", (ref HumanPose p) => CopySide(ref p, "Right ", "Left "));
            if (GUILayout.Button("Plant feet")) PlantFeet();
        }
        if (names.Length > 1)
        {
            using (new EditorGUILayout.HorizontalScope())
            {
                EditorGUILayout.LabelField("Blend", GUILayout.Width(40));
                blendA = EditorGUILayout.Popup(Mathf.Min(blendA, names.Length - 1), names);
                blendB = EditorGUILayout.Popup(Mathf.Min(blendB, names.Length - 1), names);
            }
            EditorGUI.BeginChangeCheck();
            blendT = EditorGUILayout.Slider("Mix", blendT, 0f, 1f);
            if (EditorGUI.EndChangeCheck()) Edit("Blend Poses", (ref HumanPose p) => Blend(ref p, lib.poses[blendA], lib.poses[blendB], blendT));
        }
        using (new EditorGUILayout.HorizontalScope())
        {
            EditorGUILayout.LabelField("Reset", GUILayout.Width(40));
            foreach (var limb in Limbs)
                if (GUILayout.Button(limb.name, EditorStyles.miniButton)) Edit("Reset " + limb.name, (ref HumanPose p) => ResetLimb(ref p, limb.prefixes));
        }

        showMuscles = EditorGUILayout.Foldout(showMuscles, "Muscles", true);
        if (showMuscles)
        {
            var pose = new HumanPose();
            handler.GetHumanPose(ref pose);
            foreach (var limb in Limbs)
            {
                EditorGUILayout.LabelField(limb.name, EditorStyles.miniBoldLabel);
                for (int i = 0; i < MuscleNames.Length; i++)
                {
                    if (!limb.prefixes.Any(MuscleNames[i].StartsWith)) continue;
                    EditorGUI.BeginChangeCheck();
                    float v = EditorGUILayout.Slider(MuscleNames[i], pose.muscles[i], -1f, 1f);
                    int index = i;
                    if (EditorGUI.EndChangeCheck()) Edit("Muscle", (ref HumanPose p) => p.muscles[index] = v);
                }
            }
        }
    }

    static void Header(string title) { EditorGUILayout.Space(); EditorGUILayout.LabelField(title, EditorStyles.boldLabel); }

    // --- Preview ------------------------------------------------------------------------------------------

    void PreviewGUI(PoseLibrary lib)
    {
        Header("Preview");
        previewMove = Mathf.Clamp(EditorGUILayout.Popup("Move", previewMove, lib.moves.Select(m => m.name).ToArray()), 0, lib.moves.Count - 1);
        var move = lib.moves[previewMove];
        using (new EditorGUILayout.HorizontalScope())
        {
            if (GUILayout.Button(previewing ? "■ Stop" : "▶ Play")) { if (previewing) StopPreview(); else StartPreview(); }
            if (GUILayout.Button("◀ Key")) Scrub(move, KeyStart(move, KeyAt(move, previewTime) - 1));
            if (GUILayout.Button("Key ▶")) Scrub(move, KeyStart(move, KeyAt(move, previewTime) + 1));
            bool strip = GUILayout.Toggle(filmstrip, "Filmstrip", "Button");
            if (strip != filmstrip) { filmstrip = strip; ClearStrip(); SceneView.RepaintAll(); }
        }
        EditorGUI.BeginChangeCheck();
        float time = EditorGUILayout.Slider("Time", Mathf.Repeat(previewTime, move.Duration), 0f, move.Duration);
        if (EditorGUI.EndChangeCheck()) Scrub(move, time);
        if (move.speedReference > 0f) previewSpeed = EditorGUILayout.Slider("Ground speed (m/s)", previewSpeed, 0.5f, 15f);
        EditorGUILayout.LabelField("Key", $"{KeyAt(move, previewTime) + 1} / {move.keys.Length}: {move.keys[KeyAt(move, previewTime)].pose}");
    }

    void StartPreview()
    {
        handler.GetHumanPose(ref beforePreview);
        previewing = true;
        lastTick = EditorApplication.timeSinceStartup;
    }

    // Puts the model back as it was before playing.
    void StopPreview()
    {
        previewing = false;
        handler.SetHumanPose(ref beforePreview);
        SceneView.RepaintAll();
    }

    void Scrub(PoseLibrary.Move move, float time)
    {
        if (!previewing) { StartPreview(); previewing = false; }
        previewTime = time;
        player.PreviewMove(move, previewTime);
        SceneView.RepaintAll();
    }

    void Tick()
    {
        if (!previewing || !player || !player.library) return;
        double now = EditorApplication.timeSinceStartup;
        var move = player.library.moves[previewMove];
        float rate = move.speedReference > 0f ? previewSpeed / move.speedReference : 1f;
        previewTime += (float)(now - lastTick) * rate;
        lastTick = now;
        if (!move.loop && previewTime > move.Duration + 0.5f) previewTime = 0f; // replay one-shots after a short hold
        player.PreviewMove(move, previewTime);
        EditorApplication.QueuePlayerLoopUpdate();
        SceneView.RepaintAll();
        Repaint();
    }

    static int KeyAt(PoseLibrary.Move m, float t)
    {
        t = m.loop ? Mathf.Repeat(t, m.Duration) : Mathf.Min(t, m.Duration);
        int i = 0;
        while (i < m.keys.Length - 1 && t >= Mathf.Max(m.keys[i].time, 1e-3f)) t -= Mathf.Max(m.keys[i++].time, 1e-3f);
        return i;
    }

    static float KeyStart(PoseLibrary.Move m, int key)
    {
        key = (key % m.keys.Length + m.keys.Length) % m.keys.Length;
        float t = 0f;
        for (int i = 0; i < key; i++) t += Mathf.Max(m.keys[i].time, 1e-3f);
        return t;
    }

    void ClearStrip()
    {
        foreach (var s in strip) DestroyImmediate(s.mesh);
        strip.Clear();
        stripMove = null;
    }

    // Bakes every key of the move once, laid out in a row to the character's right.
    void BuildStrip(PoseLibrary.Move move)
    {
        ClearStrip();
        stripMove = move;
        var current = new HumanPose();
        handler.GetHumanPose(ref current);
        Vector3 step = Model.transform.right * 0.9f;
        for (int k = 0; k < move.keys.Length; k++)
        {
            player.ApplyPose(move.keys[k].pose);
            Vector3 offset = step * (k + 1.2f);
            foreach (var smr in Model.GetComponentsInChildren<SkinnedMeshRenderer>())
            {
                var mesh = new Mesh();
                smr.BakeMesh(mesh, true);
                strip.Add((mesh, Matrix4x4.TRS(smr.transform.position + offset, smr.transform.rotation, Vector3.one), k));
            }
        }
        handler.SetHumanPose(ref current);
    }

    void DrawStrip()
    {
        var move = player.library.moves[previewMove];
        if (stripMove != move || strip.Count == 0) BuildStrip(move);
        if (!silhouette) silhouette = new Material(Shader.Find("Hidden/Internal-Colored")) { hideFlags = HideFlags.HideAndDontSave };
        silhouette.SetInt("_ZWrite", 1);
        silhouette.SetInt("_ZTest", (int)UnityEngine.Rendering.CompareFunction.LessEqual);
        int active = previewing ? KeyAt(move, previewTime) : -1;
        foreach (var (mesh, matrix, key) in strip)
        {
            silhouette.SetColor("_Color", key == active ? new Color(1f, 0.75f, 0.2f) : key % 2 == 0 ? new Color(0.15f, 0.15f, 0.2f) : new Color(0.3f, 0.3f, 0.38f));
            silhouette.SetPass(0);
            for (int sub = 0; sub < mesh.subMeshCount; sub++) Graphics.DrawMeshNow(mesh, matrix, sub);
        }
        Handles.color = Color.white;
        for (int k = 0; k < move.keys.Length; k++)
            Handles.Label(Model.transform.position + Model.transform.right * 0.9f * (k + 1.2f) + Vector3.up * 1.9f, $"{k + 1} {move.keys[k].pose}");
    }

    void ZeroDials() => System.Array.Clear(dials, 0, dials.Length);

    // Every bone back to the rest pose the avatar was set up with (its import T-pose), except the legs: the rig's
    // hips are wide, so each straight leg is angled in to bring the feet under the body, feet kept flat and
    // forward. The model root stays put.
    void ResetToTPose()
    {
        Record("Reset to T-pose");
        SetRestSkeleton();
        foreach (var (upper, foot) in new[] { (HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftFoot), (HumanBodyBones.RightUpperLeg, HumanBodyBones.RightFoot) })
        {
            Transform hip = Bone(upper), ankle = Bone(foot);
            Quaternion footRotation = ankle.rotation;
            Vector3 leg = ankle.position - hip.position;
            Vector3 hipLocal = Model.transform.InverseTransformPoint(hip.position);
            Vector3 inward = Model.transform.TransformDirection(new Vector3(Mathf.Sign(hipLocal.x) * StanceHalfWidth - hipLocal.x, 0f, 0f));
            Vector3 down = -Model.transform.up * Vector3.Dot(leg, -Model.transform.up);
            hip.rotation = Quaternion.FromToRotation(leg, (down + inward).normalized * leg.magnitude) * hip.rotation;
            ankle.rotation = footRotation;
        }
        PlantFeet();
        ZeroDials();
        SceneView.RepaintAll();
    }

    void SetRestSkeleton()
    {
        var bones = Model.GetComponentsInChildren<Transform>();
        foreach (var rest in Model.avatar.humanDescription.skeleton)
        {
            var bone = System.Array.Find(bones, b => b.name == rest.name);
            if (!bone || bone == Model.transform) continue;
            bone.SetLocalPositionAndRotation(rest.position, rest.rotation);
            bone.localScale = rest.scale;
        }
    }

    // Each limb bone's hinge axis in its own space, learned from the rest pose where elbows bend backwards and
    // knees forwards. The IK keeps it across the bend plane, so joints never twist. The pose is left untouched.
    void LearnHinges()
    {
        var bones = Model.GetComponentsInChildren<Transform>();
        var saved = bones.Select(b => (b.localPosition, b.localRotation, b.localScale)).ToArray();
        SetRestSkeleton();
        Vector3 forward = Model.transform.forward;
        void Learn(HumanBodyBones upper, HumanBodyBones middle, HumanBodyBones end, Vector3 bend)
        {
            Transform a = Bone(upper), b = Bone(middle), c = Bone(end);
            Vector3 hinge = Vector3.Cross((c.position - a.position).normalized, bend).normalized;
            hinges[a] = Quaternion.Inverse(a.rotation) * hinge;
            hinges[b] = Quaternion.Inverse(b.rotation) * hinge;
        }
        Learn(HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand, -forward);
        Learn(HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand, -forward);
        Learn(HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot, forward);
        Learn(HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot, forward);
        for (int i = 0; i < bones.Length; i++) { bones[i].SetLocalPositionAndRotation(saved[i].localPosition, saved[i].localRotation); bones[i].localScale = saved[i].localScale; }
    }

    const float StanceHalfWidth = 0.1f; // T-pose feet, sideways from the centre (m)

    void Capture(string poseName)
    {
        Undo.RecordObject(player.library, "Capture Pose");
        player.CapturePose(poseName);
        EditorUtility.SetDirty(player.library);
        ClearStrip(); // rebuilt with the new pose
    }

    void Record(string undoName) => Undo.RecordObjects(Model.GetComponentsInChildren<Transform>(), undoName);

    void Edit(string undoName, PoseEdit edit)
    {
        Record(undoName);
        var pose = new HumanPose();
        handler.GetHumanPose(ref pose);
        edit(ref pose);
        handler.SetHumanPose(ref pose);
        SceneView.RepaintAll();
    }

    static IEnumerable<int> Indices(string spec)
    {
        if (spec.StartsWith("L ")) yield return MuscleIndex["Left " + spec[2..]];
        else if (spec.StartsWith("R ")) yield return MuscleIndex["Right " + spec[2..]];
        else if (MuscleIndex.TryGetValue(spec, out int c)) yield return c;
        else { yield return MuscleIndex["Left " + spec]; yield return MuscleIndex["Right " + spec]; }
    }

    // --- Helpers ------------------------------------------------------------------------------------------

    // Swaps sides; central side-bend and twist muscles flip sign, and so does the body's sideways offset and turn.
    static void Mirror(ref HumanPose p)
    {
        var m = (float[])p.muscles.Clone();
        for (int i = 0; i < m.Length; i++)
        {
            string n = MuscleNames[i];
            if (n.StartsWith("Left ")) m[i] = p.muscles[MuscleIndex["Right " + n[5..]]];
            else if (n.StartsWith("Right ")) m[i] = p.muscles[MuscleIndex["Left " + n[6..]]];
            else if (n.Contains("Left-Right") || n.Contains("Twist")) m[i] = -p.muscles[i];
        }
        p.muscles = m;
        p.bodyPosition.x = -p.bodyPosition.x;
        p.bodyRotation = new Quaternion(p.bodyRotation.x, -p.bodyRotation.y, -p.bodyRotation.z, p.bodyRotation.w);
    }

    static void CopySide(ref HumanPose p, string from, string to)
    {
        for (int i = 0; i < MuscleNames.Length; i++)
            if (MuscleNames[i].StartsWith(to)) p.muscles[i] = p.muscles[MuscleIndex[from + MuscleNames[i][to.Length..]]];
    }

    static void Blend(ref HumanPose p, PoseLibrary.Pose a, PoseLibrary.Pose b, float t)
    {
        p.bodyPosition = Vector3.Lerp(a.bodyPosition, b.bodyPosition, t);
        p.bodyRotation = Quaternion.Slerp(a.bodyRotation, b.bodyRotation, t);
        for (int i = 0; i < p.muscles.Length; i++) p.muscles[i] = Mathf.Lerp(a.muscles[i], b.muscles[i], t);
    }

    // Back to the Idle pose's values for that limb (neutral when there is no Idle pose).
    void ResetLimb(ref HumanPose p, string[] prefixes)
    {
        var idle = player.library.Find("Idle");
        for (int i = 0; i < MuscleNames.Length; i++)
            if (prefixes.Any(MuscleNames[i].StartsWith)) p.muscles[i] = idle != null ? idle.muscles[i] : 0f;
    }

    // Moves the hips so the lowest skinned vertex touches the model's ground (its origin).
    void PlantFeet()
    {
        Record("Plant Feet");
        float lowest = float.PositiveInfinity;
        var baked = new Mesh();
        foreach (var smr in Model.GetComponentsInChildren<SkinnedMeshRenderer>())
        {
            smr.BakeMesh(baked, true);
            foreach (var v in baked.vertices) lowest = Mathf.Min(lowest, smr.transform.TransformPoint(v).y);
        }
        DestroyImmediate(baked);
        Bone(HumanBodyBones.Hips).position -= Vector3.up * (lowest - Model.transform.position.y);
        SceneView.RepaintAll();
    }

    // --- Scene view handles -------------------------------------------------------------------------------

    void OnSceneGUI()
    {
        if (Application.isPlaying || handler == null) return;
        if (filmstrip && Event.current.type == EventType.Repaint && player.library.moves.Count > 0) DrawStrip();
        if (!poseMode) return;
        Vector3 back = -Model.transform.forward, front = Model.transform.forward;
        Limb(HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand, back, new Color(0.3f, 0.8f, 1f));
        Limb(HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand, back, new Color(1f, 0.4f, 0.4f));
        Limb(HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot, front, new Color(0.3f, 0.8f, 1f));
        Limb(HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot, front, new Color(1f, 0.4f, 0.4f));
        Hips();
        Head();
    }

    // End handle drags the hand or foot; the small handle is a pole the elbow or knee bends towards. Hands and feet
    // keep their angle to the forearm or shin.
    void Limb(HumanBodyBones upper, HumanBodyBones middle, HumanBodyBones end, Vector3 fallbackBend, Color color)
    {
        Transform a = Bone(upper), b = Bone(middle), c = Bone(end);
        float size = HandleUtility.GetHandleSize(c.position) * 0.1f;
        Vector3 reach = (c.position - a.position).normalized;
        Vector3 bend = Vector3.ProjectOnPlane(b.position - a.position, reach);
        bend = bend.sqrMagnitude > 1e-6f ? bend.normalized : fallbackBend;
        Vector3 pole = b.position + bend * 0.25f;

        Handles.color = color;
        EditorGUI.BeginChangeCheck();
        Vector3 target = Handles.FreeMoveHandle(c.position, size, Vector3.zero, Handles.SphereHandleCap);
        if (EditorGUI.EndChangeCheck()) { Record("Move Limb"); SolveTwoBone(a, b, c, target, pole); }

        Handles.color = color * 0.7f;
        Handles.DrawDottedLine(b.position, pole, 3f);
        EditorGUI.BeginChangeCheck();
        Vector3 newPole = Handles.FreeMoveHandle(pole, size * 0.5f, Vector3.zero, Handles.SphereHandleCap);
        if (EditorGUI.EndChangeCheck()) { Record("Aim Joint"); SolveTwoBone(a, b, c, c.position, newPole); }
    }

    // Moves the hips (cube) or tilts the body at the hips (ring around the side axis).
    void Hips()
    {
        Transform hips = Bone(HumanBodyBones.Hips);
        float size = HandleUtility.GetHandleSize(hips.position);
        Handles.color = Color.yellow;
        EditorGUI.BeginChangeCheck();
        Vector3 p = Handles.FreeMoveHandle(hips.position, size * 0.15f, Vector3.zero, Handles.CubeHandleCap);
        if (EditorGUI.EndChangeCheck()) { Record("Move Hips"); ChangeHips(h => h.position = p, lockFeet); }

        EditorGUI.BeginChangeCheck();
        Quaternion r = Handles.Disc(hips.rotation, hips.position, Model.transform.right, size * 0.6f, false, 0f);
        if (EditorGUI.EndChangeCheck())
        {
            Quaternion delta = r * Quaternion.Inverse(hips.rotation);
            Record("Tilt Body");
            ChangeHips(h => h.rotation = delta * h.rotation, true);
        }
    }

    // Changes the hips; when keeping the feet, the legs re-solve so the feet stay exactly where they were (position
    // and rotation), knees bending forward.
    void ChangeHips(System.Action<Transform> change, bool keepFeet)
    {
        Transform lf = Bone(HumanBodyBones.LeftFoot), rf = Bone(HumanBodyBones.RightFoot);
        Vector3 lp = lf.position, rp = rf.position;
        Quaternion lr = lf.rotation, rr = rf.rotation;
        change(Bone(HumanBodyBones.Hips));
        if (!keepFeet) return;
        Vector3 front = Model.transform.forward * 0.25f;
        SolveTwoBone(Bone(HumanBodyBones.LeftUpperLeg), Bone(HumanBodyBones.LeftLowerLeg), lf, lp, Bone(HumanBodyBones.LeftLowerLeg).position + front);
        SolveTwoBone(Bone(HumanBodyBones.RightUpperLeg), Bone(HumanBodyBones.RightLowerLeg), rf, rp, Bone(HumanBodyBones.RightLowerLeg).position + front);
        lf.rotation = lr;
        rf.rotation = rr;
    }

    // Look target in front of the face; the neck takes part of the turn.
    void Head()
    {
        Transform head = Bone(HumanBodyBones.Head), neck = Bone(HumanBodyBones.Neck);
        Vector3 forward = head.rotation * headLocalForward;
        Vector3 look = head.position + forward * 0.5f;
        Handles.color = Color.white;
        Handles.DrawDottedLine(head.position, look, 3f);
        EditorGUI.BeginChangeCheck();
        Vector3 p = Handles.FreeMoveHandle(look, HandleUtility.GetHandleSize(look) * 0.08f, Vector3.zero, Handles.SphereHandleCap);
        if (!EditorGUI.EndChangeCheck()) return;
        Record("Aim Head");
        Quaternion turn = Quaternion.FromToRotation(forward, p - head.position);
        if (neck) neck.rotation = Quaternion.Slerp(Quaternion.identity, turn, 0.4f) * neck.rotation;
        head.rotation = Quaternion.FromToRotation(head.rotation * headLocalForward, p - head.position) * head.rotation;
    }

    // Analytic two-bone IK: places the middle joint on the side of the pole, then turns each bone so it points the
    // right way with its hinge axis across the bend plane (no twist builds up). The end bone turns with the
    // middle one, keeping its angle to it.
    void SolveTwoBone(Transform a, Transform b, Transform c, Vector3 target, Vector3 pole)
    {
        float la = Vector3.Distance(a.position, b.position), lb = Vector3.Distance(b.position, c.position);
        Vector3 toTarget = target - a.position;
        float d = Mathf.Clamp(toTarget.magnitude, Mathf.Abs(la - lb) + 1e-3f, la + lb - 1e-3f);
        Vector3 dir = toTarget.normalized;
        Vector3 bend = Vector3.ProjectOnPlane(pole - a.position, dir);
        bend = bend.sqrMagnitude > 1e-8f ? bend.normalized : Vector3.Cross(a.rotation * hinges[a], dir).normalized;
        Vector3 hinge = Vector3.Cross(dir, bend);
        float x = (la * la - lb * lb + d * d) / (2f * d), y = Mathf.Sqrt(Mathf.Max(la * la - x * x, 0f));
        Vector3 mid = a.position + dir * x + bend * y;
        Aim(a, b.position - a.position, mid - a.position, hinge);
        Aim(b, c.position - b.position, a.position + dir * d - b.position, hinge);
    }

    // Rotates a bone so its current direction becomes `want`, with its learned hinge lined up with `hinge`.
    void Aim(Transform bone, Vector3 current, Vector3 want, Vector3 hinge)
    {
        Quaternion from = Quaternion.LookRotation(current, bone.rotation * hinges[bone]);
        bone.rotation = Quaternion.LookRotation(want, hinge) * Quaternion.Inverse(from) * bone.rotation;
    }
}
