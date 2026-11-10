using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using Godot;
using Lumen.Inputs;
using Lumen.Net;
using Lumen.Stimulus;
using Lumen.World;

namespace Lumen.Trailer;

/// <summary>
/// Trailer director ("--trailer", docs/TRAILER.md). Drives the real game scene deterministically by frame index
/// (t = frame / 30; run with --fixed-fps 30, usually under Movie Maker --write-movie):
///  - HUD, stimulus hint and all overlays hidden; bridge connection and keyboard fallback switched off.
///  - Scripted calm (through IntentClient.InjectState, like the benchmark, plus LumenWorld.ForceCalm so the
///    smoothed value follows the contract curve exactly), blink at 17.0 via InjectTrigger, stimulus windows and
///    selections via StimulusEngine's trailer API (gentle ≤ 2 Hz shimmer instead of the SSVEP flicker).
///  - The wisp's path angle and the camera follow <see cref="TrailerTimeline"/>; CameraRig is paused.
///  - Writes &lt;out&gt;/events.json and quits after the last frame.
/// Stills mode (--trailer-stills=...) simulates the same timeline but renders only a few frames before each still.
/// </summary>
public partial class TrailerDirector : Node
{
    private const int Fps = TrailerOptions.Fps;
    private const int StillWarmupFrames = 30;
    public const int Width = 1080, Height = 1920;
    private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    private static readonly StringName SnFade = "fade";
    private static readonly StringName SnVignette = "vignette";
    private static readonly StringName SnFrameSeed = "frame_seed";
    private static readonly StringName SnExposure = "exposure";

    private TrailerOptions _opt = null!;
    private LumenWorld _world = null!;
    private Wisp _wisp = null!;
    private Camera3D _camera = null!;
    private StimulusEngine? _stim;
    private ShaderMaterial? _post;
    private CameraAttributesPractical? _camAttr;
    private CameraOperator _op = null!;

    private int _frame;
    private readonly List<string> _events = new();
    private readonly SortedSet<int> _stillFrames = new();
    private int _pendingStill = -1;

    // Camera anchor (smoothed wisp position) for follow shots.
    private Vector3 _anchor;
    private int _anchorShot = -1;

    public static void Attach(LumenWorld world)
    {
        var d = new TrailerDirector { Name = "TrailerDirector" };
        d.Setup(world);
        world.AddChild(d);
    }

