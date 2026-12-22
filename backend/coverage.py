"""Scan-only review checks. Keep the original OCR in the page checkpoint."""
from __future__ import annotations

import re
import time

import numpy as np
import pymupdf as fitz

from .schema import PageResult
from .recovery import recover_amounts
from .table_review import review_table


# Only quarantine extreme, contiguous generation runs, never isolated form entries.
_RUN = re.compile(r"\d{60,}|(?:_{3,}[ \t]+){25,}|(?:\(\d{1,5}\)[ \t]*){24,}")
_FORM = re.compile(
    r"會面紀錄|會面記錄|警誡|記事冊|口供紙|搜查.{0,40}簽名|本地[話语語]"
    r"|警[訊讯試试].{0,80}警[訊讯試试]|(?:\bAdj\b[\s\S]{0,80}\bbail\b)"
    r"|[問答问]\s*[①-⑳]|(?:唔|喺|嘢|噉|啲).{0,24}(?:唔|喺|嘢|噉|啲)"
    r"|\b(?:yes\s*/\s*no|no\s*/\s*yes|will\s*/\s*will not|notes of proceedings"
    r"|delete (?:as|where) (?:appropriate|applicable)|no objection to bail)\b",
    re.I,
)
_HAND = "手寫／選項覆核：疑有問答、手填欄或選項，請核對原圖的答覆、否定詞、勾選及刪改。"
_GAP = "疑似漏段：紙面墨跡較多，辨認文字偏少，請檢查頁首以外的正文及表格末行。"
_SPARSE = "疑似虛構文字：近空白頁仍有短段輸出，可能來自墨痕或背透，請查原圖。"
_REPEAT = "異常長串：過長數字、連續編號或重複空欄已從匯出文字隔離，原始結果保留在檢查點。"
INTERRUPTED = "補讀中斷，保留原有辨認結果，請查原頁。"
_FAILED = "快速補讀失敗，保留原有辨認結果，請查原頁。"
_COLUMN_FAILED = "金額欄補讀失敗，已保留原讀數，可續跑重試。"


def _quarantine(match: re.Match) -> str:
    text = match.group()
    if text.startswith("("):
        values = [int(x) for x in re.findall(r"\d+", text)]
        if any(b != a + 1 for a, b in zip(values, values[1:])):
            return text
    return "〔異常長串，請查原頁〕"


def export_text(result: PageResult, text: str) -> str:
    if not result.engine.startswith("paddleocr_vl"):
        return text
    return _RUN.sub(_quarantine, text)


def _count(text: str) -> int:
    return len(re.sub(r"[\W_]", "", text))


def assess(page: fitz.Page, result: PageResult) -> None:
    """Measure at up to 72 dpi. Bound the raster size for oversized drawings."""
    if result.error or not result.engine.startswith("paddle"):
        return
    previous = result.settings.get("coverage")
    if previous is not None and previous.get("tables_checked"):
        # v0.9 may have a complete full-page alternative but no column pass.
        if any("金額欄連續空白" in w for w in result.warnings):
            previous["amount_column"] = True
        return
    info = previous if previous is not None else {}
    table_notes, missing = review_table(page, result.markdown)
    info["tables_checked"] = True
    if any("金額欄連續空白" in w for w in table_notes):
        info["amount_column"] = True
    if missing and result.engine.startswith("paddleocr_vl"):
        info["gap"] = True
    result.warnings = list(dict.fromkeys(table_notes + result.warnings))
    if previous is not None:
        return
    notes = []
    if export_text(result, result.markdown) != result.markdown:
        info["run"] = True
        notes.append(_REPEAT)
    if _FORM.search(result.plain_text) or result.settings.get("invoice_ink_recovery"):
        notes.append(_HAND)
    chars = _count(result.plain_text)
    if (result.engine.startswith("paddleocr_vl") and 0 < chars < 500
            and not result.settings.get("visual") and not result.settings.get("screenshot_checked")):
        scale = min(1., 1200 / max(1, page.rect.width, page.rect.height))
        try:
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
        except (ValueError, RuntimeError, MemoryError):
            result.warnings = list(dict.fromkeys(notes + result.warnings + ["無法檢查墨跡量，請查原頁。"]))
            return
        ink = int(np.count_nonzero(np.frombuffer(pix.samples, np.uint8) < 160))
        fraction = ink / (pix.width * pix.height)
        info.update(ink_fraction=round(fraction, 5), characters=chars)
        if fraction < .01 and chars <= 60:
            notes.append(_SPARSE)
        elif .03 < fraction < .30 and ink > 180 * chars:
            info["gap"] = True
            notes.append(_GAP)
    result.settings["coverage"] = info
    result.warnings = list(dict.fromkeys(notes + result.warnings))


def needs_reading(result: PageResult) -> bool:
    info = result.settings.get("coverage", {})
    return bool((info.get("run") or info.get("gap")) and not info.get("checked")) or needs_column(result)


def needs_column(result: PageResult) -> bool:
    info = result.settings.get("coverage", {})
    return bool(info.get("amount_column") and not info.get("column_checked"))


def supplement(page, insp, result: PageResult, fast, reference=None, *, defer_column=False) -> None:
    """Attach an independent reading for inspection, never merge into the transcript."""
    if not needs_reading(result) or fast is None:
        return
    info = result.settings["coverage"]
    started = time.perf_counter()
    try:
        ref = reference or fast.process_page(page, insp, result.document_id)
        if ref.error or (ref.document_id, ref.pdf_page) != (result.document_id, result.pdf_page):
            raise ValueError("Invalid verification result")
        text = ref.plain_text.strip()
        result.warnings = [w for w in result.warnings if w not in (INTERRUPTED, _FAILED)]
        if not info.get("checked"):
            if text and text != result.plain_text.strip() and _count(text) >= 20:
                info["alternative"] = text
                result.warnings.append("另附快速補讀候選，可能錯漏，未寫入正文或 PDF 搜尋層。")
            else:
                result.warnings.append("快速補讀未取得足夠的不同文字，請查原頁。")
            info["checked"] = True
        if needs_column(result) and not defer_column:
            column_started = time.perf_counter()
            try:
                report = recover_amounts(page, ref, fast)
                result.warnings = [w for w in result.warnings if w != _COLUMN_FAILED]
                if report:
                    info["column_report"] = report
                    result.warnings.append("另附金額欄補讀候選，請對照原頁核實欄位、正負及小數。")
                else:
                    result.warnings.append("金額欄補讀未找到可靠欄位，請查原圖。")
                info["column_checked"] = True
            except Exception:
                if _COLUMN_FAILED not in result.warnings:
                    result.warnings.append(_COLUMN_FAILED)
            finally:
                result.timings["column_s"] = round(time.perf_counter() - column_started, 2)
    except Exception:
        if _FAILED not in result.warnings:
            result.warnings.append(_FAILED)
    finally:
        if reference is None:
            result.timings["supplement_s"] = round(time.perf_counter() - started, 2)


def alternative(result: PageResult) -> str:
    info = result.settings.get("coverage", {})
    report, text = info.get("column_report", ""), info.get("alternative", "")
    if report and text:
        return report + "\n\n全頁快速補讀（未核實）\n" + text
    return report or text
