import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import markdown
import pikepdf
from jinja2 import Template
from PIL import Image
from pypdf import PdfReader

FALLBACK_HTML_WRAPPER = """<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="UTF-8" />
  <title>{{ title }}</title>
  <style>
    @page { size: A4; margin: 20mm 18mm; }
    body { font-family: DejaVu Sans, Arial, sans-serif; color: #1f2937; font-size: 10.5pt; line-height: 1.55; }
    header { border-bottom: 2px solid #2563eb; padding-bottom: 10px; margin-bottom: 18px; }
    header h1 { margin: 0; font-size: 18pt; color: #1e3a8a; }
    table { width: 100%; border-collapse: collapse; margin: 12px 0; }
    th, td { border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; }
    th { background: #f3f4f6; }
  </style>
</head>
<body>
  <header><h1>{{ title }}</h1></header>
  <main>{{ body | safe }}</main>
</body>
</html>
"""


@dataclass
class PDFOptimizationResult:
    pdf_bytes: bytes
    raw_pdf_bytes_len: int
    optimized_bytes_len: int
    page_count: int
    compression_ratio_pct: float
    images_resampled: int


def render_html_from_source(
    content: str,
    content_format: str,
    title: str,
    html_wrapper: str | None = None,
) -> str:
    if content_format == "markdown":
        body_html = markdown.markdown(
            content,
            extensions=["tables", "fenced_code", "nl2br", "sane_lists"],
        )
    else:
        body_html = content

    wrapper = html_wrapper or FALLBACK_HTML_WRAPPER
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return Template(wrapper).render(title=title, body=body_html, generated_at=generated_at)


def optimize_pdf_bytes(
    raw_pdf: bytes,
    profile: str = "balanced",
    title: str | None = None,
) -> PDFOptimizationResult:
    """
    Saját PDF optimalizáló pipeline pikepdf + Pillow alapokon:
    1. Metaadat-tisztítás (XMP + felesleges docinfo mezők törlése).
    2. Beágyazott képek opcionális újramintavételezése profil alapján.
    3. Objektum-stream és Flate tömörítés + fel nem használt objektumok eltávolítása.
    """
    max_dim = 800 if profile == "aggressive" else 1200
    jpeg_quality = 60 if profile == "aggressive" else 80
    images_resampled = 0

    with pikepdf.open(io.BytesIO(raw_pdf)) as pdf:
        page_count = len(pdf.pages)

        # 1. Metaadat-tisztítás (felesleges XMP és docinfo mezők eltávolítása)
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]

        for key in list(pdf.docinfo.keys()):
            del pdf.docinfo[key]
        if title:
            pdf.docinfo["/Title"] = title
        pdf.docinfo["/Producer"] = "Iratkoho PDF Optimizer"

        # 2. Beágyazott képek újramintavételezése
        for page in pdf.pages:
            for _name, raw_image in list(page.images.items()):
                try:
                    pdf_image = pikepdf.PdfImage(raw_image)
                    pil_img = pdf_image.as_pil_image()
                    if pil_img.mode not in ("RGB", "L"):
                        pil_img = pil_img.convert("RGB")
                    if max(pil_img.size) > max_dim:
                        pil_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    pil_img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                    new_data = buf.getvalue()
                    if len(new_data) < len(raw_image.read_raw_bytes()):
                        raw_image.write(new_data, filter=pikepdf.Name("/DCTDecode"))
                        raw_image.Width = pil_img.width
                        raw_image.Height = pil_img.height
                        raw_image.ColorSpace = (
                            pikepdf.Name("/DeviceGray")
                            if pil_img.mode == "L"
                            else pikepdf.Name("/DeviceRGB")
                        )
                        raw_image.BitsPerComponent = 8
                        images_resampled += 1
                except Exception:
                    # Nem minden PDF képobjektum (pl. maszk) konvertálható veszteségmentesen JPEG-re
                    continue

        pdf.remove_unreferenced_resources()

        # 3. Objektum-stream és stream tömörítés
        out = io.BytesIO()
        pdf.save(
            out,
            compress_streams=True,
            recompress_flate=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            stream_decode_level=pikepdf.StreamDecodeLevel.generalized,
            linearize=False,
        )
        optimized_bytes = out.getvalue()

    # Nem-regresszív optimalizálási garancia: pici, már előtömörített PDF-nél
    # az objektum-stream fejléc overheadje miatt soha ne növeljük a fájlméretet.
    if len(optimized_bytes) > len(raw_pdf):
        optimized_bytes = raw_pdf

    raw_len = len(raw_pdf)
    opt_len = len(optimized_bytes)
    ratio = round(((raw_len - opt_len) / raw_len) * 100.0, 2) if raw_len > 0 else 0.0

    return PDFOptimizationResult(
        pdf_bytes=optimized_bytes,
        raw_pdf_bytes_len=raw_len,
        optimized_bytes_len=opt_len,
        page_count=page_count,
        compression_ratio_pct=ratio,
        images_resampled=images_resampled,
    )


