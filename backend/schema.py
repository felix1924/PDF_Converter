"""Unified intermediate OCR result schema shared by all engines and exporters."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from . import SCHEMA_VERSION


@dataclass
class TextLine:
    """Line-level text with pixel-space bounding box [x0, y0, x1, y1] for searchable PDF."""
    text: str
    bbox: list[float]  # [x0, y0, x1, y1] in render_size pixel coordinates
    confidence: float | None = None
    script: str = "mixed"  # "en", "cjk", "mixed", "num"


@dataclass
class LayoutBlock:
    """Document layout block produced by VLM or native extraction."""
    label: str  # e.g. "text", "table", "title", "header", "footer", "seal", "image"
    content: str
    bbox: list[float]  # [x0, y0, x1, y1] in render_size pixel coordinates
    order: int = 0


@dataclass
class PageResult:
    """Unified per-page representation consumed by both PDF and Markdown exporters."""
    document_id: str
    pdf_page: int  # 1-based physical PDF page number
    pdf_label: str  # Embedded PDF page label (or str(pdf_page))
    printed_page: str | None  # Detected printed bundle page number (if different/found)
    page_width_pt: float
    page_height_pt: float
    page_rotation: int
    page_kind: str  # "native_digital", "scan_with_hidden_ocr", "scan_no_text", "mixed"
    is_large_page: bool
    engine: str  # "native_pymupdf", "paddleocr_vl", "paddle_fast_routed", "paddleocr_vl_tiled", "error"
    model_version: str
    settings: dict[str, Any]
    render_width: int
    render_height: int
    markdown: str
    plain_text: str
    lines: list[TextLine] = field(default_factory=list)
    blocks: list[LayoutBlock] = field(default_factory=list)
    mean_confidence: float | None = None
    language_profile: str = "unknown"  # "en", "zh_hant", "bilingual", "table", "blank"
    duration_s: float = 0.0
    timings: dict[str, float] = field(default_factory=dict)  # stage breakdown: render_s, ocr_s, oom_retry_s, tiling_s, ...
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PageResult":
        lines = [TextLine(**item) for item in data.get("lines", [])]
        blocks = [LayoutBlock(**item) for item in data.get("blocks", [])]
        payload = {k: v for k, v in data.items() if k not in ("lines", "blocks")}
        payload.setdefault("timings", {})
        return cls(**payload, lines=lines, blocks=blocks)
