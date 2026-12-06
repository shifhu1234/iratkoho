import io
import random

import pytest
from PIL import Image

from services.worker.processors.image_engine import (
    apply_contrast_aware_watermark,
    optimize_image_bytes,
)


def _make_noisy_png(width: int = 800, height: int = 600) -> bytes:
    rng = random.Random(42)
    img = Image.new("RGB", (width, height))
    pixels = [(rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)) for _ in range(width * height)]
    img.putdata(pixels)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.unit
def test_contrast_aware_watermark_chooses_dark_on_light_background():
    light_img = Image.new("RGB", (400, 300), color=(245, 245, 245))
    watermarked, tone = apply_contrast_aware_watermark(light_img, "Iratkoho Light Test")
    assert tone == "dark"
    assert watermarked.size == (400, 300)


@pytest.mark.unit
def test_contrast_aware_watermark_chooses_light_on_dark_background():
    dark_img = Image.new("RGB", (400, 300), color=(15, 20, 30))
    watermarked, tone = apply_contrast_aware_watermark(dark_img, "Iratkoho Dark Test")
    assert tone == "light"
    assert watermarked.size == (400, 300)


@pytest.mark.unit
def test_optimize_image_binary_search_respects_target_size_webp():
    raw_png = _make_noisy_png(700, 500)
    assert len(raw_png) > 100 * 1024

    res = optimize_image_bytes(
        raw_bytes=raw_png,
        target_size_kb=40,
        output_format="webp",
        watermark_text="Iratkoho 2026",
    )
    assert res.output_format == "webp"
    assert res.image_bytes[:4] == b"RIFF"
    assert res.optimized_size_bytes <= 40 * 1024
    assert res.compression_ratio_pct > 50.0
    assert res.watermark_applied is True
    assert res.watermark_tone in ("dark", "light")


@pytest.mark.unit
def test_optimize_image_jpeg_format():
    raw_png = _make_noisy_png(500, 400)
    res = optimize_image_bytes(
        raw_bytes=raw_png,
        target_size_kb=35,
        output_format="jpeg",
        watermark_text=None,
    )
    assert res.output_format == "jpeg"
    assert res.image_bytes[:2] == b"\xff\xd8"
    assert res.optimized_size_bytes <= 35 * 1024
    assert res.watermark_applied is False
