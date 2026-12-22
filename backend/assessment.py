"""Assess recovery readings against the current draft, without certifying or changing it."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re

from .corrections import Correction, supported_change
from .recovery import money, _checks
from .regions import PROBE, REPORT, conflict_pairs, positioned_rows
from .table_review import _rows


@dataclass(frozen=True)
class Finding:
    kind: str
    position: str = ""
    detail: str = ""
    change: Correction | None = None


LABELS = {
    "conflict": "末欄異文",
    "mismatch": "乘積不符",
    "sensitive": "模糊行數字或否定詞異文",
    "unclear": "補讀不一致或未配對",
    "new": "乘積相符的候選行",
    "column": "金額欄核算",
    "rounded": "與乘積相差不逾半仙，查捨入",
    "agree": "兩次補讀相同，草稿未匹配",
    "inspect": "其他片段待核",
    "aligned": "讀數順序相同，查欄位",
    "numbers": "末三數相同，仍須查文字",
    "series": "連續金額相同，仍須查其餘欄位",
    "repeat": "草稿已有相同讀數",
    "empty": "無結果或補讀失敗",
}


def _normal(text):
    # Do not merge digits, erase a minus sign, change case or unconditionally
    # convert between scripts. A different token boundary can change meaning.
    return " ".join(text.split())


def _probes(candidate):
    values = defaultdict(list)
    for line in candidate.splitlines():
        if not line.startswith(PROBE):
            continue
        m = re.fullmatch(PROBE + r" (\d{1,3}\.\d%) \[(\d{1,3}\.\d%)\] 灰階 (.+?) \| 黑白 (.+)", line)
        if m and all(money(v) is not None or v in ("重讀失敗", "未能判讀") for v in m.groups()[2:]):
            values[m[1], m[2]].append((m[3], m[4]))
    return values


def _product(a, b):
    with localcontext() as ctx:
        ctx.prec = 50
        return a*b


def _amount_series(cells):
    """A single uninterrupted run of distinctively valued, literal amount cells."""
    if any(re.fullmatch(r"[()（）+\-−%]+", s) for s in cells):
        return ()
    indices = [i for i, value in enumerate(cells) if money(value) is not None]
    if len(indices) < 2 or indices[-1] - indices[0] + 1 != len(indices):
        return ()
    values = tuple(cells[i] for i in indices)
    return values if len(set(map(money, values))) > 1 else ()


def _repeated_pair(row):
    # A current and a cumulative quantity/amount pair can be identical.
    # Multiplying the current amount by a quantity of one proves nothing.
    if len(row.cells) < 4:
        return False
    a, b, c, d = map(money, row.cells[-4:])
    return a is not None and b is not None and (a, b) == (c, d)


def _conflict(row, original, probes, unique, patterned):
    a, b, c = row.triple()
    draft = money(original)
    text = f"草稿 {original}，補讀 {row.cells[-1]}。"
    if len(probes) == 1:
        gray, binary = probes[0]
        text += f"灰階 {gray}，黑白 {binary}。"
    else:
        text += "沒有唯一的局部重讀紀錄。"
    if not unique or not patterned or min(a, b, c, draft) <= 0:
        return text + "欄位、符號或對應行不明，暫不取捨。"
    product = _product(a, b)
    if product not in (draft, c):
        return text + "兩者均與乘積不符，暫不取捨。"
    preferred = "草稿" if product == draft else "補讀"
    text += f"若為數量乘單價，{a:,} × {b:,} = {product:,.2f}，只有{preferred}相符。"
    if len(probes) == 1 and all(money(v) == product for v in probes[0]):
        return text + f"兩次局部重讀亦支持{preferred}，優先核對此值。"
    return text + "局部重讀未一致支持此值，須查原圖。"


def _table_findings(markdown, candidate, plain):
    rows = list(positioned_rows(candidate))
    if not rows:
        return
    known = Counter()
    draft_series = Counter()
    pairs = defaultdict(list)
    for cells in _rows(markdown):
        normalized = tuple(map(_normal, cells))
        known[normalized] += 1
        draft_series[_amount_series(normalized)] += 1
        if len(cells) >= 3:
            a, b, c = map(money, cells[-3:])
            if a and b:
                pairs[a, b].append(c)
    conflicts = dict(conflict_pairs(markdown, candidate))
    probes = _probes(candidate)
    # Fast OCR can put every cell on a separate line. Count exact sequences
    # without removing spaces within numbers or allowing overlapping matches.
    lines = [_normal(s) for s in markdown.splitlines() if s.strip()]
    starts = defaultdict(list)
    for i, text in enumerate(lines):
        starts[text].append(i)
    occupied = set()
    triples = [r.triple() for r in rows]
    series = [_amount_series(tuple(map(_normal, r.cells))) for r in rows]
    occurrences = Counter(series)
    counts = Counter(t[:2] for t in triples if t)
    # Require a recurring product pattern at similar x positions. The amount
    # may be rounded or include other charges, so never infer the printed value.
    support = [(r, t) for r, t in zip(rows, triples) if t and min(t) > 0
               and not _repeated_pair(r) and _product(*t[:2]) == t[2]]
    for row, triple, run in zip(rows, triples, series):
        cells = tuple(map(_normal, row.cells))
        numeric_match = False
        proposal = ""
        if triple:
            a, b, c = triple
            unique = counts[a, b] == 1
            peers = {t[:2] for r, t in support if t[:2] != (a, b) and
                     all(abs(float(x[:-1])-float(y[:-1])) <= 2.5 for x, y in zip(r.left[-3:], row.left[-3:]))}
            recurring = len(peers) >= 2 and not _repeated_pair(row)
            patterned = recurring and any(1 not in pair for pair in peers)
            if row in conflicts:
                reads = probes[row.top, row.left[-1]]
                detail = _conflict(row, conflicts[row], reads, unique, patterned)
                change = None
                if (unique and patterned and min(triple) > 0 and money(conflicts[row]) > 0
                        and _product(a, b) == c):
                    change = supported_change(markdown, rows, row, conflicts[row], reads)
                yield Finding("conflict", row.top, detail, change)
                continue
            product = _product(a, b)
            if patterned and min(triple) > 0 and product != c:
                if abs(product - c) <= Decimal("0.005"):
                    yield Finding("rounded", row.top, f"{a:,} × {b:,} = {product:,}，補讀 {c:,}")
                else:
                    yield Finding("mismatch", row.top, f"{a:,} × {b:,} 與 {c:,} 不符，請查欄位及計算方式。")
                continue
            numeric_match = pairs[a, b] == [c] and unique
            if recurring and not pairs[a, b] and unique and min(triple) > 0 and product == c:
                proposal = f"{a:,} × {b:,} = {c:,}"
        positions = [i for i in starts[cells[0]] if tuple(lines[i:i+len(cells)]) == cells]
        if not known[cells] and len(positions) == 1:
            span = range(positions[0], positions[0] + len(cells))
            if occupied.isdisjoint(span):
                occupied.update(span)
                plain.subtract(cells)
                yield Finding("aligned" if len(cells) > 1 else "repeat", row.top)
                continue
        if numeric_match:
            yield Finding("numbers", row.top)
        elif known[cells] == 1:
            known[cells] -= 1
            yield Finding("repeat", row.top)
        elif run and draft_series[run] == occurrences[run] == 1:
            yield Finding("series", row.top, f"{len(run)} 格")
        elif proposal:
            yield Finding("new", row.top, proposal)
        else:
            yield Finding("inspect", row.top)


_SENSITIVE = re.compile(r"[\d.,()+\-−%]+|\b(?:no|not|never|without|except|cannot)\b|n['’]t\b|不|無|无|未|否|沒|没|非|唔|冇", re.I)


def _sensitive(value):
    value = re.sub(r"([+\-−(])\s+(?=\d)", r"\1", value)
    value = re.sub(r"(?<=\d)\s+([%)])", r"\1", value)
    return [m for m in _SENSITIVE.findall(value) if re.search(r"\w", m)]


def _blur_findings(candidate, plain):
    """Compare lines only across unique, mutually aligned positions."""
    def readings(text):
        return [(y, _normal(value)) for y, value in
                re.findall(r"^(\d{1,3}\.\d)%  (.+)$", text, re.M)]

    def near(y, lines):
        return [i for i, (z, _) in enumerate(lines) if abs(float(y)-float(z)) <= .35]

    for block in candidate.split("\n\n"):
        if not block.startswith("模糊文字｜"):
            continue
        first, _, second = block.partition("\n黑白\n")
        left, right = readings(first), readings(second)
        matched = set()
        if not left and not right:
            yield Finding("unclear")
        for y, text in left:
            matches = near(y, right)
            if len(matches) != 1 or len(near(right[matches[0]][0], left)) != 1:
                yield Finding("unclear", y+"%", "銳化未能配對")
                continue
            matched.add(matches[0])
            other = right[matches[0]][1]
            if text != other:
                risk = _sensitive(text) != _sensitive(other)
                yield Finding("sensitive" if risk else "unclear", y+"%")
            elif plain[text] == 1:
                plain[text] -= 1
                yield Finding("repeat", y+"%")
            else:
                yield Finding("agree", y+"%")
        for i, (z, _) in enumerate(right):
            if i not in matched:
                yield Finding("unclear", z+"%", "黑白未能配對")


def _amount_findings(candidate):
    # Recompute from the recorded readings, never trust a saved subtotal note.
    for block in candidate.split("\n\n"):
        if not block.startswith("原頁橫向 ") or "增強對比 | 黑白補讀" not in block:
            continue
        rows, alerts = [], []
        for line in block.splitlines():
            if not re.match(r"^\d+\.\d% \| ", line):
                continue
            cells = line.removesuffix(" 【異文或缺讀】").split(" | ")
            if len(cells) != 5:
                rows.append(("", None))
                alerts.append(cells[0])
                continue
            pos, label, full, contrast, binary = cells
            a, b, c = map(money, (full, contrast, binary))
            if a != b or b is None or b != c:
                alerts.append(pos)
            # Permit a punctuation disagreement only if the signs and digits match.
            same_digits = re.sub(r"[.,]", "", full) == re.sub(r"[.,]", "", contrast)
            ok = b is not None and b == c and (a == b or full == "—" or (a is None and same_digits))
            rows.append((label, b if ok else None))
        checks = _checks(rows)
        if alerts or not checks or any("相差" in s for s in checks):
            yield Finding("unclear", "、".join(alerts), "核對金額欄的符號、小數及合計。")
        if checks:
            yield Finding("column", "", "。".join(checks))


def assess_readings(markdown, candidate, warning=""):
    """One unit per table row, paired line, unmatched reading or amount check."""
    findings = []
    if REPORT in candidate:
        plain = Counter(_normal(line) for line in markdown.splitlines() if line.strip())
        findings.extend(_table_findings(markdown, candidate, plain))
        findings.extend(_blur_findings(candidate, plain))
        if not findings:
            findings.append(Finding("inspect"))
    if "金額欄補讀候選" in candidate:
        amounts = list(_amount_findings(candidate))
        findings.extend(amounts or [Finding("inspect")])
    if re.search(r"(?:局部|金額欄)補讀(?:無結果|失敗|未取得|未找到)|補讀中斷", warning):
        findings.append(Finding("empty"))
    elif REPORT in candidate:
        if "模糊文字" in warning and "模糊文字｜" not in candidate:
            findings.append(Finding("empty", "", "模糊區未有額外讀數"))
        if re.search(r"疑似漏行|對齊欄位", warning) and not re.search(r"(?:疑似漏行|對齊欄位)｜", candidate):
            findings.append(Finding("empty", "", "表格未有額外讀數"))
    return findings


def summary(findings):
    counts = Counter(f.kind for f in findings)
    return "、".join(f"{title} {counts[k]}" for k, title in LABELS.items() if counts[k])


def _links(entry):
    n = entry.number
    link = f"[PDF {n}](04%20Verification%20index.md#pdf-{n})" if entry.candidate else f"PDF {n}"
    m = re.fullmatch(r"03 Source pages (\d+)\.pdf p\.(\d+)", entry.image)
    if m:
        link += f" · [圖冊 {m[1]} 第 {m[2]} 頁](03%20Source%20pages%20{m[1]}.pdf#page={m[2]})"
    return link


def _strip(doc, archive, n, position):
    """Include the visible source row in context. No enhancement or annotation."""
    if archive is None:
        return ""
    import pymupdf as fitz

    try:
        page = doc[n-1]
        y = float(position[:-1])/100
        rect = page.rect
        band = fitz.Rect(rect.x0, rect.y0 + max(0, y-.035)*rect.height,
                         rect.x1, rect.y0 + min(1, y+.035)*rect.height)
        scale = min(4.5, 2100/max(1, rect.width), 460/max(1, band.height))
        image = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=band, alpha=False)
        data = image.tobytes("png")
    except (RuntimeError, ValueError, MemoryError):
        return "原圖節錄未能產生，請查 03 圖冊。"
    name = f"08-row-{n:05d}-{position[:-1]}.png"
    archive.writestr(name, data)
    return f"![PDF {n} 距頁頂 {position} 附近的原圖]({name})"


def assessment_report(doc, entries, archive=None, *, by_page=None):
    assessed = []
    totals = Counter()
    for e in entries:
        findings = (by_page[e.number] if by_page is not None else
                    assess_readings(e.body, e.candidate, e.warning + " " + e.reason))
        if findings:
            assessed.append((e, findings))
            totals.update(f.kind for f in findings)
    report = [
        "# 補讀評估",
        f"本卷共 {len(entries)} 頁，{len(assessed)} 頁有局部補讀、金額欄結果或未能判讀的提示。"
        "先看下列異文，再按頁查新增讀數。頁碼連到 04 索引，圖冊連到 03 原圖。"
        "百分比指距頁頂的位置。",
        "只評估補讀差異。頁面原有 P1 至 P3 提示及 06 核對紀錄不變。"
        "手寫、圖像及其他整頁讀數仍按 04 索引核對。兩次補讀可能同時出錯。",
    ]
    if not assessed:
        return "\n\n".join(report + ["沒有可分類的局部補讀。"])
    report.append(f"末欄金額有 {totals['conflict']} 處異文。"
                  f"另有 {totals['repeat']} 項與草稿文字相同、{totals['aligned']} 行讀數順序相同、"
                  f"{totals['numbers']} 行末三數相同、{totals['series']} 行連續金額相同。下方把相同部分分組，毋須重複比對同一組字或數字。"
                  "仍須查欄位、項目描述及其他原頁提示。")
    if totals["conflict"]:
        report.append("## 先查末欄金額\n\n以末三個數字中前兩數配對，可能屬不同行。"
                      "只在附近欄位至少另有兩組不同數值符合乘法，且至少一組並非乘以一時，才提示哪項符合乘積。"
                      "請查表頭、單位、正負及折扣。先核對圖中間一行。")
        seen = set()
        for e, items in assessed:
            for f in items:
                if f.kind != "conflict":
                    continue
                report.append(f"### {_links(e)} · {f.position}\n\n{f.detail}")
                key = e.number, f.position
                if key not in seen:
                    report.append(_strip(doc, archive, *key))
                    seen.add(key)
    report.append("## 按頁查差異\n\n表格按行計，模糊文字按配對行或未配對讀數計。"
                  "乘積相符的候選行只表示未在草稿表格匹配到相同前兩數，未必漏行。"
                  "其他片段未能自動判斷。")
    queues = {
        "先查數字或否定詞": ("conflict", "sensitive", "mismatch", "column"),
        "有候選或未配對讀數": ("new", "unclear", "agree", "rounded"),
        "資料不足，直接查原圖": ("inspect", "empty"),
        "讀數已匹配，仍須查描述及欄位": ("numbers", "series", "aligned", "repeat"),
    }
    priority = {k: i for i, k in enumerate(k for group in queues.values() for k in group)}

    def rank(item):
        return min(priority[f.kind] for f in item[1]), item[0].number

    grouped = defaultdict(list)
    for e, items in sorted(assessed, key=rank):
        title = next(label for label, kinds in queues.items() if any(f.kind in kinds for f in items))
        grouped[title].append((e, items))
    for title, pages in grouped.items():
        report.append(f"## {title}（{len(pages)} 頁）")
        for e, items in pages:
            lines = [f"### {_links(e)}", "", summary(items)]
            for k in ("sensitive", "mismatch", "column", "new", "unclear", "agree", "rounded", "numbers", "series", "aligned", "empty"):
                fields = [" ".join(s for s in (f.position, f.detail) if s) for f in items
                          if f.kind == k and (f.position or f.detail)]
                if fields:
                    lines.append(f"\n- {LABELS[k]}　" + " · ".join(fields))
            report.append("\n".join(lines))
    return "\n\n".join(report)
