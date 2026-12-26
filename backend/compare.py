"""Compare saved Folio transcriptions without opening PDFs or running OCR."""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from hashlib import sha256

from .documents import _ranges, _unreadable


def _identity(bundle):
    book = bundle.book
    return {"key": bundle.key, "sha256": book.sha256, "pages": book.total,
            "legacy": book.legacy, "archive": bundle.candidates is not None,
            "hashed": bundle.has_hashes}


class _Edition:
    def __init__(self, bundle):
        self.pages = {p.number: p for p in bundle.book.pages}
        self.labels = Counter(p.label for p in self.pages.values())
        # Compare expanded tables. Ignore only final line feeds, which may
        # appear when a page becomes the last page of a saved transcript.
        self.text = {n: p.body.rstrip("\n") for n, p in self.pages.items() if not _unreadable(p)}
        self.digests = {n: sha256(text.encode()).digest() for n, text in self.text.items()}
        self.copies = Counter(self.digests.values())
        self.sections = {}
        for doc in bundle.book.docs:
            # Group heading and bookmark are useful metadata, not page identity.
            key = (sha256(doc.group.encode()).digest(), sha256(doc.title.encode()).digest(),
                   doc.category, doc.possible_instructions)
            for n in range(doc.start, doc.end + 1):
                self.sections[n] = key

    def ref(self, n):
        if n is None:
            return None
        page = self.pages[n]
        return {"pdf": n, "label": _clip(page.label), "priority": page.priority,
                "unreadable": n not in self.text, "duplicate": self.copies[self.digests.get(n)] > 1,
                "instructions": self.sections[n][3]}


def _align(old, new):
    """Match each occurrence once. Unreadable placeholders are never anchors."""
    pairs, taken = {}, set()

    def link(a, b, basis):
        pairs[b] = (a, basis)
        taken.add(a)

    # Prefer like labels for repeated pages. A duplicate is still ambiguous.
    for with_label in (True, False):
        def key(side, n):
            digest = side.digests[n]
            return (digest, side.pages[n].label) if with_label else digest

        available = defaultdict(deque)
        for a in old.text:
            if a not in taken:
                available[key(old, a)].append(a)
        for b in new.text:
            if b not in pairs and (group := available.get(key(new, b))):
                link(group.popleft(), b, "exact")

    # Corresponding gaps of equal length between ordered anchors give a
    # provisional pairing for edited pages even if a new cover shifted labels.
    anchors = [(a, b) for b, (a, _) in sorted(pairs.items())]
    if anchors and all(x[0] < y[0] for x, y in zip(anchors, anchors[1:])):
        stops = [(0, 0), *anchors, (len(old.pages) + 1, len(new.pages) + 1)]
        for (a, b), (c, d) in zip(stops, stops[1:]):
            if c - a == d - b:
                for offset in range(1, c - a):
                    link(a + offset, b + offset, "position")

    # Where correspondence is otherwise uncertain, never pair on a repeated
    # label. Expose unmatched pages on both sides instead of dropping them.
    unique = {p.label: a for a, p in old.pages.items() if a not in taken and old.labels[p.label] == 1}
    for b, page in new.pages.items():
        if b not in pairs and new.labels[page.label] == 1 and page.label in unique:
            link(unique[page.label], b, "label")
    return pairs


def _clip(text, limit=200):
    if len(text) <= limit:
        return text
    return text[:limit // 2] + " […] " + text[-limit // 2:]


def _snippets(a, b):
    """One bounded window per side, linear even for very long repetitive tables."""
    start = end = 0
    length = min(len(a), len(b))
    while start < length and a[start] == b[start]:
        start += 1
    while end < length - start and a[-end - 1] == b[-end - 1]:
        end += 1

    def excerpt(text):
        if not text:
            return ""
        i, j = max(0, start - 24), min(len(text), len(text) - end + 24)
        return ("… " if i else "") + _clip(text[i:j]) + (" …" if j < len(text) else "")

    return [excerpt(a), excerpt(b)]


def compare_versions(bundle, previous) -> dict:
    """Current first. Only new or revised readable text enters the default pick."""
    if bundle.book.total + previous.book.total > 40000:
        raise ValueError("Compare up to 40,000 pages across both transcripts.")
    old, new = _Edition(previous), _Edition(bundle)
    same_pdf = previous.book.sha256 == bundle.book.sha256
    fixed = (same_pdf and not previous.book.legacy and not bundle.book.legacy
             and len(old.pages) == len(new.pages))
    pairs = ({n: (n, "pdf") for n in new.pages} if fixed else _align(old, new))
    previous_only = old.pages.keys() - {a for a, _ in pairs.values()}
    counts = dict.fromkeys(("changed", "added", "removed", "review", "moved", "metadata", "same"), 0)
    rows, selected = [], set()

    def visit(a, b, basis):
        before, after = old.pages.get(a), new.pages.get(b)
        fields = []
        if before and after:
            for attr in ("label", "priority", "note"):
                if getattr(before, attr) != getattr(after, attr):
                    fields.append(attr)
            if old.sections[a] != new.sections[b]:
                fields.append("section")
        if before and a not in old.text or after and b not in new.text:
            kind = "review"
        elif not before:
            kind = "added"
        elif not after:
            kind = "removed"
        elif old.text[a] != new.text[b]:
            kind = "changed"
        elif a != b:
            kind = "moved"
        else:
            kind = "metadata" if fields else "same"
        counts[kind] += 1
        if kind == "same":
            return
        row = {"kind": kind, "basis": basis, "previous": old.ref(a), "current": new.ref(b),
               "fields": fields}
        if kind in ("changed", "added", "removed", "review"):
            if b in new.text:
                selected.add(b)
            row["snippets"] = _snippets(old.text.get(a, ""), new.text.get(b, ""))
        rows.append(row)

    for b in new.pages:
        a, basis = pairs.get(b, (None, "unmatched"))
        visit(a, b, basis)
    for a in sorted(previous_only):
        visit(a, None, "unmatched")

    return {"previous": _identity(previous), "current": _identity(bundle),
            "same_pdf": same_pdf, "fixed": fixed,
            "index_changed": previous.candidates != bundle.candidates,
            "counts": counts, "pages": _ranges(selected), "selected_count": len(selected),
            "review": _ranges(new.pages.keys() - new.text.keys()),
            "previous_review": _ranges(old.pages.keys() - old.text.keys()),
            "duplicates": _ranges(n for n, digest in new.digests.items() if new.copies[digest] > 1),
            "previous_duplicates": _ranges(n for n, digest in old.digests.items() if old.copies[digest] > 1),
            "rows": rows}
