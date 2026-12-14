"""Suggest related pages inside a single export. Never transfer their text."""
from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher
import re

import cv2
import numpy as np
import pymupdf as fitz

from .visual import KINDS, render_gray


def _grid(a):
    """Estimate relative row gaps, allowing for missing lines and perspective."""
    h,w = a.shape
    blurred = cv2.GaussianBlur(a,(5,5),1.1)
    bw = cv2.adaptiveThreshold(blurred,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,11)
    lines = cv2.HoughLinesP(bw,1,np.pi/360,threshold=int(w*.235),minLineLength=int(w*.27),maxLineGap=9)
    if lines is None:
        return []
    coords = []
    for x,y,X,Y in lines[:,0].astype(float):
        if abs(Y-y)<abs(X-x)*.12 and .12<y/h<.94:
            coords.append(y+(Y-y)/(X-x)*(w/2-x))
    ys = []
    for y in sorted(coords):
        if not ys or y-ys[-1]>h*.008:
            ys.append(y)
    if len(ys)<12:
        return []
    gaps = np.diff(ys)
    units = np.clip(np.rint(gaps / np.percentile(gaps,32)),1,4).astype(int)
    return units.tolist() if (units>1).sum()>=3 else []


def _matches_grid(a, b):
    # A long run of ordinary rows is weak evidence. Align a distinctive run of
    # double-height rows and check for a nearby extra-tall cell, allowing skew.
    def anchors(gaps):
        return [(m.start(), len(m.group()), max(gaps[m.end():m.end()+4],default=0)>=3)
                for m in re.finditer("2{3,}", "".join(map(str,gaps)))]
    for i,length,tall in anchors(a):
        for j,width,high in anchors(b):
            if abs(i-j)<=2 and length==width and high==tall and abs(len(a)-len(b))<=5:
                return SequenceMatcher(None,a,b,autojunk=False).ratio()
    return 0


def _tokens(text):
    return set(re.findall(r"\b\d{1,2}[-/]\d{1,2}[-/]\d{4}\b|(?<!\w)[A-Z]{1,3}\d{2,4}\b|"
                          r"[\w-]+(?:/[\w-]+){3,}|[\u3400-\u9fff]{2,9}有限公司",text.upper()))


def _signature(gray):
    h,w = gray.shape
    center = gray[h//16:h-h//16,w//16:w-w//16]
    # Remove broad lighting gradients and scanner edges before comparing geometry.
    gray = cv2.resize(center,(96,96),interpolation=cv2.INTER_AREA).astype(np.float32)
    ink = cv2.GaussianBlur(gray,(0,0),5)-gray
    shape = cv2.resize(np.abs(ink),(28,28),interpolation=cv2.INTER_AREA)
    shape -= shape.mean()
    return shape/max(.001,np.linalg.norm(shape))


def suggest(source_pdf, results):
    """Restrict both the index and the links to pages present in this export."""
    targets = {r.pdf_page:r for r in results if r.settings.get("visual",{}).get("kind")
               in ("drawing","form","dark_document","photo_map","handwriting")}
    if not targets:
        return
    check_forms = any(r.settings["visual"]["kind"] in ("dark_document","form") for r in targets.values())
    tokens = {}
    signatures = {}
    grids = {}
    with fitz.open(source_pdf) as doc:
        for r in results:
            if r.error:
                continue
            n = r.pdf_page
            visual = r.settings.get("visual") or {}
            label_text = " ".join(visual.get("labels",[]))
            tokens[n] = _tokens(r.plain_text+" "+label_text)
            if n in targets or len(r.markdown)<300:
                signatures[n] = _signature(render_gray(doc[n-1],240))
            if check_forms and (visual.get("kind") in ("form","dark_document") or (
                    len(r.markdown)<6000 and re.search(r"申[請请]|有限公司|<table|[|].*[|]",r.markdown,re.I))):
                grids[n] = _grid(render_gray(doc[n-1],1024))

    counts = Counter(t for terms in tokens.values() for t in terms)
    keys = list(signatures)
    index = np.array([signatures[p].ravel() for p in keys])
    centers = np.array([signatures[p][5:-5,5:-5].ravel() for p in keys])
    centers /= np.maximum(.001,np.linalg.norm(centers,axis=1,keepdims=True))
    for n,r in targets.items():
        v = r.settings["visual"]
        if v["kind"] == "dark_document" and (grids.get(n) or
                any("有限公司" in t for t in tokens[n])):
            v["kind"] = "form"
            r.warnings = [w.replace(KINDS["dark_document"],KINDS["form"]) for w in r.warnings]
        rankings = {}
        rotations = np.array([np.rot90(signatures[n],k).ravel() for k in range(4)])
        central = rotations.reshape(4,28,28)[:,5:-5,5:-5].reshape(4,-1)
        central /= np.maximum(.001,np.linalg.norm(central,axis=1,keepdims=True))
        scores = np.minimum(index @ rotations.T, centers @ central.T)
        for other,score in zip(keys,scores.max(axis=1)):
            if other != n and score >= .72:
                rankings[other] = float(score)
        if v["kind"] == "form":
            for other,terms in tokens.items():
                if other == n:
                    continue
                common = terms & tokens[n]
                date = any(re.match(r"\d+[-/]",term) for term in common)
                rare = sum(1 for t in common if counts[t]<=12 and not t.endswith("有限公司"))
                if date and (rare>=2 or any(t.endswith("有限公司") for t in common)):
                    rankings[other] = 1 + rare/10
                if grids.get(n) and grids.get(other):
                    a,b = grids[n], grids[other]
                    score = _matches_grid(a,b)
                    if score >= .64:
                        rankings[other] = rankings.get(other,0) + score
        v["similar"] = sorted(rankings,key=rankings.get,reverse=True)[:3]
