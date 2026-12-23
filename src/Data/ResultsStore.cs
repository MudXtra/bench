using System.Text.Json;
using Microsoft.AspNetCore.Components.WebAssembly.Http;

namespace ResultsPage.Data;

/// <summary>
/// Reads results.json from next to the page and keeps the last good copy.
/// Same rules as the source page: no browser cache, re-render only when the text changed,
/// and fall back to the copy saved inside the app when the file has never been readable.
/// </summary>
public sealed class ResultsStore(HttpClient http)
{
    public const string DataUrl = "results.json";
    public static readonly TimeSpan Refresh = TimeSpan.FromSeconds(60);

    private string? _raw;
    private bool _loading;

    public ResultsDoc? Data { get; private set; }
    /// <summary>True once results.json itself has been read (not the saved copy).</summary>
    public bool Live { get; private set; }
    /// <summary>True when the latest check failed.</summary>
    public bool Failed { get; private set; }
    public DateTimeOffset? CheckedAt { get; private set; }
    public DateTimeOffset? ReadAt { get; private set; }
    /// <summary>Goes up each time the data itself changed.</summary>
    public int Revision { get; private set; }

    /// <summary>Raised after every check, whether or not the data changed.</summary>
    public event Action? Checked;

    public IReadOnlyList<ModelEntry> Models => Data?.Models ?? (IReadOnlyList<ModelEntry>)[];
    public Benchmarks Bench => Data?.Benchmarks ?? Empty;
    public ChoiceBars? Bars => Bench.Choice?.Bars;
    private static readonly Benchmarks Empty = new();

    public async Task LoadAsync()
    {
        if (_loading) return;
        _loading = true;
        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Get, DataUrl);
            req.SetBrowserRequestCache(BrowserRequestCache.NoStore);
            using var res = await http.SendAsync(req);
            if (!res.IsSuccessStatusCode) throw new HttpRequestException("HTTP " + (int)res.StatusCode);
            var text = await res.Content.ReadAsStringAsync();
            var doc = Parse(text);
            var changed = text != _raw || !Live;
            Live = true;
            Failed = false;
            CheckedAt = ReadAt = DateTimeOffset.Now;
            if (changed)
            {
                _raw = text;
                Data = doc;
                Revision++;
            }
        }
        catch (Exception)
        {
            Failed = true;
            CheckedAt = DateTimeOffset.Now;
            if (Data is null)
            {
                try
                {
                    using var s = typeof(ResultsStore).Assembly.GetManifestResourceStream("snapshot.json");
                    if (s is not null)
                    {
                        using var r = new StreamReader(s);
                        Data = Parse(await r.ReadToEndAsync());
                        Live = false;
                        Revision++;
                    }
                }
                catch (Exception)
                {
                    // No usable saved copy: the page says results.json could not be read.
                }
            }
        }
        finally
        {
            _loading = false;
            Checked?.Invoke();
        }
    }

    private static ResultsDoc Parse(string text)
    {
        var doc = JsonSerializer.Deserialize(text, ResultsJson.Default.ResultsDoc);
        if (doc?.Models is null) throw new JsonException("results.json has no models list");
        doc.Models.RemoveAll(m => m is null);
        return doc;
    }
}
