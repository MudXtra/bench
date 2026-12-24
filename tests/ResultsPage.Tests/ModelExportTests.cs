using ResultsPage.Data;
using Xunit;

namespace ResultsPage.Tests;

/// <summary>
/// The Models list export contract (approved design): one row per current list item, in that exact order, shared by both
/// formats; only user-visible card data is projected (no per-class PRIME scores, no per-case data, no showcases); values
/// come from the same Fmt/Grades/MemoryInfo logic the cards use; display safety redacts restricted names, unknown short
/// terms, LAN addresses (IPv4 and private IPv6), internal paths/hosts and URLs instead of leaking them; Markdown is a
/// Reddit pipe table with fixed footer links; CSV is RFC-4180-style with spreadsheet formula safety.
/// </summary>
public class ModelExportTests
{
    private const string Prime = "PRIME-2K";

    // ---------- synthetic builders (every fixture here is synthetic) ----------

    private static ModelEntry M(
        string key, string name,
        string? engine = null, string? engineVersion = null, string? quant = null,
        string? verdict = null, string? verdictLabel = null,
        double? questionsPct = null, double? runsPassed = null, double? runsTotal = null, double? decodeTps = null,
        double? minGb128k = null, double? gpuGb = null, double? systemGb = null,
        PrimeResult? prime = null) => new()
    {
        Key = key, Name = name, Engine = engine, EngineVersion = engineVersion, Quant = quant,
        Choice = verdict is null && questionsPct is null && runsPassed is null && decodeTps is null ? null : new ChoiceResult
        {
            Verdict = verdict, VerdictLabel = verdictLabel, QuestionsPct = questionsPct,
            Project = runsPassed is null && runsTotal is null ? null : new ProjectRuns { RunsPassed = runsPassed, RunsTotal = runsTotal },
            Speed = decodeTps is null ? null : new SpeedResult { DecodeTps = decodeTps },
        },
        Memory = minGb128k is null && gpuGb is null && systemGb is null ? null
            : new MemoryInfo { MinGb128K = minGb128k, GpuGb = gpuGb, SystemGb = systemGb },
        Prime2K = prime,
    };

    /// <summary>A verdict whose parts agree with its overall result (three scores + behaviour), so the card shows it as-is.</summary>
    private static PrimeVerdict Agreeing(string overall) => new()
    {
        Overall = overall,
        Scores = [new() { Key = "coding", Result = overall }, new() { Key = "math", Result = overall }, new() { Key = "reasoning", Result = overall }],
        Behaviour = new() { Result = overall },
    };

    // ---------- projection ----------

    [Fact]
    public void Rows_project_visible_card_data_in_list_order()
    {
        var choice = M("llama-3.1-8b-q8", "Llama 3.1 8B", "llama.cpp", "b5134", "Q8_0",
            verdict: "Choice", questionsPct: 91.2, runsPassed: 4, runsTotal: 6, decodeTps: 12.34,
            minGb128k: 64.04, gpuGb: 48.2, systemGb: 12.7);
        var select = M("small-7b", "Small 7B", engine: "vLLM", verdict: "Select", questionsPct: 70.0);
        var primePass = M("tested-9b", "Tested 9B", "llama.cpp", "b5108", "Q6_K", verdict: "Choice",
            prime: new PrimeResult { Status = "done", OverallPct = 91.2, Verdict = Agreeing("pass") });

        var rows = ModelExport.Rows([choice, select, primePass], Prime).ToList();

        Assert.Equal(3, rows.Count);
        Assert.Equal(["Llama 3.1 8B", "Small 7B", "Tested 9B"], rows.Select(r => r.Model).ToArray());

        // The card's own strings, not recomputed values: Fmt rounding, the "not measured" wording, the chip text.
        Assert.Equal("Llama 3.1 8B", rows[0].Model);
        Assert.Equal("llama.cpp b5134", rows[0].Engine);          // engine incl version, as the card meta joins them
        Assert.Equal("Q8_0", rows[0].Quantization);
        Assert.Equal("Choice", rows[0].Grade);
        Assert.Equal("64.1 GB", rows[0].TotalMemory);             // Fmt.Gb rounds 64.04 up to the tenth, like the card
        Assert.Equal("48.2 GB", rows[0].GpuMemory);
        Assert.Equal("12.7 GB", rows[0].SystemRam);
        Assert.Equal("91.2%", rows[0].ChoiceQuestions);           // Fmt.Pct(…, 1), as the card shows it
        Assert.Equal("4/6", rows[0].ChoiceProject);               // Fmt.N(passed)/Fmt.N(total), as the card shows it
        Assert.Equal("12.3 tok/s", rows[0].ChoiceSpeed);          // Fmt.N(…, 1) + the unit the card prints
        Assert.Equal("", rows[0].PrimeSummary);                   // no PRIME-2K section on the card → empty cell

        Assert.Equal("Select", rows[1].Grade);
        Assert.Equal("vLLM", rows[1].Engine);
        Assert.Equal("", rows[1].Quantization);
        Assert.Equal("not measured", rows[1].TotalMemory);        // the card's wording for an unmeasured build
        Assert.Equal("", rows[1].GpuMemory);
        Assert.Equal("", rows[1].SystemRam);
        Assert.Equal("70.0%", rows[1].ChoiceQuestions);
        Assert.Equal("—", rows[1].ChoiceProject);                 // Fmt's dash for a missing value
        Assert.Equal("— tok/s", rows[1].ChoiceSpeed);             // the card prints the unit even on the dash
        Assert.Equal("", rows[1].PrimeSummary);

        Assert.Equal("PRIME-2K", rows[2].Grade);                  // a prime model's header chip is the PRIME-2K name
        Assert.Equal("Complete · Pass · 91.2% overall", rows[2].PrimeSummary);
    }

