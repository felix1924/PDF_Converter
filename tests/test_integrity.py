"""Fictional fixtures for export, OCR recovery and draft integrity."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pymupdf as fitz

from backend.checkpoint import CheckpointStore, compute_pdf_binding
from backend.classifier import inspect_page
from backend.engines import PaddleVLEngine
from backend.exporters import export_searchable_pdf
from backend.hardware import build_hardware_profile
from backend.outputs import new_output
from backend.qc import cross_check_numbers, review_warnings
from backend.runner import run_conversion_job, rebuild_exports_from_checkpoints
from backend.schema import PageResult, TextLine
from backend.splitter import extract_pdf_pages, split_pdf_by_bookmarks


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / "source.pdf"
        with fitz.open() as doc:
            for n in range(3):
                p = doc.new_page()
                p.insert_text((45, 80), f"Digital filing stamp for synthetic page {n+1}")
            doc.set_page_labels([dict(startpage=0, prefix="A-", style="D", firstpagenum=7)])
            doc.set_toc([[1, "First part", 1], [1, "Next part", 3]])
            doc.save(self.source)
        self.binding = compute_pdf_binding(self.source)

    def result(self, text=""):
        return PageResult(self.binding["document_id"], 1, "A-7", None, 595, 842, 0,
                          "scan_with_hidden_ocr", False, "paddleocr_vl", "test", {},
                          595, 842, text, text)

    def test_legacy_screenshot_and_coverage(self):
        old = self.result()
        old.plain_text = "(32) WhatsApp\nhttps://web.whatsapp.com"
        store = CheckpointStore(self.folder / "job", self.binding, "vlm", {})
        self.assertFalse(store.is_compatible(old, "vlm"))
        self.assertIn("未能辨認正文", " ".join(review_warnings(old)))
        fast = Mock()
        recovered = self.result("Test chat message")
        recovered.engine = "paddle_fast_routed"
        recovered.lines = [TextLine(recovered.markdown, [22, 440, 280, 480])]
        fast.process_page.return_value = recovered
        engine = PaddleVLEngine()
        with fitz.open(self.source) as doc, patch.object(engine, "_run_vlm_pass", return_value=old):
            result = engine.process_page(doc[0], inspect_page(doc[0]), old.document_id, fast_verifier=fast)
        self.assertTrue(store.is_compatible(result, "vlm"))
        self.assertIn("Test chat message", result.markdown)
        store.save_page(result)
        self.assertEqual(store.summarize_flagged()["counts"]["screenshots"], 1)

    def test_compare_both_directions_and_repetitions(self):
        original = "Plaintiff: Kim\nHK$40 HK$40 5% 3rd May 2025 within 14 days shall not pay"
        other = "Plaintiff: Lam\nHK$40 8% 3rd June 2025 within 7 days shall pay"
        for a, b in [(original, other), (other, original)]:
            notes = " ".join(cross_check_numbers(a, b))
            for label in ("金額", "百分比", "否定詞", "期限", "日期", "當事人名稱"):
                self.assertIn(label, notes)
        self.assertTrue(cross_check_numbers("被告：甲公司\n不得於七天內支付 (HK$500)", "被告：乙公司\n於七天內支付 HK$500"))
        self.assertEqual(cross_check_numbers("10 $ ^{th} $ March 2020", "10th March 2020"), [])
        self.assertEqual(cross_check_numbers("F1.12 No. 12", ""), [])

    def test_visible_stamp_survives_hidden_layer_and_pending_redaction(self):
        for redact in (True, False):
            source = self.folder / f"mixed{redact}.pdf"
            with fitz.open(self.source) as doc:
                p = doc[0]
                p.insert_text((45, 140), "stale hidden text", render_mode=3)
                if redact:
                    p.add_redact_annot(fitz.Rect(10, 50, 60, 95))
                doc.save(source)
            r = self.result("new searchable words")
            r.lines = [TextLine(r.markdown, [50, 180, 220, 205])]
            exported = export_searchable_pdf(source, [r], self.folder / "checked.pdf")
            with fitz.open(source) as original, fitz.open(exported) as checked:
                self.assertEqual(original[0].get_pixmap().digest, checked[0].get_pixmap().digest)
                self.assertIn("Digital filing stamp", checked[0].get_text())
                self.assertTrue(checked[0].search_for("searchable"))
                self.assertEqual(checked[0].get_label(), "A-7")

    def test_split_and_extract_preserve_labels_and_earlier_outputs(self):
        dest = self.folder / "extract.pdf"
        first = extract_pdf_pages(self.source, "1,3", dest)
        second = extract_pdf_pages(self.source, "2", dest)
        self.assertNotEqual(first["output_pdf"], second["output_pdf"])
        with fitz.open(dest) as doc:
            self.assertEqual([p.get_label() for p in doc], ["A-7", "A-9"])
        split = split_pdf_by_bookmarks(self.source, self.folder)
        repeat = split_pdf_by_bookmarks(self.source, self.folder)
        self.assertNotEqual(split["index_md"], repeat["index_md"])
        with fitz.open(split["files"][1]["path"]) as doc:
            self.assertEqual(doc[0].get_label(), "A-9")

    def test_publish_race_keeps_existing_file(self):
        dest = self.folder / "report.md"
        with self.assertRaises(FileExistsError):
            with new_output(dest) as temp:
                temp.write_text("OCR")
                dest.write_text("user edits")
        self.assertEqual(dest.read_text(), "user edits")

    @patch("backend.runner.detect_hardware_profile", return_value=build_hardware_profile(False, False))
    def test_pause_forced_rerun_and_rebuild(self, _hardware):
        def run(**kwargs):
            return run_conversion_job(self.source, self.folder, **kwargs)
        first = run()
        self.assertFalse(first["handover_error"])
        self.assertTrue(Path(first["output_handover"]).is_file())
        self.assertTrue(Path(first["output_transcript"]).is_file())
        self.assertEqual(sum(first["handover_counts"]), 3)
        full = rebuild_exports_from_checkpoints(self.source, self.folder)
        self.assertTrue(Path(full["output_handover"]).is_file())
        self.assertNotEqual(first["output_handover"], full["output_handover"])
        draft = Path(first["output_md"])
        draft.write_text("edits")
        cancel = threading.Event()
        paused = run(force=True, cancel_event=cancel, progress_cb=lambda ev: cancel.set() if ev["phase"] == "page_done" else None)
        self.assertIn("INCOMPLETE p1", paused["output_md"])
        self.assertEqual(paused["exported_pages"], [1])
        self.assertFalse(paused.get("output_handover"))
        self.assertIn("(v3)", run()["output_pdf"])
        self.assertEqual(draft.read_text(), "edits")
        a, b = run(pages_spec="1"), run(pages_spec="2")
        self.assertFalse(b.get("output_handover"))
        self.assertNotEqual(a["output_md"], b["output_md"])
        self.assertIn(Path(b["output_md"]).name, Path(b["output_brief"]).read_text(encoding="utf8"))
        rebuilt = rebuild_exports_from_checkpoints(self.source, self.folder, export_md=False)
        self.assertEqual(rebuilt["completed_pages"], 1)
        summary = json.loads((Path(b["checkpoint_dir"]) / "summary.json").read_text(encoding="utf8"))
        self.assertEqual(summary["output_pdf"], rebuilt["output_pdf"])
        self.assertEqual(summary["output_md"], b["output_md"])
