using System.Text;
using PdfSharpCore.Pdf;
using TDPdf.Services;

/// <summary>
/// The primary page tile is rendered without form fields, because live overlays stand in for them.
/// A widget that gets no overlay (signature field, push button) must still be drawn there.
/// </summary>
/// <remarks>
/// Each widget's appearance is a filled black square, so "is it drawn" is "is there ink in its
/// rectangle", through the real renderer. A signed field with no /FT is not here: PDFium does not
/// treat it as a form field and paints it in neither pass.
/// </remarks>
internal static class WidgetPassTests
{
    private const int Hidden = 2, Print = 4;
    private const double Size = 30;

    private sealed record Case(string Name, string Type, bool Overlay, int Ff = 0, int F = Print,
        bool Signed = false, bool Split = false, bool Listed = true);

    public static void Run(Action<string, bool, string> Check, string tmp)
    {
        Console.WriteLine("\nWidgets without an overlay stay on the primary page tile");

        var cases = new[]
        {
            new Case("signed signature field",                "/Sig", false, Signed: true),
            new Case("unsigned signature field",              "/Sig", false),
            new Case("signature field with inherited type",   "/Sig", false, Signed: true, Split: true),
            new Case("signature field outside /Fields",       "/Sig", false, Signed: true, Listed: false),
            new Case("push button",                           "/Btn", false, Ff: 1 << 16),
            new Case("push button with inherited type",       "/Btn", false, Ff: 1 << 16, Split: true),
            new Case("push button outside /Fields",           "/Btn", false, Ff: 1 << 16, Listed: false),
            new Case("text field",                            "/Tx",  true),
            new Case("text field with inherited type",        "/Tx",  true, Split: true),
            new Case("text field outside /Fields",            "/Tx",  true, Listed: false),
            new Case("check box",                             "/Btn", true),
            new Case("radio button",                          "/Btn", true, Ff: 1 << 15),
            new Case("choice field",                          "/Ch",  true),
            new Case("hidden signature field",                "/Sig", false, F: Hidden, Signed: true),
        };
        static double X(int i) => 40 + i % 8 * 65;
        static double Y(int i) => 600 - i / 8 * 80;

        string path = Path.Combine(tmp, "widgetpass.pdf");
        {
            var doc = new PdfDocument();
            var page = doc.AddPage();   // 612 x 792
            var annots = new PdfArray(doc);
            var fields = new PdfArray(doc);
            PdfDictionary Dict()
            {
                var d = new PdfDictionary(doc);
                doc.Internals.AddObject(d);
                return d;
            }
            for (int i = 0; i < cases.Length; i++)
            {
                var c = cases[i];
                var ap = Dict();
                ap.Elements["/Type"] = new PdfName("/XObject");
                ap.Elements["/Subtype"] = new PdfName("/Form");
                ap.Elements["/BBox"] = Arr(doc, 0, 0, Size, Size);
                ap.CreateStream(Encoding.ASCII.GetBytes($"0 0 0 rg 0 0 {Size} {Size} re f\n"));
                var apDict = new PdfDictionary(doc);
                bool stateful = c.Type == "/Btn" && c.Ff != 1 << 16;
                if (stateful)
                {
                    var states = new PdfDictionary(doc);
                    states.Elements["/Yes"] = ap.Reference;
                    states.Elements["/Off"] = ap.Reference;
                    apDict.Elements["/N"] = states;
                }
                else apDict.Elements["/N"] = ap.Reference;

                var w = Dict();
                w.Elements["/Type"] = new PdfName("/Annot");
                w.Elements["/Subtype"] = new PdfName("/Widget");
                w.Elements["/Rect"] = Arr(doc, X(i), Y(i), X(i) + Size, Y(i) + Size);
                w.Elements["/F"] = new PdfInteger(c.F);
                w.Elements["/AP"] = apDict;
                w.Elements["/P"] = page.Reference;
                if (stateful) w.Elements["/AS"] = new PdfName("/Off");

                var field = c.Split ? Dict() : w;
                field.Elements["/T"] = new PdfString($"f{i}");
                field.Elements["/FT"] = new PdfName(c.Type);
                if (c.Ff != 0) field.Elements["/Ff"] = new PdfInteger(c.Ff);
                if (c.Signed)
                {
                    var v = Dict();
                    v.Elements["/Type"] = new PdfName("/Sig");
                    v.Elements["/Filter"] = new PdfName("/Adobe.PPKLite");
                    field.Elements["/V"] = v.Reference;
                }
                if (c.Split)
                {
                    w.Elements["/Parent"] = field.Reference;
                    var kids = new PdfArray(doc);
                    kids.Elements.Add(w.Reference!);
                    field.Elements["/Kids"] = kids;
                }
                annots.Elements.Add(w.Reference!);
                if (c.Listed) fields.Elements.Add(field.Reference!);
            }
            page.Elements["/Annots"] = annots;
            var acro = new PdfDictionary(doc);
            acro.Elements["/Fields"] = fields;
            doc.Internals.Catalog.Elements["/AcroForm"] = acro;
            doc.Save(path);
        }

        const int rw = 612, rh = 792;
        var tile = PdfiumInterop.RenderPageWithAnnotations(path, 0, rw, rh, includeFormFields: false);
        var output = PdfiumInterop.RenderPageWithAnnotations(path, 0, rw, rh);
        if (tile is null || output is null) { Check("widget fixture renders", false, "null render"); return; }

        for (int i = 0; i < cases.Length; i++)
        {
            var c = cases[i];
            bool hidden = c.F == Hidden;
            bool onTile = !c.Overlay && !hidden;
            double t = Ink(tile, rw, rh, X(i), Y(i)), o = Ink(output, rw, rh, X(i), Y(i));
            Check($"{c.Name}: {(onTile ? "drawn" : "not drawn")} on the tile that carries overlays", (t > 0.5) == onTile, $"ink {t:P0}");
            Check($"{c.Name}: {(hidden ? "not drawn" : "drawn")} where there are no overlays", (o > 0.5) == !hidden, $"ink {o:P0}");
        }
    }

    /// <summary>Fraction of dark pixels in a page-space square (1 px per point, y flipped).</summary>
    private static double Ink(byte[] bgra, int rw, int rh, double x, double y)
    {
        int x0 = (int)x + 4, x1 = (int)(x + Size) - 4;
        int y0 = (int)(rh - (y + Size)) + 4, y1 = (int)(rh - y) - 4;
        int ink = 0, total = 0;
        for (int py = y0; py < y1; py++)
            for (int px = x0; px < x1; px++)
            {
                int at = (py * rw + px) * 4;
                if (bgra[at] < 128 && bgra[at + 1] < 128 && bgra[at + 2] < 128) ink++;
                total++;
            }
        return total == 0 ? 0 : (double)ink / total;
    }

    private static PdfArray Arr(PdfDocument doc, params double[] v)
    {
        var a = new PdfArray(doc);
        foreach (double x in v) a.Elements.Add(new PdfReal(x));
        return a;
    }
}
