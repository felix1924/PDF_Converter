"""Build a local page-referenced working draft from the PDF and two OCR exports."""
import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

import pymupdf


MONEY = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![\d.,]\d)")
HAN = re.compile(r"[\u3400-\u9fff]")
SOURCES = ("Folio", "PaddleOCR", "PDF text layer")


def read_export(path, heading, count):
    text = path.read_text(encoding="utf-8-sig")
    matches = list(re.finditer(heading, text, re.MULTILINE))
    if [int(m[1]) for m in matches] != list(range(1, count + 1)):
        raise ValueError(f"Missing, repeated or out-of-order PDF pages in {path}")
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < count else len(text)
        yield match, text[match.end():end].strip().removesuffix("---").strip()


def tokens(text):
    # Ignore spaces inside Chinese runs for comparison only. Keep source text intact.
    joined = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)
    words = re.findall(r"[A-Za-z]{2,}|\d+(?:[,.]\d+)*", joined.lower())
    for run in re.findall(r"[\u3400-\u9fff]+", joined):
        words.extend(run[i:i+2] for i in range(max(1, len(run)-1)))
    return set(words)


def choose(candidates):
    signatures = [tokens(value) for value in candidates]
    support = Counter(token for group in signatures for token in group)
    money = [Counter(MONEY.findall(value)) for value in candidates]
    han = [len(HAN.findall(value)) for value in candidates]
    chinese = han[1] > 40 and han[1] > len(candidates[1].strip()) * .26
    scores = []
    for index, group in enumerate(signatures):
        shared = sum(support[token] > 1 for token in group)
        coverage = shared / max(1, max(map(len, signatures)))
        precision = shared / max(1, len(group))
        # Once two sources agree that a page contains amounts, count repetitions too.
        paired_amounts = max(sum((money[index] & other).values())
                             for j, other in enumerate(money) if j != index)
        score = coverage + .4 * precision + min(paired_amounts, 35) / 55
        if chinese and index == 1:
            score += .28
        if not candidates[index].strip():
            score = -1
        scores.append(score)
    return max(range(3), key=scores.__getitem__), money, signatures


def summary_table(text):
    # Only convert a complete, strictly repeating label + three amount structure.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    fields = lines[5:]
    if len(lines) < 13 or len(fields) % 4:
        raise ValueError("Unexpected summary table layout")
    rows = []
    for pos in range(0, len(fields), 4):
        label, *values = fields[pos:pos+4]
        if not all(re.fullmatch(r"\(?[\d,]+\.\d{2}\)?", value) for value in values):
            raise ValueError(f"Check summary table values for {label}")
        rows.append("| " + " | ".join([label, *values]) + " |")
    return "\n".join([*lines[:2], "", "| 項目 | " + " | ".join(lines[2:5]) + " |",
                      "|---|---:|---:|---:|", *rows])


