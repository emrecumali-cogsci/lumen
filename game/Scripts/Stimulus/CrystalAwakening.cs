using Godot;

namespace Lumen.Stimulus;

/// <summary>
/// One-shot awakening effect of a crystal cluster: a rising burst of sparks and a ground-level shockwave ring
/// in the crystal's colour. Frees itself when done. (The crystal's own emission and its OmniLight are animated by
/// <see cref="StimulusEngine"/>, because they persist.) Created only on the awakening event, never per frame.
/// </summary>
public partial class CrystalAwakening : Node3D
{
    private static readonly StringName SnProgress = "progress";
    private static readonly StringName SnColor = "color";
    private static readonly StringName SnEnergy = "energy";

    private static Shader? _sparkShader;
    private static Shader? _ringShader;

    private const float RingDuration = 1.4f;
    private const float RingRadius = 4.5f;
    private const float Lifetime = 3.0f;

    private readonly Color _color;
    private MeshInstance3D _ring = null!;
    private ShaderMaterial _ringMat = null!;
    private float _t;

    public CrystalAwakening() : this(Colors.White) { }

    public CrystalAwakening(Color color) => _color = color;

    public override void _Ready()
    {
        _sparkShader ??= GD.Load<Shader>("res://Shaders/soft_particle.gdshader");
        _ringShader ??= GD.Load<Shader>("res://Shaders/pulse_ring.gdshader");

        // Sparks: white-hot at birth, cooling to the crystal colour, rising and slowing.
        var ramp = new Gradient
        {
            Offsets = new[] { 0f, 0.08f, 0.45f, 1f },
            Colors = new[]
            {
                new Color(1f, 1f, 1f, 0f),
                new Color(1f, 0.98f, 0.94f, 1f),
                new Color(_color, 0.8f),
                new Color(_color, 0f),
            },
        };
        var process = new ParticleProcessMaterial
        {
            EmissionShape = ParticleProcessMaterial.EmissionShapeEnum.Sphere,
            EmissionSphereRadius = 0.45f,
            Direction = Vector3.Up,
            Spread = 55f,
            InitialVelocityMin = 1.4f,
            InitialVelocityMax = 4.2f,
            Gravity = new Vector3(0f, -0.35f, 0f),
            DampingMin = 1.2f,
            DampingMax = 2.4f,
            ScaleMin = 0.5f,
            ScaleMax = 1.5f,
            ColorRamp = new GradientTexture1D { Gradient = ramp },
            TurbulenceEnabled = true,
            TurbulenceNoiseStrength = 0.8f,
            TurbulenceNoiseScale = 2.5f,
            TurbulenceInfluenceMin = 0.05f,
            TurbulenceInfluenceMax = 0.15f,
        };
        var sparkMat = new ShaderMaterial { Shader = _sparkShader, RenderPriority = 2 };
        sparkMat.SetShaderParameter(SnEnergy, 4.5f);
        var sparks = new GpuParticles3D
        {
            Amount = 110,
            Lifetime = 2.2,
            OneShot = true,
            Explosiveness = 0.85f,
            Randomness = 0.4f,
            ProcessMaterial = process,
            DrawPass1 = new QuadMesh { Size = new Vector2(0.09f, 0.09f), Material = sparkMat },
            CastShadow = GeometryInstance3D.ShadowCastingSetting.Off,
            VisibilityAabb = new Aabb(new Vector3(-6f, -2f, -6f), new Vector3(12f, 12f, 12f)),
            Position = Vector3.Up * 0.9f,
        };
        AddChild(sparks);
        sparks.Emitting = true;

        _ringMat = new ShaderMaterial { Shader = _ringShader, RenderPriority = 1 };
        _ringMat.SetShaderParameter(SnColor, _color.Lerp(Colors.White, 0.35f));
        _ringMat.SetShaderParameter(SnEnergy, 2.0f);
        _ringMat.SetShaderParameter(SnProgress, 0f);
        _ring = new MeshInstance3D
        {
            Mesh = new PlaneMesh { Size = new Vector2(2f, 2f) },
            MaterialOverride = _ringMat,
            CastShadow = GeometryInstance3D.ShadowCastingSetting.Off,
            Position = Vector3.Up * 0.25f,
            Scale = new Vector3(0.05f, 1f, 0.05f),
        };
        AddChild(_ring);
    }

    public override void _Process(double delta)
    {
        _t += (float)delta;
        if (_t >= Lifetime)
        {
            QueueFree();
            return;
        }
        float p = _t / RingDuration;
        if (p >= 1f)
        {
            _ring.Visible = false;
            return;
        }
        float size = Mathf.Max(0.05f, (1f - Mathf.Pow(1f - p, 3f)) * RingRadius);
        _ring.Scale = new Vector3(size, 1f, size);
        _ringMat.SetShaderParameter(SnProgress, p);
    }
}
