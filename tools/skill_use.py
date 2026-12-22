#!/usr/bin/env python3
"""skill-use: what omp's own sessions say about each skill. Offline; reads ~/.omp/agent/sessions and calls no model.

  skill-use [--since YYYY-MM-DD] [--skill NAME] [--json]

For each skill, over real sessions (runs started in a temporary folder are evals and are left out):

  work      sessions, a lead and its subagents counted once, in which someone opened it without an error
  asked     of the sessions whose first message named it, how many opened it
  ran       of the sessions that opened it, how many ran each script it ships (scripts/*); reading or searching
            the script's source doesn't count
  edited    sessions that changed the skill itself. They are left out of the other columns
  last      the last day it was opened

A low `ran` means the step is skipped, not that the model can't do it: give the skill one command that does the whole
step. `--skill NAME` lists the sessions, newest first, with what each ran and the first line of what was asked, so you
can read what happened. skill-eval tests which skill a model picks from the list; only this shows what sessions opened.
"""
import argparse, concurrent.futures as cf, datetime as dt, json, re, sys
from pathlib import Path

AGENT = Path.home() / ".omp" / "agent"
URI = re.compile(r"skill://([\w-]+)(?:/SKILL\.md)?(?![\w/-])")
FILE = re.compile(r"/skills/([\w-]+)/SKILL\.md")
OWN = re.compile(r"/skills/([\w-]+)/")
TEMP = re.compile(r"^(/private)?/(tmp|var/folders)(/|$)")
SCRIPT = re.compile(r"[\w-]+\.(?:py|sh|mjs|js)\b")
# A shell segment that starts with one of these reads a script or moves it; it doesn't run it.
READS = {"grep", "rg", "cat", "sed", "head", "tail", "less", "wc", "ls", "find", "fd", "cp", "mv", "rm", "chmod", "git", "diff",
         "cmp", "awk", "stat", "echo", "printf", "ast-grep", "read", "touch", "open", "cd", "for", "#"}
PRINTS = {"cat", "sed", "head", "tail", "less", "awk", "bat"}  # shell commands that put a file in front of the model
CALLS = re.compile(r"subprocess|os\.system|\bsh\(|Bun\.\$|\btool\.bash|\brun\(")


def segments(command):
    """The parts of a shell line, each with its first real word."""
    for part in re.split(r"[\n;|&]+|\$\(", command):
        words = [w for w in part.split() if not re.match(r"^(\w+=\S*|\(|\{|if|then|do|time|!)$", w)]
        if words:
            yield words[0].lstrip("({"), part


def opened(tool, args):
    """Names of the skills this call opens. Naming one in a brief or a search is not opening it."""
    if tool == "read":
        text = args.get("path") or ""
    elif tool == "bash":
        text = "\n".join(part for first, part in segments(args.get("command") or "") if first in PRINTS)
    else:
        text = "\n".join(re.findall(r"\b(?:read|open|Path)\(([^)]*)\)", args.get("code") or "")) if tool == "eval" else ""
    return set(URI.findall(text)) | set(FILE.findall(text))


def ran(tool, args):
    """Names of the scripts this call runs."""
    if tool == "eval":
        code = args.get("code") or ""
        return set(SCRIPT.findall(code)) if CALLS.search(code) else set()
    return {f for first, part in segments(args.get("command") or "") if first not in READS for f in SCRIPT.findall(part)}


def scan(path):
    """One transcript: where it ran, its first message, and the skills it opened, the scripts it ran and what it edited."""
    out = {"path": path, "cwd": "", "day": "", "asked": "", "loaded": set(), "ran": set(), "edited": set()}
    calls = {}
    with open(path, errors="replace") as fh:
        for line in fh:
            if out["cwd"] and out["asked"] and '"toolCall"' not in line and '"toolResult"' not in line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:  # a session being written ends mid-line
                continue
            if r.get("type") == "session":
                out["cwd"] = r.get("cwd") or ""
                out["day"] = dt.datetime.fromisoformat(r["timestamp"]).astimezone().date().isoformat()
            if r.get("type") != "message":
                continue
            m = r["message"]
            blocks = m.get("content") if isinstance(m.get("content"), list) else []
            if m.get("role") == "user" and not out["asked"]:
                out["asked"] = m["content"] if isinstance(m.get("content"), str) else "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            elif m.get("role") == "assistant":
                calls.update({b["id"]: (b["name"].lstrip("_"), b.get("arguments") or {}) for b in blocks if b.get("type") == "toolCall"})
            elif m.get("role") == "toolResult":
                tool, args = calls.pop(m.get("toolCallId"), ("", {}))
                if tool in ("bash", "eval"):  # a check that found something exits with an error, and it ran
                    out["ran"] |= ran(tool, args)
                if m.get("isError") or not isinstance(args, dict):
                    continue
                out["loaded"] |= opened(tool, args)
                if tool in ("edit", "write", "ast_edit"):
                    out["edited"].update(OWN.findall(args.get("path") or "") + OWN.findall(args.get("input") or ""))
    return out


