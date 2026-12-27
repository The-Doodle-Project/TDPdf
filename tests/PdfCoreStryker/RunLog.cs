using System.Reflection;
using System.Runtime.ExceptionServices;
using Microsoft.Win32.SafeHandles;

namespace PdfCoreStryker;

// Tells scripts/ci/mutation_report.py how each harness run in a test process ended, because Stryker counts a process
// that ran out of memory as a killed mutant, and that is not the tests noticing anything (run 136, 2026-12-26: a mutant
// that added pages without end took 25 GB). One file per run, named after the active mutant: "done" when the harness
// came to an end, "oom" when an OutOfMemoryException was thrown on the way, empty when the process never got that far.
// Off unless PDFCORE_RUN_LOG_DIR names a directory.
internal static class RunLog
{
    public const string Variable = "PDFCORE_RUN_LOG_DIR";

    // Ready before anything goes wrong: afterwards there may be no memory for them.
    private static readonly byte[] Oom = "oom\n"u8.ToArray(), Done = "done\n"u8.ToArray();
    private static SafeFileHandle? _file;
    private static int _ranOut;

    public static void Start(Assembly harness)
    {
        var directory = Environment.GetEnvironmentVariable(Variable);
        if (string.IsNullOrEmpty(directory)) return;
        // Stryker's injected class; -1 and -2 (or no class at all) mean that no mutant is active.
        var active = harness.GetTypes().FirstOrDefault(t => t.Name == "MutantControl")?.GetField("ActiveMutant")?.GetValue(null) as int? ?? -2;
        _file = File.OpenHandle(Path.Combine(directory, $"m{active}_{Environment.ProcessId}_{DateTime.UtcNow.Ticks}.run"),
            FileMode.CreateNew, FileAccess.Write, FileShare.Read);
        AppDomain.CurrentDomain.FirstChanceException += Record;
    }

    public static void Finish()
    {
        if (_file is null) return;
        AppDomain.CurrentDomain.FirstChanceException -= Record;
        if (_ranOut == 0) RandomAccess.Write(_file, Done, 0);
        _file.Dispose();
        _file = null;
    }

    private static void Record(object? sender, FirstChanceExceptionEventArgs e)
    {
        // Caught or not, it counts. The claim also stops this handler from running inside itself.
        if (e.Exception is not OutOfMemoryException || e.Exception is InsufficientMemoryException) return;
        if (Interlocked.Exchange(ref _ranOut, 1) != 0) return;
        try { RandomAccess.Write(_file!, Oom, 0); }
        catch (Exception) { /* the file stays empty, which the report also does not accept as a kill */ }
    }
}