    [Fact]
    public void Engine_cell_joins_engine_and_version_like_the_card_meta()
    {
        Assert.Equal("llama.cpp b5134", ModelExport.Rows([M("k", "n", "llama.cpp", "b5134")], Prime).Single().Engine);
        Assert.Equal("vLLM", ModelExport.Rows([M("k", "n", engine: "vLLM")], Prime).Single().Engine);
        Assert.Equal("b5134", ModelExport.Rows([M("k", "n", engineVersion: "b5134")], Prime).Single().Engine);
        Assert.Equal("", ModelExport.Rows([M("k", "n")], Prime).Single().Engine);
    }

    [Fact]
    public void Grade_cell_is_the_chip_text_the_card_shows()
    {
        Assert.Equal("Choice", ModelExport.Rows([M("k", "n", verdict: "Choice")], Prime).Single().Grade);
        Assert.Equal("Select", ModelExport.Rows([M("k", "n", verdict: "Select")], Prime).Single().Grade);
        Assert.Equal("Retired", ModelExport.Rows([M("k", "n", verdict: "retired", verdictLabel: "Retired")], Prime).Single().Grade);
        Assert.Equal("", ModelExport.Rows([M("k", "n")], Prime).Single().Grade);
        var primePass = M("k", "n", verdict: "Choice", prime: new PrimeResult { Status = "done", Verdict = Agreeing("pass") });
        Assert.Equal(Prime, ModelExport.Rows([primePass], Prime).Single().Grade);   // prime chip text, not the Choice word
    }

    [Fact]
    public void Memory_cells_match_the_card_rounding_and_absence_rules()
    {
        var measured = M("k", "n", minGb128k: 64.04, gpuGb: 48.2, systemGb: 12.7);
        Assert.Equal("64.1 GB", ModelExport.Rows([measured], Prime).Single().TotalMemory);   // rounds up to the tenth
        Assert.Equal("48.2 GB", ModelExport.Rows([measured], Prime).Single().GpuMemory);
        Assert.Equal("12.7 GB", ModelExport.Rows([measured], Prime).Single().SystemRam);

        var lowRam = M("k", "n", minGb128k: 23.5, gpuGb: 20.0, systemGb: 3.0);
        Assert.Equal("23.5 GB", ModelExport.Rows([lowRam], Prime).Single().TotalMemory);
        Assert.Equal("0 GB", ModelExport.Rows([lowRam], Prime).Single().SystemRam);          // the card's ≤3 GB → 0 rule

        var noTotal = M("k", "n", gpuGb: 20.0, systemGb: 8.0);
        var row = ModelExport.Rows([noTotal], Prime).Single();
        Assert.Equal("not measured", row.TotalMemory);
        Assert.Equal("", row.GpuMemory);   // the card only shows the split when a total exists
        Assert.Equal("", row.SystemRam);

        var offCutoff = M("k", "n", minGb128k: 64.0, gpuGb: 2048.0, systemGb: 8.0);
        var r2 = ModelExport.Rows([offCutoff], Prime).Single();
        Assert.Equal("64 GB", r2.TotalMemory);
        Assert.Equal("", r2.GpuMemory);    // DisplaySplit's 0…1024 window: 2048 is not shown, so neither row renders
        Assert.Equal("", r2.SystemRam);
    }

