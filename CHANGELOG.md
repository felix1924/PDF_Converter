# Folio — Changelog & Technical Patch Notes

This changelog documents architectural changes, implementation details, verified benchmarks, root-cause fixes, and known limitations in a structured format suitable for both engineers and AI coding assistants taking over or extending the repository.

> **Confidentiality note:** All benchmark figures below were measured on an internal 1,180-page bilingual (English / Traditional Chinese) legal bundle kept strictly outside this repository. No confidential case data, party names, figures, or bundle excerpts are included here.

---

## [0.27.0] — 2026-12-24 — Handover checks

- Preview the exact Markdown before downloading a part or all parts. Report unreadable pages, outstanding checks, gaps, identical text, previous deliveries and the broader scope of separate images.
- Flag possible client instructions by category and heading. Offer a common exclusion for selected text and images. Keep the checklist local and out of the token budget.
- Protect new file loads from delayed dialog close events. Require the matching local companion for the new picker.

## [0.26.0] — 2026-12-24 — Case work records

- Track reviewed and pending pages independently of sent text. Support opt-in browser persistence and version-checked JSON backup and restore of issue names, page references and chat receipts.

## [0.25.0] — 2026-12-24 — Compare editions

- Compare two saved transcripts or ZIPs. Separate changed and added text from moved pages, old-only pages, metadata and unreadable material. Offer the changed current pages and a separate excerpt report.

## [0.24.0] — 2026-12-24 — Choose by task

- Add six local task presets with short bilingual prompts, missing-category notices and a witness title filter. Review proposed ranges before applying them.

## [0.23.0] — 2026-12-24 — Issue folders

- Organise page references by dispute and role. Reuse a group or the entire issue without copying case text into a folder.

## [0.22.0] — 2026-12-24 — Page lookup and references

- Look up physical pages or PDF labels, disambiguate repeats and copy source references. Include clear paragraph markers on matching lines and preserve provisional and image warnings.

## [0.21.0] — 2026-12-24 — Read and refine search results

- Read matching lines, adjacent pages and saved P1 images locally. Adjust context per hit and keep deselected hits out of overlapping context. Reviewing nearby pages leaves the selection intact.

## [0.20.0] — 2026-12-24 — Traditional Chinese interface

- Default to Hong Kong Traditional Chinese and remember the English or Chinese interface choice locally. Translate the controls, guide, progress, review prompts and handover workflow while preserving document text and OCR settings.
- Accept Chinese page notation, full-width digits and alternatives separated by a standalone 或. Keep the existing English search syntax.
- Apply the file checksum requirement introduced in 0.19 to subsequent handover versions.

## [0.19.0] — 2026-12-24 — On-demand P1 images

- Open an existing AI Handover ZIP or a completed job. Export the available saved JPEGs for selected physical PDF pages with source labels and checked footers. Report missing images separately.
- Verify new handover text and image checksums. Retain structural checks for older ZIPs. Image requests remain independent of text delivery history.

## [0.18.0] — 2026-12-24 — Local token budgets

- Count the final Markdown using a cached o200k_base vocabulary or label the conservative UTF-8 estimate. Split at document or page boundaries, flag oversized single pages and offer individual parts or a ZIP.

## [0.17.0] — 2026-12-24 — Incremental delivery

- Track explicitly confirmed page ranges per conversation and transcript edition. Allow resending and new conversations. Support cumulative local receipts on the command line.

## [0.16.0] — 2026-12-24 — Local topic search

- Search bilingual text, titles, dates, amounts and optional recovery readings. Accept pasted Folio Search requests. Bound context to the section and distinguish unverified candidates from primary text.

## [0.15.0] — 2026-12-22 — Document classification and on-demand handover

- Add **10 Document index.md** to full handovers. Classify bookmark titles and estimate unbookmarked sections from bilingual headings. Keep uncertain sections selectable and show P1 and missing-text counts.
- Select documents by category, title, ID or physical page in the local app. Download the index or a scoped Markdown file from a completed job or saved transcript. The same functionality is available through `python -m backend.documents`.
- Preserve physical page order, source labels, warnings, image references and compact table instructions. No additional PDF reads, OCR or model calls are needed for selection.

## [0.14.0] — 2026-12-22 — Compact AI transcripts

- Compact eligible HTML tables and repeated page notes in the AI transcript. Retain explicit page references, priorities and critical amount warnings.
- Require exact restoration of each converted table and the entire transcript. Preserve the existing text when formatting is ambiguous or provides no size reduction.
- Report file size and conversion counts. Add a local command to compact or restore a saved AI transcript without opening the PDF or running OCR.

## [0.13.0] — 2026-12-22 — Limited corrections in the AI transcript

- Use saved readings to correct a single integer digit in a table amount when two crop readings, arithmetic, row identity and neighbouring rows agree. Preserve the working draft, searchable PDF and review status.
- Flag affected pages in the standalone and packaged transcript. Record every change in the local handover. Leave edited, reviewed, unstamped and legacy pages unchanged.
- Reuse matching page checks during automatic packaging. Make additional OCR optional when packaging a saved draft.

## [0.12.0] — 2026-12-22 — Automatic recovery assessment

- Add a prioritised recovery report to every handover. Compare saved readings with the current draft and group repeated text, aligned sequences and matching numeric cells. Recalculate subtotals from raw observations.
- Flag different numbers and negations in paired blur readings. Keep unmatched readings available for image checks.
- Re-read disputed table amounts in two local crops, check for recurring multiplication patterns and include source strips for comparison. Retain both versions and all original page priorities.
- Refresh the per-page assessment after edits in local Review without rerunning OCR.

## [0.11.0] — 2026-12-22 — Local table and blurred text recovery

- Detect underrepresented grid rows and columns aligned by whitespace. Re-read overlapping strips and retain page positions for each candidate.
- Compare sharpened and thresholded readings of potentially blurred text. Preserve original readings, existing amount checks and manual edits. Reuse completed passes on resume.
- Add review filters, a linked recovery summary and a check for conflicting final amounts. Flag candidate pages for image review. Leave the transcript and searchable PDF free of candidate values.
- Enable automatic local recovery when packaging saved drafts through the UI. Add `--recover` for the equivalent CLI path. Keep `--recover-columns` for the narrower v0.10 workflow.

