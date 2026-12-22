"""Check a handover against a PDF and optionally validate a reviewer's progress log."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from zipfile import ZipFile

import pymupdf as fitz

from .checkpoint import file_sha256


def check_source(pdf: Path, manifest: dict) -> dict:
    with fitz.open(pdf) as doc:
        labels = [page.get_label() or str(page.number + 1) for page in doc]
    old = manifest["labels"]
    if manifest["page_count"] != len(old):
        raise ValueError("Invalid original label count")
    changed = [n for n, (a, b) in enumerate(zip(old, labels), 1) if a != b]
    return {
        "same_pdf": file_sha256(pdf) == manifest["sha256"] and labels == old,
        "expected_pages": len(old), "actual_pages": len(labels),
        "changed_labels": [{"pdf_page": n, "expected": old[n-1], "actual": labels[n-1]} for n in changed],
    }


def check_progress(template: str, review: str, count: int) -> dict:
    """Check consistency only. An assertion of full review cannot prove inspection."""
    original, saved = template.splitlines(), review.splitlines()
    if len(original) != count or len(saved) != count:
        raise ValueError("Missing or extra review rows")
    totals = Counter()
    pending = []
    for n, (first, second) in enumerate(zip(original, saved), 1):
        item, row = json.loads(first), json.loads(second)
        if item["pdf_page"] != n or any(row.get(k) != item[k] for k in ("pdf_page", "label", "priority", "image")):
            raise ValueError(f"Review page or source reference changed at row {n}")
        status = row.get("status")
        if status not in ("pending", "text", "partial", "full", "unreadable"):
            raise ValueError(f"Unknown status at PDF page {n}")
        if status in ("full", "partial") and not all(
                isinstance(row.get(k), str) and row[k].strip() for k in ("source", "scope", "observation")):
            raise ValueError(f"Missing visual review details at PDF page {n}")
        totals[status] += 1
        if item["priority"] == "P1" and status != "full":
            pending.append(n)
    return {"reported_status": dict(totals), "p1_without_full_review": pending}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("handover", type=Path, help="Original v0.9 ZIP or extracted folder")
    parser.add_argument("--log", type=Path, help="Separate working copy of 06 Review log.jsonl")
    args = parser.parse_args()
    if args.handover.is_dir():
        manifest = (args.handover / "05 Source.json").read_text(encoding="utf8")
        template = (args.handover / "06 Review log.jsonl").read_text(encoding="utf8")
    else:
        with ZipFile(args.handover) as archive:
            manifest = archive.read("05 Source.json").decode()
            template = archive.read("06 Review log.jsonl").decode()
    report = check_source(args.pdf, json.loads(manifest))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["same_pdf"]:
        raise SystemExit("PDF version mismatch. Check the original before using page references.")
    if args.log:
        result = check_progress(template, args.log.read_text(encoding="utf-8-sig"), report["expected_pages"])
        print("Reported coverage (self-reported only)", result["reported_status"])
        remaining = result["p1_without_full_review"]
        print("P1 without full review", len(remaining), remaining)


if __name__ == "__main__":
    main()
