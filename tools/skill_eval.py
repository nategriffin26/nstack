#!/usr/bin/env python3
"""skill-eval: check which skills a model would choose from a store's catalog.

  skill-eval [--store S,...] [--runs N] [--model M]        score every case in the case file
  skill-eval --propose STORE:SKILL.md [--drop STORE:NAME]   score the store as it is and with the change, side by side
  skill-eval catalog STORE [--propose ...] [--drop ...]     print the catalog without calling a model

Global catalogs (no project or session overrides):
  omp     user and managed skills, full descriptions. Hidden and manual skills are readable by name but not listed.
  dross   Dross's agent_skills rows plus its built-ins, rendered by Dross's own formatSkillsCatalogInstruction
  brain   nbrain's skills, styles and built-ins as its MCP server instructions list them (first sentence, 200 chars)
  claude  ~/.claude/skills without disable-model-invocation skills

A case is one JSON line in the case file: {"id", "store", "request", "expect": [names], "allow": [names], "source"}.
Only listed names count. A missing required name is reported separately, not sent to the model.
A run passes when the reply includes every expected name and no extras except listed names in `allow`.
Scoring calls `omp -p` per case and run. It tests selection from a list, not actual skill reads.
"""
import argparse, concurrent.futures, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from typing import NamedTuple

HOME = Path.home()
OMP = HOME / ".bun" / "bin" / "omp"
CASES = HOME / "Projects" / "nstack" / "local" / "evals" / "skill-routing" / "cases.jsonl"
DROSS = HOME / "Projects" / "dross"
NBRAIN = HOME / "Projects" / "nbrain"
BRAIN_CONTEXT = Path(os.environ.get("BRAIN_CONTEXT") or HOME / ".brain" / "context")
OMP_AGENT = HOME / ".omp" / "agent"
STORES = ("omp", "dross", "brain", "claude")
ROUTER_MODEL = "anthropic/claude-opus-5-5"
ROUTER_TASK = (
    "You are the assistant in this session and have just received the user's message below. Before doing anything "
    "else, decide which of the skills listed above you would load for it. Reply with only a JSON object: "
    '{"skills": [<exact skill names>]}, an empty list when none applies.')


class Catalog(NamedTuple):
    text: str
    visible: set[str]
    hidden: frozenset[str] = frozenset()


# ---- SKILL.md frontmatter -------------------------------------------------------------------------------------------

def frontmatter(text):
    """Top-level scalar keys of a SKILL.md's YAML frontmatter, as a YAML parser yields them (plain, quoted, folded and
    literal block scalars; nested maps are skipped)."""
    m = re.match(r"^---\r?\n(.*?)\r?\n---", text, re.S)
    if not m:
        raise ValueError("no frontmatter")
    lines, out, i = m.group(1).split("\n"), {}, 0
    while i < len(lines):
        km = re.match(r"^([A-Za-z_][\w-]*):[ \t]*(.*)$", lines[i])
        i += 1
        if not km:
            continue
        key, raw = km.group(1), km.group(2).rstrip()
        if re.fullmatch(r"[>|][+-]?", raw):
            block = []
            while i < len(lines) and (not lines[i].strip() or lines[i].startswith((" ", "\t"))):
                block.append(lines[i]); i += 1
            while block and not block[-1].strip():
                block.pop()
            indent = min(len(b) - len(b.lstrip()) for b in block if b.strip()) if block else 0
            body = [b[indent:] for b in block]
            value = " ".join(b for b in body if b) if raw[0] == ">" else "\n".join(body)
            out[key] = value if raw.endswith("-") else value + "\n"
        elif raw.startswith('"'):
            out[key] = json.loads(raw)
        elif raw.startswith("'"):
            out[key] = raw[1:-1].replace("''", "'")
        elif raw:
            out[key] = raw
    return out


def read_skill(path):
    fm = frontmatter(Path(path).read_text())
    return {"name": fm["name"], "description": fm.get("description", ""), "fm": fm}


def truthy(value):
    return str(value).strip().lower() == "true"


# ---- stores ---------------------------------------------------------------------------------------------------------

# Use the same YAML and glob implementation as omp, including inline lists and brace patterns.
OMP_FILTER = """
const file = Bun.file(process.argv[1]);
const cfg = await file.exists() ? Bun.YAML.parse(await file.text()) ?? {} : {};
const { enabled = true, includeSkills = [], ignoredSkills = [], manualSkills = [] } = cfg.skills ?? {};
const disabled = new Set(cfg.disabledExtensions);
const matches = (patterns, name) => patterns.some(p => new Bun.Glob(p).match(name));
const names = JSON.parse(await Bun.stdin.text()).filter(name =>
  enabled && !disabled.has(`skill:${name}`) && !matches(ignoredSkills, name) &&
  (!includeSkills.length || matches(includeSkills, name)));
console.log(JSON.stringify(names.map(name => [name, matches(manualSkills, name)])));
"""


