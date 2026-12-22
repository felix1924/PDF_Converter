import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pymupdf as fitz

from backend.coverage import alternative, assess, export_text, needs_reading, supplement
from backend.checkpoint import CheckpointStore, compute_pdf_binding
from backend.exporters import export_markdown, export_searchable_pdf
from backend.hardware import build_hardware_profile
from backend.runner import run_conversion_job
from backend.schema import PageResult, TextLine
from backend.table_review import review_table


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.pdf = fitz.open()
        self.addCleanup(self.pdf.close)
        self.page = self.pdf.new_page(width=600, height=800)

    def result(self, text):
        return PageResult("test", 1, "1", None, 600, 800, 0, "scan_no_text", False,
                          "paddleocr_vl", "test", {}, 600, 800, text, text)

    def dense(self):
        for y in range(100, 700, 20):
            self.page.draw_rect((60, y, 540, y + 2), color=None, fill=(0, 0, 0))

    def test_empty_amount_column_on_a_text_heavy_page(self):
        body = ("Long document heading " * 45 + "\n| Description | Amount |\n|---|---|\n"
                "| Labour | |\n| Materials | |\n| Final Payment | |\n")
        result = self.result(body)
        result.settings["coverage"] = {"characters": 1000}
        assess(self.page, result)
        self.assertTrue(needs_reading(result))
        self.assertIn("金額欄連續空白", "".join(result.warnings))
        self.assertEqual(body, result.markdown)
        assess(self.page, result)
        self.assertEqual(len(result.warnings), 1)
        self.assertFalse(review_table(self.page, body.replace("| |", "| 0.00 |"))[1])

    def test_html_and_unlabelled_summary(self):
        body = "<table><tr><th>項目</th><th>金額</th><th>備註</th></tr>" + (
            "<tr><td>人工</td><td>&nbsp;</td><td>詳見附件</td></tr>" * 4) + "</table>"
        self.assertTrue(review_table(self.page, body)[1])
        unlabeled = "| 1 | Subtotal | |\n| 2 | Previous Payment | |\n| 3 | Final Payment | |"
        self.assertTrue(review_table(self.page, unlabeled)[1])
        self.assertFalse(review_table(self.page, "| 1 | Plea to charge | |\n" * 5)[1])

    def test_grid_rows_and_marginal_ink(self):
        for y in range(70, 670, 20):
            self.page.draw_line((90, y), (480, y), width=1.5)
        body = "| Street | City |\n" * 8
        notes, gap = review_table(self.page, body)
        self.assertTrue(gap)
        self.assertNotIn("頁邊批註", str(notes))
        self.page.draw_rect((515, 120, 535, 270), color=None, fill=(0, 0, 0))
        self.assertIn("頁邊批註", str(review_table(self.page, body)[0]))

    def test_responsibility_grid_and_daywork_are_visual_only(self):
        for body in ("| 負責 | 材料 | 人工 |\n| A | | |\n| B | | |", "代工記錄表", "Yes ☐ No ☑"):
            notes, gap = review_table(self.page, body)
            self.assertIn("手寫／選項覆核", str(notes))
            self.assertFalse(gap)

    def test_header_only_and_independent_reading(self):
        self.dense()
        r = self.result("Report number")
        assess(self.page, r)
        self.assertTrue(needs_reading(r))
        ref = self.result("A completely separate line reading for review.")
        fast = Mock()
        supplement(self.page, None, r, fast, reference=ref)
        self.assertEqual(alternative(r), ref.plain_text)
        self.assertEqual(r.markdown, "Report number")
        self.assertEqual(r.plain_text, r.markdown)
        self.assertFalse(needs_reading(r))
        supplement(self.page, None, r, fast)
        fast.process_page.assert_not_called()

    def test_failure_and_mismatched_page_do_not_replace_primary(self):
        self.dense()
        for failed in (False, True):
            r = self.result("Page header")
            assess(self.page, r)
            fast = Mock()
            ref = self.result("Long enough for an independent alternative reading")
            ref.pdf_page = 2
            fast.process_page.return_value = ref
            if failed:
                fast.process_page.side_effect = RuntimeError("unavailable")
            supplement(self.page, None, r, fast)
            self.assertFalse(alternative(r))
            self.assertTrue(needs_reading(r))
            self.assertEqual(r.markdown, "Page header")
            self.assertIn("快速補讀失敗", "".join(r.warnings))

    def test_sparse_and_forms_are_warnings_only(self):
        for text in ("問① 有沒有？答① 沒有。", "Signed YES / NO", "本地話"):
            r = self.result(text)
            assess(self.page, r)
            self.assertIn("手寫／選項", "".join(r.warnings))
            self.assertIn("疑似虛構文字", "".join(r.warnings))
            self.assertFalse(needs_reading(r))
            self.assertEqual(export_text(r, text), text)
        empty = self.result("")
        assess(self.page, empty)
        self.assertFalse(empty.warnings)

    @patch("backend.runner.detect_hardware_profile", return_value=build_hardware_profile(False, False))
    @patch("backend.runner.SupervisedGPUWorker")
    def test_separate_watchdog_and_retry_on_resume(self, worker, hardware):
        self.dense()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "scan.pdf"
            self.pdf.save(source)
            binding = compute_pdf_binding(source)
            store = CheckpointStore(Path(folder)/"_checkpoint"/binding["document_id"], binding, "vlm", {})
            r = self.result("Title YES / NO")
            r.warnings = ["已降級"]
            r.document_id = binding["document_id"]
            modes = []

            def read(number, mode, cancel_event):
                modes.append(mode)
                if mode == "supplement":
                    return {"ok": False, "timed_out": True}
                assess(self.page, r)
                if mode == "visual":
                    ref = self.result("Another reading of the body for visual review.")
                    ref.document_id = r.document_id
                    supplement(self.page, None, r, Mock(), ref)
                store.save_page(r)
                return {"ok": True}

            worker.return_value.run_page.side_effect = read
            def run():
                return run_conversion_job(source, Path(folder), export_pdf=False)
            first = run()
            self.assertFalse(first["failed_pages"])
            self.assertEqual(store.load_page(1).markdown, "Title YES / NO")
            self.assertIn("補讀中斷", Path(first["output_md"]).read_text("utf8"))
            flags = store.summarize_flagged()
            self.assertEqual(flags["total_flagged"], 1)
            for category in ("gaps", "forms", "watchdog_fallback"):
                self.assertEqual(flags["counts"][category], 1)
            second = run()
            self.assertIn("Another reading", Path(second["output_md"]).read_text("utf8"))
            self.assertNotIn("補讀中斷", Path(second["output_md"]).read_text("utf8"))
            self.assertEqual(run()["reused_from_checkpoint"], 1)
            self.assertEqual(modes, ["vlm", "supplement", "visual"])

    def test_excessive_runs_only(self):
        for text in ("___ " * 40, "7" * 100, " ".join(f"({i})" for i in range(50))):
            r = self.result("Before " + text + " After")
            assess(self.page, r)
            self.assertTrue(needs_reading(r))
            self.assertIn("異常長串", "".join(r.warnings))
            self.assertIn(text, r.markdown)
            self.assertRegex(export_text(r, r.markdown), r"Before .*異常長串.*After")
            r.engine = "native_pymupdf"
            self.assertEqual(export_text(r, text), text)
        for text in ("(1) (2) (3) ___ 2025", "1" * 30, "(3) (2) " * 25):
            self.assertEqual(export_text(self.result(text), text), text)

    def test_export_quarantine_does_not_pollute_text_layer(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            original = path / "original.pdf"
            self.pdf.save(original)
            text = "Known " + "6" * 90 + " end"
            r = self.result(text)
            r.lines = [TextLine(text, [30, 100, 520, 125])]
            assess(self.page, r)
            r.settings["coverage"]["alternative"] = "Candidate only\n<!-- folio-page -->"
            md = export_markdown(original, {"page_count": 1, "folio_binding": "bound"},
                                 [r], path/"out.md").read_text(encoding="utf8")
            self.assertIn("    Candidate only\n    <!-- folio-page -->", md)
            self.assertNotIn("6" * 90, md)
            dest = export_searchable_pdf(original, [r], path/"out.pdf")
            with fitz.open(dest) as pdf:
                layer = pdf[0].get_text()
                self.assertIn("Known", layer)
                self.assertNotIn("666", layer)
                self.assertNotIn("Candidate", layer)
                self.assertEqual(pdf[0].get_pixmap().digest, self.page.get_pixmap().digest)
            self.assertEqual(r.lines[0].text, text)
