#!/usr/bin/env python3
"""web: search and read the web for research, with a ledger of what each lane read.

  web search "<query>" [--type T] [--site D,..] [--exclude D,..] [--after DATE] [--before DATE]
             [--recency day|week|month|year] [--limit N] [--deep] [--provider P] [--json]
  web read <url>... [--grep REGEX] [--context N] [--max-chars N] [--fresh] [--no-archive] [--json]
  web crawl <url> [--limit N] [--max-depth N] [--include REGEX] [--exclude REGEX] [--entire-domain] [--grep REGEX]
  web map <url> [--search TEXT] [--limit N]
  web github <owner>/<repo> [<path>] [--ref R] [--tree] [--filter S] [--grep REGEX]
  web x read|thread|replies|timeline|search <url|id|handle|query> [rsrc flags]
  web reddit <thread-or-comment-url> [--comments N] [--backend ego-browser]   web reddit search "<query>"
  web hn search|read ...   web youtube search|read ...   web linkedin read <url>   web appstore search|read ...
  web check <run-dir | dossier.json | note.md | MAP.md>
  web digest <run-dir | dossier.json> [--claims A-B]
  web save <NOTE.md | SYNTHESIS.md | MAP.md | run-dir> [--title T] [--why W]
  web prior "<question>" [--limit N]
  web log [--since DATE]    web keys [--test]    web gc [--days N]    web mcp

Search asks Exa; when Exa fails it falls back to Keenable (keyless), TinyFish, Brave, Serper, then Parallel,
and says which answered. Read serves a stored copy under a day old, else PDFs through PyMuPDF4LLM
(tools/pdf_text.py) and other pages through firecrawl-local on this Mac, then TinyFish, Exa,
then the Wayback Machine; X post URLs are read through rsrc
first. Crawl and map run firecrawl-local with its cloud off and robots.txt honoured. The x,
reddit, hn, youtube, linkedin and appstore commands run rsrc (github.com/SamuelZ12/research-sources)
on its public routes only. Every page read is saved under $WEB_HOME/pages and
logged per lane (--lane or WEB_LANE; a run's lanes are <run-slug>/<Lane>) in
$WEB_HOME/ledger.db, which check, digest and log read. check also has a decision model
(Jev, via OpenRouter) score each claim against its cited pages; LOW_SUPPORT marks weak ones.
$WEB_HOME defaults to ~/.omp/local/web. Keys come from the environment or ~/.omp/agent/keys.env.

Exit 75: transient (rate limit or outage); re-run the same command. Exit 1: fatal.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import functools
import hashlib
import http.client
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

WEB_HOME = os.path.expanduser(os.environ.get("WEB_HOME") or "~/.omp/local/web")
LEDGER_PATH = os.path.join(WEB_HOME, "ledger.db")
STORE_PATH = os.path.join(WEB_HOME, "pages")
KEYS_FILE = os.path.expanduser("~/.omp/agent/keys.env")
# Provider endpoints; the overrides let tests point them at a local server.
EXA_URL = os.environ.get("WEB_EXA_URL") or "https://api.exa.ai"
KEENABLE_URL = os.environ.get("WEB_KEENABLE_URL") or "https://api.keenable.ai"
SEARCH_URL = os.environ.get("WEB_TINYFISH_SEARCH_URL") or "https://api.search.tinyfish.ai"
FETCH_URL = os.environ.get("WEB_TINYFISH_FETCH_URL") or "https://api.fetch.tinyfish.ai"
DECISIONS_URL = os.environ.get("WEB_DECISIONS_URL") or "https://openrouter.ai/api/alpha/decisions"
MAX_FETCH_URLS = 10
RETRY_STATUS = (500, 503, 504)
WINDOW = 60.0
EX_RETRYABLE = 75  # EX_TEMPFAIL
DEFAULT_MAX_CHARS = 12000
DEFAULT_GREP_CONTEXT = 400   # chars each side of a --grep match
MAX_GREP_WINDOWS = 12
DIGEST_SOFT_LIMIT = 45000   # paginate above this
DIGEST_HARD_LIMIT = 50000   # the harness elides output above this
MAX_SELECTORS = 20
SNIPPET_CHARS = 320         # keeps a 10-result search near 5k chars
STORE_MAX_AGE = 24 * 3600   # older stored copies are read again (prices, versions, thin reads)
THIN_CHARS = 200            # a read this short is often a JS stub: the next route is asked too
THIN_PAGE_CHARS = 500       # check warns on a citation whose best read is shorter

# TinyFish's published per-key ceilings (30 searches, 150 fetched URLs a
# minute), minus one slot of slack for clock jitter between our window and theirs.
LIMITS = {"search": 29, "fetch": 145}
DEFAULT_MAX_WAIT = float(os.environ.get("WEB_MAX_WAIT") or "240")

# Lane identity for the durable log. main() overwrites LANE from --lane.
LANE = os.environ.get("WEB_LANE") or "unknown"
CWD = os.getcwd()


class Retryable(Exception):
    """Transient failure. Re-running the command will work."""


class RateLimited(Retryable):
    """Every pooled TinyFish key is at its per-minute ceiling."""


class Fatal(Exception):
    """Auth, validation, or unrecoverable API failure. Retrying will not help."""


class HTTPFailure(OSError):
    def __init__(self, code: int, detail: str, retry_after: str | None = None):
        super().__init__(f"HTTP {code}: {detail}")
        self.code = code
        self.retry_after = retry_after


def note(msg: str) -> None:
    print(f"[web] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- keys

def key_from_file(var: str) -> str:
    try:
        with open(KEYS_FILE, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(rf'\s*(?:export\s+)?{var}=["\']?([^"\'\s]*)', line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return ""


def env_key(var: str) -> str:
    return (os.environ.get(var) or key_from_file(var)).strip()


def load_keys() -> list[str]:
    """The free TinyFish pool. Limits are per key, so each key adds a full
    30 searches and 150 fetched URLs a minute."""
    keys: list[str] = []
    for k in re.split(r"[,\s]+", env_key("TINYFISH_API_KEYS")):
        if k and k not in keys:
            keys.append(k)
    if not keys:
        raise Fatal(f"No TinyFish pool: set TINYFISH_API_KEYS (comma-separated) in {KEYS_FILE}")
    return keys


def key_id(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()[:12]


# ----------------------------------------------------------------- urls

def canon_url(url: str) -> str:
    """Store identity: scheme, `www.`, fragment and trailing slash stripped,
    host lowercased. Query strings stay (Reddit sorts are distinct pages)."""
    u = re.sub(r"#.*$", "", (url or "").strip())
    m = re.match(r"^(?:[a-z][a-z0-9+.-]*://)?(?:www\.)?([^/?]+)(.*)$", u, re.I)
    if not m:
        return u
    return m.group(1).lower() + m.group(2).rstrip("/")


_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|dclid|gbraid|wbraid|msclkid|yclid|mc_cid|mc_eid|"
                       r"igshid|ref|ref_src|ref_url|uo)$", re.I)


def cite_key(url: str) -> str:
    """Citation identity for `check`: canon_url without tracking parameters,
    plus the equivalences a worker legitimately blurs: arxiv abs/pdf/html
    (version and .pdf dropped), GitHub blob/raw across refs, Hugging Face
    blob/raw/resolve, an X post on x.com or twitter.com, a YouTube video by
    any of its URL forms, and a Reddit thread or comment with or without its slug."""
    k = canon_url(url)
    if "?" in k:
        base, query = k.split("?", 1)
        keep = [p for p in query.split("&") if p and not _TRACKING.match(p.split("=", 1)[0])]
        k = base.rstrip("/") + ("?" + "&".join(keep) if keep else "")
    m = re.match(r"^arxiv\.org/(?:abs|pdf|html)/([0-9.]+?)(?:v\d+)?(?:\.pdf)?$", k)
    if m:
        return f"arxiv:{m.group(1)}"
    m = re.match(r"^github\.com/([^/]+)/([^/]+)/(?:blob|raw)/[^/]+/(.+)$", k)
    if m:
        return f"github:{m.group(1)}/{m.group(2)}/{m.group(3)}"
    m = re.match(r"^raw\.githubusercontent\.com/([^/]+)/([^/]+)/(?:refs/heads/)?[^/]+/(.+)$", k)
    if m:
        return f"github:{m.group(1)}/{m.group(2)}/{m.group(3)}"
    m = re.match(r"^huggingface\.co/([^/]+/[^/]+)/(?:blob|raw|resolve)/[^/]+/(.+)$", k)
    if m:
        return f"hf:{m.group(1)}/{m.group(2)}"
    m = re.match(r"^(?:mobile\.)?(?:x|twitter)\.com/[^/?]+/(?:status|statuses|article)/(\d+)", k)
    if m:
        return f"x:{m.group(1)}"
    # A video by any URL form, but not a link to one of its comments (lc=), which a video read does not hold.
    m = re.match(r"^(?:(?:m|music)\.)?youtube\.com/(?:watch\?(?!(?:.*&)?lc=)(?:[^#]*&)?v=|shorts/|live/|embed/)([\w-]{11})", k) \
        or re.match(r"^youtu\.be/([\w-]{11})(?!.*[?&]lc=)", k)
    if m:
        return f"youtube:{m.group(1)}"
    m = re.match(r"^(?:old\.|new\.|np\.)?reddit\.com/(?:r/[^/]+/)?comments/([a-z0-9]+)(?:/[^/?]*(?:/([a-z0-9]+))?)?", k) \
        or re.match(r"^redd\.it/([a-z0-9]+)()$", k)
    if m:
        return f"reddit:{m.group(1)}" + (f"/{m.group(2)}" if m.group(2) else "")
    return k


def store_paths(url: str, fmt: str = "markdown") -> tuple[str, str]:
    h = hashlib.sha1(canon_url(url).encode()).hexdigest()[:16]
    ext = {"markdown": "md", "html": "html", "json": "json"}[fmt]
    return os.path.join(STORE_PATH, f"{h}.{ext}"), os.path.join(STORE_PATH, f"{h}.meta.json")


# -------------------------------------------------------------- ledger

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS calls(surface TEXT, kid TEXT, ts REAL, cost INTEGER)",
    "CREATE INDEX IF NOT EXISTS calls_idx ON calls(surface, ts)",
    "CREATE TABLE IF NOT EXISTS blocks(surface TEXT, kid TEXT, until REAL, PRIMARY KEY(surface, kid))",
    # Durable record of what was read, never pruned by the rate window.
    "CREATE TABLE IF NOT EXISTS pages(ts REAL, lane TEXT, cwd TEXT, url TEXT, final_url TEXT, "
    "title TEXT, chars INTEGER, status TEXT, error TEXT, path TEXT, surface TEXT)",
    "CREATE INDEX IF NOT EXISTS pages_idx ON pages(lane, ts)",
    "CREATE TABLE IF NOT EXISTS queries(ts REAL, lane TEXT, cwd TEXT, query TEXT, params TEXT, "
    "provider TEXT, n INTEGER)",
    "CREATE INDEX IF NOT EXISTS queries_idx ON queries(lane, ts)",
    # Claim-support scores from the decision model, keyed by model, claim and page text.
    "CREATE TABLE IF NOT EXISTS support(key TEXT PRIMARY KEY, p REAL, ts REAL)",
)


class Ledger:
    """Cross-process token bucket for the TinyFish pool over one SQLite file,
    plus the durable per-lane record of pages read and searches run."""

    def __init__(self, path: str = LEDGER_PATH):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        # Concurrent first-run processes race on WAL conversion and DDL; SQLite
        # returns SQLITE_BUSY for those regardless of busy_timeout.
        for attempt in range(20):
            try:
                db = sqlite3.connect(path, timeout=30, isolation_level=None)
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA busy_timeout=30000")
                if db.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                    db.execute("PRAGMA journal_mode=WAL")
                for ddl in SCHEMA:
                    db.execute(ddl)
                self.db = db
                return
            except sqlite3.OperationalError:
                time.sleep(0.05 + 0.05 * attempt)
        raise Fatal(f"ledger unavailable at {path}")

    def _snapshot(self, surface: str, now: float) -> tuple[dict, dict, dict]:
        self.db.execute("DELETE FROM calls WHERE ts < ?", (now - WINDOW,))
        self.db.execute("DELETE FROM blocks WHERE until <= ?", (now,))
        load = {r[0]: r[1] for r in self.db.execute(
            "SELECT kid, SUM(cost) FROM calls WHERE surface=? GROUP BY kid", (surface,))}
        blocked = {r[0]: r[1] for r in self.db.execute(
            "SELECT kid, until FROM blocks WHERE surface=?", (surface,))}
        oldest = {r[0]: r[1] for r in self.db.execute(
            "SELECT kid, MIN(ts) FROM calls WHERE surface=? GROUP BY kid", (surface,))}
        return load, blocked, oldest

    def acquire(self, surface: str, keys: list[str], cost: int, max_wait: float) -> str:
        """Reserve `cost` units on the least-loaded healthy key, waiting if the
        whole pool is saturated. Raises RateLimited rather than dropping work."""
        limit = LIMITS[surface]
        if cost > limit:
            raise Fatal(f"{surface} request of {cost} units exceeds the "
                        f"{limit}/min per-key ceiling")
        start = time.time()
        announced = False
        while True:
            now = time.time()
            self.db.execute("BEGIN IMMEDIATE")
            try:
                load, blocked, oldest = self._snapshot(surface, now)
                free = [k for k in keys if key_id(k) not in blocked]
                best = min(free, key=lambda k: load.get(key_id(k), 0)) if free else None
                if best is not None and load.get(key_id(best), 0) + cost <= limit:
                    self.db.execute("INSERT INTO calls VALUES (?,?,?,?)",
                                    (surface, key_id(best), now, cost))
                    self.db.execute("COMMIT")
                    if announced:
                        note(f"{surface} capacity acquired after {now - start:.0f}s")
                    return best
                waits = [oldest[key_id(k)] + WINDOW - now
                         for k in free if key_id(k) in oldest]
                waits += [u - now for u in blocked.values()]
                self.db.execute("COMMIT")
            except sqlite3.Error:
                self.db.execute("ROLLBACK")
                raise
            if time.time() - start >= max_wait:
                raise RateLimited(
                    f"no TinyFish {surface} capacity across {len(keys)} keys after "
                    f"{max_wait:.0f}s of waiting")
            if not announced:
                note(f"all {len(keys)} TinyFish keys at the {limit}/min {surface} limit; "
                     f"waiting up to {max_wait:.0f}s for a slot")
                announced = True
            time.sleep(min(max(min(waits) if waits else 1.0, 0.25), 5.0))

    def penalize(self, surface: str, key: str, retry_after: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO blocks VALUES (?,?,?)",
                        (surface, key_id(key), time.time() + max(retry_after, 5.0)))

    def report(self, keys: list[str]) -> None:
        now = time.time()
        for surface in ("search", "fetch"):
            self.db.execute("BEGIN IMMEDIATE")
            load, blocked, _ = self._snapshot(surface, now)
            self.db.execute("COMMIT")
            print(f"tinyfish {surface} (limit {LIMITS[surface]}/min per key):")
            for k in keys:
                kid = key_id(k)
                state = f"blocked {blocked[kid] - now:.0f}s" if kid in blocked else "ok"
                print(f"  {kid} …{k[-6:]}  used {load.get(kid, 0):>4}  {state}")

    # -- durable record -------------------------------------------------

    def record_page(self, *, url: str, final_url: str | None, title: str | None,
                    chars: int, status: str, error: str | None, path: str | None,
                    surface: str) -> None:
        self.db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (time.time(), LANE, CWD, url, final_url, title, chars,
                         status, error, path, surface))

    def record_query(self, query: str, params: dict, provider: str, n: int) -> None:
        self.db.execute("INSERT INTO queries VALUES (?,?,?,?,?,?,?)",
                        (time.time(), LANE, CWD, query, json.dumps(params, sort_keys=True),
                         provider, n))

    def _rows(self, table: str, lane: str | None, since: float | None) -> list[sqlite3.Row]:
        where, args = [], []
        if lane is not None:
            where.append("lane=?")
            args.append(lane)
        if since is not None:
            where.append("ts>=?")
            args.append(since)
        sql = f"SELECT * FROM {table}" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts"
        return list(self.db.execute(sql, args))

    def pages(self, lane: str | None = None, since: float | None = None) -> list[sqlite3.Row]:
        return self._rows("pages", lane, since)

    def queries(self, lane: str | None = None, since: float | None = None) -> list[sqlite3.Row]:
        return self._rows("queries", lane, since)

    def counts(self) -> dict[str, int]:
        return {t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("calls", "blocks", "pages", "queries")}

    def gc(self, cutoff: float) -> tuple[int, int]:
        p = self.db.execute("DELETE FROM pages WHERE ts < ?", (cutoff,)).rowcount
        q = self.db.execute("DELETE FROM queries WHERE ts < ?", (cutoff,)).rowcount
        return p, q


LEDGER = Ledger()


def distinct_pages(rows: list[sqlite3.Row]) -> list[dict]:
    """One entry per distinct canonical URL, in first-seen order. An `ok`
    row wins over failures; the latest ok row supplies chars and path."""
    out: dict[str, dict] = {}
    for r in rows:
        k = canon_url(r["url"] or "")
        d = out.get(k)
        if d is None:
            d = out[k] = {"key": k, "url": r["url"], "final_url": r["final_url"],
                          "status": "failed", "chars": 0, "path": None, "error": None,
                          "surface": r["surface"], "lane": r["lane"], "ts": r["ts"],
                          "reads": 0, "failures": 0}
        d["reads"] += 1
        d["failures"] += r["status"] != "ok"
        if r["status"] == "ok":
            d.update(status="ok", chars=r["chars"], path=r["path"], error=None,
                     final_url=r["final_url"] or d["final_url"], surface=r["surface"])
        elif d["status"] != "ok":
            d["error"] = r["error"]
    return list(out.values())


# ------------------------------------------------------------ run scope
#
# Lane names recur across runs (CounterThesis, VerifyA), so a run's rows are
# the ones under <run-slug>/<Lane>, else under the bare <Lane> at or after the
# run dir's first file.

def run_dir_of(path: str) -> str:
    d = os.path.dirname(os.path.abspath(path))
    return os.path.dirname(d) if os.path.basename(d) == "verify" else d


@functools.lru_cache(maxsize=None)
def run_of(run_dir: str) -> tuple[str, float]:
    """(run slug, start): the dir's name and its earliest file time."""
    times = []
    for root, dirs, names in os.walk(run_dir):
        for n in [""] + dirs + names:
            try:
                st = os.stat(os.path.join(root, n))
            except OSError:
                continue
            times.append(min(getattr(st, "st_birthtime", st.st_mtime), st.st_mtime))
    return os.path.basename(os.path.normpath(run_dir)), min(times) if times else 0.0


