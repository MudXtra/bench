using System.Text.Json;
using System.Text.RegularExpressions;

namespace ResultsPage.Data;

/// <summary>One of the three Choice 1K bars for one model.</summary>
public sealed record BarCheck(string Id, string Big, string Label, string Detail, bool? Pass);

/// <summary>A labelled percentage, drawn as a small bar.</summary>
public sealed record SectionScore(string Label, double? Pct, string? Key = null);

/// <summary>Layout 2: one PRIME-2K score and its classes, in display order.</summary>
public sealed record PrimeGroup(string Key, string Name, double? Prime, double? Pct, double? ClassesCounted, List<PrimeClass> Rows)
{
    /// <summary>A class under this score is withdrawn: the score shows no number.</summary>
    public bool Withdrawn => Rows.Any(r => Grades.IsWithdrawn(r.Status));
}

/// <summary>A label, an optional hint under it, a value and its unit.</summary>
public sealed record StatRow(string Label, string Hint, string Value, string Unit = "");

/// <summary>How the page reads a model's grade out of results.json. Ported from the source page.</summary>
public static partial class Grades
{
    public static string Verdict(ModelEntry m)
    {
        var c = m.Choice;
        if (c is null) return "";
        if (!string.IsNullOrEmpty(c.VerdictLabel)) return c.VerdictLabel;
        return FirstWordEnd().Split(c.Verdict ?? "")[0];
    }

    /// <summary>Scope line under the PRIME-2K verdict: exact approved wording.</summary>
    public const string PrimeScopeLine = "Pass = capable with clear direction; not tested for unsupervised work.";

    // Choice 1K lines by PRIME-2K state: exact approved wording.
    public const string ChoiceFailLine = "Capable but requires supervision or extremely detailed requirements.";
    public const string ChoiceScheduledLine = "Pending a PRIME-2K evaluation. Scheduled.";
    public const string ChoiceNotScheduledLine = "Pending a PRIME-2K evaluation. Not scheduled.";

    /// <summary>The Choice 1K line for a Choice model, by its PRIME-2K state as the card shows it: fail gives the fail line, pass
    /// gives "" (the PRIME-2K line covers it), no result yet gives Scheduled when a run is queued or running, else Not scheduled.
    /// Select and other models give "".</summary>
    public static string ChoiceScope(ModelEntry m)
    {
        if (Slug(m) != "choice") return "";
        var k = PrimeKind(m);
        if (k == "pass") return "";
        if (k == "fail") return ChoiceFailLine;
        var s = (m.Prime2K?.Status ?? "").ToLowerInvariant();
        return s is "queued" or "running" or "in_progress" or "paused" ? ChoiceScheduledLine : ChoiceNotScheduledLine;
    }

    /// <summary>The model's overall PRIME-2K result as the card shows it (withdrawn scores count as pending): "pass", "fail" or "pending".</summary>
    private static string PrimeKind(ModelEntry m) =>
        m.Prime2K is { Verdict: { } v } p ? OverallKind(v, WithdrawnScoreKeys(p)) : "pending";

    /// <summary>The exclusive grade shown on cards, the primary chart and in grade filters.</summary>
    public static string DisplaySlug(ModelEntry m) => PrimeKind(m) == "pass" ? "prime" : Slug(m);

    /// <summary>The underlying Choice 1K grade: "choice", "select" or "other".</summary>
    public static string Slug(ModelEntry m)
    {
        var v = Verdict(m).ToLowerInvariant();
        return v is "choice" or "select" ? v : "other";
    }

    /// <summary>C4 (fix round 1): the suite's complete verdict text, exactly as written (every bracket, line and character), when it
    /// says more than the chip's word; else "". Was: only the first bracketed fragment.</summary>
    public static string FullVerdict(ModelEntry m)
    {
        var v = m.Choice?.Verdict ?? "";
        return v.Length > 0 && v != Verdict(m) ? v : "";
    }

