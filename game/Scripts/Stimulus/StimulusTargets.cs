using System;
using System.Globalization;

namespace Lumen.Stimulus;

/// <summary>
/// SSVEP target table of docs/STIMULUS.md §1 (JFPM: frequency + phase) and the sampled-sinusoid luminance
/// L_k(i) = 0.5 · (1 + sin(2π · f_k · i / R + φ_k)). The table lives here and in the <c>code</c> strings only;
/// the bridge parses the codes, never a copy of this table.
/// </summary>
public static class StimulusTargets
{
    public const int Count = 9;

    /// <summary>Stimulus frequency in Hz, index = crystal number.</summary>
    public static readonly double[] FrequencyHz = { 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 8.5 };

    /// <summary>Phase in units of π rad, index = crystal number.</summary>
    public static readonly double[] PhasePi = { 0.0, 0.5, 1.0, 1.5, 0.0, 0.5, 1.0, 1.5, 1.0 };

    /// <summary>Target ids "crystal_0".."crystal_8" (built once).</summary>
    public static readonly string[] Ids = BuildIds();

    /// <summary>Codes "ssvep:f=8.0;ph=0.5" (built once).</summary>
    public static readonly string[] Codes = BuildCodes();

    /// <summary>Crystal index of a target id, or -1.</summary>
    public static int IndexOf(string id)
    {
        for (int k = 0; k < Count; k++)
            if (string.Equals(Ids[k], id, StringComparison.Ordinal)) return k;
        return -1;
    }

    /// <summary>Luminance 0..1 of target <paramref name="k"/> at window frame <paramref name="i"/> (0 = first frame)
    /// for refresh rate <paramref name="refreshHz"/>. Pure function of the frame index; no allocation.</summary>
    public static double Luminance(int k, long i, double refreshHz) =>
        Luminance(FrequencyHz[k], PhasePi[k], i, refreshHz);

    public static double Luminance(double freqHz, double phasePi, long i, double refreshHz) =>
        0.5 * (1.0 + Math.Sin(2.0 * Math.PI * freqHz * i / refreshHz + phasePi * Math.PI));

    /// <summary>Formats a code exactly as the contract shows it: one decimal minimum, '.' separator.</summary>
    public static string FormatCode(double freqHz, double phasePi) =>
        $"ssvep:f={Num(freqHz)};ph={Num(phasePi)}";

    private static string Num(double v) => v.ToString("0.0##", CultureInfo.InvariantCulture);

    private static string[] BuildIds()
    {
        var ids = new string[Count];
        for (int k = 0; k < Count; k++) ids[k] = "crystal_" + k.ToString(CultureInfo.InvariantCulture);
        return ids;
    }

    private static string[] BuildCodes()
    {
        var codes = new string[Count];
        for (int k = 0; k < Count; k++) codes[k] = FormatCode(FrequencyHz[k], PhasePi[k]);
        return codes;
    }
}