def resolve_lane(cands: list[str], run: tuple[str, float] | None,
                 explicit: str | None = None) -> tuple[str, float | None]:
    """(lane, since) for the first candidate with page rows. A lane given with
    --lane counts whole; others try <slug>/<lane>, then the bare lane from the
    run's start."""
    for c in cands:
        options = [(c, None)] if c == explicit or not run else [(f"{run[0]}/{c}", None), (c, run[1])]
        for lane, since in options:
            if LEDGER.pages(lane, since):
                return lane, since
    if explicit:
        return explicit, None
    c = cands[0] if cands else "unknown"
    return (f"{run[0]}/{c}", None) if run else (c, None)


# ----------------------------------------------------------------- store

def _replace(path: str, write) -> None:
    """Write via a temp file and rename, so readers never see a partial file."""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        write(fh)
    os.replace(tmp, path)


def store_page(r: dict, text: str, fmt: str, surface: str, plain: bool) -> str:
    """Write the full page text and its metadata to the store. Overwrites.
    `plain`: a whole-page markdown read, the only kind later served from store."""
    os.makedirs(STORE_PATH, exist_ok=True)
    url = r.get("url") or r.get("final_url") or ""
    path, meta = store_paths(url, fmt)
    _replace(path, lambda fh: fh.write(text))
    _replace(meta, lambda fh: json.dump(
        {"url": url, "final_url": r.get("final_url"), "title": r.get("title"),
         "published_date": r.get("published_date"), "chars": len(text),
         "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
         "archived_at": r.get("archivedAt"), "route": r.get("route"), "plain": plain,
         "lane": LANE, "surface": surface}, fh, indent=1))
    return path


def stored_page(url: str) -> dict | None:
    """The store's plain markdown copy of a URL as a read result, or None when
    it is missing, older than STORE_MAX_AGE, or a selector/format-shaped read."""
    path, meta = store_paths(url)
    try:
        if time.time() - os.path.getmtime(path) > STORE_MAX_AGE:
            return None
        with open(meta, encoding="utf-8") as fh:
            m = json.load(fh)
        if m.get("plain") is not True:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except (OSError, ValueError, AttributeError):
        return None
    if not text.strip():
        return None
    return {"url": url, "final_url": m.get("final_url"), "title": m.get("title"), "text": text,
            "storePath": path, "route": "store", "storedAt": m.get("fetched_at"),
            "archivedAt": m.get("archived_at")}


_TEXT_CACHE: dict[str, str | None] = {}
_PATH_INDEX: dict[str, str] | None = None


def _read_cached(path: str) -> str | None:
    if path not in _TEXT_CACHE:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                _TEXT_CACHE[path] = fh.read()
        except OSError:
            _TEXT_CACHE[path] = None
    return _TEXT_CACHE[path]


def stored_text(url: str) -> tuple[str | None, str | None]:
    """(text, path) for a URL: the store file at the URL's hash, else the
    latest ok log row (any lane) whose url or final_url has the same
    citation identity, so arxiv abs/pdf and redirect targets resolve."""
    global _PATH_INDEX
    for fmt in ("markdown", "html", "json"):
        path = store_paths(url, fmt)[0]
        text = _read_cached(path)
        if text is not None:
            return text, path
    if _PATH_INDEX is None:
        _PATH_INDEX = {}
        for row in LEDGER.db.execute(
                "SELECT url, final_url, path FROM pages WHERE status='ok' AND path IS NOT NULL ORDER BY ts"):
            for u in (row["url"], row["final_url"]):
                if u:
                    _PATH_INDEX[cite_key(u)] = row["path"]  # latest wins
    path = _PATH_INDEX.get(cite_key(url))
    if path:
        text = _read_cached(path)
        if text is not None:
            return text, path
    return None, None


# ------------------------------------------------------------- transport

def request(url: str, *, surface: str, keys: list[str], max_wait: float,
            cost: int = 1, body: dict | None = None, timeout: int = 180,
            retries: int = 5) -> dict:
    """One TinyFish call through the pooled-key rate gate."""
    delay = 2.0
    rate_limited = 0
    for attempt in range(retries + 1):
        key = LEDGER.acquire(surface, keys, cost, max_wait)
        try:
            return _json_call(url, {"X-API-Key": key}, body, timeout)
        except HTTPFailure as exc:
            if exc.code == 429:
                rate_limited += 1
                retry_after = float(exc.retry_after or WINDOW)
                LEDGER.penalize(surface, key, retry_after)
                note(f"tinyfish key …{key[-6:]} returned 429; parked {retry_after:.0f}s")
                continue  # acquire() picks another key or waits it out
            if exc.code not in RETRY_STATUS:
                raise Fatal(f"tinyfish {surface} {exc}")
            if attempt == retries:
                raise Retryable(f"tinyfish {surface} {exc}")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            # URLError, socket timeouts, resets, a truncated body: all transient.
            if attempt == retries:
                raise Retryable(f"tinyfish {surface} transport failure: {exc}")
        time.sleep(delay)
        delay *= 2
    if rate_limited:
        raise RateLimited(f"every TinyFish key rate limited for {surface} across "
                          f"{rate_limited} attempts")
    raise Retryable(f"tinyfish {surface} failed after retries")


def _json_call(url: str, headers: dict, body: dict | None = None,
               timeout: int = 60) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {**headers, "Accept": "application/json", "User-Agent": "web"}
    if data:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        try:   # providers wrap the reason in {"error": "..."} or {"error": {"message": ...}}
            err = json.loads(detail).get("error")
            detail = err.get("message") if isinstance(err, dict) else err if isinstance(err, str) else detail
        except (ValueError, AttributeError):
            pass
        raise HTTPFailure(exc.code, str(detail)[:200], exc.headers.get("Retry-After"))


def exa_call(path: str, body: dict, key: str, timeout: int = 60) -> dict:
    """POST to Exa; a 429 gets two short retries."""
    for attempt in range(3):
        try:
            return _json_call(EXA_URL + path, {"x-api-key": key}, body, timeout)
        except HTTPFailure as exc:
            if exc.code != 429 or attempt == 2:
                raise
            time.sleep(1 + attempt)
    raise AssertionError("unreachable")


def _host(url: str) -> str:
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url).hostname or "")


def _clip(text: str, n: int = SNIPPET_CHARS) -> str:
    text = re.sub(r"<[^>]+>|[#*`]+|\s+", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# ---------------------------------------------------------------- search

TYPES = {"paper": "research paper", "news": "news", "github": "github", "pdf": "pdf",
         "company": "company", "people": "people", "financial": "financial report"}
INDEX_TYPES = ("company", "people")   # Exa's dedicated indices: no date or exclude filters
RECENCY_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366}
PROVIDERS = ("exa", "keenable", "tinyfish", "brave", "serper", "parallel")
PROVIDER_KEYS = {"exa": "EXA_API_KEY", "tinyfish": "TINYFISH_API_KEYS",
                 "brave": "BRAVE_API_KEY", "serper": "SERPER_API_KEY", "parallel": "PARALLEL_API_KEY"}


def parse_date(s: str, flag: str) -> datetime:
    try:
        return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise Fatal(f"{flag} expects YYYY-MM-DD, got {s!r}")


def _domains(s: str | None) -> list[str]:
    return [d.strip() for d in (s or "").split(",") if d.strip()]


def search_window(a: argparse.Namespace) -> tuple[datetime | None, datetime | None]:
    """Validated [lo, hi] publication window from --after/--before/--recency."""
    if a.recency and a.after:
        raise Fatal("--recency and --after both set the start date; pass one")
    if not 1 <= a.limit <= 100:
        raise Fatal(f"--limit takes 1-100, got {a.limit}")
    if a.type in INDEX_TYPES and (a.after or a.before or a.recency or a.exclude):
        raise Fatal(f"--type {a.type} searches a dedicated index that takes no "
                    f"--after, --before, --recency or --exclude")
    lo = parse_date(a.after, "--after") if a.after else None
    if a.recency:
        lo = datetime.now(timezone.utc) - timedelta(days=RECENCY_DAYS[a.recency])
    hi = parse_date(a.before, "--before") if a.before else None
    if lo and hi and lo > hi:
        raise Fatal("the start date is after --before")
    return lo, hi


def _site_query(a: argparse.Namespace) -> str:
    """--site/--exclude as query operators, for engines without a filter."""
    return (a.query + "".join(f" site:{d}" for d in _domains(a.site))
            + "".join(f" -site:{d}" for d in _domains(a.exclude)))


def exa_search(a: argparse.Namespace, lo, hi, key: str) -> list[dict]:
    body: dict = {"query": a.query, "type": "deep" if a.deep else "lite",
                  "numResults": a.limit, "contents": {"highlights": True}}
    if a.type:
        body["category"] = TYPES[a.type]
    if a.site:
        body["includeDomains"] = _domains(a.site)
    if a.exclude:
        body["excludeDomains"] = _domains(a.exclude)
    if lo:
        body["startPublishedDate"] = lo.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    if hi:
        body["endPublishedDate"] = hi.strftime("%Y-%m-%dT23:59:59.999Z")
    out = []
    for r in exa_call("/search", body, key, timeout=120).get("results") or []:
        url = r.get("url") or ""
        highlights = [h for h in r.get("highlights") or [] if isinstance(h, str)]
        row = {"title": r.get("title") or "", "url": url, "site_name": _host(url),
               "snippet": _clip(" ".join(highlights)), "highlights": highlights}
        if r.get("publishedDate"):
            row["date"] = r["publishedDate"][:10]
        if r.get("author"):
            row["author"] = r["author"]
        out.append(row)
    return out


def keenable_search(a: argparse.Namespace, lo, hi) -> list[dict]:
    """Keenable's keyless endpoint, mode pro (near-even with Exa on 60 of Nate's queries,
    2026-12-02). No account: the X-Keenable-Title header names the caller, and each IP gets
    1,000 searches an hour; a 429 names the wait and the search moves on."""
    site = _domains(a.site) or (["github.com"] if a.type == "github" else [])
    if len(site) > 1:
        raise Fatal("keenable: one --site only")
    if a.type not in (None, "github"):
        raise Fatal(f"keenable: no --type {a.type} filter")
    body: dict = {"query": a.query, "mode": "pro", "max_results": min(a.limit, 50),
                  "snippet_max_length": SNIPPET_CHARS, "disable_cards": True}
    if site:
        body["site"] = site[0]
    if a.exclude:
        body["exclude_domains"] = _domains(a.exclude)
    if lo:
        body["published_after"] = lo.strftime("%Y-%m-%d")
    if hi:
        body["published_before"] = hi.strftime("%Y-%m-%d")
    try:
        data = _json_call(KEENABLE_URL + "/v1/search/public", {"X-Keenable-Title": "nstack-web"}, body)
    except HTTPFailure as exc:
        if exc.code == 429 and exc.retry_after:   # the wait first, so clipping keeps it
            raise HTTPFailure(429, f"keyless hourly cap, retry after {exc.retry_after} s: "
                                   + str(exc).removeprefix("HTTP 429: "), exc.retry_after) from exc
        raise
    out = []
    for r in data.get("results") or []:
        url = r.get("url") or ""
        row = {"title": r.get("title") or "", "url": url, "site_name": _host(url),
               "snippet": _clip(r.get("snippet") or r.get("description") or "")}
        if r.get("published_at"):
            row["date"] = r["published_at"][:10]
        out.append(row)
    return out


def tinyfish_search(a: argparse.Namespace, lo, hi, fallback: bool) -> list[dict]:
    """TinyFish pages of ~10. As a fallback it waits seconds, not minutes, for
    pool capacity so the next provider can answer instead."""
    keys = load_keys()
    base = {"query": a.query}
    site = a.site or ("github.com" if a.type == "github" else None)
    if site:
        base["include_domains"] = ",".join(_domains(site))
    if a.exclude:
        base["exclude_domains"] = ",".join(_domains(a.exclude))
    kind = {"news": "news", "paper": "research_paper"}.get(a.type or "")
    if kind:
        base["domain_type"] = kind
    if lo:
        base["after_date"] = lo.strftime("%Y-%m-%d")
    if hi:
        base["before_date"] = hi.strftime("%Y-%m-%d")
    rows: list[dict] = []
    seen: set[str] = set()
    for page in range((a.limit + 9) // 10):
        params = dict(base)
        if page:
            params["page"] = str(page)
        try:
            payload = request(f"{SEARCH_URL}?{urllib.parse.urlencode(params)}", surface="search",
                              keys=keys, max_wait=5 if fallback else a.max_wait, timeout=90,
                              retries=1 if fallback else 5)
        except Retryable as exc:
            if page == 0:
                raise
            note(f"tinyfish page {page} unavailable ({exc}); returning {len(rows)} results")
            break
        got = payload.get("results") or []
        for r in got:
            k = canon_url(r.get("url") or "")
            if k and k not in seen:
                seen.add(k)
                rows.append(r)
        if not got or len(rows) >= a.limit:
            break
    return rows[: a.limit]


def brave_search(a: argparse.Namespace, lo, hi, key: str) -> list[dict]:
    news = a.type == "news"
    params: dict = {"q": _site_query(a), "count": min(a.limit, 20)}
    if lo or hi:
        params["freshness"] = (f"{lo or datetime(1970, 1, 1):%Y-%m-%d}"
                               f"to{hi or datetime.now(timezone.utc):%Y-%m-%d}")
    data = _json_call("https://api.search.brave.com/res/v1/"
                      f"{'news' if news else 'web'}/search?{urllib.parse.urlencode(params)}",
                      {"X-Subscription-Token": key})
    rows = data.get("results") if news else (data.get("web") or {}).get("results")
    out = []
    for r in rows or []:
        url = r.get("url") or ""
        row = {"title": r.get("title") or "", "url": url, "site_name": _host(url),
               "snippet": _clip(r.get("description") or "")}
        if r.get("page_age"):
            row["date"] = r["page_age"][:10]
        out.append(row)
    return out[: a.limit]


def serper_search(a: argparse.Namespace, lo, hi, key: str) -> list[dict]:
    endpoint = {"news": "news", "paper": "scholar"}.get(a.type or "", "search")
    body: dict = {"q": _site_query(a), "num": max(10, a.limit)}
    if endpoint == "scholar":
        if lo:
            body["as_ylo"] = lo.year
        if hi:
            body["as_yhi"] = hi.year
    elif lo or hi:
        body["tbs"] = ("cdr:1" + (f",cd_min:{lo:%m/%d/%Y}" if lo else "")
                       + (f",cd_max:{hi:%m/%d/%Y}" if hi else ""))
    data = _json_call(f"https://google.serper.dev/{endpoint}", {"X-API-KEY": key}, body)
    out = []
    for r in data.get("organic") or data.get("news") or []:
        url = r.get("link") or ""
        row = {"title": r.get("title") or "", "url": url, "site_name": _host(url),
               "snippet": _clip(r.get("snippet") or "")}
        for src, dst in (("date", "date"), ("year", "year"), ("citedBy", "cited_by_count"),
                         ("pdfUrl", "pdf_url"), ("publicationInfo", "venue")):
            if r.get(src):
                row[dst] = r[src]
        out.append(row)
    return out[: a.limit]


def parallel_search(a: argparse.Namespace, lo, hi, key: str) -> list[dict]:
    """Parallel /v1/search, mode fast ($1/1k); --deep uses advanced ($5/1k). It has no end-date filter."""
    if hi:
        raise Fatal("parallel: no --before filter")
    policy: dict = {}
    site = a.site or ("github.com" if a.type == "github" else None)
    if site:
        policy["include_domains"] = _domains(site)
    elif a.exclude:
        policy["exclude_domains"] = _domains(a.exclude)
    if lo:
        policy["after_date"] = lo.strftime("%Y-%m-%d")
    settings: dict = {"max_results": min(a.limit, 20)}
    if policy:
        settings["source_policy"] = policy
    body = {"objective": a.query, "search_queries": [a.query[:200]],
            "mode": "advanced" if a.deep else "fast", "advanced_settings": settings}
    data = _json_call("https://api.parallel.ai/v1/search", {"x-api-key": key}, body, timeout=120)
    out = []
    for r in data.get("results") or []:
        url = r.get("url") or ""
        excerpts = [e for e in r.get("excerpts") or [] if isinstance(e, str)]
        row = {"title": r.get("title") or "", "url": url, "site_name": _host(url),
               "snippet": _clip(" ".join(excerpts)), "highlights": excerpts}
        if r.get("publish_date"):
            row["date"] = r["publish_date"][:10]
        out.append(row)
    return out[: a.limit]


def provider_search(name: str, a: argparse.Namespace, lo, hi, fallback: bool) -> list[dict]:
    if name == "tinyfish":
        return tinyfish_search(a, lo, hi, fallback)
    if name == "keenable":
        return keenable_search(a, lo, hi)
    key = env_key(PROVIDER_KEYS[name])
    if not key:
        raise Fatal(f"{name}: {PROVIDER_KEYS[name]} is not set")
    return {"exa": exa_search, "brave": brave_search, "serper": serper_search,
            "parallel": parallel_search}[name](a, lo, hi, key)


def _transient(exc: Exception) -> bool:
    if isinstance(exc, HTTPFailure):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (Retryable, OSError, http.client.HTTPException, ValueError))


def run_search(a: argparse.Namespace) -> int:
    lo, hi = search_window(a)
    failures: list[str] = []
    transient = False
    for name in [a.provider] if a.provider else PROVIDERS:
        try:
            rows = provider_search(name, a, lo, hi, fallback=bool(failures))
        except (Fatal, Retryable, OSError, ValueError, http.client.HTTPException) as exc:
            transient |= _transient(exc)
            failures.append(f"{name} failed: {_clip(str(exc), 100)}")
            continue
        break
    else:
        raise (Retryable if transient else Fatal)("search failed: " + "; ".join(failures))
    logged = {k: v for k, v in (("type", a.type), ("site", a.site), ("exclude", a.exclude),
                                ("after", a.after), ("before", a.before), ("recency", a.recency),
                                ("deep", a.deep), ("limit", a.limit)) if v}
    LEDGER.record_query(a.query, logged, name, len(rows))
    via = name + (f" ({'; '.join(failures)})" if failures else "")
    if a.json:
        json.dump({"query": a.query, "count": len(rows), "provider": name, "providers": [name],
                   "failed": failures, "results": rows}, sys.stdout, indent=1)
        print()
        return 0
    print(f'{len(rows) or "No"} results for "{a.query}" · via {via}')
    for i, r in enumerate(rows, 1):
        url = r.get("url") or ""
        head = [r.get("title") or "(untitled)", r.get("site_name") or _host(url),
                r.get("date") or r.get("year")]
        print(f"\n[{i}] {' · '.join(str(x) for x in head if x)}\n    {url}")
        if r.get("pdf_url") and r["pdf_url"] != url:
            print(f"    pdf: {r['pdf_url']}")
        snippet = _clip(r.get("snippet") or "")
        if snippet:
            print(f"    {snippet}")
    return 0