## [0.10.0] — 2026-12-22 — Local amount-column recovery

- For suspected blank amount columns, find the ruled columns on the source image, run contrast-enhanced and thresholded OCR, and compare the results with full-page Fast OCR. Conflicts, signs and raw punctuation remain visible.
- Offer conditional checks of labelled subtotals and final amounts. Keep every candidate separate from the primary transcript and searchable PDF. The AI package puts candidates in the verification index.
- Resume compatible v0.9 checkpoints to attempt missing column passes. The Review pane now requests column recovery by default when packaging a working draft. Use `--handover-from` with `--recover-columns` for the same task at the command line.

## [0.9.0] — 2026-12-22 — Table checks and source verification

- Escalate suspected empty financial columns, lost table rows, margin marks and responsibility forms to P1. Keep supplemental OCR separate from the transcript and searchable PDF.
- Record SHA-256 on new PDF bindings, reject version mismatches and disclose older inputs with limited provenance. Add source metadata, a pending review log and instructions for distinguishing text-only, partial and full visual review.
- Add `python -m backend.verify` for source and review log checks. Repackaged volumes may be renumbered. Match older references by physical PDF page.

## [0.8.0] — 2026-12-15 — Automatic local AI handover

- Full Python Markdown conversions and full Markdown rebuilds now create a standalone AI transcript and a ZIP containing the same text, reading instructions, a verification index and labelled review image parts for P1 pages. No external AI call is made.
- Page checks distinguish image review, field checks and general review. Alternative readings and suspect near-blank output are isolated from the main transcript. Image parts contain scaled visible pages, with up to 40 pages per part and a target of 16 MiB of image data.
- Use **AI handover from this draft** to include edits or `--handover-from` to package an earlier complete working draft. A failed automatic handover leaves the working export intact.

## [0.7.0] — 2026-12-15 — Missing text and review priorities

- Check sparse scans against visible ink, including pages where only a heading survived.
- Keep a separate Fast OCR reading for suspected omissions and extreme runs. Preserve the primary result if a supplemental read times out.
- Flag short readings on near-blank scans and isolate extreme VLM runs from newly exported OCR text. Preserve raw checkpoints.
- Add review groups for possible omissions, unusual output and interview or form checks. Keep alternative readings separate across edits and reopens.

## [0.6.0] — 2026-12-14 — Visual review

- Route sparse image pages through local orientation, region and low-contrast checks.
- List candidate labels and possible crossed-out decimal readings separately from the transcript. Retain unresolved warnings.
- Suggest comparison pages within the export using layout, table spacing and shared identifiers. Provide independent rotation and zoom in Review.

## [0.5.0] — 2026-12-13 — Evidence review and export safeguards

- Retry short WhatsApp captures with line OCR. Flag missing Markdown bodies even when headers were recognized.
- Retain visible PDF text and avoid stripping mixed layers, links or annotations. Check page pixels when removing hidden text. Preserve original page labels in extracts.
- Give interrupted exports, selections and repeat runs separate filenames. Keep Markdown edits separate from PDF rebuilds.
- Round-trip the bookmark table, printed labels, edits and review state. Bind reprocessing to the loaded job.
- Compare selected monetary amounts, percentages, dates, periods, negations and names against a second reading. Differences require source review.

## [0.4.0] — 2026-12-13 — Custom Output Folder, Handwritten Invoice Recovery & Post-Audit Quality Fixes

### Summary

Delivers all high-priority findings from the completed 1,180-page full-bundle quality audit (1,180/1,180 completed, 0.995× lossless PDF size, all 80 bookmarks & 1,180 page labels preserved, 0 long glued English tokens across all 1,154 VLM pages):
1. Native OS **Choose output folder…** picker that saves only clean deliverables into the user's chosen case folder while keeping internal `_checkpoint/` files hidden inside Folio.
2. Automatic **handwritten invoice / carbon-copy receipt recovery** when `PP-DocLayoutV2` skips an unboxed document body (~1.2s recovery via 300 DPI line-by-line OCR, with zero false positives on site photos or blank pages).
3. Degenerate VLM symbol-repetition filter (stops punch-hole margin strips from emitting 1,000+ repeated `☐` characters into Markdown).
4. Zero-line `scan_with_hidden_ocr` redaction fix so defective legacy hidden OCR text layers are stripped even on drawings/photos with 0 detected text lines.

### Modified Files

- **`backend/__init__.py`**: Bumped version to `0.4.0` (`SCHEMA_VERSION` unchanged at `1`, 100% compatible with existing saved checkpoints).
- **`backend/engines.py`**:
  - Added `_clean_degenerate_symbol_runs()` to strip repeated geometric/punch-hole symbol hallucinations (`☐`×10+ or repeated punctuation ×20+) while preserving normal prose, numbers, and Markdown dividers.
  - Added `has_uncovered_document_ink()` using fast NumPy uncovered-area + paper-brightness + ink-density heuristics to detect scanned handwritten invoices/receipts missed by layout detection without false-triggering on photos, dark scans, or blank dividers.
  - Updated `PaddleVLEngine.process_page()` to automatically recover uncovered-ink pages via 300 DPI `PaddleFastEngine` (~1.2s) when substantial text is recovered, tagging `settings["invoice_ink_recovery"] = True` and attaching a review note.
- **`backend/exporters.py`**:
  - Moved `scan_with_hidden_ocr` text-only redaction outside `if res.lines:` so defective legacy hidden OCR text layers are always removed even when a scanned drawing/photo yields 0 text lines.
  - Added `export_case_brief_template()` to automatically emit a starter `<stem> - Case Brief (AI Ground Rules).md` alongside `Folio.md` (with `Folio Extract Pages:` pull-on-demand extraction rules, never overwriting user edits).
- **`backend/checkpoint.py`**:
  - Accepted `invoice_ink_recovery` pages as compatible when resuming `vlm` jobs and added a dedicated `invoice_recovery` review category in `summarize_flagged()`.
