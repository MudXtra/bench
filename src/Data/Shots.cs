namespace ResultsPage.Data;

/// <summary>One full-size screenshot the viewer can show.</summary>
public sealed record Shot(string Src, string Thumb, string Kind, string Label, string Tag);

public static class Shots
{
    /// <summary>The screenshots of one showcase piece, desktop first, in the order the viewer steps through them.</summary>
    public static List<Shot> Of(ShowPiece p)
    {
        var list = new List<Shot>();
        if (p.Status != "ok" || p.Images is null) return list;
        var title = string.IsNullOrEmpty(p.Title) ? Fmt.Human(p.Piece) : p.Title;
        foreach (var (kind, tag) in new[] { ("desktop", "Desktop"), ("phone", "Phone") })
        {
            var full = Get(p, kind);
            var thumb = Get(p, kind + "-thumb") ?? full;
            if (thumb is null) continue;
            list.Add(new Shot(full ?? thumb, thumb, kind, title + ", " + tag.ToLowerInvariant(), tag));
        }
        return list;
    }

    /// <summary>Every screenshot of a model, across its pieces. A piece under a content warning counts only once it is revealed.</summary>
    public static List<Shot> Of(ModelEntry m, Func<ShowPiece, bool>? revealed = null) =>
        (m.Showcase ?? []).Where(p => !Warned(p) || (revealed?.Invoke(p) ?? false)).SelectMany(Of).ToList();

    /// <summary>True when the piece carries a content warning.</summary>
    public static bool Warned(ShowPiece p) => !string.IsNullOrWhiteSpace(p.Warning);

    public static string? Get(ShowPiece p, string key) =>
        p.Images is not null && p.Images.TryGetValue(key, out var s) && !string.IsNullOrEmpty(s) ? s : null;
}
