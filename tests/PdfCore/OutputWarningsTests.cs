using TDPdf.Services;

// What TDPdf asks before it writes or prints a file that keeps marked content.
internal static class OutputWarningsTests
{
    public static void Run(Action<string, bool, string> Check)
    {
        Marks(Check);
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
        string save = HandTestFaults.Body(HandTestFaults.Source("MainWindow.xaml.cs"), "ConfirmOutputWithPendingRedactions");
        Check("the window asks with the wording in UnappliedMarks, Cancel by default",
              save.Contains("UnappliedMarks.BeforeOutput(output, PendingRedactionCount)") && save.Contains("defaultToCancel: true"), "");
    }
}