- **`backend/runner.py`**:
  - Added optional `checkpoint_dir` parameter to `run_conversion_job()`, `reprocess_single_page()`, and `rebuild_exports_from_checkpoints()` so deliverables and internal checkpoints can live in separate directories, recording `export_dir` / `output_dir` for seamless reload across restarts.
- **`backend/server.py`**:
  - Added thread-safe subprocess `pick_folder_dialog()` (`tkinter.filedialog` with PowerShell `FolderBrowserDialog` fallback on Windows).
  - Added `GET/POST /api/settings` (persisted in `local-review/user_settings.json`), `POST /api/pick-folder`, `X-Folio-Output-Dir` header support, and separated `job.output_dir` (clean user deliverables) from `job.checkpoint_dir` (internal Folio checkpoints).
- **`dist/index.html`, `dist/style.css`, `dist/app.js`**:
  - Added **Save finished files to** (`Choose folder…` + `Reset`) control under Conversion settings, automatically wired into drag-and-drop conversions, local-path conversions, and bookmark splits.
  - Added **Handwritten invoices / receipts (auto-recovered)** category inside the **Pages to check** modal and updated the in-app **Conversion guide**.
- **`tests/test_backend.py`**: Expanded automated test suite from 19 to **24 unit tests** covering custom output folder isolation & reload, degenerate symbol filtering, uncovered document ink separation, zero-line hidden-OCR stripping, and invoice recovery checkpoint compatibility.
- **`README.md`**: Documented custom output folder selection and auto-recovered handwritten invoice review notes.

---

## [0.3.0] — 2026-12-12 — Plain-Language UI, Live Per-Page Step Progress, Honest Wall-Clock ETA & Clickable "Pages to Check"

### Summary

Makes Folio effortless for non-programmers while fixing ETA accuracy and adding full visibility into what Folio is doing on each individual page—100% backward-compatible with all existing `SCHEMA_VERSION = 1` checkpoints (zero progress lost).

### Modified Files

- **`backend/__init__.py`**: Bumped version to `0.3.0` (`SCHEMA_VERSION` unchanged at `1`).
- **`backend/runner.py`**:
  - Switched ETA calculation (`estimate_robust_page_seconds`) to true wall-clock per-page timing (50% full-run mean + 50% recent 50-page mean) so 120s watchdog recoveries and worker respawns are honestly reflected instead of producing overly optimistic ETAs.
  - Emits live per-page sub-steps (`page_step`, `page_step_label`, `page_started_at`, `page_timeout_s`) from step `1/4` through `4/4` plus `wall_s` and `warning_preview` on completion.
- **`backend/checkpoint.py`**:
  - Added `wall_s` to `timing.jsonl` records.
  - Added `summarize_flagged()` grouping all flagged checkpoint pages into plain-language categories (`amounts`, `watchdog_fallback`, `tables`, `blank_or_image`, `simplified_chinese`, `other`).
- **`backend/server.py`**:
  - Exposed live `page_step`, `page_step_label`, `page_started_at`, `page_timeout_s`, and `recent_pages` (last 6 finished pages) on `GET /api/jobs/<id>`.
  - Added `GET /api/jobs/<id>/flagged` (grouped plain-language review breakdown) and `POST /api/jobs/<id>/open-folder` (1-click opens the local output folder in File Explorer).
- **`dist/index.html`, `dist/app.js`, `dist/style.css`**:
  - Replaced engineering jargon across the UI (`High Accuracy AI`, `Balanced`, `Fast Draft`, `Basic Offline Mode`, `Pause & save progress`, `Resume`, `Pages to check`, `Speed & slow pages`, `Open output folder`, `Re-read page (Extra Sharp)`, `Re-read page (4-Part Table)`).
  - Added a live **Current page** card with step-by-step status and ticking stopwatch (`elapsed / 120s limit`) plus a **Latest finished pages** 5-line activity feed.
  - Made **Pages to check** clickable (opens categorized modal) and moved `AI startup time` (`model_load_s`) into the **Speed & slow pages** modal.
  - Rewrote the in-app **Conversion guide** in plain non-technical language.
- **`README.md`**: Added a plain-language **Quick Start (No Programming Background Needed)** at the top.

---

## [0.2.2] — 2026-12-12 — Isolated Watchdog GPU Worker, Instant Cancel & Zero-Jam Auto-Recovery

### Summary

Eliminates permanent CUDA/WDDM hangs on dense table pages by moving GPU inference out of the main server process into a persistent, watchdog-supervised child worker (`backend/worker.py`).

### Added Files

- **`backend/worker.py`**
  - Runs `PaddleVLEngine` / `PaddleFastEngine` in a dedicated child subprocess with file-based atomic IPC (immune to Paddle C++ stdout/stderr output).
  - **`SupervisedGPUWorker`**: Keeps the VLM model warm across pages (zero per-page reload overhead) while enforcing:
    1. **Instant cancellation (< 0.5s)**: Checks `cancel_event` every 0.25s and terminates the child process immediately, freeing 100% of GPU VRAM even if CUDA is wedged.
    2. **Hard per-page timeout (`page_timeout_s = 120s`)**: Automatically kills any wedged VLM worker, frees VRAM, recovers that single page via lightweight `PaddleFastEngine` (~0.7 GB VRAM, ~1–5s) with an explicit QC warning, marks it `vlm_fallback: true` so Resume skips re-hanging, and spawns a fresh clean VLM worker for the next page.
    3. **Proactive VRAM recycling (`>= 8,500 MB`)**: Automatically recycles the GPU worker cleanly between pages if VRAM fragmentation approaches the 10 GB limit.

### Modified Files

- **`backend/__init__.py`**: Bumped version to `0.2.2`.
- **`backend/runner.py`**: Switched `run_conversion_job` to `SupervisedGPUWorker` with automatic single-page Fast fallback on VLM timeout/crash.
- **`backend/checkpoint.py`**: Marked `vlm_fallback` pages as compatible when resuming a `vlm` job so recovered pages are not re-attempted unless `--force` is used.
- **`backend/hardware.py`**: Tightened `standard_vram` (8–11 GB GPUs) default VLM render ceiling to `150 DPI` / `max_side=1600` (~1.8M px) so full-page portrait tables stay inside dedicated VRAM without WDDM Shared-RAM spillover.
- **`dist/app.js`**: Updated Cancel feedback for immediate worker termination.

