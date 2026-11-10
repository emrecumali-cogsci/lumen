using System;
using System.Collections.Generic;
using System.Globalization;
using Godot;

namespace Lumen.Benchmark;

/// <summary>
/// Command-line options of the benchmark mode (docs/BENCHMARK_FORMAT.md). Arguments are looked up in
/// both <c>OS.GetCmdlineUserArgs()</c> (after "--", editor / <c>godot --path game -- ...</c>) and
/// <c>OS.GetCmdlineArgs()</c> (exported build: <c>Lumen.exe --bench ...</c>).
/// Note: the flags are named "--bench*" (not "--benchmark") on purpose: "--benchmark" and "--benchmark-file"
/// are built-in Godot engine flags and would be consumed by the engine. The raw process command line is
/// still checked as a fallback in case the .NET host does not see the native argv.
/// </summary>
public sealed class BenchmarkOptions
{
    public const double DefaultDuration = 60.0;
    public const double WarmupSeconds = 3.0;
    public const string DefaultOutRoot = "user://benchmark";

    private static bool? _requested;

    /// <summary>True when "--bench" is on the command line. Cheap, cached; safe to call from any _Ready.</summary>
    public static bool IsRequested => _requested ??= Array.IndexOf(AllArgs(), "--bench") >= 0;

    public double Duration { get; private init; } = DefaultDuration;
    /// <summary>Absolute, OS-native output root (the run folder is created inside it).</summary>
    public string OutRoot { get; private init; } = "";
    public IReadOnlyList<BenchmarkPass> Passes { get; private init; } = BenchmarkPass.All;
    /// <summary>--bench-vsync=on|off (default off: uncapped frame times so per-effect cost is visible).</summary>
    public bool Vsync { get; private init; }

    private static string[] AllArgs()
    {
        var list = new List<string>(OS.GetCmdlineUserArgs());
        foreach (string a in OS.GetCmdlineArgs())
            if (!list.Contains(a)) list.Add(a);
        foreach (string a in RawProcessArgs())
            if (!list.Contains(a)) list.Add(a);
        return list.ToArray();
    }

    /// <summary>The process command line as the OS sees it, including arguments the engine consumed.</summary>
    private static IEnumerable<string> RawProcessArgs()
    {
        var result = new List<string>();
        try { result.AddRange(System.Environment.GetCommandLineArgs()); } catch { /* not available */ }
        try
        {
            const string proc = "/proc/self/cmdline"; // Linux: the .NET host may not see the native argv
            if (System.IO.File.Exists(proc))
                result.AddRange(System.IO.File.ReadAllText(proc).Split('\0', StringSplitOptions.RemoveEmptyEntries));
        }
        catch { /* not available */ }
        return result;
    }

    /// <summary>Parses the options; throws <see cref="ArgumentException"/> on invalid values.</summary>
    public static BenchmarkOptions Parse()
    {
        double duration = DefaultDuration;
        string? outArg = null;
        string? passesArg = null;
        bool vsync = false;

        foreach (string arg in AllArgs())
        {
            if (TryValue(arg, "--bench-duration", out string v))
            {
                if (!double.TryParse(v, NumberStyles.Float, CultureInfo.InvariantCulture, out duration) || !(duration > 0))
                    throw new ArgumentException($"Invalid --bench-duration '{v}' (seconds > 0, '.' decimals).");
            }
            else if (TryValue(arg, "--bench-out", out v)) outArg = v;
            else if (TryValue(arg, "--bench-passes", out v)) passesArg = v;
            else if (TryValue(arg, "--bench-vsync", out v))
            {
                vsync = v.Trim().ToLowerInvariant() switch
                {
                    "on" => true,
                    "off" => false,
                    _ => throw new ArgumentException($"Invalid --bench-vsync '{v}' (on|off)."),
                };
            }
        }

        string outRoot = string.IsNullOrWhiteSpace(outArg) ? DefaultOutRoot : outArg!.Trim();
        outRoot = outRoot.StartsWith("user://", StringComparison.Ordinal) || outRoot.StartsWith("res://", StringComparison.Ordinal)
            ? ProjectSettings.GlobalizePath(outRoot)
            : System.IO.Path.GetFullPath(outRoot);

        return new BenchmarkOptions
        {
            Duration = duration,
            OutRoot = outRoot,
            Vsync = vsync,
            Passes = passesArg == null ? BenchmarkPass.All : BenchmarkPass.ParseList(passesArg),
        };
    }

    private static bool TryValue(string arg, string name, out string value)
    {
        value = "";
        if (!arg.StartsWith(name + "=", StringComparison.Ordinal)) return false;
        value = arg[(name.Length + 1)..];
        return true;
    }
}
