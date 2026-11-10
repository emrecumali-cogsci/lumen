using System.Collections.Generic;
using Godot;
using Lumen.Benchmark;
using Lumen.Net;

namespace Lumen.World;

/// <summary>
/// Main scene controller. Listens to intents, smooths calm, and maps the player's state onto the
/// world: light radius, fog density, shader reveal radius, vignette. Blink → light pulse.
/// </summary>
public partial class LumenWorld : Node3D
{
    [Export] public float CalmSmoothing { get; set; } = 1.4f;
    [Export] public float PulseDuration { get; set; } = 2.4f;
    [Export] public float BlinkCooldown { get; set; } = 0.45f;
    [Export] public float IntroDuration { get; set; } = 3.5f;
    [Export] public float FogDensityRestless { get; set; } = 0.085f;
    [Export] public float FogDensityCalm { get; set; } = 0.016f;
    [Export] public float RevealRadiusRestless { get; set; } = 2.6f;
    [Export] public float RevealRadiusCalm { get; set; } = 13f;

    // Cached StringNames: passing a string literal allocates a new StringName on every call, which at
    // hundreds of FPS produces steady garbage and periodic .NET GC hitches (see docs/perf, G1 notes).
    private static readonly StringName SnPulseOrigin = "pulse_origin";
    private static readonly StringName SnWispPosition = "wisp_position";
    private static readonly StringName SnRevealRadius = "reveal_radius";
    private static readonly StringName SnLumenCalm = "lumen_calm";
    private static readonly StringName SnPulseRadius = "pulse_radius";
    private static readonly StringName SnPulseIntensity = "pulse_intensity";
    private static readonly StringName SnVignette = "vignette";
    private static readonly StringName SnFade = "fade";

    /// <summary>
    /// Freeze the intro (light ignition, fade-in) at its start, leaving the world dark.
    /// Used by the session's signal-check stage, where only the sky should be visible.
    /// </summary>
    [Export] public bool HoldIntro { get; set; }

    /// <summary>
    /// Pin calm to a fixed value and ignore incoming `state` calm, or null to follow the bridge.
    /// Used during the awakening, where the live calm reading is what is being measured.
    /// Signal quality keeps updating either way.
    /// </summary>
    public float? CalmOverride
    {
        get => _calmOverride;
        set
        {
            _calmOverride = value;
            if (value.HasValue) _calmTarget = Mathf.Clamp(value.Value, 0f, 1f);
        }
    }

    public float Calm => _calm;

    /// <summary>Set the smoothed calm and its target at once, without the usual glide (trailer director).</summary>
    public void ForceCalm(float calm)
    {
        _calm = Mathf.Clamp(calm, 0f, 1f);
        _calmTarget = _calm;
    }
    public float Quality => _quality;

    private Wisp _wisp = null!;
    private WorldEnvironment _env = null!;
    private WorldGenerator? _generator;
    private GpuParticles3D? _motes;
    private ShaderMaterial? _post;

    private float _calmTarget = 0.45f;
    private float _calm = 0.3f;
    private float? _calmOverride;
    private float _quality = 1f;
    private float _time;
    private float _pulseT = -1f;
    private float _pulseMaxRadius;
    private float _lastPulseAt = -10f;
    private double _quitAfter = -1;
    private double _restartAt = -1;
    private double _clock; // never reset (unlike _time), for dev tools
    private string? _shotPath;
    private readonly List<double> _shotTimes = new();

    public override void _Ready()
    {
        _wisp = GetNode<Wisp>("Wisp");
        _env = GetNode<WorldEnvironment>("WorldEnvironment");
        _generator = GetNodeOrNull<WorldGenerator>("World");
        _motes = GetNodeOrNull<GpuParticles3D>("Motes");
        _post = GetNodeOrNull<ColorRect>("PostFx/Screen")?.Material as ShaderMaterial;

        ParseUserArgs();

        var client = IntentClient.Instance;
        if (client == null)
        {
            GD.PushError("[LumenWorld] IntentClient autoload missing.");
        }
        else
        {
            client.StateReceived += OnState;
            client.TriggerReceived += OnTrigger;
            client.MoveReceived += OnMove;
            client.SelectReceived += OnSelect;
            client.Connected += OnConnected;
            if (client.IsBridgeConnected) OnConnected();
        }

        ApplyWorldState(0f);
        GD.Print($"[LumenWorld] Ready. Seed={_generator?.Seed}, crystals={_generator?.Crystals.Count ?? 0}");

        // --bench: a scripted source drives this scene through the normal intent signals.
        if (BenchmarkOptions.IsRequested) BenchmarkRunner.Attach(this);
        // --trailer: the trailer director (Scripts/Trailer) scripts calm, events and camera for Movie Maker.
        else if (Lumen.Trailer.TrailerOptions.IsRequested) Lumen.Trailer.TrailerDirector.Attach(this);
    }

