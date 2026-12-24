using System.Text;
using System.Text.RegularExpressions;

namespace ResultsPage.Data;

/// <summary>One model's user-visible card data as one export row. Both formats share this projection; nothing else from
/// results.json is exported (no per-class PRIME scores, no per-case data, no showcases).</summary>
public sealed record ExportRow(
    string Model,
    string Engine,
    string Quantization,
    string Grade,
    string TotalMemory,
    string GpuMemory,
    string SystemRam,
    string ChoiceQuestions,
    string ChoiceProject,
    string ChoiceSpeed,
    string PrimeSummary);

/// <summary>
/// The Models list export (approved design): projects the visible card data (ModelCard.razor) into one row per list item,
/// in list order, and formats it as a Reddit pipe table or a CSV file. Every value comes from the same Fmt, Grades and
/// MemoryInfo logic the cards use — nothing is recomputed and the raw document is never serialized.
/// Display safety: every cell is checked before it is written for literal leaks (restricted names, LAN addresses, internal
/// paths and hosts, URLs); a failing value becomes <see cref="Redacted"/> instead of leaking. There is no word vocabulary
/// or per-column allowlist: the export only copies text the public cards already display, so ordinary words (including
/// new model, engine and quant labels) pass verbatim. The export trusts that the labels in the public feed (written by
/// backend/bench_export.py) are already fit for public display; the literal checks are defense in depth, not a content
/// filter. backend/bench_scrub.py only reports findings, it does not edit or block feed labels. The only URLs the Markdown carries are the two fixed public links in the
/// footer; the CSV has no footer.
/// </summary>
public static partial class ModelExport
{
    /// <summary>The fixed public bench link the Markdown footer carries. Data-derived URLs never become links.</summary>
    public const string BenchUrl = "https://bench.coderproject.org";

    /// <summary>The display text the footer uses for <see cref="BenchUrl"/>.</summary>
    public const string BenchLabel = "bench.coderproject.org";

    /// <summary>The fixed GitHub link the Markdown footer carries (the repository's public home).</summary>
    public const string GitHubUrl = "https://github.com/MudXtra/bench";

    /// <summary>What a cell that fails the display checks is replaced with, so its value cannot leak.</summary>
    public const string Redacted = "[redacted]";

    /// <summary>The file name the CSV download uses.</summary>
    public const string CsvFileName = "bench-results.csv";

