"""Exercise the local delivery pipeline with a fictional transcript and handover."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from backend import delivery
from backend.budget import count_tokens


INDEX = "### PDF 4\n\n    compensation ReadingFour\n\n### PDF 7\n\n    ConfidentialReading"


def fixture():
    sections = [
        "# Folio 0.15.0 · AI 閱卷指引", "原 PDF 共 7 頁。",
        "原 PDF SHA-256 為 \x60" + "a" * 64 + "\x60。", "## 工作謄本",
        "## 原卷書籤\n\n- [PDF 1](#pdf-1)　Statement of Claim\n"
        "- [PDF 3](#pdf-3)　Consent order\n- [PDF 6](#pdf-6)　Invoice\n"
        "- [PDF 7](#pdf-7)　ConfidentialTitle",
    ]
    for n, text in enumerate(("FirstPage", "SecondPage", "Compensation ThirdPage", "FourthPage",
                              "FifthPage", "SixthPage", "ConfidentialBody"), 1):
        priority = "P1" if n <= 5 else "P2"
        image = f" · 03 Source pages 001.pdf p.{n}" if priority == "P1" else ""
        sections.append(f'<a id="pdf-{n}"></a>\n\n## PDF {n} · A-{n} · {priority}\n\n'
                        f'> 待核{image}\n\n{text}\n\n' + "行項目 ABC 123.00 " * 50)
    return "\n\n".join(sections)


def physical(text):
    return [int(n) for n in re.findall(r"^## PDF (\d+) ·", text, re.M)]


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.text = fixture()
        self.bundle = delivery.Bundle(self.text, INDEX)

    def test_receipt_requires_same_transcript_and_recovery_index(self):
        fields = {"pages": "1-4", "receipt": {"key": self.bundle.key, "pages": "1–2,6"}}
        normalized = delivery.Bundle("\ufeff" + self.text.replace("\n", "\r\n"), INDEX)
        self.assertEqual(normalized.prepare(fields)["remaining"], "3–4")
        for other in (delivery.Bundle(self.text.replace("FirstPage", "Changed"), INDEX),
                      delivery.Bundle(self.text, INDEX + "\n    Another reading"),
                      delivery.Bundle(self.text)):
            self.assertEqual(other.book.sha256, self.bundle.book.sha256)
            with self.assertRaises(ValueError):
                other.prepare(fields)
        for invalid in (None, "1", {}, {"key": self.bundle.key, "pages": "1,8"},
                        {"key": self.bundle.key, "pages": 1}):
            with self.subTest(receipt=invalid), self.assertRaises(ValueError):
                self.bundle.prepare({"pages": "1-4", "receipt": invalid})

    def test_incremental_text_never_suppresses_requested_images(self):
        receipt = json.loads(json.dumps({"key": self.bundle.listing()["key"], "pages": "2,4–5,7"}))
        result = self.bundle.prepare({"pages": "1-6", "receipt": receipt})
        self.assertEqual(result["omitted"], "2, 4–5")
        self.assertEqual(result["remaining"], "1, 3, 6")
        self.assertEqual(result["images"]["pages"], "1–5")
        self.assertEqual(result["images"]["missing"], "6")
        self.assertEqual(physical(result["texts"][0]), [1, 3, 6])
        self.assertNotIn("SecondPage", result["texts"][0])
        self.assertEqual(self.bundle.prepare({"pages": "1-6"})["remaining"], "1–6")

    def test_no_selection_no_matches_and_fully_sent_do_not_export(self):
        with self.assertRaises(ValueError):
            self.bundle.prepare({})
        empty = self.bundle.prepare({"query": "UnseenTerm"})
        sent = self.bundle.prepare({"pages": "3", "receipt": {"key": self.bundle.key, "pages": "1-5"}})
        self.assertEqual(empty["count"], 0)
        self.assertEqual(sent["images"]["pages"], "3")
        for result in (empty, sent):
            self.assertEqual(result["texts"], [])
            self.assertIsNone(result["budget"])
            with self.assertRaises(ValueError):
                delivery.export_parts(result)

    def test_union_search_manual_and_category_with_omitted_candidate(self):
        fields = {"query": 'Folio Search\n"compensation"\nContext: 0\nInclude recovery candidates: Yes',
                  "ids": ["D001"], "pages": "1,3", "categories": ["accounts"]}
        result = self.bundle.prepare(fields)
        self.assertEqual(result["search"]["candidate_only"], "4")
        self.assertEqual(physical(result["texts"][0]), [1, 2, 3, 4, 6])
        self.assertIn("ReadingFour", result["texts"][0])
        self.assertNotIn("Confidential", result["texts"][0])
        fields["receipt"] = {"key": self.bundle.key, "pages": "1-2,4"}
        result = self.bundle.prepare(fields)
        self.assertEqual(physical(result["texts"][0]), [3, 6])
        self.assertNotIn("ReadingFour", result["texts"][0])
        self.assertNotIn("FourthPage", result["texts"][0])
        self.assertNotIn("Confidential", result["texts"][0])
        self.assertEqual(count_tokens(result["texts"][0]), result["budget"]["tokens"])


class DeliveryCliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.md = self.folder / "AI Transcript.md"
        self.md.write_text(fixture(), encoding="utf8")
        self.archive = self.folder / "Handover.zip"
        manifest = {"folio_version": "0.15.0", "sha256": "a" * 64, "page_count": 7,
                    "labels": [f"A-{n}" for n in range(1, 8)]}
        with ZipFile(self.archive, "w") as z:
            z.writestr("02 Transcript.md", fixture())
            z.writestr("04 Verification index.md", INDEX)
            z.writestr("05 Source.json", json.dumps(manifest))

    def cli(self, *args, error=False):
        stdout, stderr = StringIO(), StringIO()
        argv = ["backend.delivery", *map(str, args)]
        with patch.object(sys, "argv", argv), redirect_stdout(stdout), redirect_stderr(stderr):
            if error:
                with self.assertRaises(SystemExit) as exc:
                    delivery.main()
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("error:", stderr.getvalue())
            else:
                delivery.main()
        return stdout.getvalue()

    def test_cumulative_receipt_round_trip_and_explicit_reuse(self):
        first, second = self.folder / "first.json", self.folder / "second.json"
        self.cli(self.md, self.folder / "one", "--docs", "d001", "--receipt", first)
        self.cli(self.md, self.folder / "two", "--pages", "2-3", "--sent", first, "--receipt", second)
        self.assertEqual(physical((self.folder / "two.md").read_text("utf8")), [3])
        receipt = json.loads(second.read_text("utf8"))
        self.assertEqual(receipt, {"key": delivery.Bundle(fixture()).key, "pages": "1–3"})
        self.assertEqual(json.loads(first.read_text("utf8"))["pages"], "1–2")
        pasted = delivery.Bundle(fixture()).prepare({"receipt": receipt, "pages": "1,3,5"})
        self.assertEqual(physical(pasted["texts"][0]), [5])
        self.cli(self.md, self.folder / "two", "--pages", "2-3")
        self.assertEqual(physical((self.folder / "two (v2).md").read_text("utf8")), [2, 3])
        self.assertEqual(physical((self.folder / "two.md").read_text("utf8")), [3])

    def test_archive_search_opt_out_and_no_irrelevant_material(self):
        request = "Folio Search\ncompensation\nContext: 0\nInclude recovery candidates: Yes"
        for name, flags, expected in [("both", (), [3, 4]), ("primary", ("--no-candidates",), [3])]:
            destination = self.folder / (name + ".md")
            self.cli(self.archive, destination, "--search", request, *flags)
            text = destination.read_text("utf8")
            self.assertEqual(physical(text), expected)
            self.assertEqual("ReadingFour" in text, not flags)
            self.assertNotIn("Confidential", text)
            self.assertNotIn("FifthPage", text)

    def test_budget_creates_ordered_zip_with_only_requested_pages(self):
        selected = [1, 3, 6]
        book = delivery.Bundle(fixture()).book
        limit = max(count_tokens(book.excerpt(pages=str(n))) for n in selected)
        receipt = self.folder / "record.json"
        self.cli(self.md, self.folder / "parts.md", "--pages", "6,1,3", "--limit", limit, "--receipt", receipt)
        self.assertFalse((self.folder / "parts.md").exists())
        with ZipFile(self.folder / "parts.zip") as z:
            self.assertEqual(z.namelist(), [f"{i:03d} of 003.md" for i in range(1, 4)])
            for n, file in zip(selected, z.namelist()):
                text = z.read(file).decode("utf8")
                self.assertEqual(physical(text), [n])
                self.assertLessEqual(count_tokens(text), limit)
                self.assertNotIn("Confidential", text)
        self.assertEqual(json.loads(receipt.read_text("utf8"))["pages"], "1, 3, 6")

    def test_invalid_cli_requests_leave_no_output(self):
        destination = self.folder / "nothing"
        sent = self.folder / "sent.json"
        sent.write_text(json.dumps({"key": delivery.Bundle(fixture()).key, "pages": "1-3"}))
        original = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        for source, args in [(self.md, []), (self.md, ["--search", "noResults"]),
                             (self.md, ["--pages", "0"]), (self.md, ["--pages", "1", "--limit", "0"]),
                             (self.md, ["--pages", "1", "--sent", sent]),
                             (self.archive, ["--pages", "4", "--sent", sent]),
                             (self.md, ["--images", "--pages", "1"]),
                             (self.archive, ["--images", "--pages", "1", "--sent", sent])]:
            with self.subTest(args=args):
                self.cli(source, destination, *args, error=True)
                self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, original)
