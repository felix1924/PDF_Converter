"""Local handover from an existing Folio transcript or the matching ZIP."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from . import __version__
from .budget import plan
from .documents import Catalogue, _page_set, _ranges
from .outputs import free_path, new_output
from .preflight import preflight
from .source_pages import extract_images, read_member, require_checksums, select_images
from .topic_search import search


TRANSCRIPT = "02 Transcript.md"
INDEX = "04 Verification index.md"
LOG = "06 Review log.jsonl"
TEXT_LIMIT = 128 * 1024 * 1024


class Bundle:
    def __init__(self, transcript: str, candidates: str | None = None):
        if not isinstance(transcript, str) or (candidates is not None and not isinstance(candidates, str)):
            raise ValueError("Choose a complete AI transcript or AI Handover ZIP.")
        self.transcript = transcript.removeprefix("\ufeff").replace("\r\n", "\n")
        self.book = Catalogue(self.transcript)
        self.candidates = candidates
        # The same PDF can have several transcripts and recovery passes. Never
        # apply a receipt to another edition, even if its PDF identifier matches.
        key = sha256(self.transcript.encode()).digest()
        if candidates is not None:
            key += sha256(candidates.encode()).digest()
        self.key = sha256(key).hexdigest()
        self.has_hashes = False

    @classmethod
    def from_archive(cls, archive: ZipFile):
        meta = json.loads(read_member(archive, "05 Source.json", 8 * 1024 * 1024))
        if not isinstance(meta, dict):
            raise ValueError("Invalid Folio source manifest.")
        hashes = meta.get("text_sha256")
        require_checksums(meta)

        def verified(name):
            data = read_member(archive, name, TEXT_LIMIT)
            if hashes is not None and (not isinstance(hashes, dict) or
                                       hashes.get(name) != sha256(data).hexdigest()):
                raise ValueError(f"Changed {name}. Open the original handover ZIP.")
            return data.decode("utf-8-sig")

        bundle = cls(verified(TRANSCRIPT), verified(INDEX))
        book = bundle.book
        if (meta.get("sha256") != book.sha256 or meta.get("page_count") != book.total
                or meta.get("labels") != [p.label for p in book.pages]):
            raise ValueError("Transcript and source manifest do not match.")
        if hashes is not None:
            verified(LOG)
            bundle.has_hashes = True
        return bundle

    def listing(self):
        return {**self.book.summary(), "index": self.book.index(), "key": self.key,
                "workspace": 1, "version": __version__,
                "archive": self.candidates is not None, "hashed": self.has_hashes}

    def check_key(self, key):
        if key != self.key:
            raise ValueError("Different transcript or recovery index. Reopen this handover.")

    def prepare(self, fields: dict, *, images_only=False) -> dict:
        """One preview is the actual export. Omitted pages are always explicit."""
        book = self.book
        chosen = set()
        found = None
        review = {}
        if "review_hits" in fields and type(fields["review_hits"]) is not bool:
            raise ValueError("Invalid search selection.")
        if fields.get("review_hits") and ("query" not in fields or any(
                fields.get(k) for k in ("ids", "categories", "pages"))):
            raise ValueError("Review search results separately from manual selections.")
        if not fields.get("review_hits") and ("exclude_hits" in fields or "hit_context" in fields):
            raise ValueError("Reopen search results to adjust the selection.")
        if "query" in fields:
            found = search(book, fields["query"], context=fields.get("context", 1),
                           candidates=self.candidates, include_candidates=fields.get("include_candidates", True))
            if fields.get("review_hits"):
                from .reader import prepare_hits
                chosen, review = prepare_hits(book, found, fields)
            else:
                chosen.update(found.pages)
        if found is None or any(fields.get(k) for k in ("ids", "categories", "pages")):
            chosen.update(book.select(fields.get("ids", []), fields.get("categories", []), fields.get("pages", "")))
        if type(fields.get("skip_instructions", False)) is not bool:
            raise ValueError("Invalid instruction filter.")
        withheld = set()
        if fields.get("skip_instructions"):
            withheld = chosen & book.instruction_pages
            chosen -= withheld
            if review:
                review["review"]["pages"] = _ranges(chosen)
                review["review"]["context"] = _ranges(chosen - found.hits)
        sent = set()
        if "receipt" in fields:
            receipt = fields["receipt"]
            if not isinstance(receipt, dict):
                raise ValueError("Invalid delivery record.")
            self.check_key(receipt.get("key"))
            sent = _page_set(receipt.get("pages"), book.total)
        omitted = sent & chosen
        remaining = chosen - omitted
        # An image request is independent of what text was previously sent.
        result = {**review, "selected": _ranges(chosen), "count": len(chosen),
                  "omitted": _ranges(omitted), "remaining": _ranges(remaining),
                  "images": select_images(book, chosen).summary(),
                  "search": found.summary() if found is not None else None,
                  "budget": None, "texts": []}
        if withheld:
            result["withheld"] = _ranges(withheld)
        if fields.get("preflight"):
            # Local inspection only. Never append the checklist, private
            # review notes or other page bodies to a download.
            result["checks"] = preflight(book, chosen)
        if remaining and not images_only:
            def note(subset):
                items = []
                if omitted:
                    items.append(f"本次增補未重附已交付的 {len(omitted)} 頁。若無法讀取較早資料，請索取所需頁面。")
                if found is not None:
                    items.append(found.note(subset))
                return "\n\n".join(items)

            batches = plan(book, remaining, fields.get("limit"), note)
            result["budget"] = batches.summary()
            result["texts"] = [part.markdown for part in batches.parts]
        return result

    def images(self, archive: ZipFile, fields: dict) -> bytes:
        self.check_key(fields.get("key"))
        return extract_images(self.book, self.book.select(pages=fields.get("pages", "")), archive)


def export_parts(result: dict) -> tuple[str, bytes]:
    texts = result["texts"]
    if not texts:
        raise ValueError("No matches." if not result["count"] else "All selected text is already marked as sent.")
    if len(texts) == 1:
        return ".md", texts[0].encode()
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as z:
        for i, text in enumerate(texts, 1):
            z.writestr(f"{i:03d} of {len(texts):03d}.md", text)
    return ".zip", output.getvalue()


def _write(path, suffix, data):
    target = free_path(path.with_suffix(suffix))
    with new_output(target) as tmp:
        tmp.write_bytes(data)
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, help="New output file (.md, .zip for multiple parts, .pdf for images)")
    parser.add_argument("--docs", help="Comma-separated IDs")
    parser.add_argument("--category", help="Comma-separated category keys")
    parser.add_argument("--pages", default="", help="Physical PDF pages, e.g. 1,3-5")
    parser.add_argument("--search", help="Phrase, OR expression or Folio Search block")
    parser.add_argument("--context", type=int, default=1)
    parser.add_argument("--no-candidates", action="store_true")
    parser.add_argument("--limit", type=int, help="Text token budget per part")
    parser.add_argument("--sent", type=Path, help="Receipt for text confirmed sent in this conversation")
    parser.add_argument("--receipt", type=Path, help="Write cumulative receipt. Reuse only after actually sending all parts.")
    parser.add_argument("--images", action="store_true", help="Export available P1 images only, from a ZIP")
    args = parser.parse_args()
    if args.images and (args.sent or args.receipt or args.limit is not None):
        parser.error("Text receipts and budgets do not apply to images.")
    try:
        with ExitStack() as stack:
            archive = None
            if args.source.suffix.lower() == ".zip":
                archive = stack.enter_context(ZipFile(args.source))
                bundle = Bundle.from_archive(archive)
            else:
                bundle = Bundle(args.source.read_text("utf8"))
            fields = {"pages": args.pages, "limit": args.limit}
            if args.search is not None:
                fields.update(query=args.search, context=args.context, include_candidates=not args.no_candidates)
            if args.docs is not None:
                fields["ids"] = [v.strip().upper() for v in args.docs.split(",")]
            if args.category is not None:
                fields["categories"] = [v.strip() for v in args.category.split(",")]
            if args.sent:
                fields["receipt"] = json.loads(args.sent.read_text("utf8"))
            result = bundle.prepare(fields, images_only=args.images)
            if result["search"]:
                print("Search", json.dumps(result["search"], ensure_ascii=False))
            if args.images:
                if not archive:
                    raise ValueError("Use the AI Handover ZIP to export images.")
                print("Images", json.dumps(result["images"], ensure_ascii=False))
                data = bundle.images(archive, {"key": bundle.key, "pages": result["selected"]})
                _write(args.output, ".pdf", data)
                return
            print("Already sent", result["omitted"] or "none")
            print("Budget", json.dumps(result["budget"], ensure_ascii=False))
            _write(args.output, *export_parts(result))
            if args.receipt:
                prior = fields.get("receipt", {}).get("pages", "")
                total = _page_set(prior, bundle.book.total) | _page_set(result["remaining"], bundle.book.total)
                receipt = {"key": bundle.key, "pages": _ranges(total)}
                _write(args.receipt, ".json", json.dumps(receipt).encode())
    except (OSError, ValueError, BadZipFile, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
