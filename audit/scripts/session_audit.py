#!/usr/bin/env python3
"""Print what omp's session logs show about nstack's effect, per period.

Read-only over ~/.omp/agent/sessions (root sessions and their subagent files). Prints one table with a
column per period and writes it with the other files to a new run directory:

  <out>/sessions.jsonl   one stats record per root session (subagents rolled up)
  <out>/summary.md       the table
  <out>/corrections.md   the follow-up messages of sessions that edited a file, verbatim, newest first
  <out>/md/<key>.md      one readable digest per session (with --digests only)

The default <out> is local/audit/runs/<today>/, or <today>-2, -3 and so on when that already holds a run.
The last line printed is the run directory.

Usage:
  python3 audit/scripts/session_audit.py [--split YYYY-MM-DD ...] [--since YYYY-MM-DD] [--out DIR] [--digests]

  --split DATE    start a new period at DATE (a session belongs to the period of its start date); repeatable
  --since DATE    ignore sessions that started earlier
  --out DIR       run directory (default as above)
  --digests       also write the per-session digests into <out>/md/ (about 14 MB)
  --include-sandboxes    include temporary workspaces, tests and replays (excluded by default)
  --jobs FILE            JSON object mapping session IDs to origin, role and job_id

User turns can include worker briefs. Bridge notifications are not user turns. Only successful read,
write and edit calls establish skill and edit order; shell commands and autoloads do not. Subagent reads
are included in skill totals but not in the root's first-edit comparison.
Sessions about nstack itself are included.
Credentials pasted into a user message are masked in the output and remain in omp's own session logs.
"""
import argparse, glob, json, os, re, sys
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from itertools import repeat

HOME = os.path.expanduser("~")
RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "local", "audit", "runs")
OWNERS = f"{HOME}/.dross/core/owners/"
REMINDER = re.compile(r"<(system-reminder|system-notice|system-directive|system-interrupt)[^>]*>.*?</\1>", re.S)
WS = re.compile(r"\n{3,}")
KEY_PREFIXED = re.compile(r"(?:sk-|ghp_|gho_|github_pat_|xoxb-|xoxp-|AKIA|AIza)[A-Za-z0-9_\-]{8,}")
KEY_NAMED = re.compile(r"(\b\w*(?:key|token|secret|password)\b\s*[=:]\s*)\S+", re.I)
LONG_RUN = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")
# These destinations are messages, settings or scratch space, not project files.
NOT_A_FILE = re.compile(r"(?:xd|agent|proc|out|cfg|local)://")
SKILL = re.compile(r"(?:skill://|(?:.*/)?skills/)([\w-]+)/SKILL\.md(?::raw)?|skill://([\w-]+)(?::raw)?")


def identity(cwd, sid, job=None):
    """Temporary roots take precedence over a copied parent job's identity."""
    path = os.path.normpath(cwd or "")
    owner = path.startswith(OWNERS)
    path = path.removeprefix("/private") if path.startswith("/private/") else path
    scratch = (path in ("/tmp", "/var/tmp") or path.startswith(("/tmp/", "/var/tmp/"))
               or re.match(r"^/var/folders/[^/]+/[^/]+/T(?:/|$)", path))
    job = job or {}
    origin = job.get("origin") or ("routine" if owner else "nate")
    if scratch and not owner and origin != "replay":
        origin = "test"
    return {"origin": origin, "role": job.get("role") or ("owner" if owner else "terminal"),
            "job_id": job.get("job_id") or sid}


def own_report(cwd, paths):
    """Whether every path is inside an owner run's own folder: its report, question and DONE.txt, not an edit."""
    if not paths or not (cwd or "").startswith(OWNERS):
        return False
    return all(os.path.commonpath([cwd, os.path.abspath(os.path.join(cwd, os.path.expanduser(p)))]) == cwd
               for p in paths.split(","))


