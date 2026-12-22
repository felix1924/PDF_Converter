"""Scan-only review checks. Keep the original OCR in the page checkpoint."""
from __future__ import annotations

import re
import time

import numpy as np
import pymupdf as fitz

from .schema import PageResult
from .recovery import recover_amounts
from .regions import LABELS, plan_regions, recover_regions, row_conflicts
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
_REGION_FAILED = "局部補讀失敗，已保留原讀數，可續跑重試。"
_SCAN_FAILED = "無法檢查局部影像，請查原頁。"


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


def assess(page: fitz.Page, result: PageResult, *, scan_regions=True) -> None:
    """Bound raster sizes and independently upgrade older page checks."""
    if result.error or not result.engine.startswith("paddle"):
        return
    previous = result.settings.get("coverage")
    info = result.settings.setdefault("coverage", {})
    if not info.get("tables_checked"):
        table_notes, missing = review_table(page, result.markdown)
        info["tables_checked"] = True
        if missing and result.engine.startswith("paddleocr_vl"):
            info["gap"] = True
        result.warnings = list(dict.fromkeys(table_notes + result.warnings))
    if any("金額欄連續空白" in w for w in result.warnings):
        info["amount_column"] = True
    if scan_regions and "regions" not in info:
        try:
            info["regions"] = plan_regions(page, result.markdown, result.warnings)
            result.warnings = [w for w in result.warnings if w != _SCAN_FAILED]
            if info["regions"]:
                kinds = "、".join(LABELS[k] for k in info["regions"])
                result.warnings.append(f"局部影像待核（{kinds}），請查原圖。")
        except Exception:
            if _SCAN_FAILED not in result.warnings:
                result.warnings.append(_SCAN_FAILED)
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
    result.warnings = list(dict.fromkeys(notes + result.warnings))


def _needs_full_page(info: dict) -> bool:
    return bool((info.get("run") or info.get("gap")) and not info.get("checked"))


def needs_reading(result: PageResult) -> bool:
    return (_needs_full_page(result.settings.get("coverage", {}))
            or needs_column(result) or needs_regions(result))


def needs_regions(result: PageResult) -> bool:
    info = result.settings.get("coverage", {})
    return bool(info.get("regions") and not info.get("regions_checked"))


def needs_column(result: PageResult) -> bool:
    info = result.settings.get("coverage", {})
    return bool(info.get("amount_column") and not info.get("column_checked"))


def supplement(page, insp, result: PageResult, fast, reference=None, *, defer_column=False) -> None:
    """Keep readings separate. During VLM verification defer all crops to the next deadline."""
    if not needs_reading(result) or fast is None:
        return
    info = result.settings["coverage"]
    started = time.perf_counter()
    if needs_regions(result) and not defer_column:
        try:
            report = recover_regions(page, result.markdown, info["regions"], fast)
            result.warnings = [w for w in result.warnings if w not in (INTERRUPTED, _REGION_FAILED)]
            if report:
                info["region_report"] = report
                result.warnings.append("另附局部補讀候選，請核對原頁位置、行列及異文。")
                if row_conflicts(result.markdown, report):
                    result.warnings.append("局部補讀與草稿末欄金額有異文，請查原圖。")
            else:
                result.warnings.append("局部補讀未取得額外讀數，請查原圖。")
            info["regions_checked"] = True
        except Exception:
            if _REGION_FAILED not in result.warnings:
                result.warnings.append(_REGION_FAILED)
        finally:
            result.timings["regions_s"] = round(time.perf_counter() - started, 2)
    if not needs_column(result) and not _needs_full_page(info):
        return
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
    report = "\n\n".join(info[k] for k in ("column_report", "region_report") if info.get(k))
    text = info.get("alternative", "")
    if report and text:
        return report + "\n\n全頁快速補讀（未核實）\n" + text
    return report or text
