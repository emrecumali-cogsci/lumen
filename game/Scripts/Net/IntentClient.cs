using System;
using System.Collections.Generic;
using System.Text.Json;
using Godot;

namespace Lumen.Net;

/// <summary>A selectable on-screen target and its stimulus code, e.g. ("crystal_0", "ssvep:12.0").</summary>
public readonly record struct IntentTarget(string Id, string Code);

/// <summary>
/// Autoload singleton. WebSocket client for the Lumen intent protocol v1 (docs/PROTOCOL.md).
/// The Python bridge is the server; this node connects, says hello, reconnects every second
/// when the link drops and turns incoming JSON into Godot signals (usable as C# events).
///
/// Local input sources (see KeyboardFallback) use the Inject* methods so that game code only
/// ever listens to one set of signals, regardless of where an intent came from.
/// </summary>
public partial class IntentClient : Node
{
    public const int ProtocolVersion = 1;
    public const string GameName = "lumen";
    public const string GameVersion = "0.1.0";
    public static readonly string[] ValidModes = { "fair", "investor", "academic" };

    public static IntentClient? Instance { get; private set; }

    [Export] public string Url { get; set; } = "ws://127.0.0.1:8765";
    [Export] public double ReconnectInterval { get; set; } = 1.0;
    [Export] public double ConnectTimeout { get; set; } = 3.0;

    // ---- Signals (Godot signals; in C# subscribe with `IntentClient.Instance.StateReceived += ...`) ----
    [Signal] public delegate void ConnectedEventHandler();
    [Signal] public delegate void DisconnectedEventHandler();
    [Signal] public delegate void HelloReceivedEventHandler(string backend, string[] capabilities);
    [Signal] public delegate void StateReceivedEventHandler(float calm, float focus, float quality);
    [Signal] public delegate void SelectReceivedEventHandler(string target, float confidence);
    [Signal] public delegate void MoveReceivedEventHandler(string dir, float confidence);
    [Signal] public delegate void TriggerReceivedEventHandler(string kind);
    /// <summary>Per-channel contact quality (protocol type "quality"), channel name → 0..1.</summary>
    [Signal] public delegate void ChannelQualityReceivedEventHandler(Godot.Collections.Dictionary channels);

    // ---- Public state (read-only) ----
    public bool IsBridgeConnected => _open;
    public bool IsConnecting => _ws != null && !_open;
    public string? Backend { get; private set; }
    public IReadOnlyList<string> Capabilities => _capabilities;
    public int ConnectionAttempts { get; private set; }
    public long MessagesReceived { get; private set; }
    public long MessagesSent { get; private set; }
    public float LastBridgeCalm { get; private set; } = -1f;
    public float LastBridgeFocus { get; private set; }
    public float LastBridgeQuality { get; private set; }
    public double LastBridgeTime { get; private set; }
    /// <summary>Recent non-continuous messages (both directions) for the debug overlay. Newest last.</summary>
    public IReadOnlyList<string> RecentLog => _log;

    private WebSocketPeer? _ws;
    private bool _open;
    private double _retryIn;
    private double _connectingFor;
    private bool _loggedUnreachable;
    private bool _verbose;
    private string[] _capabilities = Array.Empty<string>();
    private readonly List<string> _log = new();
    private readonly HashSet<int> _warnedVersions = new();
    private List<IntentTarget>? _targets;
    private string? _mode;

    private const int MaxLog = 12;

    public override void _EnterTree()
    {
        if (Instance != null && Instance != this)
        {
            GD.PushWarning("[IntentClient] Duplicate instance ignored.");
            QueueFree();
            return;
        }
        Instance = this;
        ProcessMode = ProcessModeEnum.Always; // keep the link alive while paused
    }

