using Godot;

namespace Lumen.World;

/// <summary>
/// Lazy cinematic follow camera: behind and above the wisp, looking down at an angle.
/// A calmer player gets a wider, higher view (the world opens up); a restless one a tighter frame.
/// </summary>
public partial class CameraRig : Camera3D
{
    [Export] public NodePath TargetPath { get; set; } = new("../Wisp");
    [Export] public float FollowSharpness { get; set; } = 1.8f;
    [Export] public float LookSharpness { get; set; } = 3.2f;
    [Export] public float BackDistanceMin { get; set; } = 8.5f;
    [Export] public float BackDistanceMax { get; set; } = 12f;
    [Export] public float HeightMin { get; set; } = 6.2f;
    [Export] public float HeightMax { get; set; } = 9f;
    [Export] public float LookAhead { get; set; } = 3f;

    private Wisp? _target;
    private Vector3 _fwd = Vector3.Forward;
    private Vector3 _look;
    private float _calm = 0.5f;
    private float _time;
    private bool _snapped;

    public override void _Ready()
    {
        _target = GetNodeOrNull<Wisp>(TargetPath);
        if (_target == null) GD.PushWarning($"[CameraRig] Target '{TargetPath}' not found.");
    }

    /// <summary>Jump to the target on the next frame instead of gliding (used by LumenWorld.RestartIntro).</summary>
    public void Snap(float calm)
    {
        _calm = Mathf.Clamp(calm, 0f, 1f);
        _snapped = false;
    }

    public override void _Process(double delta)
    {
        if (_target == null) return;
        float dt = (float)delta;
        _time += dt;
        _calm = Mathf.Lerp(_calm, _target.Calm, 1f - Mathf.Exp(-0.8f * dt));

        Vector3 tpos = _target.GlobalPosition;
        if (!_snapped)
        {
            _fwd = _target.Forward;
            GlobalPosition = Desired(tpos);
            _look = LookPoint(tpos);
            _snapped = true;
        }

        _fwd = _fwd.Lerp(_target.Forward, 1f - Mathf.Exp(-1.2f * dt)).Normalized();
        GlobalPosition = GlobalPosition.Lerp(Desired(tpos), 1f - Mathf.Exp(-FollowSharpness * dt));
        _look = _look.Lerp(LookPoint(tpos), 1f - Mathf.Exp(-LookSharpness * dt));

        // Very slight hand-held breathing so the frame never feels frozen.
        Vector3 sway = new(Mathf.Sin(_time * 0.37f) * 0.06f, Mathf.Sin(_time * 0.29f + 1f) * 0.05f, 0f);
        if (!GlobalPosition.IsEqualApprox(_look)) LookAt(_look + sway, Vector3.Up);
    }

    private Vector3 Desired(Vector3 tpos) =>
        tpos - _fwd * Mathf.Lerp(BackDistanceMin, BackDistanceMax, _calm) + Vector3.Up * Mathf.Lerp(HeightMin, HeightMax, _calm);

    private Vector3 LookPoint(Vector3 tpos) => tpos + _fwd * LookAhead + Vector3.Down * 0.6f;
}
