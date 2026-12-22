"""Locate printed rows, whitespace-aligned columns and soft text in the source image."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from itertools import combinations, product

import cv2
import numpy as np
import pymupdf as fitz

from .table_review import _rows
from .recovery import money


def _spans(indices, gap=1):
    if not len(indices):
        return []
    split = np.flatnonzero(np.diff(indices) > gap) + 1
    return list(zip(indices[np.r_[0, split]].tolist(), (indices[np.r_[split-1, -1]] + 1).tolist()))


def _bands(gray):
    """Measure text after removing long rules. Ignore empty cells and solid graphics."""
    h, w = gray.shape
    ink = (gray < 185).astype(np.uint8)
    ink[:, :w//30] = ink[:, -w//30:] = 0
    horiz = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(40, w//12)), np.uint8))
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(35, h//18), 1), np.uint8))
    rules = _spans(np.flatnonzero(horiz.sum(axis=1) > .29*w), 4)
    ink[cv2.dilate(horiz | vert, np.ones((3, 3), np.uint8)) > 0] = 0
    spans = _spans(np.flatnonzero(ink.sum(axis=1) >= max(5, w//100)), 3)
    rows = []
    for a, b in spans:
        if not 6 <= b-a <= 45 or a < h*.035 or b > h*.965:
            continue
        line = ink[a:b]
        xs = np.flatnonzero(line.sum(axis=0) >= 2)
        if len(xs) < 30 or line.mean() > .48:
            continue
        cells = [(x, y) for x, y in _spans(xs, max(18, int(.029*w))) if y-x >= 6]
        if not cells:
            continue
        # Edge strength relative to local contrast. Ignore isolated strokes.
        crop = gray[a:b, xs[0]:xs[-1]+1]
        dark = crop[crop < 185]
        contrast = 255 - float(np.percentile(dark, 10))
        edges = cv2.convertScaleAbs(cv2.Sobel(crop, cv2.CV_16S, 1, 0), alpha=.25)
        strength = np.percentile(edges[crop < 185], 85) / contrast
        rows.append((a, b, cells, round(float(strength), 3), round(contrast)))
    return rules, rows


def _scan(page):
    scale = min(2, 1450 / max(1, page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    return pix.width, pix.height, *_bands(gray)


def _edge_pairs(cells, width):
    """Quantise edges on two staggered grids to tolerate small scan offsets."""
    for first, second in combinations(cells, 2):
        if second[0] - first[0] < .16 * width:
            continue
        for side, end, offset in product((0, 1), (0, 1), (0, .5)):
            yield (side, end, offset, int(40*first[side]/width + offset),
                   int(40*second[end]/width + offset))


def _aligned(rows, w, h):
    """Find a run with two recurring, widely separated cell edges (left or right)."""
    possible = []
    for row in rows:
        cells = row[2]
        if len(cells) < 2 or row[3] < .21:
            continue
        if len(cells) == 2 and (cells[0][1]-cells[0][0] < .042*w or cells[1][0]-cells[0][1] < .055*w):
            continue
        possible.append(row)
    if len(possible) < 4:
        return []
    best = []
    # Require the same pair of edges on all rows. This avoids treating two
    # ends of a single long sentence as separate columns.
    pairs = {}
    for row in possible:
        for key in dict.fromkeys(_edge_pairs(row[2], w)):
            pairs.setdefault(key, []).append(row)
    for matches in pairs.values():
        if len(matches) < 4:
            continue
        run = []
        for row in matches:
            if run and row[0]-run[-1][1] > .085*h:
                run = []
            run.append(row)
            if len(run) > len(best):
                best = run[:]
    return best if len(best) >= 4 else []


def _plan(scan, count, grid_alert, low_confidence):
    w, h, rules, rows = scan
    plan = {}
    aligned = _aligned(rows, w, h)
    if grid_alert or len(aligned) > count:
        # Restrict the search to the table, including headers and last rows.
        if grid_alert or (len(rules) >= 6 and rules[0][0] <= aligned[0][0] and rules[-1][1] >= aligned[-1][1]):
            top, bottom = (rules[0][0], rules[-1][1]) if len(rules) >= 3 else (0, h)
            plan["grid"] = [max(0, top/h-.025), min(1, bottom/h+.025)]
        elif aligned:
            plan["aligned"] = [max(0, aligned[0][0]/h-.045), min(1, aligned[-1][1]/h+.045)]

    text = [row for row in rows if .18 < row[3] and row[1]-row[0] >= 9
            and sum(b-a for a, b in row[2]) >= .14*w]
    if text:
        normal = float(np.median([row[3] for row in text]))
        # Compare to adjacent type as well as an absolute floor for a whole soft page.
        soft = [r for r in text if r[3] < max(.43, normal*.65) or r[4] < 115]
        if low_confidence and not soft:
            soft = [min(text, key=lambda r: r[3])]
        if soft and (low_confidence or len(soft) >= 2 or soft[0][3] < .35):
            runs = []
            for a, b, _, score, _ in soft:
                if not runs or a-runs[-1][1] > .045*h or b-runs[-1][0] > .23*h:
                    runs.append([a, b, score])
                else:
                    runs[-1][1] = b
                    runs[-1][2] = min(score, runs[-1][2])
            weakest = sorted(runs, key=lambda x: x[2])[:2]
            plan["blur"] = [[max(0, a/h-.012), min(1, b/h+.012)] for a, b, _ in sorted(weakest)]
    return plan


def plan_regions(page, markdown, warnings):
    notes = " ".join(warnings)
    if "WhatsApp" in notes or "WhatsApp" in markdown[:300] or "圖像補讀" in notes:
        return {}
    return _plan(_scan(page), len(_rows(markdown)), "表格橫線約" in notes, "信心度偏低" in notes)


LABELS = {"grid": "疑似漏行", "aligned": "對齊欄位", "blur": "模糊文字"}
REPORT = "局部補讀候選（未核實）"


def _key(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def _lines(readings, w, h, markdown, *, table):
    """Group boxes at matching heights. Keep conflicting digits and signs visible."""
    def center(r):
        return (r.box[1]+r.box[3])/2

    groups = []
    for r in sorted(readings, key=center):
        if not groups or center(r)-center(groups[-1][0]) > .48*min(
                r.box[3]-r.box[1], groups[-1][0].box[3]-groups[-1][0].box[1]):
            groups.append([])
        groups[-1].append(r)
    known = Counter(tuple(_key(c) for c in row if c) for row in _rows(markdown)) if table else {}
    output = []
    for group in groups:
        group.sort(key=lambda r: r.box[0])
        raw = "".join(r.text for r in group)
        if len(re.findall(r"\w", raw)) < 3 or max(r.score for r in group) < .82:
            continue
        key = tuple(_key(r.text) for r in group)
        if table and known[key]:
            known[key] -= 1
            continue
        if table:
            cells = " | ".join(f"[{r.box[0]/w:.1%}] {r.text}" for r in group)
        else:
            cells = "  ".join(r.text for r in group)
        output.append(f"{center(group[0])/h:.1%}  {cells}")
    return output


def recover_regions(page, markdown, plan, fast):
    """Read at most three table bands and two soft areas in two variants each."""
    from .visual import render_gray, _read

    fast.ensure_loaded()
    gray = render_gray(page)
    h, w = gray.shape
    reports = []
    for kind in ("grid", "aligned"):
        if kind not in plan:
            continue
        top, bottom = plan[kind]
        readings = []
        parts = min(3, max(1, int(np.ceil((bottom-top)/.36))))
        for i in range(parts):
            a = top + i*(bottom-top)/parts
            b = top + (i+1)*(bottom-top)/parts
            # Overlap for context. Only take centres in each band's own interval.
            roi = (0, max(0, a-.022), 1, min(1, b+.022))
            for r in _read(fast, gray, 0, roi, kind, 2400, cells=True):
                if a <= (r.box[1]+r.box[3])/(2*h) < b:
                    readings.append(r)
        lines = _lines(readings, w, h, markdown, table=True)
        if lines:
            reports.append(f"{LABELS[kind]}｜行首為距頁頂百分比，方括號內為距左邊百分比。"
                           "只列補讀片段，可能漏字、錯配或與正文重複。請核對表頭、正負號及行列。\n"
                           + "\n".join(lines))
        break

    for a, b in plan.get("blur", []):
        y = round(a*h)
        patch = gray[y:round(b*h)]
        if min(patch.shape) < 15:
            continue
        sharp = cv2.addWeighted(patch, 2.25, cv2.GaussianBlur(patch, (0, 0), 2), -1.25, 0)
        binary = cv2.adaptiveThreshold(patch, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                       cv2.THRESH_BINARY, 41, 11)
        variants = []
        for image, name in ((sharp, "銳化"), (binary, "黑白")):
            readings = _read(fast, image, 0, (0, 0, 1, 1), name, 2400, cells=True)
            for r in readings:
                r.box[1] += y
                r.box[3] += y
            variants.append(_lines(readings, w, h, markdown, table=False))
        if any(variants):
            reports.append(f"模糊文字｜距頁頂 {a:.1%}–{b:.1%}，兩次均用同一模型。"
                           "\n銳化\n" + "\n".join(variants[0] or ["未讀到"]) +
                           "\n黑白\n" + "\n".join(variants[1] or ["未讀到"]))
    if not reports:
        return ""
    report = REPORT + "\n\n" + "\n\n".join(reports)
    return recheck_conflicts(gray, markdown, report, fast)


@dataclass(frozen=True)
class PositionedRow:
    top: str
    left: tuple[str, ...]
    cells: tuple[str, ...]

    def triple(self):
        if len(self.cells) >= 3:
            a, b, c = map(money, self.cells[-3:])
            if a and b and c is not None:
                return a, b, c
        return None


def positioned_rows(candidate):
    """Parse only Folio's positioned table readings, including v0.11 drafts."""
    if REPORT not in candidate:
        return
    for line in candidate.splitlines():
        match = re.fullmatch(r"(\d{1,3}\.\d%)  (\[.*)", line)
        if not match or float(match[1][:-1]) > 100:
            continue
        left, cells = [], []
        for part in match[2].split(" | "):
            token = re.fullmatch(r"\[(\d{1,3}\.\d%)\] (.+)", part)
            if not token or float(token[1][:-1]) > 100:
                break
            left.append(token[1])
            cells.append(token[2])
        else:
            yield PositionedRow(match[1], tuple(left), tuple(cells))


