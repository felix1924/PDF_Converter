"""Versioned per-page checkpoint store with atomic writes and compatibility validation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

import pymupdf as fitz

from . import SCHEMA_VERSION
from .schema import PageResult
from .qc import needs_screenshot_pass, review_warnings


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compute_pdf_binding(pdf_path: Path) -> dict[str, Any]:
    """Compute document binding compatible with Folio's `folio-draft-v1` header."""
    size = pdf_path.stat().st_size
    mtime_ns = pdf_path.stat().st_mtime_ns
    digest = file_sha256(pdf_path)
    with fitz.open(str(pdf_path)) as doc:
        page_count = len(doc)
        raw_id = doc.xref_get_key(-1, "ID")[1]
        ids = re.findall(r"<([A-Fa-f0-9]{32})>", raw_id)
        if not ids or int(ids[0], 16) == 0:
            with pdf_path.open("rb") as stream:
                ids = [hashlib.md5(stream.read(1024), usedforsecurity=False).hexdigest()]
        ids = list(dict.fromkeys(v.lower() for v in ids if int(v, 16)))
    doc_id = hashlib.sha256(f"{size}:{'/'.join(ids)}".encode("utf-8")).hexdigest()[:16]
    return {
        "document_id": doc_id,
        "source": str(pdf_path.resolve()),
        "filename": pdf_path.name,
        "size": size,
        "sha256": digest,
        "mtime_ns": mtime_ns,
        "page_count": page_count,
        "pdf_ids": ids,
        "folio_binding": f"<!-- folio-draft-v1 {size} {'/'.join(ids)} -->",
    }


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as tmp:
        tmp_path = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            tmp_path.replace(path)
        finally:
            tmp.close()
            tmp_path.unlink(missing_ok=True)


