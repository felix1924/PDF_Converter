"""Local OCR for image-dominated pages. All boxes stay in source-render coordinates."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
import time

import cv2
import numpy as np
import pymupdf as fitz

from .engines import inverse_rotate_bbox, rotate_image_cw
from .qc import missing_body
from .schema import PageResult, TextLine


@dataclass
class Reading:
    text: str
    score: float
    box: list[float]
    region: str


def needs_visual(result: PageResult) -> bool:
    if (result.error or result.engine == "native_pymupdf" or result.settings.get("visual")
            or result.settings.get("screenshot_checked")):
        return False
    if missing_body(result):
        return True
    area = max(1, result.render_width * result.render_height)
    return len(result.markdown.strip()) < 90 and any(
        b.label in ("image", "figure") and
        (b.bbox[2]-b.bbox[0]) * (b.bbox[3]-b.bbox[1]) > .42 * area for b in result.blocks)


def render_gray(page, limit=3508):
    scale = min(300 / 72, limit / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)


def classify(gray):
    scale = 850 / max(gray.shape)
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = small.shape
    body = small[h//12:h-h//12, w//12:w-w//12]
    if (body < 200).mean() < .0002:
        return "blank"
    if (body < 185).mean() < .38:
        return "drawing"
    core = small[h//6:h-h//6, w//4:w-w//4]
    blurred = cv2.GaussianBlur(core, (7, 7), 2)
    contrast = blurred.std()
    detail = cv2.subtract(cv2.GaussianBlur(blurred, (21, 21), 6), blurred).mean()
    if contrast < 19 and detail < 1.8:
        return "handwriting"
    if contrast > 35 and detail > 3.5:
        return "photo_map"
    return "dark_document"


def strike_through(image, box, partial=False):
    """Look for a nearly continuous horizontal stroke through the middle of a text box."""
    x, y, right, bottom = map(round, box)
    patch = image[max(0,y):bottom, max(0,x):right]
    h, w = patch.shape
    if w < 32 or h < 9 or w < 2*h:
        return False
    binary = cv2.threshold(patch, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
    if min(binary[:h//3].mean(), binary[-h//3:].mean()) < 6 or binary.mean() > 110:
        return False
    fraction = .23 if partial else .67
    lines = cv2.HoughLinesP(binary, 1, np.pi/720, threshold=max(22,w//8),
                            minLineLength=w*.22, maxLineGap=max(3,w*.008))
    return lines is not None and any(
        .30*h <= (a+b)/2 <= .72*h and abs(a-b) < .34*h and abs(x2-x1) >= w*fraction
        for x1,a,x2,b in lines[:,0].astype(float)
    )


def _read(fast, gray, angle, roi, name, limit=1440, *, cells=False):
    h, w = gray.shape
    rotated = rotate_image_cw(gray, angle)
    rh, rw = rotated.shape
    x, y, right, bottom = [round(c*d) for c,d in zip(roi, (rw,rh,rw,rh))]
    crop = rotated[y:bottom, x:right]
    scale = min(1.6, limit / max(crop.shape))
    small = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    try:
        data = fast._cjk_ocr.predict(
            input=cv2.cvtColor(small, cv2.COLOR_GRAY2BGR), text_det_limit_type="max",
            text_det_limit_side_len=limit, text_det_thresh=.20, text_det_box_thresh=.40,
        )[0].json
        data = data.get("res", data)
    finally:
        fast._clear_vram()
    readings = []
    for t, score, bbox in zip(data["rec_texts"], data["rec_scores"], data["rec_boxes"]):
        t = " ".join(t.split())
        if score < .70 or len(re.findall(r"\w", t)) < (1 if cells else 2):
            continue
        rbox = [v/scale + offset for v,offset in zip(bbox, (x,y,x,y))]
        orig = inverse_rotate_bbox(rbox, angle, w, h)
        if not cells and (orig[1] < .065*h or orig[3] > .95*h) and re.fullmatch(r"[\d./ -]+", t):
            continue
        readings.append(Reading(t, round(float(score), 4), orig, name))
    return readings


def _quality(lines):
    return sum((l.score-.72)*min(18,len(l.text)) for l in lines
               if l.score >= .8 and re.search(r"[A-Za-z\u3400-\u9fff]",l.text))


def upright(angle, readings):
    # Paddle also recognizes tall crops by implicitly turning them counterclockwise.
    votes = 0
    for line in readings:
        if line.score < .82 or len(line.text) < 4:
            continue
        x, y, right, bottom = line.box
        w, h = right-x, bottom-y
        if angle % 180:
            w, h = h, w
        if max(w,h) > 2*min(w,h):
            votes += 1 if h > w else -1
    return (angle - 90) % 360 if votes > 0 else angle


def inspect_image(page, fast):
    gray = render_gray(page)
    kind = classify(gray)
    w, h = gray.shape[::-1]
    info = dict(kind=kind, width=w, height=h, angle=0, scores={}, readings=[])
    if kind == "blank":
        return info
    fast.ensure_loaded()
    full = (0, 0, 1, 1)
    if kind in ("handwriting","dark_document"):
        blurred = cv2.GaussianBlur(gray,(0,0),1.8)
        background = cv2.GaussianBlur(blurred,(0,0),13)
        enhanced = cv2.addWeighted(blurred,3,background,-3,184)
        if kind == "handwriting":
            reverse = cv2.addWeighted(blurred,-3,background,3,184)
            lines = []
            for image, name in [(enhanced,"contrast"),(reverse,"reverse")]:
                for y0, y1 in ((.07,.55),(.45,.94)):
                    lines += _read(fast,image,0,(.10,y0,.91,y1),name)
            info["readings"] = [asdict(l) for l in lines]
            return info
        gray = blurred
    probes = {}
    for angle in (0,90,270,180):
        probes[angle] = _read(fast, gray, angle, full, "overview", 1280)
    best = max(probes, key=lambda a: _quality(probes[a]))
    best = upright(best, probes[best])
    info["angle"] = best
    info["scores"] = {str(a): round(_quality(lines),2) for a,lines in probes.items()}
    lines = probes[best]
    if kind != "photo_map" or _quality(lines) > 2:
        for i,(x,y) in enumerate(((0,0),(.45,0),(0,.45),(.45,.45))):
            lines += _read(fast,gray,best,(x,y,x+.55,y+.55),f"tile{i+1}")
        if kind == "dark_document":
            lines += _read(fast,enhanced,best,(.14,.10,.90,.32),"contrast")
        if kind == "drawing":
            lines += _read(fast,gray,best,(.81,.62,.98,.97),"title")
    info["readings"] = [asdict(l) for l in lines]
    return info

KINDS = {
    "blank": "疑似空白或只有頁碼",
    "photo_map": "相片或地圖",
    "drawing": "圖則或淺底文件",
    "handwriting": "低反差影像或手寫頁",
    "dark_document": "暗色文件或圖則",
    "form": "疑似表格",
}
LEVEL = re.compile(r"[+\-]?\d+[.]\d{1,4}\s*mP[DＯO]?", re.I)


def _overlap(a, b):
    x, y, x1, y1 = a
    u, v, u1, v1 = b
    area = max(0,min(x1,u1)-max(x,u))*max(0,min(y1,v1)-max(y,v))
    return area / max(1, (x1-x)*(y1-y)+(u1-u)*(v1-v)-area)


def _select(readings, kind):
    selected = []
    for r in sorted(readings, key=lambda l: (l.region=="title", l.score), reverse=True):
        if r.score < (.92 if kind in ("handwriting","photo_map") else .81):
            continue
        if not re.search(r"[A-Za-z\u3400-\u9fff]",r.text) and not re.search(r"\d+[-/.]\d+[-/.]\d+",r.text):
            continue
        if len(re.findall(r"\w",r.text)) < 3 or re.search(r"[<>]",r.text):
            continue
        if any(_overlap(r.box,s.box) > .53 for s in selected):
            continue
        selected.append(r)
    return selected


def _edits(gray, angle, readings):
    rotated = rotate_image_cw(gray,angle)
    entries = []
    for r in readings:
        matches = list(LEVEL.finditer(r.text))
        if not re.search(r"\d+\.\d+", r.text):
            continue
        x,y,x1,y1 = inverse_rotate_bbox(r.box,-angle,rotated.shape[1],rotated.shape[0])
        if y1-y < 16 or x1-x < 4*(y1-y):
            continue
        if strike_through(rotated,[x,y,x1,y1],partial=len(matches)>1):
            entries.append((r,x,y,x1,y1,matches))
    edits = []
    for r,x,y,x1,y1,matches in entries:
        if len(matches)>1:
            # A partial stroke doesn't identify which number is cancelled.
            edits.append(dict(line=r.text, candidates=[m.group() for m in matches], box=r.box))
            continue
        others = []
        for candidate in readings:
            if any(candidate is hit[0] for hit in entries):
                continue
            a,b,c,d = inverse_rotate_bbox(candidate.box,-angle,rotated.shape[1],rotated.shape[0])
            if (a >= x1 and a-x1 < x1-x and abs(b+d-y-y1)<y1-y
                    and re.search(r"\d+\.\d+",candidate.text)):
                others.append((a,candidate.text))
        edits.append(dict(line=r.text, adjacent=min(others)[1] if others else "", box=r.box))
    return edits


def interpret(gray, info):
    """Keep unverified labels apart from the transcription and the PDF text layer."""
    kind, angle = info["kind"], info["angle"]
    readings = _select([Reading(**r) for r in info["readings"]],kind)
    edits = _edits(gray,angle,readings)
    excluded = {v for edit in edits for v in (edit["line"],edit.get("adjacent"))}
    labels = []
    for r in readings:
        if r.text in excluded or len(LEVEL.findall(r.text)) > 1:
            continue
        if len(r.text) > 96 or r.text in labels:
            continue
        labels.append(r.text)
    return dict(kind=kind,angle=angle,labels=labels[:36],edits=edits,similar=[])


def attach_visual(result, visual):
    result.settings["visual"] = visual
    # Remove stale generated alerts when reusing a v0.5 checkpoint.
    result.warnings = [s for s in result.warnings if not s.startswith("圖像補讀：")]
    result.warnings.append("圖像補讀：" + KINDS[visual["kind"]] + "。候選字串只供搜尋，請查原頁。")
    if visual["edits"]:
        result.warnings.insert(0,"疑似劃線刪改，請逐項核對橫線、旁註及原圖，勿合併讀數。")


def recover_visual(page, result, fast):
    if not needs_visual(result):
        return
    start = time.perf_counter()
    try:
        info = inspect_image(page, fast)
        attach_visual(result, interpret(render_gray(page), info))
    except Exception as exc:
        result.warnings.append(f"圖像補讀失敗（{type(exc).__name__}），請查原頁。")
    elapsed = time.perf_counter()-start
    result.timings["visual_s"] = round(elapsed,2)
    result.duration_s = round(result.duration_s + elapsed,2)
    result.timings["total_s"] = result.duration_s


def visual_markdown(visual):
    if not visual:
        return ""
    rows = [f"**〔圖像補讀｜{KINDS[visual['kind']]}｜未核對，僅供查找〕**"]
    if visual["angle"]:
        rows.append(f"建議順時針旋轉 {visual['angle']}° 查看。")
    for e in visual["edits"]:
        if e.get("candidates"):
            rows.append("疑似局部劃線，同一行有多個讀數。分別為 " +
                        " ／ ".join(e["candidates"]) + "。刪改範圍待核。")
        else:
            rows.append("疑似劃線讀數「"+e["line"]+"」。" +
                        ("右側另見「"+e["adjacent"]+"」。" if e.get("adjacent") else ""))
    if visual["labels"]:
        rows.append("搜尋候選（次序不代表欄位關係）　" + " ／ ".join(visual["labels"]))
    else:
        rows.append("未取得可用搜尋字串。請檢視影像。")
    if visual["similar"]:
        rows.append("相似頁候選（須分別核對）　"+"、".join(f"[PDF {n}](#pdf-{n})" for n in visual["similar"]))
    return "\n\n".join(rows)
