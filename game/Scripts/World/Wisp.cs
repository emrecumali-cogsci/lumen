using Godot;

namespace Lumen.World;

/// <summary>
/// The player's light. Cruises slowly along the world loop, floats and drifts on its own,
/// can be nudged sideways (motor imagery / arrow keys), and expresses the player's calm:
/// calm → steady, wide, warm-white light; restless → small, flickering, ember-orange light.
/// </summary>
public partial class Wisp : Node3D
{
    [Export] public float PathRadius { get; set; } = WorldConfig.PathRadius;
    [Export] public float BaseHeight { get; set; } = 1.45f;
    [Export] public float LateralLimit { get; set; } = 4f;
    [Export] public float NudgeAcceleration { get; set; } = 7f;
    [Export] public float MinSpeed { get; set; } = 0.45f;
    [Export] public float MaxSpeed { get; set; } = 1.3f;
    [Export] public float MinRange { get; set; } = 6f;
    [Export] public float MaxRange { get; set; } = 20f;
    [Export] public float MinEnergy { get; set; } = 1.6f;
    [Export] public float MaxEnergy { get; set; } = 6.5f;
    [Export] public Color CalmColor { get; set; } = new(1.0f, 0.86f, 0.68f);
    [Export] public Color RestlessColor { get; set; } = new(1.0f, 0.58f, 0.30f);
    [Export] public float PulseRingRadius { get; set; } = 9f;
    [Export] public float PulseRingDuration { get; set; } = 1.5f;

    /// <summary>Smoothed calm 0..1, written by LumenWorld each frame.</summary>
    public float Calm { get; set; } = 0.5f;
    /// <summary>Intro fade 0..1 (light ignition at scene start).</summary>
    public float Intro { get; set; } = 1f;
    /// <summary>Horizontal unit direction of travel.</summary>
    public Vector3 Forward { get; private set; } = Vector3.Forward;
    /// <summary>Path angle in radians (exposed for debugging / camera).</summary>
    public float PathAngle => _theta;
    /// <summary>
    /// Scripted motion (trailer director): when true the light does not advance along its path by itself;
    /// the path angle is set from outside with <see cref="SetPathAngle"/>. Drift, bob and steering still apply.
    /// </summary>
    public bool ScriptedPath { get; set; }

    /// <summary>Place the light at path angle <paramref name="theta"/> (radians); used with <see cref="ScriptedPath"/>.</summary>
    public void SetPathAngle(float theta) => _theta = theta;
    /// <summary>Extra radial offset (m, negative = toward the loop centre) for scripted motion; 0 in the game.</summary>
    public float ScriptedRadiusOffset { get; set; }

    // Cached StringNames: passing a string literal allocates a new StringName on every call, which at
    // hundreds of FPS produces steady garbage and periodic .NET GC hitches (see docs/perf, G1 notes).
    private static readonly StringName SnIntensity = "intensity";
    private static readonly StringName SnEdgeColor = "edge_color";
    private static readonly StringName SnColor = "color";
    private static readonly StringName SnProgress = "progress";

    private MeshInstance3D _core = null!;
    private MeshInstance3D _halo = null!;
    private OmniLight3D _light = null!;
    private GpuParticles3D _trail = null!;
    private MeshInstance3D _ring = null!;
    private ShaderMaterial? _coreMat;
    private ShaderMaterial? _haloMat;
    private ShaderMaterial? _ringMat;

    private float _theta;
    private float _lateral;
    private float _lateralVel;
    private float _time;
    private float _flash;
    private float _ringT = -1f;

    public override void _Ready()
    {
        _core = GetNode<MeshInstance3D>("Core");
        _halo = GetNode<MeshInstance3D>("Halo");
        _light = GetNode<OmniLight3D>("Light");
        _trail = GetNode<GpuParticles3D>("Trail");
        _ring = GetNode<MeshInstance3D>("PulseRing");
        _coreMat = _core.GetActiveMaterial(0) as ShaderMaterial;
        _haloMat = _halo.GetActiveMaterial(0) as ShaderMaterial;
        _ringMat = _ring.GetActiveMaterial(0) as ShaderMaterial;
        _ring.Visible = false;
        UpdateTransform(0f);
    }

    /// <summary>
    /// Put the light back at the start of its path, as on scene load (for a new session without reloading the
    /// scene). Clears steering, flash and ring, and restarts the trail so it does not streak across the jump.
    /// </summary>
    public void ResetToStart()
    {
        _theta = 0f;
        _lateral = 0f;
        _lateralVel = 0f;
        _time = 0f;
        _flash = 0f;
        _ringT = -1f;
        _ring.Visible = false;
        UpdateTransform(0f);
        _trail.Restart();
    }