def iso(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def mask(s):
    """Replace credentials in user text with [redacted]: tokens with a known key prefix, the value after a
    name ending in key, token, secret or password and `=` or `:`, and any run of 32 or more key characters
    holding a letter and a digit (so a git SHA is masked too)."""
    s = KEY_PREFIXED.sub("[redacted]", s)
    s = KEY_NAMED.sub(r"\1[redacted]", s)
    return LONG_RUN.sub(lambda m: "[redacted]" if re.search(r"[A-Za-z]", m[0]) and re.search(r"\d", m[0]) else m[0], s)


def clip(s, n):
    s = WS.sub("\n\n", s.strip())
    if len(s) <= n:
        return s
    head = int(n * 0.75)
    return s[:head] + f"\n[… {len(s) - n} chars cut …]\n" + s[-(n - head):]


def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if b.get("type") == "text":
            out.append(b.get("text", ""))
        elif b.get("type") == "image":
            out.append("[image]")
    return "\n".join(out)


def parse(path):
    """One jsonl -> facts. Compare successful calls in request order, even when results arrive out of order."""
    s = {"path": path, "id": None, "cwd": None, "parent": None, "title": None, "start": None, "end": None,
         "models": Counter(), "cost": 0.0, "aux_cost": 0.0, "tin": 0, "tout": 0, "tcr": 0, "tcw": 0,
         "tools": Counter(), "skills": Counter(), "writes": [], "tasks": [], "asks": 0, "todo_ops": 0,
         "compactions": 0, "events": [], "turn": 0, "first_edit": None, "first_task": None, "mkeys": [],
         "calls": 0, "first_nstack_read": None, "bridge": 0}

    def usage(key, message):
        u = message.get("usage") or {}
        cost = (u.get("cost") or {}).get("total") or 0
        zero = 0 if cost else sum(u.get(k) or 0 for k in ("input", "output", "cacheRead", "cacheWrite"))
        s["mkeys"].append((key, cost, message.get("model") or "unknown", zero))
        return cost

    pending = {}
    try:
        fh = open(path, errors="replace")
    except OSError:
        return s
    with fh:
        for line in fh:
            head = line[:260]
            if '"toolResult"' in head and not pending:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            ts = d.get("timestamp")
            if ts and isinstance(ts, str):
                if not s["start"]:
                    s["start"] = ts
                s["end"] = ts
            if t == "session":
                s["id"] = d.get("id"); s["cwd"] = d.get("cwd"); s["parent"] = d.get("parentSession")
                s["job"] = {k: d.get(k) for k in ("origin", "role", "job_id")}
            elif t in ("title", "title_change"):
                s["title"] = d.get("title")
            elif t == "compaction":
                s["compactions"] += 1
            elif t == "model_usage":
                s["aux_cost"] += usage((d.get("id"), ts), d)
            elif t == "message":
                m = d.get("message") or {}
                role = m.get("role")
                if role == "toolResult":
                    op = pending.pop(m.get("toolCallId"), None)
                    if not op or m.get("isError"):
                        continue
                    field, value, mark = op
                    if field == "first_edit":
                        s["writes"].append(value)
                    else:
                        s["skills"][value] += 1
                        if value != "nstack":
                            continue
                    if s[field] is None or mark["call"] < s[field]["call"]:
                        s[field] = mark
                elif role == "user":
                    txt = REMINDER.sub("", text_of(m.get("content"))).strip()
                    if txt.startswith("[agent-bridge]"):
                        s["bridge"] += 1
                    elif txt:
                        s["events"].append(("user", ts, txt))
                        s["turn"] += 1
                elif role == "assistant":
                    u = m.get("usage") or {}
                    c = usage(m.get("responseId") or (d.get("id"), ts), m)
                    s["cost"] += c
                    s["tin"] += u.get("input", 0) or 0; s["tout"] += u.get("output", 0) or 0
                    s["tcr"] += u.get("cacheRead", 0) or 0; s["tcw"] += u.get("cacheWrite", 0) or 0
                    if m.get("model"):
                        s["models"][m["model"]] += 1
                    texts, calls, spawned = [], [], []
                    for b in m.get("content") or []:
                        bt = b.get("type")
                        if bt == "text" and b.get("text", "").strip():
                            texts.append(b["text"])
                        elif bt == "toolCall":
                            name = b.get("name") or "?"
                            a = b.get("arguments") or {}
                            s["tools"][name] += 1
                            s["calls"] += 1
                            calls.append(name)
                            if name in ("read", "write", "edit") and not b.get("id"):
                                continue  # No way to match a result to this call.
                            if name == "read":
                                match = SKILL.fullmatch(str(a.get("path", "")))
                                if match:
                                    pending[b["id"]] = ("first_nstack_read", match[1] or match[2],
                                                        {"ts": ts, "turn": s["turn"], "call": s["calls"]})
                            elif name in ("write", "edit"):
                                targets = [a["path"]] if a.get("path") else re.findall(
                                    r"\[([^\]#]+)#[0-9A-F]{4}\]", str(a.get("input", "")))
                                p = ",".join(x for x in targets if not NOT_A_FILE.match(x))
                                if p and not own_report(s["cwd"], p):
                                    pending[b["id"]] = ("first_edit", p, {"ts": ts, "turn": s["turn"],
                                                        "cost_before": round(s["cost"], 2), "call": s["calls"]})
                            elif name == "task":
                                for tk in a.get("tasks") or []:
                                    spec = {"agent": tk.get("agent") or "task", "name": tk.get("name"),
                                            "len": len(tk.get("task") or ""),
                                            "head": (tk.get("task") or "")[:300],
                                            "ctxlen": len(a.get("context") or "")}
                                    s["tasks"].append(spec)
                                    spawned.append(spec)
                                if s["first_task"] is None:
                                    s["first_task"] = {"ts": ts, "turn": s["turn"], "cost_before": round(s["cost"], 2)}
                            elif name == "ask":
                                s["asks"] += 1
                            elif name == "todo":
                                s["todo_ops"] += 1
                    s["events"].append(("assistant", ts, "\n".join(texts), calls, c, spawned))
    return s


def subfiles(root_jsonl):
    d = root_jsonl[:-6]
    return sorted(glob.glob(d + "/**/*.jsonl", recursive=True)) if os.path.isdir(d) else []


def roots():
    for f in glob.glob(f"{HOME}/.omp/agent/sessions/*/*.jsonl"):
        proj = f.split("/sessions/")[1].split("/")[0]
        yield ("omp", proj, f)


def nstack_read(r):
    """Whether the root session read skill://nstack before its first edit, after it, never, or made no edit."""
    edit, read = r["first_edit"], r["first_nstack_read"]
    if edit is None:
        return "no edit"
    if read is None:
        return "never"
    return "before first edit" if read["call"] < edit["call"] else "after first edit"


def summarize(item, digests):
    src, proj, f = item
    r = parse(f)
    # Change logs live beside the agents, but only session files have a session header.
    subs = [s for x in subfiles(f) if (s := parse(x))["id"]]
    sub_cost = sum(x["cost"] + x["aux_cost"] for x in subs)
    sub_agents = Counter()
    for x in subs:
        sub_agents[(x["models"].most_common(1)[0][0] if x["models"] else "?")] += 1
    users = [e for e in r["events"] if e[0] == "user"]
    st, en = iso(r["start"] or ""), iso(r["end"] or "")
    rec = {
        "session_id": r["id"], **identity(r["cwd"], r["id"] or os.path.basename(f), r.get("job")),
        "key": f"{src}__{proj}__{os.path.basename(f)[:-6]}",
        "source": src, "project": proj, "file": f, "cwd": r["cwd"], "title": r["title"],
        "start": r["start"], "end": r["end"],
        "minutes": round((en - st).total_seconds() / 60, 1) if st and en else None,
        "user_turns": len(users),
        "first_prompt_chars": len(users[0][2]) if users else 0,
        "bridge_messages": r["bridge"],
        "root_cost": round(r["cost"] + r["aux_cost"], 4), "sub_cost": round(sub_cost, 4),
        "total_cost": round(r["cost"] + r["aux_cost"] + sub_cost, 4),
        "tokens_out": r["tout"] + sum(x["tout"] for x in subs),
        "tokens_in_total": r["tin"] + r["tcr"] + r["tcw"] + sum(x["tin"] + x["tcr"] + x["tcw"] for x in subs),
        "models": dict(r["models"]), "sub_models": dict(sub_agents), "n_subagents": len(subs),
        "tools": dict(r["tools"]), "sub_tools": dict(sum((x["tools"] for x in subs), Counter())),
        "skills": dict(r["skills"] + sum((x["skills"] for x in subs), Counter())),
        "asks": r["asks"], "todo_ops": r["todo_ops"], "compactions": r["compactions"],
        "writes": len(r["writes"]) + sum(len(x["writes"]) for x in subs),
        "md_writes": sum(1 for w in r["writes"] + [w for x in subs for w in x["writes"]] if str(w).endswith(".md")),
        "task_specs": r["tasks"],
        "first_edit": r["first_edit"], "first_task": r["first_task"],
        "first_nstack_read": r["first_nstack_read"], "nstack_read": nstack_read(r),
        "owner_run": (r["cwd"] or "").startswith(OWNERS),
        "first_sub_edit_ts": min((x["first_edit"]["ts"] for x in subs if x["first_edit"]), default=None),
        "subagents": [{"file": os.path.relpath(x["path"], f[:-6]), "title": x["title"],
                       "model": (x["models"].most_common(1)[0][0] if x["models"] else None),
                       "cost": round(x["cost"] + x["aux_cost"], 4), "tools": sum(x["tools"].values()),
                       "minutes": round((iso(x["end"]) - iso(x["start"])).total_seconds() / 60, 1)
                       if x["start"] and x["end"] and iso(x["start"]) and iso(x["end"]) else None}
                      for x in subs],
        "_mk_root": r["mkeys"], "_mk_sub": [k for x in subs for k in x["mkeys"]],
    }
    followups = [clip(mask(e[2]), 600) for e in users[1:]]
    return rec, render(rec, r) if digests else None, followups


def render(rec, r):
    L = []
    L.append(f"# {rec['source']}/{rec['project']} — {rec['title'] or '(untitled)'}")
    L.append(f"key: {rec['key']}  ")
    L.append(f"cwd: {rec['cwd']}  start: {rec['start']}  end: {rec['end']}  wall_min: {rec['minutes']}")
    L.append(f"cost: ${rec['total_cost']:.2f} (root ${rec['root_cost']:.2f}, {rec['n_subagents']} subagents ${rec['sub_cost']:.2f})"
             f"  models: {rec['models']}  sub_models: {rec['sub_models']}  compactions: {rec['compactions']}")
    top = ", ".join(f"{k} {v}" for k, v in Counter(rec["tools"]).most_common(12))
    L.append(f"root tools: {top}  | asks: {rec['asks']} todo_ops: {rec['todo_ops']} writes: {rec['writes']} (md {rec['md_writes']})")
    L.append(f"first root edit: {rec['first_edit']}  first spawn: {rec['first_task']}  first subagent edit: {rec['first_sub_edit_ts']}")
    if rec["skills"]:
        L.append(f"skills read: {rec['skills']}")
    L.append("")
    turn = 0
    pending = None  # accumulate assistant activity between user messages
    def flush():
        nonlocal pending
        if pending is None:
            return
        calls = Counter(pending["calls"])
        callstr = ", ".join(f"{k} {v}" for k, v in calls.most_common(8))
        L.append(f"### AGENT (turn {turn}) — ${pending['cost']:.2f}, {sum(calls.values())} tool calls [{callstr}]"
                 f", last @ {pending['last_ts']}")
        if pending["spawned"]:
            for tk in pending["spawned"][:25]:
                L.append(f"- spawned `{tk['agent']}` {tk['name'] or ''} (brief {tk['len']} chars): {clip(tk['head'], 200)!r}")
            if len(pending["spawned"]) > 25:
                L.append(f"- … {len(pending['spawned']) - 25} more spawns")
        if len(pending["texts"]) > 1:
            L.append("[first agent text this turn] " + clip(pending["texts"][0], 700))
            L.append("[final agent text this turn]")
        if pending["texts"]:
            L.append(clip(pending["texts"][-1], 1800))
        L.append("")
        pending = None
    for e in r["events"]:
        if e[0] == "user":
            flush()
            turn += 1
            limit = 7000 if turn == 1 else 2500
            L.append(f"### USER (turn {turn}) @ {e[1]}")
            L.append(clip(mask(e[2]), limit))
            L.append("")
        else:
            if pending is None:
                pending = {"calls": [], "cost": 0.0, "texts": [], "spawned": [], "last_ts": None}
            _, ts, txt, calls, c, spawned = e
            pending["calls"] += calls
            pending["cost"] += c
            pending["last_ts"] = ts
            pending["spawned"] += spawned
            if txt.strip():
                pending["texts"].append(txt)
    flush()
    if rec["subagents"]:
        L.append("### SUBAGENT SESSIONS (cost, tool calls, minutes)")
        for x in sorted(rec["subagents"], key=lambda x: -x["cost"])[:40]:
            L.append(f"- {x['file']} [{x['model']}] ${x['cost']:.2f}, {x['tools']} calls, {x['minutes']} min")
        L.append("")
    return "\n".join(L)


def run_dir(out, marker="sessions.jsonl"):
    """`out` if given; else today's directory under RUNS, with -2, -3, ... when it already holds `marker`."""
    if out:
        return os.path.abspath(out)
    base = os.path.normpath(os.path.join(RUNS, date.today().isoformat()))
    path, n = base, 1
    while os.path.exists(os.path.join(path, marker)):
        n += 1
        path = f"{base}-{n}"
    return path


def period_labels(splits):
    if not splits:
        return ["all"]
    day = timedelta(days=1)
    ends = [(date.fromisoformat(x) - day).isoformat() for x in splits]
    return ([f"before {splits[0]}"] + [f"{a} to {b}" for a, b in zip(splits, ends[1:])] + [f"{splits[-1]} on"])


def summary_table(recs, splits):
    """Markdown table, one column per period. Rows are defined in the plan's step 3 and counted over root sessions."""
    periods = [[] for _ in range(len(splits) + 1)]
    for rec in recs:
        periods[bisect_right(splits, (rec["start"] or "")[:10])].append(rec)

    def column(rs):
        edited = [r for r in rs if r["writes"] > 0]
        root_edit = [r for r in edited if r["first_edit"] is not None]
        ordinary = [r for r in edited if not r["owner_run"]]
        owner = [r for r in root_edit if r["owner_run"]]
        follow = [max(r["user_turns"] - 1, 0) for r in ordinary]
        unpriced = Counter()
        for r in rs:
            unpriced.update(r["unpriced_tokens"])
        return {
            "Root sessions": len(rs),
            "Edited a file": len(edited),
            "Read nstack before the first edit": sum(r["nstack_read"] == "before first edit" for r in root_edit),
            "Read nstack after the first edit": sum(r["nstack_read"] == "after first edit" for r in root_edit),
            "Never read nstack": sum(r["nstack_read"] == "never" for r in root_edit),
            "Owner runs that edited outside their run folder": len(owner),
            "Owner runs that read nstack before that edit": sum(r["nstack_read"] == "before first edit" for r in owner),
            "Used the `ask` tool": sum(r["asks"] > 0 for r in edited),
            "20 or more subagents": sum(r["n_subagents"] >= 20 for r in rs),
            "Subagents spawned": sum(r["n_subagents"] for r in rs),
            "Compacted at least once": sum(r["compactions"] > 0 for r in edited),
            "Follow-up messages": sum(follow),
            "Bridge messages": sum(r["bridge_messages"] for r in ordinary),
            "Sessions with 3 or more follow-ups": sum(n >= 3 for n in follow),
            "Recorded list prices": "${:,.0f}".format(sum(r["total_cost_dedup"] for r in rs)),
            "Tokens at zero or unknown price": "; ".join(f"{m}: {n:,}" for m, n in unpriced.most_common()) or "0",
        }

    cols = [column(p) for p in periods]
    lines = ["| | " + " | ".join(period_labels(splits)) + " |", "|---|" + "---|" * len(cols)]
    lines += [f"| {row} | " + " | ".join(str(c[row]) for c in cols) + " |" for row in cols[0]]
    return "\n".join(lines)


LIMITS = (
    "Follow-ups exclude owner runs and bridge notices. Dross can forward corrections over the bridge; "
    "read the originals before inferring user intent. Recorded prices are not a bill. "
    "The first-edit rows cover roots that edited files themselves. They compare successful "
    "write/edit calls with direct reads of the whole skill, in call order. Shell commands, partial reads and "
    "automatic skill loads are not counted. "
    "What an owner run writes inside its own run folder (its report, a question, DONE.txt) is not an edit. "
    "Credentials pasted into a message are masked in the output and remain in omp's own session logs."
)


def corrections(recs, followups):
    """Follow-up messages of root sessions that edited a file, newest session first, owner runs left out."""
    L = ["# Follow-up messages", ""]
    for rec in sorted(recs, key=lambda r: r["start"] or "", reverse=True):
        msgs = followups[rec["key"]]
        if rec["writes"] == 0 or rec["owner_run"] or not msgs:
            continue
        L += [f"## {(rec['start'] or '')[:10]} {rec['title'] or '(untitled)'}", f"cwd: {rec['cwd']}  key: {rec['key']}", ""]
        for m in msgs:
            L += ["> " + line for line in m.splitlines()] + [""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", action="append", default=[], metavar="YYYY-MM-DD")
    ap.add_argument("--since", default="", metavar="YYYY-MM-DD")
    ap.add_argument("--out")
    ap.add_argument("--jobs", metavar="FILE")
    ap.add_argument("--include-sandboxes", action="store_true")
    ap.add_argument("--digests", action="store_true")
    args = ap.parse_args()
    splits = sorted(args.split)
    for d in splits + ([args.since] if args.since else []):
        date.fromisoformat(d)
    jobs = {}
    current = os.path.join(HOME, ".dross", "core", "factory", "jobs.json")
    if args.jobs or os.path.isfile(current):
        with open(args.jobs or current) as f:
            jobs = json.load(f)
    out = run_dir(args.out)
    items = list(roots())
    print(f"{len(items)} root sessions", file=sys.stderr)
    os.makedirs(os.path.join(out, "md") if args.digests else out, exist_ok=True)
    recs, followups = [], {}
    with ProcessPoolExecutor(max_workers=10) as ex:
        for rec, md, fu in ex.map(summarize, items, repeat(args.digests), chunksize=4):
            if job := jobs.get(rec["session_id"]):
                rec.update(identity(rec["cwd"], rec["session_id"], job))
            if not args.include_sandboxes and rec["origin"] in ("test", "replay"):
                continue
            recs.append(rec)
            followups[rec["key"]] = fu
            if md is not None and (rec["start"] or "")[:10] >= args.since:
                with open(os.path.join(out, "md", rec["key"] + ".md"), "w") as fh:
                    fh.write(md)
    # Forked sessions copy their parent's history, so the same model call appears in several files.
    # Charge each call once, to the earliest session that contains it.
    seen = set()
    for rec in sorted(recs, key=lambda r: r["start"] or ""):
        parts = {}
        rec["unpriced_tokens"] = Counter()
        for part in ("root", "sub"):
            total = 0.0
            for k, c, model, zero in rec.pop(f"_mk_{part}"):
                if k not in seen:
                    seen.add(k)
                    total += c
                    if zero:
                        rec["unpriced_tokens"][model] += zero
            parts[part] = total
        rec["root_cost_dedup"] = round(parts["root"], 4)
        rec["sub_cost_dedup"] = round(parts["sub"], 4)
        rec["total_cost_dedup"] = round(parts["root"] + parts["sub"], 4)
    recs = [r for r in recs if (r["start"] or "")[:10] >= args.since]
    with open(os.path.join(out, "sessions.jsonl"), "w") as fh:
        for rec in recs:
            fh.write(json.dumps(rec) + "\n")
    table = summary_table(recs, splits) + "\n\n" + LIMITS + "\n"
    with open(os.path.join(out, "summary.md"), "w") as fh:
        fh.write(table)
    with open(os.path.join(out, "corrections.md"), "w") as fh:
        fh.write(corrections(recs, followups) + "\n")
    print(table)
    print(out)


if __name__ == "__main__":
    main()
