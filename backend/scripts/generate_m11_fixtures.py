"""Programmatically generate real M11.1 PDF and OCR test fixtures."""

from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

import pymupdf as fitz  # PyMuPDF
from PIL import Image, ImageDraw, ImageFont

FIXTURE_DIR = BACKEND_ROOT / "tests" / "fixtures" / "m11"

KNOWN_LINES = [
    "Company: Example Technologies",
    "Program: AI Internship 2027",
    "Stipend: INR 30,000/month",
    "Duration: 3 months",
    "Registration fee: INR 499",
    "Deadline: 31 January 2027",
    "Application: http://example-careers.in/apply",
]


def _load_clean_font(size: int = 34) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        r"C:\Windows\Fonts\DejaVuSans.ttf",
    ]:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def generate_all(output_dir: Path = FIXTURE_DIR) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Text-based PDF (sample_opportunity.pdf)
    text_pdf = output_dir / "sample_opportunity.pdf"
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 72), "\n".join(KNOWN_LINES), fontsize=14, fontname="helv")
    doc.save(str(text_pdf))
    doc.close()

    # 2. High-contrast poster PNG (sample_opportunity.png)
    sample_png = output_dir / "sample_opportunity.png"
    img = Image.new("RGB", (1400, 760), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = _load_clean_font(38)
    y = 60
    for line in KNOWN_LINES:
        draw.text((60, y), line, fill=(0, 0, 0), font=font)
        y += 88
    img.save(str(sample_png), format="PNG")

    # 3. Scanned PDF with ZERO embedded text layer (scanned_opportunity.pdf)
    scanned_pdf = output_dir / "scanned_opportunity.pdf"
    scan_doc = fitz.open()
    scan_page = scan_doc.new_page(width=700, height=380)
    scan_page.insert_image(fitz.Rect(0, 0, 700, 380), filename=str(sample_png))
    scan_doc.save(str(scanned_pdf))
    scan_doc.close()

    # 4. Corrupted PDF (valid %PDF- header so parser error path is actually exercised)
    corrupted_pdf = output_dir / "corrupted.pdf"
    corrupted_pdf.write_bytes(b"%PDF-1.7\n%corrupted-binary-garbage\x00\xff\xfe" * 10)

    # 5. Unsupported PNG (wrong signature pretending to be PNG)
    unsupported_png = output_dir / "unsupported.png"
    unsupported_png.write_bytes(b"NOT_A_VALID_PNG_IMAGE_PAYLOAD_123456")

    return {
        "sample_opportunity.pdf": text_pdf,
        "scanned_opportunity.pdf": scanned_pdf,
        "sample_opportunity.png": sample_png,
        "corrupted.pdf": corrupted_pdf,
        "unsupported.png": unsupported_png,
    }


if __name__ == "__main__":
    paths = generate_all()
    for name, p in paths.items():
        print(f"Generated {name}: {p} ({p.stat().st_size} bytes)")
