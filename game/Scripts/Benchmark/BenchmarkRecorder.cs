using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Lumen.Benchmark;

/// <summary>
/// One measured frame (a row of frames.csv). GpuMs is NaN when no GPU measurement was available.
/// Gc0/Gc1/Gc2 are cumulative .NET GC collection counts at the start of the frame; GcPauseMs is the GC pause
/// time and AllocKb the managed allocation since the previous frame (for hitch diagnosis).
/// </summary>
public readonly record struct FrameSample(ulong Frame, double TimeS, double FrameMs, double CpuProcessMs, double GpuMs, double Calm,
                                          int Gc0, int Gc1, int Gc2, double GcPauseMs, double AllocKb);

/// <summary>
/// Keeps every measured frame in memory (no per-frame disk IO) and writes frames.csv / summary.json at the end.
/// All numbers are written with the invariant culture ('.' decimals) — a Turkish Windows locale would
/// otherwise produce "6,95".
/// </summary>
public sealed class BenchmarkRecorder
{
    public const int FormatVersion = 1;
    private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    private readonly List<(string PassId, List<FrameSample> Frames)> _passes = new();
    private List<FrameSample>? _current;

    public void BeginPass(string passId)
    {
        // Large enough for 60 s at ~1000 FPS: avoids list growth (a big copy + LOH allocation) mid-measurement.
        _current = new List<FrameSample>(65536);
        _passes.Add((passId, _current));
    }

    public void Add(in FrameSample s) => _current?.Add(s);

    public int CurrentCount => _current?.Count ?? 0;

    // ------------------------------------------------------------------ output

    public void WriteCsv(string path)
    {
        var sb = new StringBuilder(1 << 20);
        sb.Append("pass,frame,t_s,frame_ms,cpu_process_ms,gpu_ms,calm,gc0,gc1,gc2,gc_pause_ms,alloc_kb\n");
        foreach (var (id, frames) in _passes)
        {
            foreach (var f in frames)
            {
                sb.Append(id).Append(',')
                  .Append(f.Frame.ToString(Inv)).Append(',')
                  .Append(f.TimeS.ToString("0.0000", Inv)).Append(',')
                  .Append(f.FrameMs.ToString("0.0000", Inv)).Append(',')
                  .Append(f.CpuProcessMs.ToString("0.0000", Inv)).Append(',');
                if (double.IsFinite(f.GpuMs) && f.GpuMs > 0) sb.Append(f.GpuMs.ToString("0.0000", Inv));
                sb.Append(',').Append(f.Calm.ToString("0.0000", Inv))
                  .Append(',').Append(f.Gc0.ToString(Inv))
                  .Append(',').Append(f.Gc1.ToString(Inv))
                  .Append(',').Append(f.Gc2.ToString(Inv))
                  .Append(',').Append(f.GcPauseMs.ToString("0.0000", Inv))
                  .Append(',').Append(f.AllocKb.ToString("0.00", Inv)).Append('\n');
            }
        }
        File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
    }

    public void WriteSummary(string path, string gameVersion, DateTime createdUtc, string machine, JsonObject system,
                             double durationS, double warmupS, int seed, double? refreshHz)
    {
        var passes = new JsonArray();
        foreach (var (id, frames) in _passes) passes.Add(PassStats(id, frames, refreshHz));

        var root = new JsonObject
        {
            ["format_version"] = FormatVersion,
            ["game_version"] = gameVersion,
            ["created_utc"] = createdUtc.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", Inv),
            ["machine"] = machine,
            ["system"] = system,
            ["settings"] = new JsonObject
            {
                ["duration_s"] = durationS,
                ["warmup_s"] = warmupS,
                ["seed"] = seed,
            },
            ["passes"] = passes,
        };
        File.WriteAllText(path, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) + "\n", new UTF8Encoding(false));
    }

    // ------------------------------------------------------------------ statistics (docs/BENCHMARK_FORMAT.md)

    public static JsonObject PassStats(string id, List<FrameSample> frames, double? refreshHz)
    {
        int n = frames.Count;
        var ms = new double[n];
        double sum = 0, gpuSum = 0;
        int gpuN = 0;
        for (int i = 0; i < n; i++)
        {
            ms[i] = frames[i].FrameMs;
            sum += ms[i];
            double g = frames[i].GpuMs;
            if (double.IsFinite(g) && g > 0) { gpuSum += g; gpuN++; }
        }
        Array.Sort(ms);

        double? mean = n > 0 ? sum / n : null;
        JsonObject frameMs = new()
        {
            ["mean"] = R(mean, 3),
            ["median"] = R(n > 0 ? Percentile(ms, 50) : null, 3),
            ["p95"] = R(n > 0 ? Percentile(ms, 95) : null, 3),
            ["p99"] = R(n > 0 ? Percentile(ms, 99) : null, 3),
            ["max"] = R(n > 0 ? ms[n - 1] : null, 3),
        };

        // low_1pct_fps: FPS of the mean frame time of the slowest 1 % of frames (at least one frame).
        double? low1 = null;
        if (n > 0)
        {
            int k = Math.Max(1, (int)Math.Ceiling(n * 0.01));
            double s = 0;
            for (int i = n - k; i < n; i++) s += ms[i];
            double slowMean = s / k;
            if (slowMean > 0) low1 = 1000.0 / slowMean;
        }

        // missed_frames: frame_ms > 1.5 × refresh interval (≈ missed vsync); null if refresh rate unknown.
        int? missed = null;
        double? missedPct = null;
        if (refreshHz is > 0 && n > 0)
        {
            double limit = 1.5 * (1000.0 / refreshHz.Value);
            int m = 0;
            foreach (double v in ms) if (v > limit) m++;
            missed = m;
            missedPct = 100.0 * m / n;
        }

        return new JsonObject
        {
            ["id"] = id,
            ["frames"] = n,
            ["avg_fps"] = R(mean is > 0 ? 1000.0 / mean.Value : null, 2),
            ["frame_ms"] = frameMs,
            ["low_1pct_fps"] = R(low1, 2),
            ["gpu_ms_mean"] = R(gpuN > 0 ? gpuSum / gpuN : null, 3),
            ["missed_frames"] = missed,
            ["missed_pct"] = R(missedPct, 3),
        };
    }

    /// <summary>Percentile with linear interpolation between closest ranks (same as numpy's default).</summary>
    public static double Percentile(double[] sorted, double p)
    {
        if (sorted.Length == 1) return sorted[0];
        double rank = p / 100.0 * (sorted.Length - 1);
        int lo = (int)Math.Floor(rank);
        int hi = Math.Min(lo + 1, sorted.Length - 1);
        return sorted[lo] + (sorted[hi] - sorted[lo]) * (rank - lo);
    }

    private static double? R(double? v, int digits) =>
        v.HasValue && double.IsFinite(v.Value) ? Math.Round(v.Value, digits, MidpointRounding.AwayFromZero) : null;
}
