"""Page-level checks on the existing text only, independent of the AI excerpt."""
from collections import defaultdict

from .documents import Catalogue, _ranges, _unreadable


def preflight(book: Catalogue, selected: set[int]) -> dict:
    # Give the interface ranges, not excerpts or titles of unselected material.
    # In particular, an unreadable page cannot be ruled out by a text search.
    blank = {p.number for p in book.pages if _unreadable(p)}
    priority = {p.number for p in book.pages if p.priority == "P1"}
    details = {p.number for p in book.pages if p.priority == "P2"}
    partial = set()
    for doc in book.docs:
        picked = selected.intersection(range(doc.start, doc.end + 1))
        if len(picked) < doc.end - doc.start + 1:
            partial.update(picked)

    # Identical transcripts can hide different signatures and manuscript notes.
    # Report every group but do not remove pages or imply image equivalence.
    bodies = defaultdict(list)
    for n in sorted(selected - blank):
        bodies[book.pages[n - 1].body.rstrip("\n")].append(n)
    return {
        "unreadable": _ranges(blank & selected),
        "unreadable_outside": _ranges(blank - selected),
        "p1": _ranges(priority & selected),
        "p2": _ranges(details & selected),
        "instructions": _ranges(book.instruction_pages & selected),
        "partial": _ranges(partial),
        "same_text": [_ranges(group) for group in bodies.values() if len(group) > 1],
    }
