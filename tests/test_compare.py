"""Edition comparison should not need a PDF, another OCR pass or network I/O."""
import json
import unittest

from backend.compact import compact_transcript
from backend.compare import compare_versions
from backend.delivery import Bundle


def make(pages, source="a", candidates=None, bookmark=""):
    blocks = ["# Folio 0.25.0", f"原 PDF 共 {len(pages)} 頁。",
              "原 PDF SHA-256 為 \x60" + source * 64 + "\x60。", "## 工作謄本"]
    if bookmark:
        blocks.append("## 原卷書籤\n\n- [PDF 1](#pdf-1)　" + bookmark)
    for n, (label, text) in enumerate(pages, 1):
        blocks.append(f'<a id="pdf-{n}"></a>\n\n## PDF {n} · {label} · P2\n\n> 日期\n\n{text}')
    return Bundle("\n\n".join(blocks), candidates)


class CompareTests(unittest.TestCase):
    def test_retranscription_same_source_by_position_and_separate_index(self):
        old = make([("A/1", "The sum is 12.50"), ("A/2", "The sum is 12.51")], candidates="OLD")
        new = make([("A/1", "The sum is 12.51"), ("A/2", "The sum is 12.50")], candidates="NEW")
        result = compare_versions(new, old)
        self.assertTrue(result["fixed"])
        self.assertTrue(result["index_changed"])
        self.assertEqual(result["counts"]["changed"], 2)
        self.assertEqual(result["pages"], "1–2")
        self.assertEqual(result["rows"][0]["snippets"], ["The sum is 12.50", "The sum is 12.51"])
        self.assertEqual(result["current"]["key"], new.key)
        self.assertEqual(result["previous"]["key"], old.key)
        self.assertNotIn("OLD", json.dumps(result))

    def test_new_cover_shifted_text_changed_gap_and_deletion(self):
        old = make([("A/1", "Alpha"), ("A/2", "價款 1,400.00"), ("A/3", "Beta"), ("A/4", "Removed")])
        new = make([("B/1", "Cover"), ("B/2", "Alpha"), ("B/3", "價款 1,500.00"), ("B/4", "Beta")], "b")
        result = compare_versions(new, old)
        self.assertEqual(result["pages"], "1, 3")
        self.assertEqual([r["kind"] for r in result["rows"]], ["added", "moved", "changed", "moved", "removed"])
        changed = result["rows"][2]
        self.assertEqual(changed["basis"], "position")
        self.assertEqual(changed["previous"]["label"], "A/2")
        self.assertEqual(changed["current"]["pdf"], 3)
        self.assertEqual(result["rows"][-1]["snippets"], ["Removed", ""])
        self.assertNotIn("Alpha", json.dumps(result))
        self.assertEqual(new.prepare({"pages": result["pages"]})["count"], 2)

    def test_metadata_and_unavailable_pages_never_count_as_same_text(self):
        old = make([("C", "Text"), ("D", "[No transcribed text]"), ("E", "〔近空白頁〕"), ("F", "Readable")])
        new = make([("A", "Text"), ("D", "〔沒有可用正文〕"), ("E", "Readable"), ("F", "〔未能辨認〕")],
                   bookmark="Client instructions from defendant")
        new = Bundle(new.transcript.replace(" · P2", " · P1").replace("> 日期", "> 須看原圖"))
        result = compare_versions(new, old)
        self.assertEqual(result["counts"]["metadata"], 1)
        self.assertEqual(result["rows"][0]["fields"], ["label", "priority", "note", "section"])
        self.assertTrue(result["rows"][0]["current"]["instructions"])
        self.assertEqual(result["counts"]["review"], 3)
        self.assertEqual(result["review"], "2, 4")
        self.assertEqual(result["previous_review"], "2–3")
        self.assertEqual(result["pages"], "3")

    def test_duplicate_and_reordered_pages_use_each_occurrence_once(self):
        old = make([("1", "A"), ("2", "X"), ("3", "Y"), ("4", "A")])
        new = make([("4", "A"), ("3", "Y"), ("2", "X")], "b")
        result = compare_versions(new, old)
        self.assertEqual(result["previous_duplicates"], "1, 4")
        self.assertEqual(result["pages"], "")
        self.assertEqual([r["previous"]["pdf"] for r in result["rows"]], [4, 3, 2, 1])
        self.assertTrue(result["rows"][0]["previous"]["duplicate"])
        self.assertEqual(result["rows"][-1]["kind"], "removed")
        reverse = compare_versions(old, new)
        self.assertEqual(reverse["pages"], "1")
        self.assertEqual(reverse["duplicates"], "1, 4")

    def test_no_anchors_unique_label_only_and_bounded_snippets(self):
        old = make([("A", "x" * 100000), ("B", "before"), ("B", "other")])
        new = make([("A", "y" * 100000), ("B", "after")], "b")
        result = compare_versions(new, old)
        self.assertEqual(result["rows"][0]["basis"], "label")
        self.assertEqual(result["counts"]["removed"], 2)
        self.assertEqual(result["counts"]["added"], 1)
        self.assertLess(len(json.dumps(result)), 4500)

    def test_compact_tables_and_trailing_newline(self):
        body = "\n\n".join(["<table><tr><td>Note</td><td>1.10</td></tr></table>"] * 90)
        old = make([("A", body)])
        compact, stats = compact_transcript(old.transcript)
        self.assertGreater(stats.compact_tables, 0)
        result = compare_versions(Bundle(compact), Bundle(old.transcript + "\n"))
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["counts"]["same"], 1)

    def test_size_guard_before_alignment(self):
        bundle = make([("1", "text")])
        bundle.book.total = 20001
        with self.assertRaisesRegex(ValueError, "40,000"):
            compare_versions(bundle, bundle)
