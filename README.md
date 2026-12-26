# Folio — Legal Bundle Converter

## 繁體中文快速上手

雙擊 `start_folio_gpu.bat` 開啟 Folio。首次開啟會顯示繁體中文，按右上角 **English** 可切換語言。這個選擇只影響操作畫面，文件原文和檔名照舊。

1. **處理新文件冊**　按「選擇 PDF」，一般可沿用建議設定，再按「開始處理」。完成後到「處理紀錄」找回檔案。
2. **核對或修改文字**　將工作草稿與原頁並排核對。改好後按「下載工作草稿」保存，或按「用這份草稿製作 AI 交接包」。
3. **選取文件交給 AI**　已有交接包可直接開啟，毋須重新辨認。可以輸入「第 3 至 5 頁、8」，或按「搜尋全卷」輸入「保留金 或 retention」。用「下載文件索引」先問 AI 需要哪些文件，也可以節省用量。
4. **交付前核對**　查看所選頁碼，再下載文字稿。Folio 不會替你傳送。實際交給 AI 後才標記為已交。換對話時請按「新對話」。引用前請核對相關原圖，尤其是金額、日期、刪改及手寫內容。

### v0.27 律師閱卷

已有完整謄本或交接包，可按「開啟謄本或交接包」。建議選 ZIP，這樣才有補讀資料及已儲存的原頁圖片。舊版正在運行的話，先結束舊程式，再雙擊 `start_folio_gpu.bat` 及重新整理網頁。選頁視窗頂部會顯示 Folio 版本。

| 想做的事 | 操作 |
|---|---|
| 快速了解新案、準備開案或盤問、核對工程款項、準備刑事審訊、研究爭議 | 在「按工作選頁」選擇工作。先看建議範圍及缺少的類別，再決定是否改選建議頁面。可另行複製提示詞。證人姓名只查標題及組別，另請搜尋正文。 |
| 只查某項金額 | 在「搜尋全卷」輸入金額，把前後頁數設為 0。按需要只為跨頁表格加回前後頁。展開謄本閱讀不會額外選頁，取消勾選的命中頁也不會隨前後文加入。 |
| 查出處 | 用「按卷內頁標籤或 PDF 頁碼閱卷」或在搜尋結果按「複製出處」。標籤重複時按 PDF 頁碼選擇。段號只在命中行有清楚標示時附上。引用前核對紙本頁碼及段落。 |
| 整理某項爭議 | 在「爭議文件夾」建立名稱，把已選頁按雙方說法、證供、同期文件等分類。可以隨時改選整個爭議或其中一類。儲存的是頁碼，重新選取時不會重建原來的搜尋或補讀摘錄。 |
| 下次繼續 | 在「工作紀錄」標記已核對或待核頁面。關閉視窗前選擇在此瀏覽器記住，或匯出紀錄。備份含文件夾名稱及頁碼，請妥善保管。換版本或由 ZIP 改用單獨謄本時，紀錄不會自動沿用。 |
| 比較修訂本 | 先開新版，再按「比較兩個版本」選舊版。可改選本版新增或有變的可讀正文。舊版刪去的內容、無法辨認的頁面及標籤變化須另查差異摘要。文字相同的頁面仍可能有不同簽名或手寫批註。 |
| 交給 AI | 先看「交付前覆核」，再按「預覽今次下載的文字」。可剔除標為疑似當事人指示的頁面，文字及另存圖片會一併略過。文件分類只供參考，請自行查核未被標示的保密資料。圖片另行下載，範圍可能比所選文字分冊大。 |

所有選頁、用量計算及比較均在本機進行，毋須重新辨認原卷。補讀文字只供定位。沒有搜尋結果，仍須考慮未能辨認的頁面、手寫內容及其他用詞。

## Overview

Folio turns large bilingual (English & Traditional Chinese) scanned PDF bundles into:
1. A **lossless Searchable PDF (`.pdf`)** for fast `Ctrl+F` searching in Adobe Acrobat / PDF viewers (keeps original scan images, bookmarks, and page labels without bloating file size);
2. An **AI-ready Markdown (`.md`)** index with a Master Table of Contents, page-by-page citations, and review alerts;
3. **Lossless original PDF slices** (split by bookmarks or extracted by page numbers) so you can drop just the contentious pages directly into Gemini or NotebookLM for high-precision visual reading.

