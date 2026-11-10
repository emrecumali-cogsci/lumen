using System;
using System.Text;
using System.Text.Json.Nodes;
using Godot;

namespace Lumen.Benchmark;

/// <summary>Collects the "system" block of summary.json. Anything that cannot be determined becomes null.</summary>
public static class SystemInfo
{
    public static JsonObject Collect(Viewport root)
    {
        Vector2I size = root is Window w ? w.Size : (Vector2I)root.GetVisibleRect().Size;
        double refresh = DisplayServer.ScreenGetRefreshRate();

        return new JsonObject
        {
            ["os"] = NullIfEmpty($"{OS.GetName()} {OS.GetVersion()}".Trim()),
            ["cpu"] = NullIfEmpty(OS.GetProcessorName()),
            ["cpu_cores"] = OS.GetProcessorCount() > 0 ? OS.GetProcessorCount() : null,
            ["ram_gb"] = RamGb(),
            ["gpu"] = NullIfEmpty(RenderingServer.GetVideoAdapterName()),
            ["gpu_vendor"] = NullIfEmpty(RenderingServer.GetVideoAdapterVendor()),
            ["gpu_driver"] = GpuDriver(),
            ["rendering_method"] = NullIfEmpty(RenderingMethod()),
            ["rendering_driver"] = NullIfEmpty(RenderingServer.GetCurrentRenderingDriverName()?.ToLowerInvariant()),
            ["resolution"] = size.X > 0 && size.Y > 0 ? new JsonArray(size.X, size.Y) : null,
            ["window_mode"] = WindowMode(),
            ["refresh_hz"] = refresh > 0 ? Math.Round(refresh, 3) : null,
            ["vsync"] = Vsync(),
        };
    }

    /// <summary>Refresh rate of the current screen in Hz, or null if unknown (−1 from the display server).</summary>
    public static double? RefreshHz()
    {
        double r = DisplayServer.ScreenGetRefreshRate();
        return r > 0 ? r : null;
    }

    /// <summary>Machine name for the folder / JSON, made safe for file names.</summary>
    public static string MachineName()
    {
        string name = OS.GetEnvironment("COMPUTERNAME");
        if (string.IsNullOrWhiteSpace(name)) name = OS.GetEnvironment("HOSTNAME");
        if (string.IsNullOrWhiteSpace(name))
        {
            try { name = System.Environment.MachineName; } catch { name = ""; }
        }
        if (string.IsNullOrWhiteSpace(name)) name = "unknown";

        var sb = new StringBuilder(name.Length);
        foreach (char c in name.Trim())
            sb.Append(char.IsAsciiLetterOrDigit(c) || c is '-' or '_' ? c : '_');
        return sb.ToString();
    }

    private static string? NullIfEmpty(string? s) => string.IsNullOrWhiteSpace(s) ? null : s.Trim();

    private static double? RamGb()
    {
        var info = OS.GetMemoryInfo();
        if (!info.ContainsKey("physical")) return null;
        long bytes = info["physical"].AsInt64();
        return bytes > 0 ? Math.Round(bytes / (1024.0 * 1024.0 * 1024.0), 1) : null;
    }

    private static string? GpuDriver()
    {
        string[] parts = OS.GetVideoAdapterDriverInfo();
        var sb = new StringBuilder();
        foreach (string p in parts)
        {
            if (string.IsNullOrWhiteSpace(p)) continue;
            if (sb.Length > 0) sb.Append(' ');
            sb.Append(p.Trim());
        }
        return sb.Length > 0 ? sb.ToString() : null;
    }

    private static string RenderingMethod()
    {
        string m = RenderingServer.GetCurrentRenderingMethod();
        return string.IsNullOrEmpty(m) ? ProjectSettings.GetSetting("rendering/renderer/rendering_method").AsString() : m;
    }

    private static string? WindowMode() => DisplayServer.WindowGetMode() switch
    {
        DisplayServer.WindowMode.Windowed => "windowed",
        DisplayServer.WindowMode.Minimized => "minimized",
        DisplayServer.WindowMode.Maximized => "maximized",
        DisplayServer.WindowMode.Fullscreen => "fullscreen",
        DisplayServer.WindowMode.ExclusiveFullscreen => "exclusive_fullscreen",
        _ => null,
    };

    private static string? Vsync() => DisplayServer.WindowGetVsyncMode() switch
    {
        DisplayServer.VSyncMode.Disabled => "disabled",
        DisplayServer.VSyncMode.Enabled => "enabled",
        DisplayServer.VSyncMode.Adaptive => "adaptive",
        DisplayServer.VSyncMode.Mailbox => "mailbox",
        _ => null,
    };
}
