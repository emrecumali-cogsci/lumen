using Godot;
using Lumen.Session;

namespace Lumen.UI;

/// <summary>
/// Operator panel for the signal check: every channel with its contact quality, whether
/// it gates the session, and a one-line hint for what to do about it. Toggled with F3.
///
/// Written for someone standing next to the player with the headset in their hands, so
/// it names the electrode and says what to try, rather than showing a number alone.
/// </summary>
public partial class OperatorPanel : Control
{
    [Export] public int RowHeight { get; set; } = 22;
    [Export] public int FontSize { get; set; } = 12;
    [Export] public float BarWidth { get; set; } = 90f;

    public override void _Process(double delta)
    {
        if (IsVisibleInTree()) QueueRedraw();
    }

    public override void _Draw()
    {
        SessionDirector? director = SessionDirector.Instance;
        if (director == null) return;
        ChannelCheck check = director.Check;
        Font font = GetThemeDefaultFont();
        Font spaced = HudStyle.Spaced;

        float w = Size.X;
        var pad = new Vector2(16f, 14f);
        int rows = Mathf.Max(check.Channels.Count, 1);
        float h = pad.Y * 2f + 44f + rows * RowHeight;

        DrawRect(new Rect2(Vector2.Zero, new Vector2(w, h)), new Color(0.02f, 0.03f, 0.05f, 0.82f));
        DrawRect(new Rect2(Vector2.Zero, new Vector2(w, h)), HudStyle.Track, false, 1f);

        float y = pad.Y + 12f;
        DrawString(spaced, new Vector2(pad.X, y), "OPERATÖR  ·  SİNYAL KONTROLÜ",
            HorizontalAlignment.Left, -1, FontSize, HudStyle.TextDim);
        string tally = $"{check.RequiredLit}/{check.RequiredCount}";
        DrawString(font, new Vector2(0, y), tally, HorizontalAlignment.Right, w - pad.X,
            FontSize + 1, HudStyle.Text);

        y += 18f;
        string stage = director.Stage switch
        {
            SessionStage.SignalCheck => director.ContinueOverdue
                ? "süre doldu  ·  ENTER: yine de devam"
                : "ENTER: devam",
            SessionStage.Awakening => $"uyanış  ·  {director.StageElapsed:0} / {director.AwakeningSeconds:0} sn",
            _ => "oyun",
        };
        DrawString(font, new Vector2(pad.X, y), stage, HorizontalAlignment.Left, -1,
            FontSize, HudStyle.TextFaint);

        y += 20f;
        if (check.Channels.Count == 0)
        {
            DrawString(font, new Vector2(pad.X, y + 14f), "Köprüden kanal kalitesi gelmiyor.",
                HorizontalAlignment.Left, -1, FontSize, HudStyle.Offline);
            return;
        }

        foreach (ChannelCheck.Channel ch in check.Channels)
        {
            y += RowHeight;
            Color nameColour = ch.Lit ? HudStyle.Text : ch.Required ? HudStyle.Offline : HudStyle.TextFaint;
            DrawString(font, new Vector2(pad.X, y), ch.Name, HorizontalAlignment.Left, -1,
                FontSize, nameColour);
            if (!ch.Required)
                DrawString(spaced, new Vector2(pad.X + 48f, y), "·", HorizontalAlignment.Left, -1,
                    FontSize, HudStyle.TextFaint);

            // Quality bar.
            float bx = pad.X + 64f;
            var track = new Rect2(bx, y - 8f, BarWidth, 5f);
            DrawRect(track, HudStyle.Track);
            Color bar = HudStyle.QualityColor(ch.Quality);
            DrawRect(new Rect2(bx, y - 8f, Mathf.Max(1f, BarWidth * ch.Quality), 5f), bar);
            if (ch.Required)
            {
                float tx = bx + BarWidth * check.LitThreshold;
                DrawLine(new Vector2(tx, y - 11f), new Vector2(tx, y - 1f), HudStyle.TextDim, 1f);
            }

            DrawString(font, new Vector2(bx + BarWidth + 10f, y),
                Mathf.RoundToInt(ch.Quality * 100f).ToString(), HorizontalAlignment.Left, -1,
                FontSize, HudStyle.TextDim);
            DrawString(font, new Vector2(bx + BarWidth + 44f, y), ChannelCheck.Hint(ch),
                HorizontalAlignment.Left, w - (bx + BarWidth + 56f), FontSize,
                ch.Lit ? HudStyle.Online : HudStyle.TextDim);
        }
    }
}