Everything runs **100% privately on your PC**—no files are uploaded to the cloud.

## Automatic AI handover in 0.27.0

Use **English** at the top right to follow the English labels below. **繁體中文** switches back. The browser remembers the interface preference when local storage is available. The OCR language choices are independent.

Run a whole PDF through the local Python converter with Markdown enabled. Folio automatically saves two additional files beside the working draft. They are also available from the completed job and Session history. Browser-only conversion, pages-only extracts and paused jobs do not generate a full handover.

* **AI Transcript.md** covers the whole bundle. For a focused question, start with the document index or a selection below. The full transcript contains reading instructions, available bookmarks, physical PDF page numbers, PDF labels, review priorities and references to the image parts. Keep the original PDF and Folio.md for review and editing.
* **AI Handover.zip** contains the same transcript as **02 Transcript.md**, **01 Start here.md**, **04 Verification index.md** and **03 Source pages** PDF parts when needed. The index covers all pages and separates unverified readings from primary text. If the AI asks for a particular part, supply just that PDF. Each image has a footer with the physical page number, PDF label, part and position. These scaled JPEGs are for reference. Inspect the original PDF for fine detail or an exact copy.

P1 requires an image check before reliance. Examples include missing text, possible handwriting, alternative readings and certain number conflicts. P2 flags details to verify such as dates, amounts or table alignment. P3 is general review. These priorities do not measure transcription accuracy. Any tier may contain errors. The files include confidential text and images without anonymisation. OCR runs locally. Folio does not upload the handover.

For an existing complete draft, choose the original PDF, **Open working draft**, then **AI handover from this draft**. The downloaded ZIP uses the current edits. Save the editable Markdown separately. Folio checks PDF size, identifiers, page order, labels and references, plus the original SHA-256 recorded in new complete drafts. These checks do not authenticate the content of a draft. A checkpoint rebuild uses saved OCR, excluding unsaved edits.

To package a complete bound draft with page references without rerunning OCR, use the local Python environment.

```powershell
python -m backend.runner "bundle.pdf" "output" --handover-from "bundle - Folio.md"
```

### Choose documents for a specific question

The ZIP includes **10 Document index.md** when Folio can identify a complete sequence of pages. It lists titles, categories, physical PDF ranges, P1 counts and pages without usable text. It omits page bodies. Titles may still contain confidential information. Only share material with authorised readers.

1. Click **Choose documents** on a completed job or in Session history. For a saved bundle, click **Open AI transcript or ZIP** and select **AI Handover.zip** for all features. You can also open a complete **AI Transcript.md** or **02 Transcript.md** for text alone. A working draft or a previous excerpt cannot replace the full transcript.
2. If you already know what you need, filter by category or search titles, bookmark groups or IDs. Tick individual documents or click **Select shown**. Filtering preserves previous selections. **Clear selection** resets them.
3. Otherwise, click **Download index** and give an authorised AI that file and your question. The index asks for a final line such as `D003, D012, 22, 83-90`. Paste that line into **Add document IDs or original PDF pages**. Use IDs only with the same index and transcript.
4. Check **Review page ranges** and download the selection. Folio combines checked documents and typed ranges, includes overlapping pages once in PDF order, and keeps the original labels and readable review notes. Images are a separate download.

Classification uses English and Chinese title rules. A bookmark runs to the next distinct start page. Bookmarks starting together can share a range. Without bookmarks, or before the first one, Folio estimates boundaries from headings and limits each group to eight pages. Check neighbouring pages for continuations and unrelated material before sharing. Unclassified pages remain selectable. A missing category does not establish that the bundle lacks that type of document.

The same feature is available from the project directory. Omit all selection options to create an index. Each command creates a new file and preserves existing exports.

```powershell
python -m backend.documents "02 Transcript.md" "Document index.md"
python -m backend.documents "02 Transcript.md" "Selected.md" --docs D003,D012 --pages 22,83-90
python -m backend.documents "02 Transcript.md" "Pleadings and orders.md" --category pleadings,orders
```

