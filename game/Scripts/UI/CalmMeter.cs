using Godot;

namespace Lumen.UI;

/// <summary>
/// Minimal calm meter: spaced caption, hairline track with quarter ticks, warm fill with a glowing head.
/// </summary>
[Tool]
public partial class CalmMeter : Control
{
    private float _value = 0.5f;

    [Export(PropertyHint.Range, "0,1")]
    public float Value
    {
        get => _value;
        set { _value = Mathf.Clamp(value, 0f, 1f); QueueRedraw(); }
    }

    [Export] public string Caption { get; set; } = "CALM";
    [Export] public int CaptionSize { get; set; } = 12;
    [Export] public int ValueSize { get; set; } = 13;
    [Export] public float TrackY { get; set; } = 30f;

    public override void _Draw()
    {
        Font spaced = HudStyle.Spaced;
        Font font = GetThemeDefaultFont();
        float w = Size.X;

        DrawString(spaced, new Vector2(0, 14), Caption, HorizontalAlignment.Left, -1, CaptionSize, HudStyle.TextDim);
        string pct = Mathf.RoundToInt(_value * 100f).ToString();
        DrawString(font, new Vector2(0, 15), pct, HorizontalAlignment.Right, w, ValueSize, HudStyle.Text);

        // Track and ticks.
        DrawLine(new Vector2(0, TrackY), new Vector2(w, TrackY), HudStyle.Track, 2f, true);
        for (int i = 1; i < 4; i++)
        {
            float x = w * i / 4f;
            DrawLine(new Vector2(x, TrackY - 3f), new Vector2(x, TrackY + 3f), HudStyle.TextFaint, 1f, true);
        }

        // Fill: ember (restless) → warm ivory (calm).
        float fx = Mathf.Max(1f, w * _value);
        Color fill = HudStyle.Ember.Lerp(HudStyle.Warm, _value);
        DrawLine(new Vector2(0, TrackY), new Vector2(fx, TrackY), fill with { A = 0.25f }, 6f, true);
        DrawLine(new Vector2(0, TrackY), new Vector2(fx, TrackY), fill, 2f, true);

        var head = new Vector2(fx, TrackY);
        DrawCircle(head, 9f, fill with { A = 0.08f }, true, -1f, true);
        DrawCircle(head, 5f, fill with { A = 0.22f }, true, -1f, true);
        DrawCircle(head, 2.6f, new Color(1f, 0.97f, 0.92f), true, -1f, true);
    }
}
