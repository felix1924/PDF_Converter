"""Fictional bundles only. Reading and selection must not touch the PDF."""
import unittest
from unittest.mock import patch

from backend.delivery import Bundle
from backend.reader import read_page


def example():
    items = [
        "# Folio 0.20.0", "原 PDF 共 6 頁。", "原 PDF SHA-256 為 \x60" + "9" * 64 + "\x60。",
        "## 工作謄本", "## 原卷書籤",
        "- [PDF 1](#pdf-1)　Witness statement\n- [PDF 5](#pdf-5)　Final account",
    ]
    for n, (label, body) in enumerate([
        ("A/37-7", "Earlier text"),
        ("A/37-8", "Other text\n12. I never agreed to pay $12,345.60.\nClosing text"),
        ("B/3", "Unrelated confidential text"),
        ("4", "第 18 段　有關數額為 12,345.60。"),
        ("B/3", "3. Invoice for $12,345.60"),
        ("7", "〔未能辨認文字〕"),
    ], 1):
        items.append(f'<a id="pdf-{n}"></a>\n\n## PDF {n} · {label} · P1\n\n'
                     f'> 未核 · 03 Source pages 001.pdf p.{n}\n\n{body}')
    return Bundle("\n\n".join(items), "### PDF 3\n\n    PRIVATE 12345.60\n\n### PDF 6\n\n    Lost term")


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.bundle = example()
        self.book = self.bundle.book
        self.fields = {"query": "HK$12345.6", "review_hits": True}

    def test_review_is_local_and_does_not_change_export(self):
        with patch("pymupdf.open", side_effect=AssertionError("Unexpected PDF")):
            r = self.bundle.prepare(self.fields)
            self.assertEqual(self.bundle.prepare({"query": self.fields["query"]})["texts"], r["texts"])
            rows = r["review"]["rows"]
            self.assertEqual([p["page"] for p in rows], [2, 3, 4, 5])
            self.assertEqual([p["para"] for p in rows], ["12", "", "18", ""])
            self.assertEqual(rows[0]["snippet"], "12. I never agreed to pay $12,345.60.")
            self.assertEqual(rows[1]["reading"], "PRIVATE 12345.60")
            self.assertFalse(rows[1]["in_body"])
            self.assertEqual(rows[1]["snippet"], "")
            self.assertTrue(rows[1]["image"])
            self.assertTrue(self.bundle.prepare({"query": "Lost term", "review_hits": True})
                            ["review"]["rows"][0]["unreadable"])

    def test_overlap_exclusion_is_absolute_and_boundaries_hold(self):
        fields = {**self.fields, "exclude_hits": "3,5", "context": 0, "hit_context": {"2": 2, "4": 1}}
        r = self.bundle.prepare(fields)
        self.assertEqual(r["review"]["skipped"], "3")
        self.assertEqual(r["review"]["context"], "1")
        self.assertEqual(r["selected"], "1–2, 4")
        self.assertEqual(r["images"]["pages"], "1–2, 4")
        self.assertNotIn("PRIVATE", r["texts"][0])
        self.assertNotIn("confidential", r["texts"][0])
        self.assertNotIn("Final account", r["texts"][0])
        self.assertNotIn("## PDF 3", r["texts"][0])
        sent = self.bundle.prepare({**fields, "receipt": {"key": self.bundle.key, "pages": "1,2"}})
        self.assertEqual(sent["remaining"], "4")
        self.assertNotIn("I never agreed", sent["texts"][0])
        self.assertEqual(sent["images"], r["images"])
        none = self.bundle.prepare({**self.fields, "exclude_hits": "2-5"})
        self.assertEqual(none["count"], 0)
        self.assertEqual(none["texts"], [])
        self.assertEqual(len(none["review"]["rows"]), 4)

    def test_unavailable_readings_and_distinct_title_matches(self):
        r = self.bundle.prepare({**self.fields, "include_candidates": False, "context": 0})
        self.assertEqual(r["selected"], "2, 4–5")
        self.assertNotIn("PRIVATE", str(r))
        title = self.bundle.prepare({**self.fields, "query": "Witness", "context": 0})
        row, = title["review"]["rows"]
        self.assertTrue(row["in_title"])
        self.assertFalse(row["in_body"])
        self.assertEqual(row["snippet"], "")

    def test_strict_review_inputs(self):
        for fields in [{"exclude_hits": "1"}, {"exclude_hits": "3-99"}, {"hit_context": []},
                       {"hit_context": {"4": True}}, {"hit_context": {"2": -1}},
                       {"hit_context": {"2": 11}}, {"hit_context": {"1": 0}},
                       {"hit_context": {"03": 0}}, {"pages": "1"}, {"ids": ["D001"]},
                       {"review_hits": "1"}, {"review_hits": False, "exclude_hits": "3"}]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.bundle.prepare({**self.fields, **fields})

    def test_ambiguous_numbering_never_becomes_a_paragraph_reference(self):
        for line in ("第18段所指的數字", "20. 75 per unit", "1. Clause 2. Another clause", "3.75"):
            with self.subTest(line=line):
                text = self.bundle.transcript.replace("12. I never agreed to pay", line)
                answer = Bundle(text).prepare(self.fields)
                self.assertEqual(answer["review"]["rows"][0]["para"], "")

    def test_label_lookup_never_guesses_and_page_lookup_is_physical(self):
        with patch("pymupdf.open", side_effect=AssertionError("Unexpected PDF")):
            answer = read_page(self.book, {"label": " Ａ／３７-７ "})
            self.assertEqual((answer["page"], answer["label"], answer["body"]), (1, "A/37-7", "Earlier text"))
            self.assertEqual(read_page(self.book, {"label": "b/3"}), {"choices": [3, 5]})
            self.assertEqual(read_page(self.book, {"label": "1"}), {"choices": []})
            self.assertEqual(read_page(self.book, {"label": "7"})["page"], 6)
            self.assertEqual(read_page(self.book, {"page": 5})["title"], "Final account")
            for fields in ({}, {"page": 7}, {"page": 0}, {"page": True}, {"page": "1"}, {"label": " "},
                           {"label": []}, {"page": 4, "label": "4"}):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    read_page(self.book, fields)
