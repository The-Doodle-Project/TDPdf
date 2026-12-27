using TDPdf.Services;

/// <summary>
/// A drawing a mark only partly covers, with "Include partly covered objects" off.
/// </summary>
/// <remarks>
/// Text left that way is caught by the check for surviving text and images by their own report, but a
/// path or a shading was left in the file, under the mark, and the redaction reported success. The
/// switch keeps the object, so the only way to clear the marked part is a picture of the page.
/// </remarks>
internal static class RedactPartial
{
    private const string Font = "/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>";
    private const string Box = "/MediaBox [0 0 600 800]";
    private const string Bar = "1 0 0 rg 100 300 300 40 re f";   // 100 to 400 across, 300 to 340 up

    public static void Run(Action<string, bool, string> Check, string tmp)
    {
        Console.WriteLine("\nRedaction of a partly covered drawing with partly covered objects excluded");
        Drawings(Check, tmp);
        Reasons(Check, tmp);
        Controls(Check, tmp);
    }

    private static Dictionary<int, IReadOnlyList<PdfiumInterop.PdfRect>> Mark(double l, double b, double r, double t) =>
        new() { [0] = new[] { new PdfiumInterop.PdfRect(l, b, r, t) } };

    private static PdfRedaction.Result Apply(string src, string dest,
        IReadOnlyDictionary<int, IReadOnlyList<PdfiumInterop.PdfRect>> rects, bool partial, params int[] raster)
    {
        if (File.Exists(dest)) File.Delete(dest);
        return PdfRedaction.Apply(src, dest, new PdfRedaction.Request
        {
            RectsByPage = rects, RemovePartialOverlaps = partial, RasterizePages = raster,
        });
    }

    /// <summary>The colour at a point of the first page given in PDF points, y up.</summary>
    private static string At(string path, double x, double y)
    {
        var (px, w, h) = Geometry.RenderFirstPage(path, 1);
        int i = ((h - 1 - (int)y) * w + (int)x) * 4;
        int b = px[i], g = px[i + 1], r = px[i + 2];
        return r > 240 && g > 240 && b > 240 ? "white" : r < 60 && g < 60 && b < 60 ? "black"
             : r > 150 && g < 100 && b < 100 ? "red" : $"rgb {r},{g},{b}";
    }

    private static string Page(string tmp, string name, string resources, string content, RawPdf? pdf = null)
    {
        string path = Path.Combine(tmp, name);
        pdf ??= new RawPdf();
        int c = pdf.Stream("", content);
        pdf.Save(path, $"{Box} /Resources << {resources} >> /Contents {c} 0 R");
        return path;
    }

    private static void Drawings(Action<string, bool, string> Check, string tmp)
    {
        const string shade = "/Shading << /Sh1 << /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 600 0] " +
                             "/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [1 0 0] /N 1 >> /Extend [true true] >> >>";
        var inForm = new RawPdf();
        int form = inForm.Form("0 0 600 800", "", Bar);
        var fixtures = new[]
        {
            ("path", Page(tmp, "partial-path.pdf", "", Bar)),
            ("shading", Page(tmp, "partial-shading.pdf", shade, "q 100 300 300 40 re W n /Sh1 sh Q")),
            ("path in a form", Page(tmp, "partial-form.pdf", $"/XObject << /Fm {form} 0 R >>", "/Fm Do", inForm)),
        };
        var mark = Mark(300, 290, 500, 350);   // the right end of the bar, and some paper beside it

        foreach (var (name, src) in fixtures)
        {
            string dest = Path.Combine(tmp, "partial-out.pdf");
            Check($"partial {name}: the fixture draws it", At(src, 150, 320) == "red" && At(src, 350, 320) == "red", At(src, 350, 320));
            var res = Apply(src, dest, mark, partial: false);
            Check($"partial {name}: success is not reported and nothing is written", !res.Ok && !File.Exists(dest),
                  res.Ok ? "reported success" : res.Error ?? "");
            Check($"partial {name}: the page is offered for rasterising", res.PagesNeedingRaster.SequenceEqual(new[] { 0 }),
                  string.Join(",", res.PagesNeedingRaster));
            Check($"partial {name}: the reason given is a partly covered drawing",
                  res.ReasonFor(0) == PdfRedaction.RasterReason.PartlyCoveredDrawing
                  && res.Error == "the mark covers only part of a drawing on page 1, which is kept whole",
                  res.Error ?? "");
            res = Apply(src, dest, mark, partial: false, 0);
            Check($"partial {name}: rasterising succeeds", res.Ok, res.Error ?? "");
            if (!res.Ok) continue;
            Check($"partial {name}: the marked area is black", At(dest, 350, 320) == "black" && At(dest, 450, 320) == "black", At(dest, 350, 320));
            Check($"partial {name}: the rest of the drawing is still there", At(dest, 150, 320) == "red", At(dest, 150, 320));
        }
    }

