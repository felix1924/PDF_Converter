"""Synthetic multilingual cases. Do not open a PDF or a model."""
import json
import unittest
from unittest.mock import patch

from backend.compact import compact_transcript
from backend.documents import Catalogue
from backend.topic_search import search


def transcript(*bodies, marks=""):
    sections = ["# Folio 0.15.0", f"原 PDF 共 {len(bodies)} 頁。",
                "原 PDF SHA-256 為 \x60" + "1" * 64 + "\x60。",
                "## 工作謄本 · 未逐字核證", "## 原卷書籤", marks or "- [PDF 1](#pdf-1)　Bundle"]
    for i, body in enumerate(bodies, 1):
        sections.append(f'<a id="pdf-{i}"></a>\n\n## PDF {i} · Z-{i} · P1\n\n'
                        f'> 警示 · 03 Source pages 001.pdf p.{i}\n\n{body}')
    return "\n\n".join(sections)


INDEX = """# 覆核索引

## P1 必查原圖

| 1 | Missing | Recovery | 19,000.00 | text |

## 補讀及可疑讀數（未核對，僅供定位，不得當作正文）

### PDF 2

    18.3% | 測量 | 19,000.00 <img> [link](href)
    ### PDF 5

### PDF 3

    PRIVATE 19,000.00
    alternate

### PDF 5

    also 19,000.00"""


