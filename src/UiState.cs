using Microsoft.JSInterop;

namespace ResultsPage;

/// <summary>The reader's colour choice. The DOM and localStorage strings are <c>system</c>, <c>light</c> and <c>dark</c>.</summary>
public enum ThemeChoice { System, Light, Dark }

/// <summary>Ambient UI facts shared by the app shell and the page.</summary>
public sealed class UiState(IJSRuntime js)
{
    /// <summary>The choice in force. Kept in memory first: a browser that cannot store it still obeys it for the session.</summary>
    public ThemeChoice Choice { get; private set; } = ThemeChoice.System;

    /// <summary>True when the page is drawn dark: the choice, or for System the operating system's current setting.</summary>
    public bool Dark { get; private set; }

    /// <summary>Raised after <see cref="Choice"/> or <see cref="Dark"/> changed, so the theme provider can follow.</summary>
    public event Action? ThemeChanged;

    /// <summary>The public vocabulary, the same strings as index.html and js/page.js.</summary>
    public static string Name(ThemeChoice c) => c switch { ThemeChoice.Light => "light", ThemeChoice.Dark => "dark", _ => "system" };

    public static ThemeChoice Parse(string? s) => s switch { "light" => ThemeChoice.Light, "dark" => ThemeChoice.Dark, _ => ThemeChoice.System };

    /// <summary>Takes the choice and resolved scheme index.html already applied before the first paint. Light/System is the fallback.</summary>
    public async Task InitThemeAsync()
    {
        try
        {
            Choice = Parse(await js.InvokeAsync<string?>("resultsPage.themeChoice"));
            Dark = await js.InvokeAsync<bool>("resultsPage.themeDark");
        }
        catch (JSException)
        {
            // System/light is the default.
        }
    }

    /// <summary>The reader picked System, Light or Dark. System re-reads the operating system straight away.</summary>
    public async Task SelectThemeAsync(ThemeChoice choice)
    {
        Choice = choice;
        Dark = choice == ThemeChoice.System ? await SystemDarkAsync() : choice == ThemeChoice.Dark;
        // Storing is best effort: a failure here never reverts what the reader just chose.
        try { await js.InvokeVoidAsync("resultsPage.setTheme", Name(choice), Dark, true); }
        catch (JSException) { }
        ThemeChanged?.Invoke();
    }

    /// <summary>The operating system changed scheme. Only System follows it, and it is never saved.</summary>
    public async Task OnSystemDarkChangedAsync(bool dark)
    {
        if (Choice != ThemeChoice.System) return;  // a forced choice ignores the system, including a late notification
        Dark = dark;
        try { await js.InvokeVoidAsync("resultsPage.setTheme", Name(Choice), Dark, false); }
        catch (JSException) { }
        ThemeChanged?.Invoke();
    }

    private async Task<bool> SystemDarkAsync()
    {
        try { return await js.InvokeAsync<bool>("resultsPage.prefersDark"); }
        catch (JSException) { return false; }
    }

    // Showcase pieces under a content warning that the reader chose to show, as "key/piece". Kept for the session only.
    private readonly HashSet<string> _revealed = new(StringComparer.Ordinal);

    public bool IsRevealed(string? key, string? piece) => _revealed.Contains(key + "/" + piece);

    public void Reveal(string? key, string? piece) => _revealed.Add(key + "/" + piece);
}