    private void Setup(LumenWorld world)
    {
        _opt = TrailerOptions.Parse();
        _world = world;
        _wisp = world.GetNode<Wisp>("Wisp");
        _camera = world.GetNode<Camera3D>("Camera");
        _stim = world.GetNodeOrNull<StimulusEngine>("Stimulus");
        ProcessPriority = -200;          // before the wisp/world/stimulus: this frame's state is set first
        ProcessMode = ProcessModeEnum.Always;

        // Input off: no bridge, no keyboard (same idea as --bench, done from outside those autoloads).
        IntentClient.Instance?.SetProcess(false);
        if (KeyboardFallback.Instance != null)
        {
            KeyboardFallback.Instance.SetProcess(false);
            KeyboardFallback.Instance.SetProcessUnhandledInput(false);
        }
        // No HUD / overlays / debug.
        if (world.GetNodeOrNull<CanvasLayer>("Hud") is { } hud)
        {
            hud.Visible = false;
            hud.ProcessMode = ProcessModeEnum.Disabled;
        }
        if (_stim != null) { _stim.TrailerMode = true; _stim.TrailerFps = Fps; }

        _wisp.ScriptedPath = true;
        _camera.SetProcess(false); // CameraRig paused; CameraOperator moves the same camera
        _camera.KeepAspect = Camera3D.KeepAspectEnum.Height;
        _camAttr = world.GetNode<WorldEnvironment>("WorldEnvironment").CameraAttributes as CameraAttributesPractical;
        _env = world.GetNode<WorldEnvironment>("WorldEnvironment").Environment;
        if (_env != null)
        {
            // Portrait framing sees past the edge of the world disk, where the ground ends and the (fog-free) sky
            // begins: with volumetric_fog_sky_affect = 0 that showed as a hard line. Let the fog cover the sky
            // too so the edge dissolves into the same haze (trailer mode only; the game's look is unchanged).
            _env.VolumetricFogSkyAffect = 1.0f;
        }
        _moon = world.GetNodeOrNull<DirectionalLight3D>("Moonlight");

        // Portrait framing: 3D renders at the window size (--resolution 1080x1920); no 2D stretch needed.
        Window root = GetTreeRoot(world);
        root.ContentScaleMode = Window.ContentScaleModeEnum.Disabled;
        // Movie Maker sizes the window from project settings (1920×1080); the trailer is 9:16 portrait.
        if (root.Size != new Vector2I(Width, Height))
        {
            root.Mode = Window.ModeEnum.Windowed;
            root.Size = new Vector2I(Width, Height);
            GD.Print($"[Trailer] Window resized to {root.Size.X}x{root.Size.Y}");
        }

        if (world.GetNodeOrNull<ColorRect>("PostFx/Screen") is { Material: ShaderMaterial pm })
        {
            var shader = GD.Load<Shader>("res://Scripts/Trailer/trailer_post.gdshader");
            _post = new ShaderMaterial { Shader = shader };
            _post.SetShaderParameter("shadow_tint", pm.GetShaderParameter("shadow_tint"));
            world.GetNode<ColorRect>("PostFx/Screen").Material = _post;
        }

        foreach (double s in _opt.Stills) _stillFrames.Add((int)Math.Round(s * Fps));
        _op = new CameraOperator(this) { Name = "TrailerCamera", ProcessPriority = 1000, ProcessMode = ProcessModeEnum.Always };
        AddChild(_op);

        Directory.CreateDirectory(_opt.OutDir);
        if (_opt.StillsMode) Directory.CreateDirectory(Path.Combine(_opt.OutDir, "stills"));
        GD.Print($"[Trailer] Director ready: {_opt.Frames} frames at {Fps} fps, out={_opt.OutDir}" +
                 (_opt.StillsMode ? $", stills at {string.Join(",", _opt.Stills)}" : ""));
    }

    private static Window GetTreeRoot(Node n) => ((SceneTree)Engine.GetMainLoop()).Root;

    // ------------------------------------------------------------------ per frame (early)

    public override void _Process(double delta)
    {
        if (_frame == 1 && Math.Abs(delta - 1.0 / Fps) > 1e-4)
            GD.PushWarning($"[Trailer] delta={delta:0.00000}: run with --fixed-fps {Fps} for a deterministic render.");

        if (_pendingStill >= 0) SaveStill(_pendingStill);
        if (_frame == 2) GD.Print($"[Trailer] window {DisplayServer.WindowGetSize()}, texture {GetViewport().GetTexture()?.GetSize()}");

        if (_frame >= _opt.Frames || (_opt.StillsMode && _stillFrames.Count == 0 && _pendingStill < 0))
        {
            Finish();
            return;
        }

        if (_opt.StillsMode)
        {
            bool render = false;
            foreach (int sf in _stillFrames)
                if (_frame >= sf - StillWarmupFrames && _frame <= sf) { render = true; break; }
            RenderingServer.RenderLoopEnabled = render;
        }

        double t = (double)_frame / Fps;
        ApplyEvents(t);

        float calm = TrailerTimeline.Calm(t);
        IntentClient.Instance?.InjectState(calm, Mathf.Clamp(0.3f + calm * 0.6f, 0f, 1f), 1f);
        _world.ForceCalm(calm);
        _wisp.SetPathAngle(TrailerTimeline.Theta(t));
        _wisp.ScriptedRadiusOffset = TrailerTimeline.RadiusOffset(t);
    }

    private bool AtFrame(double eventT) => _frame == (int)Math.Round(eventT * Fps);

    private void ApplyEvents(double t)
    {
        if (_frame == 0)
        {
            _world.RestartIntro(TrailerTimeline.Calm(0));
            Log("restart", t, "");
        }
        if (AtFrame(TrailerTimeline.BlinkAt))
        {
            IntentClient.Instance?.InjectTrigger("blink");
            Log("blink", t, "");
        }
        if (AtFrame(TrailerTimeline.Window1At)) OpenWindow(t, TrailerTimeline.Window1);
        if (AtFrame(TrailerTimeline.Select1At)) Select(t, TrailerTimeline.Select1);
        if (AtFrame(TrailerTimeline.Window2At)) OpenWindow(t, TrailerTimeline.Window2);
        if (AtFrame(TrailerTimeline.Select2At)) Select(t, TrailerTimeline.Select2);
        if (AtFrame(TrailerTimeline.WorldCutAt))
        {
            foreach (string id in TrailerTimeline.AwakenAtCut) _stim?.AwakenImmediately(id);
            GD.Print($"[Trailer] t={t:0.000} cut: awakened {_stim?.AwakenedCount} crystals");
        }
    }