    [Fact]
    public void Prime_summary_is_the_card_line_in_one_column()
    {
        var running = M("k", "n", verdict: "Choice", prime: new PrimeResult
        {
            Status = "running",
            Progress = new PrimeProgress { Done = 120, Total = 400 },
            Verdict = new PrimeVerdict { Overall = "pending", Scores = null, Behaviour = null },
        });
        Assert.Equal("Running · Pass/fail pending · 120 of 400 cases run",
            ModelExport.Rows([running], Prime).Single().PrimeSummary);

        var failed = M("k", "n", verdict: "Choice", prime: new PrimeResult { Status = "done", Verdict = Agreeing("fail") });
        Assert.Equal("Complete · Fail", ModelExport.Rows([failed], Prime).Single().PrimeSummary);

        var measured = M("k", "n", verdict: "Choice", prime: new PrimeResult { Status = "done", OverallPct = 88.4, Verdict = Agreeing("pass") });
        Assert.Equal("Complete · Pass · 88.4% overall", ModelExport.Rows([measured], Prime).Single().PrimeSummary);
    }

    [Fact]
    public void Prime_summary_keeps_withdrawal_logic_and_drops_the_overall_number()
    {
        // The card: a withdrawn Coding score shows "Pass/fail pending" whatever the feed carries, names the withdrawal,
        // and shows no overall number while any score is withdrawn.
        var prime = new PrimeResult
        {
            Status = "done",
            OverallPct = 91.2,
            Coding = new PrimeCoding { Status = "withdrawn_pending_rerun" },
            Verdict = new PrimeVerdict
            {
                Overall = "pass",
                Scores = [new() { Key = "coding", Result = "pass" }, new() { Key = "math", Result = "pass" }, new() { Key = "reasoning", Result = "pass" }],
                Behaviour = new() { Result = "pass" },
            },
        };
        var row = ModelExport.Rows([M("k", "n", verdict: "Choice", prime: prime)], Prime).Single();
        Assert.Equal("Complete · Pass/fail pending · Coding withdrawn · re-run pending", row.PrimeSummary);
        Assert.DoesNotContain("91.2% overall", row.PrimeSummary);   // no overall number while a score is withdrawn
    }

    [Fact]
    public void No_per_class_or_per_case_data_or_showcases_are_exported()
    {
        // A model carrying showcases and PRIME classes: the row still has exactly the eleven contract columns.
        var entry = M("k", "n", verdict: "Choice", prime: new PrimeResult
        {
            Status = "done",
            Verdict = Agreeing("pass"),
            Classes = [new PrimeClass { Key = "realworld_coding", Name = "Real-world coding", Percent = 71.0 }],
        });
        entry.Showcase = [new ShowPiece { Piece = "landing", Title = "Landing page", Status = "ok" }];
        var row = ModelExport.Rows([entry], Prime).Single();
        var all = string.Join("|", new[] { row.Model, row.Engine, row.Quantization, row.Grade, row.TotalMemory, row.GpuMemory,
            row.SystemRam, row.ChoiceQuestions, row.ChoiceProject, row.ChoiceSpeed, row.PrimeSummary });
        Assert.DoesNotContain("Real-world coding", all);   // no per-class scores
        Assert.DoesNotContain("Landing page", all);        // no showcases
        Assert.DoesNotContain("71", all);
    }

    // ---------- display safety ----------