def hidden(skill):
    return any(truthy(skill["fm"].get(key)) for key in ("hide", "disable-model-invocation", "disableModelInvocation"))


def omp_skills():
    seen = {}
    for root in (OMP_AGENT / "skills", HOME / ".agents" / "skills", OMP_AGENT / "managed-skills"):
        for p in sorted(root.glob("*/SKILL.md")) if root.is_dir() else []:
            s = read_skill(p)
            seen.setdefault(s["name"], s)
    return list(seen.values())


def omp_catalog(skills):
    # Filter after applying proposals: replacing a listed skill can hide it, and a draft
    # outside includeSkills would not become available merely by installing it.
    out = subprocess.run(["bun", "-e", OMP_FILTER, OMP_AGENT / "config.yml"],
                         input=json.dumps([s["name"] for s in skills]), check=True, capture_output=True, text=True)
    manual = dict(json.loads(out.stdout))
    listed, direct = {}, set()
    for skill in skills:
        name = skill["name"]
        if name not in manual:
            if skill.get("proposed"):
                print(f"  omp: config excludes {name}; skill://{name} would not load", file=sys.stderr)
            continue
        if hidden(skill) or manual[name]:
            direct.add(name)
        else:
            listed[name] = skill["description"]
    text = ""
    if listed:
        text = "# Skills & Rules\nMatching skill → MUST read skill://<name> first.\n<skills>\n" + "".join(
            f"- {name}: {listed[name]}\n" for name in sorted(listed)) + "</skills>"
    return Catalog(text, set(listed), frozenset(direct))