### Search by topic

Choose **Search text** to search the entire bundle. This tab uses its own selection. Type a phrase, a number, a date, or several alternatives joined by `OR`. An AI can also return a block to paste directly.

```text
Folio Search
"retention" OR "保留金"
Context: 1
Include recovery candidates: Yes
```

Folio searches page text and section titles, including parent bookmarks. A matching title selects the section's first page. The optional context adds 0–10 pages on each side within the same section. Check adjacent sections for continuations. Dates with a four-digit year support day-first numeric, ISO, Chinese and common English formats. Amounts can match across thousands separators and decimal precision. Verify the sign, currency and surrounding table.

With the ZIP open, Folio also searches saved alternative readings in **04 Verification index.md**. Clear **Include unverified recovery readings** to exclude them. A pasted request cannot override that opt-out. The exported notes separate candidate hits from page text and show up to three short candidate lines per part. Verify these against the image. A search can miss untranscribed text, synonyms and OCR errors.

The search cards show a local excerpt or a separate recovery warning. Adjust context per match and deselect unwanted pages. Explicit exclusions win even inside another match's context. Changing the global context resets individual widths but keeps exclusions. Changing the search terms or recovery setting starts a fresh selection. **Read by bundle label or PDF page** and **Copy reference** use the saved PDF labels. Repeated labels require a choice. A paragraph number is included only for a clear marker on the matching line in supported document types. Inspect the original before citing.

### Case work and handover checks

- **Choose by task** suggests sections using the catalogue and provides a short optional prompt. Missing categories are shown. The cross-examination filter checks titles, groups and document IDs. Review the proposed pages before replacing the selection. **Issue folders** group physical page references by issue and role. Reselecting a group uses its pages without re-running the search.
- **Work record** keeps reviewed and pending marks separate from delivery. Folders and marks last until closing the picker by default. To resume later, enable local storage for this edition or export the JSON record (up to 2 MiB). It includes folder names, page marks, references, edition key and chat receipts. Use only a private browser profile. Device, browser profile or local address changes can hide saved browser data. Import requires the same transcript and recovery index. Confirm that the AI chat still has the earlier pages before relying on a saved receipt.
- **Compare editions** starts with the current file. Choose the earlier complete transcript or ZIP. The two transcripts can contain up to 40,000 pages combined and the comparison request must fit 256 MiB of JSON. The default pick includes new or changed readable text in the current edition. The separate difference report can contain sensitive excerpts from both editions, including old-only material. It omits excerpts for pairs flagged as possible client instructions. Check ambiguous matches, repeated pages, missing text and changes to labels separately. Visual content and individual recovery entries are outside the text comparison.
- **Before sharing** checks the chosen text part, outstanding image checks, missing text, repeat deliveries, identical page text and gaps in context. Identical text never causes an automatic deletion. **Preview text before download** shows the prepared Markdown. The optional instruction filter applies to the selected text and separate images while the picker remains open. Task suggestions omit flagged instructions. These checks use categories and headings and can miss confidential material. Inspect the selection, index and any separate reports yourself.

### Send only new pages and control the text budget

- **Chat 1** starts empty for a new edition. After actually supplying a download to the intended recipient, click **Mark downloaded text as sent** or **Mark all parts as sent**. Folio tracks page ranges for that exact transcript and recovery index in this browser tab by default. It cannot see the recipient's conversation. Downloads alone change nothing. If session storage is unavailable, use the optional work record to retain the information.
- Already sent pages are omitted from later text downloads in the same chat. Select **Include previously sent text** for a fresh copy or a new search note on those pages. Use **New chat** when the recipient or context changes. Reopen a previous record with the chat selector. No case text or search terms are written to the chat record.
- Leave **Tokens per part** empty for one Markdown file or enter a positive limit such as 10000. Folio counts the final text, including headings, warnings and search notes. It prefers section boundaries, splits long documents between pages and flags a single over-budget page intact. Download all parts in a ZIP or select one part at a time. Check the ranges again after marking a part sent, as the remaining pages are regrouped.
- The optional `tiktoken` package and a locally cached, checksum-verified `o200k_base` vocabulary enable exact ordinary-text counts for that encoding. Folio checks `TIKTOKEN_CACHE_DIR` or `DATA_GYM_CACHE_DIR` when configured. Otherwise it checks `~/.folio/tokenizer-cache`, the default temporary `data-gym-cache` and `local-review/tokenizer-cache`. Without a usable cache it displays a conservative UTF-8 byte estimate. It never downloads a vocabulary. Allow separately for images, conversation history, instructions, replies and other tokenizers.

