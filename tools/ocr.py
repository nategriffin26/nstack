#!/usr/bin/env python3
"""ocr: text from screenshots, photos, scanned pages and video frames, on this Mac.

  ocr <image or video>... [--frames] [--work] [--fps N] [--json]

Default: Apple Vision (accurate recognition), the best measured reader for documents, scans and
clean screenshots, and free for any use.

--frames   video frames and dense small-text screens: Indra OCR 1.2 (Datalab, CPU). Its weights
           are licensed for personal use only: never for an employer's material.
--work     work material: Apple Vision even with --frames.
--fps N    for a video input, frames per second to read (default 0.5).

A video input is cut into frames with ffmpeg first. Output: each image's text under a
"== <image> ==" line, or a JSON list of {image, text} with --json.

Measured on 2026-12-02 (nstack local/research/tool-scan-2026-12): words read from video frames
84% with Apple Vision, 94% with Indra, at 0.12 s and 0.14 s an image; on book pages and real
scans every engine was within a point of Apple Vision.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SWIFT = HERE / "vision_ocr.swift"
CACHE = Path("~/.cache/nstack").expanduser()
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
INDRA = ["uv", "run", "--quiet", "--no-project", "--python", "3.12", "--with", "indra-ocr==1.2.0", "python", "-c"]
INDRA_SCRIPT = """
import json, sys, indra_ocr
conv = indra_ocr.load(threads=4, mode="ocr", math=False)
for path in sys.argv[1:]:
    try:
        text = "\\n".join(page.text for _, page in conv.convert(path))
        print(json.dumps({"image": path, "text": text}))
    except Exception as exc:
        print(json.dumps({"image": path, "error": repr(exc)}))
"""


def vision_binary() -> Path:
    """The Swift CLI, compiled once per source version into ~/.cache/nstack."""
    digest = hashlib.sha256(SWIFT.read_bytes()).hexdigest()[:12]
    exe = CACHE / f"vision-ocr-{digest}"
    if not exe.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(["swiftc", "-O", str(SWIFT), "-o", str(exe)], capture_output=True, text=True)
        if p.returncode:
            sys.exit(f"ocr: compiling {SWIFT.name} failed: {p.stderr.strip()[-600:]}")
    return exe


def recognize(cmd: list[str], images: list[str]) -> list[dict]:
    p = subprocess.run([*cmd, *images], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"ocr: {Path(cmd[0]).name} exited {p.returncode}: {p.stderr.strip()[-600:]}")
    return [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]


def frames(video: Path, fps: float, tmp: str) -> dict[str, str]:
    """Frames cut from a video, {frame path: "<video> @ m:ss"}."""
    out = Path(tmp, f"{len(list(Path(tmp).iterdir()))}-{video.stem}")
    out.mkdir()
    p = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video), "-vf", f"fps={fps}",
                        str(out / "frame-%05d.png")], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"ocr: ffmpeg could not read {video}: {p.stderr.strip()[-400:]}")
    paths = sorted(out.glob("frame-*.png"))
    return {str(f): f"{video} @ {int(i / fps) // 60}:{int(i / fps) % 60:02d}" for i, f in enumerate(paths)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("--frames", action="store_true", help="video frames and dense screens (Indra; personal only)")
    ap.add_argument("--work", action="store_true", help="work material: Apple Vision only")
    ap.add_argument("--fps", type=float, default=0.5, help="frames per second read from a video")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    missing = [str(p) for p in a.inputs if not p.is_file()]
    if missing:
        sys.exit(f"ocr: no such file: {', '.join(missing)}")
    with tempfile.TemporaryDirectory(prefix="ocr-") as tmp:
        labels: dict[str, str] = {}
        for p in a.inputs:
            labels |= frames(p, a.fps, tmp) if p.suffix.lower() in VIDEO else {str(p): str(p)}
        if a.frames and not a.work:
            results = recognize([*INDRA, INDRA_SCRIPT], list(labels))
        else:
            results = recognize([str(vision_binary())], list(labels))
    for r in results:
        r["image"] = labels.get(r["image"], r["image"])
    failed = [r for r in results if "error" in r]
    if a.json:
        json.dump(results, sys.stdout, ensure_ascii=False, indent=1)
        print()
    else:
        for r in results:
            print(f"== {r['image']} ==\n{r.get('text') or ''}\n")
    for r in failed:
        print(f"ocr: {r['image']}: {r['error']}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
