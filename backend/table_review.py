"""Advisory layout checks. Never infer a value, a tick or an author's identity."""
from __future__ import annotations

from html import unescape
import re

import cv2
import numpy as np
import pymupdf as fitz


_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr\s*>", re.I | re.S)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", re.I | re.S)
_MONEY = re.compile(r"\b(?:amount|total|subtotal|payment|balance|cumulative|contra charge|price|cost)\b"
                    r"|金[額额]|合[計计]|[總总][計计價价額额]|小[計计]|[結结]算|[應应][付收]|款項", re.I)
_RESPONSIBILITY = re.compile(r"[負负][責责]|[責责]任|分判[條条]件|responsibilit(?:y|ies)", re.I)
_CHOICES = re.compile(r"材料|人工|代工|勾選|勾选|剔選|[☐☑☒✓✔]|用料|labou?r|materials?|day\s*work", re.I)
_DAYWORK = re.compile(r"代工[記记][錄录]|代工[單单紙纸]|day\s*work\s*(?:sheet|record|ticket)", re.I)
_EMPTY = re.compile(r"[\s_$*()（）]*")


def _rows(text: str) -> list[list[str]]:
    rows = []
    for row in _ROW.findall(text):
        cells = [unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in _CELL.findall(row)]
        if len(cells) >= 2:
            rows.append(cells)
    for line in text.splitlines():
        if line.count("|") < 2 or not line.strip() or re.fullmatch(r"[\s|:\-]+", line):
            continue
        cells = line.strip().removeprefix("|").removesuffix("|").split("|")
        if len(cells) >= 2:
            rows.append([c.strip() for c in cells])
    return rows


def _missing_values(rows: list[list[str]], text: str) -> bool:
    """Check named value columns and financial summaries with unlabeled last columns."""
    if not _MONEY.search(text):
        return False
    for i, row in enumerate(rows[:4]):
        for col, cell in enumerate(row[1:], 1):
            if not _MONEY.fullmatch(cell.strip(" :：($)")):
                continue
            data = [r for r in rows[i+1:] if len(r) == len(row) and any(r[:col])]
            if len(data) >= 3 and all(_EMPTY.fullmatch(r[col]) for r in data):
                return True
    data = [r for r in rows if any(re.search(r"[A-Za-z\u3400-\u9fff]", c) for c in r[:-1])]
    blank = [r for r in data if _EMPTY.fullmatch(r[-1])]
    return (len(blank) >= 3 and len(blank) >= .85 * len(data)
            and sum(bool(_MONEY.search(" ".join(r[:-1]))) for r in blank) >= 2)


def _grid(page: fitz.Page) -> tuple[int, bool]:
    """Count separated horizontal ruling lines and substantial ink beside the grid."""
    scale = min(1.6, 1400 / max(1, page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    ink = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 172
    width = pix.width
    closed = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    rules = cv2.morphologyEx(closed, cv2.MORPH_OPEN, np.ones((1, max(42, width//11)), np.uint8))
    y = np.flatnonzero(rules.sum(axis=1) > width * .29)
    lines = 1 + int((np.diff(y) > 3).sum()) if len(y) else 0
    if lines < 8:
        return lines, False
    x = np.flatnonzero(rules.sum(axis=0) >= lines * .45)
    if len(x) < width * .5:
        return lines, False
    band = ink[y[0]:y[-1]]
    margins = (band[:, :max(0, x[0]-10)], band[:, x[-1]+11:])
    marked = any(m.sum() > max(500, ink.size * .001)
                 and (m.sum(axis=1) > 4).sum() >= 30 for m in margins)
    return lines, marked


def review_table(page: fitz.Page, markdown: str) -> tuple[list[str], bool]:
    """Return review warnings and whether an independent line reading could help."""
    notes = []
    daywork = _DAYWORK.search(markdown) or markdown.count("代工") >= 3
    if (daywork or re.search(r"[☐☑☒✓✔]", markdown)
            or (_RESPONSIBILITY.search(markdown) and _CHOICES.search(markdown)
                and ("<tr" in markdown.lower() or markdown.count("|") >= 6))):
        notes.append("手寫／選項覆核：責任分配或選項，須核對勾選、簽名及刪改。")
    if "<tr" not in markdown.lower() and markdown.count("|") < 4:
        return notes, False
    rows = _rows(markdown)
    missing = _missing_values(rows, markdown)
    if missing:
        notes.append("疑似漏段：金額欄連續空白，請核對表格及總計。")
    if len(rows) >= 3:
        try:
            lines, margin = _grid(page)
        except (RuntimeError, ValueError, MemoryError, cv2.error):
            notes.append("無法檢查表格圖像，請查原頁。")
        else:
            # Printed daywork forms often have multiple ruled areas outside the data rows.
            if not daywork and lines >= max(len(rows) + 8, len(rows) * 1.45):
                notes.append(f"疑似漏段：表格橫線約 {lines} 條，辨認到 {len(rows)} 行，請核對漏行。")
                missing = True
            if margin:
                notes.append("手寫／選項覆核：表格邊緣有墨跡，請核對頁邊批註或印章。")
    return notes, missing