class TopicSearchTests(unittest.TestCase):
    def test_pasted_request_merged_context_respects_document_boundaries(self):
        marks = ("- [PDF 1](#pdf-1)　First\n"
                 "- [PDF 3](#pdf-3)　Second\n"
                 "- [PDF 7](#pdf-7)　Third")
        book = Catalogue(transcript("skip", "CONTRA-\ncharge", "skip", "more", "data", "扣 款", "skip", marks=marks))
        query = 'Folio Search\n"contra charge" OR "contra-charge" OR “扣款”\nContext: 1\nInclude recovery candidates: No'
        result = search(book, query, context=0, candidates=INDEX)
        self.assertEqual(result.hits, {2, 6})
        self.assertEqual(result.pages, {1, 2, 5, 6})
        info = json.loads(json.dumps(result.summary()))
        self.assertEqual((info["context"], info["count"], info["hits"]), (1, 4, 2))
        self.assertEqual(info["pages"], "1–2, 5–6")
        self.assertTrue(info["available"])
        self.assertFalse(info["enabled"])
        self.assertFalse(info["scanned"])
        self.assertIn("未搜尋補讀候選", result.note(result.pages))

    def test_heading_matches_start_only_and_group_matches_child_sections(self):
        marks = ("- [PDF 1](#pdf-1)　Volume A\n"
                 "  - [PDF 1](#pdf-1)　Witness statements\n"
                 "  - [PDF 3](#pdf-3)　工程量計算表\n"
                 "- [PDF 4](#pdf-4)　Volume B")
        book = Catalogue(transcript("x", "x", "x", "x", marks=marks))
        self.assertEqual(search(book, "Volume A", context=0).pages, {1, 3})
        result = search(book, "量計算", context=1)
        self.assertEqual(result.pages, {3})
        self.assertEqual(result.summary()["titles"], "3")
        self.assertFalse(result.body)
        self.assertIn("缺少 04", result.note({3}))
        for term in ("警示", "Z-2", "Source pages"):
            self.assertFalse(search(book, term).hits)

    def test_amount_lookup_separates_candidate_only_and_does_not_leak_other_pages(self):
        book = Catalogue(transcript("1,019,000.00", "missing", "other", "19000.01", "＄１９０００.００"))
        result = search(book, "$19,000.00", candidates=INDEX, context=0)
        self.assertEqual(result.hits, {2, 3, 5})
        self.assertEqual(result.body, {5})
        self.assertTrue(result.summary()["scanned"])
        self.assertEqual(result.summary()["candidate_only"], "2–3")
        note = result.note({2, 5})
        self.assertIn("僅見於補讀候選 2", note)
        self.assertIn("正文 5", note)
        self.assertIn("19,000.00", note)
        self.assertIn("&lt;img&gt;", note)
        self.assertNotIn("PRIVATE", note)
        self.assertNotIn("PDF 3", note)
        self.assertNotIn("[link]", note)
        self.assertNotIn("19,000.00", result.note({4}))
        self.assertEqual(search(book, '19000\nInclude recovery candidates: No', candidates=INDEX).hits, {5})
        self.assertEqual(search(book, "HK$19,000", candidates=None).hits, {5})
        self.assertFalse(search(book, "19,000.00", candidates=INDEX, include_candidates=False).candidates)

    def test_pasted_request_cannot_override_explicit_candidate_veto(self):
        book = Catalogue(transcript("19,000", "missing", "missing", "missing", "missing"))
        result = search(book, "Folio Search\n19000\nInclude recovery candidates: Yes",
                        candidates=INDEX, include_candidates=False)
        self.assertEqual(result.hits, {1})
        self.assertFalse(result.summary()["enabled"])
        self.assertFalse(result.summary()["scanned"])
        self.assertNotIn("PRIVATE", result.note(set(range(1, 6))))

    def test_amounts_separated_by_punctuation_remain_searchable(self):
        book = Catalogue(transcript("2. 1,123.45, 120.30", "3. 1123.45. 6", "1 , 123 . 45", "11,123.45"))
        self.assertEqual(search(book, "$1,123.45").hits, {1, 2, 3})
        self.assertEqual(search(book, "120.30").hits, {1})

    def test_amount_does_not_join_table_cells_or_read_markup_numbers(self):
        book = Catalogue(transcript("1 000", "1|000", "1, 000.00", "$1,000.005",
                                    '<table><tr><td rowspan="2">1</td><td>000</td></tr></table>'))
        self.assertEqual(search(book, "HKD 1000.00").hits, {3})
        self.assertFalse(search(book, "2").hits)

    def test_dates_day_first_english_chinese_and_iso(self):
        book = Catalogue(transcript("9/3/2021", "９．３．２０２１", "2021年3月9日", "Sep 3, 2021",
                                    "9th Mar. 2021", "2021-03-09", "March 9, 2021", "29/03/2021",
                                    "9th day of March 2021", "9-Mar-2021", "09/Mar/2021"))
        for term in ("09/03/2021", "2021年03月09日", "9 March 2021", "March 9th, 2021", "2021-03-09"):
            with self.subTest(term=term):
                self.assertEqual(search(book, term).hits, {1, 2, 3, 5, 6, 7, 9, 10, 11})
        self.assertEqual(search(book, "3 September 2021").hits, {4})

    def test_single_digit_day_and_month_and_leap_year_validation(self):
        book = Catalogue(transcript("2020年2月4日", "2020年4月2日", "2020-02-29",
                                    "29/2/2021", "2021年2月29日", "14/2/2020"))
        self.assertEqual(search(book, "4/2/2020").hits, {1})
        self.assertEqual(search(book, "02/04/2020").hits, {2})
        self.assertEqual(search(book, "29/2/2020").hits, {3})
        # An impossible OCR date remains literal, with no inferred equivalents.
        self.assertEqual(search(book, "29/2/2021").hits, {4})

    def test_compact_and_plain_text_have_the_same_hits(self):
        table = "<table>" + "<tr><td>合約</td><td>410.20</td></tr>" * 50 + "</table>"
        source = transcript("first", table, "最後")
        compact, stats = compact_transcript(source)
        self.assertTrue(stats.compact_tables)
        query = '"410.20" or "最後"'
        with patch("pymupdf.open", side_effect=AssertionError("PDF access")):
            result = search(Catalogue(compact), query)
            self.assertEqual(result.summary(), search(Catalogue(source), query).summary())
            self.assertEqual(result.hits, {2, 3})
            self.assertEqual(result.pages, {1, 2, 3})

    def test_chinese_search_alternatives_preserve_literal_phrases(self):
        book = Catalogue(transcript("保留金", "Retention", "甲或乙", "甲", "乙", "甲 或 乙"))
        self.assertEqual(search(book, "保留金 或 retention").hits, {1, 2})
        self.assertEqual(search(book, "「保留金」 或 「retention」").hits, {1, 2})
        self.assertEqual(search(book, "「甲 或 乙」").hits, {3, 6})
        self.assertEqual(search(book, "甲或乙").hits, {3, 6})
        with self.assertRaises(ValueError):
            search(book, "保留金 或")

    def test_query_operators_are_not_regex_or_arbitrary_instructions(self):
        book = Catalogue(transcript("key", "key.*", "yes or no"))
        self.assertEqual(search(book, 'key.*').hits, {2})
        self.assertEqual(search(book, '"yes or no"').hits, {3})
        self.assertFalse(search(book, "absent").pages)
        for query in ("", "Folio Search", "Folio Search\nContext: 1", "OR x", "x OR", "x OR OR y",
                      '""', '"unterminated', '"a" "b"', '"a" b', "*", "foo\nother", "x\nContext: 0\nContext: 1",
                      "x\nContext: -1", "x\nContext: 11", "x\nInclude recovery candidates: maybe",
                      " OR ".join(["x"] * 33), "x"*4097, None):
            with self.subTest(query=query), self.assertRaises(ValueError):
                search(book, query)
        for opts in ({"context": True}, {"context": -1}, {"context": 11}, {"include_candidates": "False"},
                     {"candidates": 123}, {"candidates": INDEX}, {"candidates": "### PDF 1\n\n### PDF 1"}):
            with self.assertRaises(ValueError):
                search(book, "one", **opts)
