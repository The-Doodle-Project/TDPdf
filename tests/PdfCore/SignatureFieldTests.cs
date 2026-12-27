using System.Text;
using PdfSharpCore.Pdf;
using PdfSharpCore.Pdf.IO;
using TDPdf.Services;

/// <summary>
/// Signature fields are not fill-in fields: they get no overlay, form import does not offer them
/// and the shared value writer leaves them as they are. Text fields keep working.
/// </summary>
internal static class SignatureFieldTests
{
    public static void Run(Action<string, bool, string> Check, string tmp)
    {
        Console.WriteLine("\nSignature fields are not fill-in fields");

        string src = Path.Combine(tmp, "sigfields.pdf"), dst = Path.Combine(tmp, "sigfields-filled.pdf");
        {
            var doc = new PdfDocument();
            var page = doc.AddPage();
            var annots = new PdfArray(doc);
            var fields = new PdfArray(doc);

            PdfDictionary Dict()
            {
                var d = new PdfDictionary(doc);
                doc.Internals.AddObject(d);
                return d;
            }
            PdfDictionary Widget(string? name, string? ft, PdfDictionary? parent = null)
            {
                var w = Dict();
                w.Elements["/Type"] = new PdfName("/Annot");
                w.Elements["/Subtype"] = new PdfName("/Widget");
                w.Elements["/Rect"] = new PdfRectangle(new PdfSharpCore.Drawing.XRect(50, 50 + annots.Elements.Count * 40, 200, 24));
                if (name is not null) w.Elements["/T"] = new PdfString(name);
                if (ft is not null) w.Elements["/FT"] = new PdfName(ft);
                if (parent is not null)
                {
                    w.Elements["/Parent"] = parent.Reference;
                    var kids = new PdfArray(doc);
                    kids.Elements.Add(w.Reference!);
                    parent.Elements["/Kids"] = kids;
                }
                else fields.Elements.Add(w.Reference!);
                annots.Elements.Add(w.Reference!);
                return w;
            }
            PdfDictionary Signature(string reason)
            {
                var v = Dict();
                v.Elements["/Type"] = new PdfName("/Sig");
                v.Elements["/Filter"] = new PdfName("/Adobe.PPKLite");
                v.Elements["/Reason"] = new PdfString(reason);
                return v;
            }
            PdfDictionary Parent(string name, string ft)
            {
                var d = Dict();
                d.Elements["/T"] = new PdfString(name);
                d.Elements["/FT"] = new PdfName(ft);
                fields.Elements.Add(d.Reference!);
                return d;
            }

            Widget("merged", "/Sig").Elements["/V"] = Signature("merged").Reference!;
            var split = Parent("split", "/Sig");
            split.Elements["/V"] = Signature("split").Reference!;
            Widget(null, null, split);
            Widget("unsigned", "/Sig");
            Widget("name", "/Tx").Elements["/V"] = new PdfString("old");
            Widget(null, null, Parent("city", "/Tx"));
            Widget("untyped", null).Elements["/V"] = Signature("untyped").Reference!;

            page.Elements["/Annots"] = annots;
            var form = new PdfDictionary(doc);
            form.Elements["/Fields"] = fields;
            doc.Internals.Catalog.Elements["/AcroForm"] = form;
            doc.Save(src);
        }

        static List<PdfDictionary> Widgets(PdfDocument d)
        {
            var a = d.Pages[0].Elements.GetArray("/Annots")!;
            return Enumerable.Range(0, a.Elements.Count).Select(i => PdfItems.DerefDict(a.Elements[i])!).ToList();
        }
        static string Value(PdfDictionary widget)
        {
            var v = PdfItems.Deref(FormFieldSiblings.TerminalField(widget).Elements["/V"]);
            return v switch
            {
                null => "none",
                PdfString s => s.Value,
                PdfDictionary d => "signature " + (d.Elements["/Reason"] as PdfString)?.Value,
                _ => v.ToString() ?? "",
            };
        }

        using (var doc = PdfReader.Open(src, PdfDocumentOpenMode.Modify))
        {
            var w = Widgets(doc);
            Check("signature fields are recognised, merged, inherited and unsigned",
                  SignatureField.Is(w[0]) && SignatureField.Is(w[1]) && SignatureField.Is(w[2]), "");
            Check("text fields are not signature fields", !SignatureField.Is(w[3]) && !SignatureField.Is(w[4]), "");
            Check("a signed field with no /FT anywhere is a signature field", SignatureField.Is(w[5]), "");
            foreach (var widget in w) FormFieldSiblings.SetValue(widget, new PdfString("typed"));
            var names = FormImport.BuildTargets(doc).Select(t => t.QualifiedName).OrderBy(n => n, StringComparer.Ordinal).ToList();
            Check("form import offers the text fields only", string.Join(",", names) == "city,name", string.Join(",", names));
            doc.Save(dst);
        }

        using (var doc = PdfReader.Open(dst, PdfDocumentOpenMode.Modify))
        {
            var w = Widgets(doc);
            Check("a signed field's value is unchanged after a value is offered", Value(w[0]) == "signature merged", Value(w[0]));
            Check("an inherited signed field's value is unchanged too", Value(w[1]) == "signature split" && !w[1].Elements.ContainsKey("/V"), Value(w[1]));
            Check("an unsigned signature field still has no value", Value(w[2]) == "none", Value(w[2]));
            Check("the value of a signed field with no /FT is unchanged", Value(w[5]) == "signature untyped", Value(w[5]));
            Check("a text field takes the value", Value(w[3]) == "typed", Value(w[3]));
            Check("a text field with an inherited type takes the value", Value(w[4]) == "typed", Value(w[4]));
        }

        string forms = HandTestFaults.Source("MainWindow.Forms.cs");
        string render = HandTestFaults.Body(forms, "RenderFormFields"), write = HandTestFaults.Body(forms, "WriteFormValuesToDocument");
        int skip = render.IndexOf("if (f.IsSignature) continue;", StringComparison.Ordinal),
            text = render.IndexOf("BuildTextFieldOverlay(", StringComparison.Ordinal),
            outlines = render.IndexOf("RenderFormFieldOutlines(", StringComparison.Ordinal);
        Check("the page gets no overlay for a signature field, and the Form tool still outlines it",
              outlines > 0 && skip > outlines && text > skip && forms.Contains("SignatureField.Is(ann)"), "");
        int guard = write.IndexOf("if (SignatureField.Is(ann)) continue;", StringComparison.Ordinal),
            first = write.IndexOf("_formTextValues.TryGetValue(", StringComparison.Ordinal);
        Check("the save path passes over signature fields",
              guard > 0 && first > guard, "");
    }
}
