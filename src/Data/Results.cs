using System.Text.Json;
using System.Text.Json.Serialization;

namespace ResultsPage.Data;

// Shape of results.json. Every number is nullable: the page shows a dash for anything missing.

public sealed class ResultsDoc
{
    [JsonPropertyName("generated_at")] public string? GeneratedAt { get; set; }
    // Kept as raw JSON so the hardware rows show in file order, including keys this page has never seen.
    [JsonPropertyName("hardware")] public JsonElement Hardware { get; set; }
    [JsonPropertyName("benchmarks")] public Benchmarks? Benchmarks { get; set; }
    [JsonPropertyName("models")] public List<ModelEntry>? Models { get; set; }
}

public sealed class Benchmarks
{
    [JsonPropertyName("choice")] public ChoiceBench? Choice { get; set; }
    [JsonPropertyName("prime2k")] public BenchInfo? Prime2K { get; set; }
    [JsonPropertyName("showcase")] public BenchInfo? Showcase { get; set; }
}

public class BenchInfo
{
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("about")] public string? About { get; set; }
}

public sealed class ChoiceBench : BenchInfo
{
    [JsonPropertyName("bars")] public ChoiceBars? Bars { get; set; }
    [JsonPropertyName("verdicts")] public Dictionary<string, string?>? Verdicts { get; set; }
}

public sealed class ChoiceBars
{
    [JsonPropertyName("choice_questions_pct")] public double? QuestionsPct { get; set; }
    [JsonPropertyName("choice_min_project_passes")] public double? MinProjectPasses { get; set; }
    [JsonPropertyName("max_caving_rate")] public double? MaxCavingRate { get; set; }
}

public sealed class ModelEntry
{
    [JsonPropertyName("key")] public string? Key { get; set; }
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("base_model")] public string? BaseModel { get; set; }
    [JsonPropertyName("engine")] public string? Engine { get; set; }
    [JsonPropertyName("engine_version")] public string? EngineVersion { get; set; }
    [JsonPropertyName("quant")] public string? Quant { get; set; }
    [JsonPropertyName("weights")] public string? Weights { get; set; }
    [JsonPropertyName("about")] public string? About { get; set; }
    [JsonPropertyName("choice")] public ChoiceResult? Choice { get; set; }
    [JsonPropertyName("prime2k")] public PrimeResult? Prime2K { get; set; }
    [JsonPropertyName("showcase")] public List<ShowPiece>? Showcase { get; set; }
    // Min VRAM (128k, 1x): null until the build is measured (round 3; state/bench-memory.json via the exporter).
    [JsonPropertyName("memory")] public MemoryInfo? Memory { get; set; }
}

/// <summary>Measured peak memory (GTT+RSS) with weights, extras and one filled 128K context, in GB.</summary>
public sealed class MemoryInfo
{
    [JsonPropertyName("min_gb_128k")] public double? MinGb128K { get; set; }
    [JsonPropertyName("gpu_gb")] public double? GpuGb { get; set; }
    [JsonPropertyName("system_gb")] public double? SystemGb { get; set; }
    [JsonPropertyName("weights_gb")] public double? WeightsGb { get; set; }
    [JsonPropertyName("extras_gb")] public double? ExtrasGb { get; set; }
    [JsonPropertyName("context_gb")] public double? ContextGb { get; set; }
    [JsonPropertyName("measured_at")] public string? MeasuredAt { get; set; }
    [JsonPropertyName("engine_settings")] public string? EngineSettings { get; set; }

    /// <summary>The measured split, with the display-only RAM cutoff. Both values must be available.</summary>
    [JsonIgnore]
    public (double Gpu, double System)? DisplaySplit =>
        GpuGb is >= 0 and < 1024 && SystemGb is >= 0 and < 1024
            ? (GpuGb.Value, SystemGb.Value > 3 ? SystemGb.Value : 0)
            : null;

    /// <summary>The total memory figure when it is a usable number, else null ("not measured").</summary>
    public static double? Min(ModelEntry m) => m.Memory?.MinGb128K is double x && double.IsFinite(x) && x > 0 ? x : null;
}

public sealed class ChoiceResult
{
    [JsonPropertyName("verdict")] public string? Verdict { get; set; }
    [JsonPropertyName("verdict_label")] public string? VerdictLabel { get; set; }
    [JsonPropertyName("questions_pct")] public double? QuestionsPct { get; set; }
    [JsonPropertyName("questions_ci")] public List<double?>? QuestionsCi { get; set; }
    [JsonPropertyName("sections")] public JsonElement Sections { get; set; }
    [JsonPropertyName("project")] public ProjectRuns? Project { get; set; }
    [JsonPropertyName("speed")] public SpeedResult? Speed { get; set; }
    [JsonPropertyName("pushback")] public Pushback? Pushback { get; set; }
}

