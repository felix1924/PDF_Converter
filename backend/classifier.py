"""PDF page classification: separate trustworthy native digital text from defective pre-existing OCR."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import pymupdf as fitz


HIDDEN_OCR_FONTS = ("hiddenhorzocr", "hiddenvertocr", "glyphless", "ocr")
TR3_PATTERNS = (b" 3 Tr", b"\n3 Tr", b"\r3 Tr")
LARGE_PAGE_PT = 900.0  # Larger than A4 (~595x842 pt), e.g. A3 (1190x842 pt)


@dataclass
class PageInspection:
    pdf_page: int
    pdf_label: str
    width_pt: float
    height_pt: float
    rotation: int
    is_large_page: bool
    image_count: int
    max_image_coverage: float
    text_len: int
    has_tr3: bool
    has_hidden_ocr_font: bool
    garbage_ratio: float
    page_kind: str  # "native_digital", "scan_with_hidden_ocr", "scan_no_text", "mixed"
    native_text: str


def _garbage_ratio(text: str) -> float:
    compact = re.sub(r"\s+", "", text)
    if not compact:
        return 0.0
    weird = len(re.findall(r"[\ufffd\ue000-\uf8ff~`^|\\]", compact))
    # Frequent stray punctuation/isolated symbols inside OCR noise
    return weird / len(compact)


def inspect_page(page: fitz.Page) -> PageInspection:
    """Classify a single PDF page without modifying the document."""
    rect = page.rect
    area = max(1.0, rect.width * rect.height)
    imgs = page.get_image_info(xrefs=True)
    max_cov = 0.0
    for im in imgs:
        bbox = fitz.Rect(im["bbox"]) & rect
        cov = (bbox.width * bbox.height) / area
        if cov > max_cov:
            max_cov = cov

    native_text = page.get_text("text").strip()
    compact = re.sub(r"\s+", "", native_text)
    text_len = len(compact)
    garbage = _garbage_ratio(native_text)

    stream = page.read_contents() or b""
    has_tr3 = any(pat in stream for pat in TR3_PATTERNS)

    fonts = [str(f[3]).lower() for f in page.get_fonts()]
    has_hidden_font = any(any(tag in fn for tag in HIDDEN_OCR_FONTS) for fn in fonts)

    is_large = max(rect.width, rect.height) > LARGE_PAGE_PT

    if max_cov >= 0.75:
        if text_len == 0:
            kind = "scan_no_text"
        elif has_tr3 or has_hidden_font or garbage > 0.03:
            kind = "scan_with_hidden_ocr"
        else:
            kind = "mixed"
    elif max_cov >= 0.40 and (has_tr3 or has_hidden_font):
        kind = "scan_with_hidden_ocr"
    else:
        if text_len >= 18 and not has_hidden_font and not has_tr3 and garbage <= 0.03:
            kind = "native_digital"
        elif len(imgs) > 0:
            kind = "mixed"
        elif text_len > 0:
            kind = "native_digital"
        else:
            kind = "scan_no_text"

    return PageInspection(
        pdf_page=page.number + 1,
        pdf_label=page.get_label() or str(page.number + 1),
        width_pt=round(rect.width, 2),
        height_pt=round(rect.height, 2),
        rotation=int(page.rotation),
        is_large_page=is_large,
        image_count=len(imgs),
        max_image_coverage=round(max_cov, 3),
        text_len=text_len,
        has_tr3=has_tr3,
        has_hidden_ocr_font=has_hidden_font,
        garbage_ratio=round(garbage, 4),
        page_kind=kind,
        native_text=native_text,
    )


def extract_native_blocks(page: fitz.Page) -> tuple[str, list[dict[str, Any]]]:
    """Extract clean reading-order text and line bboxes from a trustworthy native digital page."""
    raw = page.get_text("dict", sort=True)
    lines_out: list[dict[str, Any]] = []
    paragraphs: list[str] = []

    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        block_lines: list[str] = []
        for line in block.get("lines", []):
            spans_text = "".join(s.get("text", "") for s in line.get("spans", []))
            clean = re.sub(r"[ \t]+", " ", spans_text).strip()
            if not clean:
                continue
            block_lines.append(clean)
            x0, y0, x1, y1 = line["bbox"]
            lines_out.append({
                "text": clean,
                "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
            })
        if block_lines:
            paragraphs.append("\n".join(block_lines))

    markdown = "\n\n".join(paragraphs).strip()
    return markdown, lines_out
