using PdfSharpCore.Pdf;
using PdfSharpCore.Pdf.IO;
using PdfSharpCore.Pdf.Security;
using TDPdf.Services;

// What TDPdf asks before it writes or prints a file that keeps marked content, or loses the source's password.
internal static class OutputWarningsTests
{
    public static void Run(Action<string, bool, string> Check)
    {
        Marks(Check);
        Copies(Check);
        Window(Check);
    }

    private static void Marks(Action<string, bool, string> Check)
    {
        foreach (var (output, accept, says) in new[]
        {
            (UnappliedMarks.Output.Save, "Save anyway", "Saving now writes a file that still contains"),
            (UnappliedMarks.Output.ExtractPages, "Extract anyway", "extracted files would still contain"),
            (UnappliedMarks.Output.ExportImages, "Export anyway", "images would still show"),
            (UnappliedMarks.Output.ExportTables, "Export anyway", "tables would still contain"),
            (UnappliedMarks.Output.Print, "Print anyway", "printout would still show"),
        })
        {
            Check($"{output}: no marks, no question", UnappliedMarks.BeforeOutput(output, 0) is null, "");
            var ask = UnappliedMarks.BeforeOutput(output, 2);
            Check($"{output}: marks are asked about, saying the content is still there",
                  ask is { } a && a.Accept == accept && a.Text.StartsWith("2 redaction marks have not been applied.")
                  && a.Text.Contains(says) && a.Text.Contains("Redact Permanently"), ask?.Text ?? "(null)");
        }
        Check("one mark reads as one", UnappliedMarks.BeforeOutput(UnappliedMarks.Output.Print, 1)?.Text
              .StartsWith("1 redaction mark has not been applied.") == true, "");
    }

    private static void Copies(Action<string, bool, string> Check)
    {
        // A 40-bit file: the one weakened case PdfSharpCore can write itself for a fixture.
        using var made = new PdfDocument();
        made.AddPage();
        made.SecuritySettings.DocumentSecurityLevel = PdfDocumentSecurityLevel.Encrypted40Bit;
        made.SecuritySettings.UserPassword = "userpw";
        string fixture = Path.Combine(Path.GetTempPath(), $"tdpdf-weak-{Guid.NewGuid():N}.pdf");
        made.Save(fixture);
        using var opened = PdfReader.OpenAllowingUserPassword(fixture, "userpw");
        File.Delete(fixture);
        var weak = opened.OriginalProtection;
        var I = ProtectedSave.Impact.None;
        Check("Save As of an unprotected file asks nothing", ProtectedSave.BeforeSaveAs(false, null, false, false) == I, "");
        Check("Save As that would drop the password asks",
              ProtectedSave.BeforeSaveAs(true, null, false, false) == ProtectedSave.Impact.Removed, "");
        Check("Save As that would weaken the encryption asks",
              ProtectedSave.BeforeSaveAs(true, weak, false, false) == ProtectedSave.Impact.Weak40Bit, "");
        Check("Save As after Remove Password, or a change already accepted, does not ask again",
              ProtectedSave.BeforeSaveAs(true, null, true, false) == I && ProtectedSave.BeforeSaveAs(true, weak, false, true) == I, "");

        foreach (var impact in new[] { ProtectedSave.Impact.Removed, ProtectedSave.Impact.Downgraded, ProtectedSave.Impact.Weak40Bit })
        {
            string copy = ProtectedSave.ImpactMessage(impact, "a.pdf", null, ProtectedSave.SaveKind.SaveAs);
            Check($"{impact}: the question for a copy says the original is not changed",
                  copy.Contains("a.pdf") && copy.Contains("The copy") && copy.Contains("original file is not changed")
                  && !copy.Contains("Saving over") && !copy.Contains("cannot be recovered"), copy);
        }
        string dir = Path.Combine(Path.GetTempPath(), "x");
        Check("Save As onto the file itself is worded as overwriting it",
              ProtectedSave.KindFor(Path.Combine(dir, "A.PDF"), Path.Combine(dir, "a.pdf")) == ProtectedSave.SaveKind.InPlace
              && ProtectedSave.KindFor(Path.Combine(dir, "b.pdf"), Path.Combine(dir, "a.pdf")) == ProtectedSave.SaveKind.SaveAs
              && ProtectedSave.KindFor(Path.Combine(dir, "b.pdf"), null) == ProtectedSave.SaveKind.SaveAs, "");

        Check("extracting from an unprotected file asks nothing", ProtectedSave.BeforeExtract(false, "a.pdf", 1) is null, "");
        Check("extracting from a protected file says the new files have no password",
              ProtectedSave.BeforeExtract(true, "a.pdf", 1)?.Contains("The new file will have NO password") == true
              && ProtectedSave.BeforeExtract(true, "a.pdf", 3)?.Contains("The 3 new files will have NO password") == true, "");
    }

    /// <summary>The handlers are in the window, which cannot run here, so their text is checked.</summary>
    private static void Window(Action<string, bool, string> Check)
    {
        string files = HandTestFaults.Source("MainWindow.Files.cs");
        void Before(string label, string source, string method, string ask, string then)
        {
            string body = HandTestFaults.Body(source, method);
            int a = body.IndexOf(ask, StringComparison.Ordinal), b = body.IndexOf(then, StringComparison.Ordinal);
            Check($"{method}: {label}", a >= 0 && b > a, $"{a} {b}");
        }
        const string M = "if (!ConfirmOutputWithPendingRedactions(UnappliedMarks.Output.";
        Before("asks about marks before anything else", files, "Split_Click", M + "ExtractPages)) return;", "TdpDialog.ShowExtractPages(");
        Before("asks about marks before anything else", HandTestFaults.Source("MainWindow.ExportImages.cs"),
               "ExportImages_Click", M + "ExportImages)) return;", "ShowExportImagesDialog(");
        Before("asks about marks before anything else", files, "ExportTablesCsv_Click", M + "ExportTables)) return;", "new SaveFileDialog");
        Before("asks about marks before anything else", files, "Print_Click", M + "Print)) return;", "new TDPdf.Services.PrintPreviewWindow(");
        Before("asks about the password before it writes", files, "Split_Click", "ProtectedSave.BeforeExtract(_ctx.WasProtected,", "AtomicFileWriter.Write(");
        Before("asks about the password before it writes", files, "SaveAsCore", "ProtectedSave.BeforeSaveAs(_ctx.WasProtected, _ctx.Protection,", "ProtectedSave.For(");
        string save = HandTestFaults.Body(HandTestFaults.Source("MainWindow.xaml.cs"), "ConfirmOutputWithPendingRedactions");
        Check("the window asks with the wording in UnappliedMarks, Cancel by default",
              save.Contains("UnappliedMarks.BeforeOutput(output, PendingRedactionCount)") && save.Contains("defaultToCancel: true"), "");
    }
}