class CheckpointStore:
    """Stores per-page JSON results with engine/settings compatibility checks."""

    def __init__(self, job_dir: Path, binding: dict[str, Any], mode: str, settings: dict[str, Any]):
        self.job_dir = Path(job_dir)
        self.pages_dir = self.job_dir / "pages"
        self.manifest_path = self.job_dir / "manifest.json"
        self.error_log_path = self.job_dir / "errors.jsonl"
        self.timing_log_path = self.job_dir / "timing.jsonl"
        self.binding = binding
        self.mode = mode
        self.settings = settings
        self.job_dir.mkdir(parents=True, exist_ok=True)
        self.pages_dir.mkdir(parents=True, exist_ok=True)
        self._init_or_validate_manifest()

    def _init_or_validate_manifest(self) -> None:
        expected_doc = {
            "document_id": self.binding["document_id"],
            "size": self.binding["size"],
            "page_count": self.binding["page_count"],
            "pdf_ids": self.binding["pdf_ids"],
        }
        if self.manifest_path.exists():
            existing = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            existing_doc = {
                "document_id": existing["binding"]["document_id"],
                "size": existing["binding"]["size"],
                "page_count": existing["binding"]["page_count"],
                "pdf_ids": existing["binding"]["pdf_ids"],
            }
            saved_hash = existing["binding"].get("sha256")
            if existing_doc != expected_doc or (saved_hash and saved_hash != self.binding.get("sha256")):
                raise RuntimeError(
                    f"Checkpoint folder {self.job_dir} belongs to a different PDF. Choose a new output/job folder."
                )
            if not saved_hash and self.binding.get("sha256"):
                # Legacy checkpoints predate hashing. Pin subsequent reuse to this version.
                existing["binding"]["sha256"] = self.binding["sha256"]
                existing["binding"]["legacy_origin"] = True
                atomic_write_text(self.manifest_path, json.dumps(existing, ensure_ascii=False, indent=2))
            if existing["binding"].get("legacy_origin"):
                self.binding["legacy_origin"] = True
            if any(k in self.settings for k in ("worker_kind", "preset", "rebuilt")):
                return
            existing["last_mode"] = self.mode
            existing["last_settings"] = self.settings
            atomic_write_text(self.manifest_path, json.dumps(existing, ensure_ascii=False, indent=2))
        else:
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "binding": self.binding,
                "last_mode": self.mode,
                "last_settings": self.settings,
            }
            atomic_write_text(self.manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2))

    def page_path(self, pdf_page: int) -> Path:
        return self.pages_dir / f"page_{pdf_page:05d}.json"

    def load_page(self, pdf_page: int) -> PageResult | None:
        path = self.page_path(pdf_page)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema_version") != SCHEMA_VERSION:
                return None
            result = PageResult.from_dict(data)
            if result.pdf_page != pdf_page or result.document_id != self.binding["document_id"]:
                return None
            result.warnings = review_warnings(result)
            return result
        except Exception:
            return None

    def is_compatible(self, result: PageResult | None, required_mode: str) -> bool:
        if result is None or result.error or needs_screenshot_pass(result):
            return False
        if result.engine == "native_pymupdf":
            return True
        if required_mode == "vlm":
            s = result.settings or {}
            return result.engine in ("paddleocr_vl", "paddleocr_vl_tiled") or (
                result.engine == "paddle_fast_routed" and bool(s.get("vlm_fallback") or s.get("invoice_ink_recovery") or s.get("screenshot_recovery"))
            )
        if required_mode == "hybrid":
            return result.engine in ("paddleocr_vl", "paddleocr_vl_tiled", "paddle_fast_routed")
        if required_mode == "fast":
            return result.engine in ("paddle_fast_routed", "paddleocr_vl", "paddleocr_vl_tiled")
        return False

    def save_page(self, result: PageResult) -> None:
        result.warnings = review_warnings(result)
        atomic_write_text(
            self.page_path(result.pdf_page),
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
        )

    def log_error(self, pdf_page: int, message: str, engine: str) -> None:
        entry = {"pdf_page": pdf_page, "engine": engine, "error": message}
        with self.error_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def log_timing(
        self,
        result: PageResult,
        vram_used_mb: int | None = None,
        wall_s: float | None = None,
    ) -> None:
        """Append one structured per-page timing record to timing.jsonl for live bottleneck diagnostics."""
        dur = round(float(result.duration_s or 0.0), 3)
        entry = {
            "ts": round(time.time(), 2),
            "pdf_page": result.pdf_page,
            "pdf_label": result.pdf_label,
            "engine": result.engine,
            "is_large_page": result.is_large_page,
            "render_size": [result.render_width, result.render_height],
            "chars": len(result.plain_text or ""),
            "warnings": len(result.warnings or []),
            "duration_s": dur,
            "wall_s": round(float(wall_s), 2) if wall_s is not None else dur,
            "timings": result.timings or {},
            "vram_used_mb": vram_used_mb,
            "error": result.error,
        }
        with self.timing_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def save_export_warnings(self, results: list[PageResult]) -> None:
        # Keep the latest export scope and advisory checks separate from the raw OCR.
        notes = {str(r.pdf_page): review_warnings(r) for r in results}
        atomic_write_text(self.job_dir / "review.json", json.dumps(notes, ensure_ascii=False))

    def summarize_flagged(self) -> dict[str, Any]:
        """Scan completed page checkpoints and group flagged pages into plain-language categories."""
        categories: dict[str, list[dict[str, Any]]] = {
            "gaps": [],
            "regions": [],
            "anomalies": [],
            "forms": [],
            "amounts": [],
            "legal_fields": [],
            "revisions": [],
            "visual": [],
            "screenshots": [],
            "invoice_recovery": [],
            "watchdog_fallback": [],
            "tables": [],
            "blank_or_image": [],
            "simplified_chinese": [],
            "other": [],
        }
        all_items: list[dict[str, Any]] = []
        view = self.job_dir / "review.json"
        snapshot = json.loads(view.read_text(encoding="utf-8")) if view.exists() else None
        exported = view.stat().st_mtime_ns if snapshot is not None else 0
        if self.pages_dir.exists():
            for path in sorted(self.pages_dir.glob("page_*.json")):
                try:
                    d = json.loads(path.read_text(encoding="utf-8"))
                    if snapshot is not None and path.stat().st_mtime_ns <= exported:
                        warns = snapshot.get(str(d["pdf_page"]), [])
                    else:
                        warns = review_warnings(PageResult.from_dict(d))
                except Exception:
                    continue
                if not warns:
                    continue
                item = {
                    "pdf_page": int(d["pdf_page"]),
                    "pdf_label": str(d.get("pdf_label") or d["pdf_page"]),
                    "engine": str(d.get("engine") or ""),
                    "duration_s": round(float(d.get("duration_s") or 0.0), 1),
                    "warnings": warns,
                }
                all_items.append(item)
                joined = " ".join(warns)
                # Priority filters can overlap the existing field/fallback categories.
                priority = False
                if "局部影像" in joined or "局部補讀" in joined:
                    categories["regions"].append(item)
                    priority = True
                if "疑似漏段" in joined or "疑似漏行" in joined:
                    categories["gaps"].append(item)
                    priority = True
                if "異常長串" in joined or "疑似虛構文字" in joined:
                    categories["anomalies"].append(item)
                    priority = True
                if "手寫／選項覆核" in joined:
                    categories["forms"].append(item)
                    priority = True
                if "疑似劃線刪改" in joined:
                    categories["revisions"].append(item)
                elif "圖像補讀" in joined:
                    categories["visual"].append(item)
                elif "異常金額或百分比" in joined or "數值交叉核對" in joined:
                    categories["amounts"].append(item)
                elif "法律欄位交叉核對" in joined:
                    categories["legal_fields"].append(item)
                elif "WhatsApp" in joined:
                    categories["screenshots"].append(item)
                elif "手寫發票" in joined or "遺漏大面積墨跡" in joined:
                    categories["invoice_recovery"].append(item)
                elif "逾時" in joined or "記憶體不足" in joined or "降級" in joined:
                    categories["watchdog_fallback"].append(item)
                elif "表格重複" in joined or "2×2 切片" in joined:
                    categories["tables"].append(item)
                elif "文字極少" in joined or "未能辨認正文" in joined:
                    categories["blank_or_image"].append(item)
                elif "簡體字元" in joined:
                    categories["simplified_chinese"].append(item)
                elif not priority:
                    categories["other"].append(item)
        return {
            "total_flagged": len(all_items),
            "counts": {k: len(v) for k, v in categories.items()},
            "categories": categories,
            "items": all_items,
        }

    def summarize_timings(self, top_n: int = 20) -> dict[str, Any]:
        """Compute latency stats and Top-N slowest pages from timing.jsonl (or fallback to page_*.json)."""
        records: dict[int, dict[str, Any]] = {}
        if self.timing_log_path.exists():
            for line in self.timing_log_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    records[int(rec["pdf_page"])] = rec
                except Exception:
                    continue
        if not records and self.pages_dir.exists():
            for path in sorted(self.pages_dir.glob("page_*.json")):
                try:
                    d = json.loads(path.read_text(encoding="utf-8"))
                    records[int(d["pdf_page"])] = {
                        "pdf_page": int(d["pdf_page"]),
                        "pdf_label": d.get("pdf_label", ""),
                        "engine": d.get("engine", ""),
                        "is_large_page": bool(d.get("is_large_page")),
                        "render_size": [d.get("render_width", 0), d.get("render_height", 0)],
                        "chars": len(d.get("plain_text") or ""),
                        "warnings": len(d.get("warnings") or []),
                        "duration_s": round(float(d.get("duration_s") or 0.0), 3),
                        "timings": d.get("timings") or {},
                        "vram_used_mb": None,
                        "error": d.get("error"),
                    }
                except Exception:
                    continue

        rows = sorted(records.values(), key=lambda r: r["pdf_page"])
        if not rows:
            return {"count": 0, "total_s": 0.0, "median_s": 0.0, "mean_s": 0.0, "p95_s": 0.0, "slowest": [], "recent": []}

        durs = sorted(float(r["duration_s"]) for r in rows)
        p95_idx = min(len(durs) - 1, max(0, int(len(durs) * 0.95)))
        slowest = sorted(rows, key=lambda r: float(r["duration_s"]), reverse=True)[:top_n]
        recent = rows[-15:]
        return {
            "count": len(rows),
            "total_s": round(sum(durs), 2),
            "median_s": round(statistics.median(durs), 2),
            "mean_s": round(statistics.mean(durs), 2),
            "p95_s": round(durs[p95_idx], 2),
            "slowest": slowest,
            "recent": recent,
        }

    def completed_pages(self, required_mode: str) -> set[int]:
        done: set[int] = set()
        for path in self.pages_dir.glob("page_*.json"):
            try:
                num = int(path.stem.split("_")[1])
            except Exception:
                continue
            res = self.load_page(num)
            if self.is_compatible(res, required_mode):
                done.add(num)
        return done