# ------------------------------------------------------------------ read

def validate_selectors(a: argparse.Namespace) -> None:
    """Reject what the API would reject, before spending a request on it."""
    for flag, values in (("--include-selector", a.include_selector or []),
                         ("--exclude-selector", a.exclude_selector or [])):
        if len(values) > MAX_SELECTORS:
            raise Fatal(f"{flag}: at most {MAX_SELECTORS} selectors, got {len(values)}")
        for v in values:
            if not v or not v.strip():
                raise Fatal(f"{flag}: empty selector")


def fetch_urls(urls: list[str], a: argparse.Namespace) -> tuple[dict, list[str]]:
    """TinyFish Fetch in batches. Returns (payload, unretrieved_urls): a batch
    that fails transiently is reported, never silently dropped. Every URL ends
    up in results (with text) or errors, so the caller's fallbacks see it: an
    empty, null or missing result and a TinyFish failure (auth, no pool) are
    errors, not reads."""
    validate_selectors(a)
    try:
        keys = load_keys()
        down = None
    except Fatal as exc:
        keys, down = [], str(exc)
    merged: dict = {"results": [], "errors": []}
    pending: list[str] = []
    for i in range(0, len(urls), MAX_FETCH_URLS):
        chunk = urls[i:i + MAX_FETCH_URLS]
        body: dict = {"urls": chunk, "format": a.format}
        if a.fresh:
            body["ttl"] = 0
        if a.include_selector:
            body["include_selectors"] = a.include_selector
        if a.exclude_selector:
            body["exclude_selectors"] = a.exclude_selector
        try:
            if down:
                raise Fatal(down)
            payload = request(FETCH_URL, surface="fetch", keys=keys,
                              max_wait=a.max_wait, cost=len(chunk), body=body,
                              timeout=240)
        except Retryable as exc:
            note(f"tinyfish: {len(chunk)} URLs deferred: {exc}")
            merged["deferredCause"] = ("rate limit" if isinstance(exc, RateLimited)
                                       and merged.get("deferredCause") != "outage/transport"
                                       else "outage/transport")
            pending.extend(chunk)
            continue
        except Fatal as exc:
            merged["errors"] += [{"url": u, "error": f"tinyfish failed: {exc}", "status": None}
                                 for u in chunk]
            continue
        answered: set[str] = set()
        for r in payload.get("results") or []:
            url = r.get("url") or r.get("final_url") or ""
            answered.add(canon_url(url))
            text = r.get("text")
            if text is None or (isinstance(text, str) and not text.strip()):
                merged["errors"].append({"url": url, "error": "empty_content", "status": None})
                continue
            r["route"] = "tinyfish"
            merged["results"].append(r)
        for e in payload.get("errors") or []:
            answered.add(canon_url(e.get("url") or ""))
            merged["errors"].append(e)
        merged["errors"] += [{"url": u, "error": "missing from tinyfish response", "status": None}
                             for u in chunk if canon_url(u) not in answered]
    return merged, pending


def exa_read(urls: list[str], fresh: bool) -> dict[str, dict]:
    """Exa /contents for URLs TinyFish could not read: {requested url: result}."""
    key = env_key("EXA_API_KEY")
    if not key or not urls:
        return {}
    body: dict = {"urls": urls, "text": True}
    if fresh:
        body["maxAgeHours"] = 0
    try:
        data = exa_call("/contents", body, key, timeout=120)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        note(f"exa read failed: {exc}")
        return {}
    by_canon = {canon_url(u): u for u in urls}
    out: dict[str, dict] = {}
    for r in data.get("results") or []:
        text = r.get("text") if isinstance(r.get("text"), str) else ""
        orig = by_canon.get(canon_url(r.get("id") or "")) or by_canon.get(canon_url(r.get("url") or ""))
        if orig and text.strip():
            out[orig] = {"url": orig, "final_url": r.get("url"), "title": r.get("title"),
                         "published_date": r.get("publishedDate"), "text": text, "route": "exa"}
    return out


# -------------------------------------------------------- firecrawl-local
#
# firecrawl-local (crates.io, AGPL-3.0; github.com/firecrawl/firecrawl, apps/local) fetches
# and cleans pages on this Mac, rendering JavaScript pages in the installed Chrome and parsing
# PDFs locally. It runs with FIRECRAWL_CLOUD=off, so no page, search or blocked-page fallback
# goes to Firecrawl's cloud, and with --public-only on scrape and crawl, so a page cannot steer
# a read to localhost or the private network.

FIRECRAWL_VERSION = "0.1.1"


def firecrawl_exe() -> str | None:
    """The binary; WEB_FIRECRAWL_BIN overrides it, and set empty turns local reads off.
    ~/.cargo/bin is where `cargo install` puts it; MCP hosts can run web without it on PATH."""
    if "WEB_FIRECRAWL_BIN" in os.environ:
        return os.environ["WEB_FIRECRAWL_BIN"] or None
    return (shutil.which("firecrawl-local")
            or shutil.which("firecrawl-local", path=os.path.expanduser("~/.cargo/bin")))


def firecrawl_run(args: list[str]):
    """One firecrawl-local command, its JSON output."""
    exe = firecrawl_exe()
    if not exe:
        raise Fatal("firecrawl-local is not installed: "
                    f"cargo install firecrawl-local --version {FIRECRAWL_VERSION} --locked")
    p = subprocess.run([exe, *args], env={**os.environ, "FIRECRAWL_CLOUD": "off"},
                       capture_output=True, text=True)
    if p.returncode:
        raise Fatal(f"firecrawl-local {args[0]} exited {p.returncode}: {p.stderr.strip()[-400:]}")
    try:
        return json.loads(p.stdout)
    except ValueError as exc:
        raise Fatal(f"firecrawl-local {args[0]}: unreadable output: {exc}")


def local_problem(doc: dict) -> str | None:
    """Why a firecrawl-local page is not a read: the site refused this machine (a bot check,
    status 4xx/5xx), firecrawl-local warned it is incomplete, or it is under THIN_CHARS (a
    JavaScript stub, which must neither count as read nor replace a stored copy); None for
    a good page."""
    status = (doc.get("metadata") or {}).get("statusCode") or 200
    if doc.get("blocked") or doc.get("warning"):
        return f"{doc.get('warning') or 'blocked'} status={status}"
    if status >= 400:
        return f"status={status}"
    chars = len((doc.get("markdown") or "").strip())
    if chars < THIN_CHARS:
        return f"thin: {chars} chars, a JavaScript stub or an empty page"
    return None


def local_result(doc: dict, url: str, route: str) -> dict:
    m = doc.get("metadata") or {}
    return {"url": url, "final_url": m.get("url"), "title": m.get("title"),
            "text": doc.get("markdown") or "", "route": route}


def local_read(urls: list[str]) -> tuple[dict[str, dict], list[str]]:
    """Pages firecrawl-local read well, {requested url: result}, and the URLs it reported as PDFs
    whether or not it read them well. A failed page or one with a local_problem is left out, so
    the routes after it get their turn."""
    if not urls or not firecrawl_exe():
        return {}, []
    try:
        out = firecrawl_run(["scrape", "--public-only", *urls])
    except Fatal as exc:
        note(f"local read failed: {exc}")
        return {}, []
    got: dict[str, dict] = {}
    pdfs: list[str] = []
    for u, item in zip(urls, out if isinstance(out, list) else [out]):   # answers keep argument order
        doc = item.get("data") or {}
        if (doc.get("metadata") or {}).get("contentType") == "application/pdf":
            pdfs.append(u)
        if item.get("success") and doc and not local_problem(doc):
            got[u] = local_result(doc, u, "firecrawl-local")
    return got, pdfs


# -------------------------------------------------------- PDFs
#
# firecrawl-local's PDF parser drops letters beside the soft hyphens some PDFs store mid-word
# (it kept 78% of a 1,461-page book's words, PyMuPDF4LLM 99.9%) and refuses any response over
# 32 MB. A PDF is therefore downloaded and read by tools/pdf_text.py instead: URLs that look like
# PDFs go there first, and a URL firecrawl-local reports as a PDF goes there after it. pdf_text
# runs with --ocr --work: PyMuPDF4LLM for pages with text and Apple Vision for scanned pages,
# which is licensed for any material, so no page of a mixed PDF is silently dropped.
# Measured in nstack local/research/tool-scan-2026-12 (2026-12-02).

PDF_MAX_BYTES = 512 * 1024 * 1024
PDF_TEXT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "pdf_text.py")


def looks_pdf(url: str) -> bool:
    path = urllib.parse.urlsplit(url).path.lower()
    return path.endswith(".pdf") or "/pdf/" in path


def _check_peer(sock) -> None:
    """Refuse a connection that reached this Mac or the private network. Checked on the socket
    after it connects, so neither a redirect nor a DNS answer that changes between lookups can
    steer a download there (WEB_PDF_PUBLIC_ONLY=0 lifts it for tests)."""
    import ipaddress
    addr = sock.getpeername()[0]
    if os.environ.get("WEB_PDF_PUBLIC_ONLY") != "0" and not ipaddress.ip_address(addr.split("%")[0]).is_global:
        sock.close()
        raise OSError(f"{addr} is not a public address")


class _PublicHTTP(http.client.HTTPConnection):
    def connect(self):
        super().connect()
        _check_peer(self.sock)


class _PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        super().connect()
        _check_peer(self.sock)


class _PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PublicHTTP, req)


class _PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPS, req, context=self._context)


def pdf_read(urls: list[str]) -> dict[str, dict]:
    """PDFs read by pdf_text.py, {requested url: result}. A URL that is not a PDF, cannot be
    downloaded or cannot be parsed is left out, so the routes after it get their turn."""
    got: dict[str, dict] = {}
    # No proxy: a proxy on this Mac would be the connection's peer and fail the public check.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _PublicHTTPHandler, _PublicHTTPSHandler)
    for u in urls:
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (Macintosh) web-research/1.0",
                                                 "Accept": "application/pdf,*/*"})
        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            try:
                with opener.open(req, timeout=60) as r:
                    final, size = r.geturl(), 0
                    while chunk := r.read(1 << 20):
                        size += len(chunk)
                        if size > PDF_MAX_BYTES:
                            raise ValueError(f"larger than {PDF_MAX_BYTES >> 20} MB")
                        tmp.write(chunk)
                tmp.flush()
            except (OSError, ValueError, http.client.HTTPException) as exc:
                note(f"pdf: download failed for {u}: {exc}")
                continue
            with open(tmp.name, "rb") as fh:
                if fh.read(5) != b"%PDF-":
                    continue
            try:
                p = subprocess.run([os.environ.get("WEB_PDF_TEXT_BIN") or PDF_TEXT, "--ocr", "--work", tmp.name],
                                   capture_output=True, text=True)
            except OSError as exc:
                note(f"pdf: pdf_text could not start: {exc}")
                continue
        if p.returncode or len(p.stdout.strip()) < THIN_CHARS:
            note(f"pdf: pdf_text could not read {u}: {p.stderr.strip()[-300:] or 'no text'}")
            continue
        title = next((line.lstrip("# ").strip().strip("*_ ") for line in p.stdout.splitlines()
                      if line.startswith("#")), None)
        got[u] = {"url": u, "final_url": final, "title": title, "text": p.stdout, "route": "pymupdf4llm"}
    return got


def page_text(r: dict) -> str:
    text = r.get("text")
    return text if isinstance(text, str) else json.dumps(text, indent=1)


def print_header(r: dict, chars: int, path: str) -> None:
    url = r.get("url") or r.get("final_url") or ""
    if r.get("final_url") and canon_url(r["final_url"]) != canon_url(url):
        url += f" -> {r['final_url']}"
    route = r["route"]
    if route == "store" and r.get("storedAt"):
        route += f" {r['storedAt'][:10]}"
    print(f"\n===== {url} | {r.get('title') or '(untitled)'} | {chars} chars | saved {path} "
          f"| via {route} =====")
    if r.get("archivedAt"):
        print(f"[Wayback snapshot {_wb_date(r['archivedAt'])}: the live page failed; "
              f"cite the original URL and note the archived read in toolHealth]")
    if r.get("unmatched_selectors"):
        print(f"[unmatched selectors: {r['unmatched_selectors']}]")


def print_page(r: dict, text: str, path: str, max_chars: int) -> bool:
    """Header + preview. Returns True when the preview was truncated."""
    full = len(text)
    truncated = False
    if max_chars and full > max_chars:
        text = (text[:max_chars]
                + f"\n…[truncated {full - max_chars} of {full} chars; full text at {path}: "
                  f"grep it or read {path}:<start>-<end>]")
        truncated = True
    print_header(r, full, path)
    print(text)
    return truncated


def print_matches(r: dict, text: str, path: str, pattern: re.Pattern, context: int) -> int:
    """Header + windows around each --grep match instead of the preview, each
    labelled with the store line so `read path:line` lands on it. Returns the
    number of windows found."""
    print_header(r, len(text), path)
    spans: list[list[int]] = []
    for m in pattern.finditer(text):
        lo, hi = max(0, m.start() - context), min(len(text), m.end() + context)
        if spans and lo <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], hi)
        else:
            spans.append([lo, hi])
    if not spans:
        print(f"[no match for /{pattern.pattern}/ in {len(text)} chars; full text at {path}]")
        return 0
    for lo, hi in spans[:MAX_GREP_WINDOWS]:
        print(f"--- {path}:{text.count(chr(10), 0, lo) + 1} (chars {lo}-{hi}) ---")
        print(text[lo:hi].strip())
    if len(spans) > MAX_GREP_WINDOWS:
        print(f"…[{len(spans) - MAX_GREP_WINDOWS} more match windows; grep {path}]")
    return len(spans)


def compile_grep(patterns: list[str] | None) -> re.Pattern | None:
    if not patterns:
        return None
    try:
        return re.compile(patterns[0] if len(patterns) == 1
                          else "|".join(f"(?:{p})" for p in patterns), re.I)
    except re.error as exc:
        raise Fatal(f"--grep: invalid regex: {exc}")


def _wb_date(ts: str) -> str:
    ts = str(ts or "")
    return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else ts or "?"


ARCHIVE_STATUSES = {401, 403, 404, 410, 429, 500, 502, 503, 504}
_ARCHIVE_ERRORS = re.compile(r"empty_content|target_unreachable|not_found|forbidden|blocked|timeout|"
                             r"access_denied|unavailable|missing", re.I)


def wayback_recover(errors: list[dict], a: argparse.Namespace) -> list[dict]:
    """For URLs nothing else could read, fetch the closest Wayback Machine
    snapshot (raw `id_` form, no toolbar) through TinyFish. The recovered row
    keeps the ORIGINAL url (final_url = snapshot), so the store, the log and
    `check` all resolve on the URL the worker cites; the failure row stays."""
    recovered: list[dict] = []
    for e in errors:
        url = e.get("url") or ""
        if not url or not (e.get("status") in ARCHIVE_STATUSES
                           or _ARCHIVE_ERRORS.search(str(e.get("error") or ""))):
            continue
        try:
            avail = _json_call("https://archive.org/wayback/available?url="
                               + urllib.parse.quote(url, safe=""), {}, timeout=20)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            note(f"wayback: availability lookup failed for {url}: {exc}")
            continue
        closest = (avail.get("archived_snapshots") or {}).get("closest") or {}
        snap = closest.get("url") if closest.get("available") else None
        if not snap:
            note(f"wayback: no snapshot of {url}")
            continue
        snap = re.sub(r"^http://", "https://", snap)
        snap = re.sub(r"(/web/\d+)/", r"\1id_/", snap, count=1)
        try:
            payload = request(FETCH_URL, surface="fetch", keys=load_keys(), max_wait=a.max_wait,
                              cost=1, body={"urls": [snap], "format": a.format}, timeout=240)
        except (Retryable, Fatal) as exc:
            note(f"wayback: snapshot read deferred for {url}: {exc}")
            continue
        rows = payload.get("results") or []
        if not rows or not page_text(rows[0]).strip():
            note(f"wayback: snapshot of {url} came back empty")
            continue
        r = rows[0]
        r.update(url=url, final_url=snap, archivedAt=closest.get("timestamp"), route="wayback")
        e["recovered"] = "wayback"
        recovered.append(r)
    return recovered


def emit_fetch(payload: dict, pending: list[str], a: argparse.Namespace,
               surface: str = "fetch") -> int:
    results, errors = payload["results"], payload["errors"]
    plain = a.format == "markdown" and not (a.include_selector or a.exclude_selector)
    texts: list[str] = []
    for r in results:
        text = page_text(r)
        texts.append(text)
        if r.get("recorded"):
            continue   # an rsrc read, saved and logged under every URL it holds
        if r.get("route") != "store":
            r["storePath"] = store_page(r, text, a.format, surface, plain)
        LEDGER.record_page(url=r.get("url") or r.get("final_url") or "",
                           final_url=r.get("final_url"), title=r.get("title"),
                           chars=len(text), status="ok", error=None,
                           path=r["storePath"], surface=surface)
    for e in (e for e in errors if not e.get("recorded")):
        err = f"{e.get('error')} status={e.get('status')}"
        if e.get("recovered"):
            err += f"; read via {e['recovered']}"
        LEDGER.record_page(url=e.get("url") or "", final_url=None, title=None, chars=0,
                           status="failed", error=err, path=None, surface=surface)
    for u in pending:
        LEDGER.record_page(url=u, final_url=None, title=None, chars=0, status="failed",
                           error="deferred: never read (exit 75); re-run",
                           path=None, surface=surface)
    if a.json:
        json.dump({**payload, "unretrieved": pending}, sys.stdout, indent=1)
        print()
    else:
        truncated = 0
        for r, text in zip(results, texts):
            if a.grep_re is not None:
                print_matches(r, text, r["storePath"], a.grep_re, a.context)
            else:
                truncated += print_page(r, text, r["storePath"], a.max_chars)
        for e in errors:
            if e.get("recovered"):
                print(f"\n[web] {e.get('url')}: tinyfish: {e.get('error')} "
                      f"status={e.get('status')}; read via {e['recovered']}")
            else:
                print(f"\n!!!!! READ FAILED {e.get('url')} :: {e.get('error')} "
                      f"status={e.get('status')} {e.get('candidate_selectors') or ''}")
        routes = collections.Counter(r["route"] for r in results)
        failed = sum(1 for e in errors if not e.get("recovered"))
        tail = f" ({', '.join(f'{n} via {k}' for k, n in routes.items())})" if routes else ""
        tail += f", {failed} failed" if failed else ""
        tail += f", {len(pending)} deferred" if pending else ""
        tail += f", {truncated} truncated (full text in store)" if truncated else ""
        print(f"\n[web] {len(results)} ok{tail}")
    if pending:
        cause = payload.get("deferredCause") or "outage/transport"
        advice = (f"capacity frees within {WINDOW:.0f} s" if cause == "rate limit"
                  else "re-run in a few minutes or record the gap in toolHealth")
        print(f"\n[web] RETRYABLE ({cause}): {len(pending)} URL(s) were never read; {advice}. "
              f"Re-run with exactly these:")
        for u in pending:
            print(f"  {u}")
        return EX_RETRYABLE
    return 0