### Export saved P1 images

Use **Documents & pages** to select physical pages, then choose **P1 images**. This PDF covers the available P1 images across the current selection, independently of sent text or the chosen text part. Folio shows pages without saved images. Use the original bundle for those pages or for finer detail. Select fewer pages if the output exceeds 128 MiB.

The companion reuses the scaled JPEGs and checks the review log, page labels and footers. New ZIPs also include per-file SHA-256 checks for the transcript, verification index, review log and image parts. Older handovers have fewer integrity checks. These checks cannot authenticate the document or confirm OCR accuracy. Keep the original ZIP and edit a separate copy of the review log.

No new OCR, model call or source PDF access is required. A saved ZIP opened through the browser goes to the local companion in a temporary file during opening and again when requesting images. Only the text is used for selection. Completed jobs read their saved handover directly. Use the command line for ZIPs larger than 4 GiB.

### Command-line delivery

Search, categories, IDs and page ranges on the same command are combined. Output uses a new path with the appropriate extension. A receipt records all text in that export plus any earlier receipt supplied. Reuse it only after sending every included part in the same conversation. Keep the receipt local.

```powershell
python -m backend.delivery "AI Handover.zip" "Topic" --search "retention OR 保留金" --context 1 --limit 10000
python -m backend.delivery "AI Transcript.md" "First" --category pleadings --receipt "First.json"
python -m backend.delivery "AI Transcript.md" "Next" --category pleadings,orders --sent "First.json" --receipt "Next.json"
python -m backend.delivery "AI Handover.zip" "Images" --pages 3,12-15 --images
```

### Compact AI transcripts

Folio automatically shortens the standalone AI transcript and its identical copy in the ZIP after any eligible corrections. It keeps the working Markdown, searchable PDF, full verification index and review status unchanged. The formatter uses local text alone. The job summary shows the file size reduction. Actual token counts vary by model.

* In a `folio-table` block, each line is one row. The outer pipes delimit the row. Adjacent pipes enclose an empty cell. A prefix such as `@2x3:` marks a cell spanning two rows and three columns. A cell containing only `^` continues the cell above, and `<` continues the cell on the left. Count a merged amount once. Unsupported tables and forms dominated by span markers retain their HTML.
* Repeated page notes can use a legend within that transcript. For example, `W1,3` refers to entries W1 and W3. `圖001/2` means page 2 of **03 Source pages 001.pdf**. Page numbers, PDF labels, priorities, blank amount warnings, disputed final amounts and automatic correction notices stay visible. Check **04 Verification index.md** for the full wording.
* Folio checks each converted table and restores the entire transcript before publishing a smaller file. Recovery must reproduce the pre-formatting transcript byte for byte. This checks the formatting, not OCR accuracy or a reader's interpretation of merged cells.

To compact a previously exported **AI Transcript.md** or **02 Transcript.md** without accessing the PDF, or to undo the formatting, run the following from the project directory. Both commands create new files and preserve existing paths. Restoration requires the unedited compact transcript. It retains any prior automatic amount corrections.

```powershell
python -m backend.compact "02 Transcript.md" "Compact.md"
python -m backend.compact "Compact.md" "Restored.md" --restore
```

## Table review and source checks

**Table gaps / blank amounts** flags possible empty value columns and substantial discrepancies between the number of visible horizontal lines and extracted rows. **Margin notes / responsibility fields** flags dark marks beside ruled tables, responsibility grids, check marks and daywork forms. These filters are available for newly generated drafts. Repackaging an older draft runs the checks for the AI handover without editing that draft. New P1 images can change the part and page numbers. Use the original physical page number to match different exports.

