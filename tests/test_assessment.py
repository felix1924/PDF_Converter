"""Synthetic control cases for local recovery assessment and image references."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import numpy as np
import pymupdf as fitz

from backend.assessment import assess_readings
from backend.checkpoint import compute_pdf_binding
from backend.exporters import export_markdown
from backend.handover import create_handover
from backend.regions import REPORT, recheck_conflicts
from backend.schema import PageResult
from backend.visual import Reading


def row(y, qty, rate, total):
    return f"{y}.0%  [12.0%] Part | [52.0%] {qty} | [65.0%] {rate} | [80.0%] {total}"


CONTROL = REPORT + "\n\n疑似漏行｜樣本\n" + row(20, "4.00", "5.00", "20.00") + "\n" + row(30, "2.00", "3.00", "6.00")
GOOD = CONTROL + "\n" + row(50, "6.00", "7.00", "42.00")
BAD = GOOD.replace("42.00", "12.00")
DRAFT = "| Part | 6.00 | 7.00 | 12.00 |"
PROBE = "\n\n末欄局部重讀 50.0% [80.0%] 灰階 42.00 | 黑白 42.00"


def blur(sharp, binary):
    return REPORT + f"\n\n模糊文字｜距頁頂 21.0%–28.0%\n銳化\n{sharp}\n黑白\n{binary}"


def conflict(body, report):
    return next(f.detail for f in assess_readings(body, report) if f.kind == "conflict")


class AssessmentTests(unittest.TestCase):
    def test_multiplication_supports_either_reading_but_requires_both_crops(self):
        self.assertIn("兩次局部重讀亦支持補讀", conflict(DRAFT, GOOD+PROBE))
        original = DRAFT.replace("12.00", "42.00")
        self.assertIn("兩次局部重讀亦支持草稿", conflict(original, BAD+PROBE))
        divided = PROBE.replace("灰階 42", "灰階 12")
        self.assertIn("只有草稿相符", conflict(original, BAD+divided))
        self.assertIn("未一致支持", conflict(original, BAD+divided))
        self.assertIn("暫不取捨", conflict(DRAFT, GOOD.replace("42.00", "41.99")+PROBE))

    def test_do_not_choose_when_pattern_or_correspondence_is_weak(self):
        single = REPORT + "\n" + row(50, "6.00", "7.00", "42.00")
        for report in (single+PROBE, GOOD.replace("52.0%", "42.0%", 2)+PROBE,
                       GOOD+"\n"+row(55, "6.00", "7.00", "42.00"),
                       GOOD.replace("42.00", "(42.00)")):
            self.assertIn("暫不取捨", conflict(DRAFT, report))
        self.assertNotIn("支持補讀", conflict(DRAFT, GOOD+PROBE+PROBE))
        self.assertFalse(any(f.kind == "conflict" for f in assess_readings(DRAFT+"\n"+DRAFT, GOOD)))

    def test_reread_bounds_and_failures(self):
        gray = np.full((1000, 1000), 255, np.uint8)
        def hit(y=52, score=.99):
            return Reading("42.00", score, [90, y-6, 158, y+6], "amount")
        with patch("backend.visual._read", side_effect=[[hit(),hit()], [hit(80)]]) as read:
            result = recheck_conflicts(gray, DRAFT, GOOD, Mock())
            self.assertEqual(read.call_count, 2)
            self.assertEqual(result.count("未能判讀"), 2)
        with patch("backend.visual._read", side_effect=[[hit(score=.7)], RuntimeError()]):
            result = recheck_conflicts(gray, DRAFT, GOOD, Mock())
            self.assertIn("灰階 未能判讀 | 黑白 重讀失敗", result)
            self.assertIn(GOOD, result)
        with patch("backend.visual._read", return_value=[hit()]) as read:
            result = recheck_conflicts(gray, DRAFT, GOOD, Mock())
            self.assertTrue(result.endswith(PROBE))
            read.reset_mock()
            recheck_conflicts(gray, DRAFT, GOOD + ("\n" + row(50,"6.00","7.00","42.00"))*5, Mock())
            self.assertEqual(read.call_count, 8)

    def test_preserve_description_alert_and_distinguish_unmatched_rows(self):
        changed = DRAFT.replace("12.00", "42.00").replace("Part", "Other")
        self.assertEqual(assess_readings(changed, GOOD)[-1].kind, "numbers")
        self.assertEqual(assess_readings("", GOOD)[-1].kind, "new")
        self.assertEqual(assess_readings("", BAD)[-1].kind, "mismatch")
        self.assertEqual(assess_readings("", GOOD.replace("42.00", "42,00"))[-1].kind, "inspect")

    def test_split_lines_must_match_exactly_once_in_order(self):
        reading = REPORT + "\n\n對齊欄位｜位置\n25.0%  [14.2%] Credit | [50.0%] (50.00)"
        body = "Credit\n\n(50.00)"
        self.assertEqual(assess_readings(body, reading)[0].kind, "aligned")
        for text in ("Credit\n50.00", "Credit\n(5 0.00)", "(50.00)\nCredit", body+"\n"+body):
            self.assertEqual(assess_readings(text, reading)[0].kind, "inspect")

    def test_repeated_period_totals_and_unit_quantity_are_not_a_price_pattern(self):
        repeated = CONTROL + "\n" + row(50, "378.00", "2.00", "378.00").replace("Part", "2.00")
        self.assertEqual(assess_readings("", repeated)[-1].kind, "inspect")
        self.assertEqual(assess_readings("2.00\n378.00\n2.00\n378.00", repeated)[-1].kind, "aligned")
        weak = (REPORT + "\n" + row(20, "1.00", "5.00", "5.00") + "\n" +
                row(30, "1.00", "3.00", "3.00") + "\n" + row(50, "6.00", "7.00", "42.00"))
        self.assertIn("暫不取捨", conflict(DRAFT, weak + PROBE))
        self.assertEqual(assess_readings("", weak.replace("42.00", "12.00"))[-1].kind, "inspect")

    def test_half_cent_rounding_goes_to_a_separate_queue(self):
        reading = CONTROL + "\n" + row(50, "11.80", "1,513.62", "17,860.72")
        self.assertEqual(assess_readings("", reading)[-1].kind, "rounded")
        self.assertEqual(assess_readings("", reading.replace(".72", ".71"))[-1].kind, "mismatch")

    def test_only_unique_contiguous_literal_amounts_can_match_as_a_series(self):
        reading = REPORT + "\n" + row(50, "1.20", "(2.00)", "Notes")
        body = "| Other | 1.20 | (2.00) | Comment |"
        self.assertEqual(assess_readings(body, reading)[0].kind, "series")
        for bad in (body+"\n"+body, body.replace("(2.00)", "2.00"), body.replace("1.20", "1.20 | x"),
                    body.replace("Other", "−"), body.replace("Comment", "1.00")):
            self.assertEqual(assess_readings(bad, reading)[0].kind, "inspect")

    def test_blur_does_not_collapse_negation_sign_or_unpaired_readings(self):
        for a,b in [("未付款", "付款"), ("Not paid", "Paid"), ("50.00", "-50.00"), ("10%", "10"),
                    ("− 10", "10"), ("( 20.00 )", "20.00"), ("cannot", "can"), ("10 %", "10")]:
            self.assertEqual(assess_readings(a, blur("23.0%  "+a,"23.1%  "+b))[0].kind, "sensitive")
        self.assertEqual(assess_readings("甲方", blur("23.0%  甲方", "23.0%  甲方"))[0].kind, "repeat")
        self.assertEqual(assess_readings("乙方", blur("23.0%  甲方", "23.0%  甲方"))[0].kind, "agree")
        for b in ("未讀到", "24.0%  甲方", "23.0%  甲方\n23.2%  甲方"):
            self.assertTrue(all(f.kind == "unclear" for f in assess_readings("甲方", blur("23.0%  甲方", b))))

    def test_totals_are_recomputed_from_raw_cells(self):
        block = ("金額欄補讀候選（未核實）\n\n原頁橫向 50%–80%\n增強對比 | 黑白補讀\n"
                 "11.0% | A | 12.00 | 12.00 | 12.00\n"
                 "22.0% | B | (2.00) | (2.00) | (2.00)\n"
                 "33.0% | Subtotal | 11.00 | 11.00 | 11.00\n"
                 "Subtotal：候選加總 11.00，與候選列值相符")
        self.assertIn("相差 -1.00", assess_readings("", block)[-1].detail)
        self.assertFalse(any(f.kind=="column" for f in assess_readings("", block.replace("(2.00)", "2.00", 1))))
        self.assertEqual(assess_readings("", "", "局部補讀無結果")[0].kind, "empty")

    def test_reassess_edits_and_embed_source_without_changing_review_status(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder/"sample.pdf"
            with fitz.open() as doc:
                page = doc.new_page(width=600, height=800)
                page.insert_text((450, 404), "42.00")
                doc.save(source)
            binding = compute_pdf_binding(source)
            r = PageResult(binding["document_id"],1,"1",None,600,800,0,"scan",False,
                           "paddleocr_vl","test",{"coverage":{"region_report":GOOD+PROBE}},
                           600,800,DRAFT,DRAFT)
            md = export_markdown(source,binding,[r],folder/"draft.md").read_text("utf8")
            for edited in (False, True):
                target = folder/f"result-{edited}.zip"
                body = md.replace(DRAFT, DRAFT.replace("12.00", "42.00")) if edited else md
                create_handover(source,body,target)
                with ZipFile(target) as z:
                    review = z.read("07 Recovery assessment.md").decode()
                    self.assertEqual("支持補讀" in review, not edited)
                    self.assertIn(b'"status": "pending"', z.read("06 Review log.jsonl"))
                    self.assertIn(b" P1", z.read("02 Transcript.md"))
                    self.assertIn(PROBE.strip(), z.read("04 Verification index.md").decode())
                    self.assertNotIn("末欄局部重讀", z.read("02 Transcript.md").decode())
                    if not edited:
                        image = fitz.Pixmap(z.read("08-row-00001-50.0.png"))
                        self.assertGreater(image.width, image.height)
                        self.assertLess(min(image.samples), 220)
                        self.assertNotIn(b"42.00", z.read("02 Transcript.md"))
                    else:
                        self.assertFalse(any(k.endswith(".png") for k in z.namelist()))
