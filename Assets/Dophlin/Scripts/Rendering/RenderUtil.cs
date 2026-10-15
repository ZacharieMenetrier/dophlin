using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Experimental.Rendering;

// Per-camera state of a renderer feature: created on first use, and the state of destroyed cameras is released.
public interface ICameraState { void Release(); }

public class CameraStates<T> where T : ICameraState, new()
{
    readonly Dictionary<Camera, T> states = new Dictionary<Camera, T>();

    public T Get(Camera camera)
    {
        if (states.TryGetValue(camera, out var state)) return state;
        var dead = new List<Camera>();
        foreach (var c in states.Keys) if (!c) dead.Add(c);
        foreach (var c in dead) { states[c].Release(); states.Remove(c); }
        return states[camera] = new T();
    }

    public void Clear()
    {
        foreach (var s in states.Values) s.Release();
        states.Clear();
    }
}

public static class RenderUtil
{
    public static void Free(RenderTexture rt)
    {
        if (!rt) return;
        rt.Release();
        Object.DestroyImmediate(rt);
    }

    // A colour-only render texture, clamped.
    public static RenderTexture Create(string name, int width, int height, GraphicsFormat format, FilterMode filter = FilterMode.Bilinear)
    {
        var rt = new RenderTexture(new RenderTextureDescriptor(width, height, format, GraphicsFormat.None))
            { name = name, filterMode = filter, wrapMode = TextureWrapMode.Clamp };
        rt.Create();
        return rt;
    }
}
