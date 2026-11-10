using System;
using System.Collections.Generic;
using Godot;

namespace Lumen.Benchmark;

/// <summary>One benchmark pass: which post effects are switched off (docs/BENCHMARK_FORMAT.md, "Geçişler").</summary>
public sealed record BenchmarkPass(string Id, bool NoSsao = false, bool NoSsr = false, bool NoVolFog = false, bool NoDof = false, bool NoGlow = false)
{
    /// <summary>All passes in contract order.</summary>
    public static readonly IReadOnlyList<BenchmarkPass> All = new[]
    {
        new BenchmarkPass("all_on"),
        new BenchmarkPass("no_ssao", NoSsao: true),
        new BenchmarkPass("no_ssr", NoSsr: true),
        new BenchmarkPass("no_volfog", NoVolFog: true),
        new BenchmarkPass("no_dof", NoDof: true),
        new BenchmarkPass("no_glow", NoGlow: true),
        new BenchmarkPass("minimal", true, true, true, true, true),
    };

    /// <summary>Comma list of pass ids; "all" expands to every pass. Duplicates are dropped (first wins).</summary>
    public static IReadOnlyList<BenchmarkPass> ParseList(string csv)
    {
        var result = new List<BenchmarkPass>();
        foreach (string raw in csv.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            IEnumerable<BenchmarkPass> add;
            if (raw == "all") add = All;
            else
            {
                BenchmarkPass? p = null;
                foreach (var candidate in All)
                    if (candidate.Id == raw) p = candidate;
                if (p == null)
                    throw new ArgumentException($"Unknown benchmark pass '{raw}'. Valid: all, {string.Join(", ", Ids())}");
                add = new[] { p };
            }
            foreach (var p in add)
                if (!result.Contains(p)) result.Add(p);
        }
        if (result.Count == 0) throw new ArgumentException("--bench-passes is empty.");
        return result;
    }

    private static IEnumerable<string> Ids()
    {
        foreach (var p in All) yield return p.Id;
    }
}

/// <summary>
/// Snapshot of the toggleable effects of the scene's WorldEnvironment (Environment + CameraAttributes DOF).
/// Only on/off flags are touched; every other setting (and the PostFx screen shader, which is always on in
/// the real game) is left exactly as authored, so each pass measures the real rendering load minus the
/// listed effects.
/// </summary>
public sealed class EffectState
{
    public bool Ssao, Ssr, VolFog, Glow, DofFar, DofNear;

    public static EffectState Capture(WorldEnvironment we)
    {
        Godot.Environment env = we.Environment;
        var attr = we.CameraAttributes as CameraAttributesPractical;
        return new EffectState
        {
            Ssao = env.SsaoEnabled,
            Ssr = env.SsrEnabled,
            VolFog = env.VolumetricFogEnabled,
            Glow = env.GlowEnabled,
            DofFar = attr?.DofBlurFarEnabled ?? false,
            DofNear = attr?.DofBlurNearEnabled ?? false,
        };
    }

    /// <summary>Writes this state, with the pass's switched-off effects forced off (pass null = plain restore).</summary>
    public void Apply(WorldEnvironment we, BenchmarkPass? pass = null)
    {
        Godot.Environment env = we.Environment;
        env.SsaoEnabled = Ssao && !(pass?.NoSsao ?? false);
        env.SsrEnabled = Ssr && !(pass?.NoSsr ?? false);
        env.VolumetricFogEnabled = VolFog && !(pass?.NoVolFog ?? false);
        env.GlowEnabled = Glow && !(pass?.NoGlow ?? false);
        if (we.CameraAttributes is CameraAttributesPractical attr)
        {
            bool dofOff = pass?.NoDof ?? false;
            attr.DofBlurFarEnabled = DofFar && !dofOff;
            attr.DofBlurNearEnabled = DofNear && !dofOff;
        }
    }
}
