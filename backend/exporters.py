"""Dual exporters consuming unified PageResult records:
1. Lossless Searchable PDF (.pdf) — preserves original images, vector graphics, TOC bookmarks, and page labels.
2. AI-ready, Folio-review-compatible Markdown (.md).
"""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Callable

import pymupdf as fitz

from .outputs import free_path, label_subset, new_output, publish_text
from .corrections import recovery_stamp
from .coverage import alternative, export_text
from .regions import PROBE
from .qc import missing_body, review_warnings
from .visual import visual_markdown
from .schema import PageResult, TextLine
from .splitter import _safe_slug, inspect_toc

ENGINE_DISPLAY = {
    "native_pymupdf": "PDF text layer",
    "paddleocr_vl": "PaddleOCR-VL",
    "paddleocr_vl_tiled": "PaddleOCR-VL (Tiled)",
    "paddle_fast_routed": "PaddleOCR Fast (EN/CJK)",
    "error": "Error",
}


def _is_pure_ascii(text: str) -> bool:
    return all(32 <= ord(ch) <= 126 for ch in text)


def _insert_invisible_line(page: fitz.Page, shape: fitz.Shape, line: TextLine, sx: float, sy: float) -> None:
    text = re.sub(r"\s+", " ", line.text).strip()
    if not text:
        return

    x0, y0, x1, y1 = [float(v) for v in line.bbox]
    # Map rendered pixel coordinates back to PDF page coordinates and clamp inside page.rect
    px0 = max(page.rect.x0 + 0.5, min(page.rect.x1 - 1.0, page.rect.x0 + x0 * sx))
    px1 = max(px0 + 1.0, min(page.rect.x1 - 0.5, page.rect.x0 + x1 * sx))
    py0 = max(page.rect.y0 + 0.5, min(page.rect.y1 - 1.0, page.rect.y0 + y0 * sy))
    py1 = max(py0 + 1.0, min(page.rect.y1 - 0.5, page.rect.y0 + y1 * sy))

    width = px1 - px0
    height = py1 - py0
    if width <= 0.5 or height <= 0.5:
        return

    fontname = "helv" if _is_pure_ascii(text) else "china-t"
    fontsize = max(min(height * 0.82, 48.0), 1.5)
    text_width = fitz.get_text_length(text, fontname=fontname, fontsize=fontsize)
    if text_width <= 0:
        return

    # Horizontal scaling keeps text aligned strictly inside [px0, px1] so nothing clips off page edge
    scale_x = width / text_width
    if scale_x > 3.5:
        scale_x = 1.0
    elif scale_x < 0.05:
        fontsize = max(1.0, fontsize * (scale_x / 0.1))
        text_width = fitz.get_text_length(text, fontname=fontname, fontsize=fontsize)
        scale_x = min(1.0, width / max(0.1, text_width))

    baseline = fitz.Point(px0, py1 - height * 0.16)
    shape.insert_text(
        baseline,
        text,
        fontname=fontname,
        fontsize=fontsize,
        render_mode=3,  # Invisible searchable text layer
        morph=(baseline, fitz.Matrix(scale_x, 1.0)),
    )


