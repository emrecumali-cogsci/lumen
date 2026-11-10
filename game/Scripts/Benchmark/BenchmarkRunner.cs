using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using Godot;
using Lumen.Net;
using Lumen.World;

namespace Lumen.Benchmark;

/// <summary>
/// Benchmark mode (docs/BENCHMARK_FORMAT.md). Created only when "--bench" is on the command line;
/// otherwise nothing in this folder runs.
///
/// The runner lives under the scene-tree root so it survives scene reloads: every pass reloads Main.tscn
/// (world rebuilt with the same seed, wisp/intro reset), then drives the real game through the same code
/// paths as the bridge/keyboard — calm via <see cref="IntentClient.InjectState"/>, blinks via
/// <see cref="IntentClient.InjectTrigger"/> — while the bridge connection and keyboard fallback are
/// switched off (see IntentClient/KeyboardFallback). Only the camera is taken over: CameraRig is paused
/// and the camera follows a deterministic orbit around the wisp driven by pass-local time.
/// </summary>
public partial class BenchmarkRunner : Node
{
    public static BenchmarkRunner? Instance { get; private set; }

    private const double BlinkInterval = 5.0;
    private static readonly double[] ShotFractions = { 0.25, 0.5, 0.75 };
    private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    private enum Phase { WaitingForWorld, Warmup, Measure, Loading, Finishing, Done }

    private BenchmarkOptions _opt = null!;
    private readonly BenchmarkRecorder _recorder = new();
    private Phase _phase = Phase.WaitingForWorld;
    private int _passIndex;
    private BenchmarkPass Pass => _opt.Passes[_passIndex];

    private LumenWorld? _world;
    private WorldEnvironment? _env;
    private Camera3D? _camera;
    private Wisp? _wisp;
    private EffectState? _authored;
    private int _seed;

    private ulong _lastTicks;
    // GC bookkeeping for hitch diagnosis (sampled at the start of every frame, together with _lastTicks).
    private TimeSpan _lastGcPause;
    private long _lastAllocBytes;
    private string _lastLabelText = "";
    private int _labelSeconds = int.MinValue;
    private int _labelPass = -1;
    private ulong _passStartTicks;
    private double _nextBlink;
    private int _nextShot;
    private readonly List<(string File, Image Img)> _pendingShots = new();

    private DateTime _createdUtc;
    private string _machine = "";
    private string _runDir = "";
    private double _quitIn;

    private CanvasLayer _overlay = null!;
    private Label _label = null!;

    // ------------------------------------------------------------------ entry point

    /// <summary>Called by LumenWorld._Ready in benchmark mode (each pass reloads the scene and calls this again).</summary>
    public static void Attach(LumenWorld world)
    {
        try
        {
            if (Instance == null)
            {
                var runner = new BenchmarkRunner { Name = "BenchmarkRunner" };
                Instance = runner;
                runner.Init();
                world.GetTree().Root.CallDeferred(Node.MethodName.AddChild, runner);
            }
            Instance.OnWorldReady(world);
        }
        catch (Exception e)
        {
            Instance = null;
            Fail(world.GetTree(), e);
        }
    }

    private void Init()
    {
        // Run after every scene node (wisp moves first, then the camera looks at it the same frame).
        ProcessPriority = 1000;
        ProcessMode = ProcessModeEnum.Always;
        _opt = BenchmarkOptions.Parse();
        _createdUtc = DateTime.UtcNow;
        _machine = SystemInfo.MachineName();
        string stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss", Inv);
        _runDir = Path.Combine(_opt.OutRoot, $"benchmark_{_machine}_{stamp}");
        Directory.CreateDirectory(Path.Combine(_runDir, "shots"));

        // Vsync for the whole run (default off, so frame times are not capped at the refresh budget).
        // summary.json's system.vsync is read back from the display server, i.e. the mode actually in effect.
        DisplayServer.WindowSetVsyncMode(_opt.Vsync ? DisplayServer.VSyncMode.Enabled : DisplayServer.VSyncMode.Disabled);
        if (!_opt.Vsync) Engine.MaxFps = 0;

        GD.Print($"[Benchmark] Passes: {string.Join(",", PassIds())}; duration {_opt.Duration.ToString(Inv)} s + " +
                 $"{BenchmarkOptions.WarmupSeconds.ToString(Inv)} s warmup each, vsync {(_opt.Vsync ? "on" : "off")} (culture {CultureInfo.CurrentCulture.Name}). Output: {_runDir}");
    }

