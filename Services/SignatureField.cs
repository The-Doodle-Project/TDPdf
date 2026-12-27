using PdfSharpCore.Pdf;

namespace TDPdf.Services
{
    /// <summary>
    /// Signature fields (/FT /Sig) are not fill-in fields. They hold a signature made by a signing
    /// tool, not typed text, so the viewer gives them no overlay (the rendered page already shows
    /// them) and the form writers pass over them.
    /// </summary>
    internal static class SignatureField
    {
        /// <summary>
        /// True when the widget, or the field its value lives on, is a signature field. /FT is
        /// inheritable, so the nearest one up the /Parent chain counts.
        /// </summary>
        internal static bool Is(PdfDictionary widget) =>
            IsSignatureType(widget) || IsSignatureType(FormFieldSiblings.TerminalField(widget));

        private static bool IsSignatureType(PdfDictionary start)
        {
            foreach (var node in PdfItems.Ancestors(start))
                if (PdfItems.Deref(node.Elements["/FT"]) is PdfName type) return type.Value == "/Sig";
            return false;
        }
    }
}
