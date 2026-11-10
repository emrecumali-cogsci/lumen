using System;
using System.Collections.Generic;
using Godot;
using Lumen.Session;

namespace Lumen.UI;

/// <summary>
/// The sky of the signal-check stage ("Yıldızlar"): one star per electrode. A star is a
/// faint point while contact is poor, fills as the quality holds, and settles into a
/// warm, slowly breathing light once the channel is confirmed good.
///
/// Positions are laid out once from the channel order and are stable for the rest of the
/// stage, so the operator can learn where each electrode sits on screen. Gating channels
/// (the SSVEP / occipital ones) are drawn larger and nearer the centre; the rest are
/// smaller and further out, present but visibly not what the session is waiting for.
/// </summary>
public partial class StarField : Control
{
    [Export] public float CoreRadius { get; set; } = 0.26f;   // fraction of the smaller side
    [Export] public float OuterRadius { get; set; } = 0.42f;
    [Export] public bool ShowNames { get; set; } = true;
    [Export] public int NameSize { get; set; } = 11;

    private readonly List<Vector2> _spots = new();
    private int _laidOutFor = -1;
    private float _t;

    public override void _Process(double delta)
    {
        if (!IsVisibleInTree()) return;
        _t += (float)delta;
        QueueRedraw();
    }

    public override void _Draw()
    {
        ChannelCheck? check = SessionDirector.Instance?.Check;
        if (check == null) return;
        IReadOnlyList<ChannelCheck.Channel> channels = check.Channels;
        if (channels.Count == 0)
        {
            DrawString(HudStyle.Spaced, new Vector2(0, Size.Y * 0.5f), "KANAL BEKLENİYOR",
                HorizontalAlignment.Center, Size.X, 13, HudStyle.TextFaint);
            return;
        }

        Layout(channels);
        Font font = GetThemeDefaultFont();

        for (int i = 0; i < channels.Count && i < _spots.Count; i++)
        {
            ChannelCheck.Channel ch = channels[i];
            Vector2 p = _spots[i];
            float scale = ch.Required ? 1f : 0.62f;
            // Lit stars breathe, each slightly out of step with the next.
            float breath = ch.Lit ? 0.85f + 0.15f * Mathf.Sin(_t * 1.1f + i * 0.9f) : 1f;

            Color colour = ch.Lit ? HudStyle.Warm
                : ch.Quality >= check.LitThreshold ? HudStyle.Warm.Lerp(HudStyle.Offline, 0.5f)
                : ch.Quality >= 0.25f ? HudStyle.Offline
                : HudStyle.Bad;
            float dim = ch.Lit ? 1f : 0.30f + 0.45f * ch.Progress;

            // Halo, then the point itself.
            if (ch.Lit)
            {
                DrawCircle(p, 22f * scale * breath, colour with { A = 0.06f }, true, -1f, true);
                DrawCircle(p, 12f * scale * breath, colour with { A = 0.16f }, true, -1f, true);
            }
            DrawCircle(p, (ch.Lit ? 4.2f : 2.6f) * scale * breath,
                colour with { A = dim }, true, -1f, true);

            // Progress ring: how much of the hold is done.
            if (!ch.Lit && ch.Progress > 0.02f)
                DrawArc(p, 10f * scale, -Mathf.Pi / 2f,
                    -Mathf.Pi / 2f + Mathf.Tau * ch.Progress, 24, colour with { A = 0.55f },
                    1.6f, true);

            if (ShowNames)
            {
                // DrawString centres only within a given width, so measure and offset.
                float half = font.GetStringSize(ch.Name, HorizontalAlignment.Left, -1, NameSize).X * 0.5f;
                DrawString(font, p + new Vector2(-half, 24f * scale), ch.Name,
                    HorizontalAlignment.Left, -1, NameSize,
                    ch.Lit ? HudStyle.TextDim : HudStyle.TextFaint);
            }
        }
    }

    /// <summary>Place the stars once: gating channels on an inner ring, the rest outside.</summary>
    private void Layout(IReadOnlyList<ChannelCheck.Channel> channels)
    {
        if (_laidOutFor == channels.Count && _spots.Count == channels.Count) return;
        _spots.Clear();
        var centre = Size * 0.5f;
        float unit = Mathf.Min(Size.X, Size.Y);

        int inner = 0, outer = 0;
        foreach (ChannelCheck.Channel ch in channels) { if (ch.Required) inner++; else outer++; }
        int innerSeen = 0, outerSeen = 0;

        foreach (ChannelCheck.Channel ch in channels)
        {
            bool core = ch.Required;
            int n = Math.Max(core ? inner : outer, 1);
            int k = core ? innerSeen++ : outerSeen++;
            // Start at the top and go clockwise; the outer ring is offset half a step so
            // the two rings do not line up into spokes.
            float a = -Mathf.Pi / 2f + Mathf.Tau * (k + (core ? 0f : 0.5f)) / n;
            float r = unit * (core ? CoreRadius : OuterRadius);
            // A single star belongs in the middle, not on a ring of one.
            if (n == 1 && core) { _spots.Add(centre); continue; }
            _spots.Add(centre + new Vector2(Mathf.Cos(a), Mathf.Sin(a) * 0.72f) * r);
        }
        _laidOutFor = channels.Count;
    }
}
