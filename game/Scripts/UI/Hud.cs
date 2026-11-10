using System.Globalization;
using System.Text;
using Godot;
using Lumen.Inputs;
using Lumen.Net;

namespace Lumen.UI;

/// <summary>
/// Minimal presentation HUD: source indicator, signal quality, calm meter, keyboard hints,
/// event toast and an F1 debug overlay. F11 toggles fullscreen.
/// </summary>
public partial class Hud : CanvasLayer
{
    private StatusDot _statusDot = null!;
    private Label _statusLabel = null!;
    private Label _statusDetail = null!;
    private StatusDot _qualityDot = null!;
    private Label _qualityLabel = null!;
    private CalmMeter _meter = null!;
    private Label _hint = null!;
    private Control _debugPanel = null!;
    private Label _debugLabel = null!;
    private Label _toast = null!;

    private float _calmTarget = 0.45f;
    private float _calm = 0.45f;
    private float _focus;
    private float _quality = 1f;
    private float _toastT;
    private double _debugTimer;
    private readonly StringBuilder _sb = new();

    public override void _Ready()
    {
        _statusDot = GetNode<StatusDot>("%StatusDot");
        _statusLabel = GetNode<Label>("%StatusLabel");
        _statusDetail = GetNode<Label>("%StatusDetail");
        _qualityDot = GetNode<StatusDot>("%QualityDot");
        _qualityLabel = GetNode<Label>("%QualityLabel");
        _meter = GetNode<CalmMeter>("%CalmMeter");
        _hint = GetNode<Label>("%Hint");
        _debugPanel = GetNode<Control>("%DebugPanel");
        _debugLabel = GetNode<Label>("%DebugLabel");
        _toast = GetNode<Label>("%Toast");
        _debugPanel.Visible = false;
        _toast.Modulate = Colors.Transparent;

        var c = IntentClient.Instance;
        if (c != null)
        {
            c.StateReceived += OnState;
            c.SelectReceived += OnSelect;
            c.HelloReceived += OnHello;
            c.Disconnected += OnDisconnected;
        }
    }

    public override void _ExitTree()
    {
        var c = IntentClient.Instance;
        if (c == null) return;
        c.StateReceived -= OnState;
        c.SelectReceived -= OnSelect;
        c.HelloReceived -= OnHello;
        c.Disconnected -= OnDisconnected;
    }

    private void OnState(float calm, float focus, float quality)
    {
        _calmTarget = calm;
        _focus = focus;
        _quality = quality;
    }

    private void OnSelect(string target, float confidence) =>
        ShowToast($"{target.ToUpperInvariant()}   ·   {Mathf.RoundToInt(confidence * 100)}%");

    private void OnHello(string backend, string[] capabilities) => ShowToast($"BRIDGE  ·  {Pretty(backend).ToUpperInvariant()}");

    private void OnDisconnected() => ShowToast("BRIDGE LOST  ·  KEYBOARD");

    private void ShowToast(string text)
    {
        _toast.Text = text;
        _toastT = 3.2f;
    }

    public override void _UnhandledInput(InputEvent @event)
    {
        if (@event is not InputEventKey { Pressed: true, Echo: false } key) return;
        switch (key.Keycode)
        {
            case Key.F1:
                _debugPanel.Visible = !_debugPanel.Visible;
                _debugTimer = 0;
                GetViewport().SetInputAsHandled();
                break;
            case Key.F11:
                bool full = DisplayServer.WindowGetMode() is DisplayServer.WindowMode.Fullscreen or DisplayServer.WindowMode.ExclusiveFullscreen;
                DisplayServer.WindowSetMode(full ? DisplayServer.WindowMode.Windowed : DisplayServer.WindowMode.Fullscreen);
                GetViewport().SetInputAsHandled();
                break;
            case Key.Escape when DisplayServer.WindowGetMode() is DisplayServer.WindowMode.Fullscreen or DisplayServer.WindowMode.ExclusiveFullscreen:
                DisplayServer.WindowSetMode(DisplayServer.WindowMode.Windowed);
                GetViewport().SetInputAsHandled();
                break;
        }
    }