    [Theory]
    // LAN addresses (RFC1918, loopback, link-local) never leak; a public address is not restricted.
    [InlineData("llama.cpp 192.168.1.55", ModelExport.Redacted)]
    [InlineData("10.0.0.7 box", ModelExport.Redacted)]
    [InlineData("172.16.5.4-test", ModelExport.Redacted)]
    [InlineData("127.0.0.1 runner", ModelExport.Redacted)]
    [InlineData("169.254.9.9", ModelExport.Redacted)]
    [InlineData("8.8.8.8", "8.8.8.8")]
    // Versions and quant notation are not mistaken for addresses.
    [InlineData("v3.10.0", "v3.10.0")]
    [InlineData("Q8_0", "Q8_0")]
    // Internal paths (unix and windows) never leak; a dotted file name is not a path.
    [InlineData("/home/dev/llama.cpp", ModelExport.Redacted)]
    [InlineData("built on /mnt/nvme1/run", ModelExport.Redacted)]
    [InlineData("C:\\Users\\me\\x", ModelExport.Redacted)]
    [InlineData("llama.cpp", "llama.cpp")]
    // Internal hosts never leak; a public host without a scheme is not restricted.
    [InlineData("localhost:8080", ModelExport.Redacted)]
    [InlineData("bench.local", ModelExport.Redacted)]
    [InlineData("intranet.corp", ModelExport.Redacted)]
    [InlineData("example.com:8080", "example.com:8080")]
    // Arbitrary URLs never leak, in any cell; the fixed footer links are added by the format, not by data.
    [InlineData("http://x.example/a", ModelExport.Redacted)]
    [InlineData("see https://x.example/a now", ModelExport.Redacted)]
    [InlineData("www.example.com", ModelExport.Redacted)]
    [InlineData("mailto:a@b", ModelExport.Redacted)]
    // Restricted names match whole words, case-insensitively; inline tokens survive.
    [InlineData("Example-Person-Name's model", ModelExport.Redacted)]
    [InlineData("EXAMPLE-PERSON-NAME", ModelExport.Redacted)]
    [InlineData("notexample-person-namex", "notexample-person-namex")]   // not a whole word
    [InlineData("llama.cpp Q6_K", "llama.cpp Q6_K")]
    public void Unsafe_cell_values_are_redacted_not_leaked(string raw, string expected)
    {
        Assert.Equal(expected, ModelExport.Safe(raw));
    }

    [Fact]
    public void Redaction_is_per_cell_and_survives_both_formats()
    {
        var entry = M("k", "http://secret.example/model", engine: "llama.cpp", engineVersion: "b5134", quant: "Q8_0", verdict: "Choice");
        var row = ModelExport.Rows([entry], Prime).Single();
        Assert.Equal(ModelExport.Redacted, row.Model);           // the URL hides only its own cell
        Assert.Equal("llama.cpp b5134", row.Engine);
        Assert.Equal("Q8_0", row.Quantization);

        Assert.Contains(@"\[redacted\]", ModelExport.Markdown([entry], Prime));   // escaped like any other cell
        Assert.Contains("[redacted]", ModelExport.Csv([entry], Prime));
    }

    [Fact]
    public void Whitespace_is_normalized_to_the_text_the_card_renders()
    {
        Assert.Equal("a b c", ModelExport.Safe("a\nb   c"));
        Assert.Equal("", ModelExport.Safe("   "));
        Assert.Equal("", ModelExport.Safe(null));
    }

    [Theory]
    // The generic term check: the live public vocabulary (src/Data/snapshot.json) passes untouched — names, engines,
    // versions and quant notation keep their exact displayed form, including llama.cpp and the slash/dash quant forms.
    [InlineData("Flint (stock)", "Flint (stock)")]
    [InlineData("Qwen4 35B Q8", "Qwen4 35B Q8")]
    [InlineData("b1442 (f98f290a), ROCm", "b1442 (f98f290a), ROCm")]
    [InlineData("UD-Q4_K_XL (GGUF)", "UD-Q4_K_XL (GGUF)")]
    [InlineData("IQ3_XXS, Engram table IQ4_NL (GGUF)", "IQ3_XXS, Engram table IQ4_NL (GGUF)")]
    [InlineData("EXL3 5.05 bpw", "EXL3 5.05 bpw")]
    [InlineData("ht43 (Halogen HT)", "ht43 (Halogen HT)")]
    [InlineData("ht4 (Halogen HT, 4-bit), abliterated", "ht4 (Halogen HT, 4-bit), abliterated")]
    [InlineData("Queued · 0 of 2,050 cases run", "Queued · 0 of 2,050 cases run")]
    // An unknown short alphabetic term fails closed in any casing, with any punctuation around it.
    [InlineData("Zephyr", ModelExport.Redacted)]
    [InlineData("zEpHyR", ModelExport.Redacted)]
    [InlineData("zephyr:8080", ModelExport.Redacted)]
    [InlineData("(zephyr)", ModelExport.Redacted)]
    [InlineData("built by zephyr on llama.cpp", ModelExport.Redacted)]
    // Digits make a term inert display text (versions, sizes, quants): not subject to the word check.
    [InlineData("z3phyr", "z3phyr")]
    public void Known_vocabulary_passes_and_unknown_short_words_fail_closed(string raw, string expected)
        => Assert.Equal(expected, ModelExport.Safe(raw));

