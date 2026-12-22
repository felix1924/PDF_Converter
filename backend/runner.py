"""Job orchestrator & CLI for Folio local GPU OCR (VLM, Hybrid, Fast modes) with checkpointing & recovery."""
from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz

from .checkpoint import CheckpointStore, atomic_write_text, compute_pdf_binding
from .classifier import inspect_page
from .coverage import INTERRUPTED, assess, needs_column, needs_reading, needs_regions, supplement
from .engines import compare_pdf_text, PaddleFastEngine, PaddleVLEngine, _is_oom_error, build_native_page_result, get_gpu_info
from .exporters import export_case_brief_template, export_markdown, export_searchable_pdf, split_markdown_by_bookmarks
from .hardware import detect_hardware_profile, query_nvidia_smi
from .handover import automatic_handover, create_handover
from .qc import evaluate_page_qc
from .outputs import export_stem, page_range
from .schema import PageResult
from .splitter import extract_pdf_pages, split_pdf_by_bookmarks
from .worker import SupervisedGPUWorker
from .visual import needs_visual, recover_visual
from .similarity import suggest


def estimate_robust_page_seconds(recent_durations: list[float]) -> float:
    """Honest wall-clock per-page estimate that accounts for watchdog timeouts & slow table pages.

    Blends the overall run wall-clock average (50%) with the recent 50-page wall-clock average (50%),
    preventing both short-window jitter and overly optimistic median-only estimates that ignore timeouts.
    """
    vals = [float(v) for v in recent_durations if v is not None and v >= 0]
    if not vals:
        return 0.0
    if len(vals) < 4:
        return round(statistics.mean(vals), 2)
    overall_mean = statistics.mean(vals)
    recent_mean = statistics.mean(vals[-50:])
    return round(0.5 * overall_mean + 0.5 * recent_mean, 2)


