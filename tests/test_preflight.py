"""There must be no extra evidence or checklist text in the selected files."""
import unittest
from unittest.mock import patch

from backend.delivery import Bundle
from backend.budget import count_tokens


def sample():
    text = [
        "# Folio 0.20.0", "原 PDF 共 6 頁。", "原 PDF SHA-256 為 `" + "b"*64 + "`。",
        "## 工作謄本", "## 原卷書籤",
        "- [PDF 1](#pdf-1)　Instructions from client\n- [PDF 2](#pdf-2)　Witness statement\n"
        "- [PDF 5](#pdf-5)　Settlement schedule"
    ]
    for n, body in enumerate(["Client notes", "Same words", "No amount", "Same words",
                              "〔未能辨認文字〕", "〔沒有可用正文〕"], 1):
        priority = "P1" if n in (1, 3, 5, 6) else "P2"
        text.append(f'<a id="pdf-{n}"></a>\n\n## PDF {n} · B/{n} · {priority}\n\n> 待核\n\n{body}')
    return Bundle("\n\n".join(text), "### PDF 3\n\n    Payment remaining")


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.bundle = sample()

    def test_checks_do_not_change_output_even_with_receipts_or_splitting(self):
        for fields in [
            {"pages": "1-5"},
            {"pages": "1-5", "receipt": {"key": self.bundle.key, "pages": "2-4"}, "limit": 1},
            {"query": "payment", "context": 1, "review_hits": True},
            {"query": "payment", "context": 1, "review_hits": True, "exclude_hits": "3"},
        ]:
            with self.subTest(fields=fields), patch("pymupdf.open", side_effect=AssertionError("PDF accessed")):
                result = self.bundle.prepare({**fields, "preflight": True})
                checks = result.pop("checks")
                self.assertEqual(result, self.bundle.prepare(fields))
                self.assertNotIn("Client notes", str(checks))
                if result["budget"]:
                    self.assertEqual(result["budget"]["tokens"], sum(map(count_tokens, result["texts"])))

    def test_overlap_incomplete_and_repeated_text_have_distinct_meanings(self):
        result = self.bundle.prepare({"ids": ["D001"], "pages": "1,2,2,4-5", "preflight": True})
        self.assertEqual(result["selected"], "1–2, 4–5")
        self.assertEqual(result["checks"], {
            "p1": "1, 5", "p2": "2, 4", "instructions": "1", "unreadable": "5",
            "unreadable_outside": "6", "partial": "2, 4–5", "same_text": ["2, 4"],
        })
        self.assertEqual(result["texts"][0].count("Same words"), 2)
        self.assertEqual(result["texts"][0].count("Client notes"), 1)

    def test_partial_context_and_candidate_deselection_keep_body_private(self):
        result = self.bundle.prepare({"query": "payment OR same", "review_hits": True,
                                      "exclude_hits": "3", "preflight": True})
        self.assertEqual(result["checks"]["instructions"], "")
        self.assertEqual(result["review"]["skipped"], "3")
        self.assertNotIn("Payment remaining", result["texts"][0])
        self.assertNotIn("Client notes", str(result))
        self.assertNotIn("No amount", result["texts"][0])

    def test_instruction_filter_covers_images_and_text_without_erasing_hits(self):
        sample_zip = Bundle(self.bundle.transcript.replace(
            "> 待核", "> 待核 · 03 Source pages 001.pdf p.1", 1), self.bundle.candidates)
        search = {"query": "client OR same", "context": 0, "preflight": True,
                  "review_hits": True, "skip_instructions": True}
        r = sample_zip.prepare(search)
        self.assertEqual(r["selected"], "2, 4")
        self.assertEqual(r["review"]["pages"], r["selected"])
        self.assertEqual(r["withheld"], "1")
        self.assertEqual(r["search"]["matched"], "1–2, 4")
        self.assertNotIn("Client notes", r["texts"][0])
        self.assertEqual(r["images"]["count"], 0)
        manual = sample_zip.prepare({"pages": "1", "skip_instructions": True})
        self.assertEqual((manual["selected"], manual["texts"], manual["images"]["count"]), ("", [], 0))
        self.assertEqual(sample_zip.prepare({"pages": "1"})["images"]["pages"], "1")
        with self.assertRaises(ValueError):
            sample_zip.prepare({"pages": "1", "skip_instructions": "false"})

    def test_heading_or_mixed_bookmark_can_flag_a_different_category(self):
        for extra in ("  - [PDF 1](#pdf-1)　Invoice", "- [PDF 1](#pdf-1)　Defence"):
            text = self.bundle.transcript.replace("Instructions from client", "當事人指示\n" + extra)
            book = Bundle(text)
            self.assertNotEqual(book.book.docs[0].category, "instructions")
            self.assertTrue(book.listing()["documents"][0]["possible_instructions"])
            self.assertEqual(book.prepare({"pages": "1, 3", "skip_instructions": True})["selected"], "3")