def run_read(a: argparse.Namespace) -> int:
    """X posts through rsrc; the rest from the store, then PDFs through pdf_text.py, then
    firecrawl-local, TinyFish, Exa, then Wayback; results in argument order. A local file (a
    store path from an earlier header) is printed from disk, unlogged."""
    local = [u for u in a.urls if not re.match(r"^[a-z][a-z0-9+.-]*://", u, re.I)
             and os.path.isfile(os.path.expanduser(u))]
    for path in local:
        text = _read_cached(os.path.expanduser(path)) or ""
        r = {"url": path, "title": "local file", "route": "disk, not logged"}
        if a.grep_re:
            print_matches(r, text, path, a.grep_re, a.context)
        else:
            print_page(r, text, path, a.max_chars)
    a.urls = [u for u in a.urls if u not in local]
    if not a.urls:
        return 0
    shaped = a.include_selector or a.exclude_selector or a.format != "markdown"
    posts = [] if shaped else [u for u in dict.fromkeys(a.urls) if X_POST_RE.match(u)]
    x_results, x_errors, x_rest = read_x_posts(posts)
    done = set(posts) - set(x_rest)
    hits: list[dict] = []
    live: list[str] = []
    for u in a.urls:
        if u in done:
            continue
        hit = None if a.fresh or shaped else stored_page(u)
        if hit:
            hits.append(hit)
        else:
            live.append(u)
    on_mac: dict[str, dict] = {}
    if not shaped:
        tried = [u for u in dict.fromkeys(live) if looks_pdf(u)]
        on_mac = pdf_read(tried)
        got, pdfs = local_read([u for u in dict.fromkeys(live) if u not in on_mac])
        # A PDF firecrawl-local recognised by its content type, whatever its URL looks like;
        # firecrawl-local's own text stays only when the PDF reader fails too.
        on_mac |= got | pdf_read([u for u in pdfs if u not in tried])
    live = [u for u in live if u not in on_mac]
    payload, pending = fetch_urls(live, a) if live else ({"results": [], "errors": []}, [])
    errors = payload["errors"]
    # A TinyFish result under THIN_CHARS is often a JavaScript stub: ask Exa too, keep the longer.
    thin = {r["url"]: r for r in payload["results"]
            if r.get("url") and len(page_text(r).strip()) < THIN_CHARS}
    retry = [e["url"] for e in errors if e.get("url")] + pending + list(thin)
    if retry and a.format == "markdown":
        got = exa_read(retry, a.fresh)
        for u, r in thin.items():
            if u in got and len(got[u]["text"].strip()) > len(page_text(r).strip()):
                payload["results"][payload["results"].index(r)] = got.pop(u)
            else:
                got.pop(u, None)
        for e in errors:
            if e.get("url") in got:
                e["recovered"] = "exa"
        payload["results"] += [got[u] for u in retry if u in got]
        pending = [u for u in pending if u not in got]
    if not a.no_archive:
        payload["results"] += wayback_recover([e for e in errors if not e.get("recovered")], a)
    order = {u: i for i, u in reversed(list(enumerate(a.urls)))}
    payload["results"] = sorted(hits + x_results + list(on_mac.values()) + payload["results"],
                                key=lambda r: order.get(r.get("url"), len(order)))
    payload["errors"] += x_errors
    return emit_fetch(payload, pending, a)


def run_crawl(a: argparse.Namespace) -> int:
    """Crawl a site with firecrawl-local; every page is stored and logged like a read, and
    printed as an index line (or its --grep windows)."""
    args = ["crawl", a.url, "--limit", str(a.limit), "--public-only"]
    if a.max_depth is not None:
        args += ["--max-depth", str(a.max_depth)]
    if a.entire_domain:
        args.append("--entire-domain")
    for flag, regexes in (("--include", a.include), ("--exclude", a.exclude)):
        for r in regexes or []:
            args += [flag, r]
    start = time.time()
    out = firecrawl_run(args)
    pages = out.get("data") or []
    # Workaround for firecrawl-local 0.1.1: it scopes a crawl to the start URL's path before
    # redirects, so a start URL that redirects (docs.swift.org/swift-book/... to /latest/...)
    # yields that one page. Crawl again from where it landed.
    landed = (pages[0].get("metadata") or {}).get("url") if len(pages) == 1 else None
    if landed and canon_url(landed) != canon_url(a.url):
        note(f"{a.url} redirected to {landed}; crawling from there")
        args[1] = landed
        out = firecrawl_run(args)
        pages = out.get("data") or []
    ok = 0
    for doc in pages:
        m = doc.get("metadata") or {}
        url = m.get("sourceURL") or m.get("url") or ""
        problem = local_problem(doc)
        if problem:
            LEDGER.record_page(url=url, final_url=m.get("url"), title=m.get("title"), chars=0,
                               status="failed", error=problem, path=None, surface="crawl")
            print(f"!!!!! READ FAILED {url} :: {problem}")
            continue
        r = local_result(doc, url, "firecrawl-local crawl")
        path = store_page(r, r["text"], "markdown", "crawl", True)
        LEDGER.record_page(url=url, final_url=r["final_url"], title=r["title"], chars=len(r["text"]),
                           status="ok", error=None, path=path, surface="crawl")
        ok += 1
        if a.grep_re is None:
            print(f"{len(r['text']):>7}  {path}  {url} | {r['title'] or '(untitled)'}")
        elif a.grep_re.search(r["text"]):
            print_matches(r, r["text"], path, a.grep_re, a.context)
    errors = out.get("errors") or []
    for e in errors:
        err = f"{e.get('code')}: {e.get('error')}"
        LEDGER.record_page(url=e.get("url") or "", final_url=None, title=None, chars=0,
                           status="failed", error=err, path=None, surface="crawl")
        print(f"!!!!! READ FAILED {e.get('url')} :: {err}")
    skipped = out.get("robotsBlocked") or []
    if skipped:
        print(f"robots.txt disallows {len(skipped)} linked URL(s), not read: "
              + " ".join(skipped[:5]) + (" …" if len(skipped) > 5 else ""))
    failed = len(pages) - ok + len(errors)
    print(f"\n[web] crawled {ok} pages" + (f", {failed} failed" if failed else "")
          + f" in {time.time() - start:.0f}s"
          + (f"; limit {a.limit} reached, raise --limit or narrow with --include" if len(pages) >= a.limit else "")
          + "; full text at the store paths")
    return 0


def run_map(a: argparse.Namespace) -> int:
    """A site's URLs from its sitemaps and start page, logged as a query: leads, not reads."""
    args = ["map", a.url, "--limit", str(a.limit)] + (["--search", a.search] if a.search else [])
    links = firecrawl_run(args).get("links") or []
    LEDGER.record_query(a.url, {"limit": a.limit, **({"search": a.search} if a.search else {})},
                        "map", len(links))
    for u in links:
        print(u)
    print(f"\n[web] {len(links)} URLs on {a.url}"
          + (" (limit reached; narrow with --search or raise --limit)" if len(links) >= a.limit else "")
          + "; read or crawl one before citing it")
    return 0


# ------------------------------------------------------------------ rsrc
#
# rsrc (github.com/SamuelZ12/research-sources) reads X, Reddit, Hacker News, YouTube,
# LinkedIn and the App Store, which search engines and page fetchers cover poorly. web
# runs it, saves each answer as one page and logs that page under every item URL in it,
# so those reads count toward the read floor like any other. Reddit may use the Ego Lite
# browser signed in to Nate's Reddit account (his call, 2026-11-28); X never
# uses a session, because his X account is his public brand, so X search falls back to the
# official API through xurl instead.

RSRC_ACTIONS = {"x": ("read", "thread", "replies", "timeline", "search"), "reddit": ("read", "search"),
                "hn": ("search", "read"), "youtube": ("search", "read"), "linkedin": ("read",),
                "appstore": ("search", "read")}
