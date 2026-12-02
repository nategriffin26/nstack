#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pymupdf4llm==2.2"]
# ///
"""pdf-text: a PDF's text as Markdown, on this Mac.

  pdf-text <file.pdf> [-o OUT.md] [--pages 1-20] [--ocr [--work]]

Default: PyMuPDF4LLM 2.2 (AGPL-3.0, fine for Nate's own and internal use), reading order from its
layout model, soft hyphens (U+00AD) removed so grep finds every word. Pages with no text layer
(scans, image-only covers) are counted on stderr.

--ocr          scanned or image-only PDFs: Marker 2.2.1 fast mode with page headers and footers kept
               (its default deletes them, which removed the name and contact line on every résumé
               tested). Marker's weights are licensed for personal use only: never for an
               employer's material.
--ocr --work   work material: PyMuPDF4LLM for pages with text, Apple Vision OCR (`ocr`) for the
               pages without.

Measured on 2026-12-02 (nstack local/research/tool-scan-2026-12) on a 1,461-page book against its
EPUB: pdftotext kept 76% of the words with 19% broken; PyMuPDF4LLM kept 99.9% with 0.2% broken,
78 s for the whole book. Marker fast read 10 of 11 facts from an image-only scan.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pymupdf
import pymupdf4llm
from pymupdf4llm.ocr import OCRMode   # its OCR needs RapidOCR or Tesseract; scans go to --ocr instead

MARKER = ["uv", "tool", "run", "--quiet", "--python", "3.12", "--from", "marker-pdf==2.2.1", "marker_single"]
OCR = Path(__file__).resolve().parent / "ocr.py"
SOFT_HYPHEN = "\u00ad"
TEXT_LAYER_CHARS = 20   # a page with fewer extractable characters is treated as an image


def page_list(spec: str | None, count: int) -> list[int]:
    """--pages "1-3,7" (1-based, inclusive) as 0-based page numbers."""
    if not spec:
        return list(range(count))
    pages = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        pages += range(int(lo) - 1, int(hi or lo))
    bad = [p + 1 for p in pages if not 0 <= p < count]
    if bad:
        sys.exit(f"pdf-text: pages {bad} outside 1-{count}")
    return pages


def image_only(doc: pymupdf.Document, pages: list[int]) -> list[int]:
    return [p for p in pages if len(doc[p].get_text().strip()) < TEXT_LAYER_CHARS]


def marker(path: Path, pages: list[int], count: int) -> str:
    with tempfile.TemporaryDirectory(prefix="pdf-text-") as tmp:
        cmd = [*MARKER, str(path), "--mode", "fast", "--keep_headers_footers",
               "--disable_image_extraction", "--output_dir", tmp]
        if len(pages) != count:
            cmd += ["--page_range", ",".join(map(str, pages))]
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode:
            sys.exit(f"pdf-text: marker exited {p.returncode}: {p.stderr.strip()[-600:]}")
        out = sorted(Path(tmp).rglob("*.md"))
        if not out:
            sys.exit("pdf-text: marker wrote no markdown")
        return out[0].read_text()


def work_ocr(doc: pymupdf.Document, path: Path, pages: list[int], scanned: set[int]) -> str:
    """PyMuPDF4LLM per page; Apple Vision for the pages without a text layer."""
    chunks = pymupdf4llm.to_markdown(str(path), pages=pages, page_chunks=True, use_ocr=OCRMode.NEVER)
    by_page = {c["metadata"]["page_number"] - 1: c["text"] for c in chunks}
    with tempfile.TemporaryDirectory(prefix="pdf-text-") as tmp:
        images = []
        for p in sorted(scanned):
            png = Path(tmp, f"page-{p + 1:05d}.png")
            doc[p].get_pixmap(dpi=200).save(png)
            images.append(png)
        if images:
            r = subprocess.run([sys.executable, str(OCR), "--work", "--json", *map(str, images)],
                               capture_output=True, text=True)
            if r.returncode:
                sys.exit(f"pdf-text: ocr exited {r.returncode}: {r.stderr.strip()[-600:]}")
            for item in json.loads(r.stdout):
                by_page[int(Path(item["image"]).stem.split("-")[1]) - 1] = item["text"]
    return "\n\n".join(by_page.get(p, "") for p in pages)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pdf", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="write here instead of stdout")
    ap.add_argument("--pages", help='1-based pages, e.g. "1-20" or "3,7-9"')
    ap.add_argument("--ocr", action="store_true", help="OCR scanned pages (Marker; personal material only)")
    ap.add_argument("--work", action="store_true", help="work material: with --ocr, use Apple Vision, not Marker")
    a = ap.parse_args()
    if not a.pdf.is_file():
        sys.exit(f"pdf-text: no such file: {a.pdf}")
    if a.work and not a.ocr:
        ap.error("--work only changes --ocr; without --ocr every engine is fine for work material")
    doc = pymupdf.open(a.pdf)
    pages = page_list(a.pages, doc.page_count)
    scanned = image_only(doc, pages)
    if a.ocr and a.work:
        text = work_ocr(doc, a.pdf, pages, set(scanned))
    elif a.ocr:
        text = marker(a.pdf, pages, doc.page_count)
    else:
        text = pymupdf4llm.to_markdown(str(a.pdf), pages=pages, use_ocr=OCRMode.NEVER)
        if scanned:
            print(f"pdf-text: {len(scanned)} of {len(pages)} pages have no text layer "
                  f"(first: {scanned[0] + 1}); rerun with --ocr (personal) or --ocr --work",
                  file=sys.stderr)
    text = text.replace(SOFT_HYPHEN, "")
    if a.out:
        a.out.write_text(text)
        print(f"{a.out}: {len(text)} chars, {len(pages)} pages", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
