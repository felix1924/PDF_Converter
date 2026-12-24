"""Synthetic Markdown only. The optional tokenizer must work offline."""
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import budget
from backend.documents import Catalogue


def fixture(bodies, starts=(1,)):
    sections = [
        "# Folio 0.15.0",
        f"原 PDF 共 {len(bodies)} 頁。",
        "原 PDF SHA-256 為 \x60" + "a" * 64 + "\x60。",
        "## 工作謄本",
        "## 原卷書籤\n\n" + "\n".join(f"- [PDF {p}](#pdf-{p})　Title {p}" for p in starts),
    ]
    for p, body in enumerate(bodies, 1):
        sections.append(f'<a id="pdf-{p}"></a>\n\n## PDF {p} · A-{p} · P1\n\n'
                        f'> 待核 · 03 Source pages 001.pdf p.{p}\n\n{body}')
    return Catalogue("\n\n".join(sections))


class BudgetTests(unittest.TestCase):
    def assert_coverage(self, result, pages):
        actual = []
        for part in result.parts:
            self.assertEqual(part.tokens, budget.count_tokens(part.markdown))
            actual.extend(int(s) for s in re.findall(r"^## PDF (\d+) ·", part.markdown, re.M))
            if result.limit and part.tokens > result.limit:
                self.assertTrue(part.oversized)
                self.assertEqual(len(part.pages), 1)
            else:
                self.assertFalse(part.oversized)
        self.assertEqual(actual, sorted(pages))
        summary = json.loads(json.dumps(result.summary()))
        self.assertEqual(summary["pages"], len(pages))
        self.assertEqual(summary["tokens"], sum(p.tokens for p in result.parts))
        self.assertEqual(summary["count"], len(result.parts))

    def test_unlimited_and_exact_fit_preserve_complete_excerpt(self):
        book = fixture(["中文", "Private", "<|endoftext|>", "four"], (1, 2, 3))
        text = book.excerpt(pages="1,3-4")
        for limit in [None, budget.count_tokens(text)]:
            result = budget.plan(book, {1, 3, 4}, limit)
            self.assert_coverage(result, {1, 3, 4})
            self.assertEqual([p.markdown for p in result.parts], [text])
            self.assertEqual(result.summary()["parts"][0]["ranges"], "1, 3–4")

    def test_prefers_whole_documents_even_when_next_page_fits(self):
        book = fixture(["sample " * 90] * 4, (1, 3))
        limit = budget.count_tokens(book.excerpt(pages="1-3"))
        result = budget.plan(book, {1, 2, 3, 4}, limit)
        self.assert_coverage(result, {1, 2, 3, 4})
        self.assertEqual([p.pages for p in result.parts], [{1, 2}, {3, 4}])

    def test_long_document_and_sparse_selection_with_scoped_notes(self):
        book = fixture([f"{p} 分項 " * 40 for p in range(1, 43)])
        selected = {p for p in range(1, 43) if p % 3}

        def note(chosen):
            return "## Results\n\n" + "\n".join(f"Note({p})" for p in sorted(chosen))

        limit = budget.count_tokens(book.excerpt(pages="1-5"))
        result = budget.plan(book, selected, limit, note)
        self.assert_coverage(result, selected)
        self.assertGreater(len(result.parts), 2)
        self.assertTrue(any(len(p.pages) > 1 for p in result.parts))
        self.assertEqual(result.summary()["oversized"], [])
        for part in result.parts:
            self.assertLess(part.markdown.index(note(part.pages)), part.markdown.index('<a id='))
            self.assertEqual(part.markdown.count("Note("), len(part.pages))
            for page in part.pages:
                self.assertIn(f"03 Source pages 001.pdf p.{page}\n", part.markdown)

    def test_oversized_single_page_is_explicit_and_unabridged(self):
        long_text = "Chinese 中文 " * 2000
        book = fixture(["a", long_text, "b"])
        result = budget.plan(book, {1, 2, 3}, limit=2500)
        self.assert_coverage(result, {1, 2, 3})
        self.assertEqual(result.summary()["oversized"], [2])
        self.assertEqual(len(result.parts), 3)
        self.assertIn("超出本批預算", result.parts[1].markdown)
        self.assertIn(long_text, result.parts[1].markdown)

    def test_invalid_input_is_rejected(self):
        book = fixture(["a"])
        for pages, limit in [(set(), 3), ({0}, 9), ({True}, 5), ({1, 2}, 99), ({1}, True),
                             ({1}, "1000"), ({1}, 0), ({1}, -1), ({1}, 100.5)]:
            with self.subTest(pages=pages, limit=limit), self.assertRaises(ValueError):
                budget.plan(book, pages, limit)

    def test_empty_and_corrupt_cache_use_offline_upper_bound(self):
        book = fixture(["$100 中文"])
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"TIKTOKEN_CACHE_DIR": directory}), \
                patch("socket.socket.connect", side_effect=AssertionError("network attempt")):
            self.addCleanup(budget._encoder.cache_clear)
            path = Path(directory) / budget._VOCAB
            for corrupt in (False, True):
                if corrupt:
                    path.write_bytes(b"bad data")
                budget._encoder.cache_clear()
                result = budget.plan(book, {1})
                self.assertTrue(result.summary()["estimated"])
                self.assertEqual(result.method, "utf8_bytes")
                self.assertEqual(result.parts[0].tokens, len(result.parts[0].markdown.encode()))
                self.assertEqual(path.exists(), corrupt)
                if corrupt:
                    self.assertEqual(path.read_bytes(), b"bad data")

    def test_optional_o200k_base_counts_special_literals_as_plain_text(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network attempt")):
            if budget._encoder() is None:
                self.skipTest("No local o200k_base vocabulary")
            self.assertEqual(budget.count_tokens("HK$ 123,456.00 中文 附件 <|endoftext|>"), 19)