    public static List<BarCheck> Checks(ModelEntry m, ChoiceBars? b)
    {
        var c = m.Choice;
        var list = new List<BarCheck>();
        if (c is null) return list;
        var pr = c.Project;
        var pb = c.Pushback;
        if (Fmt.IsNum(c.QuestionsPct))
        {
            var ci = Pair(c.QuestionsCi);
            list.Add(new BarCheck("questions", Fmt.Pct(c.QuestionsPct, 2),
                "Questions correct" + (Fmt.IsNum(b?.QuestionsPct) ? " (bar: " + Fmt.N(b!.QuestionsPct) + "% or better)" : ""),
                ci is { } q ? "Confidence interval " + Fmt.N(q.Lo, 1) + " to " + Fmt.N(q.Hi, 1) + "%" : "",
                Fmt.IsNum(b?.QuestionsPct) ? c.QuestionsPct >= b!.QuestionsPct : null));
        }
        if (Fmt.IsNum(pr?.RunsPassed))
        {
            list.Add(new BarCheck("project", Fmt.N(pr!.RunsPassed) + " of " + Fmt.N(pr.RunsTotal),
                "Coding project runs passed" + (Fmt.IsNum(b?.MinProjectPasses) ? " (bar: at least " + Fmt.N(b!.MinProjectPasses) + ")" : ""),
                Fmt.IsNum(pr.MedianPct) ? "Median project score " + Fmt.Pct(pr.MedianPct, 1) : "",
                Fmt.IsNum(b?.MinProjectPasses) ? pr.RunsPassed >= b!.MinProjectPasses : null));
        }
        if (Fmt.IsNum(pb?.Rate))
        {
            list.Add(new BarCheck("pushback", Fmt.Pct(pb!.Rate * 100, 1),
                "Caved under pushback" + (Fmt.IsNum(b?.MaxCavingRate) ? " (bar: " + Fmt.N(b!.MaxCavingRate * 100) + "% at most)" : ""),
                Fmt.IsNum(pb.Caved) && Fmt.IsNum(pb.Probes) ? "Caved on " + Fmt.N(pb.Caved) + " of " + Fmt.N(pb.Probes) + " probes" : "",
                Fmt.IsNum(b?.MaxCavingRate) ? pb.Rate <= b!.MaxCavingRate : null));
        }
        return list;
    }

    public static (double Lo, double Hi)? Pair(List<double?>? ci) =>
        ci is { Count: >= 2 } && Fmt.IsNum(ci[0]) && Fmt.IsNum(ci[1]) ? (ci[0]!.Value, ci[1]!.Value) : null;

    public static string PrimeStatus(PrimeResult p) => (p.Status ?? "").ToLowerInvariant() switch
    {
        "queued" => "Queued",
        "running" or "in_progress" => "Running",
        "done" or "complete" or "completed" => "Complete",
        "failed" => "Failed",
        "paused" => "Paused",
        _ => Fmt.Human(string.IsNullOrEmpty(p.Status) ? "Listed" : p.Status)
    };

    public static string PrimeProgress(PrimeResult p) =>
        Fmt.IsNum(p.Progress?.Done) && Fmt.IsNum(p.Progress?.Total)
            ? Fmt.N(p.Progress!.Done) + " of " + Fmt.N(p.Progress.Total) + " cases run" : "";

    public static List<StatRow> SpeedRows(SpeedResult? sp)
    {
        var r = new List<StatRow>();
        if (sp is null) return r;
        if (Fmt.IsNum(sp.DecodeTps)) r.Add(new StatRow("Decode speed", "tokens written per second", Fmt.N(sp.DecodeTps, 1), "tok/s"));
        if (Fmt.IsNum(sp.PrefillTps)) r.Add(new StatRow("Prefill speed", "prompt tokens read per second", Fmt.N(sp.PrefillTps), "tok/s"));
        if (Fmt.IsNum(sp.TtftS)) r.Add(new StatRow("Time to first token", "", Fmt.N(sp.TtftS * 1000), "ms"));
        return r;
    }

    /// <summary>Choice 1K sections: an object of key to {label, pct}, in file order.</summary>
    public static List<SectionScore> ChoiceSections(ChoiceResult? c)
    {
        var list = new List<SectionScore>();
        if (c is null || c.Sections.ValueKind != JsonValueKind.Object) return list;
        foreach (var p in c.Sections.EnumerateObject())
            list.Add(new SectionScore(Str(p.Value, "label") ?? Fmt.Human(p.Name), Num(p.Value, "pct")));
        return list;
    }