    /// <summary>Names that must never appear in an export, matched as whole words, case-insensitively. The operator's live
    /// list lives outside the repository (BENCH_SCRUB_PATTERNS, backend/bench_scrub.py); this built-in set mirrors the
    /// shipped example entries and is the page's own extension point. The operator's real names are deliberately not
    /// embedded here — writing them into a tracked file would itself expose them. Keeping them out of the feed's labels
    /// is up to whoever writes the feed; this export does not catch them.</summary>
    public static readonly IReadOnlySet<string> RestrictedNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        "example-internal-host",
        "example-person-name",
    };

    /// <summary>The eleven columns, in order; both formats and the download use this one list.</summary>
    public static string[] Headers(string primeName) =>
        ["Model", "Engine", "Quantization", "Grade", "Total memory (128K, 1 lane)", "GPU memory", "System RAM",
         "Choice 1K Questions", "Choice 1K Project", "Choice 1K Speed", PublicPrimeHeader(primeName)];

    private static string PublicPrimeHeader(string primeName) => Safe(primeName) switch
    {
        "" or Redacted => "PRIME-2K",
        var label => label,
    };

    private static string[] Cells(ExportRow r) =>
        [r.Model, r.Engine, r.Quantization, r.Grade, r.TotalMemory, r.GpuMemory, r.SystemRam,
         r.ChoiceQuestions, r.ChoiceProject, r.ChoiceSpeed, r.PrimeSummary];

    /* ---------- display safety ---------- */

    // A LAN address: RFC1918, loopback and link-local IPv4, plus the private IPv6 forms (loopback ::1, link-local
    // fe80::/10, unique-local fc00::/7). The lookarounds keep versions and quant tokens ("v3.10.0", "Q8_0") from being
    // mistaken for one; a public address (8.8.8.8, 2001:4860:4860::8888) is not restricted.
    [GeneratedRegex(@"(?<![\w.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|127(?:\.\d{1,3}){3}|169\.254(?:\.\d{1,3}){2})(?![\w.])|(?<![\w.:])(?i:(?:::1(?![\w.:])|f[cd][0-9a-f]{2}|fe[89ab][0-9a-f])(?::[0-9a-f:]+)*)")]
    private static partial Regex LanIp();

    // Absolute paths, the same built-in rule as backend/bench_scrub.py extended with the common FHS roots; the Windows
    // branch is any drive-letter root. The lookbehind keeps the dotted file name "llama.cpp" from matching.
    [GeneratedRegex(@"(?<![\w.])/(?:home|Users|root|mnt|srv|media|opt|usr|var|tmp|run|data|proc|sys|dev|etc|bin|sbin|lib|boot)/[A-Za-z0-9._-]+(?:/|\b)|(?i:\b[A-Z]:\\)")]
    private static partial Regex InternalPath();

    // Hosts that name an internal machine. A public host without a scheme (example.com:8080) is not restricted.
    [GeneratedRegex(@"(?i)\b(?:localhost|broadcasthost|[\w-]+\.(?:local|localhost|internal|lan|corp|intranet|localdomain))\b")]
    private static partial Regex InternalHost();

    // Any URL inside a value (scheme: or www.). The footer's two fixed links are added by the format, never by data.
    [GeneratedRegex(@"(?i)\b(?:https?|ftps?|ssh|git|ws|wss|file|mailto|telnet|smb|data|javascript|blob):|\bwww\.[a-z0-9][a-z0-9.-]*\.[a-z]{2,}")]
    private static partial Regex Url();

    // The restricted names as one alternation, each entry escaped and matched as a whole word, case-insensitively.
    // Built from the set (not [GeneratedRegex]) so the list above stays the single source.
    private static readonly Regex Restricted = new(
        string.Join("|", RestrictedNames.Select(n => @"\b" + Regex.Escape(n) + @"\b")),
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    /// <summary>The export-safe form of one displayed string: whitespace collapsed to the single-spaced text the card
    /// renders, then the literal display checks (restricted names, LAN addresses, internal paths, internal hosts, URLs);
    /// a value that fails any check becomes <see cref="Redacted"/> instead of leaking. Everything else, including words
    /// never seen before, is published verbatim. Numbers formatted by Fmt always pass.</summary>
    public static string Safe(string? value)
    {
        var v = string.Join(" ", (value ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (v.Length == 0) return "";
        return Restricted.IsMatch(v) || LanIp().IsMatch(v) || InternalPath().IsMatch(v) || InternalHost().IsMatch(v) || Url().IsMatch(v)
            ? Redacted
            : v;
    }

    /* ---------- projection ---------- */

    /// <summary>One row per list item, in that exact order — the card's own strings, not recomputed values.</summary>
    public static IReadOnlyList<ExportRow> Rows(IReadOnlyList<ModelEntry> list, string primeName) =>
        [.. list.Select(m => Row(m, primeName))];

    private static ExportRow Row(ModelEntry m, string primeName)
    {
        var c = m.Choice;
        var total = Fmt.Gb(MemoryInfo.Min(m));                       // the card's "64.1 GB" / "not measured" wording
        var split = total is not null ? m.Memory?.DisplaySplit : null; // the card shows the split only with a total

        return new ExportRow(
            Model: Safe(m.Name),
            Engine: Safe(string.Join(" ", new[] { m.Engine, m.EngineVersion }.Where(s => !string.IsNullOrEmpty(s)))),
            Quantization: Safe(m.Quant),
            Grade: Grades.DisplaySlug(m) == "prime" ? Safe(primeName) : Safe(c is null ? "" : Grades.Verdict(m)),
            TotalMemory: total ?? "not measured",
            GpuMemory: split is { } g ? Fmt.Gb(g.Gpu) ?? "" : "",
            SystemRam: split is { } s ? Fmt.Gb(s.System) ?? "" : "",
            ChoiceQuestions: Fmt.Pct(c?.QuestionsPct, 1),
            ChoiceProject: Fmt.IsNum(c?.Project?.RunsPassed) ? Fmt.N(c!.Project!.RunsPassed) + "/" + Fmt.N(c.Project.RunsTotal) : "—",
            ChoiceSpeed: Fmt.N(c?.Speed?.DecodeTps, 1) + " tok/s",
            PrimeSummary: m.Prime2K is { } p ? Safe(PrimeLine(p)) : "");
    }

    /// <summary>The card's PRIME-2K line as one cell: run status, pass/fail (withdrawn scores count as pending), the
    /// withdrawal note, the overall number (only when nothing is withdrawn) and the progress text.</summary>
    private static string PrimeLine(PrimeResult p)
    {
        var parts = new List<string> { Grades.PrimeStatus(p) };
        if (p.Verdict is { } v)
        {
            var k = Grades.OverallKind(v, Grades.WithdrawnScoreKeys(p));
            parts.Add(k == "pending" ? "Pass/fail pending" : Grades.VerdictWord(k));
        }
        if (Grades.WithdrawnScores(p) is { Count: > 0 } wd)
            parts.Add(string.Join(" and ", wd) + " withdrawn · re-run pending");
        if (Fmt.IsNum(p.OverallPct) && Grades.WithdrawnScoreKeys(p).Count == 0)
            parts.Add(Fmt.Pct(p.OverallPct, 1) + " overall");
        if (Grades.PrimeProgress(p) is { Length: > 0 } progress)
            parts.Add(progress);
        return string.Join(" · ", parts);
    }

    /* ---------- Markdown (Reddit) ---------- */

    // The characters that would change how Reddit renders a cell: the delimiter, the escape character, emphasis, code,
    // strike/superscript, link brackets, HTML markup and template braces. Line-start-only markers (# + - ! >) and
    // parentheses are inert inside a table cell and stay plain.
    private const string MdEscapable = @"\|`*_~^[]<>&{}";

    /// <summary>Escapes one cell value for a Reddit pipe table, preserving the plain displayed value.</summary>
    public static string EscapeMd(string value)
    {
        var sb = new StringBuilder(value.Length + 8);
        foreach (var ch in value)
        {
            if (MdEscapable.IndexOf(ch) >= 0) sb.Append('\\');
            sb.Append(ch);
        }
        return sb.ToString();
    }

    /// <summary>The Reddit Markdown form: a pipe table (header, separator row, one row per list item) and a footer
    /// paragraph with the two fixed public links. No code fence.</summary>
    public static string Markdown(IReadOnlyList<ModelEntry> list, string primeName)
    {
        var rows = Rows(list, primeName);
        var headers = Headers(primeName);
        var sb = new StringBuilder();
        sb.Append('|').Append(string.Join("|", headers.Select(EscapeMd))).Append("|\n");
        sb.Append(string.Concat(Enumerable.Repeat("|---", headers.Length))).Append("|\n");
        foreach (var r in rows)
            sb.Append('|').Append(string.Join("|", Cells(r).Select(EscapeMd))).Append("|\n");
        sb.Append($"\nSource: [{BenchLabel}]({BenchUrl}) · [GitHub]({GitHubUrl})\n");
        return sb.ToString();
    }

    /* ---------- CSV ---------- */

    /// <summary>The CSV form: RFC-4180-style rows with CRLF endings and quoting where required. Values a spreadsheet would
    /// evaluate (= + - @ and a leading tab or CR) get a leading apostrophe, so untrusted text cannot run as a formula.
    /// The UTF-8 BOM is added by the download (page.js), not here.</summary>
    public static string Csv(IReadOnlyList<ModelEntry> list, string primeName)
    {
        var sb = new StringBuilder();
        sb.Append(string.Join(",", Headers(primeName).Select(EscapeCsv))).Append("\r\n");
        foreach (var r in Rows(list, primeName))
            sb.Append(string.Join(",", Cells(r).Select(EscapeCsv))).Append("\r\n");
        return sb.ToString();
    }

    /// <summary>One CSV field: the formula guard first, then quoting (RFC 4180: quotes double, quoting is needed for
    /// comma, quote, CR or LF; a field with outer spaces is quoted so the guard and the value survive a round trip; a
    /// field already starting with an apostrophe is quoted, not doubled — Excel would otherwise swallow its own text
    /// marker and the value would not round-trip).</summary>
    public static string EscapeCsv(string cell)
    {
        var v = cell.Length > 0 && "=+-@\t\r".IndexOf(cell[0]) >= 0 ? "'" + cell : cell;
        if (v.Length == 0) return v;
        if (v.Contains(',') || v.Contains('"') || v.Contains('\r') || v.Contains('\n') || v[0] == ' ' || v[^1] == ' ' || cell[0] == '\'')
            return "\"" + v.Replace("\"", "\"\"") + "\"";
        return v;
    }
}