---

## [0.2.1] — 2026-12-12 — Per-Page Stage Timing Log, Outlier-Resistant ETA & A3 OOM Ceiling Tuning

### Summary

Adds structured per-page performance observability so bottlenecks on complex pages (such as dense A3 tables triggering OOM retries or 2×2 tiling) are transparent in real time, and stabilizes ETA estimates against outlier pages.

### Modified Files

- **`backend/__init__.py`**: Bumped version to `0.2.1`.
- **`backend/schema.py`**: Added backward-compatible `timings: dict[str, float]` field to `PageResult` (`render_s`, `ocr_s`, `oom_retry_s`, `orient_s`, `recheck_300dpi_s`, `crosscheck_s`, `tiling_s`, `total_s`).
- **`backend/checkpoint.py`**: Added append-only `timing.jsonl` logger (`log_timing`) recording per-page stage durations, render dimensions, char counts, warnings, and VRAM usage, plus `summarize_timings(top_n=20)` (with automatic fallback to `page_*.json` for earlier checkpoints).
- **`backend/engines.py`**:
  - Instrumented all stages in `PaddleVLEngine` and `PaddleFastEngine` with exact wall-clock timings.
  - Tuned VLM ceilings on `<= 10 GB` GPUs: A4 `vlm_dpi=165` / `vlm_max_side=1850`, A3 `max_side=1600`, universal `max_new_tokens=2048`, and `gc.collect()` before `paddle.device.cuda.empty_cache()` after exceptions. Prevents full-page A4 Bills of Quantities / Final Accounts (`1654×2340` = 3.87M px) from hitting ViT OOM, pinning VRAM at 9.8 GB, or running 294s 4,096-token HTML repetition loops.
  - Displayed the job's local `Output folder` path directly in Folio's GPU panel so exported `.md` and `.pdf` files are always easy to locate.
- **`backend/runner.py`**:
  - Replaced raw-mean ETA with `estimate_robust_page_seconds` (blended median + 10%-trimmed mean over a 40-page rolling window) so 1–2 slow A3 pages do not inflate ETA by hours.
  - Logs each page to `timing.jsonl` + prints stage breakdown & VRAM to console, and records `median_page_s`, `p95_page_s`, and `slowest_pages` Top-20 in `summary.json`.
- **`backend/server.py` & `dist/app.js` & `dist/style.css`**:
  - Added `GET /api/jobs/<id>/timings` and a **Timing log** button in Folio's GPU panel displaying median/mean/P95/total stats and a Top-20 slowest pages table with per-stage breakdown.
- **`tests/test_backend.py`**: Expanded to **19 automated unit tests** covering `timing.jsonl`, `summarize_timings`, outlier-resistant ETA, and `/api/jobs/<id>/timings`.

---

## [0.2.0] — 2026-12-12 — Lossless Gemini PDF Splitter/Extractor, 300 DPI Verification, Auto-Orientation & Persistent Jobs

### Summary

Completes the hybrid legal-bundle workflow:
1. **Locate & triage locally** using Folio's lossless Searchable PDF and local VLM `.md` index (now with an embedded Master Table of Contents from the PDF's bookmarks).
2. **Deep-read contentious pages directly in frontier vision AI (e.g., Gemini)** by losslessly extracting any pinpointed page range or splitting the bundle into clean per-document PDFs by TOC bookmarks—eliminating OCR-induced hallucination on critical evidence.
3. **Hardened accuracy & daily usability**: automatic 300 DPI re-check + dual-engine numerical/percentage cross-check on flagged pages, sideways-scan auto-orientation with inverse bounding-box mapping, persisted jobs across restarts, and 1-click single-page reprocessing inside Folio's Review pane.

### Added Files

- **`backend/splitter.py`**
  - `inspect_toc(pdf_path, max_level=None)`: Extracts embedded PDF TOC bookmarks with physical PDF page ranges, printed PDF page labels, and page counts.
  - `extract_pdf_pages(source_pdf, pages_spec, output_pdf)`: Losslessly extracts any selected page list/range (e.g., `22, 30, 33, 83-106`) into a compact original-quality PDF ready for Gemini or human review, refusing to overwrite the source PDF.
  - `split_pdf_by_bookmarks(source_pdf, output_dir, max_level=None, leaf_only=True)`: Losslessly splits multi-level legal bundles into numbered leaf-document PDFs across all bookmark levels plus a `TOC_Index.md` manifest.

### Modified Files

- **`backend/__init__.py`**: Bumped version to `0.2.0`.
- **`backend/qc.py`**
  - Added `needs_high_dpi_recheck(result)` (triggers selectively on A4 VLM pages with malformed money/percentage formats or merged English words).
  - Added `cross_check_numbers(primary_text, reference_text)` comparing financial amounts and percentage sets between VLM and a 300 DPI auxiliary engine, appending explicit discrepancy notes without silently altering evidence.
- **`backend/engines.py`**
  - Added `rotate_image_cw` and `inverse_rotate_bbox` for exact coordinate restoration of rotated scans (0°/90°/180°/270°).
  - Added lazy scan-orientation detection in `PaddleVLEngine` via cached `PP-LCNet_x1_0_doc_ori` (`DocImgOrientationClassification`) when a scanned page yields sparse text (<40 non-whitespace chars), rotating upright for VLM and mapping boxes back to original PDF page coordinates.
  - Added automatic 300 DPI VLM re-check + 300 DPI `PaddleFastEngine` numerical cross-check on flagged pages, plus explicit single-page presets (`process_page_preset`: `vlm_300dpi`, `vlm_tiled`, `vlm`).
- **`backend/exporters.py`**
  - `export_markdown` now embeds a Master Table of Contents (`## 文件總目錄（依原 PDF 書籤）`) above the `<!-- folio-page -->` blocks mapping every bookmark to physical PDF pages, printed bundle labels, and `#pdf-N` anchors.
  - Added `split_markdown_by_bookmarks` to emit per-document `.md` files matching leaf TOC bookmarks.
