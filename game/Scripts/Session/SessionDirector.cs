using System;
using System.Collections.Generic;
using Godot;
using Lumen.Net;
using Lumen.World;

namespace Lumen.Session;

public enum SessionStage
{
    /// <summary>"Yıldızlar": one star per electrode; the world stays dark until contact is good.</summary>
    SignalCheck,
    /// <summary>"Uyanış": the light ignites over a minute while the bridge measures the baseline.</summary>
    Awakening,
    /// <summary>Normal play: calm, blink and SSVEP as before.</summary>
    Play,
}

/// <summary>
/// Runs the opening of a session (docs/OYUN_TASARIMI_v1.md, implementation order 1):
/// signal check, then the awakening that gives the bridge a per-person calm baseline,
/// then hands the scene over to normal play.
///
/// Markers sent to the bridge (all within the existing `marker` message, docs/PROTOCOL.md):
///   signal_check_start  {channels: n}
///   signal_check_end    {excluded: [names], lit: n, required: n, reason: "complete"|"operator"|"timeout"}
///   baseline_start      {duration_s: 60}
///   baseline_end        {duration_s: actual}
///   session_stage       {stage: "play"}
/// The bridge drops the excluded channels from SSVEP decoding and freezes the calm/focus
/// scales between baseline_start and baseline_end (bridge/lumen_bridge/eeg/baseline.py).
///
/// This node is deliberately the LAST child of Main: Godot readies children in tree
/// order, so by the time the first stage is entered the stimulus engine and the overlay
/// this drives are both ready.
/// </summary>
public partial class SessionDirector : Node
{
    /// <summary>Signal check gives up gating after this; the operator is offered "continue anyway".</summary>
    [Export] public double SignalCheckMaxSeconds { get; set; } = 150.0;

    /// <summary>Stars all lit: wait this long before moving on, so the operator sees it happen.</summary>
    [Export] public double SettleSeconds { get; set; } = 1.2;

    /// <summary>Length of the awakening, i.e. the baseline window.</summary>
    [Export] public double AwakeningSeconds { get; set; } = 60.0;

    /// <summary>Calm the world is pinned to while the light ignites (the live value is being measured).</summary>
    [Export] public float AwakeningCalm { get; set; } = 0.55f;

    /// <summary>With no channel quality at all (bridge down, keyboard demo), move on after this.</summary>
    [Export] public double NoBridgeGraceSeconds { get; set; } = 10.0;

    public static SessionDirector? Instance { get; private set; }

    public SessionStage Stage { get; private set; } = SessionStage.SignalCheck;
    public double StageElapsed { get; private set; }
    public ChannelCheck Check { get; } = new();

    /// <summary>The opening stages were skipped entirely (benchmark, trailer, --no-session).</summary>
    public bool Skipped => _skipped;

    /// <summary>Raised after every stage change, with the stage just entered.</summary>
    public event Action<SessionStage>? StageChanged;

    /// <summary>Signal check has run long enough that the operator should be offered a way past it.</summary>
    public bool ContinueOverdue =>
        Stage == SessionStage.SignalCheck && StageElapsed >= SignalCheckMaxSeconds;

    /// <summary>0..1 progress through the awakening.</summary>
    public float AwakeningProgress => Stage != SessionStage.Awakening ? 0f
        : (float)Math.Clamp(StageElapsed / Math.Max(AwakeningSeconds, 1e-3), 0.0, 1.0);

    private LumenWorld? _world;
    private Lumen.Stimulus.StimulusEngine? _stimulus;
    private double _allLitFor;
    private bool _skipped;
    private float _introDuration = -1f;   // the scene's own value, restored when play starts

    public override void _EnterTree() => Instance = this;

    public override void _ExitTree()
    {
        if (Instance == this) Instance = null;
        var c = IntentClient.Instance;
        if (c != null) c.ChannelQualityReceived -= OnChannelQuality;
    }

    public override void _Ready()
    {
        _world = GetParent() as LumenWorld ?? GetTree().Root.GetNodeOrNull<LumenWorld>("Main");
        _stimulus = _world?.GetNodeOrNull<Lumen.Stimulus.StimulusEngine>("Stimulus");
        if (_world == null) GD.PushError("[SessionDirector] LumenWorld not found; session stages disabled.");

        // The benchmark and the trailer script the scene themselves and must not be gated;
        // --no-session is the same escape hatch for anyone demoing without a headset.
        bool skip = Lumen.Benchmark.BenchmarkOptions.IsRequested
                    || Lumen.Trailer.TrailerOptions.IsRequested
                    || Array.IndexOf(OS.GetCmdlineUserArgs(), "--no-session") >= 0;
        foreach (string arg in OS.GetCmdlineUserArgs())
        {
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            if (arg.StartsWith("--awakening-seconds=", StringComparison.Ordinal)
                && double.TryParse(arg["--awakening-seconds=".Length..], inv, out double a))
                AwakeningSeconds = Math.Max(1.0, a);
            else if (arg.StartsWith("--signal-check-seconds=", StringComparison.Ordinal)
                && double.TryParse(arg["--signal-check-seconds=".Length..], inv, out double s))
                SignalCheckMaxSeconds = Math.Max(1.0, s);
        }

        var client = IntentClient.Instance;
        if (client != null) client.ChannelQualityReceived += OnChannelQuality;

        if (skip)
        {
            _skipped = true;
            GD.Print("[SessionDirector] Session stages skipped (benchmark/trailer/--no-session).");
            EnterPlay(sendMarkers: false);
            return;
        }
        EnterSignalCheck();
    }

    // ------------------------------------------------------------------ stages

