"""Synthetic image tests. No bundle data or Paddle models are required."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pymupdf as fitz

from backend.checkpoint import compute_pdf_binding
from backend.exporters import export_markdown
from backend.schema import PageResult, LayoutBlock
from backend.similarity import _matches_grid, suggest
from backend.visual import (
    Reading, classify, inspect_image, interpret, attach_visual, needs_visual,
    upright, visual_markdown, recover_visual,
)


def sample(n=1):
    return PageResult("example",n,str(n),None,500,420,0,"scan_no_text",False,
                      "paddleocr_vl","model",{},500,420,"","")


class VisualTest(unittest.TestCase):
    def test_empty_and_partial_images(self):
        page = sample()
        self.assertTrue(needs_visual(page))
        page.markdown = "Section B"
        self.assertFalse(needs_visual(page))
        page.blocks = [LayoutBlock("figure","",[5,10,445,419])]
        self.assertTrue(needs_visual(page))
        page.settings["screenshot_checked"] = True
        self.assertFalse(needs_visual(page))

    def test_no_ocr_for_page_number_only(self):
        with fitz.open() as doc:
            p = doc.new_page()
            p.insert_text((530,25),"903")
            engine = Mock()
            self.assertEqual(inspect_image(p,engine)["kind"], "blank")
            engine.ensure_loaded.assert_not_called()

    def test_handwriting_contrast_route(self):
        noisy = np.full((850,600),120,np.uint8)
        cv2.putText(noisy,"notes",(160,240),cv2.FONT_HERSHEY_SIMPLEX,1,75,2)
        self.assertEqual(classify(noisy),"handwriting")

    def test_partial_stroke_is_not_an_automatic_correction(self):
        image = np.full((180,700),255,np.uint8)
        line = "A:12.33mPD+12.98mPD"
        cv2.putText(image,line,(10,80),cv2.FONT_HERSHEY_SIMPLEX,1,0,2)
        cv2.line(image,(62,70),(218,71),0,2)
        raw = dict(kind="drawing",angle=0,readings=[dict(text=line,box=[10,50,420,90],score=.97,region="overview")])
        result = interpret(image,raw)
        self.assertEqual(result["edits"][0]["candidates"],["12.33mPD","+12.98mPD"])
        self.assertFalse(result["labels"])
        self.assertIn("刪改範圍待核",visual_markdown(result))

    def test_struck_and_adjacent_boxes(self):
        image = np.full((200,700),255,np.uint8)
        for x,txt in [(10,"+12.33"),(260,"+12.98")]:
            cv2.putText(image,txt,(x,80),cv2.FONT_HERSHEY_SIMPLEX,1.25,0,2)
        raw = dict(kind="drawing",angle=0,readings=[
            dict(text=t,box=[x,47,x+170,86],score=.96,region="tile1")
            for t,x in [("C.L.+12.33",10),("C.L.+12.98",260)]])
        self.assertFalse(interpret(image,raw)["edits"])
        cv2.line(image,(10,65),(180,69),0,2)
        result = interpret(image,raw)
        self.assertEqual(result["edits"][0]["adjacent"],"C.L.+12.98")
        page = sample()
        attach_visual(page,result)
        self.assertFalse(page.markdown)
        self.assertFalse(page.lines)
        self.assertFalse(needs_visual(page))

    def test_rotation_votes(self):
        self.assertEqual(upright(90,[Reading("LEVEL",.9,[0,0,220,30],"overview")]),0)
        self.assertEqual(upright(90,[Reading("LEVEL",.9,[0,0,30,220],"overview")]),90)

    def test_fallback_keeps_original(self):
        r = sample()
        r.plain_text = "Header"
        bad = Mock()
        bad.get_pixmap.side_effect = RuntimeError("fixture")
        recover_visual(bad,r,None)
        self.assertEqual(r.plain_text,"Header")
        self.assertIn("補讀失敗",r.warnings[-1])

    def test_related_pages_not_merged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"sample.pdf"
            with fitz.open() as doc:
                for i in range(3):
                    p = doc.new_page()
                    p.draw_rect(fitz.Rect(90,100,240,460),width=5)
                    p.insert_text((56,260),"Independent test",fontsize=27)
                doc.save(path)
            pages = [sample(1),sample(3)]
            pages[1].markdown = "Original comparison text"
            attach_visual(pages[0],dict(kind="drawing",angle=90,labels=["ABC123"],edits=[],similar=[]))
            suggest(path,pages)
            self.assertEqual(pages[0].settings["visual"]["similar"],[3])
            md = export_markdown(path,compute_pdf_binding(path),pages,Path(folder)/"partial.md")
            text = md.read_text(encoding="utf8")
            self.assertIn("[PDF 3](#pdf-3)",text)
            self.assertEqual(text.count("Original comparison text"),1)
            self.assertNotIn("[PDF 2]",text)

    def test_grid_without_distinctive_rows_is_weak(self):
        self.assertFalse(_matches_grid([1]*18,[1]*18))
        a = [1]*5+[2]*4+[1,4,2,1]
        self.assertGreater(_matches_grid(a,[1]+a),.85)