def export_searchable_pdf(
    source_pdf: Path,
    results: list[PageResult],
    output_pdf: Path,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Create a non-destructive searchable PDF preserving original visuals, bookmarks, and page labels."""
    src_resolved = source_pdf.resolve()
    out_resolved = output_pdf.resolve()
    if src_resolved == out_resolved:
        raise ValueError("Refusing to overwrite the original PDF. Choose a different output filename.")

    output_pdf = free_path(output_pdf)
    by_page = {r.pdf_page: r for r in results}
    ordered_pages = sorted(by_page.keys())

    with fitz.open(str(source_pdf)) as src:
        is_full_doc = ordered_pages == list(range(1, len(src) + 1))

        if is_full_doc:
            out_doc = fitz.open(str(source_pdf))
            page_map = [(p, p - 1) for p in ordered_pages]
        else:
            out_doc = fitz.open()
            for p in ordered_pages:
                out_doc.insert_pdf(src, from_page=p - 1, to_page=p - 1)
            label_subset(src, out_doc, ordered_pages)
            page_map = [(p, idx) for idx, p in enumerate(ordered_pages)]

        try:
            total = len(page_map)
            for step, (pdf_page_num, out_idx) in enumerate(page_map, 1):
                res = by_page[pdf_page_num]
                page = out_doc[out_idx]

                # Leave genuine native digital pages untouched!
                if res.engine != "native_pymupdf" and not res.error:
                    # A scan may also contain visible digital stamps, labels, links or pending
                    # redactions. In ambiguous cases retain the old layer and only add invisible text.
                    traces = page.get_texttrace() if res.page_kind == "scan_with_hidden_ocr" else []
                    if (traces and all(span["type"] == 3 for span in traces)
                            and not page.annot_xrefs() and not page.get_links() and not page.rotation):
                        before = page.get_pixmap().digest
                        page.add_redact_annot(page.rect, fill=None)
                        page.apply_redactions(
                            images=fitz.PDF_REDACT_IMAGE_NONE,
                            graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                            text=fitz.PDF_REDACT_TEXT_REMOVE,
                        )

                        if page.get_pixmap().digest != before:
                            raise ValueError(f"Visible change on PDF page {pdf_page_num}. Export stopped.")

                    if res.lines:
                        sx = page.rect.width / max(1, res.render_width)
                        sy = page.rect.height / max(1, res.render_height)
                        shape = page.new_shape()
                        for line in res.lines:
                            text = export_text(res, line.text)
                            if text != line.text:
                                line = replace(line, text=text.replace("〔異常長串，請查原頁〕", " "))
                            _insert_invisible_line(page, shape, line, sx, sy)
                        shape.commit()

                if progress_cb:
                    progress_cb(step, total)

            # Save compactly without re-encoding original images; preserves TOC & page labels automatically on full doc
            with new_output(output_pdf) as tmp_pdf:
                out_doc.save(str(tmp_pdf), garbage=3, deflate=True)
        finally:
            out_doc.close()

    return output_pdf


def export_markdown(
    source_pdf: Path,
    binding: dict,
    results: list[PageResult],
    output_md: Path,
) -> Path:
    """Export AI-ready Markdown compatible with Folio's bound working-draft reviewer."""
    results_sorted = sorted(results, key=lambda r: r.pdf_page)
    is_full_doc = len(results_sorted) == binding["page_count"] and [
        r.pdf_page for r in results_sorted
    ] == list(range(1, binding["page_count"] + 1))

    uri = source_pdf.resolve().as_uri()
    sections: list[str] = []
    flagged: list[int] = []
    recovery_stamps: list[str] = []

    for r in results_sorted:
        label = r.pdf_label or str(r.pdf_page)
        heading = f"## PDF page {r.pdf_page}" + (f" · {label}" if label != str(r.pdf_page) else "")
        method = ENGINE_DISPLAY.get(r.engine, r.engine)
        note_parts = review_warnings(r)
        if note_parts:
            flagged.append(r.pdf_page)

        meta_lines = [f"Extraction: {method} · Unreviewed"]
        parts = [heading, "\n".join(meta_lines)]
        if note_parts:
            parts.append("> " + " ".join(note_parts))

        page_ref = f'<a id="pdf-{r.pdf_page}"></a> [查看原頁]({uri}#page={r.pdf_page})'
        if r.printed_page:
            page_ref += f" · Printed page: `{r.printed_page}`"
        parts.append(page_ref)

        candidate = alternative(r)
        if candidate:
            # Indent every line as literal text, including anything resembling a draft marker.
            parts.append("<!-- folio-reading -->\n**快速補讀候選（未核對，非正文）**\n\n"
                         + "\n".join("    " + line for line in candidate.splitlines())
                         + "\n<!-- /folio-reading -->")
        body = export_text(r, r.markdown or "").strip()
        if not body:
            body = "〔未能辨認文字，請查原頁。〕"
        parts.append(body)
        visual = r.settings.get("visual")
        if visual:
            selected = {item.pdf_page for item in results_sorted}
            parts.append(visual_markdown({**visual,"similar":[n for n in visual["similar"] if n in selected]}))

        section_text = "\n\n".join(parts)
        if is_full_doc:
            if (PROBE in candidate and not r.error and not visual and r.engine.startswith("paddleocr_vl")
                    and binding.get("sha256") and not binding.get("legacy_origin")
                    and PROBE in r.settings.get("coverage", {}).get("region_report", "")):
                recovery_stamps.append(recovery_stamp(binding["sha256"], r.pdf_page, section_text))
            sections.append(f"<!-- folio-page -->\n{section_text}")
        else:
            sections.append(section_text)

    title = source_pdf.stem
    header_lines = [f"# {title}", ""]
    if is_full_doc:
        header_lines.append(binding["folio_binding"])
        if binding.get("sha256"):
            header_lines.append(f"<!-- folio-sha256 {binding['sha256']} -->")
        if binding.get("legacy_origin"):
            header_lines.append("<!-- folio-legacy-checkpoint -->")
        header_lines.extend(recovery_stamps)
        header_lines.append("")
    header_lines.append(f"Source: {source_pdf.name}  ")
    header_lines.append(f"PDF pages: {len(results_sorted)} / {binding['page_count']}  ")
    header_lines.append(f"[覆核提示頁索引](#review-index)（{len(flagged):,} 頁有提示；提示未涵蓋所有錯誤，重要金額、日期及條款請核對原件）")

    # Embed Master Table of Contents from PDF bookmarks above <!-- folio-page --> markers (AI navigation map!)
    toc_sections = inspect_toc(source_pdf)
    if toc_sections:
        page_set = {r.pdf_page for r in results_sorted}
        toc_lines = [
            "",
            "## 文件總目錄（依原 PDF 書籤）",
            "",
            "| 文件名稱 | 實體 PDF 頁碼 | 印刷文件冊頁碼 | 頁數 |",
            "|---|---|---|---:|",
        ]
        for sec in toc_sections:
            indent = "　" * max(0, sec.level - 1)
            safe_t = sec.title.replace("|", "\\|")
            pdf_rng = f"{sec.start_page}" if sec.start_page == sec.end_page else f"{sec.start_page}–{sec.end_page}"
            lbl_rng = f"{sec.start_label}" if sec.start_label == sec.end_label else f"{sec.start_label}–{sec.end_label}"
            link_cell = f"[{pdf_rng}](#pdf-{sec.start_page})" if sec.start_page in page_set else pdf_rng
            toc_lines.append(f"| {indent}{safe_t} | {link_cell} | {lbl_rng} | {sec.page_count} |")
        header_lines.extend(toc_lines)

    index_lines = []
    for title, group in (
        ("疑似漏段", [r.pdf_page for r in results_sorted if any("疑似漏段" in w for w in r.warnings)]),
        ("局部影像待核", [r.pdf_page for r in results_sorted if r.settings.get("coverage", {}).get("regions")]),
        ("末欄金額有異文", [r.pdf_page for r in results_sorted if any("末欄金額有異文" in w for w in r.warnings)]),
        ("異常長串或疑似虛構文字", [r.pdf_page for r in results_sorted
                            if any("異常長串" in w or "疑似虛構文字" in w for w in r.warnings)]),
        ("手寫／選項覆核", [r.pdf_page for r in results_sorted if any("手寫／選項覆核" in w for w in r.warnings)]),
        ("疑似劃線刪改", [r.pdf_page for r in results_sorted if r.settings.get("visual",{}).get("edits")]),
        ("圖像補讀", [r.pdf_page for r in results_sorted if r.settings.get("visual")]),
        ("未能辨認正文", [r.pdf_page for r in results_sorted if missing_body(r)]),
        ("WhatsApp 截圖", [r.pdf_page for r in results_sorted if any("WhatsApp" in w for w in review_warnings(r))]),
    ):
        if group:
            index_lines.append(f"### {title}（{len(group)} 頁）")
            for i in range(0, len(group), 20):
                index_lines.append(" · ".join(f"[{p}](#pdf-{p})" for p in group[i:i+20]))
    if flagged:
        index_lines.append("### 全部待覆核提示頁")
    for i in range(0, len(flagged), 20):
        index_lines.append(" · ".join(f"[{p}](#pdf-{p})" for p in flagged[i : i + 20]))
    index_body = "\n\n".join(index_lines) if index_lines else "目前沒有自動標記的覆核提示頁。"

    end_marker = "\n<!-- folio-pages-end -->\n\n" if is_full_doc else "\n\n---\n\n"
    full_md = (
        "\n".join(header_lines)
        + "\n\n---\n\n"
        + "\n\n---\n\n".join(sections)
        + end_marker
        + '<a id="review-index"></a>\n\n## 覆核提示頁索引\n\n'
        + index_body
        + "\n"
    )
    output_md = free_path(output_md)
    publish_text(output_md, full_md)
    return output_md


def export_case_brief_template(
    source_pdf: Path,
    binding: dict,
    results: list[PageResult],
    output_brief: Path,
    md_filename: str | None = None,
) -> Path:
    """Create a starter AI Case Brief & Ground Rules template alongside Folio.md (never overwrites user edits)."""
    if output_brief.exists():
        return output_brief
    flagged_count = sum(1 for r in results if r.warnings)
    md_ref = md_filename or f"{source_pdf.stem} - Folio.md"
    content = f"""# Case Brief & AI Ground Rules

- **Court / Action No.:** [Fill in Action No.]
- **Acting for:** [Plaintiff / Defendant / Third Party]
- **Stage / Task:** [e.g. Full case overview, Chronology, List of Issues, Cross-examination gaps, Quantum audit]
- **Background (3–5 lines):** [Brief summary of core dispute and key relief sought]
- **Source Bundle:** `{source_pdf.name}` ({binding.get('page_count', len(results))} physical PDF pages; {flagged_count} pages carry `> ` review warnings)
- **Working Transcript:** `{md_ref}`

---

## Ground Rules for Reading `{md_ref}`

1. **Map & working transcript, NOT infallible primary evidence:** Treat `{md_ref}` as a full-bundle index and working transcript. Never treat OCR text as authoritative for final monetary figures, dates, percentages, handwritten invoices/receipts, dense A3 engineering tables, or visual evidence (photos/drawings).
2. **Dual page citations required:** Every factual point must cite BOTH physical PDF page and printed bundle page, e.g. `[PDF P.22 / Bundle P.15]`. Never substitute one for the other.
3. **Respect all `> ` review warnings.** Verify flagged pages against the PDF before relying on figures or exact wording. Treat sections labelled 快速補讀候選 as unverified alternative readings. Never combine their contents with the transcript or quote them as evidence.
4. **No guessing or silent fixing:** Never infer missing text, silently reconcile conflicting amounts/dates, or assume OCR typos. Quote conflicts explicitly with page citations.
5. **Distinguish evidentiary weight:** Clearly separate (a) pleaded allegations, (b) witness assertions, and (c) contemporaneous documentary evidence.
6. **Request original PDF pages on demand:** Whenever you need to visually inspect original pages (key pleadings/orders, disputed clauses, financial calculations, handwritten invoices/receipts, dense tables, photos, or drawings) to verify accuracy, end your response with a single copy-pasteable line of **physical PDF page numbers** formatted for Folio's **Extract .pdf for Gemini** tool:

```text
Folio Extract Pages: 22, 30, 86-96, 366-370
```
"""
    publish_text(output_brief, content)
    return output_brief


def split_markdown_by_bookmarks(
    source_pdf: Path,
    binding: dict,
    results: list[PageResult],
    output_dir: Path,
    max_level: int | None = None,
) -> dict:
    """Split converted Markdown pages into per-bookmark .md files for targeted AI chats."""
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sections = inspect_toc(source_pdf, max_level=max_level)
    if not sections:
        raise ValueError("No embedded PDF bookmarks found for Markdown splitting.")

    by_page = {r.pdf_page: r for r in results}
    leaf_sections = []
    for i, sec in enumerate(sections):
        has_child = (
            i + 1 < len(sections)
            and sections[i + 1].level > sec.level
            and sections[i + 1].start_page <= sec.end_page
        )
        if not has_child:
            leaf_sections.append(sec)

    written = []
    for seq, sec in enumerate(leaf_sections, 1):
        sec_results = [by_page[p] for p in range(sec.start_page, sec.end_page + 1) if p in by_page]
        if not sec_results:
            continue
        fname = f"{seq:03d}_p{sec.start_page:04d}-{sec.end_page:04d}_{_safe_slug(sec.title)}.md"
        out_path = out_dir / fname
        out_path = export_markdown(source_pdf=source_pdf, binding=binding, results=sec_results, output_md=out_path)
        written.append({
            "seq": seq,
            "title": sec.title,
            "start_page": sec.start_page,
            "end_page": sec.end_page,
            "filename": out_path.name,
            "path": str(out_path),
        })
    return {"output_dir": str(out_dir), "count": len(written), "files": written}
