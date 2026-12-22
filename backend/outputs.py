"""Publish complete files without replacing an earlier export, even on a race."""
from __future__ import annotations

import hashlib
import os
import tempfile
from contextlib import contextmanager
from itertools import count
from pathlib import Path

import pymupdf as fitz


def page_range(pages: list[int]) -> str:
    runs = []
    for p in pages:
        if runs and p == runs[-1][1] + 1:
            runs[-1][1] = p
        else:
            runs.append([p, p])
    label = ",".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)
    if len(label) > 44:
        key = hashlib.sha256(label.encode()).hexdigest()[:10]
        return f"{pages[0]}..{pages[-1]}, {len(pages)} pages {key}"
    return label


def free_path(path: Path) -> Path:
    for i in count(1):
        candidate = path if i == 1 else path.with_name(f"{path.stem} (v{i}){path.suffix}")
        if not candidate.exists():
            return candidate


def export_stem(folder: Path, stem: str, results, total: int, partial: bool) -> str:
    pages = sorted(r.pdf_page for r in results)
    if partial or any(r.error for r in results):
        stem += f" (INCOMPLETE p{page_range(pages)})"
    elif len(pages) != total:
        stem += f" (p{page_range(pages)})"
    for i in count(1):
        name = stem if i == 1 else f"{stem} (v{i})"
        if not any((folder / f"{name} - {suffix}").exists() for suffix in
                   ("Folio.md", "Searchable.pdf", "Case Brief (AI Ground Rules).md",
                    "AI Handover.zip", "AI Transcript.md")):
            return name


@contextmanager
def new_output(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as handle:
        temp = Path(handle.name)
    try:
        yield temp
        if os.name == "nt":
            temp.rename(path)  # Windows refuses an existing destination.
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def publish_text(path: Path, text: str) -> None:
    with new_output(path) as temp:
        temp.write_text(text, encoding="utf-8", newline="\n")


def label_subset(src: fitz.Document, out: fitz.Document, pages) -> None:
    """Keep the original physical reference even without an explicit source label."""
    out.set_page_labels([{"startpage": i, "prefix": src[p - 1].get_label() or str(p),
                          "style": "", "firstpagenum": 1} for i, p in enumerate(pages)])