    public override void _Ready()
    {
        _overlay = new CanvasLayer { Layer = 120 };
        _label = new Label
        {
            Position = new Vector2(18, 14),
            LabelSettings = new LabelSettings { FontSize = 12, FontColor = new Color(0.93f, 0.9f, 0.84f, 0.55f) },
            MouseFilter = Control.MouseFilterEnum.Ignore,
        };
        _overlay.AddChild(_label);
        AddChild(_overlay);

        // GPU timing of the main viewport (ViewportGetMeasuredRenderTimeGpu stays 0 if the driver has no timestamps).
        RenderingServer.ViewportSetMeasureRenderTime(GetTree().Root.GetViewportRid(), true);
        _lastTicks = Time.GetTicksUsec();
        _lastGcPause = GC.GetTotalPauseDuration();
        _lastAllocBytes = GC.GetTotalAllocatedBytes(false);
    }

    public override void _ExitTree()
    {
        if (Instance == this) Instance = null;
    }

    private void OnWorldReady(LumenWorld world)
    {
        _world = world;
        _env = world.GetNode<WorldEnvironment>("WorldEnvironment");
        _camera = world.GetNodeOrNull<Camera3D>("Camera");
        _wisp = world.GetNode<Wisp>("Wisp");
        _seed = world.GetNodeOrNull<WorldGenerator>("World")?.Seed ?? 0;

        // The intro fade normally takes 3.5 s; finish it inside the 3 s warmup so it never reaches measured frames.
        world.IntroDuration = Mathf.Min(world.IntroDuration, (float)BenchmarkOptions.WarmupSeconds * 0.8f);
        // CameraRig is paused; the runner moves the camera (same Camera3D, same attributes/DOF).
        _camera?.SetProcess(false);

        // Sub-resources of Main.tscn may be shared across reloads: capture the authored state once and always
        // restore it before applying the pass's toggles.
        _authored ??= EffectState.Capture(_env);
        _authored.Apply(_env, Pass);

        _recorder.BeginPass(Pass.Id);
        _passStartTicks = Time.GetTicksUsec();
        _nextBlink = BlinkInterval;
        _nextShot = 0;
        _phase = Phase.Warmup;
        var fx = EffectState.Capture(_env);
        GD.Print($"[Benchmark] Pass {_passIndex + 1}/{_opt.Passes.Count}: {Pass.Id} (warmup) " +
                 $"ssao={fx.Ssao} ssr={fx.Ssr} volfog={fx.VolFog} glow={fx.Glow} dof_far={fx.DofFar} dof_near={fx.DofNear}");
    }

    // ------------------------------------------------------------------ per frame

    public override void _Process(double delta)
    {
        try
        {
            Step();
        }
        catch (Exception e)
        {
            Fail(GetTree(), e);
            _phase = Phase.Done;
        }
    }

