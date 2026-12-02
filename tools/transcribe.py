#!/usr/bin/env python3
"""transcribe: a call or recording to a speaker-labelled transcript, entirely on this Mac.

  transcribe <audio or video> [-o DIR] [--no-speakers]

Writes <stem>.transcript.md ("[mm:ss] Speaker 1: ...") and <stem>.words.json (every word with
its start, end and speaker) next to the input, or in DIR. Speech: NVIDIA Parakeet TDT 0.6B v3
(CC-BY-4.0) through FluidAudio's CoreML CLI (Apache-2.0). Speakers: NVIDIA Nemotron 3
diarization, offline variant (OpenMDW-1.1). Both are free for any use, work material included,
and nothing leaves the Mac.

Measured on 2026-12-02 (nstack local/research/tool-scan-2026-12): on a public 17.5-minute AMI
meeting with human transcripts, word errors 18.0% against mlx-whisper large-v3-turbo's 24.7%,
10 s against 79 s, with 96.5% of correctly heard words given the right speaker.

Install: build FluidAudio's CLI once and copy the release build to ~/.local/share/fluidaudio
(README, "Transcription and OCR tools"); FLUIDAUDIO_BIN overrides the path. Models download to
~/Library/Application Support/FluidAudio on first use.
"""
import argparse
import bisect
import itertools
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FLUIDAUDIO = Path(os.environ.get("FLUIDAUDIO_BIN") or "~/.local/share/fluidaudio/fluidaudiocli").expanduser()


def run(cmd: list) -> None:
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"transcribe: {Path(str(cmd[0])).name} {cmd[1]} exited {p.returncode}: {p.stderr.strip()[-600:] or p.stdout.strip()[-600:]}")


def read_rttm(text: str) -> list[tuple[float, float, str]]:
    """RTTM SPEAKER lines as (start, end, speaker), sorted by start."""
    turns = []
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 8 and f[0] == "SPEAKER":
            turns.append((float(f[3]), float(f[3]) + float(f[4]), f[7]))
    return sorted(turns)


def assign_speakers(words: list[dict], turns: list[tuple[float, float, str]]) -> list[dict]:
    """Each word gets the speaker whose turn overlaps it most; a word in a gap between turns
    gets the nearest turn's speaker. Words keep their order."""
    if not turns:
        return [{**w, "speaker": None} for w in words]
    starts = [t[0] for t in turns]
    longest = max(t[1] - t[0] for t in turns)
    latest_end = []   # latest_end[k]: index of the turn ending last among turns[0..k]
    for k, t in enumerate(turns):
        latest_end.append(k if not latest_end or t[1] > turns[latest_end[-1]][1] else latest_end[-1])
    out = []
    for w in words:
        lo, hi = w["start"], w["end"]
        mid = (lo + hi) / 2
        j = bisect.bisect_right(starts, hi)
        # Candidates: turns that can overlap the word (turns starting after it ends cannot; turns
        # starting more than the longest turn before it cannot reach it), the turn that ends last
        # before it, and the next turn after it, so a word in a silence gets its nearest speaker.
        near = list(itertools.takewhile(lambda k: turns[k][0] >= lo - longest, range(j - 1, -1, -1)))
        near += [latest_end[j - 1]] if j else []
        near += [j] if j < len(turns) else []
        best = max(near, key=lambda k: (max(0.0, min(hi, turns[k][1]) - max(lo, turns[k][0])),
                                        -max(turns[k][0] - mid, mid - turns[k][1], 0.0)))
        out.append({**w, "speaker": turns[best][2]})
    return out


def number_speakers(words: list[dict]) -> list[dict]:
    """Diarizer labels become Speaker 1, 2, ... in order of first word."""
    names: dict = {}
    for w in words:
        if w["speaker"] is not None and w["speaker"] not in names:
            names[w["speaker"]] = f"Speaker {len(names) + 1}"
    return [{**w, "speaker": names.get(w["speaker"])} for w in words]


def transcript_lines(words: list[dict]) -> list[str]:
    """One line per speaker turn: "[mm:ss] Speaker 1: text" (no label without diarization)."""
    lines, cur, buf, start = [], object(), [], 0.0

    def flush():
        if buf:
            t = int(start)
            stamp = f"[{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}]" if t >= 3600 else f"[{t // 60:02d}:{t % 60:02d}]"
            lines.append(f"{stamp} {cur}: {' '.join(buf)}" if cur else f"{stamp} {' '.join(buf)}")

    for w in words:
        if w["speaker"] != cur:
            flush()
            cur, buf, start = w["speaker"], [], w["start"]
        buf.append(w["word"].strip())
    flush()
    return lines


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("audio", type=Path)
    p.add_argument("-o", "--out-dir", type=Path)
    p.add_argument("--no-speakers", action="store_true", help="skip speaker labels (a voice memo)")
    a = p.parse_args()
    if not a.audio.is_file():
        sys.exit(f"transcribe: no such file: {a.audio}")
    if not FLUIDAUDIO.is_file():
        sys.exit(f"transcribe: FluidAudio CLI not found at {FLUIDAUDIO}; see nstack README, "
                 "'Transcription and OCR tools'")
    out_dir = a.out_dir or a.audio.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="transcribe-") as tmp:
        wav = Path(tmp, "audio.wav")
        run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", a.audio, "-vn", "-ac", "1", "-ar", "16000", wav])
        run([FLUIDAUDIO, "transcribe", wav, "--model-version", "v3", "--word-timestamps",
             "--output-json", Path(tmp, "asr.json")])
        asr = json.loads(Path(tmp, "asr.json").read_text())
        words = [{"word": w["word"], "start": w["startTime"], "end": w["endTime"]}
                 for w in asr.get("wordTimings") or []]
        if a.no_speakers:
            words = [{**w, "speaker": None} for w in words]
        else:
            run([FLUIDAUDIO, "nemotron3-diarize", wav, "--variant", "offline", "--output", Path(tmp, "d.rttm")])
            words = number_speakers(assign_speakers(words, read_rttm(Path(tmp, "d.rttm").read_text())))
    stem = a.audio.stem
    md, js = out_dir / f"{stem}.transcript.md", out_dir / f"{stem}.words.json"
    md.write_text("\n\n".join(transcript_lines(words)) + "\n")
    js.write_text(json.dumps({"source": str(a.audio), "durationSeconds": asr.get("durationSeconds"),
                              "asr": "parakeet-tdt-0.6b-v3 (FluidAudio)",
                              "speakers": None if a.no_speakers else "nemotron-3-diarization offline",
                              "words": words}, ensure_ascii=False))
    n = len({w["speaker"] for w in words if w["speaker"]})
    print(f"{md}\n{js}\n{len(words)} words, {n} speakers, {asr.get('durationSeconds', 0) / 60:.1f} min of audio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