    /// <summary>
    /// Optional command-line tools (after "--"):
    ///   --quit-after-seconds=8           quit after N seconds of game time
    ///   --screenshot=shots/lumen.png     save PNG screenshots (needs a real renderer, not --headless)
    ///   --screenshot-at=4,7.5            at these times in seconds (default 5); index is appended
    ///   --restart-intro-at=6             call RestartIntro() once at this time (dev test)
    /// </summary>
    private void ParseUserArgs()
    {
        var inv = System.Globalization.CultureInfo.InvariantCulture;
        foreach (var arg in OS.GetCmdlineUserArgs())
        {
            if (arg.StartsWith("--quit-after-seconds=", System.StringComparison.Ordinal)
                && double.TryParse(arg["--quit-after-seconds=".Length..], inv, out double q))
                _quitAfter = q;
            else if (arg.StartsWith("--restart-intro-at=", System.StringComparison.Ordinal)
                && double.TryParse(arg["--restart-intro-at=".Length..], inv, out double ra))
                _restartAt = ra;
            else if (arg.StartsWith("--screenshot=", System.StringComparison.Ordinal))
                _shotPath = arg["--screenshot=".Length..];
            else if (arg.StartsWith("--screenshot-at=", System.StringComparison.Ordinal))
                foreach (var part in arg["--screenshot-at=".Length..].Split(','))
                    if (double.TryParse(part, inv, out double t)) _shotTimes.Add(t);
        }
        if (_shotPath != null && _shotTimes.Count == 0) _shotTimes.Add(5.0);
        _shotTimes.Sort();
    }

    private void TakeScreenshots()
    {
        if (_shotPath == null || _shotTimes.Count == 0 || _clock < _shotTimes[0]) return;
        _shotTimes.RemoveAt(0);
        string path = _shotPath;
        int dot = path.LastIndexOf('.');
        string stem = dot > 0 ? path[..dot] : path;
        string file = $"{stem}_{_clock:00.0}s.png";
        Image? img = GetViewport().GetTexture()?.GetImage();
        if (img == null) { GD.PushWarning("[LumenWorld] Screenshot unavailable (headless renderer?)"); return; }
        Error err = img.SavePng(file);
        GD.Print($"[LumenWorld] Screenshot {file}: {err}");
    }

    public override void _ExitTree()
    {
        var client = IntentClient.Instance;
        if (client == null) return;
        client.StateReceived -= OnState;
        client.TriggerReceived -= OnTrigger;
        client.MoveReceived -= OnMove;
        client.SelectReceived -= OnSelect;
        client.Connected -= OnConnected;
    }

    /// <summary>
    /// Restart the opening of the scene without reloading it: the light returns to the start of its path and
    /// re-ignites over <see cref="IntroDuration"/>, the darkness and fog return, the post-fx fades in from
    /// black again, and any running pulse is cleared. The world layout (seed) is unchanged.
    /// Intended for the fair mode between sessions (cheaper and smoother than a scene reload).
    /// </summary>
    /// <param name="calm">Starting calm (both the smoothed value and the target), e.g. 0.3.</param>
    public void RestartIntro(float calm = 0.3f)
    {
        _time = 0f;
        _calm = Mathf.Clamp(calm, 0f, 1f);
        _calmTarget = _calm;
        _pulseT = -1f;
        _lastPulseAt = -10f;
        _wisp.ResetToStart();
        _wisp.Calm = _calm;
        GetNodeOrNull<CameraRig>("Camera")?.Snap(_calm); // no glide across the world after the jump
        ApplyWorldState(0f);
        GetNodeOrNull<Lumen.Stimulus.StimulusEngine>("Stimulus")?.ResetCrystals(); // dormant crystals, window closed
        IntentClient.Instance?.SendMarker("intro_restart", new Dictionary<string, object?>
        {
            ["seed"] = _generator?.Seed ?? 0,
        });
    }