def dross_rows():
    sql = ("select coalesce(json_agg(json_build_object('name',name,'description',description) "
           "order by name),'[]') from agent_skills where source='user'")
    out = subprocess.run(["docker", "exec", "dross-postgres-1", "psql", "-U", "dross", "-d", "dross", "-At", "-c", sql],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


DROSS_RENDER = """
import { formatSkillsCatalogInstruction, mergeBuiltinSkills, skillCatalogLine } from "%s/packages/core/src/agent-skill.ts";
import { BUILTIN_AGENT_SKILLS } from "%s/packages/adapters/src/builtin-skills.ts";
const rows = JSON.parse(await Bun.stdin.text());
const skills = mergeBuiltinSkills(BUILTIN_AGENT_SKILLS, rows);
const text = formatSkillsCatalogInstruction(skills) ?? "";
const visible = skills.filter(s => text.includes("\\n" + skillCatalogLine(s) + "\\n")).map(s => s.name);
console.log(JSON.stringify({ text, visible }));
"""


def dross_catalog(rows):
    out = subprocess.run([str(HOME / ".bun" / "bin" / "bun"), "-e", DROSS_RENDER % (DROSS, DROSS)],
                         input=json.dumps(rows), check=True, capture_output=True, text=True).stdout
    d = json.loads(out)
    return Catalog(d["text"], set(d["visible"]))


def brain_skills():
    out = []
    for prefix, root in (("skills", BRAIN_CONTEXT / "skills"), ("styles", BRAIN_CONTEXT / "styles"), ("nbrain", NBRAIN / "skills")):
        for p in sorted(root.glob("*/SKILL.md")) if root.is_dir() else []:
            s = read_skill(p)
            meta = re.search(r"^metadata:\n((?:[ \t]+.*\n?)*)", re.match(r"^---\n(.*?)\n---", p.read_text(), re.S).group(1) + "\n", re.M)
            kind = re.search(r"^[ \t]+kind:[ \t]*(\S+)", meta.group(1), re.M) if meta else None
            default = re.search(r"^[ \t]+default:[ \t]*['\"]?true", meta.group(1), re.M) if meta else None
            s["path"] = f"{prefix}/{p.parent.name}"
            s["kind"] = kind.group(1).strip("'\"") if kind else ("style" if prefix == "styles" else "skill")
            s["default"] = bool(default)
            s["design"] = (p.parent / "DESIGN.md").is_file()
            out.append(s)
    return out


def first_sentence(text):
    m = re.match(r"^.*?[.!?](?=\s|$)", text.strip(), re.S)
    return re.sub(r"\s+", " ", m.group(0) if m else text.strip())[:200]


def brain_catalog(skills):
    """nbrain's skillsInstructions (src/skills/mcp.ts): one line per entry until ~1,500 chars, then names only."""
    text = ("\n\nSkills and styles: before work one covers, load it with skill_get (or resources/read of its "
            "skill:// URI) and follow it; 1-3 per task.")
    rest = []
    for s in skills:
        kind = s["kind"]
        details = kind + (", design system" if s["design"] else "")
        if s["default"]:
            details += f", the default when no {kind} is named"
        label = f"{s['path']} ({details})"
        line = f"\n- {label}: {first_sentence(s['description'])}"
        if rest or len(text) + len(line) > 1500:
            rest.append(s["path"])
        else:
            text += line
    if rest:
        text += "\n- Also: " + ", ".join(rest)
    return Catalog(text.strip() if skills else "", {s["path"] for s in skills})


def claude_skills():
    return [read_skill(p) for p in sorted((HOME / ".claude" / "skills").glob("*/SKILL.md"))]


def claude_catalog(skills):
    listed = {s["name"]: re.sub(r"\s+", " ", s["description"]).strip()[:1536] for s in skills if not hidden(s)}
    text = "<available_skills>\n" + "".join(f"- {n}: {d}\n" for n, d in sorted(listed.items())) + "</available_skills>"
    return Catalog(text, set(listed))


def apply_changes(store, skills, proposals, drops):
    """The store's skill list with proposed SKILL.md files swapped in (by name) and dropped names removed."""
    key = "path" if store == "brain" else "name"
    skills = [s for s in skills if s[key] not in drops]
    for path in proposals:
        p = read_skill(path)
        if store == "omp":
            p["proposed"] = True
        if store == "brain":
            old = next((s for s in skills if s["name"] == p["name"]), None)
            p.update(path=old["path"] if old else f"skills/{p['name']}", kind=old["kind"] if old else "skill",
                     default=old["default"] if old else False, design=old["design"] if old else (Path(path).parent / "DESIGN.md").is_file())
        at = next((i for i, s in enumerate(skills) if s[key] == p[key]), None)
        if at is None:
            skills.append(p)
        else:
            skills[at] = p
    return skills


def catalog(store, proposals=(), drops=()):
    if store == "omp":
        return omp_catalog(apply_changes(store, omp_skills(), proposals, drops))
    if store == "dross":
        return dross_catalog(apply_changes(store, dross_rows(), proposals, drops))
    if store == "brain":
        return brain_catalog(apply_changes(store, brain_skills(), proposals, drops))
    if store == "claude":
        return claude_catalog(apply_changes(store, claude_skills(), proposals, drops))
    raise SystemExit(f"unknown store {store}; stores: {', '.join(STORES)}")


# ---- routing --------------------------------------------------------------------------------------------------------

ROUTE_SCHEMA = json.dumps({"type": "object", "required": ["skills"], "additionalProperties": False,
                          "properties": {"skills": {"type": "array", "items": {"type": "string"}}}})


def model_call(model, system, user, thinking):
    cmd = [str(OMP), "-p", "--no-session", "--no-title", "--no-tools", "--no-skills", "--no-context-files",
           "--no-rules", "--no-extensions", "--no-lsp", "--thinking", thinking, "--model", model,
           "--system-prompt", system, "--output-schema", ROUTE_SCHEMA, user]
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir(), timeout=180)
    if r.returncode != 0:
        raise RuntimeError(f"omp -p failed ({r.returncode}): {r.stderr.strip()[-400:]}")
    return r.stdout


def route(model, catalog_text, request):
    # Opus 5.5 cannot turn thinking off: omp 19.4.9 sends effort low for both "off" and "low", so ask for what is sent.
    out = model_call(model, f"{catalog_text}\n\n{ROUTER_TASK}", request, thinking="low")
    try:
        reply = json.loads(out)
    except json.JSONDecodeError as e:
        raise RuntimeError("router reply is not JSON") from e
    picks = reply.get("skills") if isinstance(reply, dict) else None
    if not isinstance(picks, list) or not all(isinstance(name, str) for name in picks):
        raise RuntimeError("expected a router reply with a 'skills' list of names")
    return sorted(set(picks))


def load_cases(path, stores):
    cases = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    return [c for c in cases if c["store"] in stores]


