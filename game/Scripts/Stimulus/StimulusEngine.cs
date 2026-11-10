using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Godot;
using Lumen.Benchmark;
using Lumen.Inputs;
using Lumen.Net;
using Lumen.World;

namespace Lumen.Stimulus;

/// <summary>
/// SSVEP stimulus engine and selectable crystals (docs/STIMULUS.md v0.1).
///
/// - Frame-locked luminance L_k(i) = 0.5·(1 + sin(2π·f_k·i/R + φ_k)); i = frames drawn since the window's first frame,
///   R = refresh rate measured once at startup. No smoothing: the value written each frame is that pure function.
/// - One stimulus window at a time, opened when the wisp nears a dormant crystal cluster; the nearest dormant
///   on-screen clusters (≤ <see cref="MaxTargets"/>) flicker for <see cref="WindowSeconds"/>, then a cooldown.
/// - Markers: stim_start {targets, refresh_hz, window_s} in the frame whose image is the first flicker frame,
///   stim_end {reason, frames}. Targets (all nine codes) are announced once; IntentClient re-sends them on reconnect.
/// - select for a target of the open window awakens that crystal for good (burst, stays lit). Outside a window a
///   select is accepted only from the bridge's "simulator" backend (debug), otherwise ignored.
/// - Keys 1–9 select crystal_0..8 of the open window while the keyboard fallback is active.
///
/// Per-cluster intensity reaches crystal.gdshader through six vec4 material uniforms (stim_a/b/c, awake_a/b/c);
/// every crystal shard carries its cluster index in INSTANCE_CUSTOM.z. One material, at most six uniform writes a
/// frame, no MultiMesh buffer updates and no per-frame allocation.
///
/// User args (after "--"): --photodiode (top-left square mirroring crystal_0, window permanently on crystal_0),
/// --stim-off (no windows), --stim-log (log every window frame's luminance values), --stim-selftest=N (print the
/// formula for frames 0..N at startup). Disabled entirely in --bench mode.
/// </summary>
public partial class StimulusEngine : Node
{
    public static StimulusEngine? Instance { get; private set; }

    [Export] public double WindowSeconds { get; set; } = 4.0;
    /// <summary>A window opens when the nearest dormant cluster is this close to the wisp (m, horizontal).</summary>
    [Export] public float TriggerRadius { get; set; } = 9f;
    /// <summary>Other dormant clusters within this distance (and on screen) join the window.</summary>
    [Export] public float IncludeRadius { get; set; } = 24f;
    [Export] public int MaxTargets { get; set; } = 4;
    [Export] public double CooldownSeconds { get; set; } = 2.0;
    /// <summary>No window during the intro (light ignition / fade-in) after start or RestartIntro.</summary>
    [Export] public double StartDelaySeconds { get; set; } = 4.5;

    /// <summary>Number of crystals awakened since start / last <see cref="ResetCrystals"/> (for scoring).</summary>
    public int AwakenedCount { get; private set; }
    public bool IsWindowOpen => _open;
    /// <summary>Refresh rate R used in the luminance formula (measured once at startup).</summary>
    public double RefreshHz { get; private set; } = 60.0;
    /// <summary>
    /// Whether stimulus windows may open. Setting false closes an open window (stim_end "cancelled");
    /// use it e.g. on fair-mode screens outside the play phase.
    /// </summary>
    public bool Enabled
    {
        get => _enabled;
        set
        {
            if (_enabled == value) return;
            _enabled = value;
            if (!value) CloseWindow("cancelled");
        }
    }

    /// <summary>Raised when a crystal awakens: (crystal index, total awakened).</summary>
    public event Action<int, int>? CrystalAwakened;

    // Cached StringNames (no per-frame allocation).
    private static readonly StringName SnStimA = "stim_a";
    private static readonly StringName SnStimB = "stim_b";
    private static readonly StringName SnStimC = "stim_c";
    private static readonly StringName SnAwakeA = "awake_a";
    private static readonly StringName SnAwakeB = "awake_b";
    private static readonly StringName SnAwakeC = "awake_c";
    private static readonly StringName SnColor = "color";
    private static readonly StringName SnIntensity = "intensity";
    private static Shader? _haloShader;

