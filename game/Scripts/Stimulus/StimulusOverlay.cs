using Godot;
using Lumen.UI;

namespace Lumen.Stimulus;

/// <summary>
/// Screen-space parts of the stimulus: a quiet "focus on a crystal" hint with a thin progress line while a
/// window is open, and (in --photodiode mode) a white square in the top-left corner that mirrors crystal_0's
/// luminance frame by frame. Built in code; driven by <see cref="StimulusEngine"/>, which owns all timing.
/// </summary>
public partial class StimulusOverlay : CanvasLayer
{
    private const float BarWidth = 220f;
    private const float FadeIn = 0.25f;
    private const float FadeOut = 0.45f;
    public const int PhotodiodeSize = 120;

    private Control _hint = null!;
    private Label _keys = null!;
    private ColorRect _fill = null!;
    private ColorRect? _square;
    private float _alpha;
    private bool _open;

    public bool PhotodiodeEnabled { get; init; }

    public override void _Ready()
    {
        // Above the HUD (10) and post-fx (1): the photodiode square must be the raw value, untouched by post-fx.
        Layer = 12;

        var root = new Control { MouseFilter = Control.MouseFilterEnum.Ignore };
        root.SetAnchorsPreset(Control.LayoutPreset.FullRect);
        AddChild(root);

        var box = new VBoxContainer
        {
            MouseFilter = Control.MouseFilterEnum.Ignore,
            AnchorLeft = 0.5f, AnchorRight = 0.5f, AnchorTop = 1f, AnchorBottom = 1f,
            OffsetLeft = -260f, OffsetRight = 260f, OffsetTop = -214f, OffsetBottom = -146f,
            GrowHorizontal = Control.GrowDirection.Both,
            GrowVertical = Control.GrowDirection.Begin,
            Alignment = BoxContainer.AlignmentMode.End,
        };
        box.AddThemeConstantOverride("separation", 9);
        root.AddChild(box);
        _hint = box;

        var title = new Label
        {
            Text = "BİR KRİSTALE ODAKLAN",
            HorizontalAlignment = HorizontalAlignment.Center,
            MouseFilter = Control.MouseFilterEnum.Ignore,
            LabelSettings = new LabelSettings
            {
                Font = HudStyle.Spaced,
                FontSize = 14,
                FontColor = HudStyle.Text,
                ShadowSize = 8,
                ShadowColor = new Color(0f, 0f, 0f, 0.6f),
            },
        };
        box.AddChild(title);

        var bar = new Control
        {
            CustomMinimumSize = new Vector2(BarWidth, 2f),
            SizeFlagsHorizontal = Control.SizeFlags.ShrinkCenter,
            MouseFilter = Control.MouseFilterEnum.Ignore,
        };
        bar.AddChild(new ColorRect { Color = HudStyle.Track, Size = new Vector2(BarWidth, 2f), MouseFilter = Control.MouseFilterEnum.Ignore });
        _fill = new ColorRect
        {
            Color = new Color(HudStyle.Warm, 0.8f),
            Size = new Vector2(0f, 2f),
            MouseFilter = Control.MouseFilterEnum.Ignore,
        };
        bar.AddChild(_fill);
        box.AddChild(bar);

        _keys = new Label
        {
            HorizontalAlignment = HorizontalAlignment.Center,
            MouseFilter = Control.MouseFilterEnum.Ignore,
            LabelSettings = new LabelSettings { Font = HudStyle.Spaced, FontSize = 11, FontColor = HudStyle.TextDim },
        };
        box.AddChild(_keys);

        _hint.Modulate = Colors.Transparent;
        _hint.Visible = false;

        if (PhotodiodeEnabled)
        {
            _square = new ColorRect
            {
                Color = Colors.Black,
                Position = Vector2.Zero,
                Size = new Vector2(PhotodiodeSize, PhotodiodeSize),
                MouseFilter = Control.MouseFilterEnum.Ignore,
            };
            root.AddChild(_square);
        }
    }

    /// <summary>Window opened: show the hint. <paramref name="keys"/> (keyboard digits) may be null.</summary>
    public void ShowWindow(string? keys)
    {
        _open = true;
        _keys.Text = keys ?? "";
        _keys.Visible = keys != null;
        _fill.Size = new Vector2(0f, 2f);
        _hint.Visible = true;
    }

    public void HideWindow() => _open = false;

    /// <summary>Per frame while open: 0..1 elapsed fraction of the window.</summary>
    public void SetProgress(float t) => _fill.Size = new Vector2(BarWidth * Mathf.Clamp(t, 0f, 1f), 2f);

    /// <summary>Photodiode square value: exactly the luminance written to crystal_0 this frame (0 when idle).</summary>
    public void SetPhotodiode(float l)
    {
        if (_square != null) _square.Color = new Color(l, l, l, 1f);
    }

    public override void _Process(double delta)
    {
        float target = _open ? 1f : 0f;
        if (_alpha == target) return;
        float step = (float)delta / (_open ? FadeIn : FadeOut);
        _alpha = _open ? Mathf.Min(1f, _alpha + step) : Mathf.Max(0f, _alpha - step);
        _hint.Modulate = new Color(1f, 1f, 1f, _alpha * _alpha * (3f - 2f * _alpha));
        if (_alpha <= 0f) _hint.Visible = false;
    }
}
