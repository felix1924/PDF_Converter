"""Automated unit tests for Folio backend (uses only fictional sample PDF & synthetic fixtures)."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pymupdf as fitz

from backend.checkpoint import CheckpointStore, compute_pdf_binding
from backend.classifier import extract_native_blocks, inspect_page
from backend.engines import (
    _clean_degenerate_symbol_runs,
    _table_html_to_lines,
    has_uncovered_document_ink,
    inverse_rotate_bbox,
)
from backend.exporters import export_case_brief_template, export_markdown, export_searchable_pdf, split_markdown_by_bookmarks
from backend.hardware import build_hardware_profile
from backend.qc import check_vlm_completeness, cross_check_numbers, evaluate_page_qc, needs_high_dpi_recheck
from backend.runner import estimate_robust_page_seconds, parse_page_spec
from backend.schema import LayoutBlock, PageResult, TextLine
from backend.server import DIST_DIR, JobManager, make_handler
from backend.splitter import extract_pdf_pages, inspect_toc, split_pdf_by_bookmarks

SAMPLE_PDF = Path(__file__).resolve().parent.parent / "dist" / "assets" / "sample-bundle.pdf"


def _make_synthetic_scanned_pdf(path: Path, with_hidden_ocr: bool = True, a3: bool = False) -> None:
    """Create a synthetic scanned-image PDF (optionally with defective invisible OCR text)."""
    w, h = (1190, 842) if a3 else (595, 842)
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    # Create a tiny solid PNG stretched across the full page (simulates a scanned image)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), False)
    pix.clear_with(245)
    page.insert_image(page.rect, pixmap=pix)
    if with_hidden_ocr:
        shape = page.new_shape()
        shape.insert_text(fitz.Point(72, 120), "corrupted_old_ocr_layer_xyz", fontname="helv", fontsize=12, render_mode=3)
        shape.commit()
    doc.save(str(path), garbage=3, deflate=True)
    doc.close()


class TestHardwareProfiles(unittest.TestCase):
    def test_high_vram_gpu(self) -> None:
        hw = build_hardware_profile(True, True, "NVIDIA GeForce RTX 4090", "8.9", 24576, 1500, 22500)
        self.assertEqual(hw.tier, "high_vram")
        self.assertEqual(hw.device, "gpu:0")
        self.assertEqual(hw.recommended_mode, "vlm")
        self.assertTrue(hw.vlm_supported)
        self.assertEqual(hw.vlm_dpi, 240)

    def test_standard_vram_rtx3080(self) -> None:
        hw = build_hardware_profile(True, True, "NVIDIA GeForce RTX 3080", "8.6", 10240, 1200, 8800)
        self.assertEqual(hw.tier, "standard_vram")
        self.assertEqual(hw.recommended_mode, "vlm")
        self.assertTrue(hw.vlm_supported)
        self.assertEqual(hw.vlm_dpi, 150)
        self.assertEqual(hw.vlm_max_side, 1600)

    def test_compact_vram_6gb_laptop(self) -> None:
        hw = build_hardware_profile(True, True, "NVIDIA GeForce RTX 4050 Laptop GPU", "8.9", 6144, 1400, 4500)
        self.assertEqual(hw.tier, "compact_vram")
        self.assertEqual(hw.recommended_mode, "vlm")
        self.assertTrue(hw.vlm_supported)
        self.assertEqual(hw.vlm_max_side, 1800)

    def test_low_vram_4gb_laptop(self) -> None:
        hw = build_hardware_profile(True, True, "NVIDIA GeForce RTX 3050 Laptop GPU", "8.6", 4096, 1100, 2800)
        self.assertEqual(hw.tier, "low_vram")
        self.assertEqual(hw.device, "gpu:0")
        self.assertEqual(hw.recommended_mode, "fast")
        self.assertFalse(hw.vlm_supported)

    def test_nvidia_present_but_paddle_cpu_only(self) -> None:
        hw = build_hardware_profile(True, False, "NVIDIA GeForce RTX 4060", "8.9", 8192, 800, 7200)
        self.assertEqual(hw.tier, "cpu_only")
        self.assertEqual(hw.device, "cpu")
        self.assertFalse(hw.cuda_available)
        self.assertEqual(hw.recommended_mode, "fast")

    def test_old_compute_capability_falls_back_to_cpu(self) -> None:
        hw = build_hardware_profile(True, True, "NVIDIA GeForce GTX 970", "5.2", 4096, 500, 3500)
        self.assertEqual(hw.tier, "cpu_only")
        self.assertEqual(hw.device, "cpu")

    def test_no_nvidia_gpu(self) -> None:
        hw = build_hardware_profile(False, False)
        self.assertEqual(hw.tier, "cpu_only")
        self.assertEqual(hw.device, "cpu")
        self.assertFalse(hw.vlm_supported)


class TestClassifierAndCheckpoint(unittest.TestCase):
    def test_sample_bundle_classification(self) -> None:
        with fitz.open(str(SAMPLE_PDF)) as doc:
            p1 = inspect_page(doc[0])
            p2 = inspect_page(doc[1])
            p3 = inspect_page(doc[2])
            self.assertEqual(p1.page_kind, "native_digital")
            self.assertEqual(p2.page_kind, "scan_no_text")
            self.assertEqual(p3.page_kind, "native_digital")
            md1, lines1 = extract_native_blocks(doc[0])
            self.assertIn("Harbour Works", md1)
            self.assertGreater(len(lines1), 3)

    def test_synthetic_hidden_ocr_and_a3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "a3_scan.pdf"
            _make_synthetic_scanned_pdf(pdf_path, with_hidden_ocr=True, a3=True)
            with fitz.open(str(pdf_path)) as doc:
                insp = inspect_page(doc[0])
                self.assertEqual(insp.page_kind, "scan_with_hidden_ocr")
                self.assertTrue(insp.is_large_page)
                self.assertTrue(insp.has_tr3)

    def test_checkpoint_store_and_mismatch_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            binding = compute_pdf_binding(SAMPLE_PDF)
            store = CheckpointStore(tmp_path / "ckpt", binding, "vlm", {"mode": "vlm"})
            pr = PageResult(
                document_id=binding["document_id"], pdf_page=1, pdf_label="1", printed_page=None,
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="native_digital",
                is_large_page=False, engine="paddle_fast_routed", model_version="test", settings={},
                render_width=595, render_height=842, markdown="Hello", plain_text="Hello",
            )
            store.save_page(pr)
            loaded = store.load_page(1)
            self.assertIsNotNone(loaded)
            self.assertTrue(store.is_compatible(loaded, "fast"))
            self.assertFalse(store.is_compatible(loaded, "vlm"))

            # Different PDF must be rejected for the same checkpoint dir
            other_pdf = tmp_path / "other.pdf"
            _make_synthetic_scanned_pdf(other_pdf)
            other_binding = compute_pdf_binding(other_pdf)
            with self.assertRaises(RuntimeError):
                CheckpointStore(tmp_path / "ckpt", other_binding, "vlm", {"mode": "vlm"})


class TestQCAndExporters(unittest.TestCase):
    def test_qc_flags_defects_and_passes_clean_text(self) -> None:
        def _mk(text: str, md: str | None = None, large: bool = False) -> PageResult:
            return PageResult(
                document_id="doc1", pdf_page=1, pdf_label="1", printed_page=None,
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="scan_no_text",
                is_large_page=large, engine="paddleocr_vl", model_version="vlm", settings={},
                render_width=1600, render_height=2200, markdown=md if md is not None else text, plain_text=text,
            )

        clean = _mk("1. The Plaintiff claims HK$1,250,000.00 under the Contract（合約條款及金額）。")
        self.assertEqual(evaluate_page_qc(clean), [])

        bad = _mk("Allowable wastage =.5% UpondicussingwtteenanttheDeenanagreed 须项目费用")
        warns = " ".join(evaluate_page_qc(bad))
        self.assertIn("詞距黏連", warns)
        self.assertIn("異常金額或百分比", warns)
        self.assertIn("簡體字元", warns)

        truncated_a3 = _mk("Header only", md="<table><tr><td>Col</td></tr></table>", large=True)
        self.assertFalse(check_vlm_completeness(truncated_a3))

    def test_table_html_to_markdown(self) -> None:
        html_tbl = (
            "<table><tr><td colspan='3'>Summary Table</td></tr>"
            "<tr><td>Item</td><td>Qty</td><td>Amount</td></tr>"
            "<tr><td>Drainage</td><td>10</td><td>1,200.00</td></tr></table>"
        )
        lines, md = _table_html_to_lines(html_tbl, [100, 100, 900, 400])
        self.assertGreaterEqual(len(lines), 6)
        self.assertIn("**Summary Table**", md)
        self.assertIn("| Drainage | 10 | 1,200.00 |", md)

    def test_lossless_pdf_and_markdown_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_pdf = tmp_path / "scan.pdf"
            _make_synthetic_scanned_pdf(src_pdf, with_hidden_ocr=True)
            binding = compute_pdf_binding(src_pdf)

            pr = PageResult(
                document_id=binding["document_id"], pdf_page=1, pdf_label="1", printed_page="12",
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="scan_with_hidden_ocr",
                is_large_page=False, engine="paddleocr_vl", model_version="vlm", settings={},
                render_width=1190, render_height=1684,
                markdown="1. Delivery confirmed.\n\n收件人：陳美玲 · HK$24,000.00",
                plain_text="1. Delivery confirmed.\n收件人：陳美玲 · HK$24,000.00",
                lines=[
                    TextLine("1. Delivery confirmed.", [100, 160, 700, 200], 0.99, "en"),
                    TextLine("收件人：陳美玲 · HK$24,000.00", [100, 240, 820, 285], 0.98, "mixed"),
                ],
            )

            # Must refuse overwriting source PDF
            with self.assertRaises(ValueError):
                export_searchable_pdf(src_pdf, [pr], src_pdf)

            out_pdf = tmp_path / "scan_searchable.pdf"
            export_searchable_pdf(src_pdf, [pr], out_pdf)
            with fitz.open(str(out_pdf)) as doc:
                self.assertEqual(len(doc[0].get_images(full=True)), 1)
                extracted = doc[0].get_text("text")
                self.assertIn("1. Delivery confirmed.", extracted)
                self.assertIn("陳美玲", extracted)
                self.assertIn("HK$24,000.00", extracted)
                self.assertNotIn("corrupted_old_ocr_layer_xyz", extracted)

            out_md = tmp_path / "scan.md"
            export_markdown(src_pdf, binding, [pr], out_md)
            md_txt = out_md.read_text(encoding="utf-8")
            self.assertIn("<!-- folio-draft-v1 ", md_txt)
            self.assertIn("<!-- folio-pages-end -->", md_txt)
            self.assertIn("Printed page: `12`", md_txt)

    def test_parse_page_spec(self) -> None:
        self.assertEqual(parse_page_spec("1-3, 10, 10, 999", 50), [1, 2, 3, 10])
        self.assertEqual(parse_page_spec(None, 4), [1, 2, 3, 4])

    def test_timing_log_and_outlier_resistant_eta(self) -> None:
        # Honest wall-clock ETA includes slow/watchdog pages so estimates are not overly optimistic
        durs = [7.5, 8.0, 7.2, 8.5, 7.8, 135.0, 8.1, 7.4, 7.9, 8.2]
        est = estimate_robust_page_seconds(durs)
        self.assertGreater(est, 15.0)
        self.assertLess(est, 25.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            binding = compute_pdf_binding(SAMPLE_PDF)
            store = CheckpointStore(tmp_path / "ckpt", binding, "vlm", {"mode": "vlm"})
            for p, dur in [(1, 0.01), (2, 8.4), (3, 142.5)]:
                pr = PageResult(
                    document_id=binding["document_id"], pdf_page=p, pdf_label=str(p), printed_page=None,
                    page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="scan_no_text",
                    is_large_page=(p == 3), engine="paddleocr_vl", model_version="vlm", settings={},
                    render_width=1600, render_height=2200, markdown="x", plain_text="x",
                    duration_s=dur, timings={"render_s": 0.1, "ocr_s": dur - 0.1, "total_s": dur},
                    warnings=["偵測到疑似異常金額或百分比格式（3.177.93），對數前請查原頁。"] if p == 3 else [],
                )
                store.save_page(pr)
                store.log_timing(pr, vram_used_mb=3580, wall_s=dur + 1.0)
            summary = store.summarize_timings(top_n=2)
            self.assertEqual(summary["count"], 3)
            self.assertEqual(summary["slowest"][0]["pdf_page"], 3)
            self.assertEqual(summary["slowest"][0]["timings"]["render_s"], 0.1)
            self.assertAlmostEqual(summary["median_s"], 8.4, places=1)
            flagged = store.summarize_flagged()
            self.assertEqual(flagged["total_flagged"], 1)
            self.assertEqual(flagged["counts"]["amounts"], 1)

    def test_orientation_inverse_bbox_math(self) -> None:
        # Original image 1000x2000; test exact inverse mapping for 90, 180, 270 CW rotations
        w, h = 1000, 2000
        # 180 deg: [rx0,ry0,rx1,ry1] -> [w-rx1, h-ry1, w-rx0, h-ry0]
        self.assertEqual(inverse_rotate_bbox([100, 200, 300, 400], 180, w, h), [700.0, 1600.0, 900.0, 1800.0])
        # 90 CW: x=ry, y=h-rx
        self.assertEqual(inverse_rotate_bbox([100, 200, 300, 400], 90, w, h), [200.0, 1700.0, 400.0, 1900.0])
        # 270 CW: x=w-ry, y=rx
        self.assertEqual(inverse_rotate_bbox([100, 200, 300, 400], 270, w, h), [600.0, 100.0, 800.0, 300.0])

    def test_high_dpi_trigger_and_number_crosscheck(self) -> None:
        pr = PageResult(
            document_id="doc1", pdf_page=30, pdf_label="23", printed_page="23",
            page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="scan_with_hidden_ocr",
            is_large_page=False, engine="paddleocr_vl", model_version="vlm", settings={},
            render_width=1600, render_height=2200,
            markdown="Allowable wastage =.5%, total HK$1,200.00",
            plain_text="Allowable wastage =.5%, total HK$1,200.00",
        )
        self.assertTrue(needs_high_dpi_recheck(pr))
        notes = cross_check_numbers(pr.plain_text, "Allowable wastage = 5%, total HK$1,250.00")
        joined = " ".join(notes)
        self.assertIn("1,250.00", joined)
        self.assertIn("5%", joined)

    def test_toc_split_extract_and_master_toc_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "bundle.pdf"
            doc = fitz.open()
            for i in range(6):
                p = doc.new_page(width=595, height=842)
                p.insert_text(fitz.Point(72, 100), f"Synthetic Page {i + 1}", fontsize=14)
            doc.set_toc([
                [1, "Part I - Pleadings", 1],
                [2, "Writ of Summons", 1],
                [2, "Statement of Claim", 3],
                [1, "Part II - Evidence", 5],
                [2, "Exhibit A", 5],
            ])
            doc.save(str(src))
            doc.close()

            toc = inspect_toc(src)
            self.assertEqual(len(toc), 5)
            self.assertEqual((toc[1].start_page, toc[1].end_page), (1, 2))
            self.assertEqual((toc[2].start_page, toc[2].end_page), (3, 4))
            self.assertEqual((toc[4].start_page, toc[4].end_page), (5, 6))

            # Lossless page-range extraction (for Gemini)
            ext_info = extract_pdf_pages(src, "2, 5-6", tmp_path / "gemini_extract.pdf")
            self.assertEqual(ext_info["pages"], [2, 5, 6])
            with fitz.open(ext_info["output_pdf"]) as edoc:
                self.assertEqual(len(edoc), 3)
                self.assertIn("Synthetic Page 2", edoc[0].get_text())
                self.assertIn("Synthetic Page 6", edoc[2].get_text())

            # Lossless bookmark split (leaf_only skips group headers -> 3 PDFs)
            split_info = split_pdf_by_bookmarks(src, tmp_path / "split_pdfs", max_level=2, leaf_only=True)
            self.assertEqual(split_info["count"], 3)
            self.assertTrue(Path(split_info["index_md"]).exists())

            # Master TOC embedded in Markdown + split Markdown by bookmarks
            binding = compute_pdf_binding(src)
            results = [
                PageResult(
                    document_id=binding["document_id"], pdf_page=i, pdf_label=str(i), printed_page=None,
                    page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="native_digital",
                    is_large_page=False, engine="native_pymupdf", model_version="test", settings={},
                    render_width=595, render_height=842, markdown=f"Body {i}", plain_text=f"Body {i}",
                )
                for i in range(1, 7)
            ]
            out_md = export_markdown(src, binding, results, tmp_path / "bundle.md")
            md_txt = out_md.read_text(encoding="utf-8")
            self.assertIn("## 文件總目錄（依原 PDF 書籤）", md_txt)
            self.assertIn("Statement of Claim", md_txt)
            self.assertIn("[3–4](#pdf-3)", md_txt)

            md_split = split_markdown_by_bookmarks(src, binding, results, tmp_path / "split_md")
            self.assertEqual(md_split["count"], 3)


class TestServerHealth(unittest.TestCase):
    def test_health_endpoint_reports_hardware_profile_and_reloads_saved_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Simulate a persisted checkpoint on disk before server starts
            binding = compute_pdf_binding(SAMPLE_PDF)
            job_out = tmp_path / binding["document_id"]
            store = CheckpointStore(job_out / "_checkpoint" / binding["document_id"], binding, "vlm", {"mode": "vlm"})
            store.save_page(PageResult(
                document_id=binding["document_id"], pdf_page=1, pdf_label="1", printed_page=None,
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="native_digital",
                is_large_page=False, engine="native_pymupdf", model_version="test", settings={},
                render_width=595, render_height=842, markdown="Page 1", plain_text="Page 1",
            ))

            # Fresh JobManager must reload the persisted job automatically
            manager = JobManager(tmp_path)
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(manager, DIST_DIR))
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=10) as r:
                    data = json.loads(r.read().decode("utf-8"))
                self.assertTrue(data["ok"])
                self.assertIn("hardware", data)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs", timeout=10) as r:
                    jobs_data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(jobs_data["jobs"]), 1)
                jid = jobs_data["jobs"][0]["job_id"]
                self.assertEqual(jobs_data["jobs"][0]["completed"], 1)
                self.assertEqual(jobs_data["jobs"][0]["total_target"], 3)

                # Test lossless extract-pdf endpoint for Gemini
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/jobs/{jid}/extract-pdf",
                    data=json.dumps({"pages": "1, 3"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as r:
                    pdf_bytes = r.read()
                with fitz.open(stream=pdf_bytes, filetype="pdf") as edoc:
                    self.assertEqual(len(edoc), 2)

                # Test live /timings and /flagged endpoints
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs/{jid}/timings", timeout=10) as r:
                    tinfo = json.loads(r.read().decode("utf-8"))
                self.assertEqual(tinfo["count"], 1)
                self.assertEqual(len(tinfo["slowest"]), 1)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs/{jid}/flagged", timeout=10) as r:
                    finfo = json.loads(r.read().decode("utf-8"))
                self.assertEqual(finfo["total_flagged"], 0)

                # Test /api/settings custom output folder persistence
                custom_out = tmp_path / "clean_case_folder"
                sreq = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/settings",
                    data=json.dumps({"output_dir": str(custom_out)}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(sreq, timeout=10) as r:
                    sinfo = json.loads(r.read().decode("utf-8"))
                self.assertTrue(sinfo["ok"])
                self.assertEqual(Path(sinfo["output_dir"]).resolve(), custom_out.resolve())
                self.assertTrue(custom_out.exists())
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_custom_output_dir_keeps_checkpoints_internal_and_reloads_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            jobs_root = tmp_path / "internal_jobs"
            case_dir = tmp_path / "My_Case_Deliverables"
            manager = JobManager(jobs_root)
            manager.set_saved_output_dir(str(case_dir))

            binding = compute_pdf_binding(SAMPLE_PDF)
            doc_id = binding["document_id"]
            export_dir = manager.resolve_export_dir(doc_id)
            ckpt_dir = manager.internal_checkpoint_dir(doc_id)
            self.assertEqual(export_dir, case_dir.resolve())
            self.assertFalse((case_dir / "_checkpoint").exists())

            store = CheckpointStore(ckpt_dir, binding, "vlm", {"mode": "vlm", "export_dir": str(export_dir)})
            store.save_page(PageResult(
                document_id=doc_id, pdf_page=1, pdf_label="1", printed_page=None,
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="native_digital",
                is_large_page=False, engine="native_pymupdf", model_version="test", settings={},
                render_width=595, render_height=842, markdown="Hello", plain_text="Hello",
            ))

            # Reload in a fresh JobManager -> output_dir points to case_dir, checkpoint stays internal
            reloaded = JobManager(jobs_root)
            job = reloaded.get(doc_id)
            self.assertIsNotNone(job)
            assert job is not None
            self.assertEqual(job.output_dir.resolve(), case_dir.resolve())
            self.assertEqual(job.resolved_checkpoint_dir().resolve(), ckpt_dir.resolve())
            self.assertFalse((case_dir / "_checkpoint").exists())


class TestV04QualityFixes(unittest.TestCase):
    def test_degenerate_symbol_run_filter_strips_punch_hole_boxes(self) -> None:
        self.assertEqual(_clean_degenerate_symbol_runs("☐" * 1366), "")
        self.assertEqual(_clean_degenerate_symbol_runs("Clause 1.2 --- HK$1,000.00"), "Clause 1.2 --- HK$1,000.00")
        self.assertEqual(_clean_degenerate_symbol_runs("Header " + ("☐" * 25) + " Footer"), "Header  Footer")

    def test_uncovered_document_ink_separates_missed_invoice_from_photo_and_blank(self) -> None:
        # 1. Synthetic missed handwritten invoice: bright white paper with 15% dark ink strokes, only tiny top header boxed
        inv = np.full((600, 420, 3), 245, dtype=np.uint8)
        inv[140:540:6, 40:380] = 60  # dark ruled lines / handwriting (~15% ink)
        header_block = [LayoutBlock(label="doc_title", content="INVOICE", bbox=[40, 20, 240, 60])]
        self.assertTrue(has_uncovered_document_ink(inv, header_block, "### INVOICE"))

        # 2. WhatsApp site photo: large photo already claimed by 'image' block -> must NOT trigger
        wa = np.full((600, 420, 3), 248, dtype=np.uint8)
        wa[100:500, 60:360] = 50
        photo_blocks = [LayoutBlock(label="image", content="", bbox=[60, 100, 360, 500])]
        self.assertFalse(has_uncovered_document_ink(wa, photo_blocks, ""))

        # 3. Dark full-page photo (unclaimed) -> low bright ratio -> must NOT trigger
        dark_photo = np.full((600, 420, 3), 45, dtype=np.uint8)
        self.assertFalse(has_uncovered_document_ink(dark_photo, [], ""))

        # 4. Blank / sparse divider page -> low ink -> must NOT trigger
        blank = np.full((600, 420, 3), 250, dtype=np.uint8)
        self.assertFalse(has_uncovered_document_ink(blank, header_block, "See attached"))

        # 5. Normal page with substantial extracted markdown -> must NOT trigger
        self.assertFalse(has_uncovered_document_ink(inv, header_block, "Normal text " * 20))

    def test_zero_line_scan_with_hidden_ocr_still_strips_old_garbage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "drawing_scan.pdf"
            out = tmp_path / "drawing_searchable.pdf"
            _make_synthetic_scanned_pdf(src, with_hidden_ocr=True, a3=False)

            empty_drawing = PageResult(
                document_id="doc_draw", pdf_page=1, pdf_label="1", printed_page=None,
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="scan_with_hidden_ocr",
                is_large_page=False, engine="paddleocr_vl", model_version="vlm", settings={},
                render_width=1200, render_height=1697, markdown="", plain_text="", lines=[],
            )
            export_searchable_pdf(src, [empty_drawing], out)
            with fitz.open(out) as doc:
                txt = doc[0].get_text("text")
            self.assertNotIn("corrupted_old_ocr_layer_xyz", txt)

    def test_checkpoint_accepts_invoice_ink_recovery_and_categorizes_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            binding = compute_pdf_binding(SAMPLE_PDF)
            store = CheckpointStore(tmp_path / "ckpt", binding, "vlm", {"mode": "vlm"})
            rec_page = PageResult(
                document_id=binding["document_id"], pdf_page=1, pdf_label="327", printed_page=None,
                page_width_pt=595, page_height_pt=842, page_rotation=0, page_kind="scan_with_hidden_ocr",
                is_large_page=False, engine="paddle_fast_routed", model_version="fast",
                settings={"invoice_ink_recovery": True}, render_width=1600, render_height=2200,
                markdown="INVOICE No. 12345", plain_text="INVOICE No. 12345",
                warnings=["此頁疑為手寫發票／單據或特殊表格（主版面引擎遺漏大面積墨跡），已自動改用高解析度逐行引擎補讀；手寫金額與項目請核對原頁。"],
            )
            store.save_page(rec_page)
            self.assertTrue(store.is_compatible(rec_page, "vlm"))
            flagged = store.summarize_flagged()
            self.assertEqual(flagged["counts"]["invoice_recovery"], 1)

    def test_case_brief_template_export_and_never_overwrites_user_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            binding = compute_pdf_binding(SAMPLE_PDF)
            out_brief = tmp_path / "Sample - Case Brief (AI Ground Rules).md"
            export_case_brief_template(SAMPLE_PDF, binding, [], out_brief, md_filename="Sample - Folio.md")
            self.assertTrue(out_brief.exists())
            text = out_brief.read_text(encoding="utf-8")
            self.assertIn("Folio Extract Pages:", text)
            self.assertIn("Sample - Folio.md", text)

            # Simulate barrister editing the brief — re-export must NOT overwrite user notes
            out_brief.write_text("# My Custom Case Notes\n", encoding="utf-8")
            export_case_brief_template(SAMPLE_PDF, binding, [], out_brief, md_filename="Sample - Folio.md")
            self.assertEqual(out_brief.read_text(encoding="utf-8"), "# My Custom Case Notes\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
