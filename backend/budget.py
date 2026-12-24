"""Plan complete, page-aligned Markdown exports using local files only."""
from __future__ import annotations

from base64 import b64decode
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
import tempfile

from .documents import Catalogue, _ranges


# Standard tiktoken cache key and published checksum of the o200k_base vocabulary.
_VOCAB = "fb374d419588a4632f3f557e76b4b70aebbca790"
_DIGEST = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"


def _locations():
    for key in ("TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR"):
        if key in os.environ:
            if os.environ[key]:
                yield Path(os.environ[key]) / _VOCAB
            return
    yield Path.home() / ".folio" / "tokenizer-cache" / _VOCAB
    yield Path(tempfile.gettempdir()) / "data-gym-cache" / _VOCAB
    yield Path(__file__).resolve().parent.parent / "local-review" / "tokenizer-cache" / _VOCAB


@lru_cache(maxsize=1)
def _encoder():
    # get_encoding() can download on a cache miss or corrupt entry. Construct
    # the ordinary-text encoding directly, without invoking the plugin registry.
    for path in _locations():
        try:
            if path.anchor.startswith("\\\\") or path.stat().st_size > 8_000_000:
                continue
            data = path.read_bytes()
            if sha256(data).hexdigest() != _DIGEST:
                continue
            from tiktoken import Encoding

            ranks = {b64decode(key): int(rank) for key, rank in
                     (line.split() for line in data.splitlines() if line)}
            # o200k_base pre-tokenisation rules. Treat special-token literals
            # in document text as ordinary characters.
            prefix = r"[^\r\n\p{L}\p{N}]?"
            upper = r"[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]"
            lower = r"[\p{Ll}\p{Lm}\p{Lo}\p{M}]"
            suffix = r"(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
            pattern = "|".join((
                prefix + upper + "*" + lower + "+" + suffix,
                prefix + upper + "+" + lower + "*" + suffix,
                r"\p{N}{1,3}", r" ?[^\s\p{L}\p{N}]+[\r\n/]*", r"\s*[\r\n]+", r"\s+(?!\S)", r"\s+",
            ))
            return Encoding("o200k_base", pat_str=pattern, mergeable_ranks=ranks,
                            special_tokens={"<|endoftext|>": 199999, "<|endofprompt|>": 200018})
        except (ImportError, OSError, TypeError, ValueError):
            continue
    return None


def count_tokens(text: str) -> int:
    """Count ordinary o200k_base tokens or conservatively bound them by UTF-8 bytes."""
    encoder = _encoder()
    return len(encoder.encode_ordinary(text)) if encoder else len(text.encode("utf-8"))


@dataclass
class Part:
    pages: set[int]
    markdown: str
    tokens: int
    oversized: bool = False


@dataclass
class Plan:
    parts: list[Part]
    limit: int | None
    method: str

    def summary(self) -> dict:
        return {
            "method": self.method, "estimated": self.method != "o200k_base", "limit": self.limit,
            "tokens": sum(p.tokens for p in self.parts), "count": len(self.parts),
            "pages": sum(len(p.pages) for p in self.parts),
            "oversized": [n for p in self.parts if p.oversized for n in p.pages],
            "parts": [{"number": i, "ranges": _ranges(p.pages), "pages": len(p.pages),
                       "tokens": p.tokens, "oversized": p.oversized}
                      for i, p in enumerate(self.parts, 1)],
        }


def plan(book: Catalogue, pages: set[int], limit: int | None = None,
         note: Callable[[set[int]], str] | None = None) -> Plan:
    """Pack selected pages in order. Never split a page or drop it to meet a limit."""
    if limit is not None and (type(limit) is not int or limit <= 0):
        raise ValueError("The token limit must be a positive integer.")
    if not pages or any(type(n) is not int or not 1 <= n <= book.total for n in pages):
        raise ValueError("Select at least one valid physical PDF page.")
    ordered = sorted(set(pages))
    stops = [0] + [bisect_right(ordered, d.end) for d in book.docs]
    result = Plan([], limit, "o200k_base" if _encoder() else "utf8_bytes")

    def render(start, end):
        subset = set(ordered[start:end])
        text = book.excerpt(pages=_ranges(subset))
        extra = note(subset) if note else ""
        if extra:
            text = text.replace("\n\n", "\n\n" + extra + "\n\n", 1)
        return Part(subset, text, count_tokens(text))

    if limit is None:
        result.parts.append(render(0, len(ordered)))
        return result

    start = 0
    while start < len(ordered):
        best = render(start, start + 1)
        if best.tokens > limit:
            best.oversized = True
            warning = "本頁連同閱卷提示已超出本批預算。保留全頁，請另行處理。"
            best.markdown = best.markdown.replace("\n\n", "\n\n" + warning + "\n\n", 1)
            best.tokens = count_tokens(best.markdown)
        else:
            # Grow exponentially, then bisect. Repeatedly encoding the entire
            # remaining selection is quadratic for long documents and small limits.
            low, high = start + 1, len(ordered) + 1
            while low + 1 < high:
                end = (min(start + 2 * (low - start), len(ordered))
                       if high > len(ordered) else (low + high) // 2)
                part = render(start, end)
                if part.tokens <= limit:
                    best, low = part, end
                else:
                    high = end
            # Move a partial next document to the next batch. Recheck the
            # resulting text since scoped notes and headings can change size.
            boundary = stops[bisect_right(stops, low) - 1]
            if start < boundary < low:
                whole = render(start, boundary)
                if whole.tokens <= limit:
                    best = whole
        result.parts.append(best)
        start += len(best.pages)
    return result