def parse_page_spec(spec: str | None, total_pages: int) -> list[int]:
    """Parse '1-5,10,13,83' into sorted unique 1-based page numbers."""
    if not spec or spec.strip().lower() == "all":
        return list(range(1, total_pages + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            lo, hi = int(a.strip()), int(b.strip())
            for p in range(max(1, lo), min(total_pages, hi) + 1):
                pages.add(p)
        else:
            p = int(part)
            if 1 <= p <= total_pages:
                pages.add(p)
    return sorted(pages)


def _should_escalate_to_vlm(res: PageResult) -> bool:
    """In hybrid mode, escalate low-confidence, bilingual, A3 table, or warning-bearing pages to VLM."""
    if res.is_large_page:
        return True
    if res.mean_confidence is not None and res.mean_confidence < 0.88:
        return True
    if res.language_profile in ("bilingual", "table"):
        return True
    if res.warnings:
        return True
    return False


def _check_cached_fields(source_pdf: Path, results: list[PageResult]) -> None:
    """Apply new field checks on export without running OCR again or changing old checkpoints."""
    pending = [r for r in results if not r.error and r.engine != "native_pymupdf"
               and (not r.settings.get("coverage", {}).get("tables_checked") or
                    not r.settings.get("field_reference") and not r.settings.get("screenshot_checked"))]
    if pending:
        with fitz.open(source_pdf) as doc:
            for result in pending:
                page = doc[result.pdf_page - 1]
                assess(page, result)
                if not result.settings.get("field_reference") and not result.settings.get("screenshot_checked"):
                    compare_pdf_text(result, inspect_page(page))


def run_conversion_job(
    source_pdf: Path,
    output_dir: Path,
    mode: str = "vlm",
    pages_spec: str | None = None,
    export_pdf: bool = True,
    export_md: bool = True,
    force: bool = False,
    vlm_dpi: int | None = None,
    fast_dpi: int | None = None,
    device: str | None = None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    output_stem: str | None = None,
    page_timeout_s: float = 120.0,
    checkpoint_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute or resume a full/partial PDF conversion job using an isolated watchdog GPU worker."""
    source_pdf = Path(source_pdf).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if not source_pdf.exists():
        raise FileNotFoundError(f"Source PDF not found: {source_pdf}")

    binding = compute_pdf_binding(source_pdf)
    total_doc_pages = binding["page_count"]
    target_pages = parse_page_spec(pages_spec, total_doc_pages)
    if not target_pages:
        raise ValueError("No valid target pages selected.")

    hw = detect_hardware_profile(verify_paddle=True)
    gpu = hw.to_dict()
    use_device = device if (device and (device == "cpu" or hw.cuda_available)) else hw.device
    eff_vlm_dpi = vlm_dpi or hw.vlm_dpi
    eff_fast_dpi = fast_dpi or hw.fast_dpi

    job_dir = Path(checkpoint_dir).resolve() if checkpoint_dir else (output_dir / "_checkpoint" / binding["document_id"])
    settings = {
        "mode": mode,
        "vlm_dpi": eff_vlm_dpi,
        "vlm_max_side": hw.vlm_max_side,
        "fast_dpi": eff_fast_dpi,
        "device": use_device,
        "hardware_tier": hw.tier,
        "page_timeout_s": page_timeout_s,
        "export_dir": str(output_dir),
    }
    store = CheckpointStore(job_dir=job_dir, binding=binding, mode=mode, settings=settings)

    def emit(event: dict[str, Any]) -> None:
        if progress_cb:
            progress_cb(event)

    already_done = set() if force else (store.completed_pages(mode) & set(target_pages))
    # Upgrade compatible older pages in the isolated worker without repeating the VLM pass.
    review_only = set()
    with fitz.open(source_pdf) as cached_doc:
        for p in sorted(already_done):
            if cancel_event and cancel_event.is_set():
                break
            cached = store.load_page(p)
            if cached:
                assess(cached_doc[p - 1], cached)
                if needs_visual(cached) or needs_reading(cached):
                    review_only.add(p)
    already_done -= review_only
    pending = [p for p in target_pages if p not in already_done]

    emit({
        "phase": "starting",
        "document": source_pdf.name,
        "mode": mode,
        "device": use_device,
        "total_target": len(target_pages),
        "already_completed": len(already_done),
        "pending": len(pending),
        "gpu": gpu,
    })

    proc_started = time.perf_counter()
    processed_now = 0
    recent_durations: list[float] = []
    failed_pages: list[int] = []
    model_load_s = 0.0
    cancelled = False

    primary_worker = SupervisedGPUWorker(
        source_pdf=source_pdf,
        job_dir=job_dir,
        engine_kind=mode,
        device=use_device,
        vlm_dpi=eff_vlm_dpi,
        vlm_max_side=hw.vlm_max_side,
        vlm_tile_dpi=hw.vlm_tile_dpi,
        fast_dpi=eff_fast_dpi,
        fast_large_page_limit=hw.fast_large_page_limit,
        page_timeout_s=page_timeout_s,
    )

    try:
        with fitz.open(str(source_pdf)) as doc:
            for pdf_page in pending:
                if cancel_event and cancel_event.is_set():
                    cancelled = True
                    break

                page = doc[pdf_page - 1]
                page_wall_start = time.perf_counter()
                page_started_ts = time.time()
                insp = inspect_page(page)
                emit({
                    "phase": "processing",
                    "current_page": pdf_page,
                    "pdf_label": insp.pdf_label,
                    "page_kind": insp.page_kind,
                    "page_step": "checking_type",
                    "page_step_label": "1/4 · Checking page type (digital text vs scanned image)",
                    "page_started_at": page_started_ts,
                    "page_timeout_s": page_timeout_s,
                    "completed": len(already_done) + processed_now,
                    "total_target": len(target_pages),
                })

                vram_used: int | None = None
                try:
                    if insp.page_kind == "native_digital":
                        emit({
                            "phase": "processing",
                            "current_page": pdf_page,
                            "pdf_label": insp.pdf_label,
                            "page_step": "reading_native",
                            "page_step_label": "2/4 · Reading clean digital text directly (instant, no OCR needed)",
                            "page_started_at": page_started_ts,
                            "page_timeout_s": page_timeout_s,
                            "completed": len(already_done) + processed_now,
                            "total_target": len(target_pages),
                        })
                        result = build_native_page_result(page, insp, binding["document_id"])
                        store.save_page(result)
                    else:
                        step_msg = (
                            "2/4 · Reading page with High-Accuracy AI (auto-recovery at 120s)"
                            if mode in ("vlm", "hybrid")
                            else "2/4 · Reading page with Fast AI engine"
                        )
                        emit({
                            "phase": "processing",
                            "current_page": pdf_page,
                            "pdf_label": insp.pdf_label,
                            "page_step": "reading_ai",
                            "page_step_label": step_msg,
                            "page_started_at": page_started_ts,
                            "page_timeout_s": page_timeout_s,
                            "completed": len(already_done) + processed_now,
                            "total_target": len(target_pages),
                        })
                        w_status = primary_worker.run_page(pdf_page, mode="visual" if pdf_page in review_only else mode,
                                                           cancel_event=cancel_event)
                        if pdf_page in review_only and not w_status.get("ok") and not w_status.get("cancelled"):
                            previous = store.load_page(pdf_page)
                            if previous:
                                previous.warnings.append(INTERRUPTED)
                                store.save_page(previous)
                                w_status = {"ok": True}
                        model_load_s += float(w_status.get("load_time_s") or 0.0)
                        vram_used = w_status.get("vram_used_mb")

                        if w_status.get("cancelled"):
                            cancelled = True
                            break

                        if w_status.get("ok"):
                            loaded = store.load_page(pdf_page)
                            if loaded is None:
                                raise RuntimeError("Worker reported ok but checkpoint file was missing.")
                            result = loaded
                        elif mode in ("vlm", "hybrid") and (w_status.get("timed_out") or w_status.get("crashed")):
                            # Automatic single-page recovery via lightweight Fast GPU engine (~0.7 GB VRAM, ~1-5s)
                            reason = w_status.get("error") or "VLM worker stalled"
                            emit({
                                "phase": "processing",
                                "current_page": pdf_page,
                                "pdf_label": insp.pdf_label,
                                "page_step": "recovering_fast",
                                "page_step_label": "3/4 · Page exceeded 120s limit — auto-recovering with Fast AI engine",
                                "page_started_at": page_started_ts,
                                "page_timeout_s": page_timeout_s,
                                "completed": len(already_done) + processed_now,
                                "total_target": len(target_pages),
                            })
                            store.log_error(pdf_page, f"VLM fallback triggered: {reason}", mode)
                            fb_worker = SupervisedGPUWorker(
                                source_pdf=source_pdf,
                                job_dir=job_dir,
                                engine_kind="fast",
                                device=use_device,
                                vlm_dpi=eff_vlm_dpi,
                                vlm_max_side=hw.vlm_max_side,
                                vlm_tile_dpi=hw.vlm_tile_dpi,
                                fast_dpi=eff_fast_dpi,
                                fast_large_page_limit=hw.fast_large_page_limit,
                                page_timeout_s=60.0,
                            )
                            try:
                                fb_status = fb_worker.run_page(pdf_page, mode="fast", cancel_event=cancel_event)
                            finally:
                                fb_worker.close()
                            if fb_status.get("cancelled"):
                                cancelled = True
                                break
                            if not fb_status.get("ok"):
                                raise RuntimeError(f"{reason}; Fast fallback also failed: {fb_status.get('error')}")
                            loaded = store.load_page(pdf_page)
                            if loaded is None:
                                raise RuntimeError("Fast fallback reported ok but checkpoint was missing.")
                            loaded.settings = dict(loaded.settings or {})
                            loaded.settings["vlm_fallback"] = True
                            loaded.warnings.insert(
                                0,
                                f"此頁 VLM 逾時／異常（{reason}），已自動強制中止並降級由快速分流引擎完成，建議對照原頁或抽出給 Gemini 精讀。",
                            )
                            loaded.warnings = list(dict.fromkeys(loaded.warnings))
                            store.save_page(loaded)
                            result = loaded
                            vram_used = fb_status.get("vram_used_mb")
                        else:
                            raise RuntimeError(str(w_status.get("error") or "Worker error"))
                        # A slow primary read may have nearly exhausted its watchdog.
                        # Commit it first and give the independent reading a separate deadline.
                        if pdf_page not in review_only and needs_reading(result):
                            if needs_column(result) or needs_regions(result):
                                emit({"phase": "processing", "current_page": pdf_page,
                                      "pdf_label": insp.pdf_label, "page_step": "local_recovery",
                                      "page_step_label": "Rechecking flagged table rows, amounts or blurred text…",
                                      "page_started_at": time.time(), "page_timeout_s": page_timeout_s,
                                      "completed": len(already_done) + processed_now,
                                      "total_target": len(target_pages)})
                            try:
                                extra = primary_worker.run_page(pdf_page, mode="supplement",
                                                                cancel_event=cancel_event)
                                if extra.get("cancelled"):
                                    cancelled = True
                                    break
                                updated = store.load_page(pdf_page) if extra.get("ok") else None
                            except Exception:
                                updated = None
                            if updated:
                                result = updated
                            else:
                                result.warnings.append(INTERRUPTED)
                                store.save_page(result)
                except Exception as exc:
                    err_msg = f"{type(exc).__name__}: {exc}"
                    failed_pages.append(pdf_page)
                    store.log_error(pdf_page, err_msg, mode)
                    err_result = PageResult(
                        document_id=binding["document_id"],
                        pdf_page=pdf_page,
                        pdf_label=insp.pdf_label,
                        printed_page=None,
                        page_width_pt=insp.width_pt,
                        page_height_pt=insp.height_pt,
                        page_rotation=insp.rotation,
                        page_kind=insp.page_kind,
                        is_large_page=insp.is_large_page,
                        engine="error",
                        model_version=mode,
                        settings=settings,
                        render_width=int(round(insp.width_pt)),
                        render_height=int(round(insp.height_pt)),
                        markdown="",
                        plain_text="",
                        error=err_msg,
                    )
                    err_result.warnings = evaluate_page_qc(err_result)
                    store.save_page(err_result)
                    result = err_result

                processed_now += 1
                page_wall_s = round(time.perf_counter() - page_wall_start, 2)
                recent_durations.append(page_wall_s)
                if vram_used is None and use_device.startswith("gpu"):
                    vram_used = query_nvidia_smi().get("vram_used_mb")
                store.log_timing(result, vram_used_mb=vram_used, wall_s=page_wall_s)

                avg_s = estimate_robust_page_seconds(recent_durations)
                remaining_pages = len(pending) - processed_now
                eta_s = round(avg_s * remaining_pages, 1)

                stage_str = " ".join(f"{k}={v}s" for k, v in (result.timings or {}).items() if k != "total_s")
                print(
                    f"[{len(already_done) + processed_now}/{len(target_pages)}] "
                    f"P{pdf_page} ({result.pdf_label}) {result.engine} wall={page_wall_s:.1f}s (ocr={result.duration_s:.1f}s)"
                    + (f" [{stage_str}]" if stage_str else "")
                    + (f" | VRAM={vram_used}MB" if vram_used else "")
                    + f" | warnings={len(result.warnings)} | ETA={eta_s / 60.0:.1f}m",
                    flush=True,
                )

                emit({
                    "phase": "page_done",
                    "current_page": pdf_page,
                    "pdf_label": result.pdf_label,
                    "engine": result.engine,
                    "duration_s": result.duration_s,
                    "wall_s": page_wall_s,
                    "timings": result.timings,
                    "warnings": len(result.warnings),
                    "warning_preview": result.warnings[0] if result.warnings else "",
                    "error": result.error,
                    "completed": len(already_done) + processed_now,
                    "total_target": len(target_pages),
                    "model_load_s": round(model_load_s, 2),
                    "avg_page_s": round(avg_s, 2),
                    "eta_s": eta_s,
                })
    finally:
        primary_worker.close()

    # A cancelled forced re-run must never silently import stale pages from an earlier run.
    current = already_done.union(pending[:processed_now])
    results: list[PageResult] = []
    for p in target_pages:
        if p not in current:
            continue
        loaded = store.load_page(p)
        if loaded is None and p not in failed_pages:
            failed_pages.append(p)
        if loaded is not None:
            results.append(loaded)

    _check_cached_fields(source_pdf, results)
    if export_md:
        suggest(source_pdf, results)
    stem = export_stem(output_dir, output_stem or source_pdf.stem, results, total_doc_pages,
                       cancelled or len(results) != len(target_pages))
    out_pdf_path: Path | None = None
    out_md_path: Path | None = None
    out_brief_path: Path | None = None

    if results and export_md:
        emit({"phase": "exporting_md", "pages": len(results)})
        out_md_path = export_markdown(
            source_pdf=source_pdf,
            binding=binding,
            results=results,
            output_md=output_dir / f"{stem} - Folio.md",
        )
        out_brief_path = export_case_brief_template(
            source_pdf=source_pdf,
            binding=binding,
            results=results,
            output_brief=output_dir / f"{stem} - Case Brief (AI Ground Rules).md",
            md_filename=out_md_path.name,
        )

    if results and export_pdf:
        emit({"phase": "exporting_pdf", "pages": len(results)})
        out_pdf_path = export_searchable_pdf(
            source_pdf=source_pdf,
            results=results,
            output_pdf=output_dir / f"{stem} - Searchable.pdf",
            progress_cb=lambda cur, tot: emit({"phase": "exporting_pdf", "completed": cur, "total_target": tot}),
        )

    handover = {}
    if out_md_path and not cancelled and len(results) == total_doc_pages:
        emit({"phase": "exporting_handover"})
        handover = automatic_handover(source_pdf, out_md_path, results)

    total_elapsed = round(time.perf_counter() - proc_started, 2)
    engine_counts: dict[str, int] = {}
    flagged_count = 0
    for r in results:
        engine_counts[r.engine] = engine_counts.get(r.engine, 0) + 1
        if r.warnings:
            flagged_count += 1

    timing_summary = store.summarize_timings(top_n=20)
    summary = {
        "document": str(source_pdf),
        "document_id": binding["document_id"],
        "mode": mode,
        "device": use_device,
        "cancelled": cancelled,
        "pages_spec": pages_spec,
        "exported_pages": [r.pdf_page for r in results],
        "target_pages": len(target_pages),
        "completed_pages": len(results),
        "processed_this_run": processed_now,
        "reused_from_checkpoint": len(already_done),
        "failed_pages": failed_pages,
        "flagged_pages": flagged_count,
        "engine_counts": engine_counts,
        "model_load_s": round(model_load_s, 2),
        "processing_s": round(max(0.0, total_elapsed - model_load_s), 2),
        "total_s": total_elapsed,
        "median_page_s": timing_summary["median_s"],
        "p95_page_s": timing_summary["p95_s"],
        "slowest_pages": timing_summary["slowest"],
        "timing_log": str(store.timing_log_path),
        "output_pdf": str(out_pdf_path) if out_pdf_path else None,
        "output_md": str(out_md_path) if out_md_path else None,
        "output_brief": str(out_brief_path) if out_brief_path else None,
        **handover,
        "output_dir": str(output_dir),
        "checkpoint_dir": str(job_dir),
    }
    store.save_export_warnings(results)
    atomic_write_text(job_dir / "summary.json", json.dumps(summary, ensure_ascii=False, indent=2))
    emit({"phase": "cancelled" if cancelled else "completed", "summary": summary})
    return summary


def reprocess_single_page(
    source_pdf: Path,
    output_dir: Path,
    pdf_page: int,
    preset: str = "vlm_300dpi",
    checkpoint_dir: Path | None = None,
) -> PageResult:
    """Reprocess one specific page with a targeted preset ('vlm_300dpi', 'vlm_tiled', 'fast') and update checkpoint."""
    source_pdf = Path(source_pdf).resolve()
    output_dir = Path(output_dir).resolve()
    binding = compute_pdf_binding(source_pdf)
    if not 1 <= pdf_page <= binding["page_count"]:
        raise ValueError(f"Page {pdf_page} out of range 1..{binding['page_count']}")

    hw = detect_hardware_profile(verify_paddle=True)
    job_dir = Path(checkpoint_dir).resolve() if checkpoint_dir else (output_dir / "_checkpoint" / binding["document_id"])
    store = CheckpointStore(job_dir=job_dir, binding=binding, mode="vlm", settings={"preset": preset, "export_dir": str(output_dir)})

    with fitz.open(str(source_pdf)) as doc:
        page = doc[pdf_page - 1]
        insp = inspect_page(page)
        if preset == "fast":
            engine = PaddleFastEngine(device=hw.device, dpi=hw.fast_dpi, large_page_limit=hw.fast_large_page_limit)
            result = engine.process_page(page, insp, binding["document_id"])
        else:
            vl = PaddleVLEngine(device=hw.device, dpi=hw.vlm_dpi, max_side=hw.vlm_max_side, tile_dpi=hw.vlm_tile_dpi)
            fast = PaddleFastEngine(device=hw.device, dpi=hw.fast_dpi, large_page_limit=hw.fast_large_page_limit)
            result = vl.process_page_preset(page, insp, binding["document_id"], preset=preset, fast_verifier=fast)

        recover_visual(page, result, engine if preset == "fast" else fast)
        assess(page, result)
        supplement(page, insp, result, engine if preset == "fast" else fast)
    if result.engine == "paddle_fast_routed":
        compare_pdf_text(result, insp)
    store.save_page(result)
    return result


def rebuild_exports_from_checkpoints(
    source_pdf: Path,
    output_dir: Path,
    export_pdf: bool = True,
    export_md: bool = True,
    output_stem: str | None = None,
    checkpoint_dir: Path | None = None,
) -> dict[str, Any]:
    """Rebuild .md and/or Searchable .pdf directly from existing page checkpoints (no OCR re-run)."""
    source_pdf = Path(source_pdf).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    binding = compute_pdf_binding(source_pdf)
    job_dir = Path(checkpoint_dir).resolve() if checkpoint_dir else (output_dir / "_checkpoint" / binding["document_id"])
    store = CheckpointStore(job_dir=job_dir, binding=binding, mode="vlm", settings={"rebuilt": True, "export_dir": str(output_dir)})

    results: list[PageResult] = []
    summary_path = job_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    selected = parse_page_spec(summary.get("pages_spec"), binding["page_count"])
    allowed = set(summary.get("exported_pages", selected))
    for p in selected:
        if p not in allowed:
            continue
        loaded = store.load_page(p)
        if loaded is not None:
            results.append(loaded)
    if not results:
        raise RuntimeError("No completed checkpoint pages found to rebuild exports.")

    _check_cached_fields(source_pdf, results)
    if export_md:
        suggest(source_pdf, results)
    partial = bool(summary.get("cancelled")) or len(results) != len(selected)
    stem = export_stem(output_dir, output_stem or source_pdf.stem, results, binding["page_count"], partial)
    out_md = export_markdown(source_pdf, binding, results, output_dir / f"{stem} - Folio.md") if export_md else None
    out_brief = (
        export_case_brief_template(
            source_pdf,
            binding,
            results,
            output_dir / f"{stem} - Case Brief (AI Ground Rules).md",
            md_filename=out_md.name if out_md else None,
        )
        if export_md
        else None
    )
    out_pdf = export_searchable_pdf(source_pdf, results, output_dir / f"{stem} - Searchable.pdf") if export_pdf else None
    handover = {}
    if out_md and not partial and len(results) == binding["page_count"]:
        handover = automatic_handover(source_pdf, out_md, results)
    info = {
        "completed_pages": len(results),
        "flagged_pages": sum(bool(r.warnings) for r in results),
        "failed_pages": [r.pdf_page for r in results if r.error],
        "output_md": str(out_md) if out_md else None,
        "output_brief": str(out_brief) if out_brief else None,
        "output_pdf": str(out_pdf) if out_pdf else None,
        **handover,
    }
    summary.update({key: value for key, value in info.items() if value is not None})
    summary.update(output_dir=str(output_dir), exported_pages=[r.pdf_page for r in results],
                   cancelled=partial, target_pages=len(selected))
    store.save_export_warnings(results)
    atomic_write_text(summary_path, json.dumps(summary, ensure_ascii=False, indent=2))
    return info


def main() -> None:
    parser = argparse.ArgumentParser(description="Folio local GPU OCR converter & lossless Gemini PDF splitter")
    parser.add_argument("pdf", type=Path, help="Input PDF path")
    parser.add_argument("output_dir", type=Path, help="Directory for checkpoints and output files")
    parser.add_argument("--mode", choices=("vlm", "hybrid", "fast"), default="vlm", help="OCR mode (default: vlm)")
    parser.add_argument("--pages", default=None, help="Optional page selection, e.g. '1-5,10,13,83'")
    parser.add_argument("--force", action="store_true", help="Reprocess selected pages even if cached")
    parser.add_argument("--no-pdf", action="store_true", help="Skip Searchable PDF generation")
    parser.add_argument("--no-md", action="store_true", help="Skip Markdown generation")
    parser.add_argument("--handover-from", type=Path, metavar="DRAFT", help="Package a full bound draft and original PDF (OCR off by default)")
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--recover", action="store_true", help="Recheck rows, aligned columns, blurred text and amounts in --handover-from")
    recovery.add_argument("--recover-columns", action="store_true", help="Also re-read flagged blank amount columns in --handover-from")
    parser.add_argument("--vlm-dpi", type=int, default=None, help="Render DPI for VLM mode (default: auto by GPU VRAM)")
    parser.add_argument("--fast-dpi", type=int, default=None, help="Render DPI for Fast mode (default: auto by GPU VRAM)")
    parser.add_argument("--device", default=None, help="Inference device override (default: auto-detect gpu:0 or cpu)")
    parser.add_argument("--split-bookmarks", action="store_true", help="Losslessly split PDF into per-bookmark PDFs (no OCR)")
    parser.add_argument("--extract-only", action="store_true", help="Losslessly extract --pages into a compact PDF for Gemini (no OCR)")
    args = parser.parse_args()

    if (args.recover or args.recover_columns) and not args.handover_from:
        parser.error("--recover and --recover-columns require --handover-from")
    if args.handover_from:
        if args.pages or args.split_bookmarks or args.extract_only:
            parser.error("--handover-from requires the entire original PDF")
        device = None
        if args.recover_columns or args.recover:
            device = args.device or detect_hardware_profile(verify_paddle=True).device
        info = create_handover(args.pdf, args.handover_from.read_text(encoding="utf8"),
                               args.output_dir / f"{args.pdf.stem} - AI Handover.zip",
                               column_device=device if args.recover_columns else None,
                               recovery_device=device if args.recover else None)
        print(f"AI handover: {info['output_handover']} | P1/P2/P3: {info['handover_counts']}")
        print(info["handover_error"] or f"AI transcript: {info['output_transcript']}")
        print("Automatic transcript corrections:", info["automatic_corrections"])
        return

    if args.split_bookmarks:
        info = split_pdf_by_bookmarks(args.pdf, args.output_dir)
        print(f"Split {info['count']} bookmark PDFs into {info['output_dir']}\nIndex: {info['index_md']}", flush=True)
        return

    if args.extract_only:
        if not args.pages:
            raise ValueError("--extract-only requires --pages (e.g. --pages 22,30,33,83-106)")
        with fitz.open(args.pdf) as source:
            chosen = parse_page_spec(args.pages, len(source))
        out_path = args.output_dir / f"{args.pdf.stem} - Extract (p{page_range(chosen)}).pdf"
        info = extract_pdf_pages(args.pdf, args.pages, out_path)
        print(f"Extracted {info['page_count']} pages ({info['size_bytes'] / 1048576:.2f} MB) -> {info['output_pdf']}", flush=True)
        return

    def _print_progress(ev: dict[str, Any]) -> None:
        phase = ev.get("phase")
        if phase == "starting":
            print(
                f"Document: {ev['document']} | Mode: {ev['mode']} | Device: {ev['device']} | "
                f"Target: {ev['total_target']} pages (cached: {ev['already_completed']}, pending: {ev['pending']})",
                flush=True,
            )
        elif phase == "page_done":
            eta_min = ev.get("eta_s", 0) / 60.0
            print(
                f"[{ev['completed']}/{ev['total_target']}] P{ev['current_page']} (lbl={ev['pdf_label']}) "
                f"{ev['engine']} {ev['duration_s']:.2f}s | warnings={ev['warnings']} | ETA={eta_min:.1f}m",
                flush=True,
            )
        elif phase == "completed":
            s = ev["summary"]
            if s.get("output_handover"):
                print("AI handover:", s["output_handover"], flush=True)
            if s.get("output_transcript"):
                print("AI transcript:", s["output_transcript"], flush=True)
                print("Automatic transcript corrections:", s["automatic_corrections"], flush=True)
            if s.get("handover_error"):
                print("AI handover warning:", s["handover_error"], flush=True)
            if s["failed_pages"]:
                print(f"INCOMPLETE. Failed pages: {s['failed_pages']}")
            print(
                f"\nDone in {s['total_s']}s (model load: {s['model_load_s']}s, processing: {s['processing_s']}s)\n"
                f"PDF: {s['output_pdf']}\nMD:  {s['output_md']}",
                flush=True,
            )

    run_conversion_job(
        source_pdf=args.pdf,
        output_dir=args.output_dir,
        mode=args.mode,
        pages_spec=args.pages,
        export_pdf=not args.no_pdf,
        export_md=not args.no_md,
        force=args.force,
        vlm_dpi=args.vlm_dpi,
        fast_dpi=args.fast_dpi,
        device=args.device,
        progress_cb=_print_progress,
    )


if __name__ == "__main__":
    main()
