using MudBlazor;

namespace ResultsPage;

/// <summary>
/// The source page's design tokens as a MudTheme. Colour roles:
/// Primary = Choice, Secondary = Select, Tertiary = PRIME, Error = missed a bar, Dark = ink (pressed controls).
/// Tokens with no palette slot (the soft fills, the third ink, the stronger line) are CSS variables in app.css.
/// </summary>
public static class AppTheme
{
    private static readonly string[] Sans =
        ["system-ui", "-apple-system", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"];

    private static readonly string[] Cond =
        ["Avenir Next Condensed", "Bahnschrift", "Roboto Condensed", "sans-serif-condensed", "Arial Narrow",
         "Liberation Sans Narrow", "Nimbus Sans Narrow", "system-ui", "sans-serif"];

    public static readonly MudTheme Theme = new()
    {
        PaletteLight = new PaletteLight
        {
            Background = "#F1F1ED",
            BackgroundGray = "#E7E7E1",
            Surface = "#FFFFFF",
            AppbarBackground = "#F1F1ED",
            AppbarText = "#1B1A21",
            TextPrimary = "#1B1A21",
            TextSecondary = "#55535F",
            TextDisabled = "#6E6C79",
            ActionDefault = "#55535F",
            Divider = "#D5D4CC",
            DividerLight = "#D5D4CC",
            LinesDefault = "#D5D4CC",
            LinesInputs = "#B9B8B0",
            TableLines = "#D5D4CC",
            Primary = "#48288C",
            PrimaryContrastText = "#FFFFFF",
            Secondary = "#6B6975",
            SecondaryContrastText = "#FFFFFF",
            Tertiary = "#C2952F",
            TertiaryContrastText = "#1B1A21",
            Error = "#A32E29",
            ErrorContrastText = "#FFFFFF",
            Dark = "#1B1A21",
            DarkContrastText = "#F1F1ED",
            Skeleton = "#E7E7E1",
            OverlayDark = "rgba(14,12,20,0.6)"
        },
        PaletteDark = new PaletteDark
        {
            Background = "#141318",
            BackgroundGray = "#2A2832",
            Surface = "#1D1B23",
            AppbarBackground = "#141318",
            AppbarText = "#EEECF3",
            TextPrimary = "#EEECF3",
            TextSecondary = "#B7B4C2",
            TextDisabled = "#9793A5",
            ActionDefault = "#B7B4C2",
            Divider = "#34313D",
            DividerLight = "#34313D",
            LinesDefault = "#34313D",
            LinesInputs = "#4A4756",
            TableLines = "#34313D",
            Primary = "#BCA9F8",
            PrimaryContrastText = "#17131F",
            Secondary = "#A19EAD",
            SecondaryContrastText = "#17131F",
            Tertiary = "#D9B25F",
            TertiaryContrastText = "#17131F",
            Error = "#F29785",
            ErrorContrastText = "#17131F",
            Dark = "#EEECF3",
            DarkContrastText = "#141318",
            Skeleton = "#2A2832",
            OverlayDark = "rgba(14,12,20,0.6)"
        },
        LayoutProperties = new LayoutProperties
        {
            DefaultBorderRadius = "8px",
            AppbarHeight = "56px"
        },
        Typography = new Typography
        {
            Default = new DefaultTypography { FontFamily = Sans, FontSize = "1rem", FontWeight = "400", LineHeight = "1.5", LetterSpacing = "normal" },
            // The chip name in the hero.
            H1 = new H1Typography { FontFamily = Cond, FontSize = "clamp(2.7rem, 11vw, 5.1rem)", FontWeight = "800", LineHeight = ".92", LetterSpacing = ".005em", TextTransform = "uppercase" },
            // Section headings and the model name in the detail dialog.
            H2 = new H2Typography { FontFamily = Cond, FontSize = "clamp(1.8rem, 4.4vw, 2.7rem)", FontWeight = "800", LineHeight = "1", LetterSpacing = ".01em", TextTransform = "uppercase" },
            // Panel and card headings.
            H3 = new H3Typography { FontFamily = Cond, FontSize = "1.45rem", FontWeight = "800", LineHeight = "1.05", LetterSpacing = ".02em", TextTransform = "uppercase" },
            // The big figure on a bar tile.
            H4 = new H4Typography { FontFamily = Cond, FontSize = "2rem", FontWeight = "800", LineHeight = "1.05", LetterSpacing = "normal", TextTransform = "none" },
            // The bar figures in the Choice 1K explainer.
            H5 = new H5Typography { FontFamily = Cond, FontSize = "1.7rem", FontWeight = "800", LineHeight = "1", LetterSpacing = "normal", TextTransform = "none" },
            // A model's name on its card, and a showcase piece's title.
            H6 = new H6Typography { FontFamily = Sans, FontSize = "1.08rem", FontWeight = "700", LineHeight = "1.25", LetterSpacing = "normal", TextTransform = "none" },
            // The code name line and the brand.
            Subtitle1 = new Subtitle1Typography { FontFamily = Cond, FontSize = "1.05rem", FontWeight = "700", LineHeight = "1.3", LetterSpacing = ".14em", TextTransform = "uppercase" },
            // Row names and stat values.
            Subtitle2 = new Subtitle2Typography { FontFamily = Sans, FontSize = ".95rem", FontWeight = "600", LineHeight = "1.3", LetterSpacing = "normal" },
            Body1 = new Body1Typography { FontFamily = Sans, FontSize = "1rem", FontWeight = "400", LineHeight = "1.5", LetterSpacing = "normal" },
            Body2 = new Body2Typography { FontFamily = Sans, FontSize = ".93rem", FontWeight = "400", LineHeight = "1.5", LetterSpacing = "normal" },
            Caption = new CaptionTypography { FontFamily = Sans, FontSize = ".85rem", FontWeight = "400", LineHeight = "1.4", LetterSpacing = "normal" },
            // Eyebrows and small labels.
            Overline = new OverlineTypography { FontFamily = Cond, FontSize = ".78rem", FontWeight = "700", LineHeight = "1.3", LetterSpacing = ".14em", TextTransform = "uppercase" },
            Button = new ButtonTypography { FontFamily = Sans, FontSize = ".9rem", FontWeight = "500", LineHeight = "1.4", LetterSpacing = "normal", TextTransform = "none" }
        }
    };
}