    /// <summary>A scan on one page and a straddled path on the next: each page gets its own reason.</summary>
    private static void Reasons(Action<string, bool, string> Check, string tmp)
    {
        string src = Path.Combine(tmp, "partial-reasons.pdf"), dest = Path.Combine(tmp, "partial-reasons-out.pdf");
        var pdf = new RawPdf();
        int img = pdf.Image(20, 28, 0, 200, 0);
        int c1 = pdf.Stream("", "q 400 0 0 600 50 50 cm /Im Do Q " + Bar), c2 = pdf.Stream("", Bar);
        pdf.Save(src, $"{Box} /Resources << /XObject << /Im {img} 0 R >> >> /Contents {c1} 0 R",
                      $"{Box} /Resources << >> /Contents {c2} 0 R");
        var rects = new Dictionary<int, IReadOnlyList<PdfiumInterop.PdfRect>>
        {
            [0] = Mark(300, 290, 500, 350)[0], [1] = Mark(300, 290, 500, 350)[0],
        };
        var res = Apply(src, dest, rects, partial: false);
        Check("reasons: a page with an image says image, even with a drawing on it too; the other says drawing",
              res.PagesNeedingRaster.SequenceEqual(new[] { 0, 1 })
              && res.ReasonFor(0) == PdfRedaction.RasterReason.PictureOrGroup
              && res.ReasonFor(1) == PdfRedaction.RasterReason.PartlyCoveredDrawing
              && res.Error == "the marked content is part of an image or a grouped drawing on page 1, which cannot be " +
                              "edited object by object; the mark covers only part of a drawing on page 2, which " +
                              "is kept whole", res.Error ?? "");
    }

    private static void Controls(Action<string, bool, string> Check, string tmp)
    {
        string dest = Path.Combine(tmp, "partial-control-out.pdf");
        string path = Page(tmp, "partial-control.pdf", "", Bar);

        var res = Apply(path, dest, Mark(300, 290, 500, 350), partial: true);
        Check("partly covered objects included: the path goes whole, without a question",
              res.Ok && res.ObjectsRemoved == 1 && res.PagesNeedingRaster.Count == 0 && At(dest, 150, 320) == "white", res.Error ?? "");

        res = Apply(path, dest, Mark(420, 290, 500, 350), partial: false);
        Check("excluded: a path the mark does not touch changes nothing",
              res.Ok && res.ObjectsRemoved == 0 && res.PagesNeedingRaster.Count == 0 && At(dest, 150, 320) == "red", res.Error ?? "");

        // Partly covered text is judged by what is left inside the mark, as before.
        string text = Page(tmp, "partial-text.pdf", Font, "BT /F1 20 Tf 100 500 Td (SECRETWORDSECRET) Tj ET");
        res = Apply(text, dest, Mark(90, 490, 160, 530), partial: false);
        Check("excluded: text left inside a mark is refused as before, with no picture offered",
              !res.Ok && res.Survivors.Count > 0 && res.PagesNeedingRaster.Count == 0 && !File.Exists(dest), res.Error ?? "reported success");
        res = Apply(text, dest, Mark(90, 490, 101, 530), partial: false);
        Check("excluded: text merely clipped at its edge is kept as before",
              res.Ok && res.ObjectsRemoved == 0 && Streams.TextShowingOps(dest) == 1, res.Error ?? "");

        // Two pages, each with the bar; the second also has one a mark there would straddle.
        string two = Path.Combine(tmp, "partial-two.pdf");
        var pdf = new RawPdf();
        int c1 = pdf.Stream("", Bar), c2 = pdf.Stream("", Bar + " BT /F1 20 Tf 100 500 Td (OTHERPAGE) Tj ET");
        pdf.Save(two, $"{Box} /Resources << >> /Contents {c1} 0 R", $"{Box} /Resources << {Font} >> /Contents {c2} 0 R");
        res = Apply(two, dest, Mark(300, 290, 500, 350), partial: false);
        Check("excluded: only the marked page is offered", !res.Ok && res.PagesNeedingRaster.SequenceEqual(new[] { 0 }),
              string.Join(",", res.PagesNeedingRaster));
        res = Apply(two, dest, Mark(300, 290, 500, 350), partial: false, 0);
        Check("excluded: the unmarked page keeps its text and is not turned into a picture",
              res.Ok && res.Rasterized.SequenceEqual(new[] { 0 }) && Streams.TextShowingOps(dest) == 1, res.Error ?? "");
    }
}
