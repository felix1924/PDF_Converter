"""GPU OCR engines (PaddleOCR-VL-0.9B, script-routed PP-OCRv5, and Hybrid) with stable VRAM management."""
from __future__ import annotations

import gc
import html
import os
import re
import subprocess
import sys
import time
import types
from html.parser import HTMLParser
from typing import Any

# Configure Paddle allocator BEFORE importing paddle so VRAM never spikes to 9.88 GB.
os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
os.environ.setdefault("FLAGS_eager_delete_tensor_gb", "0.0")

import numpy as np
import pymupdf as fitz

from .classifier import PageInspection, extract_native_blocks
from .coverage import assess, supplement
from .hardware import detect_hardware_profile
from .qc import (
    check_vlm_completeness,
    cross_check_numbers,
    detect_language_profile,
    evaluate_page_qc,
    needs_high_dpi_recheck,
    needs_reference,
    needs_screenshot_pass,
    missing_body,
)
from .schema import LayoutBlock, PageResult, TextLine


def rotate_image_cw(img: np.ndarray, angle_cw: int) -> np.ndarray:
    """Rotate a HxWxC image clockwise by 0, 90, 180, or 270 degrees."""
    deg = angle_cw % 360
    if deg == 90:
        return np.ascontiguousarray(np.rot90(img, k=-1))
    if deg == 180:
        return np.ascontiguousarray(np.rot90(img, k=2))
    if deg == 270:
        return np.ascontiguousarray(np.rot90(img, k=1))
    return img


def inverse_rotate_bbox(bbox: list[float], rot_cw_deg: int, orig_w: int, orig_h: int) -> list[float]:
    """Map [x0, y0, x1, y1] from an image rotated rot_cw_deg clockwise back to original (orig_w, orig_h) space."""
    deg = rot_cw_deg % 360
    rx0, ry0, rx1, ry1 = [float(v) for v in bbox]
    if deg == 0:
        return [round(rx0, 1), round(ry0, 1), round(rx1, 1), round(ry1, 1)]
    if deg == 90:
        # Forward 90 CW: (x, y) -> (orig_h - y, x)  ==>  Inverse: x = ry, y = orig_h - rx
        x0, x1 = ry0, ry1
        y0, y1 = orig_h - rx1, orig_h - rx0
    elif deg == 180:
        x0, x1 = orig_w - rx1, orig_w - rx0
        y0, y1 = orig_h - ry1, orig_h - ry0
    elif deg == 270:
        # Forward 270 CW (90 CCW): (x, y) -> (y, orig_w - x)  ==>  Inverse: x = orig_w - ry, y = rx
        x0, x1 = orig_w - ry1, orig_w - ry0
        y0, y1 = rx0, rx1
    else:
        return [round(rx0, 1), round(ry0, 1), round(rx1, 1), round(ry1, 1)]
    return [
        round(max(0.0, min(orig_w, min(x0, x1))), 1),
        round(max(0.0, min(orig_h, min(y0, y1))), 1),
        round(max(0.0, min(orig_w, max(x0, x1))), 1),
        round(max(0.0, min(orig_h, max(y0, y1))), 1),
    ]


def get_gpu_info(verify_paddle: bool = True) -> dict[str, Any]:
    """Query local GPU availability, Paddle CUDA readiness, and adaptive VRAM profile."""
    return detect_hardware_profile(verify_paddle=verify_paddle).to_dict()


def _is_oom_error(exc: Exception) -> bool:
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(tok in msg for tok in ("out of memory", "resourceexhausted", "cuda_allocator", "cudnn_status_alloc_failed"))


def render_page_bgr(page: fitz.Page, dpi: int = 200, max_side: int | None = None) -> tuple[np.ndarray, int, int]:
    """Render a PDF page to a contiguous BGR NumPy array for PaddleOCR."""
    scale = dpi / 72.0
    if max_side:
        longest = max(page.rect.width, page.rect.height) * scale
        if longest > max_side:
            scale = max_side / max(page.rect.width, page.rect.height)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    w, h = pix.width, pix.height
    del pix, rgb
    return bgr, w, h