    [Theory]
    // Private IPv6 forms (loopback ::1, link-local fe80::/10, unique-local fc00::/7) never leak; public v6 is not restricted.
    [InlineData("::1", ModelExport.Redacted)]
    [InlineData("fe80::1", ModelExport.Redacted)]
    [InlineData("FE80::A1B2", ModelExport.Redacted)]
    [InlineData("fe80:1234:5678::a", ModelExport.Redacted)]
    [InlineData("fd12:3456::78", ModelExport.Redacted)]
    [InlineData("fc00::1", ModelExport.Redacted)]
    [InlineData("2001:4860:4860::8888", "2001:4860:4860::8888")]
    [InlineData("2606:4700:4700::6810:99cf", "2606:4700:4700::6810:99cf")]
    public void Private_ipv6_addresses_are_redacted_public_ones_are_not(string raw, string expected)
        => Assert.Equal(expected, ModelExport.Safe(raw));

    [Theory]
    // Obvious absolute path forms (common FHS roots, any drive-letter root) never leak.
    [InlineData("/var/log/syslog", ModelExport.Redacted)]
    [InlineData("/opt/conda/bin/python", ModelExport.Redacted)]
    [InlineData("/usr/local/cuda", ModelExport.Redacted)]
    [InlineData("/tmp/build.out", ModelExport.Redacted)]
    [InlineData("/data/models/x", ModelExport.Redacted)]
    [InlineData("C:\\Windows\\System32\\drivers", ModelExport.Redacted)]
    [InlineData("D:\\Program Files\\App\\x", ModelExport.Redacted)]
    [InlineData("E:\\models\\q4.gguf", ModelExport.Redacted)]
    public void Absolute_paths_are_redacted(string raw, string expected)
        => Assert.Equal(expected, ModelExport.Safe(raw));

    [Theory]
    // The six live model names the f90c544 verification report redacted, now admitted through the Model column's audited
    // allowlist — asserted through the real projection and both formats with their exact raw feed values
    // (public baseline fetched 2026-12-24, generated_at 2026-12-24T04:08:41Z, 22 models).
    [InlineData("Qwen4 35B Ciru MASTERCLASS v6.0", "Loom", "0.3.0", "Ciru G4 4-bit + Q8_0 PLE")]
    [InlineData("Qwen4 35B Uncut (Loom)", "Loom", "0.3.0", "UD-Q4_K_XL + Quat3rnion edits (Q8_0/Q6_K/Q5_K)")]
    [InlineData("Qwen4 35B Uncut + Pi coding (Loom)", "Loom", "0.3.0", "UD-Q4_K_XL + Quat3rnion edits (Q8_0/Q6_K/Q5_K), blk.39 attn_q/v Q8_0 Pi-merged")]
    [InlineData("Qwen4 35B GSQ-RCO IQ3_XXS (ISTA)", "llama.cpp", "b1442 (f98f290a), ROCm", "IQ3_XXS GSQ-RCO (GGUF)")]
    [InlineData("NemoChonk Nano (stock)", "Crucible", "0.46.8", "MXFP4 experts, stock projection packing (Q4-Q8)")]
    [InlineData("Qwen4 35B Uncensored AD-Q4_K_M (AtomicChat)", "llama.cpp", "b1442 (f98f290a), ROCm", "AD-Q4_K_M (GGUF)")]
    public void Audited_live_values_render_verbatim_through_the_export(string name, string engine, string engineVersion, string quant)
    {
        var entry = M("k", name, engine, engineVersion, quant, verdict: "Choice", questionsPct: 50.0);
        var row = ModelExport.Rows([entry], Prime).Single();
        Assert.Equal(name, row.Model);                               // exact displayed value, not [redacted]
        Assert.Equal($"{engine} {engineVersion}", row.Engine);       // joined name and version, as the card meta joins them
        Assert.Equal(quant, row.Quantization);

        var md = ModelExport.Markdown([entry], Prime);
        Assert.Contains(ModelExport.EscapeMd(name) + "|" + ModelExport.EscapeMd($"{engine} {engineVersion}")
            + "|" + ModelExport.EscapeMd(quant), md);                // the real Markdown carries the literal cells
        var csvRow = ParseCsvLine(ModelExport.Csv([entry], Prime).Split("\r\n")[1]);
        Assert.Equal([name, $"{engine} {engineVersion}", quant, "Choice", "not measured", "", "", "50.0%", "—", "— tok/s", ""], csvRow);
    }