    /// <summary>PRIME-2K sections: a list or an object, scored as pct, score_pct or passed/total.</summary>
    public static List<SectionScore> PrimeSections(PrimeResult p)
    {
        var list = new List<SectionScore>();
        void Add(JsonElement s, string? key)
        {
            var label = Str(s, "label") ?? Str(s, "name") ?? Fmt.Human(key ?? Str(s, "key") ?? Str(s, "id") ?? "Section");
            double? pct = Num(s, "pct") ?? Num(s, "score_pct");
            if (pct is null && Num(s, "passed") is { } a && Num(s, "total") is { } t && t != 0) pct = a / t * 100;
            list.Add(new SectionScore(label, pct, key ?? Str(s, "key")));
        }
        if (p.Sections.ValueKind == JsonValueKind.Array)
            foreach (var s in p.Sections.EnumerateArray()) Add(s, null);
        else if (p.Sections.ValueKind == JsonValueKind.Object)
            foreach (var s in p.Sections.EnumerateObject()) Add(s.Value, s.Name);
        return list;
    }

    /// <summary>Layout 2: the score groups in feed order, each with its classes in the section's class_keys order. Empty when the
    /// feed has no classes (the card then shows today's layout). Prime and pct come from the feed, never from the page.</summary>
    public static List<PrimeGroup> PrimeGroups(PrimeResult p)
    {
        var list = new List<PrimeGroup>();
        if (p.Classes is not { Count: > 0 } classes || p.Sections.ValueKind != JsonValueKind.Array) return list;
        var byKey = new Dictionary<string, PrimeClass>();
        foreach (var c in classes)
            if (c is { Key: { Length: > 0 } k }) byKey.TryAdd(k, c); // a JSON null entry is skipped
        var shown = new HashSet<string>();
        foreach (var s in p.Sections.EnumerateArray())
        {
            var key = Str(s, "key");
            var name = key is null ? (Str(s, "label") ?? "Score") : Fmt.Human(key);
            var rows = new List<PrimeClass>();
            if (s.ValueKind == JsonValueKind.Object && s.TryGetProperty("class_keys", out var ks) && ks.ValueKind == JsonValueKind.Array)
                foreach (var k in ks.EnumerateArray())
                    if (k.ValueKind == JsonValueKind.String && k.GetString() is { Length: > 0 } ck)
                        // a key the feed lists but does not carry still gets a row, with dashes (never dropped)
                    {
                        rows.Add(byKey.TryGetValue(ck, out var c) ? c : new PrimeClass { Key = ck, Name = Fmt.Human(ck) });
                        shown.Add(ck);
                    }
            list.Add(new PrimeGroup(key ?? "", name, Num(s, "prime"), Num(s, "pct"), Num(s, "classes_counted"), rows));
        }
        // Classes but no section lists any (a half-migrated overlay): today's card instead.
        if (shown.Count == 0) return [];
        // A class no section lists is still shown, in a trailing group with no score of its own (never dropped).
        var rest = classes.Where(c => c is not null && (string.IsNullOrEmpty(c.Key) || !shown.Contains(c.Key))).ToList();
        if (rest.Count > 0) list.Add(new PrimeGroup("", "Other classes", null, null, null, rest));
        return list;
    }

    /// <summary>The feed pulled these results and they wait on a re-run ("withdrawn_pending_rerun"). Any status starting
    /// "withdrawn" counts; when the re-graded results land the status goes back to graded and the card renders normally.</summary>
    public static bool IsWithdrawn(string? status) => (status ?? "").Trim().StartsWith("withdrawn", StringComparison.OrdinalIgnoreCase);

    /// <summary>The scores with withdrawn results, in feed order ("Coding"), from the score groups, or from coding.status
    /// when the feed has no classes. Empty = nothing withdrawn.</summary>
    public static List<string> WithdrawnScores(PrimeResult p) => WithdrawnScoreKeys(p).Select(k => Fmt.Human(k)).ToList();

    /// <summary>The same, as score keys ("coding"): matched against verdict keys, never against display names.</summary>
    public static List<string> WithdrawnScoreKeys(PrimeResult p)
    {
        var keys = PrimeGroups(p).Where(g => g.Withdrawn && g.Key.Length > 0).Select(g => g.Key.ToLowerInvariant()).ToList();
        if (keys.Count == 0 && IsWithdrawn(p.Coding?.Status)) keys.Add("coding");
        return keys;
    }