    // ------------------------------------------------------------------ intents

    private void OnConnected()
    {
        IntentClient.Instance?.SendMarker("scene_start", new Dictionary<string, object?>
        {
            ["scene"] = "Main",
            ["seed"] = _generator?.Seed ?? 0,
        });
    }

    private void OnState(float calm, float focus, float quality)
    {
        if (!_calmOverride.HasValue) _calmTarget = calm;
        _quality = quality;
    }

    private void OnTrigger(string kind)
    {
        if (kind != "blink") return; // "jaw" reserved for later mechanics
        if (_time - _lastPulseAt < BlinkCooldown) return;
        _lastPulseAt = _time;
        _pulseT = 0f;
        _pulseMaxRadius = Mathf.Lerp(12f, 26f, _calm);
        RenderingServer.GlobalShaderParameterSet(SnPulseOrigin, _wisp.GlobalPosition);
        _wisp.Flash();
        IntentClient.Instance?.SendMarker("pulse", new Dictionary<string, object?>
        {
            ["kind"] = kind,
            ["calm"] = System.Math.Round(_calm, 3),
        });
    }

    private void OnMove(string dir, float confidence) => _wisp.Nudge(dir, confidence);

    private void OnSelect(string target, float confidence)
    {
        // Crystal selection mechanics arrive with the SSVEP milestone; the HUD shows the event.
    }

    // ------------------------------------------------------------------ per frame

    public override void _Process(double delta)
    {
        float dt = (float)delta;
        if (!HoldIntro) _time += dt;
        _clock += dt;
        if (_restartAt >= 0 && _clock >= _restartAt) { _restartAt = -1; RestartIntro(); }
        _calm = Mathf.Lerp(_calm, _calmTarget, 1f - Mathf.Exp(-CalmSmoothing * dt));
        ApplyWorldState(dt);
        TakeScreenshots();

        if (_quitAfter > 0 && _clock >= _quitAfter)
        {
            GD.Print($"[LumenWorld] Quit after {_quitAfter:0.##} s (frame {Engine.GetProcessFrames()}, calm {_calm:0.000}).");
            _quitAfter = -1;
            GetTree().Quit();
        }
    }

    private void ApplyWorldState(float dt)
    {
        float intro = Mathf.SmoothStep(0f, 1f, Mathf.Clamp(_time / IntroDuration, 0f, 1f));
        _wisp.Calm = _calm;
        _wisp.Intro = intro;

        Godot.Environment env = _env.Environment;
        env.VolumetricFogDensity = Mathf.Lerp(FogDensityRestless, FogDensityCalm, _calm);
        env.AmbientLightEnergy = Mathf.Lerp(0.03f, 0.1f, _calm);

        // Pulse: fast ease-out expansion, fading intensity.
        float pulseRadius = 0f, pulseIntensity = 0f;
        if (_pulseT >= 0f)
        {
            _pulseT += dt / PulseDuration;
            if (_pulseT >= 1f) _pulseT = -1f;
            else
            {
                pulseRadius = _pulseMaxRadius * (1f - Mathf.Pow(1f - _pulseT, 3f));
                pulseIntensity = Mathf.Pow(1f - _pulseT, 1.5f) * Mathf.SmoothStep(0f, 0.06f, _pulseT);
            }
        }

        Vector3 wp = _wisp.GlobalPosition;
        RenderingServer.GlobalShaderParameterSet(SnWispPosition, wp);
        RenderingServer.GlobalShaderParameterSet(SnRevealRadius, Mathf.Lerp(RevealRadiusRestless, RevealRadiusCalm, _calm) * intro);
        RenderingServer.GlobalShaderParameterSet(SnLumenCalm, _calm);
        RenderingServer.GlobalShaderParameterSet(SnPulseRadius, pulseRadius);
        RenderingServer.GlobalShaderParameterSet(SnPulseIntensity, pulseIntensity);

        if (_motes != null) _motes.GlobalPosition = new Vector3(wp.X, 1.6f, wp.Z) + _wisp.Forward * 4f;

        if (_post != null)
        {
            _post.SetShaderParameter(SnVignette, Mathf.Lerp(0.9f, 0.3f, _calm));
            _post.SetShaderParameter(SnFade, Mathf.SmoothStep(0f, 1f, Mathf.Clamp(_time / 2.2f, 0f, 1f)));
        }
    }
}
