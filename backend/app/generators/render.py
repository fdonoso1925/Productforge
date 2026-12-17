"""HTML → PDF (WeasyPrint) y PDF → PNG (pdfium)."""

import io
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

# En Windows, WeasyPrint necesita las DLL de Pango (MSYS2). En Linux/Docker vienen del sistema.
_MSYS_BIN = Path(r"C:\msys64\ucrt64\bin")
if os.name == "nt" and "WEASYPRINT_DLL_DIRECTORIES" not in os.environ and _MSYS_BIN.exists():
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(_MSYS_BIN)

import pypdfium2 as pdfium  # noqa: E402
from weasyprint import HTML  # noqa: E402
from weasyprint.text.fonts import FontConfiguration  # noqa: E402

# PDFium comparte estado nativo entre documentos y entre hilos del proceso.
_pdfium_lock = Lock()


@contextmanager
def pdf_document(data: bytes):
    with _pdfium_lock:
        document = pdfium.PdfDocument(data)
        try:
            yield document
        finally:
            document.close()


def html_to_pdf(html: str, base_url: Path) -> bytes:
    fonts = FontConfiguration()
    return HTML(string=html, base_url=str(base_url)).write_pdf(font_config=fonts)


def html_to_document(html: str, base_url: Path):
    """Documento ya paginado (para medir qué cae en cada página antes de escribir el PDF)."""
    return HTML(string=html, base_url=str(base_url)).render(font_config=FontConfiguration())


def pdf_page_to_png(pdf: bytes, page: int = 0, width: int = 1200) -> bytes:
    with pdf_document(pdf) as document:
        target = document[page]
        scale = width / target.get_width()
        bitmap = target.render(scale=scale)
        try:
            image = bitmap.to_pil().copy()
        finally:
            bitmap.close()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def pdf_page_count(pdf: bytes) -> int:
    with pdf_document(pdf) as document:
        return len(document)


def join_pdfs(first: bytes, second: bytes, first_pages: int | None = None) -> bytes:
    """Un PDF con las páginas de `first` (solo las `first_pages` primeras, si se indica) y después
    las de `second` (p. ej. portada + hojas)."""
    with _pdfium_lock:
        target = pdfium.PdfDocument(first)
        source = pdfium.PdfDocument(second)
        try:
            if first_pages is not None:
                for index in range(len(target) - 1, first_pages - 1, -1):
                    target.del_page(index)
            target.import_pages(source)
            out = io.BytesIO()
            target.save(out)
            return out.getvalue()
        finally:
            source.close()
            target.close()