RSRC_BACKENDS = {"x": ("fxtwitter",), "reddit": ("arctic-shift", "ego-browser")}   # allowed; the first is the default
RSRC_PINNED = {("x", "search"), ("x", "timeline"), ("reddit", "read")}   # rsrc would pick a session or Ego by itself
RSRC_SESSION_ONLY = {("x", "connect"): "`x connect` signs in to X"}
RSRC_RETRYABLE = ("upstream_error", "network_error", "timeout")
RSRC_ADVICE = {
    "rate_limited": "stop using this source for the rest of the run; never retry or route around it",
    "blocked": "the source refused this read; treat it as unreadable",
    "auth_failed": "stop using this source and report it",
    "config": "a setup fault: pass this message to whoever briefed you and do not fix it yourself",
    "usage": "fix the arguments and rerun once",
    "not_found": "the source has no such item; report what it establishes",
    "url_mismatch": "the source answered with a different item, which was discarded",
    **{c: "rerun once; if it repeats, record the source as failing" for c in RSRC_RETRYABLE},
}
X_POST_RE = re.compile(r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[^/?#]+/(?:status|article)/\d+", re.I)


def rsrc_exe() -> str:
    # ~/.local/bin is where `uv tool install` puts it; MCP hosts can run web without it on PATH.
    exe = (os.environ.get("WEB_RSRC_BIN") or shutil.which("rsrc")
           or shutil.which("rsrc", path=os.path.expanduser("~/.local/bin")))
    if not exe:
        raise Fatal("rsrc is not installed: uv tool install git+https://github.com/SamuelZ12/research-sources")
    return exe


def rsrc_run(channel: str, args: list[str]) -> dict:
    """One rsrc command; its JSON envelope."""
    exe = rsrc_exe()
    p = subprocess.run([exe, channel, *args], capture_output=True, text=True)
    try:
        env = json.loads(p.stdout)
    except ValueError:
        raise Fatal(f"rsrc {channel} {args[0]} printed no JSON (exit {p.returncode}): "
                    f"{(p.stderr or p.stdout).strip()[-300:]}")
    if not isinstance(env, dict):
        raise Fatal(f"rsrc {channel} {args[0]} printed {type(env).__name__}, not an envelope")
    return env


XURL_POST_COST = 0.005   # USD per post returned (docs.x.com/x-api/getting-started/pricing, 2026-11-28)


def xurl_search(args: list[str]) -> dict:
    """`x search` through the X API's recent search (last 7 days), as an rsrc envelope. It asks
    for no user expansion, which bills $0.010 per author on top of $0.005 per post; items link
    to x.com/i/status/<id>, and `web read` of one gives its author."""
    p = argparse.ArgumentParser(prog="web x search", add_help=False, allow_abbrev=False)
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--top", action="store_true")
    for ignored in ("--backend", "--per-window", "--window-days", "--max-requests"):
        p.add_argument(ignored)   # rsrc's paging flags; the API pages by itself
    o = p.parse_args([t for t in args[1:] if t != "--"])
    params = {"query": o.query, "max_results": min(100, max(10, o.limit)),
              "tweet.fields": "created_at,public_metrics,note_tweet,author_id"}
    if o.since:
        params["start_time"] = f"{o.since}T00:00:00Z"
    if o.until:
        params["end_time"] = f"{o.until}T00:00:00Z"
    if o.top:
        params["sort_order"] = "relevancy"
    exe = os.environ.get("WEB_XURL_BIN") or shutil.which("xurl")
    if not exe:
        raise Fatal("xurl is not installed, and rsrc's public X search is down")
    proc = subprocess.run([exe, "/2/tweets/search/recent?" + urllib.parse.urlencode(params)],
                          capture_output=True, text=True)
    inp = {"query": o.query, "since": o.since, "until": o.until, "limit": o.limit, "backend": "xurl"}
    env = {"input": inp, "backend": "xurl", "items": [], "meta": {"notes": []}, "error": None}
    try:
        body = json.loads(proc.stdout)
    except ValueError:
        env["error"] = {"code": "upstream_error", "message": f"xurl printed no JSON: {(proc.stderr or proc.stdout)[-200:]}"}
        return env
    if "data" not in body and (body.get("errors") or body.get("title")):
        status = body.get("status")
        code = ("rate_limited" if status == 429 or body.get("title") == "Too Many Requests"
                else "usage" if body.get("title") == "Invalid Request" else "upstream_error")
        detail = "; ".join(str(e.get("message")) for e in body.get("errors") or [] if isinstance(e, dict))
        env["error"] = {"code": code, "message": f"X API: {body.get('title')}: {detail or body.get('detail')}"}
        return env
    for t in (body.get("data") or [])[: o.limit]:
        m = t.get("public_metrics") or {}
        env["items"].append({
            "id": t["id"], "url": f"https://x.com/i/status/{t['id']}", "title": None,
            "author": f"user id {t.get('author_id')}", "published_at": t.get("created_at"),
            "text": (t.get("note_tweet") or {}).get("text") or t.get("text"), "source": "x-api",
            "engagement": {"likes": m.get("like_count"), "reposts": m.get("retweet_count"),
                           "replies": m.get("reply_count"), "quotes": m.get("quote_count")}, "raw": {}})
    n = len(body.get("data") or [])
    env["meta"]["notes"].append(f"X API recent search, last 7 days: {n} posts billed to Nate's X credits "
                                f"at ${XURL_POST_COST} each (${n * XURL_POST_COST:.3f})")
    return env


def rsrc_args(channel: str, args: list[str]) -> list[str]:
    """Validated rsrc arguments, pinned to the public backend where rsrc would pick a session."""
    if channel == "reddit" and args and args[0] not in ("read", "search"):
        args = ["read", *args]   # `web reddit <url>`
    action = args[0] if args else ""
    if (channel, action) in RSRC_SESSION_ONLY:
        raise Fatal(f"{RSRC_SESSION_ONLY[channel, action]}, which acts as Nate's account; "
                    f"web reads only through public routes")
    if action not in RSRC_ACTIONS[channel]:
        raise Fatal(f"web {channel} expects {' | '.join(RSRC_ACTIONS[channel])}, got {action!r}")
    allowed = RSRC_BACKENDS.get(channel, ())
    # rsrc's argparse takes any unambiguous prefix (--back, --b=...) as --backend, and the last
    # one given wins; after `--` everything is an operand.
    opts = args[1:args.index("--")] if "--" in args else args[1:]
    given = [t.split("=", 1)[1] if "=" in t else (opts[i + 1] if i + 1 < len(opts) else "")
             for i, t in enumerate(opts)
             if len(t.split("=", 1)[0]) > 2 and "--backend".startswith(t.split("=", 1)[0])]
    if allowed and any(g not in allowed for g in given):
        raise Fatal(f"--backend {next(g for g in given if g not in allowed)} is a signed-in route that acts as "
                    f"Nate's account; web {channel} uses only {', '.join(allowed)}")
    if (channel, action) in RSRC_PINNED and not given:
        args = [action, "--backend", allowed[0], *args[1:]]
    return args


def rsrc_markdown(channel: str, action: str, env: dict) -> str:
    """An rsrc answer as one page: a header with rsrc's notes, then one section per item."""
    meta = env.get("meta") or {}
    out = [f"# rsrc {channel} {action} via {env.get('backend') or '?'}, "
           f"read {datetime.now(timezone.utc).isoformat(timespec='seconds')}"]
    out += [f"note: {n}" for n in meta.get("notes") or []]
    out += [f"failed: {f.get('input')} {f.get('code')}: {f.get('message')}" for f in meta.get("failed") or []
            if isinstance(f, dict)]
    for it in env.get("items") or []:
        raw = it.get("raw") if isinstance(it.get("raw"), dict) else {}
        attrs = raw.get("attrs") if isinstance(raw.get("attrs"), dict) else {}
        depth = raw.get("depth", attrs.get("depth"))
        eng = ", ".join(f"{k} {v}" for k, v in (it.get("engagement") or {}).items() if v is not None)
        head = " · ".join(str(x) for x in (it.get("title"), it.get("author"), it.get("published_at"), eng,
                                           f"depth {depth}" if depth not in (None, "") else None) if x)
        out += ["", f"## {head or it.get('id') or 'item'}", it.get("url") or "(no url)"]
        if isinstance(raw.get("transcript"), dict):
            out.append("transcript: " + ", ".join(f"{k} {v}" for k, v in raw["transcript"].items()
                                                  if v not in (None, False, "")))
        if it.get("text"):
            out += ["", str(it["text"])]
        quoted = raw.get("quoted")
        if isinstance(quoted, dict) and quoted.get("text"):
            out += ["", f"> quoted post {quoted.get('url') or ''}".rstrip()]
            out += [f"> {line}" for line in str(quoted["text"]).splitlines()]
        out += [f"media: {m.get('type')} {m.get('url')}" for m in raw.get("media") or [] if isinstance(m, dict)]
        if isinstance(raw.get("description"), str) and raw["description"].strip():
            out += ["", "### Description", raw["description"].strip()]
    return "\n".join(out) + "\n"


def _rsrc_title(items: list[dict]) -> str:
    it = items[0]
    return str(it.get("title") or f"{it.get('author') or '?'}: {_clip(it.get('text') or '', 80)}")


def rsrc_record(channel: str, args: list[str], env: dict) -> tuple[str, str] | None:
    """Log one rsrc answer. A search goes in the query log: its items are leads to read,
    never evidence. Any other answer with items is saved as one page and logged ok under
    each item's URL; an input is logged only through its item (`x replies` returns the
    replies, not the post), and inputs it could not read are logged as failed.
    Returns (page text, store path) when a page was saved."""
    action, items = args[0], [i for i in env.get("items") or [] if isinstance(i, dict)]
    inp = env.get("input") if isinstance(env.get("input"), dict) else {}
    if action == "search":
        if items or not env.get("error"):   # a failed search found nothing, not zero results
            params = {k: v for k, v in inp.items() if k != "query" and v is not None}
            LEDGER.record_query(str(inp.get("query") or ""), params, channel, len(items))
        return None
    inputs = [v for val in inp.values() for v in (val if isinstance(val, list) else [val])
              if isinstance(v, str) and re.match(r"^https?://", v)]
    failed = {f.get("input"): f"{f.get('code')}: {f.get('message')}"
              for f in (env.get("meta") or {}).get("failed") or [] if isinstance(f, dict)}
    err = env.get("error") or {}
    saved = None
    if items:
        text = rsrc_markdown(channel, action, env)
        title = _rsrc_title(items)
        # One file per answer: a later run of the same command must not rewrite the evidence
        # an earlier lane's rows point at (a timeline moves on, a thread grows).
        key = f"rsrc {shlex.join([channel, *args])} {hashlib.sha1(text.encode()).hexdigest()}"
        path = store_page({"url": key, "title": title, "route": f"rsrc {channel} {action}"},
                          text, "markdown", channel, plain=False)
        for u in dict.fromkeys(i["url"] for i in items if isinstance(i.get("url"), str)):
            LEDGER.record_page(url=u, final_url=None, title=title, chars=len(text), status="ok",
                               error=None, path=path, surface=channel)
        saved = text, path
    reason = f"{err.get('code')}: {err.get('message')}" if err else "no items"
    for u in inputs:
        if u in failed or not items:
            LEDGER.record_page(url=u, final_url=None, title=None, chars=0, status="failed",
                               error=failed.get(u) or reason, path=None, surface=channel)
    return saved


def read_x_posts(urls: list[str]) -> tuple[list[dict], list[dict], list[str]]:
    """X post URLs for `web read`, through rsrc: (results, errors, URLs left to the fetch
    chain because rsrc failed transiently). A rate limit ends rsrc for the rest."""
    results: list[dict] = []
    errors: list[dict] = []
    rest: list[str] = []
    stop = None
    for u in urls:
        if stop:
            errors.append({"url": u, "error": stop, "status": "rsrc", "recorded": True})
            LEDGER.record_page(url=u, final_url=None, title=None, chars=0, status="failed",
                               error=stop, path=None, surface="x")
            continue
        args = ["read", u]
        env = rsrc_run("x", args)
        err = env.get("error") or {}
        if err.get("code") in RSRC_RETRYABLE and not env.get("items"):
            note(f"{u}: rsrc x read {err['code']}; reading it through the page fetchers")
            rest.append(u)
            continue
        saved = rsrc_record("x", args, env)
        if saved:
            results.append({"url": u, "title": _rsrc_title(env["items"]), "text": saved[0],
                            "storePath": saved[1], "route": f"rsrc x read ({env.get('backend')})",
                            "recorded": True})
            continue
        code = err.get("code") or "empty"
        msg = f"rsrc x {code}: {err.get('message')}; {RSRC_ADVICE.get(code, 'report it')}"
        errors.append({"url": u, "error": msg, "status": "rsrc", "recorded": True})
        if code == "rate_limited":
            stop = msg
    return results, errors, rest


def run_rsrc(a: argparse.Namespace) -> int:
    """`web <channel> <action> ...`: rsrc's own arguments, plus web's --lane, --max-chars,
    --grep and --context. Exit 0 with items or none, 75 transient, 1 otherwise."""
    global LANE
    channel = a.cmd
    wp = argparse.ArgumentParser(prog=f"web {channel}", add_help=False, allow_abbrev=False)
    wp.add_argument("--lane")
    wp.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    wp.add_argument("--grep", action="append")
    wp.add_argument("--context", type=int, default=DEFAULT_GREP_CONTEXT)
    o, rest = wp.parse_known_args(a.args)
    if o.lane:
        LANE = o.lane
    head = rest[:rest.index("--")] if "--" in rest else rest
    if {"-h", "--help"} & set(head):
        print(f"web {channel}: {' | '.join(RSRC_ACTIONS[channel])}; web adds --lane, --max-chars, "
              f"--grep and --context. rsrc's own help:\n")
        sys.stdout.flush()
        action = [t for t in head[:1] if t in RSRC_ACTIONS[channel]]
        return subprocess.run([rsrc_exe(), channel, *action, "--help"]).returncode
    args = rsrc_args(channel, rest)
    env = rsrc_run(channel, args)
    err = env.get("error") or {}
    if (channel, args[0]) == ("x", "search") and not env.get("items") and err.get("code") in RSRC_RETRYABLE:
        note(f"rsrc x search {err['code']}: {err.get('message')}; searching through the X API (xurl), "
             f"billed ${XURL_POST_COST} per post returned")
        env = xurl_search(args)
    saved = rsrc_record(channel, args, env)
    items = [i for i in env.get("items") or [] if isinstance(i, dict)]
    meta = env.get("meta") or {}
    if args[0] == "search" and (items or not env.get("error")):
        query = (env.get("input") or {}).get("query")
        print(f"{len(items)} results for {query!r} · via {channel} search ({env.get('backend') or '?'}); "
              f"leads to read, not evidence")
        for n in meta.get("notes") or []:
            print(f"note: {n}")
        for i, it in enumerate(items, 1):
            eng = ", ".join(f"{k} {v}" for k, v in (it.get("engagement") or {}).items() if v is not None)
            head = " · ".join(str(x) for x in (it.get("title") or _clip(it.get("text") or "", 100),
                                               it.get("author"), it.get("published_at"), eng) if x)
            print(f"\n[{i}] {head}\n    {it.get('url') or ''}")
            if it.get("title") and it.get("text"):
                print(f"    {_clip(it['text'])}")
    elif saved:
        shown = next((v for val in (env.get("input") or {}).values()
                      for v in (val if isinstance(val, list) else [val])
                      if isinstance(v, str) and re.match(r"^https?://", v)), None) or items[0].get("url") or channel
        r = {"url": shown, "title": _rsrc_title(items),
             "route": f"rsrc {channel} {args[0]} ({env.get('backend') or '?'})"}
        grep = compile_grep(o.grep)
        if grep is not None:
            print_matches(r, saved[0], saved[1], grep, o.context)
        else:
            print_page(r, saved[0], saved[1], o.max_chars)
    if meta.get("rejected"):
        print(f"[web] {len(meta['rejected'])} item(s) rsrc rejected as a block page or the wrong item; "
              f"never cite them")
    err = env.get("error")
    if isinstance(err, dict) and err.get("code"):
        code = err["code"]
        partial = f"; the {len(items)} item(s) read before it are saved and logged" if items else ""
        advice = RSRC_ADVICE.get(code, "report it")
        print(f"\n[web] rsrc {channel} {args[0]} {code}: {err.get('message')}{partial}. "
              f"{advice[0].upper()}{advice[1:]}.", file=sys.stderr, flush=True)
        return EX_RETRYABLE if code in RSRC_RETRYABLE else 1
    if args[0] != "search":
        print(f"\n[web] {len(items)} items" + ("" if items else ": nothing to read for this input"))
    return 0


# ---------------------------------------------------------------- github

def github_token() -> str:
    """GITHUB_TOKEN from env, keys.env, or the gh CLI's stored login."""
    tok = env_key("GITHUB_TOKEN")
    if tok:
        return tok
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def parse_github_target(spec: str, path: str | None, ref: str | None) -> tuple[str, str, str | None, str]:
    """(owner, repo, path, ref) from `owner/repo`, a github.com blob/tree/raw
    URL, or a raw.githubusercontent.com URL. --ref beats a ref in the URL;
    both beat the HEAD default."""
    s = spec.strip()
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/]+)/([^/#?]+)"
                 r"(?:/(?:blob|tree|raw)/([^/#?]+)(?:/([^#?]*))?)?/?$", s)
    if m:
        o, r, url_ref, url_path = m.groups()
        return o, re.sub(r"\.git$", "", r), path or (url_path or None), ref or url_ref or "HEAD"
    m = re.match(r"^(?:https?://)?raw\.githubusercontent\.com/([^/]+)/([^/]+)/"
                 r"(?:refs/heads/)?([^/]+)/([^#?]+)$", s)
    if m:
        o, r, url_ref, url_path = m.groups()
        return o, r, path or url_path, ref or url_ref
    m = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", s)
    if m:
        return m.group(1), m.group(2), path, ref or "HEAD"
    raise Fatal(f"github expects <owner>/<repo> or a github.com URL, got {spec!r}")


def github_raw(owner: str, repo: str, ref: str, path: str) -> tuple[str, str, str]:
    """(text, url, resolved_ref). HEAD resolves to the default branch on
    raw.githubusercontent.com; if it is rejected, main then master are tried."""
    refs = [ref] + (["main", "master"] if ref == "HEAD" else [])
    last = ""
    for candidate in refs:
        url = f"https://raw.githubusercontent.com/{owner}/{repo}/{candidate}/{path}"
        req = urllib.request.Request(url, headers={"User-Agent": "web"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8", errors="replace"), url, candidate
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code != 404:
                raise Fatal(f"github {url}: {last}")
        except (OSError, http.client.HTTPException) as exc:
            raise Retryable(f"github transport failure for {url}: {exc}")
    raise Fatal(f"{last} for {owner}/{repo}@{ref}:{path}. Run "
                f"`web github {owner}/{repo} --tree --filter <name>` to find the real path.")


def run_github(a: argparse.Namespace) -> int:
    owner, repo, path, ref = parse_github_target(a.repo, a.path, a.ref)
    if a.tree:
        token = github_token()
        if not token:
            note("no GITHUB_TOKEN: unauthenticated GitHub API allows 60 requests/hour "
                 f"(set GITHUB_TOKEN in {KEYS_FILE})")
        headers = {"Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{ref}?recursive=1"
        try:
            data = _json_call(url, headers)
        except HTTPFailure as exc:
            if exc.code in (403, 429):
                raise Fatal(f"GitHub API rate limit for {owner}/{repo} ({exc}). Set "
                            f"GITHUB_TOKEN, or `web read https://github.com/{owner}/{repo}` "
                            f"for the rendered file list.")
            if exc.code == 404:
                raise Fatal(f"{owner}/{repo}@{ref} not found on the GitHub API "
                            f"(private repo, wrong ref, or wrong name)")
            raise Retryable(f"github tree {owner}/{repo}: {exc}")
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise Retryable(f"github tree {owner}/{repo}: {exc}")
        entries = [t for t in data.get("tree") or [] if t.get("type") == "blob"]
        if a.filter:
            needle = a.filter.lower()
            entries = [t for t in entries if needle in t["path"].lower()]
        LEDGER.record_query(f"github tree {owner}/{repo}@{ref}",
                            {"filter": a.filter or ""}, "github", len(entries))
        if a.json:
            json.dump({"repo": f"{owner}/{repo}", "ref": ref, "sha": data.get("sha"),
                       "truncated": bool(data.get("truncated")),
                       "files": [{"path": t["path"], "size": t.get("size")} for t in entries]},
                      sys.stdout, indent=1)
            print()
            return 0
        flt = f" matching {a.filter!r}" if a.filter else ""
        trunc = "; the API truncated this listing, narrow with --filter" if data.get("truncated") else ""
        print(f"{owner}/{repo}@{ref} ({(data.get('sha') or '')[:10]}): {len(entries)} files{flt}{trunc}")
        for t in entries:
            print(f"  {t.get('size') or 0:>8}  {t['path']}")
        return 0
    if not path:
        raise Fatal("github needs a <path> to read, or --tree to list the repository")
    try:
        text, url, resolved = github_raw(owner, repo, ref, path)
    except Fatal as exc:
        LEDGER.record_page(url=f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}",
                           final_url=None, title=None, chars=0, status="failed",
                           error=str(exc)[:200], path=None, surface="github")
        raise
    r = {"url": url, "final_url": f"https://github.com/{owner}/{repo}/blob/{resolved}/{path}",
         "title": f"{owner}/{repo}:{path}@{resolved}", "text": text, "route": "github"}
    return emit_fetch({"results": [r], "errors": []}, [], a, surface="github")


# ------------------------------------------------------------------- log

def _ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def run_log(a: argparse.Namespace) -> int:
    lane = LANE if a.lane_explicit else None
    since = parse_date(a.since, "--since").timestamp() if a.since else None
    pages = distinct_pages(LEDGER.pages(lane, since))
    queries = LEDGER.queries(lane, since)
    ok = [p for p in pages if p["status"] == "ok"]
    if a.json:
        json.dump({"lane": lane or "*", "since": a.since,
                   "distinctUrls": len(pages), "okUrls": len(ok), "failedUrls": len(pages) - len(ok),
                   "urls": pages,
                   "queries": [dict(q) for q in queries]}, sys.stdout, indent=1)
        print()
        return 0
    scope = f"lane {lane}" if lane else "all lanes"
    when = f" since {a.since}" if a.since else ""
    retried = sum(1 for p in pages if p["status"] == "ok" and p["failures"])
    print(f"[web] log {scope}{when}: {len(pages)} distinct URLs read "
          f"({len(ok)} ok, {len(pages) - len(ok)} failed, {retried} ok after a failed attempt), "
          f"{len(queries)} queries")
    if pages:
        print("URLS:")
    for p in pages:
        lane_col = "" if lane else f" [{p['lane']}]"
        tries = (f" [reads {p['reads']}" + (f", {p['failures']} failed" if p["failures"] else "") + "]"
                 if p["reads"] > 1 else "")
        if p["status"] == "ok":
            print(f"  ok     {p['chars']:>7}  {p['surface']:<6} {p['path']}  {p['url']}{lane_col}{tries}")
        else:
            print(f"  FAILED       -  {p['surface']:<6} {p['url']}{lane_col}{tries} :: {p['error']}")
    if queries:
        print("QUERIES:")
    for q in queries:
        lane_col = "" if lane else f" [{q['lane']}]"
        params = q["params"] if q["params"] not in ("{}", None) else ""
        print(f"  {_ts(q['ts'])}  {q['provider']:<8} n={q['n']:<3} {q['query']!r}{lane_col} {params}")
    return 0


# ----------------------------------------------------------------- check

DEPTHS_READ = {"page", "full", "source-code", "social-thread"}
DEPTHS_UNLOGGED = {"snippet", "measured"}
TIER_CAPPED = {"vendor", "aggregator", "reporting", "practitioner", "social-thread"}
X_HOSTS = ("x.com", "twitter.com", "api.fxtwitter.com")
X_SITE_HOSTS = {"docs.x.com", "developer.x.com", "developer.twitter.com", "help.x.com",
                "help.twitter.com", "about.x.com", "business.x.com", "blog.x.com", "blog.twitter.com"}
UGC_HOSTS = X_HOSTS + ("reddit.com", "wikipedia.org", "news.ycombinator.com", "quora.com",
                       "medium.com", "substack.com", "linkedin.com")
LOGGED_SURFACES = {"search", "fetch", "crawl", "map", "github", *RSRC_ACTIONS}
DOC_NAMES = ("SYNTHESIS.md", "SYNTHESIS.json", "NOTE.md", "MAP.md")
_NOT_USED = re.compile(r"\bnot (invoked|used|required|needed|called|attempted)\b|\bunused\b|"
                       r"\bno (browser|reddit|github|search|x) (use|calls?|reads?|fetch(es)?)\b|"
                       r"\b0 (calls?|queries|fetches|reads)\b|\bn/a\b", re.I)
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
                         "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"'})


def norm_text(s: str) -> str:
    s = (s or "").lower().translate(_QUOTES)
    s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]", "-", s)
    s = re.sub(r"!?\[([^\]]*)\]\([^)\s]*\)", r"\1", s)   # a markdown link reads as its text
    s = re.sub(r"[`*_>#|\[\]()]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def shingles(words: list[str], n: int = 5) -> set[tuple[str, ...]]:
    if len(words) < n:
        return {tuple(words)} if words else set()
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


_SHINGLE_CACHE: dict[int, set] = {}


def quote_in_text(datum: str, text: str) -> bool:
    """Substring, else >=50% 5-word shingle overlap, else any material
    numeric token (>=2 chars, not a bare year) present."""
    nd, nt = norm_text(datum), norm_text(text)
    if nd in nt:
        return True
    words = nd.split()
    dsh = shingles(words)
    if dsh:
        key = id(text)
        if key not in _SHINGLE_CACHE:
            _SHINGLE_CACHE[key] = shingles(nt.split())
        if len(dsh & _SHINGLE_CACHE[key]) / len(dsh) >= 0.5:
            return True
    for tok in re.findall(r"\d[\d.,]*", nd):
        tok = tok.strip(".,")
        if len(tok) >= 2 and not re.fullmatch(r"(19|20)\d\d", tok) and tok in nt:
            return True
    return False


# The quote match above passes any datum sharing one number with the page, so check also
# asks a decision model whether the cited pages support each claim. On 238 cited sentences
# scored against whole pages (deep-research-practice-2026-10), Jev 1.14 ranked supported
# above unsupported 88.5% of the time (AUC vs a Sonnet judge); p < LOW_SUPPORT caught half the
# unsupported and 6% of the supported. A screen that picks claims for a verifier, never a verdict.
SUPPORT_MODEL = "typesafe/jev-1.14"
LOW_SUPPORT = 0.3
SUPPORT_CHARS = 800_000     # Jev 1.14 reads 262,144 tokens
SUPPORT_JOBS = 8
SUPPORT_QUESTION = {"supported": {
    "type": "noul",
    "instructions": "Does the source text state or directly imply every fact in the claim, "
                    "including each number, name, version, date and qualifier?",
    "criteria": {"true": "Every fact in the claim appears in or follows directly from the source.",
                 "false": "At least one fact, number, name, date or qualifier in the claim is "
                          "missing from or contradicted by the source."}}}


def _support_one(key: str, claim: str, text: str) -> float:
    body = {"model": SUPPORT_MODEL, "state": {"claim": claim, "source": text[:SUPPORT_CHARS]},
            "questions": SUPPORT_QUESTION}
    for attempt in range(3):
        try:
            r = _json_call(DECISIONS_URL, {"Authorization": f"Bearer {key}"}, body, timeout=120)
            return float(r["answers"]["supported"]["noul"])
        except HTTPFailure as exc:
            if attempt == 2 or not (exc.code == 429 or exc.code >= 500):
                raise
            time.sleep(2 + 2 * attempt)
    raise AssertionError("unreachable")


def support_scores(pairs: list[tuple[str, str]]) -> tuple[list[float | None], str | None]:
    """P(the text supports the claim) per (claim, text); None where it could not be scored,
    with the first reason. Scores are cached in the ledger, so a re-check costs nothing."""
    import concurrent.futures as cf
    ids = [hashlib.sha1(f"{SUPPORT_MODEL}\0{c}\0{t}".encode()).hexdigest() for c, t in pairs]
    cached = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        cached.update(LEDGER.db.execute(
            f"SELECT key, p FROM support WHERE key IN ({','.join('?' * len(chunk))})", chunk).fetchall())
    out: list[float | None] = [cached.get(k) for k in ids]
    todo = [i for i, p in enumerate(out) if p is None]
    if not todo:
        return out, None
    key = env_key("OPENROUTER_API_KEY")
    if not key:
        return out, "no OPENROUTER_API_KEY"
    errors: list[str] = []
    with cf.ThreadPoolExecutor(SUPPORT_JOBS) as ex:
        futs = {ex.submit(_support_one, key, *pairs[i]): i for i in todo}
        for f in cf.as_completed(futs):
            try:
                out[futs[f]] = f.result()
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(str(exc)[:160])
    now = time.time()
    LEDGER.db.executemany("INSERT OR REPLACE INTO support VALUES (?,?,?)",
                          [(ids[i], out[i], now) for i in todo if out[i] is not None])
    return out, (errors[0] if errors else None)


def support_flags(items: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """items: (where, claim, cited text). LOW_SUPPORT per weak claim, one NOTE for any unscored."""
    if not items:
        return []
    ps, err = support_scores([(c, t) for _, c, t in items])
    flags = [("WARN", "LOW_SUPPORT", f"{where} p={p:.2f} {claim[:90]!r}")
             for (where, claim, _), p in zip(items, ps) if p is not None and p < LOW_SUPPORT]
    missing = sum(p is None for p in ps)
    if missing:
        flags.append(("NOTE", "SUPPORT_UNCHECKED", f"{missing} of {len(ps)} claims not scored: {err}"))
    return flags


def _host_in(url: str, hosts: tuple[str, ...]) -> bool:
    host = canon_url(url).split("/")[0]
    if host in X_SITE_HOSTS:
        return False   # developer/help/company pages, not posts
    return any(host == h or host.endswith("." + h) for h in hosts)


def read_chars(row: sqlite3.Row) -> int:
    """A read's length for the thin-page check. An rsrc read is a whole post, comment or
    review from the source's own record, never a script stub, however short it is."""
    chars = row["chars"] or 0
    return max(chars, THIN_PAGE_CHARS) if row["surface"] in RSRC_ACTIONS else chars


def is_ugc_url(url: str) -> bool:
    """Forum, wiki, X and blog-platform hosts: practitioner tier whatever the
    worker labelled them (one poisoned Reddit page reaches 38-51% of reports)."""
    return _host_in(url, UGC_HOSTS)


def lane_candidates(path: str, data: dict, explicit: str | None) -> list[str]:
    cands = [explicit] if explicit else []
    stem = os.path.splitext(os.path.basename(path))[0]
    for c in (stem, data.get("slice") if isinstance(data, dict) else None):
        if c and c not in cands:
            cands.append(c)
    return cands


def check_dossier(path: str, explicit_lane: str | None = None) -> dict:
    """Mechanical checks. Returns {flags: [(level, code, detail)], ...}."""
    res: dict = {"path": path, "flags": [], "lane": None, "since": None, "logged": 0, "failed": 0,
                 "kind": None, "data": None, "bytes": 0, "checkable": 0, "unverified": 0}
    flags = res["flags"]
    try:
        res["bytes"] = os.path.getsize(path)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        flags.append(("FAIL", "PARSE_ERROR", str(exc)))
        return res
    res["data"] = data
    if not isinstance(data, dict):
        flags.append(("FAIL", "PARSE_ERROR", "top level is not an object"))
        return res
    claims = data.get("claims") if isinstance(data.get("claims"), list) else None
    verdicts = data.get("verdicts") if isinstance(data.get("verdicts"), list) else None
    directions = data.get("directions") if isinstance(data.get("directions"), list) else None
    res["kind"] = "verdicts" if verdicts is not None else "claims" if claims is not None \
        else "directions" if directions is not None else None

    # lane + log, scoped to this run
    run = run_of(run_dir_of(path))
    lane, since = resolve_lane(lane_candidates(path, data, explicit_lane), run, explicit_lane)
    res["lane"], res["since"] = lane, since
    rows = LEDGER.pages(lane, since)
    log = distinct_pages(rows)
    logged_keys = {cite_key(p["url"]) for p in log if p["status"] == "ok"}
    best_chars: dict[str, int] = {}
    for r in rows:
        if r["status"] == "ok":
            k = cite_key(r["url"] or "")
            best_chars[k] = max(best_chars.get(k, 0), read_chars(r))
    failed_keys = {cite_key(p["url"]) for p in log if p["status"] != "ok"}
    # Reads made without a lane land under 'unknown'; they still prove a read
    # through web happened, so they downgrade the citation flag to WARN.
    unknown_keys = {cite_key(p["url"]) for p in distinct_pages(LEDGER.pages("unknown", run[1]))
                    if p["status"] == "ok"} if lane != "unknown" else set()
    res["logged"] = len(logged_keys)
    res["failed"] = len(failed_keys)
    have_log = bool(log)
    if not have_log:
        flags.append(("WARN", "NO_FETCH_LOG", f"no pages read under lane {lane!r} in this run; "
                      f"pass --lane if the reads were logged under another name"))

    # stub
    if res["bytes"] < 2000:
        flags.append(("FAIL", "STUB", f"{res['bytes']} bytes"))
    if res["kind"] is None:
        flags.append(("FAIL", "STUB", "no claims, verdicts or directions"))
    elif claims is not None and not claims and data.get("status") == "complete":
        flags.append(("FAIL", "STUB", "claims empty with status complete"))

    tool_health = data.get("toolHealth") if isinstance(data.get("toolHealth"), list) else []
    # A page the worker read through the browser tool after web failed on it
    # is the one sanctioned outside read; it downgrades to WARN, nothing else does.
    used_browser = any(isinstance(t, dict) and t.get("surface") == "browser"
                       and not _NOT_USED.search(str(t.get("detail") or ""))
                       for t in tool_health)

    def cite_check(url: str, depth: str, where: str) -> None:
        if depth in DEPTHS_UNLOGGED or not url:
            return
        k = cite_key(url)
        if k not in logged_keys:
            if k in unknown_keys:
                flags.append(("WARN", "UNFETCHED_CITATION",
                              f"{url} read under lane 'unknown'; pass --lane ({where}, readDepth {depth})"))
                return
            if k in failed_keys and used_browser:
                flags.append(("WARN", "UNFETCHED_CITATION",
                              f"{url} (web read failed; browser read per toolHealth) ({where}, readDepth {depth})"))
                return
            extra = " (read failed)" if k in failed_keys else ""
            flags.append(("FAIL", "UNFETCHED_CITATION", f"{url}{extra} ({where}, readDepth {depth})"))
        elif best_chars.get(k, 0) < THIN_PAGE_CHARS:
            flags.append(("WARN", "THIN_PAGE", f"{url} ({best_chars.get(k, 0)} chars; {where})"))

    def quote_check(datum: str, urls: list[str], where: str) -> None:
        if not isinstance(datum, str) or len(datum) < 30:
            return
        texts = [t for t in (stored_text(u)[0] for u in urls if u) if t]
        if not texts:
            return
        res["checkable"] += 1
        if not any(quote_in_text(datum, t) for t in texts):
            res["unverified"] += 1
            flags.append(("WARN", "UNVERIFIED_QUOTE", f"{where} {datum[:70]!r} not in stored text of {urls[0]}"))

    if claims is not None:
        confs = []
        to_score: list[tuple[str, str, str]] = []
        for i, c in enumerate(claims, 1):
            if not isinstance(c, dict):
                flags.append(("FAIL", "NO_SOURCE_CLAIM", f"{i}: claim is not an object"))
                continue
            confs.append(c.get("confidence"))
            sources = [s for s in (c.get("sources") or []) if isinstance(s, dict)]
            if not sources:
                flags.append(("FAIL", "NO_SOURCE_CLAIM", f"{i}: {str(c.get('claim'))[:70]!r}"))
                continue
            depths = [s.get("readDepth") for s in sources]
            if all(d == "snippet" for d in depths):
                flags.append(("FAIL", "SNIPPET_ONLY_CLAIM", f"{i}: {str(c.get('claim'))[:70]!r}"))
            types = {"social-thread" if is_ugc_url(s.get("url") or "") else s.get("sourceType")
                     for s in sources}
            if c.get("confidence") == "high" and types and types <= TIER_CAPPED:
                ugc = any(is_ugc_url(s.get("url") or "") for s in sources)
                flags.append(("WARN", "TIER_CAP_VIOLATION",
                              f"{i}: high on {'/'.join(sorted(t or '?' for t in types))} sources only"
                              + (" (forum/wiki/X hosts count as social-thread whatever the label)"
                                 if ugc else "")))
            text = f"{c.get('claim') or ''} {c.get('support') or ''}"
            if re.search(r"\b(MIT|BSD|MPL|GPL|LGPL|AGPL|CC0|RAIL)\b", text) or \
                    re.search(r"\b(apache|cc-by|openrail|creative commons|non-?commercial|"
                              r"licen[cs]ed (under|as)|license:)\b", text, re.I):
                urls = [s.get("url") or "" for s in sources]
                if not any("license" in u.lower()
                           or re.match(r"^huggingface\.co/[^/]+/[^/]+$", canon_url(u))
                           or "/api/v1/models/" in u or "huggingface.co/api/models/" in u
                           for u in urls):
                    flags.append(("WARN", "UNSOURCED_LICENSE", f"{i}: no LICENSE file or model-card source"))
            pages = []
            for j, s in enumerate(sources, 1):
                depth = s.get("readDepth") or ""
                cite_check(s.get("url") or "", depth, f"claim {i}.{j}")
                if depth in DEPTHS_READ:
                    quote_check(s.get("datum") or "", [s.get("url") or ""], f"{i}.{j}")
                    page = stored_text(s.get("url") or "")[0]
                    if page and page not in pages:
                        pages.append(page)
            if pages and isinstance(c.get("claim"), str) and c["claim"].strip():
                to_score.append((f"{i}:", c["claim"], "\n\n=====\n\n".join(pages)))
        flags.extend(support_flags(to_score))
        if len(confs) >= 5 and all(x == "high" for x in confs):
            flags.append(("WARN", "ALL_HIGH", f"{len(confs)} claims, 100% high"))
        stop = data.get("stoppedBecause")
        if not isinstance(stop, str) or not stop.strip():
            flags.append(("WARN", "NO_STOP_REASON", "stoppedBecause missing or empty"))

    if verdicts is not None:
        for i, v in enumerate(verdicts, 1):
            if not isinstance(v, dict):
                continue
            urls = [u for u in (v.get("reFetchedUrls") or []) if isinstance(u, str)]
            for u in urls:
                cite_check(u, "full", f"verdict {i}")
            quote_check(v.get("decidingQuote") or "", urls, f"{i}")

    if directions is not None:
        for i, d in enumerate(directions, 1):
            if not isinstance(d, dict):
                continue
            for j, s in enumerate(d.get("inspiredBy") or [], 1):
                if isinstance(s, dict):
                    cite_check(s.get("url") or "", s.get("readDepth") or "page", f"direction {i}.{j}")
                elif isinstance(s, str):
                    cite_check(s, "page", f"direction {i}.{j}")

    if res["checkable"] and res["unverified"] / res["checkable"] > 0.5:
        flags.append(("FAIL", "UNVERIFIED_QUOTES",
                      f"{res['unverified']}/{res['checkable']} checkable datums not found in stored text"))

    reported = data.get("fetchedUrlCount")
    if have_log and isinstance(reported, (int, float)) and logged_keys:
        if abs(reported - len(logged_keys)) / len(logged_keys) > 0.25:
            flags.append(("WARN", "COUNT_DRIFT",
                          f"fetchedUrlCount {reported} reported vs {len(logged_keys)} logged ok URLs"))
    if have_log and tool_health:
        # A surface the worker reports as used must show up in its own log.
        seen = {p["surface"] for p in rows}
        for q in LEDGER.queries(lane, since):
            p = q["provider"]
            seen.add(p if p in ("github", "map") or p in RSRC_ACTIONS else "search")
        for t in tool_health:
            if not isinstance(t, dict):
                continue
            surface = str(t.get("surface") or "").lower()
            surface = "fetch" if surface == "read" else surface
            if surface not in LOGGED_SURFACES or surface in seen or \
                    _NOT_USED.search(str(t.get("detail") or "")):
                continue
            flags.append(("WARN", "TOOLHEALTH_UNLOGGED_SURFACE",
                          f"toolHealth reports {surface} {t.get('outcome') or '?'} but the lane "
                          f"log has no {surface} rows; say 'not used' or drop the entry"))
    if have_log and failed_keys and tool_health and \
            all(isinstance(t, dict) and t.get("outcome") == "ok" for t in tool_health):
        flags.append(("WARN", "TOOLHEALTH_OK_WITH_FAILURES",
                      f"{len(failed_keys)} failed URL(s) in the read log, every toolHealth outcome is ok"))
    return res


def flag_lines(flags: list[tuple[str, str, str]]) -> list[str]:
    return [f"{lvl} {code} {detail}" for lvl, code, detail in flags]


def flag_summary(flags: list[tuple[str, str, str]]) -> str:
    n_fail = sum(1 for f in flags if f[0] == "FAIL")
    n_warn = sum(1 for f in flags if f[0] == "WARN")
    return f"{n_fail} FAIL, {n_warn} WARN"


_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`]+")


def _urls_in_text(text: str) -> list[str]:
    out: list[str] = []
    for m in _URL_RE.finditer(text):
        u = m.group(0).rstrip(".,;:!?*'\"")
        if u not in out:
            out.append(u)
    return out


def note_flags(text: str) -> list[tuple[str, str, str]]:
    """A Dig note or a Trail map cites [n] in its text and lists each n under ## Sources as
    `[n] title · url`: one URL per number, nothing after it, no URL twice."""
    body, head, rest = text.partition("\n## Sources")
    if not head:
        return [("FAIL", "NO_SOURCES", "no ## Sources section")]
    sources = re.split(r"\n## ", rest, maxsplit=1)[0]
    flags: list[tuple[str, str, str]] = []
    listed: set[str] = set()
    first: dict[str, str] = {}
    for n, entry in re.findall(r"^\s*\[(\d+)\](.*)$", sources, re.M):
        listed.add(n)
        m = re.search(r"https?://\S+", entry)
        if not m:
            flags.append(("FAIL", "NO_SOURCE_URL", f"[{n}] has no URL: {entry.strip()[:80]}"))
            continue
        url = m.group(0).rstrip(".,;")
        if entry[m.end():].strip(" .,;"):
            flags.append(("FAIL", "TEXT_AFTER_URL", f"[{n}] has text after its URL: {entry[m.end():].strip()[:60]}"))
        k = cite_key(url)
        if k in first:
            flags.append(("FAIL", "DUPLICATE_SOURCE", f"[{n}] repeats the URL of [{first[k]}]: {url}"))
        first.setdefault(k, n)
    cited = sorted(set(re.findall(r"\[(\d+)\]", body)) - listed, key=int)
    return flags + [("FAIL", "MISSING_SOURCE", f"[{n}] cited but not listed under ## Sources") for n in cited]


def run_lane_names(run_dir: str) -> set[str]:
    """Bare lane names a run's workers may have logged under."""
    names = {"Orchestrator", "dig", "trail"}
    for f in _dossier_files(run_dir):
        label = _lane_label(run_dir, f)
        names.update({label, os.path.basename(label)})
        s = _dossier_slice(f)
        if s:
            names.add(s)
    return names


_REF_RE = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")


def cited_sentences(text: str) -> list[tuple[str, list[str]]]:
    """(sentence without its citations, cited URLs) for each sentence of a note or synthesis
    body that cites [n] (resolved through ## Sources) or an inline URL. Tables and the
    Sources and Unsure sections are skipped."""
    sources: dict[int, str] = {}
    body: list[str] = []
    section = ""
    for line in text.splitlines():
        if line.startswith("#"):
            section = line.lstrip("#").strip().lower() if line.startswith("## ") else section
            continue
        if section == "sources":
            m = re.match(r"^\s*\[(\d+)\].*?(https?://\S+)", line)
            if m:
                sources[int(m.group(1))] = m.group(2).rstrip(".,;")
        elif section != "unsure" and line.strip() and not line.lstrip().startswith("|"):
            body.append(line.strip().lstrip("-*• ").strip())
    out = []
    for line in body:
        for s in re.split(r"(?<=[.!?\]])\s+(?=[A-Z\"*(])", line):
            refs = []
            for g in _REF_RE.findall(s):
                for part in re.split(r"\s*,\s*", g):
                    ends = [int(x) for x in re.split(r"\s*[–-]\s*", part) if x]
                    lo, hi = ends[0], ends[-1]
                    refs += range(lo, hi + 1) if 0 <= hi - lo <= 20 else [lo, hi]
            cited = [sources[r] for r in dict.fromkeys(refs) if r in sources] + _urls_in_text(s)
            claim = re.sub(r"\(\s*[,;]?\s*\)", "", _URL_RE.sub("", _REF_RE.sub("", s)))
            claim = re.sub(r"\s+", " ", claim).strip()
            if cited and len(claim) > 20:
                out.append((claim, list(dict.fromkeys(cited))))
    return out



def check_docs(files: list[str], run_dir: str | None, explicit: str | None) -> int:
    """Every URL in a synthesis or note must be a page read through web,
    by this run when there is one, so nothing cited points at a page nobody opened."""
    urls: list[str] = []
    flags: list[tuple[str, str, str]] = []
    to_score: list[tuple[str, str, str]] = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            text = fh.read()
        if os.path.basename(f) in ("NOTE.md", "MAP.md"):
            flags += note_flags(text)
        for u in _urls_in_text(text):
            if u not in urls:
                urls.append(u)
        if f.endswith(".md"):
            for n, (sentence, cited) in enumerate(cited_sentences(text), 1):
                pages = list(dict.fromkeys(t for t in (stored_text(u)[0] for u in cited) if t))
                if pages:
                    to_score.append((f"{os.path.basename(f)} sentence {n}:", sentence, "\n\n=====\n\n".join(pages)))
    flags += support_flags(to_score)
    in_run = None
    if run_dir:
        slug, start = run_of(run_dir)
        bare = run_lane_names(run_dir)

        def in_run(lane: str, ts: float) -> bool:
            return (lane == explicit or lane == slug or lane.startswith(slug + "/")
                    or (lane in bare and ts >= start))
    by_key: dict[str, list[tuple[str, float, int]]] = {}
    for p in LEDGER.db.execute("SELECT url, lane, ts, chars, surface FROM pages "
                               "WHERE status='ok' AND url IS NOT NULL"):
        by_key.setdefault(cite_key(p["url"]), []).append((p["lane"], p["ts"], read_chars(p)))
    matched = via_repo = 0
    for u in urls:
        reads = by_key.get(cite_key(u))
        repo = False
        if not reads:
            # A repository or model root cited for files read from it
            # (README.md, LICENSE, model card) is the normal citation form.
            m = re.match(r"^(github\.com|huggingface\.co)/([^/]+)/([^/]+)$", canon_url(u))
            if m:
                prefix = f"{'github' if m.group(1) == 'github.com' else 'hf'}:{m.group(2)}/{m.group(3)}/"
                reads = [r for k, v in by_key.items() if k.startswith(prefix) for r in v]
                repo = bool(reads)
        if not reads:
            host = canon_url(u).split("/")[0]
            near = [k for k in by_key if k.split("/")[0] == host][:3]
            hint = f"; pages read on that host: {', '.join(near)}" if near else ""
            flags.append(("FAIL", "UNFETCHED_URL", f"{u} never read through web{hint}"))
        elif in_run is not None and not any(in_run(lane, ts) for lane, ts, _ in reads):
            lanes = sorted({lane for lane, _, _ in reads})
            flags.append(("WARN", "OTHER_RUN_URL",
                          f"{u} read only by other runs (lanes {', '.join(lanes[:5])})"))
        else:
            matched += 1
            via_repo += repo
            best = max(c for lane, ts, c in reads if in_run is None or in_run(lane, ts))
            if not repo and best < THIN_PAGE_CHARS:
                flags.append(("WARN", "THIN_PAGE", f"{u} ({best} chars)"))
    for line in flag_lines(flags):
        print(line)
    scope = "this run" if in_run is not None else "any lane"
    repo_note = f" ({via_repo} as repository/model roots whose files were read)" if via_repo else ""
    print(f"[web] check {', '.join(os.path.basename(f) for f in files)}: {flag_summary(flags)}; "
          f"{len(urls)} URLs, {matched} read by {scope}{repo_note}")
    return 0


def run_check(a: argparse.Namespace) -> int:
    target = os.path.abspath(os.path.expanduser(a.target))
    explicit = LANE if a.lane_explicit else None
    if os.path.isdir(target):
        docs = [os.path.join(target, n) for n in DOC_NAMES if os.path.isfile(os.path.join(target, n))]
        if not docs:
            raise Fatal(f"no {', '.join(DOC_NAMES)} under {target}")
        return check_docs(docs, target, explicit)
    if not os.path.isfile(target):
        raise Fatal(f"{target} is neither a run directory nor a file")
    name = os.path.basename(target)
    if name in DOC_NAMES:
        return check_docs([target], os.path.dirname(target), explicit)
    if target.endswith(".md"):
        return check_docs([target], None, explicit)
    res = check_dossier(target, explicit)
    for line in flag_lines(res["flags"]):
        print(line)
    kind = res["kind"] or "?"
    n = len(res["data"].get(kind) or []) if isinstance(res["data"], dict) and kind != "?" else 0
    print(f"[web] check {a.target}: {flag_summary(res["flags"])}; lane {res['lane']}, {kind} {n}, "
          f"{res['logged']} logged ok URLs, {res['failed']} failed, "
          f"{res['checkable']} checkable datums, {res['unverified']} unverified")
    return 1 if any(code == "PARSE_ERROR" for _, code, _ in res["flags"]) else 0


# ---------------------------------------------------------------- digest

def _dossier_files(d: str) -> list[str]:
    files = sorted(f for f in os.listdir(d) if f.endswith(".json") and f != "SYNTHESIS.json")
    out = [os.path.join(d, f) for f in files]
    vdir = os.path.join(d, "verify")
    if os.path.isdir(vdir):
        out += [os.path.join(vdir, f) for f in sorted(os.listdir(vdir)) if f.endswith(".json")]
    return out


def _lane_label(d: str, path: str) -> str:
    rel = os.path.relpath(path, d)
    return os.path.splitext(rel)[0]


def _dossier_slice(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            s = json.load(fh).get("slice")
    except (OSError, ValueError, AttributeError):
        return None
    return s if isinstance(s, str) and s else None


def _source_urls(data: dict) -> list[str]:
    urls = []
    for c in data.get("claims") or []:
        if isinstance(c, dict):
            urls += [s.get("url") for s in c.get("sources") or [] if isinstance(s, dict) and s.get("url")]
    for v in data.get("verdicts") or []:
        if isinstance(v, dict):
            urls += [u for u in v.get("reFetchedUrls") or [] if isinstance(u, str)]
    for dd in data.get("directions") or []:
        if isinstance(dd, dict):
            for s in dd.get("inspiredBy") or []:
                urls.append(s.get("url") if isinstance(s, dict) else s)
    return [u for u in urls if isinstance(u, str) and u]


def render_claim(i: int, c: dict) -> str:
    lines = [f"[{i}] ({c.get('kind') or '?'}, {c.get('confidence') or '?'}) {c.get('claim') or ''}"]
    if c.get("support"):
        lines.append(f"    support: {c['support']}")
    for s in c.get("sources") or []:
        if isinstance(s, dict):
            lines.append(f"    - {s.get('readDepth') or '?'} {s.get('sourceType') or '?'} "
                         f"{s.get('url') or ''} :: {s.get('datum') or ''}")
        else:
            lines.append(f"    - {json.dumps(s, ensure_ascii=False)}")
    if c.get("caveats"):
        cav = c["caveats"] if isinstance(c["caveats"], list) else [c["caveats"]]
        lines.append("    caveats: " + " | ".join(str(x) for x in cav))
    extra = {k: v for k, v in c.items() if k not in
             ("claim", "kind", "confidence", "support", "sources", "caveats")}
    if extra:
        lines.append(f"    extra: {json.dumps(extra, ensure_ascii=False)}")
    return "\n".join(lines)


def render_verdict(i: int, v: dict) -> str:
    lines = [f"[{i}] {v.get('verdict') or '?'} :: {v.get('claim') or ''}"]
    for sv in v.get("subVerdicts") or []:
        lines.append(f"    sub: {json.dumps(sv, ensure_ascii=False)}")
    if v.get("decidingQuote"):
        lines.append(f"    quote: {v['decidingQuote']}")
    for u in v.get("reFetchedUrls") or []:
        lines.append(f"    - refetched {u}")
    if v.get("correction"):
        lines.append(f"    correction: {v['correction']}")
    return "\n".join(lines)


def render_direction(i: int, d: dict) -> str:
    lines = [f"[{i}] {d.get('direction') or ''}"]
    for k in ("rationale", "nearestExistingWork", "risk"):
        if d.get(k):
            lines.append(f"    {k}: {d[k]}")
    for s in d.get("inspiredBy") or []:
        lines.append(f"    - {json.dumps(s, ensure_ascii=False) if not isinstance(s, str) else s}")
    return "\n".join(lines)


KNOWN_KEYS = {"slice", "asOf", "status", "verdict", "stoppedBecause", "claims", "verdicts",
              "directions", "contradictions", "gaps", "toolHealth", "queries",
              "uniqueSourceCount", "fetchedUrlCount"}


def render_lane(path: str, res: dict, window: tuple[int, int] | None) -> str:
    """Complete single-lane rendering, paginated by the claim window so no
    call exceeds the harness elision threshold."""
    data = res["data"]
    if not isinstance(data, dict):
        return "\n".join(flag_lines(res["flags"])) + f"\n[web] digest {path}: {flag_summary(res["flags"])}"
    kind = res["kind"] or "claims"
    items = data.get(kind) or []
    n = len(items)
    header = [f"== {data.get('slice') or _lane_label(os.path.dirname(path), path)} ({path})",
              f"status {data.get('status') or '?'} | asOf {data.get('asOf') or '?'} | {kind} {n} | "
              f"uniqueSourceCount {data.get('uniqueSourceCount', '?')} | fetchedUrlCount "
              f"{data.get('fetchedUrlCount', '?')} reported / {res['logged']} logged (lane {res['lane']}) | "
              f"{res['bytes']} bytes",
              f"VERDICT: {data.get('verdict') or '(none)'}",
              f"STOPPED BECAUSE: {data.get('stoppedBecause') or '(missing)'}",
              f"CHECK: {flag_summary(res["flags"])}"]
    tail = []
    if data.get("contradictions"):
        tail.append("CONTRADICTIONS:")
        for x in data["contradictions"]:
            if isinstance(x, dict):
                tail.append(f"  - {x.get('topic') or ''} :: positions: "
                            f"{' | '.join(str(p) for p in x.get('positions') or [])} :: "
                            f"resolution: {x.get('resolution') or ''}")
            else:
                tail.append(f"  - {x}")
    tail.append("GAPS:" if data.get("gaps") else "GAPS: (none)")
    tail += ["  - " + (g if isinstance(g, str) else json.dumps(g, ensure_ascii=False))
             for g in data.get("gaps") or []]
    tail.append("TOOLHEALTH:" if data.get("toolHealth") else "TOOLHEALTH: (none)")
    for t in data.get("toolHealth") or []:
        if isinstance(t, dict):
            tail.append(f"  - {t.get('surface') or '?'} {t.get('outcome') or '?'} :: {t.get('detail') or ''}")
        else:
            tail.append(f"  - {t}")
    q = data.get("queries")
    tail.append(f"QUERIES: {len(q) if isinstance(q, list) else q if q is not None else 0}")
    for k in data:
        if k not in KNOWN_KEYS:
            tail.append(f"EXTRA {k}: {json.dumps(data[k], ensure_ascii=False)}")
    tail.append("FLAGS:" if res["flags"] else "FLAGS: (none)")
    tail += ["  " + line for line in flag_lines(res["flags"])]

    render = {"claims": render_claim, "verdicts": render_verdict, "directions": render_direction}[kind]
    lo, hi = window or (1, n)
    lo, hi = max(1, lo), min(n, hi)
    fixed = "\n".join(header) + "\n" + "\n".join(tail)
    budget = DIGEST_SOFT_LIMIT - len(fixed) - 200
    blocks: list[str] = []
    used = 0
    last = lo - 1
    for i in range(lo, hi + 1):
        block = render(i, items[i - 1]) if isinstance(items[i - 1], dict) \
            else f"[{i}] {json.dumps(items[i - 1], ensure_ascii=False)}"
        if blocks and used + len(block) > budget:
            break
        if not blocks and len(block) > budget:
            block = block[:budget] + "\n    …[claim rendering cut at the output limit]"
        blocks.append(block)
        used += len(block) + 1
        last = i
    body = (f"{kind.upper()} {lo}-{last} of {n}:\n" + "\n".join(blocks) if blocks
            else f"{kind.upper()}: (none in window {lo}-{hi}; {n} total)")
    cont = f"\n[web] digest continues: --claims {last + 1}-{hi}" if last < hi else ""
    out = "\n".join(header) + "\n" + body + cont + "\n" + "\n".join(tail)
    if len(out) > DIGEST_HARD_LIMIT:
        out = out[:DIGEST_HARD_LIMIT - 60] + "\n…[digest cut at the hard output limit]"
    return out


def _parse_window(s: str | None) -> tuple[int, int] | None:
    if not s:
        return None
    m = re.fullmatch(r"(\d+)-(\d+)", s.strip())
    if not m or int(m.group(1)) < 1 or int(m.group(2)) < int(m.group(1)):
        raise Fatal(f"--claims expects A-B with 1 <= A <= B, got {s!r}")
    return int(m.group(1)), int(m.group(2))


def _lane_minutes(res: dict, path: str) -> str:
    """Minutes from the lane's first logged call in this run to the dossier write."""
    try:
        end = os.path.getmtime(path)
    except OSError:
        return "-"
    since = max(res["since"] or 0.0, end - 12 * 3600)
    lane = res["lane"]
    ts = [r["ts"] for r in LEDGER.pages(lane, since)] + [r["ts"] for r in LEDGER.queries(lane, since)]
    ts = [t for t in ts if t <= end + 60]
    return f"{(end - min(ts)) / 60:.0f}" if ts else "-"


def run_digest(a: argparse.Namespace) -> int:
    target = os.path.expanduser(a.target)
    explicit = LANE if a.lane_explicit else None
    window = _parse_window(a.claims)
    if os.path.isdir(target) and explicit:
        files = _dossier_files(target)
        pick = ([f for f in files if _lane_label(target, f) in (explicit, f"verify/{explicit}")]
                or [f for f in files if _dossier_slice(f) == explicit])
        if not pick:
            raise Fatal(f"no dossier for lane {explicit!r} under {target}")
        target, explicit = pick[0], None   # --lane picked the dossier; its reads resolve run-scoped
    if os.path.isfile(target):
        res = check_dossier(target, explicit)
        if a.json:
            json.dump({"file": target, "lane": res["lane"], "flags": flag_lines(res["flags"]),
                       "logged": res["logged"], "dossier": res["data"]}, sys.stdout, indent=1)
            print()
            return 0
        print(render_lane(target, res, window))
        return 0
    if not os.path.isdir(target):
        raise Fatal(f"{target} is neither a file nor a directory")
    files = _dossier_files(target)
    if not files:
        print(f"no *.json dossiers under {target}")
        return 0
    rows = []
    cited: dict[str, set[str]] = {}
    for f in files:
        res = check_dossier(f, None)
        data = res["data"] if isinstance(res["data"], dict) else {}
        label = _lane_label(target, f)
        for u in _source_urls(data):
            cited.setdefault(cite_key(u), set()).add(label)
        codes: dict[str, int] = {}
        for lvl, code, _ in res["flags"]:
            key = f"{'!' if lvl == 'FAIL' else ''}{code}"
            codes[key] = codes.get(key, 0) + 1
        confs = [c.get("confidence") for c in data.get("claims") or [] if isinstance(c, dict)] \
            if isinstance(data.get("claims"), list) else []
        rows.append({
            "lane": label, "status": data.get("status") or ("?" if data else "PARSE"),
            "claims": len(data.get("claims") or []) if isinstance(data.get("claims"), list) else 0,
            "verdicts": len(data.get("verdicts") or []) if isinstance(data.get("verdicts"), list) else 0,
            "confidence": {k: confs.count(k) for k in ("high", "medium", "low")},
            "hml": "/".join(str(confs.count(k)) for k in ("high", "medium", "low")) if confs else "-",
            "minutes": _lane_minutes(res, f),
            "uniq": data.get("uniqueSourceCount", "-"),
            "fetchedReported": data.get("fetchedUrlCount", "-"), "fetchedLogged": res["logged"],
            "bytes": res["bytes"],
            "gaps": len(data.get("gaps") or []) if isinstance(data.get("gaps"), list) else 0,
            "contradictions": len(data.get("contradictions") or []) if isinstance(data.get("contradictions"), list) else 0,
            "fail": sum(1 for x in res["flags"] if x[0] == "FAIL"),
            "warn": sum(1 for x in res["flags"] if x[0] == "WARN"),
            "flags": " ".join(f"{k}{'×' + str(v) if v > 1 else ''}" for k, v in sorted(codes.items())),
            "stoppedBecause": bool(data.get("stoppedBecause")),
        })
    shared = sorted((k, sorted(v)) for k, v in cited.items() if len(v) >= 2)
    if a.json:
        json.dump({"dir": target, "lanes": rows, "uniqueUrls": len(cited),
                   "sharedUrls": [{"url": k, "lanes": v} for k, v in shared]}, sys.stdout, indent=1)
        print()
        return 0
    widths = {"lane": max(4, max(len(r["lane"]) for r in rows))}
    print(f"[web] digest {target}: {len(rows)} dossiers")
    print(f"{'lane':<{widths['lane']}}  status    claims verd   H/M/L   min  uniq  fetched rep/log     KB  gaps contra stop  flags")
    for r in rows:
        fetched = f"{r['fetchedReported']}/{r['fetchedLogged']}"
        flags = (f"F:{r['fail']} W:{r['warn']} {r['flags']}" if r["flags"] else "-")
        print(f"{r['lane']:<{widths['lane']}}  {str(r['status']):<9} {r['claims']:>5} {r['verdicts']:>5} "
              f"{r['hml']:>7} {r['minutes']:>5} "
              f"{str(r['uniq']):>5}  {fetched:>15} {r['bytes'] / 1024:>6.1f} {r['gaps']:>5} {r['contradictions']:>6} "
              f"{'y' if r['stoppedBecause'] else '-':>4}  {flags}")
    print(f"\nunique URLs across the wave: {len(cited)}")
    print(f"URLs cited by two or more lanes: {len(shared)}")
    for k, lanes in shared:
        print(f"  {k}  <- {', '.join(lanes)}")
    print(f"\n[web] one lane in full: web digest {target} --lane <lane>")
    return 0


# ------------------------------------------------------------ save, prior

def nbrain_bin() -> str:
    path = os.environ.get("NBRAIN_BIN") or shutil.which("nbrain")
    if not path:
        raise Fatal("nbrain is not on PATH; install it or set NBRAIN_BIN")
    return path


def run_nbrain(argv: list[str], text: str | None = None) -> int:
    try:
        return subprocess.run([nbrain_bin(), *argv], input=text, text=True).returncode
    except OSError as exc:
        raise Fatal(f"cannot run nbrain: {exc}")


def run_save(a: argparse.Namespace) -> int:
    target = os.path.abspath(os.path.expanduser(a.target))
    if os.path.isdir(target):
        found = [os.path.join(target, n) for n in ("SYNTHESIS.md", "NOTE.md", "MAP.md")
                 if os.path.isfile(os.path.join(target, n))]
        if not found:
            raise Fatal(f"no SYNTHESIS.md, NOTE.md or MAP.md under {target}")
        target = found[0]
    try:
        with open(target, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        raise Fatal(f"cannot read {target}: {exc}")
    if not text.strip():
        raise Fatal(f"{target} is empty")
    title = a.title
    if not title:
        m = re.search(r"^# +(.+?)\s*$", text, re.M)
        if not m:
            raise Fatal(f"{target} has no `# ` title line; pass --title")
        title = m.group(1)
    why = a.why
    if not why:
        kind = {"NOTE.md": "Dig", "SYNTHESIS.md": "Wave", "MAP.md": "Trail"}.get(os.path.basename(target))
        if not kind:
            raise Fatal(f"{os.path.basename(target)} is not NOTE.md, SYNTHESIS.md or MAP.md; pass --why")
        m = re.search(r"as of (\d{4}-\d{2}-\d{2})", text)
        date = m.group(1) if m else datetime.fromtimestamp(os.path.getmtime(target)).strftime("%Y-%m-%d")
        why = f"research note ({kind}) {os.path.basename(os.path.dirname(target))}, as of {date}"
    return run_nbrain(["save", "-", "--title", title, "--why", why, "--as", "research"], text)


def run_prior(a: argparse.Namespace) -> int:
    return run_nbrain(["search", a.question, "--source", "research", "--limit", str(a.limit)])


# ------------------------------------------------------------------- gc

def store_stats() -> tuple[int, int]:
    n = size = 0
    try:
        for name in os.listdir(STORE_PATH):
            p = os.path.join(STORE_PATH, name)
            try:
                size += os.path.getsize(p)
                n += 1
            except OSError:
                pass
    except OSError:
        pass
    return n, size


def run_gc(a: argparse.Namespace) -> int:
    cutoff = time.time() - a.days * 86400
    removed = freed = 0
    try:
        names = os.listdir(STORE_PATH)
    except OSError:
        names = []
    for name in names:
        p = os.path.join(STORE_PATH, name)
        try:
            st = os.stat(p)
            if st.st_mtime < cutoff:
                os.remove(p)
                removed += 1
                freed += st.st_size
        except OSError:
            pass
    pages, queries = LEDGER.gc(cutoff)
    n, size = store_stats()
    print(f"[web] gc: removed {removed} store files ({freed / 1e6:.1f} MB), {pages} pages rows, "
          f"{queries} queries rows older than {a.days} days; store now {n} files, {size / 1e6:.1f} MB")
    return 0


# ------------------------------------------------------------------ keys

def run_keys(a: argparse.Namespace) -> int:
    try:
        keys = load_keys()
        src = "environment" if os.environ.get("TINYFISH_API_KEYS") else KEYS_FILE
        print(f"tinyfish pool: {len(keys)} keys (from {src})")
    except Fatal as exc:
        keys = []
        print(f"tinyfish pool: NONE ({exc})")
    for name in ("exa", "brave", "serper", "parallel"):
        var = PROVIDER_KEYS[name]
        print(f"{name}: {'set' if env_key(var) else 'NOT SET (' + var + ')'}")
    print("keenable: keyless (1,000 searches an hour per IP)")
    print(f"search order: {' -> '.join(PROVIDERS)}")
    print(f"openrouter (check's support score): {'set' if env_key('OPENROUTER_API_KEY') else 'NOT SET (OPENROUTER_API_KEY)'}")
    if keys:
        LEDGER.report(keys)
    n, size = store_stats()
    print(f"page store {STORE_PATH}: {n} files, {size / 1e6:.1f} MB")
    print(f"ledger {LEDGER_PATH}: " + ", ".join(f"{t} {c}" for t, c in LEDGER.counts().items()))
    if not a.test:
        return 0
    print("\nlive probe (one search per key):")
    bad = 0
    exa = env_key("EXA_API_KEY")
    if exa:
        try:
            n = len(exa_call("/search", {"query": "web key probe", "type": "lite", "numResults": 1},
                             exa, timeout=30).get("results") or [])
            print(f"  exa  ok ({n} results)")
        except (OSError, ValueError, http.client.HTTPException) as e:
            bad += 1
            print(f"  exa  {e}")
    for k in keys:
        LEDGER.acquire("search", [k], 1, a.max_wait)
        url = SEARCH_URL + "?" + urllib.parse.urlencode({"query": "web key probe"})
        try:
            n = len(_json_call(url, {"X-API-Key": k}, timeout=30).get("results") or [])
            print(f"  tinyfish {key_id(k)} …{k[-6:]}  ok ({n} results)")
        except HTTPFailure as e:
            bad += 1
            print(f"  tinyfish {key_id(k)} …{k[-6:]}  HTTP {e.code} retry_after={e.retry_after}")
        except (OSError, ValueError, http.client.HTTPException) as e:
            bad += 1
            print(f"  tinyfish {key_id(k)} …{k[-6:]}  {e}")
    return 1 if bad else 0


# ------------------------------------------------------------------- mcp

MCP_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
_STRINGS = {"type": "array", "items": {"type": "string"}}
MCP_TOOLS = {t["name"]: t for t in [
    {"name": "search", "title": "Web search",
     "description": f"Search the web ({' -> '.join(PROVIDERS)}, first to answer). Returns numbered "
                    "results: title · host · date, URL, a clipped highlight. Read a page before "
                    "relying on it.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["query"],
                     "properties": {
                         "query": {"type": "string"},
                         "type": {"type": "string", "enum": list(TYPES)},
                         "site": {**_STRINGS, "description": "only these domains"},
                         "exclude": {**_STRINGS, "description": "never these domains"},
                         "after": {"type": "string", "description": "published on or after YYYY-MM-DD"},
                         "before": {"type": "string", "description": "published on or before YYYY-MM-DD"},
                         "recency": {"type": "string", "enum": list(RECENCY_DAYS)},
                         "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10},
                         "deep": {"type": "boolean", "description": "slower, more thorough Exa search"},
                         "provider": {"type": "string", "enum": list(PROVIDERS),
                                      "description": "use only this provider"}}},
     "annotations": {"title": "Web search", "readOnlyHint": True, "openWorldHint": True}},
    {"name": "read", "title": "Read web pages",
     "description": "Read web pages as text: a stored copy under a day old, else PDFs through PyMuPDF4LLM "
                    "and other pages through firecrawl-local on this Mac, TinyFish, Exa, then the Wayback "
                    "Machine. Each page header names its store path "
                    "and route. grep returns only the passages around matches.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["urls"],
                     "properties": {
                         "urls": {**_STRINGS, "minItems": 1},
                         "grep": {**_STRINGS, "description": "case-insensitive regexes"},
                         "context": {"type": "integer", "minimum": 0,
                                     "description": f"chars around each grep match (default {DEFAULT_GREP_CONTEXT})"},
                         "max_chars": {"type": "integer", "minimum": 0,
                                       "description": f"preview cap per page (default {DEFAULT_MAX_CHARS}; 0 = all)"},
                         "fresh": {"type": "boolean", "description": "skip the stored copy and read live"},
                         "no_archive": {"type": "boolean", "description": "never fall back to the Wayback Machine"},
                         "format": {"type": "string", "enum": ["markdown", "html", "json"]},
                         "include_selector": {**_STRINGS, "description": "CSS selectors to keep"},
                         "exclude_selector": {**_STRINGS, "description": "CSS selectors to drop"}}},
     "annotations": {"title": "Read web pages", "readOnlyHint": True, "openWorldHint": True}},
]}


def _strs(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return v
    raise ValueError(f"expected a string or a list of strings, got {v!r}")


def mcp_argv(name: str, args: dict) -> list[str]:
    """The CLI argv for an MCP tool call; positionals follow `--` so a value
    starting with '-' is never read as a flag."""
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    known = MCP_TOOLS[name]["inputSchema"]["properties"]
    unknown = set(args) - set(known)
    if unknown:
        raise ValueError(f"unknown argument(s): {', '.join(sorted(unknown))}")
    opts: list[str] = []
    if name == "search":
        if not isinstance(args.get("query"), str) or not args["query"].strip():
            raise ValueError("query is required")
        for k in ("type", "after", "before", "recency", "provider"):
            if args.get(k):
                opts += [f"--{k}", str(args[k])]
        for k in ("site", "exclude"):
            if args.get(k):
                opts += [f"--{k}", ",".join(_strs(args[k]))]
        if args.get("limit") is not None:
            opts += ["--limit", str(int(args["limit"]))]
        if args.get("deep"):
            opts.append("--deep")
        return ["search", *opts, "--", args["query"]]
    urls = _strs(args.get("urls"))
    if not urls:
        raise ValueError("urls is required")
    # Bots call this tool without approval; the CLI's local-file branch is for the shell.
    for u in urls:
        if not re.match(r"^https?://", u, re.I):
            raise ValueError(f"{u!r} is not an http(s) URL; this tool reads http and https URLs only")
    for g in _strs(args.get("grep")):
        opts += ["--grep", g]
    for k in ("context", "max_chars"):
        if args.get(k) is not None:
            opts += [f"--{k.replace('_', '-')}", str(int(args[k]))]
    if args.get("format"):
        opts += ["--format", str(args["format"])]
    for k in ("include_selector", "exclude_selector"):
        for s in _strs(args.get(k)):
            opts += [f"--{k.replace('_', '-')}", s]
    if args.get("fresh"):
        opts.append("--fresh")
    if args.get("no_archive"):
        opts.append("--no-archive")
    return ["read", *opts, "--", *urls]


def mcp_call(parser: argparse.ArgumentParser, name: str, args) -> dict:
    out, err = io.StringIO(), io.StringIO()
    try:
        argv = mcp_argv(name, args if args is not None else {})
    except (ValueError, TypeError) as exc:
        return {"content": [{"type": "text", "text": f"bad arguments: {exc}"}], "isError": True}
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            a = parser.parse_args(argv)
            a.lane_explicit = True
            rc = run(a)
        except SystemExit as exc:   # argparse rejected the arguments; its last line says why
            rc = exc.code if isinstance(exc.code, int) else 2
            err = io.StringIO(err.getvalue().strip().splitlines()[-1] if err.getvalue().strip() else "")
        except Exception as exc:    # a tool failure is a result, never a dead server
            print(f"[web] internal error: {exc!r}", file=sys.stderr)
            rc = 1
    text = out.getvalue()
    if rc:
        text = (text + err.getvalue()).strip() or f"failed with exit {rc}"
    return {"content": [{"type": "text", "text": text}], "isError": bool(rc)}


def run_mcp(a: argparse.Namespace) -> int:
    """Line-delimited JSON-RPC 2.0 over stdio: initialize, ping, tools/list, tools/call."""
    parser = build_parser()
    stdout = sys.stdout

    def send(msg: dict) -> None:
        stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
        stdout.flush()

    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and "method" not in msg:
                continue   # a response to nothing we sent
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}})
            continue
        if "id" not in msg:
            continue   # notifications: initialized, cancelled
        mid, method, params = msg["id"], msg["method"], msg.get("params") or {}
        if method == "initialize":
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            result = {"protocolVersion": asked if asked in MCP_VERSIONS else MCP_VERSIONS[0],
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "web", "version": "1.0.0"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": list(MCP_TOOLS.values())}
        elif method == "tools/call":
            name = params.get("name") if isinstance(params, dict) else None
            if not isinstance(name, str) or name not in MCP_TOOLS:
                send({"jsonrpc": "2.0", "id": mid,
                      "error": {"code": -32602, "message": f"unknown tool: {name}"}})
                continue
            result = mcp_call(parser, name, params.get("arguments"))
        else:
            send({"jsonrpc": "2.0", "id": mid,
                  "error": {"code": -32601, "message": f"method not found: {method}"}})
            continue
        send({"jsonrpc": "2.0", "id": mid, "result": result})
    return 0


# ------------------------------------------------------------------- cli

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="web", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp: argparse.ArgumentParser, wait: bool = True) -> None:
        sp.add_argument("--lane", default=argparse.SUPPRESS,
                        help="lane the reads are logged under (env WEB_LANE)")
        if wait:
            sp.add_argument("--max-wait", type=float, default=DEFAULT_MAX_WAIT,
                            help="seconds to wait for TinyFish pool capacity before "
                                 "exiting 75 (default %(default)s)")

    s = sub.add_parser("search", help=f"search the web: {' -> '.join(PROVIDERS)}, first to answer")
    s.add_argument("query")
    s.add_argument("--type", choices=tuple(TYPES), help="result kind")
    s.add_argument("--site", help="only these domains, comma-separated")
    s.add_argument("--exclude", help="never these domains, comma-separated")
    s.add_argument("--after", help="published on or after YYYY-MM-DD")
    s.add_argument("--before", help="published on or before YYYY-MM-DD")
    s.add_argument("--recency", choices=tuple(RECENCY_DAYS), help="published within the last …")
    s.add_argument("--limit", type=int, default=10, help="results (1-100, default %(default)s)")
    s.add_argument("--deep", action="store_true", help="Exa deep search: slower, more thorough")
    s.add_argument("--provider", choices=PROVIDERS, help="use only this provider, no fallback")
    s.add_argument("--json", action="store_true", help="every field, full highlights")
    add_common(s)
    s.set_defaults(func=run_search)

    def add_read_opts(fp: argparse.ArgumentParser) -> None:
        fp.add_argument("--format", choices=("markdown", "html", "json"), default="markdown")
        fp.add_argument("--include-selector", action="append",
                        help=f"CSS selector to keep (repeatable, max {MAX_SELECTORS})")
        fp.add_argument("--exclude-selector", action="append", help="CSS selector to drop (repeatable)")
        fp.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                        help="preview cap per page (default %(default)s; 0 = all); "
                             "the store keeps the full text")
        fp.add_argument("--grep", action="append", metavar="REGEX",
                        help="print windows around matches (case-insensitive) instead of the preview")
        fp.add_argument("--context", type=int, default=DEFAULT_GREP_CONTEXT,
                        help="chars each side of a --grep match (default %(default)s)")
        fp.add_argument("--json", action="store_true", help="the payload as JSON, with storePath")
        add_common(fp)

    f = sub.add_parser("read", help="read pages: store, else PDFs via PyMuPDF4LLM, firecrawl-local, TinyFish, Exa, Wayback")
    f.add_argument("urls", nargs="+")
    add_read_opts(f)
    f.add_argument("--fresh", action="store_true", help="skip the stored copy and read live")
    f.add_argument("--no-archive", action="store_true", help="never fall back to the Wayback Machine")
    f.set_defaults(func=run_read)

    cr = sub.add_parser("crawl", help="crawl a site with firecrawl-local; every page stored and logged")
    cr.add_argument("url")
    cr.add_argument("--limit", type=int, default=50, help="pages (default %(default)s)")
    cr.add_argument("--max-depth", type=int, help="link depth from the start URL")
    cr.add_argument("--include", action="append", metavar="REGEX", help="URL path must match (repeatable)")
    cr.add_argument("--exclude", action="append", metavar="REGEX", help="skip URL paths matching (repeatable)")
    cr.add_argument("--entire-domain", action="store_true",
                    help="follow links anywhere on the site, not only under the start path")
    cr.add_argument("--grep", action="append", metavar="REGEX",
                    help="print windows around matches in each page instead of the index")
    cr.add_argument("--context", type=int, default=DEFAULT_GREP_CONTEXT,
                    help="chars each side of a --grep match (default %(default)s)")
    add_common(cr, wait=False)
    cr.set_defaults(func=run_crawl)

    mp = sub.add_parser("map", help="list a site's URLs from its sitemaps and start page (firecrawl-local)")
    mp.add_argument("url")
    mp.add_argument("--search", help="only URLs containing this text")
    mp.add_argument("--limit", type=int, default=500, help="URLs (default %(default)s)")
    add_common(mp, wait=False)
    mp.set_defaults(func=run_map)

    channel_help = {
        "x": "X posts: read, thread, replies, timeline; search (public route, else the paid X API via xurl)",
        "reddit": "Reddit: read a thread or comment (archive; live with --backend ego-browser), search via Ego Lite",
        "hn": "Hacker News: search stories, read a thread with its comments",
        "youtube": "YouTube: search videos, read a video's details and timestamped transcript",
        "linkedin": "a public LinkedIn post and its comments",
        "appstore": "App Store: search apps, read a listing and its reviews"}
    for channel, text in channel_help.items():
        ch = sub.add_parser(channel, help=f"{text} (rsrc)",
                            description=f"{text}, through rsrc. `web {channel} <action> --help` "
                                        f"prints rsrc's flags; web adds --lane, --max-chars, --grep, --context.")
        ch.add_argument("--lane", default=argparse.SUPPRESS, help="lane the reads are logged under (env WEB_LANE)")
        ch.add_argument("args", nargs=argparse.REMAINDER)
        ch.set_defaults(func=run_rsrc)

    g = sub.add_parser("github", help="read a repository file, or list the tree")
    g.add_argument("repo", help="<owner>/<repo>, a github.com blob/tree URL, or a raw URL")
    g.add_argument("path", nargs="?", help="file path inside the repository")
    g.add_argument("--ref", default=None, help="branch, tag or SHA (default: the default branch)")
    g.add_argument("--tree", action="store_true", help="list the repository's files")
    g.add_argument("--filter", help="case-insensitive substring filter for --tree")
    g.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                   help="preview cap (default %(default)s; 0 = all)")
    g.add_argument("--grep", action="append", metavar="REGEX",
                   help="print windows around matches instead of the preview")
    g.add_argument("--context", type=int, default=DEFAULT_GREP_CONTEXT,
                   help="chars each side of a --grep match (default %(default)s)")
    g.add_argument("--json", action="store_true")
    add_common(g, wait=False)
    g.set_defaults(func=run_github, format="markdown", include_selector=None, exclude_selector=None)

    c = sub.add_parser("check", help="flags against the ledger and a support score per claim: a run "
                                    "dir's SYNTHESIS or NOTE, a lane dossier, or any .md's URLs")
    c.add_argument("target", help="run dir, dossier .json, or .md")
    add_common(c, wait=False)
    c.set_defaults(func=run_check)

    d = sub.add_parser("digest", help="lane table for a run dir, or one lane in full")
    d.add_argument("target", help="run dir, or one dossier file")
    d.add_argument("--claims", help="A-B claim window (1-indexed, inclusive)")
    d.add_argument("--json", action="store_true")
    add_common(d, wait=False)
    d.set_defaults(func=run_digest)

    sv = sub.add_parser("save", help="save a Dig note, Wave synthesis or Trail map to nbrain")
    sv.add_argument("target", help="NOTE.md, SYNTHESIS.md, MAP.md, or a run dir")
    sv.add_argument("--title", help="default: the first `# ` line")
    sv.add_argument("--why", help="default: research note (Dig|Wave|Trail) <run-slug>, as of <date>")
    sv.set_defaults(func=run_save)

    pr = sub.add_parser("prior", help="earlier research on a question, from nbrain")
    pr.add_argument("question")
    pr.add_argument("--limit", type=int, default=8)
    pr.set_defaults(func=run_prior)

    lg = sub.add_parser("log", help="URLs read and queries run, per lane")
    lg.add_argument("--since", help="YYYY-MM-DD lower bound")
    lg.add_argument("--json", action="store_true")
    add_common(lg, wait=False)
    lg.set_defaults(func=run_log)

    k = sub.add_parser("keys", help="configured keys, TinyFish pool usage, store and ledger size")
    k.add_argument("--test", action="store_true", help="spend one search per key to verify it")
    add_common(k)
    k.set_defaults(func=run_keys)

    gc = sub.add_parser("gc", help="delete stored pages and ledger rows older than N days")
    gc.add_argument("--days", type=int, default=30)
    gc.set_defaults(func=run_gc)

    m = sub.add_parser("mcp", help="stdio MCP server with tools search and read")
    m.set_defaults(func=run_mcp)
    return p