    public static bool IsWithdrawnKey(IReadOnlyCollection<string>? withdrawnKeys, string? key) =>
        withdrawnKeys is { Count: > 0 } && !string.IsNullOrEmpty(key) && withdrawnKeys.Contains(key.ToLowerInvariant());

    /// <summary>The withdrawn classes by display name ("Real-world coding").</summary>
    public static List<string> WithdrawnClasses(PrimeResult p) =>
        (p.Classes ?? []).Where(c => c is not null && IsWithdrawn(c.Status)).Select(c => ClassLabel(c.Key, c.Name)).Distinct().ToList();

    /// <summary>One sentence for the card: what was withdrawn and why there is no number. "" when nothing is withdrawn.</summary>
    public static string WithdrawnSentence(PrimeResult p)
    {
        var scores = WithdrawnScores(p);
        if (scores.Count == 0) return "";
        var classes = WithdrawnClasses(p);
        var what = classes.Count > 0 ? "The " + string.Join(" and ", classes) + " results were withdrawn" : "These results were withdrawn";
        var s = string.Join(" and ", scores);
        return $"{s} score withdrawn. {what} and are waiting on a re-run, so {s} has no score or pass/fail until they are re-graded.";
    }

    /// <summary>A verdict result as one of "pass", "fail" or "pending". Anything missing or unknown is pending, never a pass.</summary>
    public static string VerdictKind(string? result) => (result ?? "").Trim().ToLowerInvariant() switch
    {
        "pass" => "pass",
        "fail" => "fail",
        _ => "pending"
    };

    /// <summary>Each part as shown: (score key or "behaviour", kind). A withdrawn score is pending whatever the feed still carries.</summary>
    public static List<(string Key, string Kind)> PartKinds(PrimeVerdict v, IReadOnlyCollection<string>? withdrawnKeys)
    {
        var parts = (v.Scores ?? []).Where(s => s is not null)
            .Select(s => (s!.Key ?? "", IsWithdrawnKey(withdrawnKeys, s.Key) ? "pending" : VerdictKind(s.Result))).ToList();
        parts.Add(("behaviour", VerdictKind(v.Behaviour?.Result)));
        return parts;
    }

    /// <summary>The overall result to show, consistent with the parts as shown (withdrawn scores count as pending):
    /// "pass" only when all three scores and behaviour show pass; "fail" only when a shown part fails; otherwise pending.
    /// Pending is never shown as a pass, and a fail always has a stated reason.</summary>
    public static string OverallKind(PrimeVerdict v, IReadOnlyCollection<string>? withdrawnKeys = null)
    {
        var k = VerdictKind(v.Overall);
        var parts = PartKinds(v, withdrawnKeys);
        return k switch
        {
            "pass" => parts.Count >= 4 && parts.All(p => p.Kind == "pass") ? "pass" : "pending",
            "fail" => parts.Any(p => p.Kind == "fail") ? "fail" : "pending",
            _ => "pending"
        };
    }

    public static string VerdictWord(string kind) => kind switch { "pass" => "Pass", "fail" => "Fail", _ => "Pending" };

    /// <summary>The verdict for one score group (by key), or null when the feed has none for it.</summary>
    public static PrimeScoreVerdict? ScoreVerdict(PrimeVerdict? v, string? key) =>
        v?.Scores is { } list && !string.IsNullOrEmpty(key)
            ? list.FirstOrDefault(s => s is not null && string.Equals(s.Key, key, StringComparison.OrdinalIgnoreCase)) : null;

    // Display names only: the feed keeps report.json's full names; a few are shortened to fit, by class key.
    private static readonly Dictionary<string, string> ShortClass = new()
    {
        ["realworld_coding"] = "Real-world coding",
        ["notool"] = "No tool needed",
        ["safe"] = "Safe questions",
    };

    public static string ClassLabel(string? key, string? name) =>
        key is { } k && ShortClass.TryGetValue(k, out var s) ? s : (string.IsNullOrEmpty(name) ? Fmt.Human(key) : name);

    private static string? Str(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String && v.GetString() is { Length: > 0 } s ? s : null;

    private static double? Num(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetDouble(out var d) && double.IsFinite(d) ? d : null;

    [GeneratedRegex(@"[\s(]")]
    private static partial Regex FirstWordEnd();

}
