"""Synthetic bilingual transcripts for local document selection."""
import re
import unittest
from unittest.mock import patch

from backend.compact import compact_transcript
from backend.documents import Catalogue


def transcript(bodies, bookmarks=()):
    parts = [
        "# Folio 0.14.0 · AI 閱卷指引",
        f"原 PDF 共 {len(bodies)} 頁。",
        "原 PDF SHA-256 為 \x60" + "a" * 64 + "\x60。舊草稿或舊檢查點",
        "## 工作謄本 · 未逐字核證",
    ]
    if bookmarks:
        parts.append("## 原卷書籤\n\n" + "\n".join(
            f"{'  ' * depth}- [PDF {n}](#pdf-{n})　{title}" for depth, n, title in bookmarks))
    for n, body in enumerate(bodies, 1):
        parts.append(f'<a id="pdf-{n}"></a>\n\n## PDF {n} · A-{n} · P1\n\n'
                     f'> 手寫內容待核、日期需要交叉核對 · 03 Source pages 001.pdf p.{n}\n\n{body}')
    return "\n\n".join(parts)


class DocumentTests(unittest.TestCase):
    def test_parts_do_not_inherit_the_parent_type(self):
        book = Catalogue(transcript(
            ["Bundle index", "one", "two", "three", "four", "five"],
            [(0, 2, "Witness statements"), (1, 2, "甲證人陳述書"),
             (1, 4, "費用計算表"), (0, 5, "Order dated 1 May")]))
        self.assertEqual([(d.start, d.end, d.category) for d in book.docs], [
            (1, 1, "index"), (2, 3, "witness"), (4, 4, "accounts"), (5, 6, "orders")])
        self.assertEqual(book.docs[2].group, "Witness statements")
        self.assertEqual(book.select(categories=["witness"]), {2, 3})
        self.assertEqual(book.docs[1].p1, 2)
        self.assertNotIn("three", book.index())

    def test_shared_start_keeps_siblings_and_escapes_metadata(self):
        book = Catalogue(transcript(["a", "b"], [(0, 1, "Bundle"), (1, 1, "Order"),
                                                 (1, 1, "Reply | <img>"), (0, 2, "Annex")]))
        first, _ = book.docs
        self.assertEqual((first.category, first.basis, first.end), ("unknown", "同頁書籤", 1))
        self.assertIn(r"Order / Reply \| &lt;img&gt;", book.index())
        self.assertIn(r"Order / Reply \| &lt;img&gt;", book.excerpt(["D001"]))

    def test_unbookmarked_headings_continuations_and_unreadable_groups(self):
        book = Catalogue(transcript([
            "Brief Facts\nOne", "Exhibit Disposal\nTwo", "3. Order dated yesterday",
            "Exhibit Disposal:", "香港警務處\n會面紀錄", "page two",
            "〔未能辨認文字〕", "[No transcribed text]", "案情摘要"] + ["continued"] * 9))
        self.assertEqual([(d.category, d.start, d.end) for d in book.docs], [
            ("facts", 1, 4), ("interview", 5, 6), ("unknown", 7, 8),
            ("facts", 9, 16), ("unknown", 17, 18)])
        self.assertEqual(book.docs[2].unreadable, 2)
        self.assertEqual(book.docs[0].basis, "頁首推算")
        self.assertIn("無可用正文 2 頁", book.excerpt(categories=["unknown"]))

    def test_mixed_selection_uses_physical_order_and_no_unselected_sections(self):
        book = Catalogue(transcript(["omit", "alpha", "beta", "gamma", "omit too"], [
            (0, 1, "Private letter"), (0, 2, "Statement of Claim"),
            (0, 4, "Reply"), (0, 5, "Consent order")]))
        out = book.excerpt(["D003"], ["pleadings"], "3–4, 2, 4")
        self.assertEqual(re.findall(r"^## PDF (\d+) ·", out, re.M), ["2", "3", "4"])
        for value in ("omit", "Private letter", "Consent order", "原卷書籤", "p.1\n"):
            self.assertNotIn(value, out)
        self.assertIn("舊稿指紋", out)
        self.assertIn("只節錄部分頁面", book.excerpt(pages="3"))
        self.assertNotIn("alpha", book.excerpt(pages="3"))

    def test_compact_table_and_expanded_warning_are_self_contained(self):
        table = "<table>" + "<tr><td>測量</td><td></td><td>12</td></tr>" * 25 + "</table>"
        source = transcript([table] + ["second"] * 19)
        compact, stats = compact_transcript(source)
        self.assertEqual(stats.compact_tables, 1)
        self.assertTrue(stats.coded_notes)
        with patch("pymupdf.open", side_effect=AssertionError("PDF access")):
            book = Catalogue("\ufeff" + compact.replace("\n", "\r\n"))
            self.assertEqual(book.index(), Catalogue(source).index())
            out = book.excerpt(pages="1")
        self.assertIn("~~~folio-table\n|測量||12|", out)
        self.assertIn("表示空欄", out)
        self.assertIn("## PDF 1 · A-1 · P1", out)
        self.assertIn("手寫內容待核、日期需要交叉核對 · 03 Source pages 001.pdf p.1", out)
        self.assertNotIn("second", out)
        self.assertNotIn("folio-table", book.excerpt(pages="2"))
        with self.assertRaises(ValueError):
            Catalogue(compact.replace("|12|", "|99|", 1))

    def test_critical_notes_stay_with_the_selected_page(self):
        note = "金額欄空白 · 03 Source pages 001.pdf p.1 · 自動修訂末欄 1 處（未核，見 09）"
        text = transcript(["|item|42.00|", "other"]).replace(
            "手寫內容待核、日期需要交叉核對 · 03 Source pages 001.pdf p.1", note)
        book = Catalogue(text)
        self.assertIn("> " + note + "\n\n|item|42.00|", book.excerpt(pages="1"))
        self.assertNotIn("自動修訂末欄", book.excerpt(pages="2"))

    def test_empty_or_invalid_requests_never_export_a_default(self):
        book = Catalogue(transcript(["Order", "more"]))
        for args in ({}, {"pages": "0"}, {"pages": "2-1"}, {"pages": "1,3"},
                     {"pages": "1,"}, {"pages": 1}, {"ids": ["D001", "D999"]},
                     {"ids": "D001"}, {"categories": ["witness"], "pages": "1"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                book.excerpt(**args)

    def test_wrong_file_and_inconsistent_pages_fail_closed(self):
        text = transcript(["a", "b"], [(0, 2, "Order")])
        for bad in ("Folio.md", text.replace("共 2", "共 1"), text.replace("a" * 64, "missing"),
                    text.replace("pdf-2", "pdf-1").replace("PDF 2", "PDF 1"),
                    text.replace("[PDF 2](#pdf-2)", "[PDF 7](#pdf-7)"),
                    text + '<a id="pdf-3"></a>'):
            with self.assertRaises(ValueError):
                Catalogue(bad)