    private const int N = StimulusTargets.Count;
    private const float BurstPeak = 3.2f;
    private const float AwakenAnimSeconds = 3.2f;
    private const float LightEnergyDormant = 0.7f, LightRangeDormant = 5.5f;
    private const float LightEnergyAwake = 3.4f, LightRangeAwake = 10f;
    private const float HaloAwake = 0.4f, HaloBurst = 0.5f;

    private bool _enabled;
    private bool _photodiode;
    private bool _log;
    private bool _useDrawnFrames;

    private WorldGenerator? _gen;
    private Wisp? _wisp;
    private ShaderMaterial? _mat;
    private StimulusOverlay? _overlay;
    private readonly Vector3[] _pos = new Vector3[N];
    private readonly Color[] _color = new Color[N];
    private readonly OmniLight3D?[] _lights = new OmniLight3D?[N];
    private readonly MeshInstance3D?[] _halos = new MeshInstance3D?[N];
    private readonly ShaderMaterial?[] _haloMats = new ShaderMaterial?[N];
    private int _clusters;

    // Per-cluster state.
    private readonly bool[] _awake = new bool[N];
    private readonly float[] _awakeT = new float[N];      // seconds since awakening; < 0 = not animating
    private readonly float[] _awakeVal = new float[12];   // shader awake_*; 3 × vec4
    private readonly float[] _stimVal = new float[12];    // shader stim_*; 3 × vec4
    private bool _awakeDirty = true;
    private bool _stimDirty = true;
    private readonly List<Node> _effects = new();

    // Window state.
    private bool _open;
    private readonly int[] _win = new int[N];
    private int _winCount;
    private long _winStartFrame;
    private long _winFrames;
    private double _cooldown;
    private int _windowsOpened;

    // Scratch for target picking (no allocation).
    private readonly int[] _cand = new int[N];
    private readonly float[] _candDist = new float[N];

    public override void _EnterTree() => Instance = this;

    public override void _ExitTree()
    {
        if (Instance == this) Instance = null;
        var c = IntentClient.Instance;
        if (c != null) c.SelectReceived -= OnSelect;
    }