    private void EnterSignalCheck()
    {
        Stage = SessionStage.SignalCheck;
        StageElapsed = 0;
        _allLitFor = 0;
        Check.Reset();
        if (_world != null)
        {
            _world.HoldIntro = true;          // the world stays dark: only the sky is visible
            _world.CalmOverride = 0f;
        }
        if (_stimulus != null) _stimulus.Enabled = false;
        IntentClient.Instance?.SendMarker("signal_check_start");
        StageChanged?.Invoke(Stage);
        GD.Print("[SessionDirector] Stage: signal check (Yıldızlar)");
    }

    private void EnterAwakening(string reason)
    {
        string[] excluded = Check.UnlitRequired();
        IntentClient.Instance?.SendMarker("signal_check_end", new Dictionary<string, object?>
        {
            ["excluded"] = excluded,
            ["lit"] = Check.RequiredLit,
            ["required"] = Check.RequiredCount,
            ["reason"] = reason,
        });
        if (excluded.Length > 0)
            GD.Print($"[SessionDirector] Signal check ended ({reason}); excluded from SSVEP: {string.Join(", ", excluded)}");

        Stage = SessionStage.Awakening;
        StageElapsed = 0;
        if (_world != null)
        {
            if (_introDuration < 0f) _introDuration = _world.IntroDuration;
            _world.IntroDuration = (float)AwakeningSeconds;  // the awakening *is* the slow ignition
            _world.HoldIntro = false;
            _world.RestartIntro(0f);
            _world.CalmOverride = 0f;                        // ramped below; the live value is being measured
        }
        IntentClient.Instance?.SendMarker("baseline_start", new Dictionary<string, object?>
        {
            ["duration_s"] = Math.Round(AwakeningSeconds, 2),
        });
        StageChanged?.Invoke(Stage);
        GD.Print($"[SessionDirector] Stage: awakening (Uyanış), {AwakeningSeconds:0.#} s baseline");
    }

    private void EnterPlay(bool sendMarkers = true)
    {
        if (sendMarkers)
            IntentClient.Instance?.SendMarker("baseline_end", new Dictionary<string, object?>
            {
                ["duration_s"] = Math.Round(StageElapsed, 2),
            });

        Stage = SessionStage.Play;
        StageElapsed = 0;
        // When the stages are skipped the scene is left exactly as it was: the benchmark
        // and the trailer drive calm and the intro themselves.
        if (_world != null && !_skipped)
        {
            _world.HoldIntro = false;
            _world.CalmOverride = null;        // the bridge drives calm again, now on this person's scale
            _world.ForceCalm(AwakeningCalm);
            // Put the scene's own intro length back, so a later RestartIntro (fair mode)
            // is the short ignition it was written to be, not another full minute.
            if (_introDuration >= 0f) _world.IntroDuration = _introDuration;
            if (_stimulus != null) _stimulus.Enabled = true;
        }
        if (sendMarkers)
            IntentClient.Instance?.SendMarker("session_stage", new Dictionary<string, object?>
            {
                ["stage"] = "play",
            });
        StageChanged?.Invoke(Stage);
        GD.Print("[SessionDirector] Stage: play");
    }

    /// <summary>Operator "continue": skip ahead from the signal check (or the awakening).</summary>
    public void Continue()
    {
        switch (Stage)
        {
            case SessionStage.SignalCheck:
                EnterAwakening(ContinueOverdue ? "timeout" : "operator");
                break;
            case SessionStage.Awakening:
                // Cutting the awakening short may leave too few samples; the bridge then
                // keeps its previous scale and logs why (eeg/baseline.py).
                GD.Print($"[SessionDirector] Awakening ended early at {StageElapsed:0.#} s");
                EnterPlay();
                break;
        }
    }

    /// <summary>Start the session over from the signal check (fair mode, between players).</summary>
    public void RestartSession()
    {
        if (_stimulus != null) _stimulus.Enabled = false;
        EnterSignalCheck();
    }

    // ------------------------------------------------------------------ per frame

    private void OnChannelQuality(Godot.Collections.Dictionary channels)
    {
        var report = new List<KeyValuePair<string, float>>(channels.Count);
        foreach (var kv in channels)
        {
            string name = kv.Key.AsString();
            report.Add(new KeyValuePair<string, float>(name, (float)kv.Value.AsDouble()));
        }
        Check.Report(report);
    }

    public override void _Process(double delta)
    {
        StageElapsed += delta;
        if (Stage == SessionStage.Play) return;

        Check.Tick(delta);

        if (Stage == SessionStage.SignalCheck)
        {
            if (Check.AllRequiredLit)
            {
                _allLitFor += delta;
                if (_allLitFor >= SettleSeconds) EnterAwakening("complete");
            }
            else
            {
                _allLitFor = 0;
                // No bridge, so nothing to check: don't strand a keyboard-only run here.
                if (Check.Channels.Count == 0 && StageElapsed >= NoBridgeGraceSeconds)
                    EnterAwakening("no_bridge");
            }
            return;
        }

        if (Stage != SessionStage.Awakening) return;
        // The light, the fog and the ambience all follow the same slow curve, so the
        // minute reads as one ignition rather than a timer running out.
        if (_world != null)
            _world.CalmOverride = AwakeningCalm * Mathf.SmoothStep(0f, 1f, AwakeningProgress);
        if (StageElapsed >= AwakeningSeconds) EnterPlay();
    }

    public override void _UnhandledInput(InputEvent @event)
    {
        if (Stage == SessionStage.Play) return;
        if (@event is not InputEventKey { Pressed: true, Echo: false } key) return;
        if (key.Keycode is Key.Enter or Key.KpEnter)
        {
            Continue();
            GetViewport().SetInputAsHandled();
        }
    }
}
