import io

import pikepdf
import pytest

from services.worker.processors.pdf_engine import (
    extract_markdown_from_pdf,
    optimize_pdf_bytes,
    render_html_from_source,
)


@pytest.mark.unit
def test_render_html_from_markdown_renders_tables_and_title():
    md = "# Fejléc\n\n| Oszlop A | Oszlop B |\n| --- | --- |\n| 1 | 2 |\n"
    html = render_html_from_source(md, content_format="markdown", title="Teszt Riport")
    assert "Teszt Riport" in html
    assert "<table>" in html
    assert "Oszlop A" in html


@pytest.mark.unit
def test_optimize_pdf_cleans_metadata_and_preserves_validity():
    # Készítünk egy valódi, felesleges metaadatokkal ellátott nyers PDF-et pikepdf-fel
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    pdf.docinfo["/Author"] = "Titkos Belső Szerző"
    pdf.docinfo["/Creator"] = "Legacy Word 2003"
    with pdf.open_metadata() as meta:
        meta["dc:creator"] = ["Titkos Belső Szerző"]
        meta["xmp:CreatorTool"] = "Legacy Tool"
    raw_buf = io.BytesIO()
    pdf.save(raw_buf, compress_streams=False)
    raw_bytes = raw_buf.getvalue()

    res = optimize_pdf_bytes(raw_bytes, profile="aggressive", title="Tiszta Riport")
    assert res.pdf_bytes.startswith(b"%PDF-")
    assert res.page_count == 1
    assert res.optimized_bytes_len <= res.raw_pdf_bytes_len
    assert res.compression_ratio_pct >= 0.0

    # Ha az optimalizált verziót használta (kisebb lett), ellenőrizzük a metaadat-tisztítást
    with pikepdf.open(io.BytesIO(res.pdf_bytes)) as checked:
        assert "/Author" not in checked.docinfo
        assert str(checked.docinfo.get("/Producer")) == "Iratkoho PDF Optimizer"
        assert str(checked.docinfo.get("/Title")) == "Tiszta Riport"


@pytest.mark.unit
def test_extract_markdown_from_pdf_handles_blank_pages_and_title():
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    pdf.add_blank_page(page_size=(595, 842))
    buf = io.BytesIO()
    pdf.save(buf)

    res = extract_markdown_from_pdf(buf.getvalue(), title="Teszt Dokumentum", include_page_headers=True)
    assert res.page_count == 2
    assert "# Teszt Dokumentum" in res.markdown_text
    assert "## Oldal 1" in res.markdown_text
    assert "## Oldal 2" in res.markdown_text
    assert res.markdown_bytes == res.markdown_text.encode("utf-8")
