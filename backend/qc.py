"""Automated quality-control checks tailored to legal litigation bundles."""
from __future__ import annotations

import re

from .schema import PageResult

# Common Simplified-only characters that should normally be Traditional in HK legal bundles
SIMPLIFIED_MARKERS = set("须项目费用签证判决书诉辩状偿额账单价数量构筑设际关经计总计约条项变减增应无权审该为国电话")
# Narrow set of unambiguous Simplified-only characters (never valid in HK Traditional Chinese)
STRICT_SIMPLIFIED = re.compile(r"[须项费签诉讼偿额账单价数构设际关经计总约条变减增应无权审该为国电话质发进处产当]")

LONG_MERGED_ENGLISH = re.compile(r"\b[A-Za-z]{22,}\b")
MALFORMED_MONEY = re.compile(
    r"(?:HK\$|\$)\s*(?:\.\d|\d+\.\d{3}\.\d{2}|\d{4,}\.\d{2})|(?<!\d)\d+\.\d{3}\.\d{2}(?!\d)|=\s*\.\d+%"
)
HTML_TABLE_RE = re.compile(r"<table\b", re.IGNORECASE)
REPEATED_CELL_RE = re.compile(r"(<td[^>]*>[^<]{0,20}</td>)\1{12,}", re.IGNORECASE)
MONEY_TOKEN_RE = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![\d.,]\d)")
PERCENT_TOKEN_RE = re.compile(r"(?<![\d.])\.?\d+(?:\.\d+)?%")


def needs_high_dpi_recheck(result: PageResult) -> bool:
    """Return True when a VLM page has a high-value defect worth an automatic 300 DPI re-check."""
    if result.error or result.is_large_page:
        return False
    text = result.plain_text or ""
    if MALFORMED_MONEY.search(text):
        return True
    if LONG_MERGED_ENGLISH.search(text):
        return True
    return False


def cross_check_numbers(primary_text: str, reference_text: str) -> list[str]:
    """Compare monetary amounts and percentages between two OCR engines; return discrepancy advisories."""
    notes: list[str] = []
    p_money = set(MONEY_TOKEN_RE.findall(primary_text or ""))
    r_money = set(MONEY_TOKEN_RE.findall(reference_text or ""))
    diff_r_money = sorted(r_money - p_money)
    diff_p_money = sorted(p_money - r_money)
    if diff_r_money and (p_money or len(diff_r_money) >= 1):
        notes.append(
            "數值交叉核對提示（金額）：300 DPI 輔助引擎讀出 "
            + " / ".join(diff_r_money[:4])
            + (f"（主引擎為 {' / '.join(diff_p_money[:4])}）" if diff_p_money else "（主引擎未見相符讀數）")
            + "，請核對原頁。"
        )

    p_pct = set(PERCENT_TOKEN_RE.findall(primary_text or ""))
    r_pct = set(PERCENT_TOKEN_RE.findall(reference_text or ""))
    if p_pct != r_pct and (p_pct or r_pct):
        only_p = sorted(p_pct - r_pct)
        only_r = sorted(r_pct - p_pct)
        if only_p or only_r:
            p_desc = " / ".join(sorted(p_pct)) or "無"
            r_desc = " / ".join(sorted(r_pct)) or "無"
            notes.append(
                f"數值交叉核對提示（百分比）：主引擎讀出「{p_desc}」vs 300 DPI 輔助引擎讀出「{r_desc}」，請核對原頁。"
            )
    return notes


def detect_language_profile(text: str, has_table: bool = False) -> str:
    compact = re.sub(r"<[^>]+>", " ", text)
    compact = re.sub(r"\s+", "", compact)
    if len(compact) < 10:
        return "blank"
    if has_table:
        return "table"
    han = len(re.findall(r"[\u3400-\u9fff]", compact))
    latin = len(re.findall(r"[A-Za-z]", compact))
    total = max(1, han + latin)
    if han / total >= 0.70:
        return "zh_hant"
    if latin / total >= 0.70:
        return "en"
    return "bilingual"


def check_vlm_completeness(page_result: PageResult) -> bool:
    """Return False if a VLM page appears truncated, empty, or stuck in a repetition loop."""
    md = page_result.markdown or ""
    plain = re.sub(r"<[^>]+>", " ", md)
    compact_len = len(re.sub(r"\s+", "", plain))
    if REPEATED_CELL_RE.search(md):
        return False
    # Large A3 table producing abnormally tiny text (< 450 chars) with an open/tiny table is suspicious
    if page_result.is_large_page and HTML_TABLE_RE.search(md) and compact_len < 450:
        return False
    return True


def evaluate_page_qc(result: PageResult) -> list[str]:
    """Generate human-readable review warnings (Traditional Chinese) without altering raw evidence."""
    warnings: list[str] = list(result.warnings)
    if result.error:
        warnings.append(f"此頁處理失敗（{result.error}），請查原頁或重跑此頁。")
        return list(dict.fromkeys(warnings))

    text = result.plain_text or ""
    compact = re.sub(r"\s+", "", text)

    if len(compact) < 15:
        warnings.append("此頁文字極少或為純影像／空白頁，請查原頁確認。")

    if result.mean_confidence is not None and result.mean_confidence < 0.80:
        warnings.append(f"OCR 平均信心度偏低（{result.mean_confidence * 100:.0f}%），建議對照原頁。")

    merged = LONG_MERGED_ENGLISH.findall(text)
    if merged:
        sample = " / ".join(merged[:3])
        warnings.append(f"偵測到疑似英文詞距黏連（{sample}），請查原頁或以 VLM 重跑。")

    bad_nums = MALFORMED_MONEY.findall(text)
    if bad_nums:
        sample = " / ".join(dict.fromkeys(b.strip() for b in bad_nums))[:80]
        warnings.append(f"偵測到疑似異常金額或百分比格式（{sample}），對數前請查原頁。")

    simp = STRICT_SIMPLIFIED.findall(text)
    if len(simp) >= 3:
        warnings.append(f"偵測到 {len(simp)} 個簡體字元混入（未自動改寫原證據文字），引用前請核對繁體原文。")

    if REPEATED_CELL_RE.search(result.markdown or ""):
        warnings.append("偵測到表格重複輸出異常，請查原頁或改用切片重跑。")

    if result.duration_s > 60.0:
        warnings.append(f"此頁耗時較長（{result.duration_s:.1f} 秒），建議確認內容完整性。")

    return list(dict.fromkeys(warnings))
