import io
import json
import zipfile
from dataclasses import dataclass

from services.worker.processors.image_engine import optimize_image_bytes
from services.worker.processors.pdf_engine import generate_and_optimize_pdf, optimize_pdf_bytes

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"}
DOC_EXTS = {".md", ".markdown", ".html", ".htm"}
PDF_EXTS = {".pdf"}


@dataclass
class BatchResult:
    zip_bytes: bytes
    original_total_bytes: int
    optimized_total_bytes: int
    compression_ratio_pct: float
    processed_items: list[dict]


def process_batch_items(
    items: list[tuple[str, bytes]],
    optimization_profile: str = "balanced",
    target_size_kb: int = 150,
    output_format: str = "webp",
    watermark_text: str | None = None,
) -> BatchResult:
    """
    Több vegyes dokumentum (Markdown/HTML) és kép feldolgozása,
    majd csomagolása egyetlen ZIP archívumba `summary.json` összefoglalóval.
    """
    summary_items: list[dict] = []
    original_total = 0
    zip_buf = io.BytesIO()

    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, (filename, raw_bytes) in enumerate(items, start=1):
            original_total += len(raw_bytes)
            ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            stem = filename.rsplit(".", 1)[0] if "." in filename else filename

            if ext in DOC_EXTS:
                fmt = "markdown" if ext in (".md", ".markdown") else "html"
                res = generate_and_optimize_pdf(
                    content=raw_bytes.decode("utf-8", errors="replace"),
                    content_format=fmt,
                    title=stem,
                    optimization_profile=optimization_profile,
                )
                out_name = f"{idx:02d}_{stem}.pdf"
                zf.writestr(out_name, res.pdf_bytes)
                summary_items.append(
                    {
                        "source": filename,
                        "output": out_name,
                        "type": "pdf",
                        "raw_pdf_bytes": res.raw_pdf_bytes_len,
                        "optimized_bytes": res.optimized_bytes_len,
                        "compression_ratio_pct": res.compression_ratio_pct,
                        "pages": res.page_count,
                    }
                )
            elif ext in PDF_EXTS:
                res = optimize_pdf_bytes(
                    raw_pdf=raw_bytes,
                    profile=optimization_profile,
                    title=stem,
                )
                out_name = f"{idx:02d}_{stem}_opt.pdf"
                zf.writestr(out_name, res.pdf_bytes)
                summary_items.append(
                    {
                        "source": filename,
                        "output": out_name,
                        "type": "pdf_optimize",
                        "original_bytes": res.raw_pdf_bytes_len,
                        "optimized_bytes": res.optimized_bytes_len,
                        "compression_ratio_pct": res.compression_ratio_pct,
                        "pages": res.page_count,
                        "images_resampled": res.images_resampled,
                    }
                )
            elif ext in IMAGE_EXTS:
                res = optimize_image_bytes(
                    raw_bytes=raw_bytes,
                    target_size_kb=target_size_kb,
                    output_format=output_format,
                    watermark_text=watermark_text,
                )
                out_name = f"{idx:02d}_{stem}.{res.output_format}"
                zf.writestr(out_name, res.image_bytes)
                summary_items.append(
                    {
                        "source": filename,
                        "output": out_name,
                        "type": "image",
                        "original_bytes": res.original_size_bytes,
                        "optimized_bytes": res.optimized_size_bytes,
                        "compression_ratio_pct": res.compression_ratio_pct,
                        "final_quality": res.final_quality,
                    }
                )
            else:
                out_name = f"{idx:02d}_{filename}"
                zf.writestr(out_name, raw_bytes)
                summary_items.append(
                    {
                        "source": filename,
                        "output": out_name,
                        "type": "passthrough",
                        "original_bytes": len(raw_bytes),
                        "optimized_bytes": len(raw_bytes),
                        "compression_ratio_pct": 0.0,
                    }
                )

        summary_json = json.dumps(
            {"item_count": len(summary_items), "items": summary_items},
            ensure_ascii=False,
            indent=2,
        )
        zf.writestr("summary.json", summary_json.encode("utf-8"))

    zip_bytes = zip_buf.getvalue()
    opt_total = len(zip_bytes)
    ratio = round(((original_total - opt_total) / original_total) * 100.0, 2) if original_total > 0 else 0.0

    return BatchResult(
        zip_bytes=zip_bytes,
        original_total_bytes=original_total,
        optimized_total_bytes=opt_total,
        compression_ratio_pct=ratio,
        processed_items=summary_items,
    )
