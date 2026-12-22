"""Local amount-column rereads. Output is review material, never evidence text."""
from __future__ import annotations

from decimal import Decimal
import re
import unicodedata

import cv2
import numpy as np

from .schema import PageResult


_AMOUNT = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}")
_HEADING = re.compile(r"amount|cumulative|balance|金[額额]|[總总][計计價价]", re.I)
_SUBTOTAL = re.compile(r"sub\s*total|小[計计]", re.I)
_FINAL = re.compile(r"final payment|grand total|net (?:total|payment)|[總总][計计]|[應应]付(?:金[額额])?", re.I)


def money(text: str) -> Decimal | None:
    """Do not guess missing separators, signs or decimal places."""
    s = unicodedata.normalize("NFKC", text).strip().replace("−", "-")
    bracketed = s.startswith("(") and s.endswith(")")
    negative = bracketed or s.startswith("-")
    s = s[1:-1] if bracketed else s[1:] if negative else s
    s = re.sub(r"^(?:HK)?\$\s*", "", s)
    if len(s) > 22 or not _AMOUNT.fullmatch(s):
        return None
    number = Decimal(s.replace(",", ""))
    return -number if negative else number


def _columns(gray, lines):
    """Rank adjacent rules by visible amount evidence, not fixed page coordinates."""
    h, w = gray.shape
    mask = cv2.morphologyEx((gray < 155).astype(np.uint8), cv2.MORPH_OPEN,
                            np.ones((max(35, h//24), 1), np.uint8))
    active = np.flatnonzero(mask.sum(axis=0) >= h*.065)
    borders = []
    for group in np.split(active, np.where(np.diff(active) > 12)[0] + 1):
        if not len(group):
            continue
        y = np.flatnonzero(mask[:, group].any(axis=1))
        borders.append((int(np.median(group)), int(y[0]), int(y[-1])))
    choices = []
    for (x0, a, b), (x1, c, d) in zip(borders, borders[1:]):
        top, bottom = max(a, c), min(b, d)
        if not .04*w <= x1-x0 <= .48*w or bottom-top < .10*h:
            continue
        inside = [s for x, y, s in lines if x0 < x < x1 and top-.04*h <= y <= bottom]
        header = any(_HEADING.search(s) for s in inside)
        hits = sum(money(s) is not None for s in inside)
        if header or hits >= 2 or (x1 == borders[-1][0] and len(borders) >= 3):
            choices.append((int(header), hits, x0, top, x1, bottom))
    # Cap additional model work even on engineering drawings.
    return [v[2:] for v in sorted(choices, reverse=True)[:2]]


def _read(fast, image, x0, y0, scale):
    try:
        result = fast._cjk_ocr.predict(input=cv2.cvtColor(image, cv2.COLOR_GRAY2BGR),
                                       text_det_limit_side_len=2400, text_det_limit_type="max")[0].json
        data = result.get("res", result)
    finally:
        fast._clear_vram()
    for text, score, box in zip(data["rec_texts"], data["rec_scores"], data["rec_boxes"]):
        if score < .70 or not re.search(r"\d", text):
            continue
        x = x0 + (box[0] + box[2]) / (2*scale)
        y = y0 + (box[1] + box[3]) / (2*scale)
        yield x, y, " ".join(text.split())


def _checks(rows):
    """Only sum explicit, concordant candidate figures. Never solve for missing cells."""
    values = []
    checks = []
    for label, number in rows:
        subtotal = _SUBTOTAL.fullmatch(label)
        final = _FINAL.fullmatch(label)
        if (subtotal or final) and len(values) >= 2 and number is not None and None not in values:
            diff = sum(values) - number
            outcome = "相符" if not diff else f"相差 {diff:,.2f}（加總減列值）"
            checks.append(f"{label}：候選加總 {sum(values):,.2f}，與候選列值{outcome}")
        if subtotal or final:
            values = [] if final else [number]
        else:
            values.append(number)
    return checks


def _compare(lines, crops, bounds, shape):
    left, top, right, bottom = bounds
    h, w = shape
    tolerance = max(3, h*.0045)
    hits = [(y, i, s) for i, group in enumerate([lines, *crops]) for x, y, s in group
            if left < x < right and top < y < bottom and re.search(r"\d", s)]
    rows = []
    for y, i, text in sorted(hits):
        if not rows or y-rows[-1][0] > tolerance:
            rows.append((y, [[], [], []]))
        rows[-1][1][i].append(text)
    if not any(money(s) is not None for _, cells in rows for cell in cells[1:] for s in cell):
        return ""
    output = [f"原頁橫向 {left/w:.1%}–{right/w:.1%}，縱向 {top/h:.1%}–{bottom/h:.1%}",
              "距頁頂 | 同高文字（近似） | 全頁快讀 | 增強對比 | 黑白補讀"]
    amounts = []
    for y, cells in rows:
        labels = [s for x, yy, s in lines if x < left and abs(yy-y) <= tolerance
                  and re.search(r"[A-Za-z\u3400-\u9fff]", s)]
        label = " / ".join(labels) or "—"
        raw = [" / ".join(v) or "—" for v in cells]
        a, b, c = map(money, raw)
        # A punctuation-only difference is visible and may be tested. Block
        # inconsistent digits, signs and any row with multiple values in one pass.
        def digits_and_sign(token):
            return re.sub(r"[\s.,]", "", unicodedata.normalize("NFKC", token))

        agreed = b is not None and b == c and (
            not cells[0] or a == b or (a is None and digits_and_sign(raw[0]) == digits_and_sign(raw[1])))
        # A malformed full-page reading can be compared, but never silently corrected.
        alert = " 【異文或缺讀】" if not agreed or a != b else ""
        output.append(f"{y/h:.1%} | {label} | {' | '.join(raw)}{alert}")
        amounts.append((label, b if agreed else None))
    checks = _checks(amounts)
    output.extend(checks or ["未有足夠一致讀數可試算，請核對原圖。"])
    return "\n".join(output)


def recover_amounts(page, ref: PageResult, fast) -> str:
    from .visual import render_gray

    if not ref.render_width or not ref.render_height:
        return ""
    gray = render_gray(page)
    h, w = gray.shape
    lines = [((x0+x1)*w/(2*ref.render_width), (y0+y1)*h/(2*ref.render_height),
              " ".join(line.text.split())) for line in ref.lines for x0, y0, x1, y1 in [line.bbox]]
    reports = []
    for bounds in _columns(gray, lines):
        left, top, right, bottom = bounds
        dx = max(4, round((right-left)*.036))
        dy = max(3, round((bottom-top)*.005))
        patch = gray[top+dy:bottom-dy, left+dx:right-dx]
        if min(patch.shape) < 30:
            continue
        scale = min(1.6, 2400/max(patch.shape))
        binary = cv2.threshold(patch, 135, 255, cv2.THRESH_BINARY)[1]
        readings = []
        contrast = cv2.convertScaleAbs(patch, alpha=1.24, beta=-24)
        for image in (contrast, binary):
            enlarged = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            readings.append(list(_read(fast, enlarged, left+dx, top+dy, scale)))
        report = _compare(lines, readings, bounds, gray.shape)
        if report:
            reports.append(report)
    if not reports:
        return ""
    return ("金額欄補讀候選（未核實）\n只試算兩次裁切一致且無其他有效異值的金額，括號視作負數。"
            "空白不當零。算術相符不能證明完整或正確。\n\n" + "\n\n".join(reports))
