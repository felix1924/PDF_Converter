"""Reversible formatting for Folio AI transcripts. No OCR, PDF access or model calls."""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re

from . import __version__


_CELL = re.compile(r'<td(?: rowspan="([1-9][0-9]?)")?(?: colspan="([1-9][0-9]?)")?>([^<|\t\r\n]*)</td>')
_SPAN = re.compile(r"@([1-9][0-9]?)x([1-9][0-9]?):")
_FENCE = "~~~folio-table"
_BLOCK = re.compile(r"^~~~folio-table\n((?:\|[^\n]*\|\n)+)~~~$", re.M)
_TABLE_KEY = ("在 folio-table 內，每行以 `|` 分欄，首尾 `|` 為邊界。`||` 表示空欄，切勿當作零。"
              "`@2x3:` 表示跨 2 行 3 欄，`^` 延續上格，`<` 延續左格。合併格只讀一次。")


def _grid(table: str) -> str | None:
    """Only accept the exporter's plain, rectangular subset of HTML."""
    if not table.startswith("<table><tr>") or not table.endswith("</tr></table>"):
        return None
    rows = table[len("<table><tr>"):-len("</tr></table>")].split("</tr><tr>")
    if len(rows) > 4096:
        return None
    grid = [{} for _ in rows]
    slots = cells = 0
    for i, raw in enumerate(rows):
        pos = j = 0
        while pos < len(raw):
            cell = _CELL.match(raw, pos)
            if not cell:
                return None
            pos = cell.end()
            value = cell[3]
            if value.strip() in ("^", "<") or value.lstrip().startswith("@"):
                return None
            height, width = int(cell[1] or 1), int(cell[2] or 1)
            while j in grid[i]:
                j += 1
            slots += height * width
            cells += 1
            if i + height > len(rows) or j + width > 128 or slots > 65536:
                return None
            for y in range(i, i + height):
                for x in range(j, j + width):
                    if x in grid[y]:
                        return None
                    grid[y][x] = "^" if y != i else "<"
            prefix = f"@{height}x{width}:" if height > 1 or width > 1 else ""
            grid[i][j] = prefix + value
            j += width
    columns = len(grid[0])
    # A form dominated by span markers can use more tokens than its HTML.
    if not columns or slots > 2.5 * cells or any(len(r) != columns or max(r) >= columns for r in grid):
        return None
    return "\n".join("|" + "|".join(r[x] for x in range(columns)) + "|" for r in grid)


def _html(grid: str) -> str:
    result = ["<table>"]
    for row in grid.split("\n"):
        result.append("<tr>")
        for value in row[1:-1].split("|"):
            if value in ("^", "<"):
                continue
            tag = "<td"
            if span := _SPAN.match(value):
                if span[1] != "1":
                    tag += f' rowspan="{span[1]}"'
                if span[2] != "1":
                    tag += f' colspan="{span[2]}"'
                value = value[span.end():]
            result.append(tag + ">" + value + "</td>")
        result.append("</tr>")
    result.append("</table>")
    return "".join(result)


@dataclass
class CompactStats:
    tables: int = 0
    compact_tables: int = 0
    coded_notes: int = 0
    original_bytes: int = 0
    compact_bytes: int = 0


def _tables(text: str, stats: CompactStats) -> str:
    # Do not rewrite examples in fenced blocks, inline HTML or nested tables.
    stats.tables = len(re.findall(r"<table\b", text, re.I))
    if not stats.tables:
        return text
    lines = text.split("\n")
    depth = 0
    fence = ""
    for i, line in enumerate(lines):
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            continue
        if opener := re.match(r"^ *(~{3,}|`{3,})", line):
            fence = opener[1]
            continue
        if "<" not in line:
            continue
        tags = re.findall(r"</?table\b", line, re.I)
        if depth == 0 and tags == ["<table", "</table"]:
            grid = _grid(line)
            if grid is not None and _html(grid) == line:
                block = f"{_FENCE}\n{grid}\n~~~"
                if len(block) < len(line):
                    lines[i] = block
                    stats.compact_tables += 1
        for tag in tags:
            depth = max(0, depth + (-1 if tag.startswith("</") else 1))
    return "\n".join(lines)


_PAGE = re.compile(r'(^<a id="pdf-([1-9][0-9]*)"></a>\n\n## PDF \2 · [^\n]+ · P[123]\n\n> )([^\n]+)', re.M)
_NOTE = re.compile(r"([^·\n]+?)(?: · 03 Source pages ([0-9]{3,})\.pdf p\.([0-9]+))?")
_CODE = re.compile(r"W([0-9]+(?:,[0-9]+)*)(?: · 圖([0-9]{3,})/([0-9]+))?")
_NOTE_KEY = "W 後數字對照下列提示，圖001/2 指 03 Source pages 001.pdf 第 2 頁。完整提示見 04 索引。"
_START = "<!-- folio-compact-v1 "
_END = "<!-- /folio-compact-v1 -->\n\n"
_FIRST = '<a id="pdf-1"></a>\n\n## PDF 1 · '