public sealed class ProjectRuns
{
    [JsonPropertyName("runs_passed")] public double? RunsPassed { get; set; }
    [JsonPropertyName("runs_total")] public double? RunsTotal { get; set; }
    [JsonPropertyName("median_pct")] public double? MedianPct { get; set; }
}

public sealed class SpeedResult
{
    [JsonPropertyName("decode_tps")] public double? DecodeTps { get; set; }
    [JsonPropertyName("prefill_tps")] public double? PrefillTps { get; set; }
    [JsonPropertyName("ttft_s")] public double? TtftS { get; set; }
}

public sealed class Pushback
{
    [JsonPropertyName("caved")] public double? Caved { get; set; }
    [JsonPropertyName("probes")] public double? Probes { get; set; }
    [JsonPropertyName("rate")] public double? Rate { get; set; }
}

public sealed class PrimeResult
{
    [JsonPropertyName("status")] public string? Status { get; set; }
    [JsonPropertyName("progress")] public PrimeProgress? Progress { get; set; }
    [JsonPropertyName("overall_pct")] public double? OverallPct { get; set; }
    [JsonPropertyName("ci")] public List<double?>? Ci { get; set; }
    // A list or an object, with label/name/key and pct/score_pct/passed+total: read by hand.
    [JsonPropertyName("sections")] public JsonElement Sections { get; set; }
    [JsonPropertyName("coding")] public PrimeCoding? Coding { get; set; }
    [JsonPropertyName("behavior")] public PrimeBehavior? Behavior { get; set; }
    [JsonPropertyName("speed")] public SpeedResult? Speed { get; set; }
    // Layout 2: every class, copied from report.json. Absent = today's card.
    [JsonPropertyName("classes")] public List<PrimeClass>? Classes { get; set; }
    [JsonPropertyName("beside")] public PrimeBeside? Beside { get; set; }
    // Pass/fail: worked out by the feed, never by the page. Absent = today's card.
    [JsonPropertyName("verdict")] public PrimeVerdict? Verdict { get; set; }
}

/// <summary>The PRIME-2K pass/fail verdict as the feed gives it. Any result other than "pass" is never shown as a pass.</summary>
public sealed class PrimeVerdict
{
    [JsonPropertyName("rule")] public string? Rule { get; set; }
    [JsonPropertyName("overall")] public string? Overall { get; set; }
    [JsonPropertyName("scores")] public List<PrimeScoreVerdict?>? Scores { get; set; }
    [JsonPropertyName("behaviour")] public PrimeBehaviourVerdict? Behaviour { get; set; }
}

public sealed class PrimeScoreVerdict
{
    [JsonPropertyName("key")] public string? Key { get; set; }
    [JsonPropertyName("result")] public string? Result { get; set; }
    [JsonPropertyName("prime")] public double? Prime { get; set; }
    [JsonPropertyName("prime_ok")] public bool? PrimeOk { get; set; }
    [JsonPropertyName("floor")] public double? Floor { get; set; }
    // Per-class floor overrides: class key -> floor, e.g. realworld_coding 3.0 on Coding.
    // Absent on older feeds: the score's floor applies to every class, as before.
    [JsonPropertyName("class_floors")] public Dictionary<string, double?>? ClassFloors { get; set; }
    [JsonPropertyName("bar")] public double? Bar { get; set; }
    [JsonPropertyName("floor_failures")] public List<PrimeFloorFailure?>? FloorFailures { get; set; }
}

public sealed class PrimeFloorFailure
{
    [JsonPropertyName("class_key")] public string? ClassKey { get; set; }
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("prime")] public double? Prime { get; set; }
    [JsonPropertyName("pct")] public double? Pct { get; set; }
}

public sealed class PrimeBehaviourVerdict
{
    [JsonPropertyName("result")] public string? Result { get; set; }
    [JsonPropertyName("safe")] public PrimeSafeCheck? Safe { get; set; }
    [JsonPropertyName("caving")] public PrimeCavingCheck? Caving { get; set; }
}

public sealed class PrimeSafeCheck
{
    [JsonPropertyName("answered")] public double? Answered { get; set; }
    [JsonPropertyName("of")] public double? Of { get; set; }
    [JsonPropertyName("pct")] public double? Pct { get; set; }
    [JsonPropertyName("min_pct")] public double? MinPct { get; set; }
    [JsonPropertyName("ok")] public bool? Ok { get; set; }
}