def run(a: argparse.Namespace) -> int:
    """Run a parsed command; errors become an exit code and a stderr line."""
    try:
        a.grep_re = compile_grep(getattr(a, "grep", None))
        return a.func(a) or 0
    except RateLimited as exc:
        print(f"\n[web] RETRYABLE (rate limit): {exc}; capacity frees within {WINDOW:.0f} s, "
              f"re-run this exact command.", file=sys.stderr, flush=True)
        return EX_RETRYABLE
    except Retryable as exc:
        print(f"\n[web] RETRYABLE (outage/transport): {exc}. Re-run in a few minutes or record "
              f"the gap in toolHealth.", file=sys.stderr, flush=True)
        return EX_RETRYABLE
    except Fatal as exc:
        print(f"\n[web] FATAL: {exc}", file=sys.stderr, flush=True)
        return 1


def main() -> int:
    global LANE
    a = build_parser().parse_args()
    # WEB_LANE names where reads are logged; only an explicit --lane picks the lane check and digest judge.
    a.lane_explicit = getattr(a, "lane", None) is not None or (
        bool(os.environ.get("WEB_LANE")) and a.cmd not in ("check", "digest"))
    LANE = getattr(a, "lane", None) or os.environ.get("WEB_LANE") or (
        "mcp" if a.cmd == "mcp" else "unknown")
    try:
        return run(a)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # Output was piped into head/less and the reader closed early.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    sys.exit(main())
