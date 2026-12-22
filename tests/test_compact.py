"""Synthetic transcript, table geometry and packaging checks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf as fitz

from backend.checkpoint import compute_pdf_binding
from backend.compact import compact_transcript, convert_file, restore_transcript
from backend.exporters import export_markdown
from backend.handover import create_handover
from backend.schema import PageResult


TABLE = ('<table><tr><td rowspan="2" colspan="2">類別</td><td colspan="2">Payment</td></tr>'
         '<tr><td>Current</td><td>Total</td></tr>'
         '<tr><td>A</td><td></td><td>(1,234.00)</td><td>0.00</td></tr>'
         '<tr><td></td><td>甲 &amp; 乙</td><td>−23.00</td><td></td></tr></table>')
GRID = ("~~~folio-table\n|@2x2:類別|<|@1x2:Payment|<|\n|^|^|Current|Total|\n"
        "|A||(1,234.00)|0.00|\n||甲 &amp; 乙|−23.00||\n~~~")
BODY = "\n\n".join([TABLE] * 8)
NOTE = "手寫、問答或刪改、不同讀數、金額、當事人名稱"


def transcript(body, notes=("日期",)):
    head = f"# Folio 0.12.0 · AI 閱卷指引\n\n原 PDF 共 {len(notes)} 頁。\n\n## 工作謄本 · 未逐字核證"
    return head + "".join(
        f'\n\n<a id="pdf-{n}"></a>\n\n## PDF {n} · B-{n} · P1\n\n'
        f'> {reason} · 03 Source pages 001.pdf p.{n}\n\n{body}'
        for n, reason in enumerate(notes, 1))


class CompactTests(unittest.TestCase):
    def test_merged_cells_empty_fields_signs_and_exact_restore(self):
        original = transcript(BODY)
        result, stats = compact_transcript(original)
        self.assertEqual(result.count(GRID), 8)
        self.assertEqual((stats.tables, stats.compact_tables, stats.coded_notes), (8, 8, 0))
        self.assertEqual(stats.compact_bytes, len(result.encode()))
        self.assertLess(stats.compact_bytes, stats.original_bytes)
        self.assertEqual(restore_transcript(result), original)
        self.assertEqual(compact_transcript(result)[0], result)

    def test_invalid_ambiguous_and_dense_tables_stay_verbatim(self):
        for unsupported in (
            TABLE.replace('rowspan="2"', 'rowspan="8"'),
            TABLE.replace('colspan="2"', 'colspan="0"'),
            TABLE.replace('<td>Total</td>', ''),
            TABLE.replace('<td>Total</td>', '<th>Total</th>'),
            TABLE.replace('<td>A</td>', '<td>ab\ncd</td>'),
            TABLE.replace('<td>A</td>', '<td>ab|cd</td>'),
            TABLE.replace('<td>A</td>', '<td>^</td>'),
            TABLE.replace('<td>A</td>', '<td>@1x2:credit</td>'),
            TABLE.replace('<td>A</td>', '<td><b>A</b></td>'),
            TABLE.replace('<td>A</td>', '<td>'+TABLE+'</td>'),
            TABLE.replace('rowspan="2" colspan="2"', 'colspan="2" rowspan="2"'),
            '<table><tr><td colspan="20">title</td></tr></table>',
            '<table><tr><td>x</td><td rowspan="2">y</td></tr><tr><td colspan="2">z</td></tr></table>',
            'inline '+TABLE, '~~~example\n'+TABLE+'\n~~~',
        ):
            with self.subTest(sample=unsupported):
                original = transcript(BODY+"\n\n"+unsupported)
                result, stats = compact_transcript(original)
                self.assertEqual(stats.compact_tables, 8)
                self.assertTrue(result.endswith(unsupported))
                self.assertEqual(restore_transcript(result), original)

    def test_repeated_notes_and_critical_warnings(self):
        critical = ["金額欄空白、金額", "末欄金額有異文，見 04 索引", "自動修訂末欄 1 處（未核，見 09）"]
        original = transcript("W1 · 圖001/1\n\n> 金額、不同讀數", [NOTE]*30 + critical*3)
        result, stats = compact_transcript(original)
        self.assertEqual(stats.coded_notes, 30)
        self.assertIn("- W1 手寫、問答或刪改", result)
        self.assertIn("> W1,2,3,4 · 圖001/30", result)
        for note in critical:
            self.assertEqual(result.count("> "+note), 3)
        self.assertIn('## PDF 30 · B-30 · P1', result)
        self.assertEqual(restore_transcript(result), original)

    def test_no_gain_bad_page_order_and_ambiguous_input_do_not_change(self):
        original = transcript(BODY)
        for raw in (transcript("Short"), transcript(TABLE), original.replace("共 1 頁", "共 2 頁"),
                    original.replace('id="pdf-1"', 'id="pdf-2"'), original+'\n~~~folio-table',
                    original.replace("## 工作謄本", "## Not an AI transcript"), BODY):
            self.assertEqual(compact_transcript(raw)[0], raw)
        with patch("backend.compact.restore_transcript", return_value="different"):
            self.assertEqual(compact_transcript(original)[0], original)

    def test_reject_edited_values_positions_and_codes_on_restore(self):
        result, _ = compact_transcript(transcript(BODY, [NOTE]*10))
        for before, after in (("1,234.00", "1,235.00"), ("|^|^|", "|^|<|"), ("|A||", "|A|0|"),
                              ("W1,2", "W900,2"), ("圖001/1", "圖002/1"), ("B-1", "B-9")):
            self.assertIn(before, result)
            with self.assertRaises(ValueError):
                restore_transcript(result.replace(before, after, 1))

    def test_file_conversion_is_local_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as folder, patch("pymupdf.open", side_effect=AssertionError("PDF")):
            original = Path(folder)/"02 Transcript.md"
            data = transcript(BODY).encode()
            original.write_bytes(data)
            small = convert_file(original, original)
            restored = convert_file(small, original, restore=True)
            self.assertEqual(len({original, small, restored}), 3)
            self.assertEqual(original.read_bytes(), data)
            self.assertEqual(restored.read_bytes(), data)
            with self.assertRaises(ValueError):
                convert_file(small, original)

    def test_automatic_handover_matches_standalone_and_preserves_working_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            source = base/"sample.pdf"
            with fitz.open() as doc:
                doc.new_page()
                doc.save(source)
            binding = compute_pdf_binding(source)
            r = PageResult(binding["document_id"], 1, "1", None, 600, 800, 0, "scan_no_text",
                           False, "paddleocr_vl", "test", {"coverage": {"alternative": "raw observation"}},
                           600, 800, BODY, BODY)
            md = export_markdown(source, binding, [r], base/"sample - Folio.md")
            before = md.read_bytes()
            result = create_handover(source, before.decode(), base/"sample - AI Handover.zip")
            self.assertEqual(md.read_bytes(), before)
            self.assertIn(BODY, before.decode())
            with ZipFile(result["output_handover"]) as z:
                small = z.read("02 Transcript.md")
                self.assertEqual(Path(result["output_transcript"]).read_bytes(), small)
                self.assertIn(GRID, small.decode())
                self.assertNotIn(b"raw observation", small)
                self.assertIn(BODY, restore_transcript(small.decode()))
                self.assertIn(b"raw observation", z.read("04 Verification index.md"))
                self.assertEqual(json.loads(z.read("05 Source.json"))["transcript_format"], result["transcript_format"])
                self.assertEqual(result["transcript_format"]["compact_tables"], 8)
                self.assertEqual(json.loads(z.read("06 Review log.jsonl"))["status"], "pending")