    private void OpenWindow(double t, string[] ids)
    {
        bool ok = _stim?.OpenWindow(ids) ?? false;
        if (!ok) GD.PushError($"[Trailer] window [{string.Join(",", ids)}] could not open");
        var sb = new StringBuilder(", \"targets\": [");
        for (int i = 0; i < ids.Length; i++) sb.Append(i > 0 ? ", " : "").Append('"').Append(ids[i]).Append('"');
        Log("window", t, sb.Append(']').ToString());
    }

    private void Select(double t, string id)
    {
        _stim?.ForceSelect(id);
        Log("select", t, $", \"target\": \"{id}\"");
    }

    private void Log(string type, double t, string extra)
    {
        _events.Add($"{{\"t\": {t.ToString("0.0##", Inv)}, \"type\": \"{type}\"{extra}}}");
        GD.Print($"[Trailer] frame {_frame} t={t.ToString("0.000", Inv)} {type}{extra}");
    }

    // ------------------------------------------------------------------ per frame (late: camera, post)

    private void LateProcess(double delta)
    {
        if (_frame >= _opt.Frames) return;
        double t = (double)_frame / Fps;
        UpdateCamera(t, (float)delta);

        if (_post != null)
        {
            float fadeIn = Mathf.SmoothStep(0f, 1f, Mathf.Clamp((float)(t / 2.2), 0f, 1f));
            float fadeOut = 1f - TrailerCurves.SmoothStep(TrailerTimeline.FadeOutStart, TrailerTimeline.FadeOutEnd, t);
            _post.SetShaderParameter(SnFade, fadeIn * fadeOut);
            _post.SetShaderParameter(SnVignette, Mathf.Lerp(0.85f, 0.45f, _world.Calm));
            _post.SetShaderParameter(SnFrameSeed, (float)_frame);
            // Section 2 opens up with calm; section 6 opens up the wide shot.
            float exposure = t >= TrailerTimeline.WorldCutAt ? 1.2f : t < 16.0 ? 1f + 0.3f * TrailerCurves.SmoothStep(6.0, 14.0, t) : 1f;
            _post.SetShaderParameter(SnExposure, exposure);
            if (_opt.MarkFrame >= 0) // alignment test: only the marked frame is visible (white)
            {
                _post.SetShaderParameter(SnFade, _frame == _opt.MarkFrame ? 1f : 0f);
                _post.SetShaderParameter("exposure", _frame == _opt.MarkFrame ? 1000f : 1f);
            }
        }

        SoftenLight(t);
        if (t >= TrailerTimeline.WorldCutAt) LightTheWorld();

        if (_opt.StillsMode && _stillFrames.Contains(_frame))
        {
            _stillFrames.Remove(_frame);
            _pendingStill = _frame; // the image of this frame is available next frame
        }
        _frame++;
    }

    private void UpdateCamera(double t, float dt)
    {
        int si = TrailerTimeline.ShotIndex(t);
        Shot shot = TrailerTimeline.Shots[si];
        CamKey k = TrailerCurves.Camera(shot.Keys, t);
        Vector3 pos = k.Pos, look = k.Look;
        if (shot.Follow)
        {
            Vector3 w = _wisp.GlobalPosition;
            if (_anchorShot != si) { _anchor = w; _anchorShot = si; }   // cut: snap
            else _anchor = _anchor.Lerp(w, 1f - Mathf.Exp(-2.2f * dt)); // soft follow: no bob/drift jitter
            float th = Mathf.Atan2(_anchor.Z, _anchor.X);
            var outward = new Vector3(Mathf.Cos(th), 0f, Mathf.Sin(th));
            var fwd = new Vector3(-Mathf.Sin(th), 0f, Mathf.Cos(th));
            pos = _anchor + outward * k.Pos.X + Vector3.Up * k.Pos.Y + fwd * k.Pos.Z;
            look = _anchor + outward * k.Look.X + Vector3.Up * k.Look.Y + fwd * k.Look.Z;
        }
        else _anchorShot = si;

        _camera.GlobalPosition = pos;
        if (!pos.IsEqualApprox(look)) _camera.LookAt(look, Vector3.Up);
        _camera.Fov = k.Fov;
        if (_camAttr != null)
        {
            _camAttr.DofBlurFarDistance = k.DofFar;
            _camAttr.DofBlurFarTransition = Mathf.Max(12f, k.DofFar * 0.8f);
        }
    }

    /// <summary>
    /// Trailer grading of the wisp (runs after Wisp/LumenWorld wrote their values this frame):
    ///  - less fog in-scatter and a smaller halo in the close shots, so the light reads as a crisp core in haze
    ///    instead of a frame-filling glow;
    ///  - the blink (17.0) as a gentle swell: the light's flash and the ground pulse rise over ~0.4 s and peak far
    ///    lower than in the game (photosensitivity rule: no sudden wide-area brightness change).
    /// </summary>
    private void SoftenLight(double t)
    {
        _wispLight ??= _wisp.GetNodeOrNull<OmniLight3D>("Light");
        _wispHalo ??= _wisp.GetNodeOrNull<Node3D>("Halo");
        float close = 1f - TrailerCurves.SmoothStep(8.0, 16.0, t);   // 1 in the close opening shots
        if (t >= 21.0) close = 0f;
        if (_wispLight != null)
        {
            _wispLight.LightVolumetricFogEnergy = t < 21.0 ? Mathf.Lerp(0.3f, 0.2f, close) : 0.55f;
            // The wet puddles mirror the light's specular as a second blurry orb right below it in the downward
            // close shots (camera behind/above the light); no specular there.
            _wispLight.LightSpecular = t < 16.0 ? 0f : t < 21.0 ? 0.1f : 0.7f;
            double s = t - TrailerTimeline.BlinkAt;
            if (s >= 0 && s < 1.0)
            {
                // Wisp.Flash(): energy × (1 + 2.2·f²), f = 1 − 1.4·s. Replace the hard step by a soft swell.
                float f = Mathf.Max(0f, 1f - 1.4f * (float)s);
                float game = 1f + 2.2f * f * f;
                float soft = 1f + 0.55f * TrailerCurves.SmoothStep(0.0, 0.35, s) * Mathf.Max(0f, 1f - (float)s) ;
                _wispLight.LightEnergy *= soft / game;
            }
        }
        if (_wispHalo != null) _wispHalo.Scale = Vector3.One * Mathf.Lerp(0.85f, 0.62f, close);

        // Tighter bloom while the camera is near the light (sections 1–3): a crisp core, not a frame-wide glow.
        float g = t < 16.0 ? 1f - 0.35f * TrailerCurves.SmoothStep(10.0, 16.0, t) : t < 21.0 ? 0.7f : 0f;
        if (_env != null)
        {
            _env.GlowIntensity = Mathf.Lerp(0.85f, 0.5f, g);
            _env.GlowHdrThreshold = Mathf.Lerp(0.85f, 1.25f, g);
            _env.SetGlowLevel(4, Mathf.Lerp(1.0f, 0.35f, g));
            _env.SetGlowLevel(5, Mathf.Lerp(0.5f, 0.1f, g));
        }
        if (_moon != null) _moon.LightSpecular = t < 21.0 ? 0f : 0.3f; // no moon glints in the close puddles

        double ps = (t - TrailerTimeline.BlinkAt) / 2.4; // LumenWorld.PulseDuration
        if (ps >= 0 && ps < 1)
        {
            float intensity = 0.42f * Mathf.Pow(1f - (float)ps, 1.5f) * TrailerCurves.SmoothStep(0.0, 0.16, ps);
            RenderingServer.GlobalShaderParameterSet(SnPulseIntensity, intensity);
        }
    }

    private static readonly StringName SnPulseIntensity = "pulse_intensity";
    private OmniLight3D? _wispLight;
    private Godot.Environment? _env;
    private DirectionalLight3D? _moon;
    private Node3D? _wispHalo;

    /// <summary>
    /// Section 6 (after the cut): the awakened crystals light the world. Their lights reach further and the
    /// ground/stone keep more of their colour outside the wisp's reveal radius (in-memory only, trailer run).
    /// Runs late every frame so it wins over StimulusEngine's own light animation.
    /// </summary>
    private void LightTheWorld()
    {
        if (!_worldLit)
        {
            _worldLit = true;
            if (_world.GetNodeOrNull<MeshInstance3D>("Ground")?.Mesh?.SurfaceGetMaterial(0) is ShaderMaterial ground)
                ground.SetShaderParameter("darkness_floor", 0.42f);
            var gen = _world.GetNodeOrNull<WorldGenerator>("World");
            if (gen?.RockMaterial is ShaderMaterial rock) rock.SetShaderParameter("darkness_floor", 0.4f);
            if (gen?.ColumnMaterial is ShaderMaterial col) col.SetShaderParameter("darkness_floor", 0.36f);
            if (_world.GetNodeOrNull<DirectionalLight3D>("Moonlight") is { } moon) moon.LightEnergy = 0.45f;
        }
        if (_stim == null) return;
        var g = _world.GetNodeOrNull<Node>("World");
        for (int k = 0; k < _stim.ClusterCount; k++)
        {
            if (!_stim.IsAwake(k) || g?.GetNodeOrNull<OmniLight3D>($"CrystalLight{k}") is not { } light) continue;
            light.LightEnergy = 4.5f;
            light.OmniRange = 18f;
            light.OmniAttenuation = 0.85f;
        }
    }

    private bool _worldLit;

    // ------------------------------------------------------------------ output

    private void SaveStill(int frame)
    {
        _pendingStill = -1;
        Image? img = GetViewport().GetTexture()?.GetImage();
        string file = Path.Combine(_opt.OutDir, "stills", $"still_{((double)frame / Fps).ToString("00.000", Inv)}.png");
        if (img == null) { GD.PushWarning($"[Trailer] still unavailable: {file}"); return; }
        Error err = img.SavePng(file);
        GD.Print($"[Trailer] still {file} ({img.GetWidth()}x{img.GetHeight()}): {err}");
    }

    private bool _finished;

    private void Finish()
    {
        if (_finished) return;
        _finished = true;
        RenderingServer.RenderLoopEnabled = true;
        WriteEvents();
        GD.Print($"[Trailer] Done after {_frame} frames.");
        GetTree().Quit(0);
    }

    private void WriteEvents()
    {
        var sb = new StringBuilder();
        sb.Append("{\"fps\": ").Append(Fps).Append(", \"frames\": ").Append(_opt.Frames).Append(",\n \"events\": [");
        for (int i = 0; i < _events.Count; i++) sb.Append(i == 0 ? "" : ",\n            ").Append(_events[i]);
        sb.Append("],\n \"calm\": [");
        var calm = TrailerTimeline.CalmKeyframes();
        for (int i = 0; i < calm.Count; i++)
            sb.Append(i == 0 ? "" : ", ").Append('[').Append(calm[i][0].ToString("0.0##", Inv)).Append(", ")
              .Append(calm[i][1].ToString("0.0###", Inv)).Append(']');
        sb.Append("],\n \"awakened_at_cut\": {\"t\": ").Append(TrailerTimeline.WorldCutAt.ToString("0.0", Inv))
          .Append(", \"targets\": [");
        var all = new List<string> { TrailerTimeline.Select1, TrailerTimeline.Select2 };
        all.AddRange(TrailerTimeline.AwakenAtCut);
        for (int i = 0; i < all.Count; i++) sb.Append(i > 0 ? ", " : "").Append('"').Append(all[i]).Append('"');
        sb.Append("]}}\n");
        string file = Path.Combine(_opt.OutDir, _opt.StillsMode ? "stills" : "", "events.json");
        File.WriteAllText(file, sb.ToString());
        GD.Print($"[Trailer] Wrote {file}");
    }

    /// <summary>Late node: runs after the wisp moved this frame, so the camera frames the current position.</summary>
    private sealed partial class CameraOperator : Node
    {
        private readonly TrailerDirector _d;
        public CameraOperator() => _d = null!;
        public CameraOperator(TrailerDirector d) => _d = d;
        public override void _Process(double delta) => _d.LateProcess(delta);
    }
}