    public override void _Ready()
    {
        if (Lumen.Benchmark.BenchmarkOptions.IsRequested)
        {
            // Benchmark mode: no bridge connection; the benchmark injects intents via Inject*.
            GD.Print("[IntentClient] Benchmark mode: bridge connection disabled.");
            SetProcess(false);
            return;
        }
        foreach (var arg in OS.GetCmdlineUserArgs())
        {
            if (arg == "--intent-log") _verbose = true;
            else if (arg.StartsWith("--bridge-url=", StringComparison.Ordinal)) Url = arg["--bridge-url=".Length..];
        }
        TryConnect();
    }

    public override void _ExitTree()
    {
        if (Instance == this) Instance = null;
        _ws?.Close(1001, "game exiting");
        _ws = null;
    }

    public override void _Process(double delta)
    {
        if (_ws == null)
        {
            _retryIn -= delta;
            if (_retryIn <= 0) TryConnect();
            return;
        }

        _ws.Poll();
        switch (_ws.GetReadyState())
        {
            case WebSocketPeer.State.Connecting:
                _connectingFor += delta;
                if (_connectingFor > ConnectTimeout)
                {
                    _ws.Close();
                    DropSocket();
                }
                break;

            case WebSocketPeer.State.Open:
                if (!_open) OnOpened();
                while (_ws != null && _ws.GetAvailablePacketCount() > 0)
                {
                    byte[] packet = _ws.GetPacket();
                    if (_ws.WasStringPacket()) HandleText(packet.GetStringFromUtf8());
                }
                break;

            case WebSocketPeer.State.Closing:
                break;

            case WebSocketPeer.State.Closed:
                DropSocket();
                break;
        }
    }

    // ------------------------------------------------------------------ connection

    private void TryConnect()
    {
        ConnectionAttempts++;
        _connectingFor = 0;
        _ws = new WebSocketPeer();
        _ws.InboundBufferSize = 1 << 18;
        Error err = _ws.ConnectToUrl(Url);
        if (err != Error.Ok)
        {
            _ws = null;
            _retryIn = ReconnectInterval;
            if (!_loggedUnreachable) GD.PushWarning($"[IntentClient] Cannot start connection to {Url}: {err}");
            _loggedUnreachable = true;
        }
    }

    private void OnOpened()
    {
        _open = true;
        _loggedUnreachable = false;
        GD.Print($"[IntentClient] Connected to {Url}");
        AddLog("● connected");

        Send(new Dictionary<string, object?> { ["type"] = "hello", ["game"] = GameName, ["version"] = GameVersion });
        // Re-announce state the bridge may have lost with the previous connection.
        if (_targets != null) SendTargetsInternal();
        if (_mode != null) Send(new Dictionary<string, object?> { ["type"] = "mode", ["mode"] = _mode });

        EmitSignal(SignalName.Connected);
    }

    private void DropSocket()
    {
        bool wasOpen = _open;
        _ws = null;
        _open = false;
        _retryIn = ReconnectInterval;

        if (wasOpen)
        {
            GD.Print($"[IntentClient] Disconnected from {Url}; retrying every {ReconnectInterval:0.#} s");
            AddLog("○ disconnected");
            Backend = null;
            _capabilities = Array.Empty<string>();
            EmitSignal(SignalName.Disconnected);
        }
        else if (!_loggedUnreachable)
        {
            GD.Print($"[IntentClient] Bridge not reachable at {Url}; retrying every {ReconnectInterval:0.#} s (keyboard fallback active)");
            _loggedUnreachable = true;
        }
    }

    // ------------------------------------------------------------------ receiving

