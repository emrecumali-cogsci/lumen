using System;
using System.Collections.Generic;
using System.Linq;

namespace Lumen.Session;

/// <summary>
/// Signal check bookkeeping for the "Yıldızlar" stage (docs/OYUN_TASARIMI_v1.md).
///
/// One entry per EEG channel the bridge reports contact quality for. A channel's star
/// lights once its quality has stayed at or above <see cref="LitThreshold"/> for
/// <see cref="HoldSeconds"/>, and goes out again only below <see cref="DropThreshold"/>,
/// so a momentary dip does not flicker a star the operator has already seen settle.
///
/// Only the SSVEP / occipital channels gate the stage: those are the ones the decoder
/// reads. The rest are tracked and shown on the operator panel, but a loose Fz does not
/// hold up the session. If no channel name is recognised (an unusual montage), every
/// channel counts as required rather than none.
///
/// Plain C# on purpose: no Godot types, so the rules are readable and testable on their own.
/// </summary>
public sealed class ChannelCheck
{
    /// <summary>Quality at or above this, held for <see cref="HoldSeconds"/>, lights a star.</summary>
    public float LitThreshold { get; set; } = 0.6f;

    /// <summary>How long the quality must hold before the star lights.</summary>
    public double HoldSeconds { get; set; } = 3.0;

    /// <summary>A lit star goes out below this (hysteresis against brief dips).</summary>
    public float DropThreshold { get; set; } = 0.5f;

    /// <summary>A channel the bridge stops reporting for this long is treated as gone.</summary>
    public double StaleSeconds { get; set; } = 5.0;

    /// <summary>Channel names that gate the stage, matched case-insensitively.
    /// Defaults cover the Unicorn and MAXI occipital/parietal montages (bridge:
    /// UnicornBackend / MaxiBackend decode_channels).</summary>
    public IReadOnlyCollection<string> RequiredNames { get; set; } = new[]
    {
        "O1", "Oz", "O2", "POz", "PO3", "PO4", "PO7", "PO8", "Pz",
    };

    public sealed class Channel
    {
        public string Name = "";
        /// <summary>Latest contact quality, 0..1.</summary>
        public float Quality;
        /// <summary>How long the quality has been good, in seconds (0 once it drops).</summary>
        public double HeldFor;
        /// <summary>Star lit: good contact, confirmed over time.</summary>
        public bool Lit;
        /// <summary>This channel gates the stage (an SSVEP / occipital electrode).</summary>
        public bool Required;
        /// <summary>The name is in <see cref="RequiredNames"/>.</summary>
        public bool Matched;
        /// <summary>Session time of the last report, for staleness.</summary>
        public double LastSeen;
        /// <summary>0..1 progress towards lighting, for the UI.</summary>
        public float Progress;
    }

    private readonly List<Channel> _channels = new();
    private readonly Dictionary<string, Channel> _byName = new(StringComparer.OrdinalIgnoreCase);
    private double _clock;
    private bool _anyMatched;

    /// <summary>Channels in the order the bridge first reported them (montage order).</summary>
    public IReadOnlyList<Channel> Channels => _channels;

    public int RequiredCount => _channels.Count(c => c.Required);
    public int RequiredLit => _channels.Count(c => c.Required && c.Lit);
    public int LitCount => _channels.Count(c => c.Lit);

    /// <summary>True once every gating channel's star is lit (and there is at least one).</summary>
    public bool AllRequiredLit => RequiredCount > 0 && RequiredLit == RequiredCount;

    /// <summary>Gating channels whose star is not lit: what the bridge should stop decoding from.</summary>
    public string[] UnlitRequired() =>
        _channels.Where(c => c.Required && !c.Lit).Select(c => c.Name).ToArray();

    /// <summary>Mean quality over the gating channels, or 0 without any.</summary>
    public float RequiredQuality()
    {
        var picks = _channels.Where(c => c.Required).ToList();
        return picks.Count == 0 ? 0f : picks.Average(c => c.Quality);
    }

    public void Reset()
    {
        _channels.Clear();
        _byName.Clear();
        _anyMatched = false;
        _clock = 0;
    }

    /// <summary>Feed one `quality` message from the bridge (channel name → 0..1).</summary>
    public void Report(IEnumerable<KeyValuePair<string, float>> channels)
    {
        bool added = false;
        foreach (KeyValuePair<string, float> kv in channels)
        {
            string name = kv.Key;
            if (string.IsNullOrWhiteSpace(name)) continue;
            if (!_byName.TryGetValue(name, out Channel? ch))
            {
                ch = new Channel { Name = name, Matched = Matches(name) };
                _byName[name] = ch;
                _channels.Add(ch);
                added = true;
            }
            ch.Quality = Math.Clamp(kv.Value, 0f, 1f);
            ch.LastSeen = _clock;
        }
        if (added) RefreshRequired();
    }

    /// <summary>Recognised channels gate the stage; if none is recognised, all of them do.</summary>
    private void RefreshRequired()
    {
        _anyMatched = _channels.Any(c => c.Matched);
        foreach (Channel ch in _channels) ch.Required = !_anyMatched || ch.Matched;
    }

    /// <summary>Advance the hold timers by one frame. Call every frame while the stage runs.</summary>
    public void Tick(double delta)
    {
        _clock += delta;
        foreach (Channel ch in _channels)
        {
            if (_clock - ch.LastSeen > StaleSeconds)
            {
                // The bridge stopped reporting (link dropped): no evidence of contact.
                ch.Quality = 0f;
                ch.HeldFor = 0;
                ch.Lit = false;
                ch.Progress = 0f;
                continue;
            }

            if (ch.Quality >= LitThreshold)
            {
                ch.HeldFor += delta;
                if (ch.HeldFor >= HoldSeconds) ch.Lit = true;
            }
            else if (ch.Quality < DropThreshold)
            {
                ch.HeldFor = 0;
                ch.Lit = false;
            }
            // Between DropThreshold and LitThreshold: hold the timer, keep the verdict.

            ch.Progress = ch.Lit ? 1f
                : (float)Math.Clamp(ch.HeldFor / Math.Max(HoldSeconds, 1e-3), 0.0, 1.0);
        }
    }

    /// <summary>Short per-channel hint for the operator panel.</summary>
    public static string Hint(Channel ch) => ch.Lit ? "ok"
        : ch.Quality <= 0.01f ? "sinyal yok"
        : ch.Quality < 0.25f ? "temas çok zayıf"
        : ch.Quality < 0.6f ? "elektrotu bastır / saçı ayır"
        : "sabitleniyor…";

    private bool Matches(string name) =>
        RequiredNames.Contains(name, StringComparer.OrdinalIgnoreCase);
}