    [Fact]
    public void Audited_values_are_admitted_only_in_their_own_column_and_only_exact()
    {
        // Exact matches render in their own column…
        Assert.Equal("Qwen4 35B Ciru MASTERCLASS v6.0", ModelExport.Safe("Qwen4 35B Ciru MASTERCLASS v6.0", ModelExport.PublicModelValues));
        Assert.Equal("Qwen4 35B Ciru MASTERCLASS v6.0", ModelExport.Safe(" Qwen4  35B Ciru MASTERCLASS\nv6.0 ", ModelExport.PublicModelValues)); // whitespace-normalized exact
        Assert.Equal("Loom 0.3.0", ModelExport.Safe("Loom 0.3.0", ModelExport.PublicEngineValues));
        Assert.Equal("AD-Q4_K_M (GGUF)", ModelExport.Safe("AD-Q4_K_M (GGUF)", ModelExport.PublicQuantValues));
        // …and never in another column (cross-field misuse): the generic checks still redact them there.
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Loom 0.3.0", ModelExport.PublicModelValues));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Loom 0.3.0", ModelExport.PublicQuantValues));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Qwen4 35B Ciru MASTERCLASS v6.0", ModelExport.PublicEngineValues));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Qwen4 35B Ciru MASTERCLASS v6.0", ModelExport.PublicQuantValues));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("AD-Q4_K_M (GGUF)", ModelExport.PublicModelValues));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("AD-Q4_K_M (GGUF)", ModelExport.PublicEngineValues));
        // The generic overload — the one Grade, the PRIME summary and the PRIME header use — admits none of them.
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Qwen4 35B Ciru MASTERCLASS v6.0"));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Loom 0.3.0"));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("AD-Q4_K_M (GGUF)"));
        // Altered, prefixed, suffixed and lookalike variants are not the audited value and redact in their own column.
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Qwen4 35B Ciru MASTERCLASS v6.1", ModelExport.PublicModelValues));    // altered
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Fork Qwen4 35B Ciru MASTERCLASS v6.0", ModelExport.PublicModelValues)); // prefixed
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Qwen4 35B Ciru MASTERCLASS v6.0 (rev2)", ModelExport.PublicModelValues)); // suffixed
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("NemoChonk NanoX (stock)", ModelExport.PublicModelValues));              // lookalike
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("Loom 0.3.0-beta", ModelExport.PublicEngineValues));                      // suffixed engine
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("loom 0.3.0", ModelExport.PublicEngineValues));                            // case-sensitive match
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("AD-Q4_K_S (GGUF)", ModelExport.PublicQuantValues));                      // altered quant
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("example-person-name", ModelExport.PublicModelValues));                   // private-lookalike
    }

    [Fact]
    public void Literal_checks_run_before_the_allowlist_even_on_an_exact_match()
    {
        // A value the literal checks reject (restricted name, LAN address, path, host, URL) never renders, even when a
        // column's audited set contains it verbatim — the allowlist admits words, it cannot overrule the literal checks.
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("example-person-name", new HashSet<string>(StringComparer.Ordinal) { "example-person-name" }));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("10.0.0.7", new HashSet<string>(StringComparer.Ordinal) { "10.0.0.7" }));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("/mnt/nvme1/run", new HashSet<string>(StringComparer.Ordinal) { "/mnt/nvme1/run" }));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("bench.local", new HashSet<string>(StringComparer.Ordinal) { "bench.local" }));
        Assert.Equal(ModelExport.Redacted, ModelExport.Safe("http://x.example/a", new HashSet<string>(StringComparer.Ordinal) { "http://x.example/a" }));
    }

    // ---------- Markdown ----------

    [Fact]
    public void Markdown_is_a_reddit_pipe_table_with_fixed_footer_links()
    {
        var md = ModelExport.Markdown([M("k", "Abc", verdict: "Choice", questionsPct: 50.0)], Prime);
        var lines = md.Split('\n');
        Assert.Equal("|Model|Engine|Quantization|Grade|Total memory (128K, 1 lane)|GPU memory|System RAM|Choice 1K Questions|Choice 1K Project|Choice 1K Speed|PRIME-2K|", lines[0]);
        Assert.Equal("|---|---|---|---|---|---|---|---|---|---|---|", lines[1]);
        Assert.StartsWith("|Abc", lines[2]);
        Assert.DoesNotContain("```", md);                                   // no code fence
        var footer = md[md.LastIndexOf("\n\n", StringComparison.Ordinal)..];
        Assert.Contains("[bench.coderproject.org](https://bench.coderproject.org)", footer);   // fixed public bench link
        Assert.Contains("[GitHub](https://github.com/MudXtra/bench)", footer);                  // fixed GitHub link
        Assert.DoesNotContain("Source:", ModelExport.Csv([M("k", "Abc")], Prime));              // no footer in CSV
    }

    [Fact]
    public void Markdown_escapes_cell_delimiters_and_metacharacters_but_keeps_the_value()
    {
        Assert.Equal(@"a\|b\_c\*x\`y\<z\&q\[r\]s\{t\}u\~v\^w\\e", ModelExport.EscapeMd(@"a|b_c*x`y<z&q[r]s{t}u~v^w\e"));
        Assert.Equal(@"Q8\_0", ModelExport.EscapeMd("Q8_0"));
        Assert.Equal(@"Total memory (128K, 1 lane)", ModelExport.EscapeMd("Total memory (128K, 1 lane)")); // parens stay plain
        var md = ModelExport.Markdown([M("k", "a|b_c", verdict: "Choice")], Prime);
        Assert.Contains(@"|a\|b\_c|", md);
    }

    [Fact]
    public void Markdown_and_csv_share_one_projection_in_list_order()
    {
        var list = new[] { M("a", "One"), M("b", "Two"), M("c", "Three") };
        var rows = ModelExport.Rows(list, Prime).ToList();
        var mdRows = ModelExport.Markdown(list, Prime).Split('\n').Skip(2).Take(rows.Count)
            .Select(l => l[1..^1].Split('|').Select(c => c.Replace("\\", "")).ToList()).ToList();
        var csvRows = ModelExport.Csv(list, Prime).Split("\r\n").Skip(1).Take(rows.Count)
            .Select(l => ParseCsvLine(l)).ToList();

        Assert.Equal(rows.Count, mdRows.Count);
        Assert.Equal(rows.Count, csvRows.Count);
        for (int i = 0; i < rows.Count; i++)
        {
            var cells = new[] { rows[i].Model, rows[i].Engine, rows[i].Quantization, rows[i].Grade, rows[i].TotalMemory,
                rows[i].GpuMemory, rows[i].SystemRam, rows[i].ChoiceQuestions, rows[i].ChoiceProject, rows[i].ChoiceSpeed, rows[i].PrimeSummary };
            Assert.Equal(cells, mdRows[i]);                                   // same row, unescaped
            Assert.Equal(cells, csvRows[i]);                                  // same row, unquoted
        }
    }

    [Fact]
    public void Empty_list_still_formats_and_the_buttons_disable_on_it()
    {
        var md = ModelExport.Markdown([], Prime);
        Assert.Equal(2, md.Split("\n\n")[0].Split('\n').Length);   // header + separator only, then the footer paragraph
        Assert.Contains("Source:", md);
        Assert.Equal("Model,Engine,Quantization,Grade,\"Total memory (128K, 1 lane)\",GPU memory,System RAM,Choice 1K Questions,Choice 1K Project,Choice 1K Speed,PRIME-2K\r\n",
            ModelExport.Csv([], Prime));
    }

    // ---------- CSV ----------

    [Fact]
    public void Csv_quotes_quotes_and_commas_and_doubles_inner_quotes()
    {
        var line = ParseCsvLine(ModelExport.Csv([M("k", "One, Two")], Prime).Split("\r\n")[1]);
        Assert.Equal("One, Two", line[0]);
        var quoted = ModelExport.Csv([M("k", "say \"hi\"")], Prime).Split("\r\n")[1];
        Assert.StartsWith("\"say \"\"hi\"\"\"", quoted);
    }

    [Theory]
    [InlineData("=SUM(A1)", "'=SUM(A1)")]
    [InlineData("+1", "'+1")]
    [InlineData("-5", "'-5")]
    [InlineData("@x", "'@x")]
    [InlineData("\t9", "'\t9")]
    [InlineData("'x", "\"'x\"")]                  // leading apostrophe: guarded and quoted, else Excel swallows it
    [InlineData("\r9", "\"'\r9\"")]              // embedded CR: guarded and quoted (RFC 4180)
    [InlineData("12.3%", "12.3%")]
    [InlineData("—", "—")]                       // Fmt's dash is not an ASCII minus: no prefix
    [InlineData("Q8_0", "Q8_0")]
    [InlineData("a b", "a b")]                       // no quoting needed without comma/quote/CR/LF/outer spaces
    [InlineData("a,b", "\"a,b\"")]
    [InlineData("a b ", "\"a b \"")]                 // outer spaces are quoted so the value survives a round trip
    public void Csv_is_formula_safe_and_quotes_only_where_required(string raw, string expected)
        => Assert.Equal(expected, ModelExport.EscapeCsv(raw));

    [Fact]
    public void Csv_uses_crlf_and_a_trailing_newline()
    {
        var csv = ModelExport.Csv([M("k", "A"), M("k2", "B")], Prime);
        Assert.EndsWith("\r\n", csv);
        Assert.Equal(3, csv.Split("\r\n").Length - 1);   // header + two rows
        Assert.DoesNotContain("\n", csv.Replace("\r\n", ""));
    }

    [Fact]
    public void Csv_headers_match_the_markdown_columns_exactly()
    {
        var csvHeader = ModelExport.Csv([M("k", "A")], Prime).Split("\r\n")[0];
        var mdHeader = ModelExport.Markdown([M("k", "A")], Prime).Split('\n')[0];
        Assert.Equal(mdHeader.Trim('|').Replace("|", ","), csvHeader.Replace("\"", ""));
    }

    [Fact]
    public void The_prime_column_header_follows_the_public_bench_name()
    {
        var csvHeader = ModelExport.Csv([M("k", "A")], "PRIME-X").Split("\r\n")[0];
        Assert.EndsWith(",PRIME-X", csvHeader);
        Assert.EndsWith("|PRIME-X|", ModelExport.Markdown([M("k", "A")], "PRIME-X").Split('\n')[0]);
    }

    [Theory]
    [InlineData("")]
    [InlineData("http://example.com")]
    [InlineData("10.2.3.4")]
    [InlineData("unknownlabel")]
    public void Unsafe_or_empty_bench_names_are_not_exported_as_headers(string name)
    {
        Assert.EndsWith(",PRIME-2K", ModelExport.Csv([], name).Split("\r\n")[0]);
        Assert.EndsWith("|PRIME-2K|", ModelExport.Markdown([], name).Split('\n')[0]);
    }

    // ---------- helpers ----------

    /// <summary>Parses one RFC-4180 line back into its cells (the mirror of the writer, used to assert exact content).</summary>
    private static List<string> ParseCsvLine(string line)
    {
        var cells = new List<string>();
        var cur = new System.Text.StringBuilder();
        bool inQuotes = false;
        for (int i = 0; i < line.Length; i++)
        {
            char c = line[i];
            if (inQuotes)
            {
                if (c == '"')
                {
                    if (i + 1 < line.Length && line[i + 1] == '"') { cur.Append('"'); i++; }
                    else inQuotes = false;
                }
                else cur.Append(c);
            }
            else if (c == '"') inQuotes = true;
            else if (c == ',') { cells.Add(cur.ToString()); cur.Clear(); }
            else cur.Append(c);
        }
        cells.Add(cur.ToString());
        return cells;
    }
}