    public override void _Process(double delta)
    {
        float dt = (float)delta;
        var client = IntentClient.Instance;
        bool online = client?.IsBridgeConnected ?? false;
        bool keyboard = KeyboardFallback.Instance?.IsActive ?? !online;

        // Source indicator.
        if (online)
        {
            string name = Pretty(client!.Backend ?? "bridge");
            _statusLabel.Text = keyboard ? $"{name}  +  Keyboard" : name;
            _statusDetail.Text = client.Url.Replace("ws://", "");
            _statusDot.DotColor = HudStyle.Online;
            _statusDot.Breathing = false;
        }
        else if (Lumen.Benchmark.BenchmarkOptions.IsRequested)
        {
            _statusLabel.Text = "Benchmark";
            _statusDetail.Text = "scripted input";
            _statusDot.DotColor = HudStyle.Neutral;
            _statusDot.Breathing = false;
        }
        else
        {
            _statusLabel.Text = "Keyboard";
            _statusDetail.Text = "searching for bridge";
            _statusDot.DotColor = HudStyle.Offline;
            _statusDot.Breathing = true;
        }

        // Signal quality.
        if (online)
        {
            _qualityDot.DotColor = HudStyle.QualityColor(_quality);
            _qualityLabel.Text = $"SIGNAL  {Mathf.RoundToInt(_quality * 100)}%";
        }
        else
        {
            _qualityDot.DotColor = HudStyle.Neutral;
            _qualityLabel.Text = "SIGNAL  —";
        }

        _calm = Mathf.Lerp(_calm, _calmTarget, 1f - Mathf.Exp(-4f * dt));
        _meter.Value = _calm;
        _hint.Visible = keyboard;

        if (_toastT > 0f)
        {
            _toastT -= dt;
            float a = Mathf.Clamp(Mathf.Min(_toastT / 0.6f, (3.2f - _toastT) / 0.35f), 0f, 1f);
            _toast.Modulate = new Color(1, 1, 1, a);
        }

        if (_debugPanel.Visible)
        {
            _debugTimer -= delta;
            if (_debugTimer <= 0)
            {
                _debugTimer = 0.2;
                _debugLabel.Text = BuildDebugText(client, online, keyboard);
            }
        }
    }

    private string BuildDebugText(IntentClient? c, bool online, bool keyboard)
    {
        var inv = CultureInfo.InvariantCulture;
        _sb.Clear();
        _sb.Append(inv, $"FPS        {Engine.GetFramesPerSecond():0}\n");
        _sb.Append(inv, $"FRAME      {Engine.GetProcessFrames()}\n");
        _sb.Append(inv, $"BRIDGE     {(online ? "connected" : c?.IsConnecting == true ? "connecting…" : "offline")}\n");
        if (c != null)
        {
            _sb.Append(inv, $"URL        {c.Url}\n");
            _sb.Append(inv, $"BACKEND    {c.Backend ?? "—"}\n");
            _sb.Append(inv, $"CAPS       {(c.Capabilities.Count > 0 ? string.Join(", ", c.Capabilities) : "—")}\n");
            _sb.Append(inv, $"ATTEMPTS   {c.ConnectionAttempts}\n");
            _sb.Append(inv, $"MSG RX/TX  {c.MessagesReceived} / {c.MessagesSent}\n");
            _sb.Append(inv, $"BRIDGE T   {c.LastBridgeTime:0.000}\n");
        }
        _sb.Append(inv, $"KEYBOARD   {(keyboard ? "active" : "idle")}{(KeyboardFallback.Instance?.AlwaysOn == true ? " (forced, F2)" : "")}\n");
        _sb.Append(inv, $"CALM       {_calmTarget:0.000}   FOCUS {_focus:0.000}   Q {_quality:0.000}\n");
        if (c != null && c.RecentLog.Count > 0)
        {
            _sb.Append("\nRECENT\n");
            foreach (var line in c.RecentLog) _sb.Append(line).Append('\n');
        }
        return _sb.ToString();
    }

    private static string Pretty(string s) =>
        string.IsNullOrEmpty(s) ? s : char.ToUpperInvariant(s[0]) + s[1..];
}
