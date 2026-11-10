using System;
using System.Collections.Generic;
using Godot;

namespace Lumen.Trailer;

/// <summary>
/// The trailer's script (docs/TRAILER.md, main cut 0–60 s): calm curve, events, the wisp's path angle and the
/// camera shots. Pure data + functions of time; the director applies it frame by frame.
/// </summary>
public static class TrailerTimeline
{
    // ---------------------------------------------------------------- events (seconds; applied at frame round(t·30))
    public const double BlinkAt = 17.0;
    public const double Window1At = 22.0;
    public const double Select1At = 25.5;
    public const double Window2At = 29.0;
    public const double Select2At = 31.5;
    public const double WorldCutAt = 46.0;
    public const double FadeOutStart = 55.0;
    public const double FadeOutEnd = 56.0;

    /// <summary>W1 = [A, B, C], A selected at 25.5. Shot 4 frames a depth stack: crystal_0 (centre), 1, 2 (far), 3 (far right).</summary>
    public static readonly string[] Window1 = { "crystal_0", "crystal_1", "crystal_2" };
    public const string Select1 = "crystal_0";
    /// <summary>W2 = [D, E, F], E selected at 31.5.</summary>
    public static readonly string[] Window2 = { "crystal_2", "crystal_1", "crystal_3" };
    public const string Select2 = "crystal_1";
    /// <summary>Awakened at the cut to section 6 (in addition to A and E): six in total.</summary>
    public static readonly string[] AwakenAtCut = { "crystal_8", "crystal_7", "crystal_6", "crystal_5" };

    // ---------------------------------------------------------------- calm
    public static float Calm(double t)
    {
        if (t >= WorldCutAt) return 0.95f;
        if (t <= 6.0) return 0.15f;
        if (t >= 14.0) return 0.9f;
        return 0.15f + 0.75f * TrailerCurves.SmoothStep(6.0, 14.0, t);
    }

    /// <summary>Calm keyframes for events.json (dense over the smoothstep so linear interpolation matches).</summary>
    public static List<double[]> CalmKeyframes()
    {
        var list = new List<double[]> { new[] { 0.0, 0.15 } };
        for (double t = 6.0; t <= 14.0 + 1e-9; t += 0.5) list.Add(new[] { Math.Round(t, 3), Math.Round(Calm(t), 4) });
        list.Add(new[] { WorldCutAt, 0.9 });
        list.Add(new[] { WorldCutAt, 0.95 });
        list.Add(new[] { 60.0, 0.95 });
        return list;
    }

    // ---------------------------------------------------------------- wisp path angle (radians on the 30 m loop)
    private static readonly (double, double)[] ThetaA =
    {
        (0.0, -0.96), (6.0, -0.925), (16.0, -0.68), (21.0, -0.52), (28.0, -0.34), (36.0, -0.17), (46.0, -0.06),
    };
    private static readonly (double, double)[] ThetaB = { (46.0, 0.14), (60.0, 0.24) };

    /// <summary>Radial offset of the wisp (m): it drifts in toward the crystal cluster in section 4.</summary>
    public static float RadiusOffset(double t) => t >= WorldCutAt ? -2f : -4.5f * TrailerCurves.SmoothStep(21.0, 31.0, t);

    public static float Theta(double t) => (float)TrailerCurves.Scalar(t < WorldCutAt ? ThetaA : ThetaB, t);

    // ---------------------------------------------------------------- camera
    private static Vector3 V(float x, float y, float z) => new(x, y, z);

    public static readonly Shot[] Shots =
    {
        // 1–2: close and low beside the igniting light, then a slow rise and pull-back as calm opens the world.
        new Shot
        {
            Start = 0.0, End = 16.0, Follow = true,
            Keys = new[]
            {
                new CamKey(0.0, V(1.6f, 1.0f, -5.4f), V(0f, -0.25f, 0.5f), 44f, 10f),
                new CamKey(6.0, V(1.2f, 0.8f, -4.6f), V(0f, -0.25f, 0.7f), 44f, 10f),
                new CamKey(11.0, V(2.0f, 3.0f, -7.0f), V(0f, -0.4f, 2.0f), 48f, 16f),
                new CamKey(16.0, V(2.6f, 6.5f, -10.5f), V(0f, -0.6f, 3.5f), 52f, 22f),
            },
        },
        // 3: medium, from behind the light (the blink ring at 17.0).
        new Shot
        {
            Start = 16.0, End = 21.0, Follow = true,
            Keys = new[]
            {
                new CamKey(16.0, V(-1.2f, 7.6f, -8.4f), V(0f, -1.0f, 3.6f), 50f, 22f),
                new CamKey(21.0, V(-0.8f, 6.6f, -7.0f), V(0f, -1.0f, 3.6f), 50f, 22f),
            },
        },
        // 4–5: the crystal cluster (crystal_8 near, crystal_0 centre, crystal_1 far), then a slow orbit.
        new Shot
        {
            Start = 21.0, End = WorldCutAt, Follow = false,
            Keys = new[]
            {
                new CamKey(21.0, V(42f, 13.5f, -30f), V(20f, 0.5f, 2f), 54f, 40f),
                new CamKey(25.5, V(40.5f, 12.5f, -25f), V(19.5f, 0.5f, 3.5f), 56f, 40f),
                new CamKey(29.0, V(39f, 12f, -21f), V(19f, 0.5f, 4.5f), 58f, 40f),
                new CamKey(36.0, V(37f, 11f, -15f), V(19f, 0.5f, 6f), 58f, 38f),
                new CamKey(41.0, V(38.7f, 10.5f, -12f), V(20f, 0.5f, 6f), 57f, 36f),
                new CamKey(46.0, V(40.2f, 10f, -9.1f), V(21f, 0.5f, 6f), 56f, 36f),
            },
        },
        // 6–7: high, wide crane over the world lit by six awakened crystals; fade to black 55–56.
        new Shot
        {
            Start = WorldCutAt, End = 60.0, Follow = false,
            Keys = new[]
            {
                new CamKey(46.0, V(40f, 5f, 18f), V(20f, 1.5f, -6f), 56f, 45f),
                new CamKey(51.0, V(46f, 18f, 24f), V(14f, 0.5f, -7f), 57f, 70f),
                new CamKey(55.0, V(52f, 30f, 29f), V(9f, 0f, -6.5f), 58f, 95f),
                new CamKey(60.0, V(55f, 38f, 32f), V(7.5f, 0f, -6.4f), 58f, 110f),
            },
        },
    };

    public static int ShotIndex(double t)
    {
        for (int i = Shots.Length - 1; i >= 0; i--)
            if (t >= Shots[i].Start) return i;
        return 0;
    }
}
