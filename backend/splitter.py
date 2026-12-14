"""Lossless PDF TOC inspector, bookmark splitter, and surgical page-range extractor.

Designed for the hybrid legal workflow:
1. Search the full bundle using Folio's Searchable PDF or local .md index to pinpoint contentious pages.
2. Losslessly extract just those pages (or split by TOC bookmarks) into compact original-quality PDFs
   for direct visual inspection or deep reading in Gemini — zero OCR degradation, zero hallucination.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pymupdf as fitz

from .outputs import free_path, label_subset, new_output, publish_text


@dataclass
class TocSection:
    index: int
    level: int
    title: str
    start_page: int  # 1-based physical PDF page
    end_page: int  # 1-based inclusive physical PDF page
    page_count: int
    start_label: str
    end_label: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_slug(title: str, max_len: int = 64) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title).strip()
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._-")
    if not cleaned:
        cleaned = "Section"
    return cleaned[:max_len].rstrip("._-")


def parse_page_list(spec: str, total_pages: int) -> list[int]:
    """Parse '1, 10, 22, 83-106, 113' into deduplicated 1-based pages preserving user order."""
    if not spec or not spec.strip():
        raise ValueError("Specify at least one page or page range (e.g. '22, 30, 83-106').")
    if spec.strip().lower() == "all":
        return list(range(1, total_pages + 1))

    ordered: list[int] = []
    seen: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_str, b_str = part.split("-", 1)
            lo, hi = int(a_str.strip()), int(b_str.strip())
            if lo > hi:
                lo, hi = hi, lo
            for p in range(max(1, lo), min(total_pages, hi) + 1):
                if p not in seen:
                    seen.add(p)
                    ordered.append(p)
        else:
            p = int(part)
            if 1 <= p <= total_pages and p not in seen:
                seen.add(p)
                ordered.append(p)

    if not ordered:
        raise ValueError(f"No valid pages in range 1..{total_pages} for '{spec}'.")
    return ordered


def inspect_toc(pdf_path: Path, max_level: int | None = None) -> list[TocSection]:
    """Read embedded PDF bookmarks and compute non-overlapping physical & printed page ranges."""
    with fitz.open(str(pdf_path)) as doc:
        total = len(doc)
        raw_toc = doc.get_toc(simple=True) or []
        if not raw_toc:
            return []

        filtered = [
            (int(level), str(title).strip(), int(page))
            for level, title, page in raw_toc
            if 1 <= int(page) <= total and (max_level is None or int(level) <= max_level)
        ]
        if not filtered:
            return []

        sections: list[TocSection] = []
        for idx, (level, title, start_page) in enumerate(filtered):
            # End page extends until the next entry at the same or higher (smaller number) level
            end_page = total
            for next_level, _, next_page in filtered[idx + 1 :]:
                if next_level <= level and next_page >= start_page:
                    end_page = max(start_page, next_page - 1)
                    break
                if next_level > level:
                    continue
            # Also cap at next entry if two siblings start on the same page
            if idx + 1 < len(filtered):
                next_lvl, _, next_pg = filtered[idx + 1]
                if next_lvl <= level and next_pg == start_page:
                    end_page = start_page

            start_lbl = doc[start_page - 1].get_label() or str(start_page)
            end_lbl = doc[end_page - 1].get_label() or str(end_page)
            sections.append(
                TocSection(
                    index=idx + 1,
                    level=level,
                    title=title or f"Section {idx + 1}",
                    start_page=start_page,
                    end_page=end_page,
                    page_count=end_page - start_page + 1,
                    start_label=start_lbl,
                    end_label=end_lbl,
                )
            )
        return sections


def extract_pdf_pages(
    source_pdf: Path,
    pages_spec: str | list[int],
    output_pdf: Path,
) -> dict[str, Any]:
    """Losslessly extract selected pages from source_pdf into a compact PDF ready for Gemini/review."""
    src_resolved = Path(source_pdf).resolve()
    out_resolved = Path(output_pdf).resolve()
    if src_resolved == out_resolved:
        raise ValueError("Refusing to overwrite the original PDF.")

    out_resolved.parent.mkdir(parents=True, exist_ok=True)
    out_resolved = free_path(out_resolved)

    with fitz.open(str(src_resolved)) as src:
        total = len(src)
        pages = (
            parse_page_list(pages_spec, total)
            if isinstance(pages_spec, str)
            else [p for p in pages_spec if 1 <= p <= total]
        )
        if not pages:
            raise ValueError("No valid pages to extract.")

        out_doc = fitz.open()
        labels_extracted: list[str] = []
        try:
            for p in pages:
                out_doc.insert_pdf(src, from_page=p - 1, to_page=p - 1)
                labels_extracted.append(src[p - 1].get_label() or str(p))
            label_subset(src, out_doc, pages)
            with new_output(out_resolved) as tmp_pdf:
                out_doc.save(str(tmp_pdf), garbage=3, deflate=True)
        finally:
            out_doc.close()

    return {
        "source_pdf": str(src_resolved),
        "output_pdf": str(out_resolved),
        "pages": pages,
        "page_count": len(pages),
        "labels": labels_extracted,
        "size_bytes": out_resolved.stat().st_size,
    }


def split_pdf_by_bookmarks(
    source_pdf: Path,
    output_dir: Path,
    max_level: int | None = None,
    leaf_only: bool = True,
) -> dict[str, Any]:
    """Split a large bundle into lossless per-document PDFs using embedded TOC bookmarks.

    When leaf_only=True, parent grouping headers (e.g. 'I. PLEADINGS') that immediately contain
    child documents are skipped as separate PDFs so pages are not duplicated unnecessarily.
    """
    src_resolved = Path(source_pdf).resolve()
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    sections = inspect_toc(src_resolved, max_level=max_level)
    if not sections:
        raise ValueError("This PDF contains no embedded TOC bookmarks to split by.")

    # Identify leaf sections (sections not immediately followed by a deeper child starting within their range)
    chosen: list[TocSection] = []
    if leaf_only:
        for i, sec in enumerate(sections):
            has_child = (
                i + 1 < len(sections)
                and sections[i + 1].level > sec.level
                and sections[i + 1].start_page <= sec.end_page
            )
            if not has_child:
                chosen.append(sec)
    else:
        chosen = sections

    files_written: list[dict[str, Any]] = []
    index_lines = [
        f"# {src_resolved.stem} — Bookmark Split Index",
        "",
        "| # | Document | Physical PDF Pages | Printed Bundle Pages | Pages | File | Size (MB) |",
        "|---:|---|---|---|---:|---|---:|",
    ]

    with fitz.open(str(src_resolved)) as src:
        for seq, sec in enumerate(chosen, 1):
            slug = _safe_slug(sec.title)
            fname = f"{seq:03d}_p{sec.start_page:04d}-{sec.end_page:04d}_{slug}.pdf"
            out_path = free_path(out_dir / fname)
            fname = out_path.name
            part = fitz.open()
            try:
                part.insert_pdf(src, from_page=sec.start_page - 1, to_page=sec.end_page - 1)
                label_subset(src, part, range(sec.start_page, sec.end_page + 1))
                with new_output(out_path) as tmp_path:
                    part.save(str(tmp_path), garbage=3, deflate=True)
            finally:
                part.close()

            size_b = out_path.stat().st_size
            files_written.append({
                "seq": seq,
                "title": sec.title,
                "start_page": sec.start_page,
                "end_page": sec.end_page,
                "start_label": sec.start_label,
                "end_label": sec.end_label,
                "page_count": sec.page_count,
                "filename": fname,
                "path": str(out_path),
                "size_bytes": size_b,
            })
            safe_title = sec.title.replace("|", "\\|")
            pdf_rng = f"{sec.start_page}" if sec.start_page == sec.end_page else f"{sec.start_page}–{sec.end_page}"
            lbl_rng = f"{sec.start_label}" if sec.start_label == sec.end_label else f"{sec.start_label}–{sec.end_label}"
            index_lines.append(
                f"| {seq} | {safe_title} | {pdf_rng} | {lbl_rng} | {sec.page_count} | `{fname}` | {size_b / 1048576:.2f} |"
            )

    index_path = free_path(out_dir / "TOC_Index.md")
    publish_text(index_path, "\n".join(index_lines) + "\n")
    return {
        "source_pdf": str(src_resolved),
        "output_dir": str(out_dir),
        "index_md": str(index_path),
        "count": len(files_written),
        "files": files_written,
    }
