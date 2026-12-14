"""Automated quality-control checks tailored to legal litigation bundles."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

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
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?"
          r"|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?")
_FIELDS = {
    "金額": re.compile(
        rf"(?<![A-Za-z0-9.,])(?:\([ \t]*)?[+\-]?[ \t]*(?:(?:HK\$|US\$|HKD|USD|\$|港幣)[ \t]*[+\-]?[ \t]*{_NUMBER}(?:\.\d+)?"
        rf"|{_NUMBER}\.\d{{2}}(?!\d|[ \t]*%|[./]\d)|{_NUMBER}(?:\.\d+)?[ \t]*元)(?:[ \t]*\))?", re.I),
    "百分比": re.compile(r"(?<![\d.])[+\-]?(?:\d+(?:\.\d+)?|\.\d+)\s*%"),
    "日期": re.compile(
        rf"(?<!\d)(?:(?:\d{{1,2}}[./-]\d{{1,2}}[./-](?:\d{{4}}|\d{{2}})|\d{{4}}[./-]\d{{1,2}}[./-]\d{{1,2}})|\d{{2,4}}年\s*\d{{1,2}}月\s*\d{{1,2}}日"
        rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:day of )?{_MONTH},?\s+\d{{4}}|{_MONTH}\s+\d{{1,2}},?\s+\d{{4}})(?!\d)", re.I),
    "期限": re.compile(r"(?<!\d)(?:\d+|[一二三四五六七八九十百兩]+)\s*(?:(?:business |working |calendar )?(?:hours?|days?|weeks?|months?|years?)\b|工作天|工作日|小時|星期|個月|天|週|日內)", re.I),
    "否定詞": re.compile(r"\b(?:not|no(?![.:\s]*\d|[.:])|never|without|neither|nor|cannot|denies|denied)\b|n['’]t\b|不得|並非|否認|沒有|毋須|不|未|無", re.I),
    "當事人名稱": re.compile(
        r"\b[A-Z][A-Za-z0-9&.'-]*(?:[ \t]+(?:[A-Z0-9][A-Za-z0-9&.'-]*|&|\(HK\))){0,7}[ \t]+(?:Limited|LIMITED|Ltd|LTD)\b"
        r"|[\u3400-\u9fff]{2,20}有限公司"
        r"|(?i:(?:plaintiff|defendant|claimant|respondent|applicant|原告人?|被告人?|申請人|答辯人)[ \t]*:[ \t]*[^\n,，;；|]{2,60})"),
}


def _fields(text: str) -> dict[str, Counter]:
    text = unicodedata.normalize("NFKC", text or "").replace("−", "-")
    text = re.sub(r"<[^>]+>", " ", text)
    # OCR often wraps ordinal suffixes as LaTeX. Normalize only the comparison copy.
    text = re.sub(r"\$?\s*(\d{1,2})\s*\$?\s*\^\{(st|nd|rd|th)\}\s*\$?", r" \1\2 ", text)
    values = {}
    for name, pattern in _FIELDS.items():
        tokens = Counter()
        for match in pattern.finditer(text):
            token = re.sub(r"\s+", " ", match.group().strip())
            if name in ("金額", "百分比", "期限"):
                token = token.replace(" ", "")
            if name == "日期":
                token = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b|[,.](?= )", "", token, flags=re.I)
            tokens[token.casefold()] += 1
        values[name] = tokens
    return values


def needs_reference(text: str) -> bool:
    return any(_fields(text).values())


def _describe(values: Counter) -> str:
    return " / ".join(value + (f" ×{n}" if n > 1 else "")
                      for value, n in list(values.items())[:4]) or "無"


def cross_check_numbers(primary_text: str, reference_text: str, source: str = "逐行 OCR") -> list[str]:
    """Compare both directions, including repetitions. Neither reading is a correction."""
    left, right = _fields(primary_text), _fields(reference_text)
    notes = []
    for name, values in left.items():
        other = right[name]
        if values != other:
            prefix = "數值" if name in ("金額", "百分比") else "法律欄位"
            notes.append(f"{prefix}交叉核對提示（{name}）：正文獨有「{_describe(values-other)}」，"
                         f"{source}獨有「{_describe(other-values)}」，請核對原頁。")
    return notes


def missing_body(result: PageResult) -> bool:
    return not re.sub(r"<!--.*?-->|<[^>]+>|!\[[^\]]*\]\([^)]*\)|[\s|:_*-]", "", result.markdown or "", flags=re.S)


def needs_screenshot_pass(result: PageResult) -> bool:
    return (result.engine.startswith("paddleocr_vl") and not result.settings.get("screenshot_checked")
            and bool(re.search(r"whats\s*app", result.plain_text, re.I))
            and len(re.sub(r"\s+", "", result.markdown)) < 120)


def review_warnings(result: PageResult) -> list[str]:
    """Apply export-time checks to new and legacy checkpoints alike."""
    notes = list(result.warnings)
    if missing_body(result):
        notes.append("此頁未能辨認正文，頁首頁尾可能仍有文字，請查原頁。")
    if needs_screenshot_pass(result):
        notes.append("WhatsApp 截圖可能漏讀訊息，請以逐行 OCR 重跑並核對原頁。")
    label = result.pdf_label or str(result.pdf_page)
    if result.printed_page and result.printed_page not in (label, str(result.pdf_page)):
        notes.append(f"頁內偵測印刷頁碼：{result.printed_page}（與 PDF 標籤 {label} 不同，請確認）。")
    return list(dict.fromkeys(notes))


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
