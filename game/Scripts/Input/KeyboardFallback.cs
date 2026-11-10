using Godot;
using Lumen.Net;

namespace Lumen.Inputs;

/// <summary>
/// Autoload. Drives the same intent signals as the bridge from the keyboard, so the game is fully
/// playable (and demo-able) without any EEG hardware.
///
/// Active while the bridge is not connected; F2 forces it on even when connected.
///   Up / W      raise calm (held)          Down / S   lower calm (held)
///   B / Space   blink trigger (light pulse) Left/Right (A/D)  motor-imagery steering
/// </summary>
public partial class KeyboardFallback : Node
{
    public static KeyboardFallback? Instance { get; private set; }

    /// <summary>When true, keyboard input is active even while the bridge is connected (F2).</summary>
    [Export] public bool AlwaysOn { get; set; }
    /// <summary>How fast holding Up/Down moves the calm target, per second.</summary>
    [Export] public float CalmRate { get; set; } = 0.45f;
    /// <summary>Exponential smoothing rate of the emitted calm value (1/s). Lower = softer.</summary>
    [Export] public float CalmSmoothing { get; set; } = 2.5f;
    [Export] public float StateRateHz { get; set; } = 30f;
    [Export] public float MoveRateHz { get; set; } = 10f;

    public bool IsActive => !_benchmark && (AlwaysOn || !(IntentClient.Instance?.IsBridgeConnected ?? false));
    public float TargetCalm { get; private set; } = 0.45f;
    public float Calm { get; private set; } = 0.45f;

    private double _stateTimer;
    private double _moveTimer;
    private string _heldDir = "none";
    private bool _wasActive;
    private bool _benchmark;

    public override void _EnterTree()
    {
        Instance = this;
        ProcessMode = ProcessModeEnum.Always;
        _benchmark = Lumen.Benchmark.BenchmarkOptions.IsRequested;
    }

    public override void _Ready()
    {
        if (!_benchmark) return;
        // Benchmark mode: keyboard input is ignored entirely (the benchmark drives calm/blink itself).
        SetProcess(false);
        SetProcessUnhandledInput(false);
    }

    public override void _ExitTree()
    {
        if (Instance == this) Instance = null;
    }

    public override void _Process(double delta)
    {
        var client = IntentClient.Instance;
        if (client == null) return;

        bool active = IsActive;
        if (active && !_wasActive && client.LastBridgeCalm >= 0f)
        {
            // Continue smoothly from wherever the bridge left the calm value.
            Calm = TargetCalm = client.LastBridgeCalm;
        }
        _wasActive = active;
        if (!active) return;

        float dt = (float)delta;
        int axis = (Pressed(Key.Up, Key.W) ? 1 : 0) - (Pressed(Key.Down, Key.S) ? 1 : 0);
        TargetCalm = Mathf.Clamp(TargetCalm + axis * CalmRate * dt, 0f, 1f);
        Calm = Mathf.Lerp(Calm, TargetCalm, 1f - Mathf.Exp(-CalmSmoothing * dt));

        _stateTimer += delta;
        if (_stateTimer >= 1.0 / StateRateHz)
        {
            _stateTimer = 0;
            // Focus loosely follows calm; quality is perfect for a keyboard.
            client.InjectState(Calm, Mathf.Clamp(0.3f + Calm * 0.6f, 0f, 1f), 1f);
        }

        string dir = Pressed(Key.Left, Key.A) == Pressed(Key.Right, Key.D)
            ? "none"
            : Pressed(Key.Left, Key.A) ? "left" : "right";

        _moveTimer += delta;
        if (dir != _heldDir)
        {
            _heldDir = dir;
            _moveTimer = 0;
            client.InjectMove(dir, dir == "none" ? 0f : 1f);
        }
        else if (dir != "none" && _moveTimer >= 1.0 / MoveRateHz)
        {
            _moveTimer = 0;
            client.InjectMove(dir, 1f);
        }
    }

    public override void _UnhandledInput(InputEvent @event)
    {
        if (@event is not InputEventKey { Pressed: true, Echo: false } key) return;

        if (key.Keycode == Key.F2)
        {
            AlwaysOn = !AlwaysOn;
            GD.Print($"[KeyboardFallback] Always-on {(AlwaysOn ? "enabled" : "disabled")}");
            GetViewport().SetInputAsHandled();
            return;
        }

        if (!IsActive) return;
        if (key.Keycode is Key.B or Key.Space)
        {
            IntentClient.Instance?.InjectTrigger("blink");
            GetViewport().SetInputAsHandled();
        }
    }

    private static bool Pressed(Key a, Key b) => Input.IsKeyPressed(a) || Input.IsKeyPressed(b);
}