def conflict_pairs(markdown, candidate):
    """Match on two explicit numbers. A match alone does not identify the item."""
    if REPORT not in candidate:
        return
    known = {}
    for row in _rows(markdown):
        if len(row) >= 3:
            a, b = map(money, row[-3:-1])
            if a and b:
                known.setdefault((a, b), []).append(row[-1])
    for row in positioned_rows(candidate):
        triple = row.triple()
        if triple:
            values = known.get(triple[:2], [])
            if len(values) == 1 and money(values[0]) not in (None, triple[2]):
                yield row, values[0]


def row_conflicts(markdown, candidate):
    return [f"距頁頂 {row.top}，前兩數同為 {row.cells[-3]} 及 {row.cells[-2]}，"
            f"草稿末欄 {value}，補讀末欄 {row.cells[-1]}。"
            for row, value in conflict_pairs(markdown, candidate)]


PROBE = "末欄局部重讀"


def recheck_conflicts(gray, markdown, report, fast):
    """Read the disputed cell twice. Reject nearby rows and ambiguous boxes."""
    from .visual import _read

    h, w = gray.shape
    notes = []
    for row, _ in list(conflict_pairs(markdown, report))[:4]:
        x, y = float(row.left[-1][:-1])/100, float(row.top[:-1])/100
        left, top = max(0, round((x-.045)*w)), max(0, round((y-.026)*h))
        patch = gray[top:round((y+.026)*h), left:round((x+.12)*w)]
        if min(patch.shape) < 15:
            continue
        values = []
        for binary in (False, True):
            try:
                source = cv2.threshold(patch, 155, 255, cv2.THRESH_BINARY)[1] if binary else patch
                image = cv2.resize(source, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                boxes = _read(fast, image, 0, (0, 0, 1, 1), "amount", 1600, cells=True)
                hits = [r for r in boxes if abs((left+r.box[0]/2)/w-x) <= .010
                        and abs((top+(r.box[1]+r.box[3])/4)/h-y) <= .0035]
                if len(hits) == 1 and hits[0].score >= .82 and money(hits[0].text) is not None:
                    values.append(hits[0].text)
                else:
                    values.append("未能判讀")
            except Exception:
                # An optional extra check must not discard recovered rows.
                values.append("重讀失敗")
        notes.append(f"{PROBE} {row.top} [{row.left[-1]}] 灰階 {values[0]} | 黑白 {values[1]}")
    return report + ("\n\n" + "\n".join(notes) if notes else "")