def sessions(root, since):
    """Leads with their subagents folded in, oldest first."""
    newest = dt.datetime.combine(since, dt.time()).timestamp()
    files = [str(p) for p in root.rglob("*.jsonl") if p.stat().st_mtime >= newest]
    with cf.ProcessPoolExecutor() as ex:
        scans = {s["path"]: s for s in ex.map(scan, files, chunksize=8) if s["day"]}
    leads = {}
    for path, s in scans.items():
        rel = Path(path).relative_to(root).parts
        lead = path if len(rel) == 2 else str(root / rel[0] / f"{rel[1]}.jsonl")
        if lead not in scans:
            continue
        into = leads.setdefault(lead, {**scans[lead], "loaded": set(), "ran": set(), "edited": set()})
        for k in ("loaded", "ran", "edited"):
            into[k] |= s[k]
    return sorted((s for s in leads.values() if s["day"] >= since.isoformat() and not TEMP.match(s["cwd"])),
                  key=lambda s: s["day"])


def report(leads, skills):
    rows = []
    for name, folder in sorted(skills.items()):
        users = [s for s in leads if name not in s["edited"]]
        used = [s for s in users if name in s["loaded"]]
        asked = [s for s in users if name in URI.findall(s["asked"])]
        shipped = sorted(p.name for p in folder.glob("scripts/*") if SCRIPT.fullmatch(p.name) and not re.search(r"[._]test\.", p.name))
        rows.append({"skill": name, "work": len(used), "asked": len(asked),
                     "asked_loaded": sum(name in s["loaded"] for s in asked),
                     "ran": {f: sum(f in s["ran"] for s in used) for f in shipped},
                     "edited": len(leads) - len(users), "last": used[-1]["day"] if used else ""})
    return sorted(rows, key=lambda r: -r["work"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", type=dt.date.fromisoformat, default=dt.date.today() - dt.timedelta(days=30))
    ap.add_argument("--skill")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--root", type=Path, default=AGENT / "sessions", help=argparse.SUPPRESS)
    ap.add_argument("--skills", type=Path, default=AGENT / "skills", help=argparse.SUPPRESS)
    a = ap.parse_args()
    skills = {p.name: p for p in a.skills.iterdir() if (p / "SKILL.md").exists()}
    if a.skill and a.skill not in skills:
        sys.exit(f"skill-use: no skill named {a.skill} in {a.skills}")
    leads = sessions(a.root, a.since)
    if a.skill:
        for s in reversed([s for s in leads if a.skill in s["loaded"]]):
            what = "edited it" if a.skill in s["edited"] else "ran " + (" ".join(sorted(s["ran"])) or "none")
            print(s["day"], s["path"], "|", what, "|", " ".join(s["asked"].split())[:140])
        return
    rows = report(leads, skills)
    if a.json:
        print(json.dumps({"since": a.since.isoformat(), "sessions": len(leads), "skills": rows}, indent=1))
        return
    print(f"{len(leads)} sessions since {a.since}")
    print(f"{'skill':24}{'work':>5}  {'asked':>7}  {'edited':>6}  {'last':10}  ran")
    for r in rows:
        shown = ", ".join(f"{f} {n}/{r['work']}" for f, n in r["ran"].items()) if r["work"] else ""
        asked = f"{r['asked_loaded']}/{r['asked']}" if r["asked"] else "-"
        print(f"{r['skill']:24}{r['work']:5}  {asked:>7}  {r['edited'] or '-':>6}  {r['last'] or 'not opened':10}  {shown}")


if __name__ == "__main__":
    main()