On VLM conversion or resume, a suspected table omission can trigger a separate Fast OCR reading. Rebuilding from checkpoints runs no new OCR. Printed rules, logos and stamps can trigger warnings. Unruled tables, faint notes, lost columns and missing marks may still escape detection. A form flag does not establish who wrote or signed anything.

### Automatic recovery of blank amount columns

When a structured table triggers a blank amount warning, Folio locates up to two likely columns between visible vertical lines. It crops them from the page, scales them within a pixel limit and compares contrast-enhanced and black-and-white OCR with the full-page reading. A separate worker deadline protects the primary conversion. Compatible older checkpoints can receive the new pass on resume. A failed pass can be retried. A completed pass without usable readings keeps the page flagged for visual inspection.

In Review, select **Amount column recovery** and expand **Compare OCR readings**. Each candidate gives its approximate page location and nearby text. Where both crops agree on explicit two-decimal figures, Folio can test simple labelled subtotals and final balances using decimal arithmetic. Brackets indicate negative values. Missing values are never filled in from a total. A malformed reading with matching digits may be shown beside the arithmetic check. Check the original for alignment, signs, missing rows and scope. Both crops use the same model and can share errors.

### Missing rows, borderless tables and blurred text

During local conversion or resume, Folio checks scanned pages for missing table rows and soft text. It measures the page at a reduced resolution before scheduling extra OCR. Native text and pages routed to dedicated visual or screenshot review are outside this check.

- **Rows and borderless tables**. Folio looks for a gap between the number of extracted rows and the printed grid or a run of at least four rows with recurring column positions. This works even when the draft has lost the table markup. It re-reads up to three overlapping strips, groups text at similar heights and suppresses matching table rows one occurrence at a time. In the report, the first percentage measures distance from the top. Bracketed percentages measure distance from the left.
- **Blurred text**. Folio estimates edge strength and contrast in text bands. It tries sharpening and adaptive black-and-white OCR on up to two areas per page. Both passes use the same local model. One may miss text or both may be wrong.
- **Amounts**. When the final three cells are explicit two-decimal figures, Folio checks for a unique draft row sharing the first two nonzero numbers. A different final value is listed for comparison in **04 Verification index.md**. Matching numbers alone cannot identify a row.

Use the Review filters and **Compare OCR readings**. On a complete handover, start with **局部補讀速查** in **04 Verification index.md** when available. The links point to unverified candidates. No candidate replaces the primary reading or enters the PDF text layer. Check the full source, including headings, units, punctuation and signs. Forms, vertical writing and textured backgrounds can trigger these checks. Small or rotated text, closely spaced rows, faint writing and additional tables can still be missed.

For a saved draft, **AI handover from this draft** uses saved readings by default. Select **Run extra local OCR for missing readings** to check unresolved areas on the GPU or CPU. This can take several minutes on large bundles. The source draft stays unchanged. For the command line, use the first command for all targeted checks or the second for amount columns alone.

```powershell
python -m backend.runner "bundle.pdf" "output" --handover-from "bundle - Folio.md" --recover
python -m backend.runner "bundle.pdf" "output" --handover-from "bundle - Folio.md" --recover-columns
```

### Automatic assessment of recovered readings

Start with **07 Recovery assessment.md** in the extracted ZIP. Folio compares table rows, paired blur readings and amount checks with the current draft. It puts disputed amounts first, with links to the original page extracts and **04 Verification index.md**. **08-row-*.png** files show the surrounding printed rows where available. Check the header and units on the full page. The queue covers local recovery only. Existing page priorities, raw readings and pending review status are preserved.

* For a disputed last amount, Folio looks for a unique match on the two preceding, explicit, nonzero two-decimal figures. For up to four conflicts per new page reading it tries grayscale and black-and-white crops at the same location. Ambiguous boxes and poor readings provide no support.
* Folio tests multiplication only for positive figures in a recurring column pattern. At least two other distinct pairs must multiply exactly to their printed candidates at similar column positions. Before favouring one reading or flagging a mismatch, at least one supporting pair must involve more than multiplication by one. Repeated quantity and amount pairs can represent current and cumulative totals and are excluded. Differences of up to half a cent in a single reading are listed separately as possible rounding. Agreement of both crops and the calculation is a reason to check that reading first. An apparent match can involve a different item, and a printed figure can include adjustments.
* Identical text, matching sequences of separate lines, matching final three numbers and unique uninterrupted runs of identical amounts are counted separately. Numeric matches still need alignment, name and description checks. For blurred areas Folio compares uniquely aligned readings, highlighting differing numeric tokens and common negations. Unmatched fragments remain available in **04**.
* In local Review, the assessment above **Compare OCR readings** updates as you edit. The server compares only the current page in memory. Packaging without OCR also assesses saved candidates. Older readings may have no extra crop results. Automatic assessment never marks a page reviewed.

