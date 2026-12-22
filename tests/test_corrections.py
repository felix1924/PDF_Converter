"""Limited correction fixtures. No model, network or case documents required."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf as fitz

from backend.assessment import assess_readings
from backend.checkpoint import CheckpointStore, compute_pdf_binding
from backend.corrections import corrected_body
from backend.exporters import export_markdown
from backend.handover import automatic_handover, create_handover
from backend.regions import REPORT
from backend.runner import rebuild_exports_from_checkpoints
from backend.schema import PageResult, TextLine


BODY = """An earlier 41.00 stays unchanged.

| ID | Detail | Unit | Qty | Rate | Amount |
|---|---|---|---|---|---|
| PS-1 | 100mm | m | 4.00 | 5.00 | 20.00 |
| PS-2 | 0200mm | m | 6.00 | 7.00 |   41.00   |
| PS-3 | 300mm | m | 2.00 | 3.00 | 6.00 |"""
PROBE = "末欄局部重讀 22.0% [80.0%] 灰階 42.00 | 黑白 42.00"
READING = REPORT + """

疑似漏行｜測試
21.0%  [10.0%] PS-1 | [20.0%] 100mm | [35.0%] m | [51.0%] 4.00 | [65.0%] 5.00 | [80.0%] 20.00
22.0%  [10.0%] PS-2 | [20.0%] 200mm | [35.0%] m | [51.0%] 6.00 | [65.0%] 7.00 | [80.0%] 42.00
23.0%  [10.0%] PS-3 | [20.0%] 300mm | [35.0%] m | [51.0%] 2.00 | [65.0%] 3.00 | [80.0%] 6.00