class _TableParser(HTMLParser):
    """Parse HTML tables emitted by PaddleOCR-VL into a 2D grid with span metadata."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[tuple[str, int, int]]] = []
        self._cur_row: list[tuple[str, int, int]] | None = None
        self._cur_cell: list[str] | None = None
        self._colspan = 1
        self._rowspan = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._cur_row = []
        elif t in ("td", "th") and self._cur_row is not None:
            attr_map = dict(attrs)
            try:
                self._colspan = max(1, int(attr_map.get("colspan") or 1))
            except ValueError:
                self._colspan = 1
            try:
                self._rowspan = max(1, int(attr_map.get("rowspan") or 1))
            except ValueError:
                self._rowspan = 1
            self._cur_cell = []
        elif t == "br" and self._cur_cell is not None:
            self._cur_cell.append(" ")

    def handle_data(self, data: str) -> None:
        if self._cur_cell is not None:
            self._cur_cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._cur_row is not None and self._cur_cell is not None:
            text = re.sub(r"\s+", " ", html.unescape("".join(self._cur_cell))).strip()
            self._cur_row.append((text, self._colspan, self._rowspan))
            self._cur_cell = None
        elif t == "tr" and self._cur_row is not None:
            if any(cell[0] for cell in self._cur_row):
                self.rows.append(self._cur_row)
            self._cur_row = None


def _table_html_to_lines(table_html: str, bbox: list[float]) -> tuple[list[TextLine], str]:
    """Map HTML table cells to approximate cell bounding boxes AND build clean Markdown if simple."""
    parser = _TableParser()
    parser.feed(table_html)
    rows = parser.rows
    if not rows:
        plain = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", table_html))).strip()
        return ([TextLine(text=plain, bbox=bbox)] if plain else []), table_html

    x0, y0, x1, y1 = bbox
    n_rows = len(rows)
    max_cols = max(sum(c[1] for c in r) for r in rows)
    row_h = max(1.0, (y1 - y0) / max(1, n_rows))
    col_w = max(1.0, (x1 - x0) / max(1, max_cols))

    lines: list[TextLine] = []
    has_complex_span = any(cs > 1 or rs > 1 for r in rows for _, cs, rs in r)

    for r_idx, row in enumerate(rows):
        cy0 = y0 + r_idx * row_h
        cy1 = min(y1, cy0 + row_h)
        col_cursor = 0
        for text, colspan, rowspan in row:
            cx0 = x0 + col_cursor * col_w
            cx1 = min(x1, cx0 + colspan * col_w)
            col_cursor += colspan
            if text:
                lines.append(TextLine(
                    text=text,
                    bbox=[round(cx0, 1), round(cy0, 1), round(cx1, 1), round(min(y1, cy0 + rowspan * row_h), 1)],
                    script=_classify_script(text),
                ))

    # Convert uniform tables (or single title row + uniform body) to crisp GitHub-flavored Markdown
    md_out = table_html.strip()
    if not has_complex_span and max_cols >= 2:
        md_lines = []
        header = [c[0].replace("|", "\\|") for c in rows[0]]
        while len(header) < max_cols:
            header.append("")
        md_lines.append("| " + " | ".join(header) + " |")
        md_lines.append("|" + "|".join(["---"] * max_cols) + "|")
        for row in rows[1:]:
            vals = [c[0].replace("|", "\\|") for c in row]
            while len(vals) < max_cols:
                vals.append("")
            md_lines.append("| " + " | ".join(vals) + " |")
        md_out = "\n".join(md_lines)
    elif (
        len(rows) >= 3
        and len(rows[0]) == 1
        and all(all(cs == 1 and rs == 1 for _, cs, rs in r) for r in rows[1:])
    ):
        title = rows[0][0][0]
        body_cols = max(len(r) for r in rows[1:])
        header = [c[0].replace("|", "\\|") for c in rows[1]]
        while len(header) < body_cols:
            header.append("")
        md_lines = [f"**{title}**", "", "| " + " | ".join(header) + " |", "|" + "|".join(["---"] * body_cols) + "|"]
        for row in rows[2:]:
            vals = [c[0].replace("|", "\\|") for c in row]
            while len(vals) < body_cols:
                vals.append("")
            md_lines.append("| " + " | ".join(vals) + " |")
        md_out = "\n".join(md_lines)

    return lines, md_out


def _classify_script(text: str) -> str:
    han = len(re.findall(r"[\u3400-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if han == 0 and latin > 0:
        return "en"
    if han > 0 and latin == 0:
        return "cjk"
    if han == 0 and latin == 0:
        return "num"
    return "mixed"


def _project_paragraph_lines(bgr: np.ndarray, text: str, bbox: list[float]) -> list[TextLine]:
    """Map a VLM paragraph block onto visual horizontal text lines using ink projection (fast, zero GPU)."""
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    x0, y0, x1, y1 = [float(v) for v in bbox]
    h_img, w_img = bgr.shape[:2]
    ix0, iy0 = max(0, int(x0)), max(0, int(y0))
    ix1, iy1 = min(w_img, int(x1)), min(h_img, int(y1))
    if ix1 - ix0 < 4 or iy1 - iy0 < 4:
        return [TextLine(text=clean, bbox=[x0, y0, x1, y1], script=_classify_script(clean))]

    # Convert crop to grayscale ink mask (dark pixels < 205)
    crop = bgr[iy0:iy1, ix0:ix1]
    gray = crop.mean(axis=2)
    ink = (gray < 205).sum(axis=1)
    thresh = max(2, int((ix1 - ix0) * 0.006))

    # Find contiguous horizontal text-line bands
    bands: list[tuple[int, int]] = []
    in_band = False
    start = 0
    for row_i, count in enumerate(ink):
        if count >= thresh and not in_band:
            start = row_i
            in_band = True
        elif count < thresh and in_band:
            if row_i - start >= 6:
                bands.append((start, row_i))
            in_band = False
    if in_band and len(ink) - start >= 6:
        bands.append((start, len(ink)))

    # Merge bands separated by tiny gaps (<= 3 px, e.g. accents or broken strokes)
    merged: list[tuple[int, int]] = []
    for b0, b1 in bands:
        if merged and b0 - merged[-1][1] <= 3:
            merged[-1] = (merged[-1][0], b1)
        else:
            merged.append((b0, b1))

    if len(merged) <= 1:
        return [TextLine(text=clean, bbox=[x0, y0, x1, y1], script=_classify_script(clean))]

    # Compute ink-span width per visual line to distribute text proportionally
    line_boxes: list[tuple[float, float, float, float, float]] = []
    for b0, b1 in merged:
        sub = gray[b0:b1, :] < 205
        cols = np.where(sub.any(axis=0))[0]
        if len(cols) >= 2:
            lx0 = ix0 + float(cols[0])
            lx1 = ix0 + float(cols[-1]) + 1.0
        else:
            lx0, lx1 = x0, x1
        ly0 = iy0 + float(b0)
        ly1 = iy0 + float(b1)
        line_boxes.append((lx0, ly0, lx1, ly1, max(10.0, lx1 - lx0)))

    total_w = sum(lb[4] for lb in line_boxes)
    # Tokenize into space-separated chunks (keeping CJK characters splittable)
    tokens = re.findall(r"[\u3400-\u9fff]|[^\s\u3400-\u9fff]+|\s+", clean)
    weights = [1.8 if re.match(r"[\u3400-\u9fff]", tok) else max(0.5, len(tok) * 0.9) for tok in tokens]
    total_tok_w = sum(weights)

    out_lines: list[TextLine] = []
    tok_idx = 0
    acc_w = 0.0
    cum_target = 0.0
    for i, (lx0, ly0, lx1, ly1, lw) in enumerate(line_boxes):
        cum_target += (lw / total_w) * total_tok_w
        parts: list[str] = []
        if i == len(line_boxes) - 1:
            parts = tokens[tok_idx:]
            tok_idx = len(tokens)
        else:
            while tok_idx < len(tokens):
                next_w = weights[tok_idx]
                if parts and acc_w + next_w * 0.5 > cum_target:
                    break
                parts.append(tokens[tok_idx])
                acc_w += next_w
                tok_idx += 1
        seg = "".join(parts).strip()
        if seg:
            out_lines.append(TextLine(
                text=seg,
                bbox=[round(lx0, 1), round(ly0, 1), round(lx1, 1), round(ly1, 1)],
                script=_classify_script(seg),
            ))
    return out_lines or [TextLine(text=clean, bbox=[x0, y0, x1, y1], script=_classify_script(clean))]


def _clean_degenerate_symbol_runs(text: str) -> str:
    """Strip degenerate VLM symbol-repetition hallucinations (e.g. punch-hole strip '☐' x 1,300)."""
    if not text or len(text) < 12:
        return text
    # Strip 10+ consecutive box/geometric/box-drawing/bullet symbols or 20+ consecutive non-word symbols
    cleaned = re.sub(r"([☐□■▪▫●○◆◇▲△▼▽★☆─━│┃·•■□])\1{9,}", "", text)
    cleaned = re.sub(r"([^\w\s])\1{19,}", "", cleaned)
    return cleaned.strip()


def has_uncovered_document_ink(bgr: np.ndarray, blocks: list[LayoutBlock], markdown: str) -> bool:
    """Detect scanned invoices/receipts whose handwritten or stamped body was missed by layout detection.

    Distinguishes missed paper documents (bright paper + dense unclaimed ink) from:
    - WhatsApp / site photos (photo is claimed by an 'image' block or is dark with low bright ratio),
    - genuine blank/sparse divider pages (very low ink ratio),
    - normal text pages (already >120 non-whitespace chars extracted).
    """
    non_ws_md = len(re.sub(r"\s+", "", markdown or ""))
    if non_ws_md >= 120:
        return False
    h, w = bgr.shape[:2]
    if h < 100 or w < 100:
        return False

    mask = np.ones((h, w), dtype=bool)
    by, bx = int(h * 0.04), int(w * 0.04)
    mask[:by, :] = False
    mask[h - by :, :] = False
    mask[:, :bx] = False
    mask[:, w - bx :] = False

    for b in blocks:
        x0, y0, x1, y1 = [int(round(v)) for v in b.bbox]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x1), min(h, y1)
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = False

    uncovered_pixels = int(mask.sum())
    uncov_area = uncovered_pixels / float(max(1, w * h))
    if uncov_area < 0.55:
        return False

    sub = bgr[mask]
    bright_ratio = float(np.all(sub > 195, axis=1).mean())
    if bright_ratio < 0.25:
        return False

    gray = sub.mean(axis=1)
    ink_ratio = float(((gray < 175) & (gray > 15)).mean())
    return 0.05 <= ink_ratio <= 0.65


def _extract_printed_page(blocks: list[LayoutBlock], page_h: int) -> str | None:
    """Identify printed bundle page number from header/footer/number layout blocks."""
    candidates: list[tuple[int, str]] = []
    for b in blocks:
        lbl = b.label.lower()
        txt = re.sub(r"\s+", "", b.content).strip("-—–| ")
        if not txt or len(txt) > 12:
            continue
        is_page_num = bool(re.fullmatch(r"(?:[ivxlcdm]+|\d+(?:-\d+)?[a-z]?)", txt, re.IGNORECASE))
        if not is_page_num:
            continue
        if lbl in ("number", "header", "footer"):
            # Prefer top-right bundle stamp over bottom page number
            priority = 0 if b.bbox[1] < page_h * 0.15 else 1
            candidates.append((priority, txt))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _install_paddle_vl_shims() -> None:
    """Apply zero-touch runtime shims for Paddle 3.2 + PaddleX 3.3.13 + NumPy 2.4 on Windows."""
    import paddle
    import sentencepiece  # noqa: F401

    if "sentencepiece.sentencepiece_model_pb2" not in sys.modules:
        sys.modules["sentencepiece.sentencepiece_model_pb2"] = types.ModuleType(
            "sentencepiece.sentencepiece_model_pb2"
        )
    paddle.Tensor.__int__ = lambda var: int(np.asarray(var).item())
    paddle.Tensor.__float__ = lambda var: float(np.asarray(var).item())


class PaddleVLEngine:
    """Local PaddleOCR-VL-0.9B engine (3.58 GB flat VRAM) with A3 2x2 tiling, orientation fix & 300 DPI recheck."""

    def __init__(self, device: str = "gpu:0", dpi: int = 200, max_side: int = 2400, tile_dpi: int = 220) -> None:
        self.device = device
        self.dpi = dpi
        self.max_side = max_side
        self.tile_dpi = tile_dpi
        self._vl = None
        self._ori = None
        self.load_time_s: float = 0.0

    def _detect_orientation_cw_needed(self, bgr: np.ndarray) -> tuple[int, float]:
        """Return clockwise rotation (0/90/180/270) needed to turn a sideways scan upright."""
        try:
            if self._ori is None:
                from paddleocr import DocImgOrientationClassification

                self._ori = DocImgOrientationClassification(
                    model_name="PP-LCNet_x1_0_doc_ori",
                    device=self.device,
                )
            out = self._ori.predict(input=bgr, batch_size=1)[0]
            data = out.json.get("res", out.json)
            labels = data.get("label_names") or []
            scores = data.get("scores") or []
            if not labels or not scores:
                return 0, 0.0
            detected_angle = int(str(labels[0]).strip()) % 360
            conf = float(scores[0])
            # Paddle doc_ori reports the image's current CCW rotation angle; rotating CW by the same angle restores upright
            rot_cw = (360 - detected_angle) % 360 if detected_angle in (90, 270) else detected_angle
            return rot_cw, conf
        except Exception:
            return 0, 0.0

    def ensure_loaded(self) -> None:
        if self._vl is not None:
            return
        _install_paddle_vl_shims()
        from paddleocr import PaddleOCRVL

        t0 = time.perf_counter()
        vl = PaddleOCRVL(
            device=self.device,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_layout_detection=True,
            use_chart_recognition=False,
        )
        # Windows Paddle 3.2 lacks the Linux fused_rms_norm_ext CUDA kernel; use built-in unfused RMSNorm.
        model = vl.paddlex_pipeline._pipeline.vl_rec_model.infer
        for sub in model.sublayers(include_self=True):
            cfg = getattr(sub, "config", None)
            if cfg is not None and hasattr(cfg, "fuse_rms_norm"):
                cfg.fuse_rms_norm = False
        self._vl = vl
        self.load_time_s = round(time.perf_counter() - t0, 2)

    def _clear_vram(self) -> None:
        # Collect Python frames/exceptions FIRST so referenced GPU tensors are released before empty_cache()
        gc.collect()
        try:
            import paddle
            if paddle.is_compiled_with_cuda():
                paddle.device.cuda.empty_cache()
        except Exception:
            pass

    def _run_single_image(self, bgr: np.ndarray, max_new_tokens: int = 4096) -> tuple[list[LayoutBlock], list[TextLine], str]:
        self.ensure_loaded()
        res = self._vl.predict(input=bgr, max_new_tokens=max_new_tokens)[0]
        raw = res.json
        inner = raw.get("res", raw)
        parsing_list = inner.get("parsing_res_list", [])

        blocks: list[LayoutBlock] = []
        lines: list[TextLine] = []
        md_parts: list[str] = []

        for idx, item in enumerate(parsing_list):
            lbl = str(item.get("block_label", "text"))
            content = str(item.get("block_content", "") or "").strip()
            bbox = [float(v) for v in item.get("block_bbox", [0, 0, bgr.shape[1], bgr.shape[0]])]
            order = item.get("block_order")
            blocks.append(LayoutBlock(label=lbl, content=content, bbox=bbox, order=int(order) if order is not None else idx))

            if not content:
                continue
            if lbl in ("image", "seal", "figure"):
                continue

            if lbl == "table" or "<table" in content.lower():
                t_lines, t_md = _table_html_to_lines(content, bbox)
                lines.extend(t_lines)
                md_parts.append(t_md)
            else:
                content = _clean_degenerate_symbol_runs(content)
                if not content:
                    continue
                lines.extend(_project_paragraph_lines(bgr, content, bbox))
                # Exclude bare page numbers from main body markdown (they are stored in printed_page)
                if lbl not in ("number", "header", "footer"):
                    if "title" in lbl:
                        md_parts.append(f"### {content}")
                    else:
                        md_parts.append(content)

        markdown = "\n\n".join(p for p in md_parts if p).strip()
        self._clear_vram()
        return blocks, lines, markdown

    def _process_a3_tiled(
        self, page: fitz.Page, insp: PageInspection, document_id: str, t0: float, prior_timings: dict[str, float] | None = None
    ) -> PageResult:
        """2x2 overlapping grid tiling for ultra-dense A3 tables, capping each tile <= 1600px to avoid ViT VRAM spillover."""
        t_tile_start = time.perf_counter()
        t_r = time.perf_counter()
        # Cap full A3 render <= 3000px wide so each 53% tile is <= ~1600x1130px (well within 10 GB VRAM ViT budget)
        bgr, w, h = render_page_bgr(page, dpi=self.tile_dpi, max_side=3000)
        render_s = time.perf_counter() - t_r
        tile_specs = [
            ("左上區（Top-Left）", 0, int(h * 0.54), 0, int(w * 0.53)),
            ("右上區（Top-Right）", 0, int(h * 0.54), int(w * 0.47), w),
            ("左下區（Bottom-Left）", int(h * 0.46), h, 0, int(w * 0.53)),
            ("右下區（Bottom-Right）", int(h * 0.46), h, int(w * 0.47), w),
        ]
        all_blocks: list[LayoutBlock] = []
        all_lines: list[TextLine] = []
        md_sections: list[str] = []
        seen_line_keys: set[tuple[str, int, int]] = set()

        for title, y0, y1, x0, x1 in tile_specs:
            crop = np.ascontiguousarray(bgr[y0:y1, x0:x1, :])
            t_blocks, t_lines, t_md = self._run_single_image(crop, max_new_tokens=2048)
            for b in t_blocks:
                b.bbox = [b.bbox[0] + x0, b.bbox[1] + y0, b.bbox[2] + x0, b.bbox[3] + y0]
                all_blocks.append(b)
            for ln in t_lines:
                gx0, gy0, gx1, gy1 = ln.bbox[0] + x0, ln.bbox[1] + y0, ln.bbox[2] + x0, ln.bbox[3] + y0
                # Deduplicate overlap band lines by normalized text + coarse position
                key = (re.sub(r"\s+", "", ln.text), int(gx0 // 60), int(gy0 // 40))
                if key not in seen_line_keys:
                    seen_line_keys.add(key)
                    ln.bbox = [round(gx0, 1), round(gy0, 1), round(gx1, 1), round(gy1, 1)]
                    all_lines.append(ln)
            if t_md:
                md_sections.append(f"#### {title}\n\n{t_md}")

        markdown = "\n\n".join(md_sections).strip()
        plain = "\n".join(ln.text for ln in all_lines)
        printed = _extract_printed_page(all_blocks, h)
        total_s = round(time.perf_counter() - t0, 2)
        timings = dict(prior_timings or {})
        timings["tile_render_s"] = round(render_s, 3)
        timings["tiling_s"] = round(time.perf_counter() - t_tile_start, 2)
        timings["total_s"] = total_s
        result = PageResult(
            document_id=document_id,
            pdf_page=insp.pdf_page,
            pdf_label=insp.pdf_label,
            printed_page=printed,
            page_width_pt=insp.width_pt,
            page_height_pt=insp.height_pt,
            page_rotation=insp.rotation,
            page_kind=insp.page_kind,
            is_large_page=insp.is_large_page,
            engine="paddleocr_vl_tiled",
            model_version="PaddleOCR-VL-0.9B+PP-DocLayoutV2",
            settings={"dpi": self.tile_dpi, "tiling": "2x2"},
            render_width=w,
            render_height=h,
            markdown=markdown,
            plain_text=plain,
            lines=all_lines,
            blocks=all_blocks,
            mean_confidence=None,
            language_profile="table",
            duration_s=total_s,
            timings=timings,
            warnings=["此頁為高密度 A3 表格，已自動啟用 2×2 切片辨識；交界行列請核對原表。"],
        )
        result.warnings = evaluate_page_qc(result)
        return result

    def _run_vlm_pass(
        self,
        page: fitz.Page,
        insp: PageInspection,
        document_id: str,
        dpi: int,
        max_side: int,
        t0: float,
        check_orientation: bool = True,
    ) -> PageResult:
        # Cap whole-page A3 render <= 1600px and A4 <= 1850px on <=10 GB GPUs, and cap tokens at 2048
        # so full-page Bills of Quantities / Final Account tables never hit ViT OOM or 300s HTML repetition loops.
        active_max_side = min(max_side, 1600) if (insp.is_large_page and max_side <= 2400) else max_side
        token_cap = 2048
        extra_warnings: list[str] = []
        timings: dict[str, float] = {}

        t_r = time.perf_counter()
        bgr, w, h = render_page_bgr(page, dpi=dpi, max_side=active_max_side)
        timings["render_s"] = round(time.perf_counter() - t_r, 3)

        t_ocr = time.perf_counter()
        try:
            blocks, lines, markdown = self._run_single_image(bgr, max_new_tokens=token_cap)
            timings["ocr_s"] = round(time.perf_counter() - t_ocr, 2)
        except Exception as exc:
            timings["ocr_failed_s"] = round(time.perf_counter() - t_ocr, 2)
            oom = _is_oom_error(exc)
            del exc
            self._clear_vram()
            if not oom or active_max_side <= 1400:
                raise
            t_retry = time.perf_counter()
            active_max_side = min(1400, max(1150, active_max_side - 450))
            bgr, w, h = render_page_bgr(page, dpi=min(dpi, 140), max_side=active_max_side)
            blocks, lines, markdown = self._run_single_image(bgr, max_new_tokens=1536)
            timings["oom_retry_s"] = round(time.perf_counter() - t_retry, 2)
            extra_warnings.append(f"此頁曾觸發 GPU 記憶體上限，已自動降解析度（max_side={active_max_side}）完成辨識，建議核對細節。")

        # Auto-orientation check only when a scanned page yields unexpectedly sparse text (< 40 non-ws chars)
        plain = "\n".join(ln.text for ln in lines)
        applied_rot = 0
        if check_orientation and len(re.sub(r"\s+", "", plain)) < 40:
            t_ori = time.perf_counter()
            rot_cw, ori_conf = self._detect_orientation_cw_needed(bgr)
            if rot_cw in (90, 180, 270) and ori_conf >= 0.85:
                rot_bgr = rotate_image_cw(bgr, rot_cw)
                r_blocks, r_lines, r_md = self._run_single_image(rot_bgr, max_new_tokens=token_cap)
                r_plain = "\n".join(ln.text for ln in r_lines)
                if len(re.sub(r"\s+", "", r_plain)) > len(re.sub(r"\s+", "", plain)):
                    for b in r_blocks:
                        b.bbox = inverse_rotate_bbox(b.bbox, rot_cw, w, h)
                    for ln in r_lines:
                        ln.bbox = inverse_rotate_bbox(ln.bbox, rot_cw, w, h)
                    blocks, lines, markdown, plain = r_blocks, r_lines, r_md, r_plain
                    applied_rot = rot_cw
                    extra_warnings.append(f"偵測到橫向／倒置掃描（信心 {ori_conf * 100:.0f}%），已自動旋轉 {rot_cw}° 校正並還原 PDF 座標。")
            timings["orient_s"] = round(time.perf_counter() - t_ori, 2)

        printed = _extract_printed_page(blocks, h)
        has_table = any(b.label == "table" or "<table" in b.content.lower() for b in blocks)
        uncovered_ink = (not insp.is_large_page) and has_uncovered_document_ink(bgr, blocks, markdown)
        total_s = round(time.perf_counter() - t0, 2)
        timings["total_s"] = total_s
        result = PageResult(
            document_id=document_id,
            pdf_page=insp.pdf_page,
            pdf_label=insp.pdf_label,
            printed_page=printed,
            page_width_pt=insp.width_pt,
            page_height_pt=insp.height_pt,
            page_rotation=insp.rotation,
            page_kind=insp.page_kind,
            is_large_page=insp.is_large_page,
            engine="paddleocr_vl",
            model_version="PaddleOCR-VL-0.9B+PP-DocLayoutV2",
            settings={
                "dpi": dpi,
                "max_side": active_max_side,
                "auto_rot_cw": applied_rot,
                "uncovered_ink_detected": uncovered_ink,
            },
            render_width=w,
            render_height=h,
            markdown=markdown,
            plain_text=plain,
            lines=lines,
            blocks=blocks,
            mean_confidence=None,
            language_profile=detect_language_profile(plain, has_table=has_table),
            duration_s=total_s,
            timings=timings,
            warnings=extra_warnings,
        )
        result.warnings = evaluate_page_qc(result)
        return result

    def process_page(
        self,
        page: fitz.Page,
        insp: PageInspection,
        document_id: str,
        auto_verify_flagged: bool = True,
        fast_verifier: "PaddleFastEngine | None" = None,
    ) -> PageResult:
        t0 = time.perf_counter()
        result = self._run_vlm_pass(page, insp, document_id, self.dpi, self.max_side, t0)

        if needs_screenshot_pass(result):
            return self._verify(page, insp, result, fast_verifier, t0)

        # Completeness safeguard: automatically retry dense A3 pages with 2x2 tiling
        if insp.is_large_page and not check_vlm_completeness(result):
            tiled = self._process_a3_tiled(page, insp, document_id, t0, prior_timings=result.timings)
            return self._verify(page, insp, tiled, fast_verifier, t0, auto_verify_flagged)

        # Handwritten invoice / receipt recovery: if PP-DocLayoutV2 skipped large paper ink body,
        # run 300 DPI line-by-line Fast OCR (~1.2s) and adopt it when it recovers substantial text.
        if (
            not insp.is_large_page
            and fast_verifier is not None
            and bool((result.settings or {}).get("uncovered_ink_detected"))
        ):
            t_rec = time.perf_counter()
            try:
                rec_res = fast_verifier.process_page(page, insp, document_id)
                rec_s = round(time.perf_counter() - t_rec, 2)
                orig_chars = len(re.sub(r"\s+", "", result.plain_text or ""))
                rec_chars = len(re.sub(r"\s+", "", rec_res.plain_text or ""))
                if rec_chars >= max(orig_chars + 40, 80):
                    rec_res.settings = dict(rec_res.settings or {})
                    rec_res.settings["invoice_ink_recovery"] = True
                    rec_res.timings = {
                        **result.timings,
                        "ink_recovery_s": rec_s,
                        "total_s": round(time.perf_counter() - t0, 2),
                    }
                    rec_res.duration_s = rec_res.timings["total_s"]
                    rec_res.warnings.insert(
                        0,
                        "此頁疑為手寫發票／單據或特殊表格（主版面引擎遺漏大面積墨跡），已自動改用高解析度逐行引擎補讀；手寫金額與項目請核對原頁。",
                    )
                    rec_res.warnings = list(dict.fromkeys(rec_res.warnings))
                    compare_pdf_text(rec_res, insp)
                    return rec_res
                result.timings["ink_recovery_check_s"] = rec_s
            except Exception:
                result.timings["ink_recovery_check_s"] = round(time.perf_counter() - t_rec, 2)

        # Targeted 300 DPI auto-verification ONLY on flagged A4 pages with malformed numbers/merged English
        if auto_verify_flagged and self.max_side >= 2000 and needs_high_dpi_recheck(result):
            hi_max_side = min(3000, max(self.max_side + 400, 2600))
            t_re = time.perf_counter()
            try:
                hi_res = self._run_vlm_pass(page, insp, document_id, dpi=300, max_side=hi_max_side, t0=t0, check_orientation=False)
                recheck_s = round(time.perf_counter() - t_re, 2)
                if len(hi_res.warnings) < len(result.warnings) and len(hi_res.plain_text) >= len(result.plain_text) * 0.85:
                    hi_res.timings = {**result.timings, "recheck_300dpi_s": recheck_s, "total_s": round(time.perf_counter() - t0, 2)}
                    hi_res.duration_s = hi_res.timings["total_s"]
                    hi_res.warnings.insert(0, "已自動以 300 DPI 高解析度重辨並改善異常格式，重要數字仍建議核對原頁。")
                    hi_res.warnings = list(dict.fromkeys(hi_res.warnings))
                    result = hi_res
                else:
                    result.timings["recheck_300dpi_s"] = recheck_s
            except Exception:
                result.timings["recheck_300dpi_s"] = round(time.perf_counter() - t_re, 2)

        return self._verify(page, insp, result, fast_verifier, t0, auto_verify_flagged)

    def _verify(self, page, insp, result, fast, started, auto=True):
        t_check = time.perf_counter()
        if needs_screenshot_pass(result) and fast is not None:
            # A chat screenshot can be one large "image" surrounded by readable browser chrome.
            try:
                recovered = fast.process_page(page, insp, result.document_id)
                body = [line.text for line in recovered.lines
                        if 0.12 < (line.bbox[1] + line.bbox[3]) / (2 * max(1, recovered.render_height)) < 0.94]
                if not recovered.error and any(re.search(r"[\w\u3400-\u9fff]{3}", s) for s in body):
                    recovered.printed_page = result.printed_page or recovered.printed_page
                    recovered.settings["screenshot_recovery"] = True
                    recovered.timings = dict(result.timings)
                    recovered.warnings.extend(result.warnings)
                    if not missing_body(result):
                        sx = recovered.render_width / max(1, result.render_width)
                        sy = recovered.render_height / max(1, result.render_height)
                        for line in result.lines:
                            if line.text and line.text not in recovered.plain_text:
                                x0, y0, x1, y1 = line.bbox
                                recovered.lines.append(TextLine(line.text, [x0*sx, y0*sy, x1*sx, y1*sy]))
                        recovered.plain_text = result.plain_text + "\n" + recovered.plain_text
                        recovered.markdown = result.markdown + "\n\n**〔截圖逐行補讀，可能重複〕**\n\n" + recovered.markdown
                    recovered.warnings.insert(0, "WhatsApp 截圖已逐行補讀，請核對訊息、數量、時間及發送者。")
                    result = recovered
                else:
                    result.warnings.append("WhatsApp 截圖未能確認訊息正文，請查原頁。")
                result.settings["screenshot_checked"] = True
            except Exception:
                result.warnings.append("WhatsApp 截圖補讀失敗，請查原頁。")
            result.timings["screenshot_s"] = round(time.perf_counter() - t_check, 2)
        elif auto and not missing_body(result):
            if (fast is not None and not result.is_large_page and
                    (needs_high_dpi_recheck(result) or
                     (not needs_reference(insp.native_text) and needs_reference(result.markdown)))):
                try:
                    ref = fast.process_page(page, insp, result.document_id)
                    assess(page, result)
                    # Save the primary result before the separate watchdog runs crops.
                    supplement(page, insp, result, fast, reference=ref, defer_column=True)
                    result.warnings.extend(cross_check_numbers(result.markdown, ref.plain_text))
                    result.settings["field_reference"] = "fast"
                except Exception:
                    result.warnings.append("逐行 OCR 交叉核對失敗，請查原頁。")
                    compare_pdf_text(result, insp)
            else:
                compare_pdf_text(result, insp)
            result.timings["crosscheck_s"] = round(time.perf_counter() - t_check, 2)
        result.duration_s = round(time.perf_counter() - started, 2)
        result.timings["total_s"] = result.duration_s
        return result

    def process_page_preset(
        self,
        page: fitz.Page,
        insp: PageInspection,
        document_id: str,
        preset: str = "vlm_300dpi",
        fast_verifier: "PaddleFastEngine | None" = None,
    ) -> PageResult:
        """Explicit single-page reprocessing preset triggered from Folio Review pane or CLI."""
        t0 = time.perf_counter()
        if preset == "vlm_tiled":
            res = self._process_a3_tiled(page, insp, document_id, t0)
            return self._verify(page, insp, res, fast_verifier, t0)
        if preset == "vlm_300dpi":
            res = self._run_vlm_pass(page, insp, document_id, dpi=300, max_side=min(3200, max(self.max_side, 2800)), t0=t0)
            return self._verify(page, insp, res, fast_verifier, t0)
        return self.process_page(page, insp, document_id, auto_verify_flagged=True, fast_verifier=fast_verifier)


def compare_pdf_text(result: PageResult, insp: PageInspection) -> None:
    if result.settings.get("screenshot_recovery"):
        return  # Browser chrome, timestamps and battery levels are not legal terms.
    if insp.native_text.strip() and not missing_body(result) and not result.settings.get("field_reference"):
        result.warnings.extend(cross_check_numbers(result.markdown, insp.native_text, "PDF 文字層"))
        result.settings["field_reference"] = "pdf"


class PaddleFastEngine:
    """Fast GPU OCR (~1.2s/page, 1.7 GB VRAM): PP-OCRv5_server_det + script-routed en/cjk recognition."""

    def __init__(self, device: str = "gpu:0", dpi: int = 300, large_page_limit: int = 3000) -> None:
        self.device = device
        self.dpi = dpi
        self.large_page_limit = large_page_limit
        self._cjk_ocr = None
        self._en_rec = None
        self.load_time_s: float = 0.0

    def ensure_loaded(self) -> None:
        if self._cjk_ocr is not None:
            return
        from paddleocr import PaddleOCR, TextRecognition

        t0 = time.perf_counter()
        self._cjk_ocr = PaddleOCR(
            device=self.device,
            text_detection_model_name="PP-OCRv5_server_det",
            text_recognition_model_name="PP-OCRv5_server_rec",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            text_recognition_batch_size=1,
        )
        self._en_rec = TextRecognition(
            device=self.device,
            model_name="en_PP-OCRv5_mobile_rec",
        )
        self.load_time_s = round(time.perf_counter() - t0, 2)

    def _clear_vram(self) -> None:
        try:
            import paddle
            if paddle.is_compiled_with_cuda():
                paddle.device.cuda.empty_cache()
        except Exception:
            pass

    def process_page(self, page: fitz.Page, insp: PageInspection, document_id: str) -> PageResult:
        self.ensure_loaded()
        t0 = time.perf_counter()
        t_r = time.perf_counter()
        bgr, w, h = render_page_bgr(page, dpi=self.dpi)
        render_s = round(time.perf_counter() - t_r, 3)

        t_det = time.perf_counter()
        if max(w, h) > 4000:
            res = self._cjk_ocr.predict(
                input=bgr,
                text_det_limit_side_len=self.large_page_limit,
                text_det_limit_type="max",
            )[0]
        else:
            res = self._cjk_ocr.predict(input=bgr)[0]
        det_cjk_s = round(time.perf_counter() - t_det, 2)

        data = res.json
        data = data.get("res", data)
        texts = [str(t) for t in data["rec_texts"]]
        boxes = np.asarray(data["rec_boxes"]).tolist()
        scores = [float(s) for s in data["rec_scores"]]

        t_en = time.perf_counter()
        # Re-recognize predominantly Latin lines with dedicated en_PP-OCRv5_mobile_rec to preserve English spacing!
        final_lines: list[TextLine] = []
        final_scores: list[float] = []
        for text, box, score in zip(texts, boxes, scores):
            x0, y0, x1, y1 = [float(v) for v in box]
            han = len(re.findall(r"[\u3400-\u9fff]", text))
            latin = len(re.findall(r"[A-Za-z]", text))
            chosen_text, chosen_score = text.strip(), score

            if han == 0 and (latin >= 4 or score < 0.85) and (x1 - x0) >= 20 and (y1 - y0) >= 10:
                ix0, iy0 = max(0, int(x0) - 2), max(0, int(y0) - 2)
                ix1, iy1 = min(w, int(x1) + 2), min(h, int(y1) + 2)
                crop = np.ascontiguousarray(bgr[iy0:iy1, ix0:ix1])
                if crop.size > 0:
                    try:
                        en_out = self._en_rec.predict(input=crop, batch_size=1)[0]
                        en_data = en_out.json.get("res", en_out.json)
                        en_txt = str(en_data.get("rec_text", "")).strip()
                        en_sc = float(en_data.get("rec_score", 0.0))
                        # Prefer English rec when it produces spaces or better confidence on Latin text
                        if en_txt and (en_sc >= score - 0.05 or en_txt.count(" ") > text.count(" ")):
                            chosen_text, chosen_score = en_txt, en_sc
                    except Exception:
                        pass

            if chosen_text:
                final_lines.append(TextLine(
                    text=chosen_text,
                    bbox=[round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                    confidence=round(chosen_score, 4),
                    script=_classify_script(chosen_text),
                ))
                final_scores.append(chosen_score)

        en_reroute_s = round(time.perf_counter() - t_en, 2)
        self._clear_vram()
        markdown = "\n\n".join(ln.text for ln in final_lines)
        plain = "\n".join(ln.text for ln in final_lines)
        mean_conf = round(sum(final_scores) / max(1, len(final_scores)), 4) if final_scores else None
        total_s = round(time.perf_counter() - t0, 2)

        result = PageResult(
            document_id=document_id,
            pdf_page=insp.pdf_page,
            pdf_label=insp.pdf_label,
            printed_page=None,
            page_width_pt=insp.width_pt,
            page_height_pt=insp.height_pt,
            page_rotation=insp.rotation,
            page_kind=insp.page_kind,
            is_large_page=insp.is_large_page,
            engine="paddle_fast_routed",
            model_version="PP-OCRv5_server_det+en_PP-OCRv5_mobile_rec+PP-OCRv5_server_rec",
            settings={"dpi": self.dpi, "large_page_limit": self.large_page_limit},
            render_width=w,
            render_height=h,
            markdown=markdown,
            plain_text=plain,
            lines=final_lines,
            blocks=[],
            mean_confidence=mean_conf,
            language_profile=detect_language_profile(plain),
            duration_s=total_s,
            timings={"render_s": render_s, "ocr_s": det_cjk_s, "en_route_s": en_reroute_s, "total_s": total_s},
        )
        result.warnings = evaluate_page_qc(result)
        return result


def build_native_page_result(page: fitz.Page, insp: PageInspection, document_id: str) -> PageResult:
    """Build a PageResult directly from a trustworthy native digital PDF page (no OCR)."""
    t0 = time.perf_counter()
    markdown, raw_lines = extract_native_blocks(page)
    lines = [
        TextLine(text=item["text"], bbox=item["bbox"], confidence=1.0, script=_classify_script(item["text"]))
        for item in raw_lines
    ]
    plain = "\n".join(ln.text for ln in lines)
    result = PageResult(
        document_id=document_id,
        pdf_page=insp.pdf_page,
        pdf_label=insp.pdf_label,
        printed_page=insp.pdf_label if insp.pdf_label != str(insp.pdf_page) else None,
        page_width_pt=insp.width_pt,
        page_height_pt=insp.height_pt,
        page_rotation=insp.rotation,
        page_kind=insp.page_kind,
        is_large_page=insp.is_large_page,
        engine="native_pymupdf",
        model_version=f"PyMuPDF-{fitz.__version__}",
        settings={},
        render_width=int(round(insp.width_pt)),
        render_height=int(round(insp.height_pt)),
        markdown=markdown,
        plain_text=plain,
        lines=lines,
        blocks=[],
        mean_confidence=1.0,
        language_profile=detect_language_profile(plain),
        duration_s=round(time.perf_counter() - t0, 3),
    )
    result.warnings = evaluate_page_qc(result)
    return result
