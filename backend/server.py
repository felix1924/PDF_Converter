"""Local 127.0.0.1 companion HTTP server for Folio (serves dist/ + local GPU OCR API, zero extra deps)."""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from . import __version__
from .assessment import assess_readings, summary
from .checkpoint import CheckpointStore, atomic_write_text, compute_pdf_binding, file_sha256
from .coverage import alternative, export_text
from .delivery import Bundle, TEXT_LIMIT
from .engines import get_gpu_info
from .exporters import ENGINE_DISPLAY
from .handover import create_handover
from .hardware import detect_hardware_profile
from .visual import visual_markdown
from .runner import rebuild_exports_from_checkpoints, reprocess_single_page, run_conversion_job
from .splitter import extract_pdf_pages, inspect_toc, split_pdf_by_bookmarks


ROOT_DIR = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT_DIR / "dist"
DEFAULT_JOBS_DIR = ROOT_DIR / "local-review" / "jobs"


def _safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip()
    if not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned or "document.pdf"


def pick_folder_dialog(initial_dir: str | None = None) -> str | None:
    """Open a native OS folder picker in a short-lived subprocess (thread-safe for HTTP server)."""
    init = str(Path(initial_dir).expanduser()) if initial_dir and Path(initial_dir).expanduser().exists() else ""
    tk_script = (
        "import sys, tkinter as tk; from tkinter import filedialog; "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        "init = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None; "
        "p = filedialog.askdirectory(title='Choose where Folio saves finished PDF & Markdown files', initialdir=init); "
        "r.destroy(); print(p or '', end='')"
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", tk_script, init],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if proc.returncode == 0:
            chosen = proc.stdout.strip()
            return chosen or None
    except Exception:
        pass

    # Fallback on Windows without Tk: PowerShell FolderBrowserDialog
    if os.name == "nt":
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = 'Choose where Folio saves finished PDF & Markdown files'; "
            + (f"$d.SelectedPath = '{init.replace(chr(39), chr(39)*2)}'; " if init else "")
            + "if ($d.ShowDialog() -eq 'OK') { Write-Output $d.SelectedPath }"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            if proc.returncode == 0:
                chosen = proc.stdout.strip()
                return chosen or None
        except Exception:
            pass
    return None


@dataclass
class JobState:
    job_id: str
    pdf_path: Path
    output_dir: Path
    filename: str
    mode: str
    pages_spec: str | None
    export_pdf: bool
    export_md: bool
    checkpoint_dir: Path | None = None
    status: str = "queued"  # queued, running, exporting, completed, cancelled, failed
    phase: str = "queued"
    current_page: int = 0
    pdf_label: str = ""
    page_step: str = ""
    page_step_label: str = ""
    page_started_at: float = 0.0
    page_timeout_s: float = 120.0
    recent_pages: list[dict[str, Any]] = field(default_factory=list)
    completed: int = 0
    total_target: int = 0
    already_completed: int = 0
    model_load_s: float = 0.0
    avg_page_s: float = 0.0
    eta_s: float = 0.0
    warnings_count: int = 0
    failed_pages: list[int] = field(default_factory=list)
    summary: dict[str, Any] | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def resolved_checkpoint_dir(self) -> Path:
        if self.checkpoint_dir is not None:
            return self.checkpoint_dir
        return self.output_dir / "_checkpoint" / self.job_id

    def to_public(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "filename": self.filename,
            "pdf_path": str(self.pdf_path),
            "output_dir": str(self.output_dir),
            "checkpoint_dir": str(self.resolved_checkpoint_dir()),
            "mode": self.mode,
            "pages_spec": self.pages_spec,
            "export_pdf": self.export_pdf,
            "export_md": self.export_md,
            "status": self.status,
            "phase": self.phase,
            "current_page": self.current_page,
            "pdf_label": self.pdf_label,
            "page_step": self.page_step,
            "page_step_label": self.page_step_label,
            "page_started_at": self.page_started_at,
            "page_timeout_s": self.page_timeout_s,
            "recent_pages": self.recent_pages[-6:],
            "completed": self.completed,
            "total_target": self.total_target,
            "already_completed": self.already_completed,
            "model_load_s": self.model_load_s,
            "avg_page_s": self.avg_page_s,
            "eta_s": self.eta_s,
            "warnings_count": self.warnings_count,
            "failed_pages": self.failed_pages,
            "summary": self.summary,
            "error": self.error,
            "created_at": self.created_at,
            "has_pdf": bool(self.summary and self.summary.get("output_pdf") and Path(self.summary["output_pdf"]).exists()),
            "has_md": bool(self.summary and self.summary.get("output_md") and Path(self.summary["output_md"]).exists()),
            "has_handover": bool(self.summary and self.summary.get("output_handover")
                                 and Path(self.summary["output_handover"]).is_file()),
            "has_transcript": bool(self.summary and self.summary.get("output_transcript")
                                   and Path(self.summary["output_transcript"]).is_file()),
        }


class JobManager:
    """Serializes GPU jobs so only one model runs on the RTX 3080 at a time."""

    def __init__(self, jobs_root: Path) -> None:
        self.jobs_root = jobs_root
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.jobs_root.parent / "user_settings.json"
        self._lock = threading.Lock()
        self._gpu_lock = threading.Lock()
        self._jobs: dict[str, JobState] = {}
        self._reload_saved_jobs()

    def get_user_settings(self) -> dict[str, Any]:
        if self.settings_path.exists():
            try:
                data = json.loads(self.settings_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {"output_dir": ""}

    def get_saved_output_dir(self) -> Path | None:
        raw = str(self.get_user_settings().get("output_dir") or "").strip()
        if not raw:
            return None
        try:
            return Path(raw).expanduser().resolve()
        except Exception:
            return None

    def set_saved_output_dir(self, folder: str | None) -> str:
        cleaned = (folder or "").strip()
        if cleaned:
            p = Path(cleaned).expanduser().resolve()
            p.mkdir(parents=True, exist_ok=True)
            cleaned = str(p)
        settings = self.get_user_settings()
        settings["output_dir"] = cleaned
        atomic_write_text(self.settings_path, json.dumps(settings, ensure_ascii=False, indent=2))
        return cleaned

    def resolve_export_dir(self, doc_id: str, requested_dir: str | None = None) -> Path:
        raw = (requested_dir or "").strip()
        if raw:
            p = Path(raw).expanduser().resolve()
            p.mkdir(parents=True, exist_ok=True)
            return p
        saved = self.get_saved_output_dir()
        if saved is not None:
            saved.mkdir(parents=True, exist_ok=True)
            return saved
        default_dir = (self.jobs_root / doc_id).resolve()
        default_dir.mkdir(parents=True, exist_ok=True)
        return default_dir

    def internal_checkpoint_dir(self, doc_id: str) -> Path:
        return (self.jobs_root / doc_id / "_checkpoint" / doc_id).resolve()

    def _reload_saved_jobs(self) -> None:
        """Reload persisted jobs & partial checkpoints from disk so users can resume after reboot."""
        for manifest_path in sorted(self.jobs_root.glob("*/_checkpoint/*/manifest.json")):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                binding = manifest.get("binding") or {}
                src_str = binding.get("source")
                doc_id = binding.get("document_id")
                if not src_str or not doc_id:
                    continue
                pdf_path = Path(src_str)
                ckpt_dir = manifest_path.parent
                pages_dir = ckpt_dir / "pages"
                done_count = len(list(pages_dir.glob("page_*.json"))) if pages_dir.exists() else 0
                total_pages = int(binding.get("page_count") or 0)

                summary_path = ckpt_dir / "summary.json"
                summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else None
                export_dir_str = (
                    (summary or {}).get("output_dir")
                    or (manifest.get("last_settings") or {}).get("export_dir")
                )
                output_dir = Path(export_dir_str) if export_dir_str else ckpt_dir.parent.parent
                if summary:
                    if "exported_pages" in summary:
                        total_pages = int(summary["target_pages"])
                        done_count = len(summary["exported_pages"])
                    all_done = total_pages > 0 and done_count >= total_pages
                    status = "completed" if (all_done and not summary.get("cancelled")) else "cancelled"
                    flagged = int(summary.get("flagged_pages") or 0)
                    failed = list(summary.get("failed_pages") or [])
                    if failed and status == "completed":
                        status = "failed"
                else:
                    status = "completed" if (total_pages > 0 and done_count >= total_pages) else "cancelled"
                    flagged, failed = 0, []

                state = JobState(
                    job_id=doc_id,
                    pdf_path=pdf_path,
                    output_dir=output_dir,
                    checkpoint_dir=ckpt_dir,
                    filename=binding.get("filename") or pdf_path.name,
                    mode=manifest.get("last_mode") or "vlm",
                    pages_spec=(summary or {}).get("pages_spec"),
                    export_pdf=True,
                    export_md=True,
                    status=status,
                    phase=status,
                    completed=done_count,
                    total_target=total_pages,
                    already_completed=done_count,
                    warnings_count=flagged,
                    failed_pages=failed,
                    summary=summary,
                    created_at=manifest_path.stat().st_mtime,
                )
                self._jobs[doc_id] = state
            except Exception:
                continue

    def reprocess_page(self, job_id: str, pdf_page: int, preset: str = "vlm_300dpi") -> dict[str, Any]:
        job = self.get(job_id)
        if not job:
            raise KeyError("Job not found")
        with self._gpu_lock:
            res = reprocess_single_page(
                job.pdf_path,
                job.output_dir,
                pdf_page,
                preset=preset,
                checkpoint_dir=job.resolved_checkpoint_dir(),
            )
            return {
                "pdf_page": res.pdf_page,
                "pdf_label": res.pdf_label,
                "printed_page": res.printed_page,
                "engine": res.engine,
                "method": ENGINE_DISPLAY.get(res.engine, res.engine),
                "duration_s": res.duration_s,
                "markdown": export_text(res, res.markdown),
                "alternative": alternative(res),
                "visual": visual_markdown(res.settings.get("visual")),
                "warnings": res.warnings,
            }

    def rebuild_exports(self, job_id: str, export_pdf: bool = True, export_md: bool = True) -> dict[str, Any]:
        job = self.get(job_id)
        if not job:
            raise KeyError("Job not found")
        with self._gpu_lock:
            info = rebuild_exports_from_checkpoints(
                job.pdf_path,
                job.output_dir,
                export_pdf=export_pdf,
                export_md=export_md,
                output_stem=Path(job.filename).stem,
                checkpoint_dir=job.resolved_checkpoint_dir(),
            )
            if job.summary is None:
                job.summary = {}
            job.summary.update({key: value for key, value in info.items() if value is not None})
            job.warnings_count = info["flagged_pages"]
            job.failed_pages = info["failed_pages"]
            if not job.summary.get("cancelled") and job.completed == job.total_target:
                job.status = job.phase = "failed" if job.failed_pages else "completed"
            return info

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            items = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            return [j.to_public() for j in items]

    def get(self, job_id: str) -> JobState | None:
        with self._lock:
            return self._jobs.get(job_id)

    def start_job(
        self,
        pdf_path: Path,
        output_dir: Path,
        filename: str,
        mode: str = "vlm",
        pages_spec: str | None = None,
        export_pdf: bool = True,
        export_md: bool = True,
        force: bool = False,
        existing_job_id: str | None = None,
        checkpoint_dir: Path | None = None,
    ) -> JobState:
        job_id = existing_job_id or uuid.uuid4().hex[:12]
        state = JobState(
            job_id=job_id,
            pdf_path=pdf_path,
            output_dir=output_dir,
            checkpoint_dir=checkpoint_dir or self.internal_checkpoint_dir(job_id),
            filename=filename,
            mode=mode,
            pages_spec=pages_spec,
            export_pdf=export_pdf,
            export_md=export_md,
        )
        with self._lock:
            self._jobs[job_id] = state

        thread = threading.Thread(
            target=self._run_worker,
            args=(state, force),
            daemon=True,
        )
        thread.start()
        return state

    def _run_worker(self, state: JobState, force: bool) -> None:
        with self._gpu_lock:
            state.status = "running"
            state.phase = "starting"

            def on_progress(ev: dict[str, Any]) -> None:
                phase = ev.get("phase", "")
                state.phase = phase
                if phase == "starting":
                    state.total_target = int(ev.get("total_target", 0))
                    state.already_completed = int(ev.get("already_completed", 0))
                    state.completed = state.already_completed
                elif phase == "processing":
                    state.current_page = int(ev.get("current_page", 0))
                    state.pdf_label = str(ev.get("pdf_label", ""))
                    state.page_step = str(ev.get("page_step", ""))
                    state.page_step_label = str(ev.get("page_step_label", ""))
                    if ev.get("page_started_at"):
                        state.page_started_at = float(ev["page_started_at"])
                    if ev.get("page_timeout_s"):
                        state.page_timeout_s = float(ev["page_timeout_s"])
                elif phase == "page_done":
                    state.current_page = int(ev.get("current_page", 0))
                    state.pdf_label = str(ev.get("pdf_label", ""))
                    state.page_step = "done"
                    state.page_step_label = f"Saved page {state.current_page}"
                    state.completed = int(ev.get("completed", state.completed))
                    state.total_target = int(ev.get("total_target", state.total_target))
                    state.model_load_s = float(ev.get("model_load_s", state.model_load_s))
                    state.avg_page_s = float(ev.get("avg_page_s", state.avg_page_s))
                    state.eta_s = float(ev.get("eta_s", state.eta_s))
                    if ev.get("warnings"):
                        state.warnings_count += 1
                    if ev.get("error"):
                        state.failed_pages.append(state.current_page)
                    state.recent_pages.append({
                        "pdf_page": state.current_page,
                        "pdf_label": state.pdf_label,
                        "engine": str(ev.get("engine", "")),
                        "wall_s": round(float(ev.get("wall_s") or ev.get("duration_s") or 0.0), 1),
                        "warnings": int(ev.get("warnings") or 0),
                        "warning_preview": str(ev.get("warning_preview") or ""),
                    })
                    if len(state.recent_pages) > 12:
                        state.recent_pages = state.recent_pages[-12:]
                elif phase in ("exporting_md", "exporting_pdf", "exporting_handover"):
                    state.status = "exporting"
                elif phase in ("completed", "cancelled"):
                    state.summary = ev.get("summary")
                    state.status = phase

            try:
                summary = run_conversion_job(
                    source_pdf=state.pdf_path,
                    output_dir=state.output_dir,
                    mode=state.mode,
                    pages_spec=state.pages_spec,
                    export_pdf=state.export_pdf,
                    export_md=state.export_md,
                    force=force,
                    cancel_event=state.cancel_event,
                    progress_cb=on_progress,
                    output_stem=Path(state.filename).stem,
                    checkpoint_dir=state.resolved_checkpoint_dir(),
                )
                state.summary = summary
                state.warnings_count = summary["flagged_pages"]
                state.failed_pages = summary["failed_pages"]
                state.status = "cancelled" if summary.get("cancelled") else ("failed" if state.failed_pages else "completed")
                state.phase = state.status
            except Exception as exc:
                state.error = f"{type(exc).__name__}: {exc}"
                state.status = "failed"
                state.phase = "failed"


def make_handler(manager: JobManager, dist_dir: Path):
    class FolioHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            # Keep terminal output focused on actionable events
            if args and str(args[1]).startswith(("4", "5")):
                super().log_message(fmt, *args)

        def _send_cors_headers(self) -> None:
            origin = self.headers.get("Origin", "")
            if re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::\d+)?", origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, X-Folio-Filename, X-Folio-Mode, X-Folio-Pages, X-Folio-Export-Pdf, X-Folio-Export-Md, X-Folio-Force, X-Folio-Output-Dir, X-Folio-Draft-Bytes",
                )

        def _send_json(self, payload: Any, status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: Path, download_name: str | None = None) -> None:
            if not path.exists() or not path.is_file():
                self._send_json({"error": "File not found"}, status=404)
                return
            ctype, _ = mimetypes.guess_type(str(path))
            if path.suffix.lower() == ".mjs":
                ctype = "application/javascript"
            elif path.suffix.lower() == ".md":
                ctype = "text/markdown; charset=utf-8"
            elif path.suffix.lower() == ".wasm":
                ctype = "application/wasm"
            ctype = ctype or "application/octet-stream"
            size = path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            if download_name:
                encoded = urllib.parse.quote(download_name)
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{encoded}")
            self.end_headers()
            with path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile, length=1024 * 256)

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/health":
                gpu = get_gpu_info(verify_paddle=True)
                rec = gpu.get("recommended_mode", "vlm")
                self._send_json({
                    "ok": True,
                    "service": "folio-local-gpu",
                    "version": __version__,
                    "gpu": gpu,
                    "hardware": gpu,
                    "modes": [
                        {"id": "vlm", "label": "本機 VLM 高準確（PaddleOCR-VL-0.9B）", "recommended": rec == "vlm", "supported": bool(gpu.get("vlm_supported"))},
                        {"id": "hybrid", "label": "智能混合（快速＋自動升級 VLM）", "recommended": rec == "hybrid", "supported": bool(gpu.get("vlm_supported"))},
                        {"id": "fast", "label": "快速 GPU／CPU（PP-OCRv5 中英分流）", "recommended": rec == "fast", "supported": True},
                    ],
                    "default_output_dir": str(manager.jobs_root),
                    "saved_output_dir": str(manager.get_saved_output_dir() or ""),
                })
                return

            if path == "/api/settings":
                self._send_json({
                    "output_dir": str(manager.get_saved_output_dir() or ""),
                    "default_output_dir": str(manager.jobs_root),
                })
                return

            if path == "/api/jobs":
                self._send_json({"jobs": manager.list_jobs()})
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)", path)
            if m:
                job = manager.get(m.group(1))
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                self._send_json(job.to_public())
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/toc", path)
            if m:
                job = manager.get(m.group(1))
                if not job or not job.pdf_path.exists():
                    self._send_json({"error": "Job or source PDF not found"}, status=404)
                    return
                sections = [s.to_dict() for s in inspect_toc(job.pdf_path)]
                self._send_json({"job_id": job.job_id, "count": len(sections), "sections": sections})
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/timings", path)
            if m:
                job = manager.get(m.group(1))
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                ckpt_dir = job.resolved_checkpoint_dir()
                # Construct lightweight view without modifying manifest
                dummy = object.__new__(CheckpointStore)
                dummy.job_dir = ckpt_dir
                dummy.pages_dir = ckpt_dir / "pages"
                dummy.timing_log_path = ckpt_dir / "timing.jsonl"
                stats = dummy.summarize_timings(top_n=20)
                stats["job_id"] = job.job_id
                stats["timing_log_path"] = str(dummy.timing_log_path)
                stats["model_load_s"] = job.model_load_s
                self._send_json(stats)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/flagged", path)
            if m:
                job = manager.get(m.group(1))
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                ckpt_dir = job.resolved_checkpoint_dir()
                dummy = object.__new__(CheckpointStore)
                dummy.job_dir = ckpt_dir
                dummy.pages_dir = ckpt_dir / "pages"
                dummy.timing_log_path = ckpt_dir / "timing.jsonl"
                summary = dummy.summarize_flagged()
                summary["job_id"] = job.job_id
                self._send_json(summary)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/download/(md|pdf|handover|transcript)", path)
            if m:
                job = manager.get(m.group(1))
                kind = m.group(2)
                if not job or not job.summary:
                    self._send_json({"error": "Output not ready"}, status=404)
                    return
                key = "output_" + kind
                out_str = job.summary.get(key)
                if not out_str:
                    self._send_json({"error": f"No {kind} output for this job"}, status=404)
                    return
                out_path = Path(out_str)
                self._send_file(out_path, download_name=out_path.name)
                return

            # Static frontend files from dist/
            rel = path.lstrip("/") or "index.html"
            target = (dist_dir / rel).resolve()
            if not str(target).startswith(str(dist_dir.resolve())) or not target.exists():
                self._send_json({"error": "Not found"}, status=404)
                return
            if target.is_dir():
                target = target / "index.html"
            self._send_file(target)

        def _deliver_archive(self, data, source, *, uploaded=False):
            with ZipFile(source) as archive:
                bundle = Bundle.from_archive(archive)
                if data.get("action") == "images":
                    pdf = bundle.images(archive, data)
                    self.send_response(HTTPStatus.OK)
                    self._send_cors_headers()
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Length", str(len(pdf)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(pdf)
                    return
                if uploaded:
                    # Only the two text entries stay in the tab. The original
                    # File is needed again only to request a saved P1 image.
                    if data.get("action") != "list":
                        raise ValueError("Open the handover ZIP first.")
                    self._send_json({**bundle.listing(), "source": {
                        "transcript": bundle.transcript, "candidates": bundle.candidates}})
                else:
                    self._deliver_text(data, bundle)

        def _deliver_text(self, data, bundle):
            action = data.get("action")
            if action == "list":
                self._send_json(bundle.listing())
            elif action == "read":
                from .reader import read_page
                bundle.check_key(data.get("key"))
                self._send_json(read_page(bundle.book, data))
            elif action == "compare":
                from .compare import compare_versions
                bundle.check_key(data.get("key"))
                previous = data.get("previous")
                if not isinstance(previous, dict):
                    raise ValueError("Open the earlier handover or transcript.")
                # Only text from a local transcript or a previously checked ZIP.
                # A previous edition never supplies paths, jobs or receipts.
                other = Bundle(previous.get("transcript"), previous.get("candidates"))
                self._send_json(compare_versions(bundle, other))
            elif action == "prepare":
                bundle.check_key(data.get("key"))
                self._send_json(bundle.prepare(data))
            elif action == "excerpt":  # v0.15 companion clients
                text = bundle.book.excerpt(data.get("ids", []), data.get("categories", []), data.get("pages", ""))
                self._send_json({"markdown": text})
            else:
                raise ValueError("Choose a text action, or open an AI Handover ZIP for P1 images.")

        def _delivery_request(self, upload):
            length = int(self.headers.get("Content-Length", "0"))
            if upload:
                # One bounded JSON control line followed by raw ZIP bytes.
                # No client paths, base64 copies, extracted directories or persistent sessions.
                if not 0 < length <= 4 * 1024**3:
                    raise ValueError("Select a ZIP up to 4 GiB or use the local command line.")
                header = self.rfile.readline(min(length, 1024**2))
                if not header.endswith(b"\n"):
                    raise ValueError("Invalid archive request.")
                data = json.loads(header)
                if not isinstance(data, dict) or data.get("action") not in ("list", "images"):
                    raise ValueError("Invalid archive operation.")
                left = length - len(header)
                with tempfile.TemporaryFile() as tmp:
                    while left:
                        block = self.rfile.read(min(left, 1024**2))
                        if not block:
                            raise ValueError("Incomplete archive.")
                        tmp.write(block)
                        left -= len(block)
                    tmp.seek(0)
                    self._deliver_archive(data, tmp, uploaded=True)
                return
            if not 0 < length <= 2 * TEXT_LIMIT:
                raise ValueError("Choose a smaller transcript or use the local command line.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Invalid handover request.")
            if "job" in data:
                if not isinstance(data["job"], str) or not re.fullmatch(r"[A-Za-z0-9_-]+", data["job"]):
                    raise ValueError("Invalid job.")
                job = manager.get(data["job"])
                outputs = job.summary if job and job.summary else {}
                if outputs.get("output_handover") and Path(outputs["output_handover"]).is_file():
                    self._deliver_archive(data, Path(outputs["output_handover"]))
                    return
                if not outputs.get("output_transcript"):
                    raise ValueError("This job has no saved handover.")
                bundle = Bundle(Path(outputs["output_transcript"]).read_text("utf8"))
            else:
                bundle = Bundle(data.get("transcript"), data.get("candidates"))
            self._deliver_text(data, bundle)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path in ("/api/documents", "/api/documents/archive"):
                try:
                    self._delivery_request(path.endswith("/archive"))
                except (OSError, BadZipFile):
                    self.close_connection = True
                    self._send_json({"error": "Cannot read this handover. Open the original Folio file."}, status=400)
                except (ValueError, TypeError, RecursionError) as exc:
                    self.close_connection = True
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/assess-reading":
                # One page in memory only. Never reopen a file from supplied text.
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 2 * 1024 * 1024:
                        raise ValueError("Expected one page")
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict) or not all(
                            isinstance(data.get(k), str) for k in ("body", "candidate")):
                        raise ValueError("Expected draft text and OCR reading")
                    items = assess_readings(data["body"], data["candidate"])
                    self._send_json({"summary": summary(items), "conflicts": [
                        f.position + " " + f.detail for f in items if f.kind == "conflict"]})
                except (ValueError, TypeError, RecursionError):
                    self._send_json({"error": "Invalid page reading"}, status=400)
                return

            if path == "/api/handover":
                # A reopened or edited draft need not have an associated local job.
                # Accept bytes only. Never resolve a source path supplied by Markdown.
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    prefix = int(self.headers.get("X-Folio-Draft-Bytes", "0"))
                    if not 0 < prefix < length or prefix > 128 * 1024 * 1024:
                        raise ValueError("Expected a working draft followed by its PDF.")
                    draft = self.rfile.read(prefix).decode("utf8")
                    with tempfile.TemporaryDirectory(prefix="folio-handover-") as folder:
                        src = Path(folder) / "original.pdf"
                        remaining = length - prefix
                        with src.open("wb") as stream:
                            while remaining:
                                chunk = self.rfile.read(min(remaining, 1024 * 512))
                                if not chunk:
                                    raise ValueError("Incomplete original PDF.")
                                stream.write(chunk)
                                remaining -= len(chunk)
                        dest = Path(folder) / "AI Handover.zip"
                        recover = urllib.parse.parse_qs(parsed.query).get("recover") == ["1"]
                        device = detect_hardware_profile().device if recover else None
                        create_handover(src, draft, dest, recovery_device=device)
                        self._send_file(dest, download_name=dest.name)
                except (ConnectionError, BrokenPipeError):
                    self.close_connection = True
                except Exception as exc:
                    self.close_connection = True
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/settings":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                try:
                    saved = manager.set_saved_output_dir(body.get("output_dir"))
                    self._send_json({
                        "ok": True,
                        "output_dir": saved,
                        "default_output_dir": str(manager.jobs_root),
                    })
                except Exception as exc:
                    self._send_json({"error": f"Could not use that folder: {exc}"}, status=400)
                return

            if path == "/api/pick-folder":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                initial = body.get("initial_dir") or str(manager.get_saved_output_dir() or "")
                chosen = pick_folder_dialog(initial_dir=initial or None)
                if not chosen:
                    self._send_json({"cancelled": True, "output_dir": str(manager.get_saved_output_dir() or "")})
                    return
                try:
                    saved = manager.set_saved_output_dir(chosen)
                    self._send_json({"cancelled": False, "output_dir": saved})
                except Exception as exc:
                    self._send_json({"error": f"Could not use selected folder: {exc}"}, status=400)
                return

            if path == "/api/jobs":
                ctype = (self.headers.get("Content-Type") or "").lower()
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0:
                    self._send_json({"error": "Empty request body"}, status=400)
                    return

                if "application/json" in ctype:
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                    pdf_path = Path(body["pdf_path"]).expanduser().resolve()
                    if not pdf_path.exists():
                        self._send_json({"error": f"PDF not found: {pdf_path}"}, status=400)
                        return
                    binding = compute_pdf_binding(pdf_path)
                    out_dir = manager.resolve_export_dir(binding["document_id"], body.get("output_dir"))
                    ckpt_dir = manager.internal_checkpoint_dir(binding["document_id"])
                    state = manager.start_job(
                        pdf_path=pdf_path,
                        output_dir=out_dir,
                        checkpoint_dir=ckpt_dir,
                        filename=pdf_path.name,
                        mode=body.get("mode", "vlm"),
                        pages_spec=body.get("pages") or None,
                        export_pdf=bool(body.get("export_pdf", True)),
                        export_md=bool(body.get("export_md", True)),
                        force=bool(body.get("force", False)),
                        existing_job_id=binding["document_id"],
                    )
                    self._send_json(state.to_public(), status=202)
                    return

                # Binary PDF upload streamed directly to disk (handles 1 GB bundles safely)
                raw_name = urllib.parse.unquote(self.headers.get("X-Folio-Filename") or "document.pdf")
                filename = _safe_filename(raw_name)
                mode = self.headers.get("X-Folio-Mode") or "vlm"
                pages_spec = self.headers.get("X-Folio-Pages") or None
                export_pdf = (self.headers.get("X-Folio-Export-Pdf") or "true").lower() == "true"
                export_md = (self.headers.get("X-Folio-Export-Md") or "true").lower() == "true"
                force = (self.headers.get("X-Folio-Force") or "false").lower() == "true"
                req_output_dir = urllib.parse.unquote(self.headers.get("X-Folio-Output-Dir") or "").strip() or None

                uploads_dir = manager.jobs_root / "_uploads"
                uploads_dir.mkdir(parents=True, exist_ok=True)
                temp_upload = uploads_dir / f"{uuid.uuid4().hex[:10]}_{filename}"
                remaining = length
                with temp_upload.open("wb") as out_f:
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, 1024 * 512))
                        if not chunk:
                            break
                        out_f.write(chunk)
                        remaining -= len(chunk)

                binding = compute_pdf_binding(temp_upload)
                internal_job_dir = manager.jobs_root / binding["document_id"]
                internal_job_dir.mkdir(parents=True, exist_ok=True)
                stable_pdf = internal_job_dir / filename
                if not stable_pdf.exists():
                    temp_upload.replace(stable_pdf)
                else:
                    temp_upload.unlink(missing_ok=True)
                    if file_sha256(stable_pdf) != binding["sha256"]:
                        self._send_json({"error": "A different PDF version already uses this file ID. "
                                                  "Choose the original PDF or use a separate job folder."}, status=409)
                        return

                export_dir = manager.resolve_export_dir(binding["document_id"], req_output_dir)
                ckpt_dir = manager.internal_checkpoint_dir(binding["document_id"])
                state = manager.start_job(
                    pdf_path=stable_pdf,
                    output_dir=export_dir,
                    checkpoint_dir=ckpt_dir,
                    filename=filename,
                    mode=mode,
                    pages_spec=pages_spec,
                    export_pdf=export_pdf,
                    export_md=export_md,
                    force=force,
                    existing_job_id=binding["document_id"],
                )
                self._send_json(state.to_public(), status=202)
                return

            if path == "/api/extract-pdf":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                pdf_path = Path(body.get("pdf_path", "")).expanduser().resolve()
                pages_spec = str(body.get("pages", "")).strip()
                if not pdf_path.exists():
                    self._send_json({"error": f"PDF not found: {pdf_path}"}, status=400)
                    return
                try:
                    out_dir = manager.jobs_root / "_extracts"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    out_pdf = out_dir / f"{pdf_path.stem}_extract_{uuid.uuid4().hex[:6]}.pdf"
                    out_pdf = Path(extract_pdf_pages(pdf_path, pages_spec, out_pdf)["output_pdf"])
                    self._send_file(out_pdf, download_name=f"{pdf_path.stem} - Gemini Extract.pdf")
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/split-bookmarks":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                pdf_path = Path(body.get("pdf_path", "")).expanduser().resolve()
                if not pdf_path.exists():
                    self._send_json({"error": f"PDF not found: {pdf_path}"}, status=400)
                    return
                try:
                    binding = compute_pdf_binding(pdf_path)
                    base_dir = manager.resolve_export_dir(binding["document_id"], body.get("output_dir"))
                    out_dir = base_dir / f"{pdf_path.stem} - Split PDFs"
                    info = split_pdf_by_bookmarks(pdf_path, out_dir, max_level=body.get("max_level"))
                    self._send_json(info)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/extract-pdf", path)
            if m:
                job = manager.get(m.group(1))
                if not job or not job.pdf_path.exists():
                    self._send_json({"error": "Job or source PDF not found"}, status=404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                pages_spec = str(body.get("pages", "")).strip()
                try:
                    extract_dir = job.output_dir / "extracts"
                    extract_dir.mkdir(parents=True, exist_ok=True)
                    out_pdf = extract_dir / f"{Path(job.filename).stem}_extract_{uuid.uuid4().hex[:6]}.pdf"
                    out_pdf = Path(extract_pdf_pages(job.pdf_path, pages_spec, out_pdf)["output_pdf"])
                    self._send_file(out_pdf, download_name=f"{Path(job.filename).stem} - Extract.pdf")
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/split-bookmarks", path)
            if m:
                job = manager.get(m.group(1))
                if not job or not job.pdf_path.exists():
                    self._send_json({"error": "Job or source PDF not found"}, status=404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                try:
                    out_dir = job.output_dir / "split_pdfs"
                    info = split_pdf_by_bookmarks(job.pdf_path, out_dir, max_level=body.get("max_level"))
                    self._send_json(info)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/reprocess-page", path)
            if m:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                try:
                    pdf_page = int(body["page"])
                    preset = str(body.get("preset", "vlm_300dpi"))
                    result = manager.reprocess_page(m.group(1), pdf_page, preset=preset)
                    self._send_json(result)
                except KeyError:
                    self._send_json({"error": "Job not found"}, status=404)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/rebuild-exports", path)
            if m:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                try:
                    info = manager.rebuild_exports(
                        m.group(1),
                        export_pdf=bool(body.get("export_pdf", True)),
                        export_md=bool(body.get("export_md", True)),
                    )
                    self._send_json(info)
                except KeyError:
                    self._send_json({"error": "Job not found"}, status=404)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/open-folder", path)
            if m:
                job = manager.get(m.group(1))
                if not job or not job.output_dir.exists():
                    self._send_json({"error": "Output folder not found"}, status=404)
                    return
                try:
                    if hasattr(os, "startfile"):
                        os.startfile(str(job.output_dir))
                    self._send_json({"ok": True, "path": str(job.output_dir)})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=500)
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/cancel", path)
            if m:
                job = manager.get(m.group(1))
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                job.cancel_event.set()
                self._send_json(job.to_public())
                return

            m = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/resume", path)
            if m:
                old = manager.get(m.group(1))
                if not old:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                state = manager.start_job(
                    pdf_path=old.pdf_path,
                    output_dir=Path(body["output_dir"]).expanduser().resolve() if body.get("output_dir") else old.output_dir,
                    checkpoint_dir=old.resolved_checkpoint_dir(),
                    filename=old.filename,
                    mode=body.get("mode", old.mode),
                    pages_spec=body.get("pages", old.pages_spec),
                    export_pdf=bool(body.get("export_pdf", old.export_pdf)),
                    export_md=bool(body.get("export_md", old.export_md)),
                    force=bool(body.get("force", False)),
                    existing_job_id=old.job_id,
                )
                self._send_json(state.to_public(), status=202)
                return

            self._send_json({"error": "Not found"}, status=404)

    return FolioHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="Start Folio local GPU companion server (127.0.0.1 only)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default: 8765)")
    parser.add_argument("--jobs-dir", type=Path, default=DEFAULT_JOBS_DIR, help="Directory for local jobs & checkpoints")
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "localhost"):
        raise ValueError("For confidentiality, Folio local GPU server only binds to 127.0.0.1 / localhost.")

    manager = JobManager(args.jobs_dir)
    handler = make_handler(manager, DIST_DIR)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    gpu = get_gpu_info()
    gpu_desc = f"{gpu['gpu_name']} ({gpu['vram_free_mb']} MB free)" if gpu["cuda_available"] else "CPU fallback"
    print(f"Folio Local GPU Server v{__version__}", flush=True)
    print(f"URL:  http://{args.host}:{args.port}/", flush=True)
    print(f"GPU:  {gpu_desc}", flush=True)
    print(f"Jobs: {args.jobs_dir}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