def generate_and_optimize_pdf(
    content: str,
    content_format: str = "markdown",
    title: str = "Iratkohó Riport",
    html_wrapper: str | None = None,
    optimization_profile: str = "balanced",
) -> PDFOptimizationResult:
    rendered_html = render_html_from_source(
        content=content,
        content_format=content_format,
        title=title,
        html_wrapper=html_wrapper,
    )
    from weasyprint import HTML

    raw_pdf = HTML(string=rendered_html).write_pdf()
    return optimize_pdf_bytes(raw_pdf, profile=optimization_profile, title=title)


@dataclass
class PDFToMarkdownResult:
    markdown_text: str
    markdown_bytes: bytes
    original_pdf_bytes_len: int
    markdown_bytes_len: int
    page_count: int
    extracted_chars: int
    compression_ratio_pct: float


BULLET_LINE_RE = re.compile(r"^\s*[•▪◦‣●■–—]\s+")


def _clean_extracted_page_text(raw_text: str) -> str:
    lines: list[str] = []
    blank_streak = 0
    for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            blank_streak += 1
            if blank_streak == 1 and lines:
                lines.append("")
            continue
        blank_streak = 0
        line = BULLET_LINE_RE.sub("- ", line)
        lines.append(line)
    return "\n".join(lines).strip()


def extract_markdown_from_pdf(
    raw_pdf: bytes,
    title: str | None = None,
    include_page_headers: bool = True,
) -> PDFToMarkdownResult:
    """
    PDF szövegrétegének kinyerése és formázása tiszta Markdown (.md) dokumentummá.
    """
    reader = PdfReader(io.BytesIO(raw_pdf))
    page_count = len(reader.pages)

    meta_title = None
    if reader.metadata and reader.metadata.title:
        meta_title = str(reader.metadata.title).strip() or None
    doc_title = (title or "").strip() or meta_title

    sections: list[str] = []
    if doc_title:
        sections.append(f"# {doc_title}")

    total_chars = 0
    for idx, page in enumerate(reader.pages, start=1):
        extracted = page.extract_text() or ""
        cleaned = _clean_extracted_page_text(extracted)
        total_chars += len(cleaned)

        page_block: list[str] = []
        if include_page_headers and page_count > 1:
            page_block.append(f"## Oldal {idx}")
        if cleaned:
            page_block.append(cleaned)
        else:
            page_block.append(
                "*(Nem található kinyerhető szövegréteg ezen az oldalon — valószínűleg kép/szkennelt tartalom.)*"
            )
        sections.append("\n\n".join(page_block))

    if not sections:
        sections.append("*(Üres PDF dokumentum.)*")

    md_text = "\n\n---\n\n".join(sections) + "\n" if page_count > 1 else "\n\n".join(sections) + "\n"
    md_bytes = md_text.encode("utf-8")
    orig_len = len(raw_pdf)
    md_len = len(md_bytes)
    ratio = round(((orig_len - md_len) / orig_len) * 100.0, 2) if orig_len > 0 else 0.0

    return PDFToMarkdownResult(
        markdown_text=md_text,
        markdown_bytes=md_bytes,
        original_pdf_bytes_len=orig_len,
        markdown_bytes_len=md_len,
        page_count=page_count,
        extracted_chars=total_chars,
        compression_ratio_pct=ratio,
    )
