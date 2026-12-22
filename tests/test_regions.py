"""Exercise local recovery with synthetic pages. No private documents or model downloads."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import cv2
import numpy as np
import pymupdf as fitz

from backend.checkpoint import compute_pdf_binding
from backend.coverage import alternative, assess, needs_reading, supplement
from backend.exporters import export_markdown, export_searchable_pdf
from backend.handover import create_handover
from backend.regions import _bands, _lines, _plan, plan_regions, recover_regions, row_conflicts, REPORT
from backend.schema import PageResult
from backend.visual import Reading


def reading(text, x, y, score=.99):
    return Reading(text, score, [x, y-5, x+45, y+5], "test")


class RegionTests(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=600, height=800)
        self.rows = [[name, str(200+i), f"{i+1}0.00"]
                     for i, name in enumerate(("Steel", "Cable", "Box", "Plastic", "Window", "Frame"))]
        self.full = "\n".join("|" + "|".join(row) + "|" for row in self.rows)
        self.body = self.full.replace("|Cable|201|20.00|\n", "")
        self.result = PageResult("test", 1, "1", None, 600, 800, 0, "scan_no_text", False,
                                 "paddleocr_vl", "test", {}, 600, 800, self.body, self.body)

    def table(self, grid=False):
        for i, row in enumerate(self.rows):
            for x, text in zip((70, 270, 410), row):
                self.page.insert_text((x, 145+36*i), text, fontsize=14)
        if grid:
            for i in range(7):
                self.page.draw_line((50, 120+36*i), (530, 120+36*i))
            for x in (50, 250, 395, 530):
                self.page.draw_line((x, 120), (x, 336))

    def test_one_missing_row(self):
        self.table(grid=True)
        self.assertIn("grid", plan_regions(self.page, self.body, []))
        self.assertFalse(plan_regions(self.page, self.full, []))

    def test_borderless_no_table_markup(self):
        self.table()
        self.assertIn("aligned", plan_regions(self.page, "Plain heading only", []))
        self.assertIn("aligned", plan_regions(self.page, self.body, []))
        self.assertFalse(plan_regions(self.page, self.full, []))

    def test_prose_empty_rules_and_blank_page(self):
        self.assertFalse(plan_regions(self.page, "", []))
        for i in range(10):
            self.page.insert_text((55, 100+i*20), "A normal sentence of plain text.")
            self.page.draw_line((50, 350+i*20), (520, 350+i*20))
        self.assertFalse(plan_regions(self.page, "Plain text", []))

    def test_local_softness_and_upper_bound(self):
        gray = np.full((1450, 1000), 255, np.uint8)
        for i in range(8):
            cv2.putText(gray, f"Delivery reference {125+i}", (100, 220+i*115),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, 0, 2, cv2.LINE_AA)
        def plan():
            return _plan((1000, 1450, *_bands(gray)), 0, False, False)
        self.assertFalse(plan())
        for i in (1, 3, 5):
            y = 220+i*115
            gray[y-45:y+20] = cv2.GaussianBlur(gray[y-45:y+20], (0, 0), 1.9)
        areas = plan()["blur"]
        self.assertEqual(len(areas), 2)
        for a, b in areas:
            self.assertTrue(any(a < (210+i*115)/1450 < b for i in (1, 3, 5)))

    def test_compare_by_cell_and_multiplicity(self):
        readings = [reading(s, x, y) for y in (30, 60) for x,s in [(200, "20.00"), (10, "Cable")]]
        readings.append(reading("noise", 10, 90, .73))
        lines = _lines(readings, 400, 500, "| Cable | 20.00 |", table=True)
        self.assertEqual(lines, ["12.0%  [2.5%] Cable | [50.0%] 20.00"])
        for text in ("| Cable | (20.00) |", "| Cable | 2 | 0.00 |"):
            self.assertEqual(len(_lines(readings, 400, 500, text, table=True)), 2)

    def test_same_factors_and_different_final_amount_require_unique_match(self):
        body = "| Fee | 100.00 | 12.00 | 1,200.00 |"
        report = REPORT + "\n42.5%  [10.5%] Fee | [42.8%] 100.00 | [68.1%] 12.00 | [92.4%] 1,700.00"
        conflicts = row_conflicts(body, report)
        self.assertEqual(len(conflicts), 1)
        self.assertIn("草稿末欄 1,200.00，補讀末欄 1,700.00", conflicts[0])
        self.assertFalse(row_conflicts(body, report.replace("1,700.00", "1200.00")))
        self.assertFalse(row_conflicts(body, report.replace("12.00", "(12.00)")))
        self.assertFalse(row_conflicts(body, report.replace("1,700.00", "1,700,00")))
        self.assertFalse(row_conflicts(body + "\n" + body, report))
        self.assertFalse(row_conflicts(body, report.replace(REPORT, "")))

    @patch("backend.visual.render_gray", return_value=np.full((1000, 800), 255, np.uint8))
    @patch("backend.visual._read")
    def test_overlap_conflicting_blur_and_no_substitution(self, read, render):
        read.side_effect = [[reading("Cable", 40, 300)], [reading("Cable", 40, 300)], [],
                            [reading("Net 12.30", 20, 15)], [reading("Net 12.80", 20, 15)]]
        out = recover_regions(self.page, self.body, {"grid": [0, .9], "blur": [[.4, .5]]}, Mock())
        self.assertEqual(out.count("Cable"), 1)
        self.assertIn("41.5%  Net 12.30", out)
        self.assertIn("41.5%  Net 12.80", out)
        self.assertEqual(read.call_count, 5)

    @patch("backend.coverage.recover_regions")
    def test_resume_preserves_previous_readings_and_retries_only_failed_pass(self, recover):
        self.table()
        r = self.result
        r.settings["coverage"] = {"checked": True, "tables_checked": True, "alternative": "Prior",
                                  "column_report": "Earlier amount", "column_checked": True}
        recover.side_effect = [RuntimeError("worker failed"), REPORT + "\nCable"]
        assess(self.page, r)
        self.assertTrue(needs_reading(r))
        engine = Mock()
        supplement(self.page, None, r, engine, defer_column=True)
        recover.assert_not_called()
        supplement(self.page, None, r, engine)
        self.assertTrue(needs_reading(r))
        self.assertIn("局部補讀失敗", str(r.warnings))
        supplement(self.page, None, r, engine)
        self.assertFalse(needs_reading(r))
        self.assertNotIn("局部補讀失敗", str(r.warnings))
        for s in ("Cable", "Prior", "Earlier amount"):
            self.assertIn(s, alternative(r))
        self.assertEqual(r.markdown, self.body)
        self.assertEqual(r.plain_text, self.body)
        engine.process_page.assert_not_called()

    @patch("backend.coverage.recover_regions", return_value="")
    def test_no_candidates_keep_warning_without_retry_loop(self, recover):
        self.table()
        assess(self.page, self.result)
        supplement(self.page, None, self.result, Mock())
        self.assertFalse(needs_reading(self.result))
        self.assertFalse(alternative(self.result))
        self.assertIn("局部補讀未取得", str(self.result.warnings))

    @patch("backend.worker.SupervisedGPUWorker")
    def test_draft_opt_in_and_no_recovery_text_in_primary_outputs(self, worker):
        self.table()
        r = self.result
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            pdf = path/"sample.pdf"
            self.doc.save(pdf)
            binding = compute_pdf_binding(pdf)

            def export():
                return export_markdown(pdf, binding, [r], path/"draft.md").read_text("utf8")

            before = export()
            create_handover(pdf, before, path/"normal.zip")
            create_handover(pdf, before, path/"amount.zip", column_device="cpu")
            worker.assert_not_called()
            worker.return_value.run_page.side_effect = TimeoutError()
            create_handover(pdf, before, path/"retry.zip", recovery_device="cpu")
            with ZipFile(path/"retry.zip") as z:
                md = z.read("02 Transcript.md").decode()
                self.assertIn("局部補讀失敗", md)
                self.assertIn("03 Source pages 001.pdf", md)
                self.assertIn(self.body, md)
            self.assertEqual((path/"draft.md").read_text("utf8"), before)
            worker.reset_mock()
            assess(self.page, r)
            with patch("backend.coverage.recover_regions", return_value=REPORT + "\nCable 20.00"):
                supplement(self.page, None, r, Mock())
            after = export()
            self.assertIn("Cable 20.00", after)
            create_handover(pdf, after, path/"ready.zip", recovery_device="cpu")
            worker.assert_not_called()
            with ZipFile(path/"ready.zip") as z:
                self.assertIn(b"Cable 20.00", z.read("04 Verification index.md"))
                self.assertNotIn(b"Cable 20.00", z.read("02 Transcript.md"))
            with fitz.open(export_searchable_pdf(pdf, [r], path/"search.pdf")) as doc:
                self.assertNotIn("Cable 20.00", doc[0].get_text())