    public override void _Ready()
    {
        if (BenchmarkOptions.IsRequested)
        {
            // Benchmark: no windows, no markers, no input, so measurements stay comparable with earlier runs.
            GD.Print("[Stimulus] Benchmark mode: stimulus disabled.");
            SetProcess(false);
            SetProcessUnhandledInput(false);
            return;
        }

        // Before IntentClient (priority 0): a stim_start queued here is flushed by IntentClient's Poll() in the same
        // frame, and a select received there closes the window before this frame is drawn.
        ProcessPriority = -100;

        bool stimOff = false;
        int selftest = -1;
        foreach (string arg in OS.GetCmdlineUserArgs())
        {
            if (arg == "--photodiode") _photodiode = true;
            else if (arg == "--stim-off") stimOff = true;
            else if (arg == "--stim-log") _log = true;
            else if (arg.StartsWith("--stim-selftest=", StringComparison.Ordinal)
                     && int.TryParse(arg["--stim-selftest=".Length..], NumberStyles.Integer, CultureInfo.InvariantCulture, out int n))
                selftest = n;
        }

        MeasureRefreshRate();
        // Frames actually drawn, so a frame that is processed but not rendered (minimised window, low-processor
        // mode) does not advance the stimulus. The headless display server never draws, so it counts processed frames.
        _useDrawnFrames = DisplayServer.GetName() != "headless";

        _gen = GetNodeOrNull<WorldGenerator>("../World");
        _wisp = GetNodeOrNull<Wisp>("../Wisp");
        _mat = _gen?.CrystalMaterial as ShaderMaterial;
        if (_gen == null || _wisp == null || _mat == null)
        {
            GD.PushError("[Stimulus] World, Wisp or crystal ShaderMaterial missing; stimulus disabled.");
            SetProcess(false);
            SetProcessUnhandledInput(false);
            return;
        }
        _clusters = Math.Min(N, _gen.Crystals.Count);
        for (int k = 0; k < _clusters; k++)
        {
            var cc = _gen.Crystals[k];
            int idx = StimulusTargets.IndexOf(cc.Id);
            if (idx != k) GD.PushWarning($"[Stimulus] Unexpected crystal id order: {cc.Id} at {k}");
            _pos[k] = cc.Position;
            _color[k] = cc.Color;
            _lights[k] = _gen.GetNodeOrNull<OmniLight3D>($"CrystalLight{k}");
            if (_log) GD.Print($"[Stimulus] {cc.Id} at ({cc.Position.X:0.0}, {cc.Position.Z:0.0}), {cc.Position.Length():0.0} m from centre");
        }

        for (int j = 0; j < 12; j++) { _stimVal[j] = -1f; _awakeVal[j] = 0f; }
        for (int k = 0; k < N; k++) _awakeT[k] = -1f;
        PushUniforms();

        _overlay = new StimulusOverlay { Name = "StimulusOverlay", PhotodiodeEnabled = _photodiode };
        AddChild(_overlay);

        _enabled = !stimOff;
        _cooldown = _photodiode ? 0.0 : StartDelaySeconds;

        var client = IntentClient.Instance;
        if (client != null)
        {
            client.SelectReceived += OnSelect;
            var targets = new List<IntentTarget>(N);
            for (int k = 0; k < N; k++) targets.Add(new IntentTarget(StimulusTargets.Ids[k], StimulusTargets.Codes[k]));
            client.SendTargets(targets); // remembered by IntentClient and re-sent after every (re)connect
        }

        if (DisplayServer.WindowGetVsyncMode() == DisplayServer.VSyncMode.Disabled)
            GD.PushWarning("[Stimulus] V-Sync is off: frame-locked frequencies are only exact when frames are presented at R.");
        GD.Print($"[Stimulus] Ready: R={RefreshHz.ToString("0.###", CultureInfo.InvariantCulture)} Hz, window {WindowSeconds} s, " +
                 $"clusters={_clusters}, counter={(_useDrawnFrames ? "frames_drawn" : "process_frames (headless)")}, " +
                 $"mode={(_photodiode ? "photodiode" : _enabled ? "normal" : "stim-off")}");
        if (selftest >= 0) SelfTest(selftest);
    }

