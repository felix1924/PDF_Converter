"""Build a selection from saved Folio P1 JPEGs, without reopening a source PDF."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

from PIL import Image
import pymupdf as fitz

from .documents import Catalogue, Page, _ranges


_MIB = 1024 * 1024
_PART_LIMIT = 32 * _MIB
_OUTPUT_LIMIT = 128 * _MIB


def require_checksums(manifest: dict) -> None:
    """File checksums became mandatory for newly written ZIPs in 0.19."""
    version = re.match(r"^([0-9]+)\.([0-9]+)\.", str(manifest.get("folio_version", "")))
    if version and (int(version[1]), int(version[2])) >= (0, 19) and (
            not isinstance(manifest.get("text_sha256"), dict)
            or not isinstance(manifest.get("image_sha256"), dict)):
        raise ValueError("Missing checksums in the Folio manifest.")


_REFERENCE = re.compile(r"(?:^| · )(03 Source pages ([0-9]{3,8})\.pdf) p\.([1-9][0-9]{0,5})(?= · |$)")


def read_member(archive: ZipFile, name: str, max_bytes: int) -> bytes:
    """Read a unique, bounded root member. Never extract archive paths to disk."""
    seen = set()
    for item in archive.infolist():
        key = item.filename.casefold()
        if (key in seen or not key or key in (".", "..") or item.filename != item.orig_filename
                or re.search(r"[/\\:\x00-\x1f]", key)):
            raise ValueError("Duplicate or unsafe handover ZIP entry.")
        seen.add(key)
    try:
        entry = archive.getinfo(name)
        if (entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or entry.file_size > max_bytes or entry.compress_size > max_bytes * 1.1 + 4096):
            raise ValueError(f"Oversized or unsupported handover entry: {name}")
        with archive.open(entry) as stream:
            data = stream.read(max_bytes + 1)
        if len(data) != entry.file_size:
            raise ValueError(f"Invalid length for {name}")
        return data
    except (BadZipFile, KeyError, EOFError, OSError, RuntimeError, zlib.error) as exc:
        raise ValueError(f"Missing or corrupt handover entry: {name}") from exc


@dataclass
class ImageSelection:
    available: set[int]
    missing: set[int]

    def summary(self) -> dict:
        return {"count": len(self.available), "pages": _ranges(self.available),
                "missing_count": len(self.missing), "missing": _ranges(self.missing)}


def _reference(page: Page) -> tuple[str, int] | None:
    if "03 Source pages" not in page.note:
        return None
    match = _REFERENCE.search(page.note)
    if (page.priority != "P1" or not match or page.note.count("03 Source pages") != 1
            or int(match[2]) < 1 or match[2] != f"{int(match[2]):03d}"):
        raise ValueError(f"Invalid image reference at PDF page {page.number}.")
    return match[1], int(match[3])


def select_images(book: Catalogue, pages: set[int]) -> ImageSelection:
    """Preview references only. The ZIP is checked when exporting the PDF."""
    if any(type(n) is not int or not 1 <= n <= book.total for n in pages):
        raise ValueError("Choose physical PDF pages within this transcript.")
    available = {n for n in pages if _reference(book.pages[n-1])}
    return ImageSelection(available, set(pages) - available)


def _validate_log(book, archive, selected, text_hashes):
    name = "06 Review log.jsonl"
    data = read_member(archive, name, 32 * _MIB)
    if text_hashes is not None and (not isinstance(text_hashes, dict)
                                    or text_hashes.get(name) != sha256(data).hexdigest()):
        raise ValueError("Review log checksum mismatch.")
    rows = data.splitlines()
    if len(rows) != book.total:
        raise ValueError("Review log length differs from the transcript.")
    counts = Counter()
    parts = defaultdict(list)
    current = ""
    for page, row in zip(book.pages, rows):
        ref = _reference(page)
        item = json.loads(row)
        expected = (f"{ref[0]} p.{ref[1]}",) if ref else ("", None)
        if (not isinstance(item, dict) or type(item.get("pdf_page")) is not int
                or item["pdf_page"] != page.number or item.get("label") != page.label
                or item.get("priority") != page.priority or "image" not in item
                or item["image"] not in expected):
            raise ValueError(f"Review log differs at PDF page {page.number}.")
        if ref:
            name, pos = ref
            if name != current:
                if name != f"03 Source pages {len(counts)+1:03d}.pdf":
                    raise ValueError("Source parts are missing or out of order.")
                current = name
            counts[name] += 1
            if pos != counts[name]:
                raise ValueError("Source images are duplicated, missing or out of order.")
            if page.number in selected:
                parts[name].append((pos, page))
    return parts, counts


def _append_image(out, source, page, name, pos, remaining):
    part = name.removesuffix(".pdf").split()[-1]
    caption = f"Folio    /    PDF {page.number}    /    Label {page.label}    /    Part {part}    /    p.{pos}"
    # Some original CJK footers run past the page edge. Check all their text.
    text = source.get_text(clip=fitz.INFINITE_RECT())
    images = source.get_images()
    if (" ".join(text.split()) != " ".join(caption.split()) or len(images) != 1
            or images[0][1] or images[0][8] != "DCTDecode" or source.rotation):
        raise ValueError(f"Image or footer mismatch at PDF page {page.number}.")

    # Reuse only the original JPEG bytes and the checked caption. Do not import
    # PDF actions, links, annotations or any other objects from the saved part.
    data = source.parent.xref_stream_raw(images[0][0])
    if not data or not data.endswith(b"\xff\xd9"):
        raise ValueError(f"Missing or truncated image at PDF page {page.number}.")
    if len(data) > remaining:
        raise ValueError("Image selection over 128 MiB. Choose fewer pages.")
    with Image.open(BytesIO(data), formats=["JPEG"]) as image:
        if image.size != images[0][2:4] or max(image.size) > 3201:
            raise ValueError(f"Unexpected image size at PDF page {page.number}.")
        image.verify()
    width, height = source.rect.width, source.rect.height
    if not 420 <= width <= 1200 or not 26 < height <= 14400:
        raise ValueError(f"Invalid image page dimensions at PDF page {page.number}.")
    dest = out.new_page(width=width, height=height)
    dest.insert_image(fitz.Rect(0, 0, width, height-26), stream=data)
    font = "helv" if caption.isascii() else "china-t"
    size = min(9, (width-24) / fitz.get_text_length(caption, fontname=font, fontsize=1))
    dest.insert_text((12, height-9), caption, fontsize=size, fontname=font)
    return len(data)


def extract_images(book: Catalogue, pages: set[int], archive: ZipFile) -> bytes:
    """Return only referenced images in physical order. Report omissions via select_images."""
    selected = select_images(book, pages).available
    if not selected:
        raise ValueError("No saved P1 images for these pages. Consult the original PDF.")
    manifest = json.loads(read_member(archive, "05 Source.json", 8 * _MIB))
    if (not isinstance(manifest, dict) or manifest.get("sha256") != book.sha256
            or manifest.get("page_count") != book.total
            or manifest.get("labels") != [p.label for p in book.pages]):
        raise ValueError("Source manifest differs from the transcript.")
    require_checksums(manifest)
    parts, counts = _validate_log(book, archive, selected, manifest.get("text_sha256"))
    hashes = manifest.get("image_sha256")
    if "image_sha256" in manifest and (not isinstance(hashes, dict) or hashes.keys() != counts.keys()):
        raise ValueError("Invalid source image hash list.")
    remaining = _OUTPUT_LIMIT
    labels = []
    with fitz.open() as out:
        for name, items in parts.items():
            data = read_member(archive, name, _PART_LIMIT)
            if hashes is not None and sha256(data).hexdigest() != hashes[name]:
                raise ValueError(f"Image checksum mismatch for {name}")
            try:
                with fitz.open(stream=data, filetype="pdf") as doc:
                    if not doc.is_pdf or doc.needs_pass or doc.is_repaired or len(doc) != counts[name]:
                        raise ValueError(f"Invalid image part: {name}")
                    for pos, page in items:
                        labels.append({"startpage": len(out), "prefix": page.label, "style": ""})
                        remaining -= _append_image(out, doc[pos-1], page, name, pos, remaining)
            except (RuntimeError, OSError, Image.DecompressionBombError) as exc:
                raise ValueError(f"Cannot read saved images in {name}") from exc
        out.set_page_labels(labels)
        result = out.tobytes(deflate=True)
    if len(result) > _OUTPUT_LIMIT:
        raise ValueError("Image selection over 128 MiB. Choose fewer pages.")
    return result
