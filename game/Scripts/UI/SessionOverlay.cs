using Godot;
using Lumen.Session;

namespace Lumen.UI;

/// <summary>
/// The screen for the two opening stages (docs/OYUN_TASARIMI_v1.md): the star sky of the
/// signal check, and the quiet instruction of the awakening. Fades out when play starts
/// and is not drawn again unless the session is restarted.
///
/// Wording is short and plain, for a 10-year-old and an adult alike: no second person
/// plural, no jargon on the player's side of the screen. The numbers live on the
/// operator panel (F3).
/// </summary>
public partial class SessionOverlay : CanvasLayer
{
    [Export] public float FadeSeconds { get; set; } = 1.4f;

    private Control _root = null!;
    private StarField _stars = null!;
    private Label _title = null!;
    private Label _subtitle = null!;
    private Label _footer = null!;
    private Control _progress = null!;
    private OperatorPanel _operator = null!;

    private float _alpha = 1f;
    private bool _leaving;

    public override void _Ready()
    {
        _root = GetNode<Control>("%Root");
        _stars = GetNode<StarField>("%Stars");
        _title = GetNode<Label>("%Title");
        _subtitle = GetNode<Label>("%Subtitle");
        _footer = GetNode<Label>("%Footer");
        _progress = GetNode<Control>("%Progress");
        _operator = GetNode<OperatorPanel>("%OperatorPanel");
        _operator.Visible = false;
        _progress.Draw += DrawProgress;

        SessionDirector? director = SessionDirector.Instance;
        if (director != null) director.StageChanged += OnStageChanged;
        Apply(director?.Stage ?? SessionStage.Play);
    }

    public override void _ExitTree()
    {
        SessionDirector? director = SessionDirector.Instance;
        if (director != null) director.StageChanged -= OnStageChanged;
    }

    private void OnStageChanged(SessionStage stage)
    {
        _leaving = stage == SessionStage.Play;
        if (_leaving)
        {
            // Skipped (benchmark, trailer, --no-session): never show, not even one frame.
            if (SessionDirector.Instance?.Skipped == true) _alpha = 0f;
        }
        else
        {
            _alpha = 1f;
            SetProcess(true);   // the session can be restarted (fair mode, next player)
        }
        Apply(stage);
    }

    private void Apply(SessionStage stage)
    {
        _stars.Visible = stage == SessionStage.SignalCheck;
        _progress.Visible = stage == SessionStage.Awakening;
        switch (stage)
        {
            case SessionStage.SignalCheck:
                _title.Text = "Yıldızlar";
                _subtitle.Text = "Başlığı rahatça tak. Her yıldız bir elektrot;\nteması iyi olunca yanar.";
                break;
            case SessionStage.Awakening:
                _title.Text = "Uyanış";
                _subtitle.Text = "Işığa sakince bak. Bir dakika sürecek.";
                break;
            default:
                _title.Text = "";
                _subtitle.Text = "";
                _leaving = true;
                break;
        }
    }

    public override void _Process(double delta)
    {
        SessionDirector? director = SessionDirector.Instance;
        if (director == null) { _root.Visible = false; return; }

        if (_leaving)
        {
            _alpha = Mathf.Max(0f, _alpha - (float)delta / Mathf.Max(FadeSeconds, 0.01f));
            if (_alpha <= 0f)
            {
                _root.Visible = false;
                _operator.Visible = false;
                SetProcess(false);
                return;
            }
        }

        _root.Visible = true;
        _root.Modulate = new Color(1, 1, 1, _alpha);

        if (director.Stage == SessionStage.SignalCheck)
        {
            ChannelCheck check = director.Check;
            _footer.Text = check.Channels.Count == 0
                ? "Köprü bekleniyor…  ·  ENTER ile geç"
                : director.ContinueOverdue
                    ? $"{check.RequiredLit}/{check.RequiredCount} yıldız · ENTER ile yine de devam"
                    : $"{check.RequiredLit}/{check.RequiredCount} yıldız yandı";
        }
        else if (director.Stage == SessionStage.Awakening)
        {
            int left = Mathf.CeilToInt((float)(director.AwakeningSeconds - director.StageElapsed));
            _footer.Text = $"{Mathf.Max(left, 0)} sn";
            _progress.QueueRedraw();
        }
        else
        {
            _footer.Text = "";
        }
    }

    /// <summary>Hairline arc that fills over the awakening: a minute, not a loading bar.</summary>
    private void DrawProgress()
    {
        SessionDirector? director = SessionDirector.Instance;
        if (director == null) return;
        var centre = _progress.Size * 0.5f;
        float r = Mathf.Min(_progress.Size.X, _progress.Size.Y) * 0.5f - 4f;
        _progress.DrawArc(centre, r, 0f, Mathf.Tau, 64, HudStyle.Track, 2f, true);
        _progress.DrawArc(centre, r, -Mathf.Pi / 2f,
            -Mathf.Pi / 2f + Mathf.Tau * director.AwakeningProgress, 64,
            HudStyle.Warm with { A = 0.75f }, 2f, true);
    }

    public override void _UnhandledInput(InputEvent @event)
    {
        if (@event is not InputEventKey { Pressed: true, Echo: false } key) return;
        if (key.Keycode != Key.F3) return;
        _operator.Visible = !_operator.Visible;
        GetViewport().SetInputAsHandled();
    }
}
