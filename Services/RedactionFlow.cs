namespace TDPdf.Services
{
    /// <summary>
    /// The decisions Redact makes around the engine: run it, ask about pages that can only be
    /// redacted as pictures, run it again, and say what happened. No window code, so the tests
    /// reach it.
    /// </summary>
    internal static class RedactionFlow
    {
        internal const string DeclinedStatus = "Redaction cancelled. The document was not changed";
        internal const string RefusedStatus = "Redaction refused. The document was not changed";

        /// <summary>
        /// Runs a redaction, and as long as it names marked pages that have to be rasterised, asks
        /// and runs it again. Returns null when the question is declined; nothing was written then.
        /// </summary>
        /// <remarks>
        /// The caller is already busy when this starts and is busy when it returns a result; the busy
        /// state is lifted around each question. A run can stop short of pages a later run finds, so
        /// it asks until no new page comes up. Every round adds at least one page of
        /// <paramref name="markedPages"/> to <paramref name="raster"/>, so there are never more
        /// questions than marked pages.
        /// </remarks>
        /// <param name="run">One run of the engine, rasterising the pages in <paramref name="raster"/>.</param>
        /// <param name="raster">Pages already agreed to; agreed ones are added.</param>
        /// <param name="confirm">Asks about the pages, given one line of reason for each.</param>
        internal static async Task<PdfRedaction.Result?> RunAsync(
            Func<Task<PdfRedaction.Result>> run, IReadOnlyCollection<int> markedPages, ISet<int> raster,
            Func<IReadOnlyList<int>, IReadOnlyList<string>, bool> confirm, Action<bool> busy)
        {
            var outcome = await run();
            while (!outcome.Ok && outcome.PagesNeedingRaster.Any(p => markedPages.Contains(p) && !raster.Contains(p)))
            {
                busy(false);
                var pages = outcome.PagesNeedingRaster;
                if (!confirm(pages, pages.Select(p => Reason(outcome, p)).ToList())) return null;
                foreach (int p in pages) raster.Add(p);
                busy(true);
                outcome = await run();
            }
            return outcome;
        }

        /// <summary>The line the rasterise question gives for one page.</summary>
        internal static string Reason(PdfRedaction.Result outcome, int page) =>
            outcome.ReasonFor(page) == PdfRedaction.RasterReason.PartlyCoveredDrawing
                ? $"Page {page + 1}: the mark covers only part of a drawing, which is kept whole"
                : $"Page {page + 1}: the marked area is part of an image or a grouped drawing, so " +
                  "there is nothing smaller to delete (this is what a scanned page looks like)";

        /// <summary>The message for marked pages whose size cannot be read, so nothing is attempted.</summary>
        internal static string UnreadablePagesMessage(IReadOnlyCollection<int> pages) =>
            $"TDPdf could not read {SearchCoverage.Pages(pages)}, so it cannot " +
            "apply the marks there. Nothing was redacted.";

        /// <summary>The message for a redaction the engine did not write.</summary>
        internal static string RefusalMessage(PdfRedaction.Result outcome)
        {
            string detail = outcome.Survivors.Count > 0
                ? "\n\nStill inside a marked area: " +
                  string.Join(", ", outcome.Survivors.Take(8)) +
                  (outcome.Survivors.Count > 8 ? ", …" : "") +
                  (outcome.SurvivorsAreAnnotations
                      ? ""
                      : "\n\nWiden the marks, or switch on \"Include partly covered objects\".")
                : "";
            return $"The redaction was not applied: {outcome.Error}{detail}\n\n" +
                   "Your document has not been changed.";
        }

        /// <summary>The status line after a redaction that was written and adopted.</summary>
        internal static string SuccessStatus(PdfRedaction.Result outcome, int markCount)
        {
            static string S(int n) => n == 1 ? "" : "s";
            string summary = $"Redacted {markCount} area{S(markCount)}: " +
                             $"{outcome.ObjectsRemoved} object{S(outcome.ObjectsRemoved)} removed";
            if (outcome.InvisibleTextRemoved > 0)
                summary += $", including {outcome.InvisibleTextRemoved} invisible OCR run{S(outcome.InvisibleTextRemoved)}";
            if (outcome.AnnotationsRemoved > 0)
                summary += $"; {outcome.AnnotationsRemoved} annotation{S(outcome.AnnotationsRemoved)} or form field{S(outcome.AnnotationsRemoved)} removed";
            if (outcome.AttachmentsRemoved > 0)
                summary += $"; {outcome.AttachmentsRemoved} attached file{S(outcome.AttachmentsRemoved)} removed from the document";
            if (outcome.Rasterized.Count > 0)
                summary += $"; page{S(outcome.Rasterized.Count)} " +
                           string.Join(", ", outcome.Rasterized.Select(p => p + 1)) +
                           $" rasterised and no longer contain{(outcome.Rasterized.Count == 1 ? "s" : "")} text";
            return summary + ". Save to write it to disk.";
        }
    }
}