- **`backend/runner.py`**
  - Wired `fast_verifier` into VLM mode for flagged-page numerical cross-checks.
  - Added `reprocess_single_page(...)`, `rebuild_exports_from_checkpoints(...)`, and CLI flags `--split-bookmarks` and `--extract-only` (lossless no-OCR modes).
- **`backend/server.py`**
  - `JobManager._reload_saved_jobs()` reloads saved jobs and partial checkpoints from `local-review/jobs/` on startup so interrupted jobs persist across browser closes and PC reboots.
  - Added endpoints: `GET /api/jobs/<id>/toc`, `POST /api/jobs/<id>/extract-pdf`, `POST /api/jobs/<id>/split-bookmarks`, `POST /api/jobs/<id>/reprocess-page`, `POST /api/jobs/<id>/rebuild-exports`, plus direct no-OCR endpoints `POST /api/extract-pdf` and `POST /api/split-bookmarks`.
- **`dist/index.html`, `dist/app.js`, `dist/style.css`**
  - **Session history** now displays persisted Local GPU jobs across restarts with 1-click **Resume**, **PDF/MD download**, and **Open tools**.
  - **GPU panel & Advanced tools** add 1-click **Extract .pdf for Gemini** (arbitrary page ranges) and **Split by PDF Bookmarks**.
  - **Review pane** adds **Reprocess page (300 DPI VLM)**, **Reprocess page (2×2 Tiled)**, and **Rebuild Searchable .pdf** when connected to a local GPU job.
- **`tests/test_backend.py`**
  - Expanded from 15 to **18 automated unit tests** adding orientation inverse-bbox math, high-DPI recheck trigger + numerical cross-check, TOC inspection / bookmark splitting / lossless page extraction / Master TOC Markdown, and server checkpoint reload + `/extract-pdf` endpoint verification.

### Verification

- `python -m unittest discover -s tests -v`: **18/18 passed**.
- Live benchmark on internal 945.5 MB / 1,180-page bilingual bundle (strictly outside repo):
  - Inspected all 80 nested bookmarks (3 levels deep) and losslessly extracted 6 contentious pages into a **7.66 MB** PDF in **0.18s** (ready for direct Gemini upload).
  - Verified automatic 300 DPI re-check + dual-engine percentage cross-check on a degraded contract page, surfacing the exact percentage discrepancy automatically alongside the embedded Master TOC in Markdown.

---

## [0.1.1] — 2026-12-12 — Cross-PC GPU Adaptation, OOM Auto-Recovery & Unit Test Suite

### Summary

Makes Folio portable across different PCs and GPUs without hardcoding RTX 3080 assumptions or local virtual environment paths.

### Added Files

- **`backend/hardware.py`**
  - Inspects both `nvidia-smi` (GPU model, compute capability, total/used/free VRAM) and actual Paddle CUDA runtime (`paddle.is_compiled_with_cuda()` + `device_count()`) to prevent crashes on machines with an NVIDIA GPU but a CPU-only Paddle installation, or legacy GPUs below CUDA compute capability 6.0.
  - Automatically selects a hardware tier and safe inference defaults:
    - `high_vram` (`>= 12 GB` total, `>= 7.5 GB` free, e.g., RTX 4080/4090): `vlm` default (`240 DPI`, `max_side=2800`, A3 tile `240 DPI`).
    - `standard_vram` (`8–11 GB` total, `>= 4.5 GB` free, e.g., RTX 3080 10 GB / RTX 4060 8 GB): `vlm` default (`200 DPI`, `max_side=2400`, A3 tile `220 DPI`).
    - `compact_vram` (`6–7 GB` total, `>= 3.5 GB` free, e.g., laptop RTX 3060/4050 6 GB): `vlm` default with tighter ceiling (`165 DPI`, `max_side=1800`, A3 tile `165 DPI`).
    - `low_vram` (`< 6 GB` total or `< 3.5 GB` free, e.g., 4 GB laptop GPU): recommends `fast` (`PP-OCRv5` EN/CJK routed, ~0.7 GB VRAM) and flags VLM as low-VRAM.
    - `cpu_only` (AMD / Intel / no CUDA / CPU-only Paddle): sets `device="cpu"` automatically and recommends `fast` or Browser Portable mode.
- **`backend/requirements.txt`**
  - Documents clean two-step installation on another PC (CUDA 12.6 GPU build vs CPU-only PaddlePaddle build + `paddleocr`, `pymupdf`, `numpy`, `pillow`).
- **`tests/test_backend.py`**
  - Committed stdlib `unittest` suite (15 tests, zero confidential fixtures — uses `dist/assets/sample-bundle.pdf` and synthetic PDFs) covering hardware tiering across 7 GPU/CPU scenarios, page classification (including partial-coverage scans with hidden OCR and A3 pages), checkpoint compatibility & cross-PDF rejection, QC checks, HTML-to-Markdown table conversion, non-overwrite Searchable PDF guard & lossless bilingual text extraction, and `/api/health` hardware reporting.

### Modified Files

- **`backend/engines.py`**
  - `get_gpu_info()` now returns the verified `HardwareProfile` dictionary.
  - Added runtime OOM recovery (`_is_oom_error`) in `PaddleVLEngine.process_page`: if a smaller GPU hits VRAM limits on a dense page, automatically clears CUDA cache and retries at reduced `max_side` with a review warning.
- **`backend/runner.py`**
  - Auto-applies `HardwareProfile` defaults (`device`, `vlm_dpi`, `vlm_max_side`, `vlm_tile_dpi`, `fast_dpi`, `fast_large_page_limit`) unless explicitly overridden via CLI flags.
  - Added graceful single-page OOM fallback from `vlm` to lightweight `PaddleFastEngine` (~0.7 GB VRAM) with an explicit QC warning so large bundles never abort mid-run.
- **`backend/classifier.py`**
  - Tightened hidden-OCR classification: pages with partial raster scan coverage (`>= 0.40`) plus invisible `3 Tr` text or hidden OCR fonts are now classified as `scan_with_hidden_ocr` rather than `native_digital`.
