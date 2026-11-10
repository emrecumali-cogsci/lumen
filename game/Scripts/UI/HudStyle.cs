using Godot;

namespace Lumen.UI;

/// <summary>Shared HUD palette and fonts. Warm ivory text on deep night; accents match the world.</summary>
public static class HudStyle
{
    public static readonly Color Text = new(0.93f, 0.90f, 0.84f, 0.88f);
    public static readonly Color TextDim = new(0.93f, 0.90f, 0.84f, 0.42f);
    public static readonly Color TextFaint = new(0.93f, 0.90f, 0.84f, 0.22f);
    public static readonly Color Track = new(1f, 1f, 1f, 0.10f);
    public static readonly Color Warm = new(1.0f, 0.78f, 0.52f, 1f);
    public static readonly Color Ember = new(1.0f, 0.52f, 0.26f, 1f);
    public static readonly Color Online = new(0.42f, 0.90f, 0.72f, 1f);
    public static readonly Color Offline = new(0.95f, 0.70f, 0.36f, 1f);
    public static readonly Color Bad = new(1.0f, 0.38f, 0.32f, 1f);
    public static readonly Color Neutral = new(0.6f, 0.62f, 0.66f, 1f);

    private static FontVariation? _spaced;

    /// <summary>Default theme font with generous letter spacing for small caps-style labels.</summary>
    public static Font Spaced
    {
        get
        {
            _spaced ??= new FontVariation { BaseFont = ThemeDB.FallbackFont, SpacingGlyph = 3 };
            return _spaced;
        }
    }

    public static Color QualityColor(float q) =>
        q >= 0.7f ? Online : q >= 0.4f ? Offline : Bad;
}
