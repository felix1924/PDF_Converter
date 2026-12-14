# Folio — Legal Bundle Converter

Folio turns large bilingual (English & Traditional Chinese) scanned PDF bundles into:
1. A **lossless Searchable PDF (`.pdf`)** for fast `Ctrl+F` searching in Adobe Acrobat / PDF viewers (keeps original scan images, bookmarks, and page labels without bloating file size);
2. An **AI-ready Markdown (`.md`)** index with a Master Table of Contents, page-by-page citations, and review alerts;
3. **Lossless original PDF slices** (split by bookmarks or extracted by page numbers) so you can drop just the contentious pages directly into Gemini or NotebookLM for high-precision visual reading.

Everything runs **100% privately on your PC**—no files are uploaded to the cloud.

## Reviewing a draft in 0.6.0

For scans with missing or sparse text, the local worker tries rotated crops and a low-contrast pass when appropriate. **Visual review** lists affected pages. **Possible strikeouts** flags suspected marks across decimal readings. Search candidates appear separately in Markdown and do not replace the original PDF text. Missing-body alerts remain until reviewed.

When **Compare PDF** appears, select a suggested page to see both images side by side. Click either preview to zoom and rotate each pane independently. Check signatures, handwritten changes and revision letters on each page. Similarity can reflect a shared template. No text is copied from a suggested match.

Open the **original** PDF and select **Open working draft**. Choose a group near **Next flagged page**. Start with missing text, then check screenshots and fallbacks. The legal and numeric group compares readings including the existing PDF text layer, which may itself contain OCR errors. Fields are matched by pattern and frequency. Always verify material figures, names and quoted passages against the original image.

Use **Download .md** in Review to keep manual edits and review marks before closing. **Update Searchable .pdf** uses OCR checkpoints only. It creates a separate PDF and leaves the Markdown alone. A mixed page may retain older invisible text to protect visible stamps or annotations.

Partial outputs carry page ranges or an **INCOMPLETE** marker. Repeat exports receive a version suffix. A full bound draft is needed to reopen all pages in Review.

## Quick Start (No Programming Background Needed)

1. Double-click **[start_folio_gpu.bat](start_folio_gpu.bat)** (keep the black window open in the background; your browser will open Folio at [http://127.0.0.1:8765/](http://127.0.0.1:8765/)).
2. **(Optional) Choose where finished files go:** Under **Conversion settings**, click **Choose folder…** to pick any case folder on your PC (remembered automatically). Only your clean finished Searchable `.pdf`, `.md`, and split PDFs go there—temporary progress checkpoints stay hidden inside Folio.
3. Choose your PDF:
   - **Normal PDFs (< 100 MB):** Drag and drop onto Folio and click **Convert to Markdown**.
   - **Large trial bundles (100 MB – 1 GB+):** Open **Large bundle & Gemini tools** on the right, paste the file path on your PC (e.g. `C:\PaddleOCR\test.pdf`), and click **Convert from PC path**.
4. **Pause & Resume anytime:** Every finished page is saved immediately on disk. Click **Pause & save progress** whenever you want to stop. Later—even after closing the browser or restarting your PC—click **Session history** on the left and press **Resume**.
5. **Understand the screen at a glance:**
   - **Current page box:** Shows the exact step Folio is doing on the current page (1/4 to 4/4) plus a live stopwatch against the 120-second safety limit. If any page jams past 120 seconds, Folio automatically stops it, finishes it with Fast mode, and keeps moving without ever freezing.
   - **Pages to check:** **Not errors.** Click this button anytime to see a grouped list of pages with possible number/percentage quirks, auto-recovered handwritten invoices/receipts, auto-recovered slow pages, drawings/blank scans, or minor Simplified Chinese characters.
   - **Speed & slow pages:** Shows median/average speed, AI startup time, and the 20 slowest pages.
   - **Open output folder:** Opens File Explorer directly to your saved Searchable `.pdf` and `.md` files.
   - **Extract .pdf for Gemini / Split by PDF Bookmarks:** Slices out exact pages (e.g. `22, 30, 83-106`) or every bookmarked document in under a few seconds, lossless and ready for Gemini.

## Cross-PC & Different Graphics Card Support

`start_folio_gpu.bat` automatically finds your local Python environment (`%FOLIO_PYTHON%`, `.\.venv`, `C:\PaddleOCR\.venv`, `D:\PaddleOCR\.venv`, or `PATH`). Folio automatically detects each PC's graphics card and VRAM:
- **8 GB – 24 GB NVIDIA GPU:** Defaults to **High Accuracy AI** (with safe memory caps).
- **4 GB NVIDIA GPU:** Defaults to **Fast Draft**.
- **No NVIDIA GPU (AMD / Intel / Mac / no PaddleOCR installed):** Automatically uses CPU mode or **Basic Offline Mode** in the browser (`PDF.js` + `Tesseract.js`).

To set up another PC for Local GPU acceleration, see [backend/requirements.txt](backend/requirements.txt).

## Command-Line & Developer Reference

```sh
# Start the local companion server manually
C:\PaddleOCR\.venv\Scripts\python.exe -m backend.server --host 127.0.0.1 --port 8765

# Full High-Accuracy conversion -> lossless Searchable PDF + AI-ready Markdown (with Master TOC)
C:\PaddleOCR\.venv\Scripts\python.exe -m backend.runner input.pdf output_dir --mode vlm

# Losslessly extract specific contentious pages into a compact PDF for direct Gemini deep-reading (no OCR)
C:\PaddleOCR\.venv\Scripts\python.exe -m backend.runner input.pdf output_dir --extract-only --pages 22,30,33,83-106

# Losslessly split a large bundle into per-bookmark PDFs + TOC_Index.md (no OCR)
C:\PaddleOCR\.venv\Scripts\python.exe -m backend.runner input.pdf output_dir --split-bookmarks

# Run automated unit tests (uses only fictional samples)
C:\PaddleOCR\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Use `--pages 1,10,13,83` with `--mode vlm` to test or selectively reprocess specific pages, `--mode hybrid` for Balanced mode, or `--mode fast` for Fast Draft mode.

## Browser-Only Portable Mode

If you want to run Folio without the Python companion backend, serve `dist/` with any static server:

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory dist
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/), choose a PDF (or **Load sample**), select scan languages, and convert locally in the browser.

## Build a working draft from existing OCR

With Python 3.11+ and PyMuPDF installed, compare an original PDF, a Folio Markdown export, and a PaddleOCR Markdown export into one review draft:

```sh
python build_review_draft.py original.pdf folio.md paddle.md working-draft.md
```

In Folio, choose the original PDF, then **Open working draft**. **Next flagged page** moves to the next outstanding note. Keep case-specific drafts and review notes outside `dist/`.

## Files

- [Local GPU launcher](start_folio_gpu.bat)
- [Technical changelog & patch notes](CHANGELOG.md)
- [Backend dependencies](backend/requirements.txt)
- [Fictional sample PDF](dist/assets/sample-bundle.pdf)
- [Example Markdown transcript](examples/sample-case-bundle.md)
- [Example export with page images](examples/sample-case-bundle.zip)
