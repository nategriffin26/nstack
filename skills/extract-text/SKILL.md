---
name: extract-text
description: Transcribe call recordings, extract PDF text, and OCR text from screenshots or video frames on Nate's Mac. Use before mlx-whisper, pdftotext or a hand-rolled Vision script. Not for viewing photos, drawings or designs, and not for web pages (nstack-research's `web read`).
---

# Text from recordings, PDFs and images

Three commands on PATH turn a file into text an agent can read, using the tools that measured best on Nate's own files (nstack `local/research/tool-scan-2026-12`, Dec 2, 2026). All run on this Mac; nothing is uploaded.

| Job | Command | Engine |
|---|---|---|
| Call, meeting or voice memo | `transcribe <audio or video>` | Parakeet TDT 0.6B v3 + Nemotron 3 speaker labels, through FluidAudio |
| PDF | `pdf-text <file.pdf>` | PyMuPDF4LLM 2.2 |
| Scanned or image-only PDF | `pdf-text <file.pdf> --ocr` | Marker 2.2.1 fast mode, headers kept |
| Screenshot, photo, scanned page | `ocr <image>...` | Apple Vision |
| Video frames, dense small-text screens | `ocr --frames <video or images>` | Indra OCR 1.2 |

## Use when
- Nate shares a call recording, an AirDropped voice memo or a screen recording and wants what was said or shown.
- A task needs the text of a PDF on disk: a book, a résumé, a benefits guide, a handbook, an assignment.
- An agent must read text in screenshots, simulator captures or video frames.

## Not for
- Pages on the web, PDF links included: `web read <url>` already sends PDFs through PyMuPDF4LLM (`skill://nstack-research`).
- Live dictation inside an app Nate is building: that is the app's own speech code.

## Licence rule: work material
Marker's and Indra's model weights are licensed for personal use and for organisations under $5M revenue and $5M funding (Datalab's modified OpenRAIL-M, verified Dec 2, 2026). Nate's employers are far above that. So for anything from or for an employer (work documents, recordings of work meetings, work screenshots), pass `--work`:
- `pdf-text --ocr --work`: PyMuPDF4LLM for pages with text, Apple Vision for scanned pages.
- `ocr --frames --work`: Apple Vision.
Everything else (`transcribe`, plain `pdf-text`, plain `ocr`) is free for work use. His own material (his résumé, his notes, his own recordings) is personal.

## Steps
1. Transcribe with `transcribe call.m4a`: it writes `call.transcript.md` (`[mm:ss] Speaker 1: …`) and `call.words.json` beside the audio, or in `-o DIR`. Speakers are numbered in order of first word; name them from context (who greets whom, who the call was with) and say which mapping is a guess. On a public meeting with human transcripts it made 18.0% word errors against mlx-whisper turbo's 24.7%, in 10 s against 79 s for 17.5 minutes. `--no-speakers` for a one-person memo.
2. Private audio never goes to a cloud service, including OpenRouter's Scribe, unless Nate asks for it by name for that file.
3. Read a PDF with `pdf-text file.pdf -o file.md`, then read or grep the Markdown. It removes soft hyphens (U+00AD), which otherwise hide words from grep. On the 1,461-page iOS design book, pdftotext kept 76% of the words and broke 19% of them; PyMuPDF4LLM kept 99.9%, 78 s for the whole book. `--pages 1-40` reads a range first when only part is needed.
4. When `pdf-text` reports pages with no text layer, rerun with `--ocr` (or `--ocr --work`). Marker's default drops page headers, which deleted the name and contact line on every résumé tested; the command keeps them.
5. OCR with `ocr image.png` for screenshots, documents and scans; Apple Vision was within a point of every model tested there and 30–100× faster than the vision-language models. For video, `ocr --frames clip.mp4 --fps 1` cuts frames with ffmpeg and reads them with Indra, which read 94% of the words in video frames against Apple Vision's 84%, at the same speed. When a frame decides something, run both and compare.

## Light version
One file, one command from the table; read the output. Skip speaker naming when Nate only wants the gist.

## Pitfalls
- `pdftotext` drops letters beside soft hyphens on PDFs like the iOS book (Nov 28, 2026: an agent fell back to the book's EPUB). Use `pdf-text`.
- firecrawl-local's PDF parser garbles the same way and refuses PDFs over 32 MB; `web read` no longer sends PDFs to it.
- Vision-language OCR models (GLM-OCR, PaddleOCR-VL) looped on some pages and were 30–100× slower with no accuracy gain on documents.
- First runs download models: Parakeet and Nemotron to `~/Library/Application Support/FluidAudio`, Marker and Indra into uv's cache. Expect a minute once.

## Provenance
- Benchmarks and method: `~/Projects/nstack/local/research/tool-scan-2026-12/` (SYNTHESIS.md, bench/speech, bench/pdf, bench/ocr), Dec 2, 2026.
- Adopted by Nate on Dec 2, 2026: the transcription, PDF and frame-OCR swaps, with the licence rule above.