def build(pdf, folio, paddle, output, profile):
    if output.exists():
        raise FileExistsError(f"Choose a new draft filename: {output}")
    rules = {}
    if profile:
        rules = json.loads(profile.read_text(encoding="utf-8-sig"))
        for key, path in zip(("pdf", "folio", "paddle"), (pdf, folio, paddle)):
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != rules["sha256"][key]:
                    raise ValueError(f"Review notes refer to a different {key} file")
    manifest = paddle.parent / "_checkpoint" / "manifest.json"
    if manifest.exists():
        meta = json.loads(manifest.read_text(encoding="utf-8-sig"))
        original = Path(meta["source"])
        if (not original.exists() or not original.samefile(pdf)
                or meta["size"] != pdf.stat().st_size or meta["mtime"] != pdf.stat().st_mtime_ns):
            raise ValueError("PaddleOCR manifest does not match the supplied PDF")
    sections, priority = [], []
    uri = pdf.resolve().as_uri()
    with pymupdf.open(pdf) as document:
        count = len(document)
        ids = re.findall(r"<([A-Fa-f0-9]{32})>", document.xref_get_key(-1, "ID")[1])
        if not ids or int(ids[0], 16) == 0:
            with pdf.open("rb") as stream:
                ids = [hashlib.md5(stream.read(1024), usedforsecurity=False).hexdigest()]
        ids = list(dict.fromkeys(value.lower() for value in ids if int(value, 16)))
        binding = f'<!-- folio-draft-v1 {pdf.stat().st_size} {"/".join(ids)} -->'
        first = read_export(folio, r"^## PDF page (\d+)(?: · ([^\n]*))?$", count)
        second = read_export(paddle, r"^## PDF Page (\d+)[ \t]*$", count)
        for index, ((heading, folio_page), (_, paddle_page)) in enumerate(zip(first, second, strict=True)):
            page, number = document[index], index + 1
            label = page.get_label() or str(number)
            if (heading[2] or str(number)) != label:
                raise ValueError(f"Folio printed label differs at page {number}")
            meta, sep, body = folio_page.partition("\n\n")
            if not sep or not meta.startswith("Extraction: "):
                raise ValueError(f"Unsupported Folio format on page {number}")
            reviewed = meta.endswith(" · Reviewed")
            if not reviewed and body.startswith("> "):
                _, _, body = body.partition("\n\n")
            candidates = [body.strip(), paddle_page, page.get_text().strip()]
            auto, amounts, signatures = choose(candidates)
            entry = rules.get("pages", {}).get(str(number), {})
            source = entry.get("source", "Folio" if reviewed else SOURCES[auto])
            selected = SOURCES.index(source)
            text = candidates[selected]
            for old, new in entry.get("replace", []):
                if text.count(old) != 1:
                    raise ValueError(f"Review correction is ambiguous on PDF page {number}: {old}")
                text = text.replace(old, new)
            if entry.get("table"):
                text = summary_table(text)
            if "transcription" in entry:
                text = entry["transcription"]
                source = "原頁核對摘錄"
            reasons = []
            if "note" in entry:
                reasons.append(entry["note"])
            if not paddle_page or len(re.sub(r"\s", "", text)) < 15:
                reasons.append("有來源缺字或頁面只得少量文字，請查原頁。")
            if max(map(sum, (c.values() for c in amounts))) >= 4 and len(set(tuple(sorted(c.items())) for c in amounts)) > 1:
                reasons.append("不同來源嘅金額或出現次數有出入，對數前查原表。")
            if len(signatures[selected]) > 20 and all(
                len(signatures[selected] & s) < .18 * len(signatures[selected])
                for j, s in enumerate(signatures) if j != selected
            ):
                reasons.append("各來源讀法重疊少，優先對原頁。")
            if reasons:
                priority.append(number)
            details = " ".join(reasons)
            sections.append(f'<!-- folio-page -->\n## PDF page {number} · {label}\n\n'
                            f'Extraction: {source} · Unreviewed\n\n'
                            + (f"> {details}\n\n" if details else "")
                            + f'<a id="pdf-{number}"></a> [查看原頁]({uri}#page={number})\n\n'
                            + (text or "〔未能辨認文字，請查原頁。〕"))
    title = rules.get("title", pdf.stem)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent,
                                     delete=False, suffix=".tmp") as draft:
        temp = Path(draft.name)
        try:
            draft.write(f"# {title} — 工作稿\n\n{binding}\n\n{count:,} 頁。每頁列明文字來源。"
                        "原頁核對只限有註明嘅項目，其餘文字供檢索及編輯。\n\n"
                        f"[覆核提示頁索引](#review-index)（{len(priority):,} 頁；提示未涵蓋所有錯誤）"
                        + "\n\n---\n\n" + "\n\n---\n\n".join(sections)
                        + '\n<!-- folio-pages-end -->\n\n<a id="review-index"></a>\n\n## 覆核提示頁索引\n\n'
                        + "\n\n".join(" · ".join(f"[{n}](#pdf-{n})" for n in priority[i:i+20])
                                        for i in range(0, len(priority), 20)) + "\n")
            draft.close()
            if os.name == "nt":
                temp.rename(output)  # Windows refuses to rename over an existing file.
            else:
                os.link(temp, output)
        finally:
            draft.close()
            temp.unlink(missing_ok=True)
    print(f"{count} pages; {len(priority)} pages with review notes; {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pdf", "folio", "paddle", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--profile", type=Path, help="Optional input-hash-bound page review notes")
    build(**vars(parser.parse_args()))