- **`backend/server.py` & `dist/app.js`**
  - `/api/health` now returns the full `hardware` profile (`tier`, `recommended_mode`, `vlm_supported`, `advisory`).
  - Folio frontend displays detected GPU + total VRAM in the header badge, auto-selects `recommended_mode` for the current machine, and shows the hardware advisory in Settings.
- **`start_folio_gpu.bat`**
  - Replaced hardcoded `C:\PaddleOCR\.venv` path with multi-location Python auto-discovery (`%FOLIO_PYTHON%`, `.\.venv`, `C:\PaddleOCR\.venv`, `D:\PaddleOCR\.venv`, system `PATH`).
  - Automatically falls back to serving Folio in Browser Portable mode (`Tesseract.js`) on PCs that have Python but do not have PaddleOCR installed.

### Verification

- `python -m unittest discover -s tests -v`: **15/15 passed in 1.62s**.

---

## [0.1.0] — 2026-12-12 — Local GPU VLM Engine, Lossless Searchable PDF & Dual-Format Export

### Summary

Upgrades Folio from a browser-only Tesseract.js Markdown converter to a hybrid legal document-processing system that pairs Folio's portable offline frontend (`dist/`) with a local-only (`127.0.0.1`) Python/CUDA companion backend (`backend/`):

1. **Primary OCR engine — Local Vision-Language Model (`PaddleOCR-VL-0.9B`)**: Runs 100% locally on an NVIDIA RTX 3080 (10 GB VRAM) with zero external API calls, delivering substantially improved English word spacing, Traditional Chinese fidelity, bilingual reading order, and table reconstruction over traditional CTC OCR (`Tesseract.js` and `PP-OCRv5_server_rec`).
2. **Single-pass dual output**: Generates both a **lossless Searchable PDF (`.pdf`)** and **AI-ready structured Markdown (`.md`)** from the same unified per-page intermediate JSON (`PageResult`), avoiding duplicate OCR computation.
3. **Lossless Searchable PDF (eliminates 5.8× file bloat)**: Replaces full-page 300 DPI rasterization with non-destructive hidden-text replacement (`apply_redactions` stripping text only while keeping original compressed images, vector graphics, TOC bookmarks, and PDF page labels intact).
4. **Root-cause fix for progressive GPU slowdown**: Prevents PaddlePaddle's default allocator from reserving ~9.88 GB VRAM on page 1 and spilling into Windows shared GPU memory (PCIe), reducing worst-case A3/A4 page times by 145×–995× with flat VRAM usage.
5. **Browser-only mode preserved and fixed**: Folio remains usable without the local backend; Smart Extraction in `dist/extract.js` now detects and replaces defective pre-existing hidden OCR text layers (`Tr 3`) instead of appending OCR onto corrupted text.

---

### Added Files

#### Local Backend Package (`backend/`) — Zero extra pip dependencies beyond existing PaddleOCR venv

- **`backend/__init__.py`**
  - Defines package `__version__ = "0.1.0"` and `SCHEMA_VERSION = 1`.
- **`backend/schema.py`**
  - Defines the unified intermediate data structures shared across all OCR engines and exporters:
    - `TextLine(text, bbox, confidence, script)` — pixel-space `[x0, y0, x1, y1]` line boxes for Searchable PDF placement.
    - `LayoutBlock(label, content, bbox, order)` — VLM/layout blocks (`text`, `table`, `title`, `number`, `header`, `footer`, `seal`, `image`).
    - `PageResult` — physical `pdf_page` (1-based), embedded `pdf_label`, OCR-detected `printed_page`, page geometry (`page_width_pt`, `page_height_pt`, `page_rotation`), `page_kind`, `is_large_page`, `engine`, `model_version`, `settings`, `render_width`/`render_height`, `markdown`, `plain_text`, `lines`, `blocks`, `mean_confidence`, `language_profile`, `duration_s`, `warnings`, `error`, `schema_version`.
- **`backend/classifier.py`**
  - `inspect_page(page)` classifies each PDF page into `native_digital`, `scan_with_hidden_ocr`, `scan_no_text`, or `mixed`, and flags `is_large_page` (`max(w, h) > 900 pt`, e.g., A3).
  - Detection combines full-page raster image coverage (`>= 0.75`), content-stream invisible-text rendering operator (`3 Tr`), hidden OCR font names (`HiddenHorzOCR`, `HiddenVertOCR`, `GlyphLessFont`), and character garbage ratio (`> 0.03`).
  - `extract_native_blocks(page)` extracts reading-order text and line bounding boxes directly from trustworthy native digital pages without running OCR.
- **`backend/checkpoint.py`**
  - `compute_pdf_binding(pdf_path)` computes a `document_id` and `<!-- folio-draft-v1 <size> <ids> -->` binding string identical to Folio's browser working-draft binding.
  - `CheckpointStore` persists per-page `page_XXXXX.json` files atomically (`tempfile` + `fsync` + `replace`), validates `manifest.json` against the source PDF to prevent cross-document contamination, checks mode/schema compatibility per page (`vlm` / `hybrid` / `fast`), and appends per-page failures to `errors.jsonl`.