    private void Step()
    {
        ulong now = Time.GetTicksUsec();
        double frameMs = (now - _lastTicks) / 1000.0;
        _lastTicks = now;
        // GC activity in the same interval that frameMs covers (cheap counters, no allocation).
        TimeSpan gcPause = GC.GetTotalPauseDuration();
        long allocBytes = GC.GetTotalAllocatedBytes(false);
        double gcPauseMs = (gcPause - _lastGcPause).TotalMilliseconds;
        double allocKb = (allocBytes - _lastAllocBytes) / 1024.0;
        _lastGcPause = gcPause;
        _lastAllocBytes = allocBytes;

        switch (_phase)
        {
            case Phase.Finishing:
                _quitIn -= frameMs / 1000.0;
                if (_quitIn <= 0)
                {
                    _phase = Phase.Done;
                    GetTree().Quit(0);
                }
                return;
            case Phase.Warmup:
            case Phase.Measure:
                break;
            default:
                return;
        }
        if (_world == null || !IsInstanceValid(_world) || _wisp == null) return;

        double D = _opt.Duration;
        double s = (now - _passStartTicks) / 1e6 - BenchmarkOptions.WarmupSeconds; // pass-local time; < 0 during warmup

        if (s >= D)
        {
            if (_phase == Phase.Measure) HandleScreenshot(s, D, frameMs, force: true);
            EndPass();
            return;
        }
        if (s >= 0 && _phase == Phase.Warmup)
        {
            _phase = Phase.Measure;
            GD.Print($"[Benchmark] Pass {_passIndex + 1}/{_opt.Passes.Count}: {Pass.Id} (measuring {D.ToString(Inv)} s)");
        }

        // Scripted calm: 0 → 1 → 0 over the pass (held at 0 during warmup), fed through the normal intent path.
        double calm = s < 0 ? 0.0 : 0.5 - 0.5 * Math.Cos(2.0 * Math.PI * s / D);
        var client = IntentClient.Instance;
        client?.InjectState((float)calm, Mathf.Clamp(0.3f + (float)calm * 0.6f, 0f, 1f), 1f);
        if (s >= 0 && s >= _nextBlink)
        {
            client?.InjectTrigger("blink");
            while (_nextBlink <= s) _nextBlink += BlinkInterval;
        }

        UpdateCamera(s, D);

        if (_phase == Phase.Measure)
        {
            double gpu = RenderingServer.ViewportGetMeasuredRenderTimeGpu(GetTree().Root.GetViewportRid());
            double cpu = Performance.GetMonitor(Performance.Monitor.TimeProcess) * 1000.0;
            _recorder.Add(new FrameSample(Engine.GetProcessFrames(), s, frameMs, cpu, gpu > 0 ? gpu : double.NaN, calm,
                                          GC.CollectionCount(0), GC.CollectionCount(1), GC.CollectionCount(2),
                                          gcPauseMs, allocKb));
            HandleScreenshot(s, D, frameMs);
        }

        // Rebuild the overlay text only when the displayed second changes: building it every frame would itself
        // allocate garbage each frame and trigger periodic GCs — the very hitches we are trying to measure.
        int secondsShown = (int)(_phase == Phase.Warmup ? Math.Ceiling(-s) : Math.Ceiling(D - s));
        if (secondsShown != _labelSeconds || _labelPass != _passIndex)
        {
            _labelSeconds = secondsShown;
            _labelPass = _passIndex;
            string phaseText = _phase == Phase.Warmup
                ? $"warmup {secondsShown.ToString(Inv)} s"
                : $"{secondsShown.ToString(Inv)} s";
            string text = $"BENCHMARK — pass {_passIndex + 1}/{_opt.Passes.Count}: {Pass.Id} — {phaseText}";
            if (text != _lastLabelText) { _label.Text = text; _lastLabelText = text; }
        }
    }

    /// <summary>
    /// Deterministic slow orbit around the wisp, as a function of pass-local time only: the camera sweeps
    /// ~130° from behind-inside to behind-outside of the loop while rising and widening with the calm curve,
    /// so the wisp stays centred and the crystal clusters lining the route (5.5–8.5 m off it) stay in frame.
    /// </summary>
    private void UpdateCamera(double s, double D)
    {
        if (_camera == null || _wisp == null) return;
        float u = (float)(s / D);                                   // −warmup/D .. 1
        float wave = 0.5f - 0.5f * Mathf.Cos(Mathf.Tau * u);       // 0 → 1 → 0 like calm
        Vector3 w = _wisp.GlobalPosition;
        float theta = _wisp.PathAngle;
        var fwd = new Vector3(-Mathf.Sin(theta), 0f, Mathf.Cos(theta));
        var outward = new Vector3(Mathf.Cos(theta), 0f, Mathf.Sin(theta));

        float az = Mathf.Lerp(-1.15f, 1.15f, u);                    // azimuth around the wisp (0 = straight behind)
        float dist = 11.5f + 4.5f * wave;
        float height = 6.0f + 3.5f * wave;
        Vector3 offset = (-fwd * Mathf.Cos(az) + outward * Mathf.Sin(az)) * dist + Vector3.Up * height;

        _camera.GlobalPosition = new Vector3(w.X, 0f, w.Z) + offset;
        Vector3 look = new Vector3(w.X, w.Y - 0.6f, w.Z) + fwd * 2.5f;
        if (!_camera.GlobalPosition.IsEqualApprox(look)) _camera.LookAt(look, Vector3.Up);
    }