### Limited correction of the AI transcript

For a full review give an authorised AI **AI Transcript.md** (identical to **02 Transcript.md**). A short note identifies each changed page. Keep the ZIP locally for follow-up. **09 Corrections.jsonl** appears only when a change is applied. It records the original and replacement, physical page, label, item, quantities, row position, image reference and PDF hash. The line number starts at the first line of the page body. **04** and **07** still compare the original readings. The working draft, checkpoints, searchable PDF, P1 priorities and review log remain unchanged.

Only a single differing digit before the decimal point in a positive final amount can change. Folio requires an unambiguous six-cell Markdown row, matching item code, description, unit, quantity and rate, two matching neighbouring rows, an exact product and two existing crop readings that both agree with the new amount. Zero padding on a whole metric length is ignored for description matching. The printed figure could still differ. Check the image before citing it. Names, dates, prose, missing rows, empty fields, signs and fractional digits stay as recorded.

Eligible working pages from v0.13 onward carry an edit-detection checksum tied to the PDF and saved readings. It is not a digital signature. Edited, reviewed, legacy and unstamped pages stay advisory. Rebuilding from compatible, PDF-bound checkpoints can produce a new working draft without repeating OCR. Keep manual edits separately.

The correction step uses only saved text. It starts no OCR, PDF rendering or AI calls. Automatic packaging reuses matching table checks from the conversion job. Normal source checks, review images and initial local OCR still run where required.

### Comparing versions and logs

Each ZIP includes **05 Source.json** with the PDF hash and ordered page labels, plus **06 Review log.jsonl** with one pending entry per physical page. For legacy drafts or checkpoints the hash identifies the PDF used for packaging. It cannot prove which bytes were used by the earlier OCR. Older checkpoints are pinned on first reuse under v0.9. Keep the original ZIP. Give the reviewer a working copy of the log and record the scope, source and observation for each partial or full visual inspection.

To compare another PDF with the handover, or to check a returned log, run either command from the project directory.

```powershell
python -m backend.verify "bundle.pdf" "output/bundle - AI Handover.zip"
python -m backend.verify "bundle.pdf" "output/bundle - AI Handover.zip" --log "reviewed.jsonl"
```

The comparison reports label changes and rejects different PDF bytes even when the page count matches. Log checks cover page order, image references, status and required details. Reported coverage is self-reported. A well-formed log cannot prove visual inspection or correct interpretation.

## Reviewing a draft

In Review, start with **Possible missing paragraphs / rows**. On scanned pages with unusually little text for the amount of dark ink, or extreme output runs, Folio requests a separate local line reading. Expand **Compare OCR readings** next to the transcript. Check each line against the original, then edit the transcript yourself. The candidate stays separate when you download and reopen a working draft. It is never added to the searchable PDF.

**Repetition / near-blank pages** flags possible invented text. Extreme digit strings, repeated empty fields and long consecutive parenthesized numbers are isolated from new VLM text exports. The raw OCR stays in the checkpoint. Short readings on nearly blank pages remain visible with a warning. **Handwriting / answers / choices** uses text cues such as numbered answers and YES / NO options. It can miss handwriting and can flag empty printed forms. Always inspect handwritten changes, marks and negations even on pages with no alerts.

Resume a compatible local job to check existing results and request missing alternatives. Rebuilding exports alone runs no new OCR. These checks are heuristics. Large headings and sparse forms can trigger unnecessary review, and a page with plenty of text can still have omissions.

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
Get-ChildItem -LiteralPath tests -Filter '*.mjs' | ForEach-Object { node $_.FullName }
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