- **`backend/engines.py`**
  - **VRAM stability configuration**: Sets `DISABLE_MODEL_SOURCE_CHECK=True`, `FLAGS_allocator_strategy=auto_growth`, and `FLAGS_eager_delete_tensor_gb=0.0` before importing `paddle`, and calls `paddle.device.cuda.empty_cache()` after each page.
  - **`PaddleVLEngine`** (`PaddleOCR-VL-0.9B` + `PP-DocLayoutV2`):
    - Applies three zero-touch Windows runtime compatibility shims (no edits to `.venv`):
      1. Stubs `sentencepiece.sentencepiece_model_pb2` in `sys.modules` to bypass PaddleX's eager protobuf import when `from_slow=True` (avoids protobuf gencode 7 vs runtime 6 mismatch).
      2. Patches `paddle.Tensor.__int__` and `__float__` to use `.item()` for NumPy 2.4 compatibility on 1-element 1D tensors.
      3. Sets `config.fuse_rms_norm = False` on model sublayers because Windows Paddle 3.2 lacks the Linux `fused_rms_norm_ext` CUDA kernel, falling back cleanly to built-in unfused RMSNorm.
    - Extracts printed bundle page numbers from `number` / `header` / `footer` layout blocks (`_extract_printed_page`).
    - Maps VLM paragraph blocks onto visual horizontal text lines via fast grayscale ink projection (`_project_paragraph_lines`, pure NumPy, ~2 ms/page, zero extra GPU memory) so Searchable PDF selection tracks individual lines.
    - Parses HTML tables (`_TableParser` / `_table_html_to_lines`) to emit GitHub-flavored Markdown tables for uniform grids and map cells to approximate grid bounding boxes in the Searchable PDF.
    - **A3 completeness safeguard**: When an `is_large_page` result fails `check_vlm_completeness` (truncation or table repetition loop), automatically retries using **2×2 overlapping tiles** at 220 DPI (~1928×1389 px per tile, staying within ViT attention VRAM limits) with overlap-band deduplication.
  - **`PaddleFastEngine`** (`PP-OCRv5_server_det` + script-routed recognition):
    - Runs `PP-OCRv5_server_det` + `PP-OCRv5_server_rec`, then re-recognizes Latin-only / low-confidence English lines using dedicated `en_PP-OCRv5_mobile_rec` to restore proper English word spacing.
  - **`build_native_page_result`**: Converts trustworthy native pages into unified `PageResult` records in <10 ms.
  - **`get_gpu_info`**: Queries `nvidia-smi` for GPU name and VRAM stats without initializing CUDA.
- **`backend/qc.py`**
  - Automated legal quality-control checks (`evaluate_page_qc`, `check_vlm_completeness`) flagging: blank/sparse pages (<15 non-whitespace chars), low mean confidence (<80%), suspected merged English words (`[A-Za-z]{22,}`), malformed currency/percentage strings (e.g., `=.5%`, `5.438.35`), Simplified Chinese character leakage (`>= 3` strict Simplified-only characters), HTML table repetition loops, and slow-page anomalies (>60s). Warnings are advisory only and never silently alter extracted evidence text.
- **`backend/exporters.py`**
  - **`export_searchable_pdf`**: Refuses to overwrite the source PDF. Opens the original PDF non-destructively (preserving original compressed scan streams, vector graphics, TOC bookmarks, and PDF page labels). Leaves `native_pymupdf` pages untouched. On `scan_with_hidden_ocr` pages, removes only pre-existing text operators via `add_redact_annot` + `apply_redactions(images=PDF_REDACT_IMAGE_NONE, graphics=PDF_REDACT_LINE_ART_NONE, text=PDF_REDACT_TEXT_REMOVE)`. Inserts invisible (`render_mode=3`) text lines clamped inside `page.rect`, using `helv` for pure ASCII lines and horizontally scaled `china-t` for CJK/mixed lines. Writes atomically via `.tmp` rename.
  - **`export_markdown`**: Emits AI-ready Markdown preserving separate physical PDF page numbers (`## PDF page N · <label>`) and OCR-detected printed bundle page numbers (`Printed page: ...`), extraction source metadata, QC warning blockquotes, clickable page anchors, and an end-of-document review index (`覆核提示頁索引`). Full-document exports include `<!-- folio-draft-v1 ... -->` and `<!-- folio-pages-end -->` markers so they open directly in Folio's side-by-side review pane.
- **`backend/runner.py`**
  - Job orchestrator (`run_conversion_job`) and CLI (`python -m backend.runner <pdf> <output_dir> [--mode vlm|hybrid|fast] [--pages ...] [--force] [--no-pdf] [--no-md]`).
  - Supports selective page processing/reprocessing (`1-5,10,83`), cooperative cancellation (`threading.Event`), partial export of completed pages on cancel, per-page error isolation, separate model-load vs processing timing metrics, and `summary.json` reporting.
- **`backend/server.py`**
  - Local companion HTTP server using stdlib `ThreadingHTTPServer` (zero external web dependencies).
  - Enforces binding strictly to `127.0.0.1` or `localhost` (rejects public interfaces for confidentiality) and restricts CORS to `http://127.0.0.1*` / `http://localhost*`.
  - Serves `dist/` statically and exposes:
    - `GET /api/health` — GPU availability, VRAM stats, supported modes, default jobs dir.
    - `GET /api/jobs` — list active/completed session jobs.
    - `POST /api/jobs` — starts a job from either streamed binary `application/pdf` upload or JSON `{"pdf_path": "...", "mode": "vlm", "pages": "...", "export_pdf": true, "export_md": true}` (zero-copy for multi-hundred-MB bundles).
    - `GET /api/jobs/<id>` — live progress, current page/label, speed, ETA, model load time, flagged count, download readiness.
    - `POST /api/jobs/<id>/cancel` — cooperative cancellation preserving checkpoints.
    - `POST /api/jobs/<id>/resume` — resumes from checkpoints or selectively reprocesses pages.
    - `GET /api/jobs/<id>/download/pdf` & `/download/md` — streams generated outputs.
  - Serializes GPU execution with a lock so concurrent requests never contend for VRAM.
- **`start_folio_gpu.bat`**
  - Windows one-click launcher invoking `C:\PaddleOCR\.venv\Scripts\python.exe -m backend.server --host 127.0.0.1 --port 8765` and opening `http://127.0.0.1:8765/`.

---

### Modified Files

- **`dist/extract.js`**
  - Fixed Smart Extraction (`mode === 'auto'`): inspects `pdfjs.OPS.setTextRenderingMode === 3` and `garbageRatio(raw) > 0.03` on pages containing raster images. When a defective pre-existing hidden OCR layer is detected, replaces it with fresh OCR (`OCR (replaced hidden text layer)`) rather than appending OCR lines onto corrupted text.
- **`dist/index.html`**
  - Preserved existing Folio layout and visual identity while adding: header engine status badge (`#enginebadge`), OCR engine selector (`#engine`), Searchable PDF switch (`#exportpdf`), collapsible `Advanced GPU options` (`#gpuAdvanced` with optional page range and zero-copy local PDF path input), and dynamic output format indicator (`#outputlabel`).
