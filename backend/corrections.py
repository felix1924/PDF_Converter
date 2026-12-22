"""Conservative, text-only changes to the AI transcript. No PDF or OCR calls."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re

from .recovery import money
from .regions import PositionedRow


def recovery_stamp(pdf_hash: str, number: int, section: str) -> str:
    """Detect edits to a working page, including its saved readings. Not a signature."""
    data = f"{pdf_hash}\n{number}\n{section}".replace("\r\n", "\n").encode("utf8")
    return f"<!-- folio-recovery-v1 {number} {hashlib.sha256(data).hexdigest()} -->"


@dataclass(frozen=True)
class Correction:
    line: int
    item: str
    unit: str
    quantity: str
    rate: str
    before: str
    after: str
    top: str
    left: str


_ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9./+-]{2,63}")
_UNIT = re.compile(r"m[23²³]?|mm|kg|t|no\.?|nr|pcs?|hrs?|md", re.I)
_AMOUNT = re.compile(r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]*|0)\.[0-9]{2}")
_LAST = re.compile(r"(?<=\|)([ \t]*)([0-9,.]+)([ \t]*\|[ \t]*)\Z")
_SIZE = re.compile(r"^0+(?=[1-9][0-9]*(?:mm|cm|m)\Z)")


def _cells(line):
    line = line.strip()
    if line.startswith("|") and line.endswith("|") and "\\|" not in line:
        return tuple(s.strip() for s in line[1:-1].split("|"))
    return ()


def _aligned(peer, target):
    if len(peer.cells) != 6 or peer.cells[2] != target.cells[2]:
        return False
    a, b, c = map(money, peer.cells[-3:])
    if not (a and b and c and min(a, b, c) > 0 and a * b == c):
        return False
    return all(abs(float(x[:-1]) - float(y[:-1])) <= 2.5
               for x, y in zip(peer.left[-3:], target.left[-3:]))


def supported_change(body: str, rows: list[PositionedRow], row: PositionedRow,
                     original: str, probes: list[tuple[str, str]]) -> Correction | None:
    """After arithmetic and uniqueness checks, require item and neighbour agreement."""
    if len(row.cells) != 6 or probes != [(row.cells[-1], row.cells[-1])]:
        return None
    item, _, unit, qty, rate, reading = row.cells
    if not (_ITEM.fullmatch(item) and re.search("[A-Za-z]", item) and re.search("[0-9]", item)
            and _UNIT.fullmatch(unit) and all(_AMOUNT.fullmatch(s) for s in (qty, rate, reading, original))):
        return None
    # One printed integer digit only. No inference about scale, punctuation or cents.
    if (len(original) != len(reading) or original[-3:] != reading[-3:]
            or sum(x != y for x, y in zip(original, reading)) != 1):
        return None
    if sum(r.cells[0] == item for r in rows) != 1 or sum(r.top == row.top for r in rows) != 1:
        return None
    lines = body.split("\n")
    parsed = [_cells(line) for line in lines]
    matches = [i for i, cells in enumerate(parsed) if cells and cells[0] == item]
    if len(matches) != 1:
        return None
    i, j = matches[0], rows.index(row)
    if not (0 < i < len(lines)-1 and 0 < j < len(rows)-1):
        return None
    if (len(parsed[i]) != 6 or parsed[i][2:] != (unit, qty, rate, original)
            or not _LAST.search(lines[i])):
        return None
    # Only ignore zero padding on a single whole metric length.
    description = parsed[i][1]
    if not description or _SIZE.sub("", description) != _SIZE.sub("", row.cells[1]):
        return None
    # Reject crossed columns, repeated rows, detached bands and misplaced crops.
    xs = [float(x[:-1]) for x in row.left]
    if any(x >= y for x, y in zip(xs, xs[1:])):
        return None
    peers = set()
    for offset in (-1, 1):
        peer = rows[j+offset]
        delta = offset * (float(peer.top[:-1]) - float(row.top[:-1]))
        if (not .35 < delta <= 3 or not _aligned(peer, row)
                or len(parsed[i+offset]) != 6 or parsed[i+offset][2:] != peer.cells[2:]):
            return None
        peers.add(peer.triple()[:2])
    if len(peers) != 2 or not any(1 not in pair for pair in peers):
        return None
    return Correction(i+1, item, unit, qty, rate, original, reading, row.top, row.left[-1])


def corrected_body(body: str, changes: list[Correction]) -> str:
    """Patch a unique last cell per line, retaining all other bytes and line endings."""
    lines = body.split("\n")
    for change in changes:
        i = change.line - 1
        match = _LAST.search(lines[i])
        if not match or match[2] != change.before:
            raise ValueError("Correction no longer matches the source row.")
        lines[i] = lines[i][:match.start(2)] + change.after + lines[i][match.end(2):]
    return "\n".join(lines)