    /// <summary>
    /// Screenshots at 0.25D / 0.5D / 0.75D. The overlay label is hidden shortly before the capture time so it is
    /// not in the image. GetImage() is a GPU readback and causes a small hitch on the capture frame; those frames
    /// are recorded as-is (stats stay honest, at most 3 frames per pass). PNG encoding/writing is deferred to the
    /// end of the pass, outside the measured window. At very low frame rates several shot times can fall into one
    /// frame; they then share that frame's image, and shots still due when the pass ends are taken then, so the
    /// three files always exist.
    /// </summary>
    private void HandleScreenshot(double s, double D, double frameMs, bool force = false)
    {
        if (_nextShot >= ShotFractions.Length) return;
        double at = ShotFractions[_nextShot] * D;
        double lead = Math.Max(0.25, 1.5 * frameMs / 1000.0);
        if (!force && s < at)
        {
            if (s >= at - lead) _overlay.Visible = false;
            return;
        }

        Image? img = GetViewport().GetTexture()?.GetImage();
        for (; _nextShot < ShotFractions.Length && (force || ShotFractions[_nextShot] * D <= s); _nextShot++)
        {
            double t = ShotFractions[_nextShot] * D;
            string file = Path.Combine(_runDir, "shots", $"{Pass.Id}_{t.ToString(Inv)}s.png");
            if (img != null) _pendingShots.Add((file, img));
            else GD.PushWarning($"[Benchmark] Screenshot unavailable: {file}");
        }
        _overlay.Visible = true;
    }

    private void EndPass()
    {
        GD.Print($"[Benchmark] Pass {Pass.Id} done: {_recorder.CurrentCount} frames.");
        foreach (var (file, img) in _pendingShots)
        {
            Error err = img.SavePng(file);
            if (err != Error.Ok) GD.PushWarning($"[Benchmark] Saving {file} failed: {err}");
        }
        _pendingShots.Clear();
        _overlay.Visible = true;

        if (_env != null && IsInstanceValid(_env)) _authored?.Apply(_env);
        _world = null;
        _wisp = null;
        _camera = null;
        _env = null;
        _passIndex++;

        if (_passIndex < _opt.Passes.Count)
        {
            _phase = Phase.Loading;
            Error err = GetTree().ReloadCurrentScene();
            if (err != Error.Ok) throw new InvalidOperationException($"ReloadCurrentScene failed: {err}");
            return;
        }
        Finish();
    }

    private void Finish()
    {
        string csv = Path.Combine(_runDir, "frames.csv");
        string summary = Path.Combine(_runDir, "summary.json");
        _recorder.WriteCsv(csv);
        string version = ProjectSettings.GetSetting("application/config/version", IntentClient.GameVersion).AsString();
        _recorder.WriteSummary(summary, version, _createdUtc, _machine, SystemInfo.Collect(GetTree().Root),
                               _opt.Duration, BenchmarkOptions.WarmupSeconds, _seed, SystemInfo.RefreshHz());

        GD.Print($"[Benchmark] Finished. Results: {_runDir}");
        _label.Text = $"BENCHMARK finished — results: {_runDir}";
        _phase = Phase.Finishing;
        _quitIn = 2.0; // keep the path on screen briefly, then quit with exit code 0
    }

    private static void Fail(SceneTree tree, Exception e)
    {
        GD.PushError($"[Benchmark] Failed: {e}");
        GD.PrintErr($"[Benchmark] Failed: {e.Message}");
        tree.Quit(1);
    }

    private IEnumerable<string> PassIds()
    {
        foreach (var p in _opt.Passes) yield return p.Id;
    }
}