def _notes(text: str, stats: CompactStats) -> tuple[str, str]:
    """Shorten repeated Folio notes only. Keep unusual warnings and changes visible."""
    frequencies = Counter()
    notes = {}
    for page in _PAGE.finditer(text):
        raw = page[3]
        m = _NOTE.fullmatch(raw)
        if not m or re.search(r"金額欄空白|末欄金額有異文|自動修訂", raw):
            continue
        keys = re.split(r"、(?!問答或刪改)", m[1])
        frequencies.update(keys)
        notes[raw] = (keys, f" · 圖{m[2]}/{m[3]}" if m[2] else "")
    codes = {key: str(i) for i, (key, count) in enumerate(frequencies.most_common(), 1) if count > 1}
    if not codes:
        return text, ""
    replacements = {}
    for raw, (keys, image) in notes.items():
        if all(key in codes for key in keys):
            short = "W" + ",".join(codes[key] for key in keys) + image
            if len(short.encode()) < len(raw.encode()):
                replacements[raw] = short
    legend = _NOTE_KEY + "\n" + "\n".join(f"- W{code} {key}" for key, code in codes.items())
    result = _PAGE.sub(lambda p: p[1] + replacements.get(p[3], p[3]), text)
    if len(result.encode()) + len(legend.encode()) >= len(text.encode()):
        return text, ""
    stats.coded_notes = sum(p[3] in replacements for p in _PAGE.finditer(text))
    return result, legend


def restore_transcript(text: str) -> str:
    """Undo generated formatting and verify the entire original UTF-8 transcript."""
    before, start, rest = text.partition(_START)
    header, end, pages = rest.partition(_END)
    if not start or not end or not pages.startswith(_FIRST):
        raise ValueError("Missing Folio compact transcript header.")
    expected, _, legend = header.partition(" -->\n")
    keys = dict(re.findall(r"^- W([0-9]+) (.+)$", legend, re.M))

    def expand_note(page):
        m = _CODE.fullmatch(page[3])
        if not m:
            return page[0]
        parts = m[1].split(",")
        if not all(k in keys for k in parts):
            raise ValueError("Unknown Folio warning code.")
        image = f" · 03 Source pages {m[2]}.pdf p.{m[3]}" if m[2] else ""
        return page[1] + "、".join(keys[k] for k in parts) + image

    if keys:
        pages = _PAGE.sub(expand_note, pages)

    def expand_table(block):
        grid = block[1][:-1]
        original = _html(grid)
        if _grid(original) != grid:
            raise ValueError("Inconsistent merged table cells.")
        return original

    original = before + _BLOCK.sub(expand_table, pages)
    if hashlib.sha256(original.encode()).hexdigest() != expected:
        raise ValueError("Restored text differs from the original AI transcript.")
    return original


def compact_transcript(text: str) -> tuple[str, CompactStats]:
    """Use the smaller representation only after an exact whole-file round trip."""
    source = text.encode()
    stats = CompactStats(original_bytes=len(source), compact_bytes=len(source))
    before, sep, rest = text.partition(_FIRST)
    if not sep or _START in text or _END in text or _FENCE in text or "\r" in text:
        return text, stats
    pages = sep + rest
    if not before.startswith("# Folio ") or "## 工作謄本" not in before:
        return text, stats
    expected = re.search(r"^原 PDF 共 ([0-9]+) 頁", before, re.M)
    ids = [match[2] for match in _PAGE.finditer(pages)]
    if (not expected or expected[1] != str(len(ids))
            or any(n != str(i) for i, n in enumerate(ids, 1))):
        return text, stats
    pages, legend = _notes(pages, stats)
    compact = _tables(pages, stats)
    if stats.compact_tables and len(compact.encode()) + len(_TABLE_KEY.encode()) < len(pages.encode()):
        legend = _TABLE_KEY + "\n\n" + legend
        pages = compact
    else:
        stats.compact_tables = 0
    if not legend:
        return text, stats
    header = (f"{_START}{hashlib.sha256(source).hexdigest()} -->\n"
              f"### Folio {__version__} 精簡格式\n\n{legend.rstrip()}\n{_END}")
    result = before + header + pages
    if len(result.encode()) < len(source):
        try:
            if restore_transcript(result) == text:
                stats.compact_bytes = len(result.encode())
                return result, stats
        except ValueError:
            pass
    stats.compact_tables = stats.coded_notes = 0
    return text, stats


def convert_file(source: Path, output: Path, *, restore: bool = False) -> Path:
    """Convert a saved AI transcript without reading any linked documents."""
    from .outputs import free_path, new_output

    text = source.read_bytes().decode("utf8")
    if restore:
        result = restore_transcript(text)
    else:
        result, _ = compact_transcript(text)
        if result == text:
            raise ValueError("No smaller reversible output. Use the existing AI transcript.")
    target = free_path(output)
    with new_output(target) as tmp:
        tmp.write_bytes(result.encode("utf8"))
    return target


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path, help="02 Transcript.md or standalone AI transcript")
    parser.add_argument("output", type=Path, help="New Markdown file")
    parser.add_argument("--restore", action="store_true", help="Undo compact formatting")
    args = parser.parse_args()
    try:
        print(convert_file(args.transcript, args.output, restore=args.restore))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