    private void MeasureRefreshRate()
    {
        double r = DisplayServer.ScreenGetRefreshRate();
        if (r > 0 && double.IsFinite(r))
        {
            RefreshHz = r;
            GD.Print($"[Stimulus] Screen refresh rate {r.ToString("0.###", CultureInfo.InvariantCulture)} Hz");
        }
        else
        {
            RefreshHz = 60.0;
            GD.Print($"[Stimulus] Screen refresh rate unavailable ({r.ToString(CultureInfo.InvariantCulture)}); using fallback R=60 Hz");
        }
    }

    private void SelfTest(int frames)
    {
        var inv = CultureInfo.InvariantCulture;
        var sb = new StringBuilder();
        foreach (double r in new[] { RefreshHz, 60.0, 144.0 })
            for (int k = 0; k < N; k++)
                for (int i = 0; i <= frames; i++)
                    sb.Append("STIMTEST ").Append(k).Append(' ').Append(r.ToString("R", inv)).Append(' ').Append(i).Append(' ')
                      .Append(StimulusTargets.Luminance(k, i, r).ToString("R", inv)).Append('\n');
        GD.Print(sb.ToString().TrimEnd('\n'));
        for (int k = 0; k < N; k++) GD.Print($"STIMCODE {StimulusTargets.Ids[k]} {StimulusTargets.Codes[k]}");
    }

    // ------------------------------------------------------------------ per frame

    private long FrameCounter() => _useDrawnFrames && !_trailer ? (long)Engine.GetFramesDrawn() : (long)Engine.GetProcessFrames();

    public override void _Process(double delta)
    {
        float dt = (float)delta;

        // The window lasts exactly round(window_s · R) stimulus frames (i = 0 .. N-1): frame-locked like the
        // flicker itself, so it equals window_s at the nominal refresh rate (and game time under --fixed-fps).
        if (_open && FrameCounter() - _winStartFrame >= _winFrames) CloseWindow("timeout");
        if (!_open && _enabled)
        {
            if (_cooldown > 0) _cooldown -= delta;
            if (_cooldown <= 0) TryOpenWindow();
        }
        if (_open) UpdateFlicker();

        if (_trailer) FadeShimmer(dt);
        AnimateAwakenings(dt);
        PushUniforms();
    }

    private void UpdateFlicker()
    {
        long i = FrameCounter() - _winStartFrame;
        if (_trailer)
        {
            UpdateShimmer(i);
            return;
        }
        double r = RefreshHz;
        for (int n = 0; n < _winCount; n++)
        {
            int k = _win[n];
            _stimVal[k] = (float)StimulusTargets.Luminance(k, i, r);
        }
        _stimDirty = true;
        if (_photodiode) _overlay?.SetPhotodiode(_stimVal[0] >= 0f ? _stimVal[0] : 0f);
        _overlay?.SetProgress((float)(i + 1) / _winFrames);
        if (_log) LogFrame(i);
    }

    private void LogFrame(long i)
    {
        var inv = CultureInfo.InvariantCulture;
        var sb = new StringBuilder("[Stimulus] frame i=");
        sb.Append(i).Append(" R=").Append(RefreshHz.ToString("R", inv));
        for (int n = 0; n < _winCount; n++)
            sb.Append(' ').Append(StimulusTargets.Ids[_win[n]]).Append('=').Append(_stimVal[_win[n]].ToString("R", inv));
        GD.Print(sb.ToString());
    }

    private void PushUniforms()
    {
        if (_mat == null) return;
        if (_stimDirty)
        {
            _stimDirty = false;
            _mat.SetShaderParameter(SnStimA, new Vector4(_stimVal[0], _stimVal[1], _stimVal[2], _stimVal[3]));
            _mat.SetShaderParameter(SnStimB, new Vector4(_stimVal[4], _stimVal[5], _stimVal[6], _stimVal[7]));
            _mat.SetShaderParameter(SnStimC, new Vector4(_stimVal[8], _stimVal[9], _stimVal[10], _stimVal[11]));
        }
        if (_awakeDirty)
        {
            _awakeDirty = false;
            _mat.SetShaderParameter(SnAwakeA, new Vector4(_awakeVal[0], _awakeVal[1], _awakeVal[2], _awakeVal[3]));
            _mat.SetShaderParameter(SnAwakeB, new Vector4(_awakeVal[4], _awakeVal[5], _awakeVal[6], _awakeVal[7]));
            _mat.SetShaderParameter(SnAwakeC, new Vector4(_awakeVal[8], _awakeVal[9], _awakeVal[10], _awakeVal[11]));
        }
    }

    // ------------------------------------------------------------------ windows

    private void TryOpenWindow()
    {
        if (_photodiode)
        {
            _win[0] = 0;
            OpenWindow(1);
            return;
        }
        if (_wisp == null) return;

        Vector3 wp = _wisp.GlobalPosition;
        float nearest = float.MaxValue;
        for (int k = 0; k < _clusters; k++)
        {
            if (_awake[k]) continue;
            float d = HorizontalDistance(wp, _pos[k]);
            if (d < nearest) nearest = d;
        }
        if (nearest > TriggerRadius) return;

        // Dormant clusters within IncludeRadius that are on screen, nearest first (insertion sort, ≤ 9 items).
        Camera3D? cam = GetViewport()?.GetCamera3D();
        int count = 0;
        for (int k = 0; k < _clusters; k++)
        {
            if (_awake[k]) continue;
            float d = HorizontalDistance(wp, _pos[k]);
            if (d > IncludeRadius) continue;
            if (!OnScreen(cam, k)) continue;
            int j = count++;
            while (j > 0 && _candDist[j - 1] > d)
            {
                _cand[j] = _cand[j - 1];
                _candDist[j] = _candDist[j - 1];
                j--;
            }
            _cand[j] = k;
            _candDist[j] = d;
        }
        if (count == 0) return;
        if (_log) LogCandidates(wp);
        int take = Math.Min(count, Math.Max(1, MaxTargets));
        for (int n = 0; n < take; n++) _win[n] = _cand[n];
        OpenWindow(take);
    }

    private void LogCandidates(Vector3 wp)
    {
        Camera3D? cam = GetViewport()?.GetCamera3D();
        var sb = new StringBuilder("[Stimulus] candidates:");
        for (int k = 0; k < _clusters; k++)
            sb.Append(' ').Append(k).Append(_awake[k] ? "(awake)" : "").Append('=')
              .Append(HorizontalDistance(wp, _pos[k]).ToString("0.0", CultureInfo.InvariantCulture))
              .Append(OnScreen(cam, k) ? "v" : "");
        GD.Print(sb.ToString());
    }

    /// <summary>Any part of the cluster (base, middle or tip) inside the camera frustum. No camera → assume visible.</summary>
    private bool OnScreen(Camera3D? cam, int k)
    {
        if (cam == null) return true;
        Vector3 p = _pos[k];
        return cam.IsPositionInFrustum(p + Vector3.Up * 0.2f)
            || cam.IsPositionInFrustum(p + Vector3.Up * 1.0f)
            || cam.IsPositionInFrustum(p + Vector3.Up * 2.0f);
    }

    private static float HorizontalDistance(Vector3 a, Vector3 b)
    {
        float dx = a.X - b.X, dz = a.Z - b.Z;
        return Mathf.Sqrt(dx * dx + dz * dz);
    }

    private void OpenWindow(int count)
    {
        _winCount = count;
        _open = true;
        _windowsOpened++;
        _winStartFrame = FrameCounter(); // this frame's image is i = 0
        _winFrames = Math.Max(1L, (long)Math.Round(WindowSeconds * (_trailer ? TrailerFps : RefreshHz)));

        var ids = new List<string>(count);
        for (int n = 0; n < count; n++) ids.Add(StimulusTargets.Ids[_win[n]]);

        string? keys = null;
        if (KeyboardActive())
        {
            var sb = new StringBuilder();
            for (int n = 0; n < count; n++)
            {
                if (n > 0) sb.Append("   ");
                sb.Append(_win[n] + 1);
            }
            keys = sb.ToString();
        }
        _overlay?.ShowWindow(keys);

        IntentClient.Instance?.SendMarker("stim_start", new Dictionary<string, object?>
        {
            ["targets"] = ids,
            ["refresh_hz"] = RefreshHz,
            ["window_s"] = WindowSeconds,
        });
        GD.Print($"[Stimulus] Window #{_windowsOpened} open: [{string.Join(", ", ids)}] at frame {_winStartFrame}, {_winFrames} frames");
    }

    private void CloseWindow(string reason)
    {
        if (!_open) return;
        long frames = FrameCounter() - _winStartFrame; // flicker frames presented: i = 0 .. frames-1
        _open = false;
        for (int n = 0; n < _winCount; n++)
        {
            int k = _win[n];
            if (_trailer && !_awake[k] && _stimVal[k] >= 0f) _shimmerFade[k] = _stimVal[k]; // glide back to dormant
            else _stimVal[k] = -1f;
        }
        _stimDirty = true;
        _winCount = 0;
        _overlay?.HideWindow();
        if (_photodiode) _overlay?.SetPhotodiode(0f);
        _cooldown = _photodiode ? 0.0 : CooldownSeconds;

        IntentClient.Instance?.SendMarker("stim_end", new Dictionary<string, object?>
        {
            ["reason"] = reason,
            ["frames"] = frames,
        });
        GD.Print($"[Stimulus] Window #{_windowsOpened} closed: {reason}, {frames} frames");
    }

    private bool InWindow(int k)
    {
        for (int n = 0; n < _winCount; n++)
            if (_win[n] == k) return true;
        return false;
    }

    // ------------------------------------------------------------------ selection

    private void OnSelect(string target, float confidence)
    {
        int k = StimulusTargets.IndexOf(target);
        if (k < 0 || k >= _clusters)
        {
            GD.Print($"[Stimulus] select '{target}' ignored: unknown target");
            return;
        }

        if (_open && InWindow(k))
        {
            CloseWindow("selected");
            if (_photodiode)
            {
                GD.Print($"[Stimulus] select {target} ({confidence:0.00}) in photodiode mode: window restarted, no awakening");
                return;
            }
            Awaken(k, confidence);
            return;
        }

        string? backend = IntentClient.Instance?.IsBridgeConnected == true ? IntentClient.Instance.Backend : null;
        if (backend == "simulator")
        {
            if (_awake[k]) GD.Print($"[Stimulus] select {target}: already awake (simulator, outside window)");
            else
            {
                GD.Print($"[Stimulus] select {target} accepted outside window (simulator debug)");
                Awaken(k, confidence);
            }
            return;
        }
        GD.Print($"[Stimulus] select {target} ignored: {(_open ? "not in the open window" : "no open window")} (backend={backend ?? "none"})");
    }

    private void Awaken(int k, float confidence) => Awaken(k, confidence, true);

    private void Awaken(int k, float confidence, bool burst)
    {
        if (_awake[k]) return;
        _awake[k] = true;
        // Without the burst the cluster settles at its permanent glow on the next frame.
        _awakeT[k] = burst ? 0f : AwakenAnimSeconds;
        AwakenedCount++;

        if (burst)
        {
            var fx = new CrystalAwakening(_color[k]) { Name = $"Awakening{k}", Position = _pos[k] };
            _effects.Add(fx);
            fx.TreeExiting += () => _effects.Remove(fx);
            (_gen as Node ?? this).AddChild(fx);
        }

        // Persistent soft glow around the awakened cluster (never part of a stimulus: awake crystals don't flicker).
        _haloShader ??= GD.Load<Shader>("res://Shaders/halo.gdshader");
        var haloMat = new ShaderMaterial { Shader = _haloShader, RenderPriority = 1 };
        haloMat.SetShaderParameter(SnColor, _color[k]);
        haloMat.SetShaderParameter(SnIntensity, 0f);
        var halo = new MeshInstance3D
        {
            Name = $"AwakeHalo{k}",
            Mesh = new QuadMesh { Size = new Vector2(3.6f, 3.6f) },
            MaterialOverride = haloMat,
            CastShadow = GeometryInstance3D.ShadowCastingSetting.Off,
            Position = _pos[k] + Vector3.Up * 1.0f,
        };
        _halos[k] = halo;
        _haloMats[k] = haloMat;
        (_gen as Node ?? this).AddChild(halo);

        GD.Print($"[Stimulus] {StimulusTargets.Ids[k]} AWAKENED (confidence {confidence:0.00}); awakened={AwakenedCount}");
        IntentClient.Instance?.SendMarker("crystal_awakened", new Dictionary<string, object?>
        {
            ["target"] = StimulusTargets.Ids[k],
            ["confidence"] = Math.Round(confidence, 3),
            ["awakened"] = AwakenedCount,
        });
        CrystalAwakened?.Invoke(k, AwakenedCount);
    }

    private void AnimateAwakenings(float dt)
    {
        for (int k = 0; k < _clusters; k++)
        {
            if (_awakeT[k] < 0f) continue;
            float t = _awakeT[k] += dt;
            float v;
            if (t >= AwakenAnimSeconds)
            {
                _awakeT[k] = -1f;
                v = 1f;
            }
            else
            {
                // Fast flare (≈ 80 ms) to the peak, then an exponential settle to the permanent glow.
                // Trailer mode: softer, slower single swell (photosensitivity rule, docs/TRAILER.md).
                float rise = Mathf.SmoothStep(0f, _trailer ? TrailerBurstRise : 0.08f, t);
                float settle = Mathf.Exp(-t * (_trailer ? 1.3f : 1.9f));
                v = rise * (1f + (_trailer ? TrailerBurstPeak : BurstPeak) * settle);
            }
            _awakeVal[k] = v;
            _awakeDirty = true;

            var light = _lights[k];
            if (light != null)
            {
                float burst = Mathf.Max(0f, v - 1f) / BurstPeak; // 0..1
                float lit = Mathf.Clamp(v, 0f, 1f);
                light.LightEnergy = Mathf.Lerp(LightEnergyDormant, LightEnergyAwake, lit) + burst * 2.5f;
                light.OmniRange = Mathf.Lerp(LightRangeDormant, LightRangeAwake, lit) + burst * 3f;
            }
            _haloMats[k]?.SetShaderParameter(SnIntensity,
                HaloAwake * Mathf.Clamp(v, 0f, 1f) + HaloBurst * Mathf.Max(0f, v - 1f) / BurstPeak);
        }
    }

    // ------------------------------------------------------------------ input

    private static bool KeyboardActive() =>
        KeyboardFallback.Instance?.IsActive ?? !(IntentClient.Instance?.IsBridgeConnected ?? false);

    public override void _UnhandledInput(InputEvent @event)
    {
        if (@event is not InputEventKey { Pressed: true, Echo: false } key) return;
        int n = key.Keycode switch
        {
            >= Key.Key1 and <= Key.Key9 => (int)(key.Keycode - Key.Key1),
            >= Key.Kp1 and <= Key.Kp9 => (int)(key.Keycode - Key.Kp1),
            _ => -1,
        };
        if (n < 0 || !KeyboardActive()) return;
        GetViewport().SetInputAsHandled();
        if (!_open || !InWindow(n)) return; // keys only pick crystals of the open window
        string id = StimulusTargets.Ids[n];
        if (IntentClient.Instance != null) IntentClient.Instance.InjectSelect(id, 1f); // same path as the bridge (HUD toast too)
        else OnSelect(id, 1f);
    }

    // ------------------------------------------------------------------ trailer (Scripts/Trailer)

    /// <summary>
    /// Trailer mode (docs/TRAILER.md): no automatic windows and no overlay; windows are opened and resolved by the
    /// trailer director (<see cref="OpenWindow(IReadOnlyList{string})"/>, <see cref="ForceSelect"/>). Windowed
    /// crystals show a gentle ≤ 2 Hz sine shimmer instead of the SSVEP flicker (photosensitivity rule), the window
    /// clock counts processed frames at <see cref="TrailerFps"/>, and the awakening burst swells in softly.
    /// Never set in the normal game.
    /// </summary>
    public bool TrailerMode
    {
        get => _trailer;
        set
        {
            _trailer = value;
            if (!value) return;
            Enabled = false;
            if (_overlay != null) _overlay.Visible = false;
        }
    }
    public double TrailerFps { get; set; } = 30.0;
    /// <summary>Shimmer frequency (Hz, ≤ 2), luminance centre and amplitude (L = Mid + Amp·sin), fade-in seconds.</summary>
    public float TrailerShimmerHz { get; set; } = 0.75f;
    public float TrailerShimmerMid { get; set; } = 0.6f;
    public float TrailerShimmerAmp { get; set; } = 0.25f;
    public float TrailerShimmerFadeIn { get; set; } = 0.8f;
    /// <summary>Luminance that matches the dormant look (start/end of the shimmer glide).</summary>
    public float TrailerShimmerRest { get; set; } = 0.14f;
    public float TrailerBurstRise { get; set; } = 0.45f;
    public float TrailerBurstPeak { get; set; } = 2.0f;

    public int ClusterCount => _clusters;
    public Vector3 ClusterPosition(int k) => _pos[k];
    public Color ClusterColor(int k) => _color[k];
    public bool IsAwake(int k) => k >= 0 && k < _clusters && _awake[k];

    private bool _trailer;
    private readonly float[] _shimmerFade = { -1f, -1f, -1f, -1f, -1f, -1f, -1f, -1f, -1f };

    /// <summary>Open a window on exactly these (dormant) targets now; closes any open window first.</summary>
    public bool OpenWindow(IReadOnlyList<string> ids)
    {
        CloseWindow("cancelled");
        int count = 0;
        foreach (string id in ids)
        {
            int k = StimulusTargets.IndexOf(id);
            if (k < 0 || k >= _clusters || _awake[k] || InWindowPrefix(k, count)) continue;
            _shimmerFade[k] = -1f;
            _win[count++] = k;
        }
        if (count == 0) return false;
        OpenWindow(count);
        if (_open) UpdateFlicker(); // first window frame already shows i = 0
        PushUniforms();
        return true;
    }

    private bool InWindowPrefix(int k, int count)
    {
        for (int n = 0; n < count; n++)
            if (_win[n] == k) return true;
        return false;
    }

    /// <summary>Select a target as if the bridge had decided (closes the window, awakens with the burst).</summary>
    public void ForceSelect(string id)
    {
        int k = StimulusTargets.IndexOf(id);
        if (k < 0 || k >= _clusters) return;
        if (_open && InWindow(k)) CloseWindow("selected");
        Awaken(k, 1f, true);
    }

    /// <summary>Awaken a cluster at once, already settled at its permanent glow (no burst, no sparks).</summary>
    public void AwakenImmediately(string id)
    {
        int k = StimulusTargets.IndexOf(id);
        if (k < 0 || k >= _clusters) return;
        if (_open && InWindow(k)) CloseWindow("cancelled");
        _shimmerFade[k] = -1f;
        _stimVal[k] = -1f;
        _stimDirty = true;
        Awaken(k, 1f, false);
    }

    private void UpdateShimmer(long i)
    {
        double s = i / TrailerFps;
        float fade = Mathf.SmoothStep(0f, 1f, (float)(s / Math.Max(0.01, TrailerShimmerFadeIn)));
        for (int n = 0; n < _winCount; n++)
        {
            int k = _win[n];
            // Each windowed crystal breathes on its own phase so they read as separate candidates.
            double ph = Mathf.Tau * n / 3.0 - Math.PI / 2.0;
            float l = TrailerShimmerMid + TrailerShimmerAmp * (float)Math.Sin(Mathf.Tau * TrailerShimmerHz * s + ph);
            _stimVal[k] = Mathf.Lerp(TrailerShimmerRest, l, fade);
        }
        _stimDirty = true;
    }

    private void FadeShimmer(float dt)
    {
        for (int k = 0; k < _clusters; k++)
        {
            if (_shimmerFade[k] < 0f) continue;
            float v = Mathf.MoveToward(_stimVal[k], TrailerShimmerRest, dt / 0.9f);
            if (Mathf.IsEqualApprox(v, TrailerShimmerRest) || _awake[k])
            {
                _shimmerFade[k] = -1f;
                v = -1f;
            }
            _stimVal[k] = v;
            _stimDirty = true;
        }
    }

    // ------------------------------------------------------------------ reset

    /// <summary>All crystals back to dormant, any open window closed (stim_end "cancelled"), intro delay restarted.</summary>
    public void ResetCrystals()
    {
        CloseWindow("cancelled");
        for (int k = 0; k < N; k++)
        {
            _awake[k] = false;
            _awakeT[k] = -1f;
            var light = _lights[k];
            if (light != null)
            {
                light.LightEnergy = LightEnergyDormant;
                light.OmniRange = LightRangeDormant;
            }
            _halos[k]?.QueueFree();
            _halos[k] = null;
            _haloMats[k] = null;
        }
        for (int j = 0; j < 12; j++) _awakeVal[j] = 0f;
        _awakeDirty = true;
        foreach (Node fx in _effects.ToArray()) fx.QueueFree();
        _effects.Clear();
        AwakenedCount = 0;
        _cooldown = _photodiode ? 0.0 : StartDelaySeconds;
        PushUniforms();
        GD.Print("[Stimulus] Crystals reset to dormant");
    }
}
