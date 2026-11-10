using Godot;

namespace Lumen.UI;

/// <summary>A small glowing status dot. Optional breathing pulse (e.g. while searching).</summary>
[Tool]
public partial class StatusDot : Control
{
    private Color _color = HudStyle.Offline;
    [Export]
    public Color DotColor
    {
        get => _color;
        set { _color = value; QueueRedraw(); }
    }

    [Export] public float Radius { get; set; } = 3.5f;
    [Export] public bool Breathing { get; set; }

    private float _t;

    public override void _Process(double delta)
    {
        if (!Breathing) return;
        _t += (float)delta;
        QueueRedraw();
    }

    public override void _Draw()
    {
        Vector2 c = Size * 0.5f;
        float k = Breathing ? 0.55f + 0.45f * Mathf.Sin(_t * 3f) : 1f;
        DrawCircle(c, Radius * 2.6f, _color with { A = 0.10f * k }, true, -1f, true);
        DrawCircle(c, Radius * 1.6f, _color with { A = 0.22f * k }, true, -1f, true);
        DrawCircle(c, Radius, _color with { A = 0.35f + 0.65f * k }, true, -1f, true);
    }
}