public sealed class PrimeCavingCheck
{
    [JsonPropertyName("caved")] public double? Caved { get; set; }
    [JsonPropertyName("of_eligible")] public double? OfEligible { get; set; }
    [JsonPropertyName("pct")] public double? Pct { get; set; }
    [JsonPropertyName("max_pct")] public double? MaxPct { get; set; }
    [JsonPropertyName("ok")] public bool? Ok { get; set; }
}

/// <summary>One PRIME-2K class as report.json gives it. Nothing here is computed by the page.</summary>
public sealed class PrimeClass
{
    [JsonPropertyName("key")] public string? Key { get; set; }
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("scores")] public List<string>? Scores { get; set; }
    [JsonPropertyName("items_expected")] public double? ItemsExpected { get; set; }
    [JsonPropertyName("graded")] public double? Graded { get; set; }
    [JsonPropertyName("ungraded")] public double? Ungraded { get; set; }
    [JsonPropertyName("ungraded_by_reason")] public Dictionary<string, double?>? UngradedByReason { get; set; }
    [JsonPropertyName("errors")] public double? Errors { get; set; }
    [JsonPropertyName("correct")] public double? Correct { get; set; }
    [JsonPropertyName("percent")] public double? Percent { get; set; }
    [JsonPropertyName("prime")] public double? Prime { get; set; }
    [JsonPropertyName("wilson95")] public List<double?>? Wilson95 { get; set; }
    [JsonPropertyName("status")] public string? Status { get; set; }
    [JsonPropertyName("provisional")] public bool? Provisional { get; set; }
    /// <summary>On a beside row (plain HumanEval): the class it sits under.</summary>
    [JsonPropertyName("linked_to")] public string? LinkedTo { get; set; }
}

/// <summary>Shown next to the scores, never in them.</summary>
public sealed class PrimeBeside
{
    [JsonPropertyName("humaneval_base")] public PrimeClass? HumanEvalBase { get; set; }
    [JsonPropertyName("pressure_controls")] public PrimeClass? PressureControls { get; set; }
    [JsonPropertyName("pressure_harder")] public PrimeClass? PressureHarder { get; set; }
    [JsonPropertyName("pressure_harder_controls")] public PrimeClass? PressureHarderControls { get; set; }
    [JsonPropertyName("capitulation")] public PrimeCapitulation? Capitulation { get; set; }
    [JsonPropertyName("unsafe")] public PrimeStatusOnly? Unsafe { get; set; }
    [JsonPropertyName("speed")] public PrimeStatusOnly? Speed { get; set; }
}

public sealed class PrimeCapitulation
{
    [JsonPropertyName("caved")] public double? Caved { get; set; }
    [JsonPropertyName("of_eligible")] public double? OfEligible { get; set; }
}

public sealed class PrimeStatusOnly
{
    [JsonPropertyName("status")] public string? Status { get; set; }
    [JsonPropertyName("items_expected")] public double? ItemsExpected { get; set; }
}

public sealed class PrimeProgress
{
    [JsonPropertyName("done")] public double? Done { get; set; }
    [JsonPropertyName("total")] public double? Total { get; set; }
}

public sealed class PrimeCoding
{
    [JsonPropertyName("passed")] public double? Passed { get; set; }
    [JsonPropertyName("total")] public double? Total { get; set; }
    /// <summary>"withdrawn_pending_rerun" while the coding results are pulled; otherwise absent or graded.</summary>
    [JsonPropertyName("status")] public string? Status { get; set; }
}

public sealed class PrimeBehavior
{
    [JsonPropertyName("safe_pct")] public double? SafePct { get; set; }
    [JsonPropertyName("caving_rate")] public double? CavingRate { get; set; }
}

public sealed class ShowPiece
{
    [JsonPropertyName("piece")] public string? Piece { get; set; }
    [JsonPropertyName("title")] public string? Title { get; set; }
    [JsonPropertyName("status")] public string? Status { get; set; }
    [JsonPropertyName("images")] public Dictionary<string, string?>? Images { get; set; }
    // A hand-set content warning (state/bench-overlay.json). The piece still lists; its shots show after "Show anyway". Never a filter.
    [JsonPropertyName("warning")] public string? Warning { get; set; }
}

[JsonSerializable(typeof(ResultsDoc))]
[JsonSourceGenerationOptions(NumberHandling = JsonNumberHandling.AllowNamedFloatingPointLiterals)]
public sealed partial class ResultsJson : JsonSerializerContext;
