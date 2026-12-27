using PdfSharpCore.Pdf;

namespace TDPdf.Services
{
    /// <summary>
    /// Signature fields are not fill-in fields. They hold a signature made by a signing tool, not
    /// typed text, so the viewer gives them no overlay, the page render paints them
    /// (PdfiumInterop.RenderPageWithAnnotations) and form filling leaves their value as it is.
    /// </summary>
    internal static class SignatureField
    {
        /// <summary>
        /// True when the widget, or the field its value lives on, is a signature field: /FT /Sig
        /// (inheritable, so the nearest one up the /Parent chain counts), or a /V that is a
        /// signature dictionary, for a file that leaves /FT out.
        /// </summary>
        internal static bool Is(PdfDictionary widget) =>
            IsSignatureType(widget) || IsSignatureType(FormFieldSiblings.TerminalField(widget))
            || HasSignatureValue(widget);

        private static bool HasSignatureValue(PdfDictionary start)
        {
            foreach (var node in PdfItems.Ancestors(start))
                if (PdfItems.DerefDict(node.Elements["/V"]) is { } value
                    && PdfItems.Deref(value.Elements["/Type"]) is PdfName { Value: "/Sig" }) return true;
            return false;
        }

        private static bool IsSignatureType(PdfDictionary start)
        {
            foreach (var node in PdfItems.Ancestors(start))
                if (PdfItems.Deref(node.Elements["/FT"]) is PdfName type) return type.Value == "/Sig";
            return false;
        }
    }
}
