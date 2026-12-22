"""All handover fixtures are synthetic and local."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf as fitz

from backend.checkpoint import CheckpointStore, compute_pdf_binding
from backend.documents import Catalogue
from backend.verify import check_progress, check_source
from backend.exporters import export_markdown
from backend.handover import automatic_handover, create_handover
from backend.schema import PageResult


class HandoverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.pdf = self.folder / "sample.pdf"
        self.md = self.folder / "sample - Folio.md"
        self.zip = self.folder / "sample - AI Handover.zip"
        with fitz.open() as doc:
            for _ in range(3):
                page = doc.new_page()
                page.insert_text((40, 80), "Source layer text")
            doc.set_page_labels([dict(startpage=0, prefix="A-", style="D", firstpagenum=8)])
            doc.set_toc([[1, "Fictional exhibits", 2]])
            doc.save(self.pdf)
        self.binding = compute_pdf_binding(self.pdf)
        results = []
        for i, body in enumerate(["First entry", "Second entry", "Third entry"], 1):
            results.append(PageResult(self.binding["document_id"], i, f"A-{7+i}", None,
                                      595, 842, 0, "native_digital", False, "native_pymupdf",
                                      "test", {}, 595, 842, body, body))
        results[0].settings["coverage"] = {"alternative": "Other reading\n\nnot evidence"}
        results[1].warnings = ["日期需要交叉核對"]
        export_markdown(self.pdf, self.binding, results, self.md)
        self.text = self.md.read_text(encoding="utf8")

    def test_index_images_and_alternatives(self):
        info = automatic_handover(self.pdf, self.md)
        self.assertEqual(info["handover_counts"], [1, 1, 1], info)
        self.assertEqual(info["handover_volumes"], 1)
        with ZipFile(self.zip) as archive:
            body = archive.read("02 Transcript.md").decode()
            index = archive.read("04 Verification index.md").decode()
            self.assertEqual(archive.read("10 Document index.md").decode(), Catalogue(body).index())
            self.assertEqual(json.loads(archive.read("05 Source.json"))["document_index"]["count"], 2)
            self.assertIn("10 Document index.md", archive.read("01 Start here.md").decode())
            self.assertEqual(Path(info["output_transcript"]).read_bytes(), body.encode())
            self.assertIn("Fictional exhibits", body)
            self.assertIn("## PDF 2 · A-9 · P2", body)
            self.assertNotIn("file://", body)
            self.assertNotIn("Other reading", body)
            self.assertIn("Other reading", index)
            self.assertIn("03 Source pages 001.pdf p.1", body)
            with fitz.open(stream=archive.read("03 Source pages 001.pdf"), filetype="pdf") as doc:
                self.assertEqual(len(doc), 1)
                self.assertTrue(doc[0].get_images())
                self.assertIn("Label A-8", doc[0].get_text())
                self.assertNotIn("Source layer text", doc[0].get_text())
        again = automatic_handover(self.pdf, self.md)
        for key in ["output_handover", "output_transcript"]:
            self.assertNotEqual(info[key], again[key])

    def test_ambiguous_transcript_keeps_full_handover(self):
        with patch("backend.handover.Catalogue", side_effect=ValueError("Ambiguous marker")):
            create_handover(self.pdf, self.text, self.zip)
        with ZipFile(self.zip) as archive:
            self.assertNotIn("10 Document index.md", archive.namelist())
            self.assertIn("First entry", archive.read("02 Transcript.md").decode())
            self.assertIn("未能安全分段", archive.read("01 Start here.md").decode())
            info = json.loads(archive.read("05 Source.json"))
            self.assertEqual(info["document_index"]["error"], "Ambiguous marker")

    def test_source_and_unverified_log(self):
        create_handover(self.pdf, self.text, self.zip)
        with ZipFile(self.zip) as z:
            manifest = json.loads(z.read("05 Source.json"))
            log = z.read("06 Review log.jsonl").decode()
        self.assertFalse(manifest["legacy_origin"])
        self.assertTrue(check_source(self.pdf, manifest)["same_pdf"])
        manifest["labels"][1] = "other"
        self.assertEqual(check_source(self.pdf, manifest)["changed_labels"][0]["pdf_page"], 2)
        self.assertEqual(check_progress(log, log, 3)["p1_without_full_review"], [1])
        rows = [json.loads(line) for line in log.splitlines()]
        def saved():
            return "\n".join(json.dumps(r) for r in rows)
        rows[0]["status"] = "full"
        with self.assertRaises(ValueError):
            check_progress(log, saved(), 3)
        rows[0].update(status="partial", scope="foot", source="part 1", observation="initials")
        self.assertEqual(check_progress(log, saved(), 3)["p1_without_full_review"], [1])
        rows[0].update(status="full", scope="entire page")
        self.assertEqual(check_progress(log, saved(), 3)["p1_without_full_review"], [])
        rows[0]["pdf_page"] = 2
        with self.assertRaises(ValueError):
            check_progress(log, saved(), 3)

    def test_same_id_and_size_do_not_bypass_source_check(self):
        other = self.folder / "second.pdf"
        content = self.pdf.read_bytes()
        self.assertTrue(content.startswith(b"%PDF-"))
        other.write_bytes(content[:5] + (b"1.6" if content[5:8] != b"1.6" else b"1.7") + content[8:])
        changed = compute_pdf_binding(other)
        self.assertEqual(changed["folio_binding"], self.binding["folio_binding"])
        self.assertNotEqual(changed["sha256"], self.binding["sha256"])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            create_handover(other, self.text, self.zip)
        store = self.folder / "cache"
        CheckpointStore(store, self.binding, "vlm", {})
        with self.assertRaises(RuntimeError):
            CheckpointStore(store, changed, "vlm", {})

    def test_legacy_table_gap_gets_image_and_provenance_note(self):
        legacy = self.text.replace(f"<!-- folio-sha256 {self.binding['sha256']} -->", "")
        table = "| Item | Amount |\n|---|---|\n| A | |\n| B | |\n| C | |"
        create_handover(self.pdf, legacy.replace("Third entry", table), self.zip)
        with ZipFile(self.zip) as z:
            self.assertTrue(json.loads(z.read("05 Source.json"))["legacy_origin"])
            body = z.read("02 Transcript.md").decode()
            self.assertIn("金額欄空白", body)
            self.assertIn("## PDF 3 · A-10 · P1", body)
            self.assertIn(table, body)

    def test_reject_mismatched_incomplete_and_damaged_drafts(self):
        for token in (self.binding["folio_binding"], "## PDF page 2", "A-10",
                      '<a id="pdf-2">', "<!-- folio-pages-end -->", "<!-- /folio-reading -->"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                create_handover(self.pdf, self.text.replace(token, ""), self.zip)
        self.assertFalse(self.zip.exists())

    def test_similar_amounts_need_images_without_silent_correction(self):
        edit = "HK$1,230,000.00 and HK$1,280,000.00"
        text = self.text.replace("Third entry", edit).replace("Unreviewed", "Reviewed")
        info = create_handover(self.pdf, text, self.zip)
        body = Path(info["output_transcript"]).read_text(encoding="utf8")
        self.assertIn(edit, body)
        self.assertIn("## PDF 3 · A-10 · P1", body)
        self.assertIn("大額數字相近", body)

    def test_render_failure_preserves_original_export(self):
        with patch("backend.handover._images", side_effect=RuntimeError("render failure")):
            result = automatic_handover(self.pdf, self.md)
        self.assertIn("render failure", result["handover_error"])
        self.assertEqual(self.md.read_text(encoding="utf8"), self.text)
        self.assertFalse(self.zip.exists())
