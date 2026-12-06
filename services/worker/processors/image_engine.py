import io
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont


@dataclass
class ImageOptimizationResult:
    image_bytes: bytes
    output_format: str
    content_type: str
    original_size_bytes: int
    optimized_size_bytes: int
    compression_ratio_pct: float
    final_quality: int | None
    final_dimensions: tuple[int, int]
    watermark_applied: bool
    watermark_tone: str | None


def _load_watermark_font(image_width: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_size = max(14, min(42, image_width // 24))
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, font_size)
        except OSError:
            continue
    return ImageFont.load_default()


def apply_contrast_aware_watermark(image: Image.Image, text: str) -> tuple[Image.Image, str]:
    """
    Saját kontrasztérzékeny vízjelező:
    Kiszámítja a jobb alsó sarok átlagos relatív fényerejét (luminance),
    és az alapján dönti el, hogy sötét vagy világos félig átlátszó vízjel kerüljön rá.
    """
    base = image.convert("RGBA")
    width, height = base.size

    font = _load_watermark_font(width)
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    pad_x = max(12, width // 40)
    pad_y = max(10, height // 40)
    x = max(8, width - text_w - pad_x)
    y = max(8, height - text_h - pad_y)

    # Sarok régió mintavételezése és átlagos fényerő számítása
    crop_box = (
        max(0, x - 6),
        max(0, y - 6),
        min(width, x + text_w + 6),
        min(height, y + text_h + 6),
    )
    region = base.crop(crop_box).convert("RGB")
    pixels = list(region.getdata())
    if pixels:
        avg_lum = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels) / len(pixels)
    else:
        avg_lum = 128.0

    if avg_lum >= 128.0:
        tone = "dark"
        fill_color = (15, 23, 42, 175)
        shadow_color = (255, 255, 255, 110)
    else:
        tone = "light"
        fill_color = (248, 250, 252, 185)
        shadow_color = (0, 0, 0, 120)

    draw.text((x + 1, y + 1), text, font=font, fill=shadow_color)
    draw.text((x, y), text, font=font, fill=fill_color)

    composited = Image.alpha_composite(base, overlay)
    return composited, tone


def _encode_image(img: Image.Image, output_format: str, quality: int | None) -> bytes:
    buf = io.BytesIO()
    fmt = output_format.lower()
    if fmt == "jpeg":
        rgb = img.convert("RGB")
        rgb.save(buf, format="JPEG", quality=quality or 80, optimize=True, progressive=True)
    elif fmt == "webp":
        img.save(buf, format="WEBP", quality=quality or 80, method=4)
    elif fmt == "png":
        img.save(buf, format="PNG", optimize=True, compress_level=9)
    else:
        raise ValueError(f"Nem támogatott formátum: {output_format}")
    return buf.getvalue()


def optimize_image_bytes(
    raw_bytes: bytes,
    target_size_kb: int = 150,
    output_format: str = "webp",
    watermark_text: str | None = None,
) -> ImageOptimizationResult:
    """
    Saját bináris kereséses adaptív képoptimalizáló algoritmus:
    - Veszteséges formátumoknál (WebP/JPEG) bináris kereséssel megtalálja a legnagyobb
      minőséget (15..95), amellyel a fájl <= target_size_kb * 1024 bájt.
    - Ha a minőség csökkentése önmagában nem elég (vagy PNG esetén), fokozatosan
      skálázza le a felbontást (LANCZOS), amíg el nem éri a célméretet.
    """
    fmt = output_format.lower()
    target_bytes = max(1024, target_size_kb * 1024)
    original_size = len(raw_bytes)

    with Image.open(io.BytesIO(raw_bytes)) as opened:
        img = opened.copy()

    watermark_applied = False
    watermark_tone = None
    if watermark_text and watermark_text.strip():
        img, watermark_tone = apply_contrast_aware_watermark(img, watermark_text.strip())
        watermark_applied = True

    working_img = img
    final_bytes = b""
    final_quality: int | None = None

    for _scale_step in range(8):
        if fmt in ("webp", "jpeg"):
            # Először ellenőrizzük, belefér-e a legkisebb minőségbe
            min_q_bytes = _encode_image(working_img, fmt, quality=15)
            if len(min_q_bytes) <= target_bytes:
                low, high = 15, 95
                best_bytes = min_q_bytes
                best_q = 15
                while low <= high:
                    mid = (low + high) // 2
                    candidate = _encode_image(working_img, fmt, quality=mid)
                    if len(candidate) <= target_bytes:
                        best_bytes = candidate
                        best_q = mid
                        low = mid + 1
                    else:
                        high = mid - 1
                final_bytes = best_bytes
                final_quality = best_q
                break
            else:
                final_bytes = min_q_bytes
                final_quality = 15
        else:
            # PNG: optimize + szükség esetén adaptív 256 színű paletta
            candidate = _encode_image(working_img, "png", quality=None)
            if len(candidate) > target_bytes:
                quantized = working_img.convert("RGBA").quantize(colors=256)
                q_candidate = _encode_image(quantized, "png", quality=None)
                if len(q_candidate) < len(candidate):
                    candidate = q_candidate
            final_bytes = candidate
            final_quality = None
            if len(final_bytes) <= target_bytes:
                break

        # Ha még mindig nagyobb a célméretnél, skálázzuk le 85%-ra
        new_w = max(64, int(working_img.width * 0.85))
        new_h = max(64, int(working_img.height * 0.85))
        if (new_w, new_h) == working_img.size:
            break
        working_img = working_img.resize((new_w, new_h), Image.Resampling.LANCZOS)

    opt_size = len(final_bytes)
    ratio = round(((original_size - opt_size) / original_size) * 100.0, 2) if original_size > 0 else 0.0
    content_type = f"image/{fmt}"

    return ImageOptimizationResult(
        image_bytes=final_bytes,
        output_format=fmt,
        content_type=content_type,
        original_size_bytes=original_size,
        optimized_size_bytes=opt_size,
        compression_ratio_pct=ratio,
        final_quality=final_quality,
        final_dimensions=working_img.size,
        watermark_applied=watermark_applied,
        watermark_tone=watermark_tone,
    )
