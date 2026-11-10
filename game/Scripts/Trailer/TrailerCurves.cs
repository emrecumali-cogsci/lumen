using System;
using System.Collections.Generic;
using Godot;

namespace Lumen.Trailer;

/// <summary>Camera keyframe: position and look-at point (world or wisp-local space), vertical FOV, far-DOF start.</summary>
public readonly record struct CamKey(double T, Vector3 Pos, Vector3 Look, float Fov, float DofFar);

/// <summary>A continuous camera move between two cuts.</summary>
public sealed class Shot
{
    public double Start;
    public double End;
    /// <summary>true: Pos/Look are in the wisp's local frame (x = outward, y = up, z = forward) around a smoothed anchor.</summary>
    public bool Follow;
    public CamKey[] Keys = Array.Empty<CamKey>();
}

/// <summary>Deterministic interpolation helpers (functions of time only).</summary>
public static class TrailerCurves
{
    public static float SmoothStep(double a, double b, double t)
    {
        double x = Math.Clamp((t - a) / (b - a), 0.0, 1.0);
        return (float)(x * x * (3.0 - 2.0 * x));
    }

    /// <summary>Cubic Hermite through (t, v) keys with time-aware Catmull-Rom tangents; one-sided at the ends.</summary>
    public static double Scalar(IReadOnlyList<(double T, double V)> k, double t)
    {
        if (t <= k[0].T) return k[0].V;
        int n = k.Count;
        if (t >= k[n - 1].T) return k[n - 1].V;
        int i = 0;
        while (k[i + 1].T < t) i++;
        double t0 = k[i].T, t1 = k[i + 1].T, h = t1 - t0;
        double m0 = Tangent(k, i), m1 = Tangent(k, i + 1);
        double u = (t - t0) / h;
        return Hermite(k[i].V, k[i + 1].V, m0 * h, m1 * h, u);
    }

    private static double Tangent(IReadOnlyList<(double T, double V)> k, int i)
    {
        int n = k.Count;
        if (n < 2) return 0;
        if (i == 0) return (k[1].V - k[0].V) / (k[1].T - k[0].T);
        if (i == n - 1) return (k[n - 1].V - k[n - 2].V) / (k[n - 1].T - k[n - 2].T);
        return (k[i + 1].V - k[i - 1].V) / (k[i + 1].T - k[i - 1].T);
    }

    private static double Hermite(double p0, double p1, double m0, double m1, double u)
    {
        double u2 = u * u, u3 = u2 * u;
        return (2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * m0 + (-2 * u3 + 3 * u2) * p1 + (u3 - u2) * m1;
    }

    /// <summary>Camera key interpolation (component-wise Hermite, same scheme as <see cref="Scalar"/>).</summary>
    public static CamKey Camera(CamKey[] keys, double t)
    {
        if (keys.Length == 1) return keys[0];
        float C(Func<CamKey, float> f)
        {
            var list = new (double, double)[keys.Length];
            for (int i = 0; i < keys.Length; i++) list[i] = (keys[i].T, f(keys[i]));
            return (float)Scalar(list, t);
        }
        return new CamKey(t,
            new Vector3(C(k => k.Pos.X), C(k => k.Pos.Y), C(k => k.Pos.Z)),
            new Vector3(C(k => k.Look.X), C(k => k.Look.Y), C(k => k.Look.Z)),
            C(k => k.Fov), C(k => k.DofFar));
    }
}