    private void HandleText(string text)
    {
        MessagesReceived++;
        JsonDocument doc;
        try
        {
            doc = JsonDocument.Parse(text);
        }
        catch (JsonException e)
        {
            GD.PushWarning($"[IntentClient] Ignoring malformed JSON: {e.Message}");
            return;
        }

        using (doc)
        {
            JsonElement root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return;

            int v = root.TryGetProperty("v", out var ve) && ve.ValueKind == JsonValueKind.Number && ve.TryGetInt32(out int vi) ? vi : -1;
            if (v != ProtocolVersion && _warnedVersions.Add(v))
                GD.PushWarning($"[IntentClient] Protocol version mismatch (got v={v}, expected {ProtocolVersion}); trying to process anyway.");

            if (root.TryGetProperty("t", out var te) && te.ValueKind == JsonValueKind.Number) LastBridgeTime = te.GetDouble();

            string? type = GetString(root, "type");
            switch (type)
            {
                case "hello":
                {
                    Backend = GetString(root, "backend") ?? "unknown";
                    _capabilities = GetStringArray(root, "capabilities");
                    AddLog($"← hello {Backend} [{string.Join(",", _capabilities)}]");
                    GD.Print($"[IntentClient] Bridge hello: backend={Backend} capabilities=[{string.Join(", ", _capabilities)}]");
                    EmitSignal(SignalName.HelloReceived, Backend, _capabilities);
                    break;
                }
                case "state":
                {
                    float calm = GetUnit(root, "calm", 0.5f);
                    float focus = GetUnit(root, "focus", 0.5f);
                    float quality = GetUnit(root, "quality", 1f);
                    LastBridgeCalm = calm;
                    LastBridgeFocus = focus;
                    LastBridgeQuality = quality;
                    if (_verbose) GD.Print($"[IntentClient] state calm={calm:0.000} focus={focus:0.000} quality={quality:0.000}");
                    EmitSignal(SignalName.StateReceived, calm, focus, quality);
                    break;
                }
                case "select":
                {
                    string? target = GetString(root, "target");
                    if (target == null) break;
                    float conf = GetUnit(root, "confidence", 1f);
                    AddLog($"← select {target} {conf:0.00}");
                    EmitSignal(SignalName.SelectReceived, target, conf);
                    break;
                }
                case "move":
                {
                    string dir = GetString(root, "dir") ?? "none";
                    if (dir != "left" && dir != "right" && dir != "none") break;
                    float conf = GetUnit(root, "confidence", 1f);
                    AddLog($"← move {dir} {conf:0.00}");
                    EmitSignal(SignalName.MoveReceived, dir, conf);
                    break;
                }
                case "trigger":
                {
                    string? kind = GetString(root, "kind");
                    if (kind == null) break;
                    AddLog($"← trigger {kind}");
                    EmitSignal(SignalName.TriggerReceived, kind);
                    break;
                }
                case "quality":
                {
                    var channels = new Godot.Collections.Dictionary();
                    if (root.TryGetProperty("channels", out var ch) && ch.ValueKind == JsonValueKind.Object)
                        foreach (var p in ch.EnumerateObject())
                            if (p.Value.ValueKind == JsonValueKind.Number)
                                channels[p.Name] = Mathf.Clamp((float)p.Value.GetDouble(), 0f, 1f);
                    if (_verbose) GD.Print($"[IntentClient] quality {channels.Count} channels");
                    EmitSignal(SignalName.ChannelQualityReceived, channels);
                    break;
                }
                default:
                    // Unknown types are ignored silently (forward compatibility).
                    if (_verbose) GD.Print($"[IntentClient] ignored type '{type}'");
                    break;
            }
        }
    }

    private static string? GetString(JsonElement o, string name) =>
        o.TryGetProperty(name, out var e) && e.ValueKind == JsonValueKind.String ? e.GetString() : null;

    private static float GetUnit(JsonElement o, string name, float fallback)
    {
        if (!o.TryGetProperty(name, out var e) || e.ValueKind != JsonValueKind.Number) return fallback;
        double d = e.GetDouble();
        return double.IsFinite(d) ? Mathf.Clamp((float)d, 0f, 1f) : fallback;
    }

    private static string[] GetStringArray(JsonElement o, string name)
    {
        if (!o.TryGetProperty(name, out var e) || e.ValueKind != JsonValueKind.Array) return Array.Empty<string>();
        var list = new List<string>();
        foreach (var item in e.EnumerateArray())
            if (item.ValueKind == JsonValueKind.String) list.Add(item.GetString()!);
        return list.ToArray();
    }

    // ------------------------------------------------------------------ sending

