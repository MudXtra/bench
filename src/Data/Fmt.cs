using System.Globalization;
using System.Text.RegularExpressions;

namespace ResultsPage.Data;

/// <summary>Number, percent and date wording, the same as the source page.</summary>
public static partial class Fmt
{
    private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    public static bool IsNum(double? v) => v is double x && double.IsFinite(x);

    /// <summary>A number with thousands separators and <paramref name="d"/> decimals, or a dash.</summary>
    public static string N(double? v, int d = 0) => v is double x && double.IsFinite(x) ? x.ToString("N" + d, Inv) : "—";

    public static string Pct(double? v, int d = 1) => IsNum(v) ? N(v, d) + "%" : "—";

    /// <summary>The value rounded UP to the tenth (null when missing or not finite). Both the "64 GB" text and the VRAM filter use it,
    /// so what the card shows and what the filter decides can never disagree (fix rounds 4 and 6).</summary>
    public static double? UpTenth(double? v) =>
        // decimal, so 100.2 stays 100.2 (as a double, 100.2 * 10 is just above 1002 and would ceil to 100.3)
        v is double x && double.IsFinite(x) && Math.Abs(x) < 1e15 ? (double)(Math.Ceiling((decimal)x * 10m) / 10m) : null;

    /// <summary>"64 GB"; one decimal only when not whole ("23.5 GB"); null for a missing value. Rounds UP to the tenth, so a value
    /// shown as "64 GB" always fits the 64 GB filter (64.04 shows as "64.1 GB"; fix round 4).</summary>
    public static string? Gb(double? v)
    {
        if (UpTenth(v) is not double r) return null;
        return (r == Math.Round(r) ? N(r, 0) : N(r, 1)) + " GB";
    }

    public static string Plural(double k, string one, string many) => k == 1 ? one : many;

    /// <summary>"no_output" to "No output".</summary>
    public static string Human(string? s)
    {
        var t = Separators().Replace(s ?? "", " ");
        return t.Length == 0 ? t : char.ToUpperInvariant(t[0]) + t[1..];
    }

    /// <summary>A CSS length or percentage that never uses a comma.</summary>
    public static string Css(double v, int d = 2) => v.ToString("F" + d, Inv);

    public static string When(string? iso)
    {
        if (DateTimeOffset.TryParse(iso, Inv, DateTimeStyles.AssumeUniversal, out var t))
            return t.ToLocalTime().ToString("MMM d, h:mm tt", Inv);
        return iso ?? "";
    }

    public static string Clock(DateTimeOffset? t) => t is { } x ? x.ToLocalTime().ToString("h:mm tt", Inv) : "";

    [GeneratedRegex("[_-]+")]
    private static partial Regex Separators();
}