    /// <summary>Steering intent. dir = "left" | "right" | "none".</summary>
    public void Nudge(string dir, float confidence)
    {
        // Seen from behind, screen-right points toward the loop centre (decreasing radius).
        float sign = dir switch { "left" => 1f, "right" => -1f, _ => 0f };
        _lateralVel += sign * confidence * NudgeAcceleration * 0.1f;
    }

    /// <summary>Blink pulse: energy flash and an expanding ring at the current position.</summary>
    public void Flash()
    {
        _flash = 1f;
        _ringT = 0f;
        _ring.GlobalPosition = GlobalPosition + Vector3.Down * 0.35f;
        _ring.Visible = true;
    }

    public override void _Process(double delta)
    {
        float dt = (float)delta;
        _time += dt;
        UpdateTransform(dt);
        UpdateLight(dt);
        UpdateRing(dt);
    }

    private void UpdateTransform(float dt)
    {
        float speed = Mathf.Lerp(MinSpeed, MaxSpeed, Calm) * Mathf.Lerp(0.2f, 1f, Intro);
        if (!ScriptedPath) _theta += speed / PathRadius * dt;

        // Steering: damped lateral velocity with a soft wall at the corridor limit.
        _lateralVel *= Mathf.Exp(-2.4f * dt);
        float over = Mathf.Abs(_lateral) - LateralLimit;
        if (over > 0f) _lateralVel -= Mathf.Sign(_lateral) * over * 6f * dt;
        _lateral += _lateralVel * dt;

        // Autonomous drift: incommensurate sines read as organic, never repeating motion.
        float wander = 0.55f * Mathf.Sin(_time * 0.23f) + 0.3f * Mathf.Sin(_time * 0.61f + 1.3f);
        float bob = 0.16f * Mathf.Sin(_time * 1.1f) + 0.06f * Mathf.Sin(_time * 2.7f + 0.4f);
        float r = PathRadius + _lateral + wander + ScriptedRadiusOffset;

        float c = Mathf.Cos(_theta), s = Mathf.Sin(_theta);
        GlobalPosition = new Vector3(c * r, BaseHeight + bob, s * r);
        Forward = new Vector3(-s, 0f, c);
    }

    private void UpdateLight(float dt)
    {
        _flash = Mathf.Max(0f, _flash - dt * 1.4f);
        float flash = _flash * _flash;

        // Restless minds flicker: noise amplitude grows as calm falls.
        float amp = Mathf.Lerp(0.28f, 0.035f, Calm);
        float flicker = 1f + amp * (0.5f * Mathf.Sin(_time * 13.7f) + 0.3f * Mathf.Sin(_time * 23.1f + 1.7f) + 0.2f * Mathf.Sin(_time * 7.3f + 0.5f));

        Color color = RestlessColor.Lerp(CalmColor, Calm);
        _light.LightColor = color;
        _light.LightEnergy = Mathf.Lerp(MinEnergy, MaxEnergy, Calm) * flicker * (1f + flash * 2.2f) * Intro;
        _light.OmniRange = Mathf.Lerp(MinRange, MaxRange, Mathf.Pow(Calm, 0.85f)) * (1f + flash * 0.4f) * Mathf.Lerp(0.3f, 1f, Intro);

        _coreMat?.SetShaderParameter(SnIntensity, Mathf.Lerp(3.5f, 7.5f, Calm) * flicker * (1f + flash * 2.5f) * Intro);
        _coreMat?.SetShaderParameter(SnEdgeColor, RestlessColor.Lerp(new Color(1f, 0.66f, 0.34f), Calm));
        _haloMat?.SetShaderParameter(SnIntensity, Mathf.Lerp(0.45f, 0.9f, Calm) * (1f + flash * 1.5f) * Intro);
        _haloMat?.SetShaderParameter(SnColor, color);
        _trail.SpeedScale = Mathf.Lerp(1.35f, 0.85f, Calm);
    }

    private void UpdateRing(float dt)
    {
        if (_ringT < 0f) return;
        _ringT += dt / PulseRingDuration;
        if (_ringT >= 1f)
        {
            _ringT = -1f;
            _ring.Visible = false;
            return;
        }
        float eased = 1f - Mathf.Pow(1f - _ringT, 3f);
        float size = Mathf.Max(0.05f, eased * PulseRingRadius * Mathf.Lerp(0.75f, 1.2f, Calm));
        _ring.Scale = new Vector3(size, 1f, size);
        _ringMat?.SetShaderParameter(SnProgress, _ringT);
    }
}
