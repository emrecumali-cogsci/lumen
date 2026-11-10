using System;
using System.Collections.Generic;
using System.Globalization;
using Godot;

namespace Lumen.Trailer;

/// <summary>
/// Command-line options of the trailer director (docs/TRAILER.md). User args (after "--"):
///   --trailer                       activate the director (HUD/overlays hidden, input off, scripted timeline)
///   --trailer-out=&lt;dir&gt;             where events.json is written (default user://trailer)
///   --trailer-stills=3,10,17.3      stills mode: simulate the timeline, render only around these times and save
///                                   &lt;out&gt;/stills/still_&lt;t&gt;.png (fast preview; no Movie Maker needed)
///   --trailer-frames=N              stop after N frames (default 1800 = 60 s at 30 fps)
/// Run with --fixed-fps 30 (and --write-movie for the real render); see Scripts/Trailer/render_trailer.sh.
/// </summary>
public sealed class TrailerOptions
{
    public const int Fps = 30;
    public const int DefaultFrames = 1800;

    private static bool? _requested;
    public static bool IsRequested => _requested ??= !Lumen.Benchmark.BenchmarkOptions.IsRequested && Array.IndexOf(AllArgs(), "--trailer") >= 0;

    public string OutDir { get; private init; } = "";
    public List<double> Stills { get; } = new();
    public int Frames { get; private init; } = DefaultFrames;
    public bool StillsMode => Stills.Count > 0;
    /// <summary>--trailer-mark=K (test only): every frame black except frame K (white), to verify file numbering.</summary>
    public int MarkFrame { get; private init; } = -1;

    private static string[] AllArgs()
    {
        var list = new List<string>(OS.GetCmdlineUserArgs());
        foreach (string a in OS.GetCmdlineArgs())
            if (!list.Contains(a)) list.Add(a);
        return list.ToArray();
    }

    public static TrailerOptions Parse()
    {
        var inv = CultureInfo.InvariantCulture;
        string? outArg = null;
        int frames = DefaultFrames;
        int mark = -1;
        var stills = new List<double>();
        foreach (string arg in AllArgs())
        {
            if (arg.StartsWith("--trailer-out=", StringComparison.Ordinal)) outArg = arg["--trailer-out=".Length..];
            else if (arg.StartsWith("--trailer-mark=", StringComparison.Ordinal)) mark = int.Parse(arg["--trailer-mark=".Length..], inv);
            else if (arg.StartsWith("--trailer-frames=", StringComparison.Ordinal)) frames = int.Parse(arg["--trailer-frames=".Length..], inv);
            else if (arg.StartsWith("--trailer-stills=", StringComparison.Ordinal))
                foreach (string p in arg["--trailer-stills=".Length..].Split(',', StringSplitOptions.RemoveEmptyEntries))
                    stills.Add(double.Parse(p, NumberStyles.Float, inv));
        }
        string dir = string.IsNullOrWhiteSpace(outArg) ? "user://trailer" : outArg!.Trim();
        dir = dir.StartsWith("user://", StringComparison.Ordinal) || dir.StartsWith("res://", StringComparison.Ordinal)
            ? ProjectSettings.GlobalizePath(dir)
            : System.IO.Path.GetFullPath(dir);
        stills.Sort();
        var o = new TrailerOptions { OutDir = dir, Frames = frames, MarkFrame = mark };
        o.Stills.AddRange(stills);
        return o;
    }
}
