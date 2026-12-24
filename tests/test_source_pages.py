"""Synthetic on-demand image exports. No OCR, network or case files required."""
from functools import partial
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf as fitz

from backend.checkpoint import compute_pdf_binding
from backend.documents import Catalogue
from backend.exporters import export_markdown
from backend.handover import _images, create_handover
from backend.schema import PageResult
from backend.source_pages import extract_images, read_member, select_images


FIRST = "03 Source pages 001.pdf"
LAST = "03 Source pages 003.pdf"
MANIFEST = "05 Source.json"
LOG = "06 Review log.jsonl"


def _fixture(folder):
    source, draft, output = folder / "source.pdf", folder / "draft.md", folder / "review.zip"
    labels = ["A-1", "A-2", "工程合約三", "B-1", "B-2", "C-1"]
    with fitz.open() as doc:
        for n in range(1, 7):
            page = doc.new_page(width=420, height=190)
            page.insert_text((32, 74), f"Example page {n}", fontsize=20)
        doc.set_page_labels([{"startpage": i, "prefix": s, "style": ""} for i, s in enumerate(labels)])
        doc.save(source)
    binding = compute_pdf_binding(source)
    results = []
    for n, label in enumerate(labels, 1):
        settings = {} if n == 2 else {"coverage": {"alternative": "Check this page"}}
        results.append(PageResult(binding["document_id"], n, label, None, 420, 190, 0,
                                  "native_digital", False, "native_pymupdf", "test", settings,
                                  420, 190, "Example", "Example"))
    export_markdown(source, binding, results, draft)
    with patch("backend.handover._images", partial(_images, max_pages=2)):
        create_handover(source, draft.read_text("utf8"), output)
    return output.read_bytes()


def _archive(files):
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(name, value)
    return ZipFile(data)


def _jpeg(page):
    return page.parent.xref_stream_raw(page.get_images()[0][0])


class SourcePagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as folder:
            cls.bundle = _fixture(Path(folder))
        with ZipFile(BytesIO(cls.bundle)) as archive:
            cls.files = {name: archive.read(name) for name in archive.namelist()}
        cls.book = Catalogue(cls.files["02 Transcript.md"].decode())

    def test_preview_and_no_image_selection(self):
        with patch("pymupdf.open", side_effect=AssertionError("Preview opened PDF")):
            info = select_images(self.book, {3, 1, 2, 4})
            self.assertEqual(info.summary(), {"count": 3, "pages": "1, 3–4", "missing_count": 1, "missing": "2"})
            for invalid in (0, 7, True, "3"):
                with self.assertRaises(ValueError):
                    select_images(self.book, {invalid})
            with ZipFile(BytesIO(self.bundle)) as archive, self.assertRaisesRegex(ValueError, "No saved"):
                extract_images(self.book, {2}, archive)

    def test_reuses_only_requested_images_in_order_with_intact_footers(self):
        with ZipFile(BytesIO(self.bundle)) as archive, patch.object(archive, "open", wraps=archive.open) as read:
            with patch.object(fitz.Page, "get_pixmap", side_effect=AssertionError("Unexpected render")):
                data = extract_images(self.book, {6, 2, 3}, archive)
            self.assertEqual([c.args[0].filename for c in read.call_args_list], [MANIFEST, LOG, FIRST, LAST])
        with fitz.open(stream=data, filetype="pdf") as out:
            self.assertEqual([p.get_label() for p in out], ["工程合約三", "C-1"])
            for i, (name, n, pos) in enumerate([(FIRST, 3, 2), (LAST, 6, 1)]):
                with fitz.open(stream=self.files[name], filetype="pdf") as part:
                    self.assertEqual(_jpeg(out[i]), _jpeg(part[pos-1]))
                    self.assertEqual(out[i].get_text(), part[pos-1].get_text(clip=fitz.INFINITE_RECT()))
                self.assertIn(f"PDF {n} ", out[i].get_text())
                self.assertEqual(len(out[i].get_images()), 1)
                self.assertFalse(out[i].get_links())
                self.assertFalse(list(out[i].annots()))
                self.assertNotIn("Example page", out[i].get_text())

    def test_mixed_sources_and_damaged_files_are_rejected(self):
        manifest = json.loads(self.files[MANIFEST])
        self.assertIn(FIRST, manifest["image_sha256"])
        rows = [json.loads(row) for row in self.files[LOG].splitlines()]
        rows[0]["image"] = FIRST + " p.2"
        for edits in ({MANIFEST: json.dumps(dict(manifest, sha256="f"*64))},
                      {MANIFEST: json.dumps(dict(manifest, image_sha256={}))},
                      {FIRST: self.files[FIRST] + b"!"}, {FIRST: b"not a PDF"},
                      {LOG: "\n".join(map(json.dumps, rows))}, {LOG: b""}):
            with _archive({**self.files, **edits}) as archive, self.assertRaises(ValueError):
                extract_images(self.book, {1}, archive)

    def test_legacy_footers_and_annotations(self):
        manifest = json.loads(self.files[MANIFEST])
        del manifest["image_sha256"]
        with _archive({**self.files, MANIFEST: json.dumps(manifest)}) as archive:
            with self.assertRaisesRegex(ValueError, "checksums"):
                extract_images(self.book, {1}, archive)
        del manifest["text_sha256"]
        manifest["folio_version"] = "0.15.0"
        old = {**self.files, MANIFEST: json.dumps(manifest)}
        rows = [json.loads(row) for row in old[LOG].splitlines()]
        rows[1]["image"] = None
        old[LOG] = "\n".join(map(json.dumps, rows))
        with fitz.open(stream=old[FIRST], filetype="pdf") as part:
            part[0].add_text_annot((50, 70), "Unrelated data")
            part[0].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(0, 0, 40, 40),
                                 "uri": "https://example.org/"})
            old[FIRST] = part.tobytes()
            part.select([1, 0])
            swapped = part.tobytes()
        with _archive(old) as archive:
            data = extract_images(self.book, {1}, archive)
        with fitz.open(stream=data, filetype="pdf") as doc:
            self.assertFalse(doc[0].get_links())
            self.assertFalse(list(doc[0].annots()))
        with _archive({**old, FIRST: swapped}) as archive, self.assertRaisesRegex(ValueError, "footer"):
            extract_images(self.book, {1}, archive)
        rows[0]["image"] = FIRST + " p.2"
        old[LOG] = "\n".join(map(json.dumps, rows))
        with _archive(old) as archive, self.assertRaisesRegex(ValueError, "Review log differs"):
            extract_images(self.book, {1}, archive)

    def test_unsafe_duplicate_or_oversized_members(self):
        for name in ("../source", "C:/archive", "a\\b", "LOG"):
            with _archive({"log": b"1", name: b"2"}) as archive, self.assertRaises(ValueError):
                read_member(archive, "log", 8)
        with _archive({"example": b"0"*2000}) as archive:
            with self.assertRaises(ValueError):
                read_member(archive, "example", 100)
            with self.assertRaises(ValueError):
                read_member(archive, "missing", 100)
        with patch("backend.source_pages._OUTPUT_LIMIT", 128), _archive(self.files) as archive:
            with self.assertRaisesRegex(ValueError, "fewer pages"):
                extract_images(self.book, {1}, archive)