- **`dist/style.css`**
  - Added styling for `.advanced`, `.advbody`, `.secondarybtn`, `.gpupanel`, and `.gpustats`.
- **`dist/app.js`**
  - Added automatic detection of the local GPU backend (`detectBackend` probing `location.origin` and `http://127.0.0.1:8765`).
  - Defaults to `vlm` (Local GPU VLM High Accuracy) with both Searchable `.pdf` and `.md` enabled when the companion server is detected; falls back seamlessly to browser-only Tesseract.js otherwise.
  - Added live GPU job status panel (progress bar, mode, page count, s/page speed, ETA, model load time, flagged count, Cancel, Resume, Download Searchable `.pdf`, Download `.md`, and automatic loading of full-document `.md` into Folio's side-by-side Review pane).
- **`dist/working-draft.js`**
  - Updated the `<a id="pdf-N">` line parser regex to accept optional ` · Printed page: ...` annotations while remaining backward-compatible with drafts produced by `build_review_draft.py`.
- **`README.md`**
  - Added Local GPU VLM GUI and CLI usage documentation; replaced broken `downloads/Folio-project.zip` link with `start_folio_gpu.bat`.

---

### Root-Cause Findings & Verified Measurements

All measurements below were performed on Windows with an NVIDIA GeForce RTX 3080 (10 GB dedicated VRAM), Python 3.11.9, `paddlepaddle-gpu 3.2.0` (CUDA 12.6), `paddleocr 3.3.1`, `paddlex 3.3.13`, `pymupdf 2.2`, and `numpy 2.4.1`.

1. **Progressive GPU slowdown root cause (Verified & Resolved)**
   - **Cause:** Under default allocator settings, Paddle immediately reserved **9,882 / 10,240 MiB** VRAM on the first page (leaving only ~170 MiB free alongside Windows desktop usage). Any A3 page or large crop spilled over PCIe into Windows Shared GPU Memory, causing 100×–1000× slowdowns.
   - **Fix:** `FLAGS_allocator_strategy=auto_growth`, `FLAGS_eager_delete_tensor_gb=0.0`, and per-page `paddle.device.cuda.empty_cache()`.
   - **Measured impact (19-page consecutive stress run across 12 A3 + 7 A4 pages in a single process without restarts):**
     - `PP-OCRv5` VRAM remained flat at **1,625–1,735 MiB** (~8.3 GiB free, zero drift).
     - Worst-case A3 page dropped from **1,184.9s → 1.19s (995× faster)**; second-worst A3 page from **804.0s → 1.13s (711× faster)**; A4 witness statement page from **185.6s → 1.28s (145× faster)**.
     - `PaddleOCR-VL-0.9B` VRAM remained flat at **3,577–3,581 MiB** across all diagnostic pages (zero drift).
2. **cuDNN 9.9 vs 9.5 warning (Diagnosed)**
   - **Cause:** `paddlepaddle-gpu 3.2.0` is compiled against cuDNN 9.9.0 while `.venv` contains `nvidia-cudnn-cu12==9.5.1.17` (no system cuDNN DLL on `PATH`).
   - **Decision:** After eliminating VRAM spillover, no slowdown or instability occurred. `.venv` was intentionally left unmodified to avoid breaking a working GPU stack.
3. **End-to-end dual-format validation (9-page diagnostic subset + 3-page fictional sample via HTTP API)**
   - **Searchable PDF size ratio:** Original 9 pages `6,764.8 KB` → Searchable PDF `6,722.5 KB` (**0.99×**, vs. previous 5.8× rasterized bloat).
   - **Text layer verification (9/9 passed):** Native index preserved untouched (`0.00s`); all 8 scanned diagnostic pages had 100% of old defective `HiddenHorzOCR` text stripped and replaced with searchable English, Traditional Chinese, financial figures, and A3 table cells matching the generated Markdown.
   - **Checkpoint resume:** Re-running the same 9 pages completed in **0.31s** (`reused_from_checkpoint=9`, `processed_this_run=0`).
   - **HTTP API smoke test (`127.0.0.1:8766` on `dist/assets/sample-bundle.pdf`):** `/api/health` detected RTX 3080; job automatically classified 2 native pages + 1 scanned page (`native_pymupdf: 2, paddleocr_vl: 1`); both `.pdf` and `folio-draft-v1`-bound `.md` downloaded and passed text extraction checks.

---

### Architecture & Environment Notes for Future AI / Developer Sessions

- **Do not reinstall `C:\PaddleOCR\.venv`** unless a verified incompatibility requires it; all backend code runs on stdlib + packages already installed in that environment.
- **Keep `local-review/` out of Git:** `local-review/.gitignore` ignores everything except `.gitignore`. Default server jobs write to `local-review/jobs/`.
- **Local Git state note:** At the time of this patch, `git` was not on the default system `PATH` and `D:\pdf converter\PDF_Converter\.git` had an unborn `main` branch with no `origin` remote configured. Verify Git remote/branch reconciliation before pushing to `https://github.com/felix1924/PDF_Converter`.

---

### Known Limitations & Recommended Next Steps

1. **Fine-grained numeric/punctuation errors still require review:** On degraded scans at 200 DPI, VLM can still misread tiny punctuation (e.g., stray dot before a percentage) or leak occasional Simplified characters on blurry Chinese quotes. `qc.py` flags these pages automatically; consider an optional 300 DPI VLM retry or Fast-vs-VLM numerical cross-check on flagged pages.
2. **Dense A3 table latency:** 2×2 tiled VLM processing on ultra-dense A3 engineering spreadsheets takes ~2–2.5 minutes per page (vs. 3–10s for A4 and moderate A3 tables). It is only triggered automatically when whole-page VLM fails completeness checks.
3. **Full-bundle throughput expectation:** For a ~1,180-page bundle in full `vlm` mode on an RTX 3080, expect ~2.2–2.8 hours total (interruptible and resumable at any page via checkpoints).
4. **Automated unit test suite:** Add a committed `tests/` suite using `dist/assets/sample-bundle.pdf` (and synthetic fixtures) covering `classifier.py`, `checkpoint.py`, `qc.py`, `exporters.py`, and `working-draft.js`.
