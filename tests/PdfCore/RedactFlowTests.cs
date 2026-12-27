using TDPdf.Services;

/// <summary>Redact's ask-and-run-again loop and its texts, with the engine and the dialog stood in for.</summary>
internal static class RedactFlowTests
{
    public static void Run(Action<string, bool, string> Check)
    {
        Console.WriteLine("\nRedaction: asking, running again and saying what happened");
        Loop(Check);
        Texts(Check);
        Window(Check);
    }

    private static PdfRedaction.Result Needs(params int[] pages) => new() { PagesNeedingRaster = pages };

    /// <summary>Drives the loop over the given results, one per run, and records what it did.</summary>
    private static (PdfRedaction.Result? Result, string Log) Drive(
        int[] marked, HashSet<int> raster, Func<int, bool> answer, params PdfRedaction.Result[] results)
    {
        var log = new List<string>();
        int runs = 0, asks = 0;
        var result = RedactionFlow.RunAsync(
            () =>
            {
                log.Add($"run[{string.Join(",", raster.OrderBy(p => p))}]");
                // Past the end the last result repeats, as an engine that never settles would.
                return Task.FromResult(results[Math.Min(runs++, results.Length - 1)]);
            },
            marked, raster,
            (pages, reasons) => { log.Add($"ask[{string.Join(",", pages)}]x{reasons.Count}"); return ++asks <= 20 && answer(asks); },
            on => log.Add(on ? "busy" : "idle")).GetAwaiter().GetResult();
        return (result, string.Join(" ", log));
    }

    private static void Loop(Action<string, bool, string> Check)
    {
        var done = new PdfRedaction.Result { Ok = true };
        var raster = new HashSet<int>();
        var (res, log) = Drive([0], raster, _ => true, done);
        Check("flow: a run that succeeds asks nothing", res == done && log == "run[]", log);

        var refused = new PdfRedaction.Result { Error = "no" };
        (res, log) = Drive([0], [], _ => true, refused);
        Check("flow: a refusal without pages is returned without a question", res == refused && log == "run[]", log);

        raster = [3];
        (res, log) = Drive([0, 2, 3, 5], raster, _ => true, Needs(0, 2), Needs(5), done);
        Check("flow: it asks until no new page comes up, and the pages add up",
              res == done && log == "run[3] idle ask[0,2]x2 busy run[0,2,3] idle ask[5]x1 busy run[0,2,3,5]"
              && raster.SetEquals([0, 2, 3, 5]), log);

        raster = [];
        (res, log) = Drive([0, 1], raster, ask => ask == 1, Needs(0), Needs(1), done);
        Check("flow: a declined question stops there, with no result and no further run",
              res is null && log == "run[] idle ask[0]x1 busy run[0] idle ask[1]x1" && raster.SetEquals([0]), log);

        var again = Needs(0);
        (res, log) = Drive([0], [], _ => true, again);
        Check("flow: a page asked about and still listed ends the loop",
              res == again && log == "run[] idle ask[0]x1 busy run[0]", log);

        var stray = Needs(7);
        (res, log) = Drive([0], [], _ => true, stray);
        Check("flow: a page with no mark is not asked about", res == stray && log == "run[]", log);
    }

    private static void Texts(Action<string, bool, string> Check)
    {
        var mixed = new PdfRedaction.Result
        {
            PagesNeedingRaster = [0, 1],
            RasterReasons = new Dictionary<int, PdfRedaction.RasterReason> { [1] = PdfRedaction.RasterReason.PartlyCoveredDrawing },
        };
        var lines = new List<string>();
        var queue = new Queue<PdfRedaction.Result>([mixed, new PdfRedaction.Result { Ok = true }]);
        RedactionFlow.RunAsync(() => Task.FromResult(queue.Dequeue()), [0, 1], new HashSet<int>(),
            (_, reasons) => { lines.AddRange(reasons); return true; }, _ => { }).GetAwaiter().GetResult();
        Check("flow text: each page is asked about with its own reason",
              lines.SequenceEqual(new[]
              {
                  "Page 1: the marked area is part of an image or a grouped drawing, so there is nothing smaller " +
                  "to delete (this is what a scanned page looks like)",
                  "Page 2: the mark covers only part of a drawing, which is kept whole",
              }), string.Join(" | ", lines));

        const string tail = "\n\nYour document has not been changed.";
        const string widen = "\n\nWiden the marks, or switch on \"Include partly covered objects\".";
        string Refusal(bool annotations, params string[] survivors) => RedactionFlow.RefusalMessage(new PdfRedaction.Result
        {
            Error = "why", Survivors = survivors, SurvivorsAreAnnotations = annotations,
        });
        Check("refusal: with nothing named", Refusal(false) == "The redaction was not applied: why" + tail, Refusal(false));
        Check("refusal: surviving text is named and widening suggested",
              Refusal(false, "a") == "The redaction was not applied: why\n\nStill inside a marked area: a" + widen + tail, Refusal(false, "a"));
        Check("refusal: surviving annotations are named without that suggestion",
              Refusal(true, "a note", "a field") == "The redaction was not applied: why\n\nStill inside a marked area: a note, a field" + tail,
              Refusal(true, "a note", "a field"));
        string[] nine = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];
        Check("refusal: eight are listed whole",
              Refusal(true, nine[..8]) == "The redaction was not applied: why\n\nStill inside a marked area: 1, 2, 3, 4, 5, 6, 7, 8" + tail, Refusal(true, nine[..8]));
        Check("refusal: a ninth becomes an ellipsis",
              Refusal(true, nine) == "The redaction was not applied: why\n\nStill inside a marked area: 1, 2, 3, 4, 5, 6, 7, 8, …" + tail, Refusal(true, nine));