    /// <summary>Sends a game event marker; the bridge writes it to the LSL stream "LumenMarkers".
    /// Markers are dropped (returns false) while disconnected, since their timestamp is taken on arrival.</summary>
    public bool SendMarker(string name, IDictionary<string, object?>? extra = null)
    {
        var msg = new Dictionary<string, object?>
        {
            ["type"] = "marker",
            ["name"] = name,
            ["frame"] = (long)Engine.GetProcessFrames(),
            ["extra"] = extra ?? new Dictionary<string, object?>(),
        };
        bool sent = Send(msg);
        if (sent) AddLog($"→ marker {name}");
        return sent;
    }

    /// <summary>Announces the selectable targets. Remembered and re-sent after every reconnect.</summary>
    public void SendTargets(IEnumerable<IntentTarget> targets)
    {
        _targets = new List<IntentTarget>(targets);
        SendTargetsInternal();
    }

    private void SendTargetsInternal()
    {
        if (_targets == null) return;
        var list = new List<Dictionary<string, string>>(_targets.Count);
        foreach (var t in _targets) list.Add(new Dictionary<string, string> { ["id"] = t.Id, ["code"] = t.Code });
        if (Send(new Dictionary<string, object?> { ["type"] = "targets", ["targets"] = list }))
            AddLog($"→ targets ({_targets.Count})");
    }

    /// <summary>Sets the presentation mode: "fair", "investor" or "academic". Re-sent after reconnects.</summary>
    public void SendMode(string mode)
    {
        if (Array.IndexOf(ValidModes, mode) < 0)
        {
            GD.PushWarning($"[IntentClient] Unknown mode '{mode}' (expected fair|investor|academic)");
            return;
        }
        _mode = mode;
        if (Send(new Dictionary<string, object?> { ["type"] = "mode", ["mode"] = mode })) AddLog($"→ mode {mode}");
    }

    private bool Send(Dictionary<string, object?> body)
    {
        if (_ws == null || !_open) return false;
        var msg = new Dictionary<string, object?>(body.Count + 2) { ["v"] = ProtocolVersion };
        foreach (var kv in body) msg[kv.Key] = kv.Value;
        msg["t"] = Time.GetTicksUsec() / 1_000_000.0;

        string json;
        try
        {
            json = JsonSerializer.Serialize(msg);
        }
        catch (Exception e) when (e is NotSupportedException or JsonException or InvalidOperationException)
        {
            GD.PushError($"[IntentClient] Cannot serialize message '{body.GetValueOrDefault("type")}': {e.Message}");
            return false;
        }

        Error err = _ws.SendText(json);
        if (err != Error.Ok)
        {
            GD.PushWarning($"[IntentClient] Send failed: {err}");
            return false;
        }
        MessagesSent++;
        if (_verbose) GD.Print($"[IntentClient] → {json}");
        return true;
    }

    // ------------------------------------------------------------------ local input injection

    /// <summary>Raise intent signals from a local source (keyboard, demo scripts). Same signals as the bridge.</summary>
    public void InjectState(float calm, float focus, float quality) =>
        EmitSignal(SignalName.StateReceived, Mathf.Clamp(calm, 0f, 1f), Mathf.Clamp(focus, 0f, 1f), Mathf.Clamp(quality, 0f, 1f));

    public void InjectTrigger(string kind)
    {
        AddLog($"⌨ trigger {kind}");
        EmitSignal(SignalName.TriggerReceived, kind);
    }

    public void InjectMove(string dir, float confidence) =>
        EmitSignal(SignalName.MoveReceived, dir, Mathf.Clamp(confidence, 0f, 1f));

    public void InjectSelect(string target, float confidence)
    {
        AddLog($"⌨ select {target}");
        EmitSignal(SignalName.SelectReceived, target, Mathf.Clamp(confidence, 0f, 1f));
    }

    private void AddLog(string line)
    {
        double s = Time.GetTicksMsec() / 1000.0;
        _log.Add($"{s,8:0.00}  {line}");
        if (_log.Count > MaxLog) _log.RemoveAt(0);
        if (_verbose) GD.Print($"[IntentClient] {line}");
    }
}
