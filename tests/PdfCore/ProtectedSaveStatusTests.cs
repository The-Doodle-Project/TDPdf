using PdfSharpCore.Pdf;
using PdfSharpCore.Pdf.IO;
using PdfSharpCore.Pdf.Security;
using TDPdf.Services;

/// <summary>What a tab is told, and keeps, after a save of a document that had a password.</summary>
internal static class ProtectedSaveStatusTests
{
    public static void Run(Action<string, bool, string> Check, string tmp)
    {
        Console.WriteLine("\nProtection and status after a save");
        Outcomes(Check, tmp);
        Window(Check);
    }

    private static void Outcomes(Action<string, bool, string> Check, string tmp)
    {
        string path = Path.Combine(tmp, "after-save.pdf");
        {
            var made = new PdfDocument();
            made.AddPage();
            made.SecuritySettings.DocumentSecurityLevel = PdfDocumentSecurityLevel.Encrypted128Bit;
            made.SecuritySettings.UserPassword = "userpw";
            made.SecuritySettings.OwnerPassword = "ownerpw";
            made.Save(path);
        }
        using var doc = PdfReader.OpenAllowingUserPassword(path, "userpw");
        var prot = doc.OriginalProtection;
        Check("after save: the fixture's protection can be written back", prot is { CanReapply: true }, "");

        const string inPlace = "Saved a.pdf", saveAs = "Saved to b.pdf";
        void Is(string label, ProtectedSave.SaveKind kind, bool wasProtected, PdfProtection? protection,
                bool removing, bool kept, string expected)
        {
            bool asPlace = kind == ProtectedSave.SaveKind.InPlace;
            var after = ProtectedSave.AfterSave(kind, wasProtected, protection, removing,
                asPlace ? "a.pdf" : "b.pdf", asPlace ? inPlace : saveAs);
            Check($"after {(asPlace ? "Save" : "Save As")}: {label}", after == (kept, expected), after.ToString());
        }
        var place = ProtectedSave.SaveKind.InPlace;
        var copy = ProtectedSave.SaveKind.SaveAs;
        Is("kept", place, true, prot, false, true, "Saved a.pdf (password protection kept)");
        Is("kept", copy, true, prot, false, true, "Saved to b.pdf (password protection kept)");
        Is("removed on request", place, true, prot, true, false, "Password protection removed from a.pdf");
        Is("removed on request", copy, true, prot, true, false, "Saved to b.pdf (password protection removed)");
        Is("could not be reproduced", place, true, null, false, false, "Saved a.pdf (password protection removed)");
        Is("could not be reproduced", copy, true, null, false, false, "Saved to b.pdf (password protection removed)");
        Is("removal asked and not reproducible", place, true, null, true, false, "Password protection removed from a.pdf");
        Is("never protected", place, false, null, false, false, inPlace);
        Is("never protected", copy, false, null, false, false, saveAs);
    }

    /// <summary>The two save paths are in the window, which cannot run here, so its text is checked.</summary>
    private static void Window(Action<string, bool, string> Check)
    {
        string files = HandTestFaults.Source("MainWindow.Files.cs");
        foreach (var (method, kind) in new[] { ("SaveInPlaceAsync", "InPlace"), ("SaveAsCore", "SaveAs") })
        {
            string body = HandTestFaults.Body(files, method);
            Check($"{method}: the file is written through ProtectedSave.For",
                  body.Contains("var saveToTarget = ProtectedSave.For(doc, removingPassword ? null : _ctx.Protection);")
                  && Count(body, "SaveAtomicAsync(") == 2 && Count(body, "SaveAtomicAsync(saveToTarget, targetFile,") == 2, "");
            Check($"{method}: what the tab keeps and is told comes from ProtectedSave.AfterSave",
                  Count(body, $"ProtectedSave.AfterSave(ProtectedSave.SaveKind.{kind}, _ctx.WasProtected, _ctx.Protection,") == 1
                  && body.Contains("status = after.Status;") && body.Contains("if (_ctx.WasProtected && !after.Kept)")
                  && !body.Contains("password protection") && !body.Contains("KeptNote"), "");
        }
        // Only a save over the user's own file asks first; a copy leaves the original as it was.
        string inPlace = HandTestFaults.Body(files, "SaveInPlaceAsync");
        int ask = inPlace.IndexOf("if (!removingPassword && !ConfirmProtectionChange(targetFile)) return;", StringComparison.Ordinal),
            write = inPlace.IndexOf("ProtectedSave.For(", StringComparison.Ordinal);
        Check("a save in place asks, through ProtectedSave.Assess, before it writes",
              ask > 0 && ask < write && HandTestFaults.Body(files, "ConfirmProtectionChange")
                  .Contains("ProtectedSave.Assess(_ctx.WasProtected, _ctx.Protection)"), $"{ask} {write}");
    }

    private static int Count(string text, string part) => text.Split(part).Length - 1;
}