        string Status(int marks, int objects, int invisible = 0, int annotations = 0, int attached = 0, params int[] pages) =>
            RedactionFlow.SuccessStatus(new PdfRedaction.Result
            {
                ObjectsRemoved = objects, InvisibleTextRemoved = invisible, AnnotationsRemoved = annotations,
                AttachmentsRemoved = attached, Rasterized = pages,
            }, marks);
        void Is(string label, string actual, string expected) => Check("status: " + label, actual == expected, actual);
        Is("one of each of the two always said", Status(1, 1), "Redacted 1 area: 1 object removed. Save to write it to disk.");
        Is("none removed is plural", Status(2, 0), "Redacted 2 areas: 0 objects removed. Save to write it to disk.");
        Is("every part, singular", Status(1, 1, 1, 1, 1, 0),
           "Redacted 1 area: 1 object removed, including 1 invisible OCR run; 1 annotation or form field removed; " +
           "1 attached file removed from the document; page 1 rasterised and no longer contains text. Save to write it to disk.");
        Is("every part, plural", Status(3, 2, 2, 2, 2, 0, 4),
           "Redacted 3 areas: 2 objects removed, including 2 invisible OCR runs; 2 annotations or form fields removed; " +
           "2 attached files removed from the document; pages 1, 5 rasterised and no longer contain text. Save to write it to disk.");

        Is("unreadable page", RedactionFlow.UnreadablePagesMessage([1]),
           "TDPdf could not read page 2, so it cannot apply the marks there. Nothing was redacted.");
        Is("unreadable pages", RedactionFlow.UnreadablePagesMessage([0, 2]),
           $"TDPdf could not read {SearchCoverage.Pages([0, 2])}, so it cannot apply the marks there. Nothing was redacted.");
        Is("declined", RedactionFlow.DeclinedStatus, "Redaction cancelled. The document was not changed");
        Is("refused", RedactionFlow.RefusedStatus, "Redaction refused. The document was not changed");
    }

    private static void Window(Action<string, bool, string> Check)
    {
        string body = HandTestFaults.Body(HandTestFaults.Source("MainWindow.xaml.cs"), "ApplyRedactionsAsync");
        int run = body.IndexOf("RedactionFlow.RunAsync(", StringComparison.Ordinal),
            declined = body.IndexOf("if (outcome is null) { SetStatus(TDPdf.Services.RedactionFlow.DeclinedStatus); return; }", StringComparison.Ordinal),
            refused = body.IndexOf("if (!outcome.Ok)", StringComparison.Ordinal),
            adopt = body.IndexOf("AdoptRedactedFile(", StringComparison.Ordinal),
            said = body.IndexOf("RedactionFlow.SuccessStatus(outcome, markCount)", StringComparison.Ordinal);
        Check("flow: the window runs it, stops on a declined question or a refusal, and only then takes the file",
              run > 0 && run < declined && declined < refused && refused < adopt && adopt < said,
              $"{run} {declined} {refused} {adopt} {said}");
        Check("flow: the window calls the engine in one place, inside that run",
              body.Split("PdfRedaction.Apply(").Length == 2 && body.Contains("RedactionFlow.RefusalMessage(outcome)"), "");
    }
}
