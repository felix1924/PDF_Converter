"""Isolated persistent GPU OCR worker subprocess + watchdog supervisor.

Prevents any single problematic page (e.g., ViT VRAM spillover / WDDM Shared-RAM thrashing)
from ever hanging a 1,000+ page bundle or blocking Cancel:
- Runs PaddleOCR-VL / Fast engines in a separate child process.
- Uses stdin sequence numbers + atomic JSON files in a private comm dir (100% immune to Paddle C++ stdout noise).
- Enforces a hard per-page timeout (default 120s) and checks cancel_event every 0.25s for instant cancellation.
- Automatically kills wedged workers (instantly freeing 100% of VRAM) and falls back that single page to
  lightweight PaddleFastEngine (~0.7 GB VRAM, ~1-5s/page), then respawns a clean VLM worker for subsequent pages.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pymupdf as fitz

from .checkpoint import CheckpointStore, atomic_write_text, compute_pdf_binding
from .classifier import inspect_page
from .coverage import assess, supplement
from .engines import compare_pdf_text, PaddleFastEngine, PaddleVLEngine, _is_oom_error, build_native_page_result
from .hardware import query_nvidia_smi
from .visual import recover_visual


def _should_escalate_to_vlm(res) -> bool:
    if res.is_large_page:
        return True
    if res.mean_confidence is not None and res.mean_confidence < 0.88:
        return True
    if res.language_profile in ("bilingual", "table"):
        return True
    if res.warnings:
        return True
    return False


def worker_loop(
    source_pdf: Path,
    job_dir: Path,
    comm_dir: Path,
    engine_kind: str,
    device: str,
    vlm_dpi: int,
    vlm_max_side: int,
    vlm_tile_dpi: int,
    fast_dpi: int,
    fast_large_page_limit: int,
) -> None:
    """Child-process main loop: keeps model warm across pages until stdin closes or killed by watchdog."""
    binding = compute_pdf_binding(source_pdf)
    store = CheckpointStore(
        job_dir=job_dir,
        binding=binding,
        mode=engine_kind,
        settings={"worker_kind": engine_kind, "device": device},
    )

    vl_engine = (
        PaddleVLEngine(device=device, dpi=vlm_dpi, max_side=vlm_max_side, tile_dpi=vlm_tile_dpi)
        if engine_kind in ("vlm", "hybrid")
        else None
    )
    fast_engine = (
        PaddleFastEngine(device=device, dpi=fast_dpi, large_page_limit=fast_large_page_limit)
        if engine_kind in ("fast", "hybrid", "vlm")
        else None
    )

    with fitz.open(str(source_pdf)) as doc:
        for raw_line in sys.stdin:
            seq = raw_line.strip()
            if not seq:
                continue
            if seq == "QUIT":
                break
            req_path = comm_dir / f"req_{seq}.json"
            res_path = comm_dir / f"res_{seq}.json"
            req = json.loads(req_path.read_text(encoding="utf-8"))
            pdf_page = int(req["pdf_page"])
            mode = str(req.get("mode", engine_kind))
            auto_verify = bool(req.get("auto_verify", True))

            load_delta = 0.0
            try:
                page = doc[pdf_page - 1]
                insp = inspect_page(page)
                if mode in ("visual", "supplement"):
                    result = store.load_page(pdf_page)
                    if not result or result.error:
                        raise RuntimeError("Visual recheck needs a readable checkpoint.")
                elif insp.page_kind == "native_digital":
                    result = build_native_page_result(page, insp, binding["document_id"])
                elif mode == "vlm":
                    assert vl_engine is not None
                    had_vl = vl_engine._vl is not None
                    try:
                        result = vl_engine.process_page(
                            page,
                            insp,
                            binding["document_id"],
                            auto_verify_flagged=auto_verify,
                            fast_verifier=fast_engine,
                        )
                        if not had_vl:
                            load_delta += vl_engine.load_time_s
                    except Exception as vl_exc:
                        if not _is_oom_error(vl_exc) or fast_engine is None:
                            raise
                        had_fast = fast_engine._cjk_ocr is not None
                        result = fast_engine.process_page(page, insp, binding["document_id"])
                        if not had_fast:
                            load_delta += fast_engine.load_time_s
                        result.warnings.insert(0, "GPU 記憶體不足以執行 VLM，此頁已自動降級為快速分流引擎，請對照原頁。")
                elif mode == "fast":
                    assert fast_engine is not None
                    had_fast = fast_engine._cjk_ocr is not None
                    result = fast_engine.process_page(page, insp, binding["document_id"])
                    if not had_fast:
                        load_delta += fast_engine.load_time_s
                elif mode == "hybrid":
                    assert fast_engine is not None and vl_engine is not None
                    had_fast = fast_engine._cjk_ocr is not None
                    result = fast_engine.process_page(page, insp, binding["document_id"])
                    if not had_fast:
                        load_delta += fast_engine.load_time_s
                    if _should_escalate_to_vlm(result):
                        had_vl = vl_engine._vl is not None
                        result = vl_engine.process_page(
                            page,
                            insp,
                            binding["document_id"],
                            auto_verify_flagged=auto_verify,
                            fast_verifier=fast_engine,
                        )
                        if not had_vl:
                            load_delta += vl_engine.load_time_s
                else:
                    raise ValueError(f"Unsupported worker mode: {mode}")

                if result.engine == "paddle_fast_routed":
                    compare_pdf_text(result, insp)
                if mode != "supplement":
                    recover_visual(page, result, fast_engine)
                assess(page, result)
                if mode in ("visual", "supplement"):
                    supplement(page, insp, result, fast_engine)
                store.save_page(result)
                vram_used = query_nvidia_smi().get("vram_used_mb") if device.startswith("gpu") else None
                atomic_write_text(
                    res_path,
                    json.dumps(
                        {
                            "ok": True,
                            "pdf_page": pdf_page,
                            "load_time_s": round(load_delta, 2),
                            "vram_used_mb": vram_used,
                        }
                    ),
                )
            except Exception as exc:
                atomic_write_text(
                    res_path,
                    json.dumps(
                        {
                            "ok": False,
                            "pdf_page": pdf_page,
                            "load_time_s": round(load_delta, 2),
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    ),
                )


class SupervisedGPUWorker:
    """Supervises a persistent child GPU worker with hard per-page timeout, instant cancel, and VRAM recycle."""

    def __init__(
        self,
        source_pdf: Path,
        job_dir: Path,
        engine_kind: str,
        device: str,
        vlm_dpi: int,
        vlm_max_side: int,
        vlm_tile_dpi: int,
        fast_dpi: int,
        fast_large_page_limit: int,
        page_timeout_s: float = 120.0,
        vram_recycle_mb: int = 8500,
    ) -> None:
        self.source_pdf = Path(source_pdf).resolve()
        self.job_dir = Path(job_dir).resolve()
        self.engine_kind = engine_kind
        self.device = device
        self.vlm_dpi = vlm_dpi
        self.vlm_max_side = vlm_max_side
        self.vlm_tile_dpi = vlm_tile_dpi
        self.fast_dpi = fast_dpi
        self.fast_large_page_limit = fast_large_page_limit
        self.page_timeout_s = page_timeout_s
        self.vram_recycle_mb = vram_recycle_mb

        self._tmp = tempfile.TemporaryDirectory(prefix="folio_worker_")
        self.comm_dir = Path(self._tmp.name)
        self._proc: subprocess.Popen[str] | None = None
        self._seq = 0
        self._first_page_after_spawn = True

    def _spawn(self) -> None:
        self.kill()
        cmd = [
            sys.executable,
            "-m",
            "backend.worker",
            "--pdf", str(self.source_pdf),
            "--job-dir", str(self.job_dir),
            "--comm-dir", str(self.comm_dir),
            "--engine-kind", self.engine_kind,
            "--device", self.device,
            "--vlm-dpi", str(self.vlm_dpi),
            "--vlm-max-side", str(self.vlm_max_side),
            "--vlm-tile-dpi", str(self.vlm_tile_dpi),
            "--fast-dpi", str(self.fast_dpi),
            "--fast-large-page-limit", str(self.fast_large_page_limit),
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            cwd=str(Path(__file__).resolve().parent.parent),
            text=True,
        )
        self._first_page_after_spawn = True

    def kill(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.kill()
                    self._proc.wait(timeout=10)
            except Exception:
                pass
            finally:
                self._proc = None

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None and self._proc.stdin:
            try:
                self._proc.stdin.write("QUIT\n")
                self._proc.stdin.flush()
                self._proc.wait(timeout=5)
            except Exception:
                self.kill()
        else:
            self.kill()
        self._tmp.cleanup()

    def run_page(
        self,
        pdf_page: int,
        mode: str,
        cancel_event: threading.Event | None = None,
        timeout_override_s: float | None = None,
    ) -> dict[str, Any]:
        """Process one page in the isolated worker; returns status dict ('ok', 'timed_out', 'cancelled', 'crashed')."""
        if self._proc is None or self._proc.poll() is not None:
            self._spawn()

        self._seq += 1
        seq = str(self._seq)
        req_path = self.comm_dir / f"req_{seq}.json"
        res_path = self.comm_dir / f"res_{seq}.json"
        res_path.unlink(missing_ok=True)
        atomic_write_text(req_path, json.dumps({"pdf_page": pdf_page, "mode": mode}))

        assert self._proc is not None and self._proc.stdin is not None
        try:
            self._proc.stdin.write(seq + "\n")
            self._proc.stdin.flush()
        except Exception:
            self._spawn()
            assert self._proc is not None and self._proc.stdin is not None
            self._proc.stdin.write(seq + "\n")
            self._proc.stdin.flush()

        base_timeout = timeout_override_s if timeout_override_s is not None else self.page_timeout_s
        # Allow +30s extra on the first page after spawn for initial model loading
        deadline = time.monotonic() + base_timeout + (30.0 if self._first_page_after_spawn else 0.0)

        while True:
            if res_path.exists():
                self._first_page_after_spawn = False
                data = json.loads(res_path.read_text(encoding="utf-8"))
                req_path.unlink(missing_ok=True)
                res_path.unlink(missing_ok=True)
                # Proactively recycle worker if VRAM climbed above safety threshold to prevent WDDM spillover
                vram = data.get("vram_used_mb")
                if isinstance(vram, int) and vram >= self.vram_recycle_mb:
                    print(
                        f"[Watchdog] VRAM at {vram} MB (>= {self.vram_recycle_mb} MB) after P{pdf_page}; "
                        "recycling GPU worker cleanly.",
                        flush=True,
                    )
                    self.kill()
                return data

            if cancel_event and cancel_event.is_set():
                print(f"[Watchdog] Cancel received during P{pdf_page}; terminating GPU worker immediately.", flush=True)
                self.kill()
                req_path.unlink(missing_ok=True)
                return {"ok": False, "cancelled": True, "pdf_page": pdf_page}

            if self._proc.poll() is not None:
                code = self._proc.returncode
                self._proc = None
                req_path.unlink(missing_ok=True)
                return {
                    "ok": False,
                    "crashed": True,
                    "pdf_page": pdf_page,
                    "error": f"GPU worker exited unexpectedly with code {code}",
                }

            if time.monotonic() > deadline:
                print(
                    f"[Watchdog] P{pdf_page} exceeded {base_timeout:.0f}s timeout; killing wedged GPU worker to free VRAM.",
                    flush=True,
                )
                self.kill()
                req_path.unlink(missing_ok=True)
                return {
                    "ok": False,
                    "timed_out": True,
                    "pdf_page": pdf_page,
                    "error": f"Timeout after {base_timeout:.0f}s",
                }

            time.sleep(0.25)


def main() -> None:
    parser = argparse.ArgumentParser(description="Folio isolated GPU OCR worker subprocess")
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--job-dir", type=Path, required=True)
    parser.add_argument("--comm-dir", type=Path, required=True)
    parser.add_argument("--engine-kind", default="vlm")
    parser.add_argument("--device", default="gpu:0")
    parser.add_argument("--vlm-dpi", type=int, default=150)
    parser.add_argument("--vlm-max-side", type=int, default=1600)
    parser.add_argument("--vlm-tile-dpi", type=int, default=200)
    parser.add_argument("--fast-dpi", type=int, default=300)
    parser.add_argument("--fast-large-page-limit", type=int, default=3000)
    args = parser.parse_args()

    worker_loop(
        source_pdf=args.pdf,
        job_dir=args.job_dir,
        comm_dir=args.comm_dir,
        engine_kind=args.engine_kind,
        device=args.device,
        vlm_dpi=args.vlm_dpi,
        vlm_max_side=args.vlm_max_side,
        vlm_tile_dpi=args.vlm_tile_dpi,
        fast_dpi=args.fast_dpi,
        fast_large_page_limit=args.fast_large_page_limit,
    )


if __name__ == "__main__":
    main()
