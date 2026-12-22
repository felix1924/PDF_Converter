"""Synthetic amount tables, deliberate OCR disagreements and retry checks."""
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import numpy as np
import pymupdf as fitz

from backend.checkpoint import compute_pdf_binding
from backend.coverage import alternative, assess, needs_reading, supplement
from backend.exporters import export_markdown, export_searchable_pdf
from backend.handover import create_handover
from backend.recovery import money, _compare, _columns, recover_amounts
from backend.schema import PageResult, TextLine


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=500, height=750)
        self.body = "| Item | Amount |\n|---|---|\n| Fee | |\n| Credit | |\n| Total | |"
        self.result = PageResult("a", 1, "1", None, 500, 750, 0, "scan", False,
                                 "paddleocr_vl", "test", {}, 500, 750, self.body, self.body)
        self.ref = PageResult.from_dict(self.result.to_dict())
        self.ref.plain_text = "Full-page alternative: amount not verified"

    def test_explicit_signed_amounts_only(self):
        for text, value in [("0.00", "0"), ("(1,234.56)", "-1234.56"), ("−17.05", "-17.05"),
                            ("（１２.５０）", "-12.50"), ("HK$ 120.00", "120")]:
            self.assertEqual(money(text), Decimal(value))
        for text in ("", "1,23,45", "2,222,12", "3.00)", "12", "1O.00", "5.0", "1.00 / 2.00"):
            self.assertIsNone(money(text))

    def test_math_preserves_conflicts_and_does_not_infer_missing_amounts(self):
        labels = [(90, y, label) for y, label in enumerate(
            ["Item", "Fee", "Subtotal", "Deduction", "Final Payment"], 1)]
        labels = [(x, y*100, s) for x, y, s in labels]
        def report(first="(5,00)", second="(5.00)", third="(5.00)", total="25.00"):
            def column(d):
                return [(350, y*100, s) for y, s in enumerate(
                    ["20.00", "10.00", "30.00", d, total], 1) if s]
            return _compare(labels + column(first), [column(second), column(third)],
                            (250, 60, 450, 580), (750, 500))
        self.assertIn("(5,00) | (5.00) | (5.00)", report())
        self.assertIn("Final Payment：候選加總 25.00", report())
        self.assertIn("相差 -1.00", report(total="26.00"))
        for ambiguous in (report(first="5.00"), report(first="(6,00)"),
                          report(second=""), report(third="(6.00)")):
            self.assertNotIn("Final Payment：候選加總", ambiguous)
            self.assertIn("異文或缺讀", ambiguous)

    def test_layout_interior_amount_column_bounded_model_calls(self):
        gray = np.full((1000, 800), 255, dtype=np.uint8)
        gray[100:900, [30, 250, 470, 610, 760]] = 0
        self.assertIn((250, 100, 470, 899), _columns(gray, [(350, 135, "Amount")]))
        self.assertEqual(_columns(np.full_like(gray, 255), []), [])
        self.ref.lines = [TextLine("Amount", [180, 90, 220, 110])]
        fast = Mock()
        fast._cjk_ocr.predict.return_value = [Mock(json={"res": {
            "rec_texts": ["42.55", "99.00"], "rec_scores": [.96, .2],
            "rec_boxes": [[90, 280, 199, 340], [90, 440, 199, 500]]}})]
        with patch("backend.visual.render_gray", return_value=gray):
            report = recover_amounts(self.page, self.ref, fast)
        self.assertIn("42.55", report)
        self.assertNotIn("99.00", report)
        self.assertLessEqual(fast._cjk_ocr.predict.call_count, 4)
        self.assertEqual(fast._clear_vram.call_count, fast._cjk_ocr.predict.call_count)

    @patch("backend.coverage.recover_amounts")
    def test_old_checked_page_gets_column_retry_without_losing_text(self, recover):
        r = self.result
        r.settings["coverage"] = {"tables_checked": True, "checked": True, "alternative": "Previous reading"}
        r.warnings = ["疑似漏段：金額欄連續空白"]
        assess(self.page, r)
        self.assertTrue(needs_reading(r))
        fast = Mock()
        fast.process_page.return_value = self.ref
        recover.side_effect = [RuntimeError("engine offline"), "Column reading"]
        supplement(self.page, None, r, fast)
        self.assertIn("補讀失敗", str(r.warnings))
        self.assertTrue(needs_reading(r))
        supplement(self.page, None, r, fast)
        self.assertFalse(needs_reading(r))
        self.assertNotIn("補讀失敗", str(r.warnings))
        self.assertIn("Previous reading", alternative(r))
        self.assertIn("Column reading", alternative(r))
        self.assertEqual(r.markdown, self.body)
        self.assertEqual(r.plain_text, self.body)
        supplement(self.page, None, r, fast)
        self.assertEqual(recover.call_count, 2)

    @patch("backend.coverage.recover_amounts", return_value="Column candidate 92.15")
    def test_primary_deferred_then_kept_out_of_transcript_and_search_layer(self, recover):
        r = self.result
        assess(self.page, r)
        fast = Mock()
        supplement(self.page, None, r, fast, reference=self.ref, defer_column=True)
        recover.assert_not_called()
        self.assertTrue(needs_reading(r))
        fast.process_page.return_value = self.ref
        supplement(self.page, None, r, fast)
        self.assertFalse(needs_reading(r))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            self.doc.save(path/"sample.pdf")
            pdf = path/"sample.pdf"
            md = export_markdown(pdf, compute_pdf_binding(pdf), [r], path/"out.md").read_text("utf8")
            self.assertIn("Column candidate 92.15", md)
            create_handover(pdf, md, path/"report.zip")
            with ZipFile(path/"report.zip") as archive:
                self.assertNotIn(b"92.15", archive.read("02 Transcript.md"))
                self.assertIn(b"92.15", archive.read("04 Verification index.md"))
            with fitz.open(export_searchable_pdf(pdf, [r], path/"search.pdf")) as search:
                self.assertNotIn("92.15", search[0].get_text())
