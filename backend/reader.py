"""Local page previews and manual refinement of existing Folio searches."""
from __future__ import annotations

import re
import unicodedata
from html import unescape

from .documents import Catalogue, _page_set, _ranges, _unreadable
from .source_pages import _reference
from .topic_search import SearchResult, _matcher, _request


def _metadata(page, doc):
    return {
        "page": page.number, "label": page.label, "priority": page.priority,
        "image": bool(_reference(page)), "unreadable": _unreadable(page),
        "id": doc.id, "title": doc.title, "group": doc.group, "basis": doc.basis,
        "start": doc.start, "end": doc.end,
    }


def _label(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def read_page(book: Catalogue, fields: dict) -> dict:
    """A printed label is never assumed to be a physical page or a unique key."""
    if ("page" in fields) == ("label" in fields):
        raise ValueError("Use one PDF page or one page label.")
    if "label" in fields:
        value = fields["label"]
        if not isinstance(value, str) or len(value) > 256 or not _label(value):
            raise ValueError("Enter a page label.")
        label = _label(value)
        matches = [p.number for p in book.pages if _label(p.label) == label]
        if len(matches) != 1:
            return {"choices": matches}
        n = matches[0]
    else:
        n = fields["page"]
        if type(n) is not int or not 1 <= n <= book.total:
            raise ValueError("Choose a physical PDF page within this transcript.")
    p = book.pages[n-1]
    doc = next(d for d in book.docs if d.start <= n <= d.end)
    return {**_metadata(p, doc), "note": p.note, "body": p.body}


_PARAGRAPH = re.compile(
    r"^\s*(?:第\s*([0-9]{1,3}[A-Za-z]?)\s*段(?=[\s：:])|"
    r"([0-9]{1,3}[A-Za-z]?)(?:[.．]\s+|、)(?=[^\s\d]))")
_MORE_NUMBERING = re.compile(r"(?:\s|[。！？])(?:第\s*\d+\s*段|[0-9]{1,3}[A-Za-z]?(?:[.．]\s+|、))")


def _sample(raw, matches, category):
    """Prefer a complete matching line. Never cut a number or guess a paragraph."""
    # Keep markup inert. Break tables at row boundaries for local review only.
    text = re.sub(r"</tr\s*>", "\n", raw, flags=re.I)
    for line in text.splitlines():
        if not matches(line):
            continue
        snippet = unescape(re.sub(r"</?(?:table|tr|td|th)\b[^>\n]*>", "|", line, flags=re.I)).strip()
        para = ""
        if (category in ("pleadings", "orders", "witness") and (m := _PARAGRAPH.match(snippet))
                and not _MORE_NUMBERING.search(snippet[m.end():])):
            para = m[1] or m[2]
        if len(snippet) <= 360:
            return snippet, para
        # A long line can contain many sentences. Only show complete units.
        for sentence in re.split(r"(?<=[。！？!?])|(?<=\.)\s+(?=[A-Z])", line):
            if len(sentence) <= 360 and matches(sentence):
                return unescape(sentence).strip(), para
    # Handle e.g. English words hyphenated over two OCR lines. Avoid attributing
    # text on one line to any paragraph number on another.
    if len(raw) <= 360:
        return raw.strip(), ""
    lines = text.splitlines()
    for a, b in zip(lines, lines[1:]):
        pair = a + "\n" + b
        if len(pair) <= 360 and matches(pair):
            return pair.strip(), ""
    return "", ""


def prepare_hits(book: Catalogue, found: SearchResult, fields: dict) -> tuple[set[int], dict]:
    """Rebuild the union within document boundaries. An explicit exclusion wins."""
    hits = found.hits
    excluded = _page_set(fields.get("exclude_hits", ""), book.total)
    overrides = fields.get("hit_context", {})
    if not excluded <= hits or not isinstance(overrides, dict) or len(overrides) > len(hits):
        raise ValueError("Review the selected matches again.")
    for key, width in overrides.items():
        if (not isinstance(key, str) or not re.fullmatch("[1-9][0-9]{0,7}", key)
                or int(key) not in hits or type(width) is not int or not 0 <= width <= 10):
            raise ValueError("Use 0–10 context pages per match.")
    terms, _, _ = _request(fields["query"], found.context, found.enabled)
    matches = _matcher(terms)
    rows, selected = [], set()
    for d in book.docs:
        for n in range(d.start, d.end+1):
            if n not in hits:
                continue
            p = book.pages[n-1]
            width = overrides.get(str(n), found.context)
            if n not in excluded:
                selected.update(range(max(d.start, n-width), min(d.end, n+width)+1))
            snippet, para = _sample(p.body, matches, d.category) if n in found.body else ("", "")
            rows.append({**_metadata(p, d), "snippet": snippet, "para": para,
                         "in_body": n in found.body, "in_title": n in found.titles,
                         "in_readings": n in found.candidates,
                         "reading": found.candidates.get(n, "")})
    blocked = selected & excluded
    selected -= excluded
    review = {"rows": rows, "count": len(hits - excluded), "excluded": _ranges(excluded),
              "context": _ranges(selected - hits), "pages": _ranges(selected), "skipped": _ranges(blocked)}
    return selected, {"review": review}