""" + PROBE
EXPECTED = BODY.replace("   41.00   |", "   42.00   |")


def changes(body=BODY, report=READING):
    return [f.change for f in assess_readings(body, report) if f.change]


class CorrectionRules(unittest.TestCase):
    def test_patch_exact_cell_once_and_reject_stale_patch(self):
        edits = changes()
        self.assertEqual(len(edits), 1)
        self.assertEqual(corrected_body(BODY, edits), EXPECTED)
        self.assertFalse(changes(EXPECTED))
        with self.assertRaises(ValueError):
            corrected_body(EXPECTED, edits)

    def test_insufficient_or_contradictory_evidence(self):
        for report in (READING.replace(PROBE, ""), READING + "\n" + PROBE,
                       READING.replace("黑白 42.00", "黑白 41.00"), READING.replace("灰階 42.00", "灰階 未能判讀"),
                       READING.replace("PS-2", "PS-9"), READING.replace("200mm", "201mm"),
                       READING.replace("200mm", "200mm cancelled"), READING.replace("35.0%] m", "35.0%] kg"),
                       READING.replace("21.0%", "12.0%"), READING.replace("23.0%", "22.0%"),
                       READING.replace("65.0%", "82.0%"), READING.replace("5.00 |", "5.01 |"),
                       READING.replace("42.00", "43.00"), READING.replace("42.00", "(42.00)")):
            with self.subTest(report=report):
                self.assertFalse(changes(report=report))

    def test_reject_ambiguous_rows_signs_formatting_and_multiple_digits(self):
        for body in (BODY+"\n"+BODY, BODY.replace("PS-3", "PS-2"), BODY.replace("20.00", "21.00"),
                     BODY.replace("0200mm", "20mm"), BODY.replace("0200mm", "2000mm"),
                     BODY.replace("0200mm", "2 00mm"), BODY.replace("6.00 | 7.00", "6.00 | 8.00"),
                     *(BODY.replace("41.00", s) for s in ["(41.00)", "-41.00", "31.00", "42.01",
                                                         "$41.00", "41.0", "41.00%", "", "   "])):
            with self.subTest(body=body):
                self.assertFalse(changes(body))


class CorrectionHandover(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.pdf = self.folder/"Example.pdf"
        with fitz.open() as doc:
            doc.new_page()
            doc.new_page()
            doc.save(self.pdf)
        self.binding = compute_pdf_binding(self.pdf)
        self.results = [
            PageResult(self.binding["document_id"], n, str(n), None, 600, 800, 0, "scan_no_text",
                       False, "paddleocr_vl", "test", {"coverage": {"tables_checked": True,
                       "region_report": READING}}, 600, 800, BODY, BODY) for n in (1, 2)]
        self.md = export_markdown(self.pdf, self.binding, self.results, self.folder/"Example - Folio.md")
        self.text = self.md.read_text("utf8")

    def test_reuse_cached_checks_keep_original_and_review_status(self):
        before = self.pdf.read_bytes()
        with patch("backend.handover.assess", side_effect=AssertionError("repeat inspection")), \
                patch("backend.handover._recover_pages", side_effect=AssertionError("unexpected OCR")):
            info = automatic_handover(self.pdf, self.md, self.results)
        self.assertFalse(info["handover_error"], info)
        self.assertEqual(info["automatic_corrections"], 2)
        self.assertEqual(self.pdf.read_bytes(), before)
        self.assertEqual(self.md.read_text("utf8"), self.text)
        self.assertTrue(all(r.markdown == BODY for r in self.results))
        with ZipFile(info["output_handover"]) as archive:
            transcript = archive.read("02 Transcript.md").decode()
            self.assertEqual(transcript, Path(info["output_transcript"]).read_text("utf8"))
            self.assertEqual(transcript.count(EXPECTED), 2)
            self.assertEqual(transcript.count("自動修訂末欄"), 2)
            self.assertNotIn(PROBE, transcript)
            self.assertIn(PROBE, archive.read("04 Verification index.md").decode())
            self.assertIn("草稿 41.00，補讀 42.00", archive.read("07 Recovery assessment.md").decode())
            log = [json.loads(s) for s in archive.read("09 Corrections.jsonl").splitlines()]
            self.assertEqual([e["pdf_page"] for e in log], [1, 2])
            self.assertEqual((log[0]["before"], log[0]["after"], log[0]["item"]), ("41.00", "42.00", "PS-2"))
            self.assertEqual(log[0]["sha256"], self.binding["sha256"])
            for s in archive.read("06 Review log.jsonl").splitlines():
                record = json.loads(s)
                self.assertEqual((record["priority"], record["status"]), ("P1", "pending"))

    def test_edited_or_reviewed_page_is_left_alone_on_repackaging(self):
        for old, new in (("Unreviewed", "Reviewed"), ("An earlier", "Edited"),
                         ("疑似漏行｜測試", "疑似漏行｜更改"), ("41.00   |", "43.00   |")):
            draft = self.text.replace(old, new, 1).replace("\n", "\r\n")
            info = create_handover(self.pdf, draft, self.folder/"edit.zip")
            self.assertEqual(info["automatic_corrections"], 1)
            with ZipFile(info["output_handover"]) as z:
                self.assertEqual(json.loads(z.read("09 Corrections.jsonl"))["pdf_page"], 2)
                self.assertIn(BODY.replace(old, new, 1), z.read("02 Transcript.md").decode())

    def test_legacy_and_unstamped_readings_stay_advisory(self):
        for text in (self.text.replace("folio-recovery-v1", "old"),
                     "<!-- folio-legacy-checkpoint -->\n" + self.text):
            info = create_handover(self.pdf, text, self.folder/"old.zip")
            self.assertEqual(info["automatic_corrections"], 0)
            with ZipFile(info["output_handover"]) as z:
                self.assertNotIn("09 Corrections.jsonl", z.namelist())
                self.assertEqual(z.read("02 Transcript.md").decode().count(BODY), 2)

    def test_rebuild_does_not_rewrite_pdf_search_layer_or_checkpoint(self):
        cache = self.folder/"cached"
        store = CheckpointStore(cache, self.binding, "vlm", {})
        for r in self.results:
            r.lines = [TextLine("41.00", [100, 100, 150, 115])]
            r.settings["field_reference"] = "fast"
            store.save_page(r)
        with patch("backend.worker.SupervisedGPUWorker.run_page", side_effect=AssertionError("extra OCR")), \
                patch("backend.handover.assess", side_effect=AssertionError("repeat check")):
            output = rebuild_exports_from_checkpoints(self.pdf, self.folder, checkpoint_dir=cache)
        self.assertEqual(output["automatic_corrections"], 2)
        self.assertEqual(Path(output["output_transcript"]).read_text("utf8").count(EXPECTED), 2)
        self.assertEqual(Path(output["output_md"]).read_text("utf8").count(BODY), 2)
        with fitz.open(output["output_pdf"]) as doc:
            for n, page in enumerate(doc, 1):
                self.assertEqual(page.get_text().strip(), "41.00")
                self.assertEqual(store.load_page(n).markdown, BODY)