def score(model, store, listing, cases, runs, pool):
    jobs = []
    for c in cases:
        want = set(c["expect"])
        unavailable = want - listing.visible
        allowed = want | set(c.get("allow", []))
        for name in sorted(allowed - listing.visible):
            status = "hidden" if name in listing.hidden else "absent"
            effect = "unavailable, no call" if name in want else "ignored in allow"
            print(f"  {store} {c['id']}: {name} {status} ({effect})", file=sys.stderr)
        pending = [] if unavailable else [pool.submit(route, model, listing.text, c["request"]) for _ in range(runs)]
        jobs.append((c, want, allowed & listing.visible, pending))
    results = []
    for c, want, allowed, pending in jobs:
        picks = []
        for job in pending:
            try:
                picks.append(job.result())
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                print(f"  {store} {c['id']}: failed trial: {exc}", file=sys.stderr)
                picks.append(None)
        passed = sum(p is not None and want <= set(p) <= allowed for p in picks)
        results.append({"id": c["id"], "expect": sorted(want), "picks": picks, "passed": passed, "runs": len(picks),
                        "unavailable": sorted(want - listing.visible), "request": c["request"]})
    return results


def short(text, width=90):
    t = re.sub(r"\s+", " ", text).strip()
    return t if len(t) <= width else t[: width - 1] + "\u2026"


def report(store, label, results):
    unavailable = sum(bool(r["unavailable"]) for r in results)
    errors = sum(r["picks"].count(None) for r in results)
    # Keep the same denominator even when the proposal removes a required skill.
    passed = sum(r["passed"] / r["runs"] for r in results if r["runs"])
    rate = f"{passed / len(results):5.1%}" if results else "n/a"
    print(f"{store:<7} {label:<9} {rate}  ({len(results)} cases, {unavailable} unavailable, {errors} failed calls)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="run", choices=["run", "catalog"])
    ap.add_argument("catalog_store", nargs="?")
    ap.add_argument("--store", default=",".join(STORES), help="comma-separated stores (default: all)")
    ap.add_argument("--cases", default=str(CASES))
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--model", default=ROUTER_MODEL, help=f"router model (default {ROUTER_MODEL})")
    ap.add_argument("--jobs", type=int, default=4, help="concurrent router calls")
    ap.add_argument("--propose", action="append", default=[], metavar="STORE:SKILL.md")
    ap.add_argument("--drop", action="append", default=[], metavar="STORE:NAME")
    ap.add_argument("--json", metavar="PATH", help="write every case's picks here")
    a = ap.parse_args()
    for change in a.propose + a.drop:
        store, _, value = change.partition(":")
        if store not in STORES or not value:
            ap.error(f"expected STORE:VALUE, got {change!r}")

    def changes(store):
        pick = lambda items: [v.split(":", 1)[1] for v in items if v.split(":", 1)[0] == store]
        return pick(a.propose), pick(a.drop)

    if a.command == "catalog":
        store = a.catalog_store or sys.exit("usage: skill-eval catalog <store>")
        listing = catalog(store, *changes(store))
        if listing.hidden:
            print("Readable by name, not listed: " + ", ".join(sorted(listing.hidden)), file=sys.stderr)
        print(listing.text)
        return

    stores = [s.strip() for s in a.store.split(",") if s.strip()]
    changed = {s for s in STORES if any(v.startswith(s + ":") for v in a.propose + a.drop)}
    if changed:
        stores = [s for s in stores if s in changed] or sorted(changed)
    cases = load_cases(a.cases, stores)
    out = {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for store in stores:
            mine = [c for c in cases if c["store"] == store]
            if not mine:
                print(f"{store:<7} no cases")
                continue
            current = catalog(store)
            proposed = catalog(store, *changes(store)) if store in changed else None
            if proposed and proposed.text == current.text:
                print(f"{store:<7} catalog unchanged; no model calls")
                continue
            base = score(a.model, store, current, mine, a.runs, pool)
            report(store, "current", base)
            out[store] = {"current": base}
            if proposed:
                new = score(a.model, store, proposed, mine, a.runs, pool)
                report(store, "proposed", new)
                out[store]["proposed"] = new
                for b, n in zip(base, new):
                    if not b["runs"] or not n["runs"]:
                        if b["unavailable"] != n["unavailable"]:
                            print(f"  {b['id']}: unavailable {b['unavailable']} -> {n['unavailable']}")
                    elif b["passed"] != n["passed"]:
                        print(f"  {'better' if n['passed'] > b['passed'] else 'worse ':<6} {b['id']}: {b['passed']}/{b['runs']} -> "
                              f"{n['passed']}/{n['runs']}  expect {b['expect'] or '[]'}  now {n['picks'][0] or '[]'}  | {short(b['request'], 60)}")
            final = out[store].get("proposed", base)
            for r in final:
                if r["passed"] < r["runs"]:
                    print(f"  miss {r['id']}: {r['passed']}/{r['runs']}  expect {r['expect'] or '[]'}  got "
                          f"{' | '.join('error' if p is None else ','.join(p) or '[]' for p in r['picks'])}  | {short(r['request'], 60)}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
