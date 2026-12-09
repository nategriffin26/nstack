"""Tests for web.py. Each runs the real CLI against a temp WEB_HOME and HOME
(so no real keys or ledger are touched); providers are a local server
replaying responses recorded on 2026-10-23, keys removed.

    python3 -m unittest tools/web_test.py
"""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Callable

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web.py")

EXA_401 = {"requestId": "242510eb227189c64a263a9814ef02f9",
           "error": "Invalid API key. Provide a valid key using 'Authorization: Bearer <key>' or "
                    "'x-api-key: <key>'. Create a key at https://dashboard.exa.ai/api-keys",
           "tag": "INVALID_API_KEY"}
TINYFISH_SEARCH = {
    "query": "exa search api pricing", "total_results": 9, "page": 0,
    "results": [
        {"position": 1, "site_name": "exa.ai", "title": "Exa API Pricing | Pay-as-You-Go Plans for AI Search",
         "url": "https://exa.ai/pricing",
         "snippet": "Free tier and enterprise pricing available . Includes: Free $10 credits per month"},
        {"position": 2, "site_name": "exa.ai", "title": "Pricing", "url": "https://exa.ai/docs/admin/pricing",
         "snippet": "Search. From $4 / 1k requests Real-time search with token-efficient page contents."}]}
TINYFISH_FETCH_404 = {"results": [], "request_id": "531be6da-1c28-497c-8aed-2b34401b8986",
                      "errors": [{"url": "https://example.com/definitely-404-xyz-web-test",
                                  "error": "page_not_found", "status": 404}]}
EXA_CONTENTS = {
    "requestId": "e0a76e85c90e2fe0af5a230d9172c5ee", "searchTime": 412.0,
    "costDollars": {"total": 0.001, "contents": {"text": 0.001}},
    "results": [{"id": "https://example.com/definitely-404-xyz-web-test",
                 "url": "https://example.com/definitely-404-xyz-web-test",
                 "title": "Recovered page", "text": "# Recovered page\n\nThe body Exa could read."}],
    "statuses": [{"id": "https://example.com/definitely-404-xyz-web-test", "status": "success",
                  "source": "cached"}]}


# Keenable's keyless /v1/search/public, recorded 2026-12-09 (snippets shortened, first date added).
KEENABLE_SEARCH = {"query": "exa search api pricing", "mode": "pro", "results": [
    {"title": "Exa API Pricing | Pay-as-You-Go Plans for AI Search", "url": "https://exa.ai/pricing",
     "description": "", "snippet": "### Pay as you go\nUse the Search API with no commitment",
     "published_at": "2026-11-20T00:00:00Z"},
    {"title": "Pricing", "url": "https://exa.ai/docs/admin/pricing", "description": "",
     "snippet": "| `/search` (`lite`) | $4 / 1k requests |", "published_at": None}]}


class Fake(http.server.ThreadingHTTPServer):
    """Answers each path prefix and records requests. A route is a fixed (status, body), or a
    function of the request handler returning (status, body) or (status, body, headers)."""

    def __init__(self, routes: dict[str, tuple | Callable]):
        super().__init__(("127.0.0.1", 0), Handler)
        self.routes = routes
        self.requests: list[str] = []
        self.keys: list[str | None] = []   # the X-API-Key of each request, parallel to `requests`
        self.headers: list[dict] = []        # every request's headers, parallel to `requests`
        self.bodies: list[bytes] = []        # every request's body, parallel to `requests`

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class Handler(http.server.BaseHTTPRequestHandler):
    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        self.server.bodies.append(self.rfile.read(length) if length else b"")
        self.server.requests.append(self.path)
        self.server.keys.append(self.headers.get("X-API-Key"))
        self.server.headers.append(dict(self.headers))
        route = next((v for k, v in self.server.routes.items() if self.path.startswith(k)),
                     (404, {"error": "no route"}))
        status, body, *extra = route(self) if callable(route) else route
        raw = isinstance(body, bytes)   # a file such as a PDF, sent as is
        data = body if raw else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/pdf" if raw else "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (extra[0] if extra else {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _answer

    def log_message(self, *args) -> None:
        pass


class WebCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.web_home = os.path.join(self.home, "web")
        self.fake: Fake | None = None

    def tearDown(self) -> None:
        if self.fake:
            self.fake.shutdown()
            self.fake.server_close()
        self.tmp.cleanup()

    def serve(self, routes: dict[str, tuple[int, dict]]) -> Fake:
        self.fake = Fake(routes)
        threading.Thread(target=self.fake.serve_forever, daemon=True).start()
        return self.fake

    def _env(self, env_extra: dict | None = None) -> dict:
        # WEB_FIRECRAWL_BIN empty keeps the installed firecrawl-local (and the network) out of tests.
        env = {"PATH": os.environ.get("PATH", ""), "HOME": self.home, "WEB_HOME": self.web_home,
               "EXA_API_KEY": "test-exa", "TINYFISH_API_KEYS": "test-a,test-b", "WEB_FIRECRAWL_BIN": "",
               **(env_extra or {})}
        if self.fake:
            env.update(WEB_EXA_URL=f"{self.fake.url}/exa",
                       WEB_KEENABLE_URL=f"{self.fake.url}/keenable",
                       WEB_TINYFISH_SEARCH_URL=f"{self.fake.url}/tf-search",
                       WEB_TINYFISH_FETCH_URL=f"{self.fake.url}/tf-fetch")
        return env

    def web(self, *args: str, cwd: str | None = None, env_extra: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, WEB, *args], env=self._env(env_extra), cwd=cwd or self.home,
                              capture_output=True, text=True, timeout=120)

    def mcp(self, *messages: dict, env_extra: dict | None = None) -> list[dict]:
        """`mcp_lines` for JSON-RPC messages, one per line."""
        return self.mcp_lines(*(json.dumps(m) + "\n" for m in messages), env_extra=env_extra)

    def mcp_lines(self, *lines: str, env_extra: dict | None = None) -> list[dict]:
        """Run `web.py mcp`, send the raw lines, close stdin, and return the parsed response
        lines in order."""
        p = subprocess.run([sys.executable, WEB, "mcp"], env=self._env(env_extra), cwd=self.home,
                           input="".join(lines), capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return [json.loads(line) for line in p.stdout.splitlines() if line.strip()]

    def mcp_read(self, urls: list[str]) -> dict:
        """The `result` of one MCP `read` call."""
        (response,) = self.mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "read", "arguments": {"urls": urls}}})
        return response["result"]

    def db(self) -> sqlite3.Connection:
        self.web("log")   # creates the ledger schema
        return sqlite3.connect(os.path.join(self.web_home, "ledger.db"), isolation_level=None)


class SearchFallback(WebCase):
    def test_exa_failure_falls_back_to_keenable_without_a_key(self):
        """Bug: an Exa failure (bad key) ends the search instead of falling back to Keenable's
        keyless endpoint, or the call omits the app title it requires (400) or sends a key."""
        self.serve({"/exa/search": (401, EXA_401), "/keenable/v1/search/public": (200, KEENABLE_SEARCH)})
        p = self.web("search", "exa search api pricing", "--site", "exa.ai", "--after", "2026-11-01",
                     "--json", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["provider"], "keenable")
        self.assertTrue(out["failed"][0].startswith("exa failed: HTTP 401"), out["failed"])
        self.assertEqual([(r["url"], r.get("date")) for r in out["results"]],
                         [("https://exa.ai/pricing", "2026-11-20"), ("https://exa.ai/docs/admin/pricing", None)])
        i = self.fake.requests.index("/keenable/v1/search/public")
        self.assertIsNone(self.fake.keys[i])
        self.assertTrue(self.fake.headers[i].get("X-Keenable-Title"))
        body = json.loads(self.fake.bodies[i])
        self.assertEqual((body["query"], body["site"], body["published_after"]),
                         ("exa search api pricing", "exa.ai", "2026-11-01"))
        row = self.db().execute("SELECT lane, provider, n FROM queries").fetchone()
        self.assertEqual(row, ("t", "keenable", 2))

    def test_rate_limited_keenable_falls_through_to_tinyfish(self):
        """Bug: Keenable's keyless hourly cap (429) ends the search instead of moving on, or the
        failure hides when the cap resets."""
        self.serve({"/exa/search": (401, EXA_401),
                    "/keenable/v1/search/public": (429, {"error": "Rate limit exceeded"},
                                                   {"Retry-After": "1800", "X-RateLimit-Remaining": "0"}),
                    "/tf-search": (200, TINYFISH_SEARCH)})
        p = self.web("search", "exa search api pricing", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["provider"], "tinyfish")
        self.assertIn("keenable failed: HTTP 429", out["failed"][1])
        self.assertIn("retry after 1800 s", out["failed"][1])

    def test_filter_keenable_cannot_honour_skips_it(self):
        """Bug: two --site domains sent to Keenable, which takes one site, silently search the
        wrong set of sites."""
        self.serve({"/exa/search": (401, EXA_401), "/keenable/v1/search/public": (200, KEENABLE_SEARCH),
                    "/tf-search": (200, TINYFISH_SEARCH)})
        p = self.web("search", "exa search api pricing", "--site", "exa.ai,docs.exa.ai", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["provider"], "tinyfish")
        self.assertNotIn("/keenable/v1/search/public", self.fake.requests)

    def test_text_output_names_the_fallback(self):
        """Bug: a fallback answer reads as if Exa had answered."""
        self.serve({"/exa/search": (401, EXA_401), "/keenable/v1/search/public": (200, KEENABLE_SEARCH)})
        p = self.web("search", "exa search api pricing")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("via keenable (exa failed: HTTP 401", p.stdout.splitlines()[0])

    def test_every_provider_down_is_retryable_not_empty(self):
        """Bug: all providers failing prints 'No results' and exits 0."""
        self.serve({"/exa/search": (503, {"error": "unavailable"}),
                    "/keenable/v1/search/public": (503, {"error": "unavailable"}),
                    "/tf-search": (503, {"error": "unavailable"})})
        p = self.web("search", "anything")
        self.assertEqual(p.returncode, 75, p.stdout + p.stderr)
        self.assertNotIn("results for", p.stdout)
        for name in ("exa", "keenable", "tinyfish"):
            self.assertIn(f"{name} failed", p.stderr)


class ReadFallback(WebCase):
    URL = "https://example.com/definitely-404-xyz-web-test"

    def test_tinyfish_failure_reads_via_exa_then_store(self):
        """Bug: a page TinyFish cannot read is reported failed instead of read
        through Exa; and a stored page is fetched again instead of served."""
        fake = self.serve({"/tf-fetch": (200, TINYFISH_FETCH_404), "/exa/contents": (200, EXA_CONTENTS)})
        p = self.web("read", self.URL, "--no-archive", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("| via exa =====", p.stdout)
        self.assertIn("The body Exa could read.", p.stdout)
        rows = self.db().execute("SELECT url, status, path FROM pages WHERE lane='t' ORDER BY rowid").fetchall()
        ok = [r for r in rows if r[1] == "ok"]
        self.assertEqual([r[0] for r in ok], [self.URL])
        with open(ok[0][2], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "# Recovered page\n\nThe body Exa could read.")

        seen = len(fake.requests)
        again = self.web("read", self.URL, "--lane", "t2")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("| via store ", again.stdout)
        self.assertEqual(len(fake.requests), seen)
        lanes = self.db().execute("SELECT lane FROM pages WHERE status='ok' ORDER BY rowid").fetchall()
        self.assertEqual(lanes, [("t",), ("t2",)])

    def test_stored_copy_older_than_a_day_is_read_again(self):
        """Bug: a 2-day-old stored copy (stale price, thin read) is served forever."""
        fake = self.serve({"/tf-fetch": (200, TINYFISH_FETCH_404), "/exa/contents": (200, EXA_CONTENTS)})
        self.assertEqual(self.web("read", self.URL, "--no-archive").returncode, 0)
        path = self.db().execute("SELECT path FROM pages WHERE status='ok'").fetchone()[0]
        old = time.time() - 2 * 86400
        os.utime(path, (old, old))
        seen = len(fake.requests)
        p = self.web("read", self.URL, "--no-archive", "--lane", "t2")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("| via exa =====", p.stdout)
        self.assertGreater(len(fake.requests), seen)
        self.assertGreater(os.path.getmtime(path), time.time() - 3600)

    def test_empty_null_or_missing_tinyfish_results_fall_back_to_exa(self):
        """Bug: TinyFish's empty, null or omitted results count as ok reads,
        get logged ok with 0-4 chars, and never reach Exa."""
        urls = [f"https://e.example/{n}" for n in ("empty", "null", "missing")]
        tinyfish = {"results": [{"url": urls[0], "text": ""}, {"url": urls[1], "text": None}], "errors": []}
        exa = {"results": [{"id": u, "url": u, "title": "T", "text": f"full text of {u}"} for u in urls],
               "statuses": [{"id": u, "status": "success"} for u in urls]}
        self.serve({"/tf-fetch": (200, tinyfish), "/exa/contents": (200, exa)})
        p = self.web("read", *urls, "--no-archive", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.count("| via exa ====="), 3, p.stdout)
        for u in urls:
            self.assertIn(f"full text of {u}", p.stdout)
        ok = self.db().execute("SELECT url, chars FROM pages WHERE status='ok' ORDER BY url").fetchall()
        self.assertEqual(ok, [(u, len(f"full text of {u}")) for u in sorted(urls)])

    def test_selector_read_is_not_served_to_a_plain_read(self):
        """Bug: a --include-selector read overwrites the stored page, and plain
        reads then get only that fragment from the store for a day."""
        fragment = {"results": [{"url": self.URL, "title": "T", "text": "FOOTER ONLY"}], "errors": []}
        fake = self.serve({"/tf-fetch": (200, fragment)})
        self.assertEqual(self.web("read", self.URL, "--include-selector", "footer").returncode, 0)
        seen = len(fake.requests)
        p = self.web("read", self.URL)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("| via store ", p.stdout)
        self.assertGreater(len(fake.requests), seen)

    def test_javascript_stub_from_tinyfish_is_replaced_by_exa_text(self):
        """Bug: TinyFish returns a ~150-char JavaScript stub, it is logged as an ok
        read, and Exa (which has the real page) is never asked."""
        stub = "You need to enable JavaScript to run this app. " * 3
        a, b = "https://spa.example/a", "https://spa.example/b"
        tinyfish = {"results": [{"url": a, "text": stub}, {"url": b, "text": stub}], "errors": []}
        exa = {"results": [{"id": a, "url": a, "title": "A", "text": "the real page " * 40}],
               "statuses": [{"id": a, "status": "success"}]}
        self.serve({"/tf-fetch": (200, tinyfish), "/exa/contents": (200, exa)})
        p = self.web("read", a, b, "--no-archive", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        headers = [line for line in p.stdout.splitlines() if line.startswith("=====")]
        self.assertTrue(headers[0].startswith(f"===== {a} ") and headers[0].endswith("| via exa ====="), headers)
        self.assertTrue(headers[1].startswith(f"===== {b} ") and headers[1].endswith("| via tinyfish ====="), headers)
        ok = self.db().execute("SELECT url, chars FROM pages WHERE status='ok' ORDER BY url").fetchall()
        self.assertEqual(ok, [(a, len("the real page " * 40)), (b, len(stub))])

    def test_tinyfish_auth_failure_still_reads_via_exa(self):
        """Bug: a TinyFish 401 aborts the read before Exa is tried."""
        self.serve({"/tf-fetch": (401, {"error": "Invalid API key"}), "/exa/contents": (200, EXA_CONTENTS)})
        p = self.web("read", self.URL, "--no-archive")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("| via exa =====", p.stdout)
        self.assertIn("HTTP 401", p.stdout)

    def test_store_path_is_read_from_disk_not_fetched(self):
        """Bug: workers pass the store path from a truncated read back to `web read`,
        which sends it to TinyFish as a URL and fails with HTTP 400."""
        fake = self.serve({})
        path = os.path.join(self.home, "page.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("intro\n" + "filler " * 50 + "\nThe price is $12 per 1,000 requests.\n")
        p = self.web("read", path, "--grep", "price is", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("The price is $12 per 1,000 requests.", p.stdout)
        self.assertEqual(fake.requests, [])
        self.assertEqual(self.db().execute("SELECT count(*) FROM pages").fetchone(), (0,))


class Log(WebCase):
    def test_repeat_ok_reads_are_not_counted_as_retries(self):
        """Bug: reading a page twice (store hit, then --fresh) is reported as
        'ok after a failed attempt' though nothing failed."""
        db = self.db()
        rows = [("https://a.example/", "ok"), ("https://a.example/", "ok"),
                ("https://b.example/", "failed"), ("https://b.example/", "ok")]
        for i, (url, status) in enumerate(rows):
            db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (time.time() + i, "t", "/", url, None, None, 10, status, None, None, "fetch"))
        p = self.web("log", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("2 distinct URLs read (2 ok, 0 failed, 1 ok after a failed attempt)", p.stdout)


def dossier(urls: list[str]) -> dict:
    claims = [{"claim": f"Claim number {i} about the subject, stated plainly for the test.",
               "kind": "fact", "confidence": "medium", "support": "x" * 400,
               "sources": [{"url": u, "readDepth": "page", "sourceType": "primary", "datum": "short"}]}
              for i, u in enumerate(urls, 1)]
    return {"slice": "CounterThesis", "status": "complete", "stoppedBecause": "done", "claims": claims}


class LaneScoping(WebCase):
    OLD = "https://old-run.example/page"
    NEW = "https://new-run.example/page"

    def make_run(self, files: dict[str, str]) -> str:
        run = os.path.join(self.home, "proj", "local", "research", "new-run-2026-10")
        os.makedirs(run)
        for name, text in files.items():
            with open(os.path.join(run, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        return run

    def add_page(self, db: sqlite3.Connection, lane: str, url: str, ts: float, chars: int = 5000) -> None:
        db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (ts, lane, "/", url, None, "t", chars, "ok", None, None, "fetch"))

    def unfetched(self, out: str) -> list[str]:
        return [line.split()[2] for line in out.splitlines() if line.startswith("FAIL UNFETCHED_CITATION")]

    def test_scoped_lane_ignores_older_bare_lane_rows(self):
        """Bug: an older run's reads under the bare lane name count for this run."""
        db = self.db()
        run = self.make_run({"CounterThesis.json": json.dumps(dossier([self.OLD, self.NEW]))})
        self.add_page(db, "CounterThesis", self.OLD, time.time() - 3 * 86400)
        self.add_page(db, "new-run-2026-10/CounterThesis", self.NEW, time.time() + 5)
        p = self.web("check", os.path.join(run, "CounterThesis.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.unfetched(p.stdout), [self.OLD])
        self.assertIn("lane new-run-2026-10/CounterThesis", p.stdout)

    def test_bare_lane_counts_only_rows_since_the_run_started(self):
        """Bug: a bare lane name reused across runs counts every run's reads."""
        db = self.db()
        run = self.make_run({"CounterThesis.json": json.dumps(dossier([self.OLD, self.NEW]))})
        self.add_page(db, "CounterThesis", self.OLD, time.time() - 3 * 86400)
        self.add_page(db, "CounterThesis", self.NEW, time.time() + 5)
        p = self.web("check", os.path.join(run, "CounterThesis.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.unfetched(p.stdout), [self.OLD])

    def test_synthesis_url_read_only_by_an_older_run_is_flagged(self):
        """Bug: check of a run dir accepts a URL read by an older run's same-named lane."""
        db = self.db()
        run = self.make_run({"CounterThesis.json": json.dumps(dossier([self.NEW])),
                             "SYNTHESIS.md": f"# Answer\n\nOld [1], new [2].\n\n{self.OLD}\n{self.NEW}\n"})
        self.add_page(db, "CounterThesis", self.OLD, time.time() - 3 * 86400)
        self.add_page(db, "CounterThesis", self.NEW, time.time() + 5)
        p = self.web("check", run)
        self.assertEqual(p.returncode, 0, p.stderr)
        flagged = [line for line in p.stdout.splitlines() if line.startswith(("FAIL", "WARN"))]
        self.assertEqual(len(flagged), 1, p.stdout)
        self.assertTrue(flagged[0].startswith(f"WARN OTHER_RUN_URL {self.OLD}"), flagged)

    def test_dossier_with_no_reads_fails_its_citations(self):
        """Bug: a lane with no reads at all skips citation checks and passes with 0 FAIL."""
        self.db()
        run = self.make_run({"CounterThesis.json": json.dumps(dossier([self.OLD, self.NEW]))})
        p = self.web("check", os.path.join(run, "CounterThesis.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.unfetched(p.stdout), [self.OLD, self.NEW])

    def test_note_sources_must_be_one_url_per_number(self):
        """Bug: a Dig note passes with a Sources entry that has no URL, one URL
        under two numbers, and text after a URL."""
        db = self.db()
        run = self.make_run({"NOTE.md": "# Q\nDig · as of 2026-10-23 · new-run-2026-10\n"
                                        "A [1] B [2] C [3] D [4].\n## Sources\n"
                                        f"[1] A · {self.NEW}\n"
                                        f"[2] Same page again · {self.NEW}\n"
                                        "[3] Passage in [1], no link\n"
                                        f"[4] D · {self.NEW}/d (see section 2)\n"})
        self.add_page(db, "new-run-2026-10/dig", self.NEW, time.time() + 5)
        self.add_page(db, "new-run-2026-10/dig", self.NEW + "/d", time.time() + 5)
        p = self.web("check", run)
        fails = sorted(line.split()[1] + " " + line.split()[2]
                       for line in p.stdout.splitlines() if line.startswith("FAIL"))
        self.assertEqual(fails, ["DUPLICATE_SOURCE [2]", "NO_SOURCE_URL [3]", "TEXT_AFTER_URL [4]"], p.stdout)

    def test_citation_query_must_match_the_read(self):
        """Bug: a read of ?id=A passes a citation of ?id=B (queries dropped);
        tracking parameters alone must still match."""
        db = self.db()
        run = self.make_run({"NOTE.md": "# Q\nDig · as of 2026-10-23 · new-run-2026-10\n"
                                        "A [1] B [2].\n## Sources\n"
                                        "[1] A · https://q.example/view?id=B\n"
                                        "[2] B · https://q.example/doc?utm_source=x&id=7\n"})
        self.add_page(db, "new-run-2026-10/dig", "https://q.example/view?id=A", time.time() + 5)
        self.add_page(db, "new-run-2026-10/dig", "https://q.example/doc?id=7&fbclid=z", time.time() + 5)
        p = self.web("check", run)
        fails = [line for line in p.stdout.splitlines() if line.startswith("FAIL")]
        self.assertEqual(len(fails), 1, p.stdout)
        self.assertTrue(fails[0].startswith("FAIL UNFETCHED_URL https://q.example/view?id=B"), fails)

    def test_dig_reads_under_the_bare_run_slug_count_for_the_run(self):
        """Bug: a Dig worker logging under `<slug>` instead of `<slug>/dig` gets
        every citation flagged OTHER_RUN_URL, noise that teaches readers to skip WARN."""
        db = self.db()
        run = self.make_run({"NOTE.md": "# Q\nDig · as of 2026-10-23 · new-run-2026-10\n"
                                        f"A [1].\n## Sources\n[1] A · {self.NEW}\n"})
        self.add_page(db, "new-run-2026-10", self.NEW, time.time() + 5)
        p = self.web("check", run)
        self.assertNotIn("OTHER_RUN_URL", p.stdout)
        self.assertIn("1 read by this run", p.stdout)

    def test_digest_of_a_run_ignores_the_shell_lane(self):
        """Bug: with WEB_LANE exported (as an orchestrator logging its own reads does),
        `web digest <run-dir>` filters to that lane and dies 'no dossier for lane'."""
        db = self.db()
        run = self.make_run({"CounterThesis.json": json.dumps(dossier([self.NEW]))})
        self.add_page(db, "new-run-2026-10/CounterThesis", self.NEW, time.time() + 5)
        p = self.web("digest", run, env_extra={"WEB_LANE": "new-run-2026-10/Orchestrator"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("CounterThesis", p.stdout)
        self.assertIn("1 dossiers", p.stdout)


class SupportScore(WebCase):
    NEW = LaneScoping.NEW
    make_run = LaneScoping.make_run
    PAGE = "Exa pricing. Lite is $4 per 1,000 requests. In a 2025 survey, 12 teams said they use it.\n" * 20

    def run_with_page(self) -> str:
        db = self.db()
        path = os.path.join(self.home, "page.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.PAGE)
        claim = {"claim": "Exa deep search costs $12 per 1,000 requests.", "kind": "fact",
                 "confidence": "medium", "support": "x" * 400,
                 "sources": [{"url": self.NEW, "readDepth": "page", "sourceType": "official",
                              "datum": "Exa deep is $12 per 1,000 requests, says the pricing page"}]}
        run = self.make_run({"CounterThesis.json": json.dumps(
            {"slice": "CounterThesis", "status": "complete", "stoppedBecause": "done", "claims": [claim] * 5})})
        db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (time.time() + 5, "new-run-2026-10/CounterThesis", "/", self.NEW, None, "t",
                    len(self.PAGE), "ok", None, path, "fetch"))
        return os.path.join(run, "CounterThesis.json")

    def check(self, status: int, body: dict) -> subprocess.CompletedProcess:
        fake = self.serve({"/decisions": (status, body)})
        return self.web("check", self.run_with_page(),
                        env_extra={"WEB_DECISIONS_URL": f"{fake.url}/decisions", "OPENROUTER_API_KEY": "test"})

    def test_claim_its_page_does_not_support_is_flagged(self):
        """Bug: a claim whose datum shares one number ('1,000') with the page passed the quote
        check, so an invented '$12 deep search' claim read as verified with 0 WARN."""
        p = self.check(200, {"answers": {"supported": {"type": "noul", "noul": 0.04}}})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("UNVERIFIED_QUOTE", p.stdout)   # the quote match alone lets it through
        self.assertIn("WARN LOW_SUPPORT 1: p=0.04", p.stdout)

    def test_judge_outage_leaves_check_usable(self):
        """Bug risk: OpenRouter down turns every check into an error or a wall of WARNs."""
        p = self.check(503, {"error": "unavailable"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("LOW_SUPPORT", p.stdout)
        self.assertIn("NOTE SUPPORT_UNCHECKED 5 of 5 claims not scored", p.stdout)
        self.assertIn("0 FAIL, 0 WARN", p.stdout)


class McpRead(WebCase):
    def setUp(self) -> None:
        super().setUp()
        self.serve({})   # any provider call lands here, never on the network
        self.secret = os.path.join(self.home, "secret.txt")
        with open(self.secret, "w") as f:
            f.write("LOCAL-FILE-CANARY\n")

    def test_local_file_is_not_readable(self):
        """Bug: a bot can read a local file through MCP read."""
        for target in (self.secret, "~/secret.txt", f"file://{self.secret}"):
            with self.subTest(target=target):
                result = self.mcp_read([target])
                self.assertTrue(result["isError"], result)
                self.assertNotIn("LOCAL-FILE-CANARY", json.dumps(result))

    def test_one_bad_entry_fails_the_call(self):
        """Bug: one bad entry is dropped and the rest are read, so a caller cannot tell."""
        result = self.mcp_read(["https://example.com/page", self.secret])
        self.assertTrue(result["isError"], result)
        self.assertEqual(self.fake.requests, [])


class McpServer(WebCase):
    @staticmethod
    def request(mid: int, method: str, params: dict | None = None) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params else {})}

    def test_initialize_answers_with_a_version_the_server_speaks(self):
        """Bug: the server answers a client's protocol version with one it does not speak."""
        old, unknown = self.mcp(
            self.request(1, "initialize", {"protocolVersion": "2024-11-05"}),
            self.request(2, "initialize", {"protocolVersion": "1999-01-01"}))
        self.assertEqual(old["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(unknown["result"]["protocolVersion"], "2025-06-18")

    def test_tools_list_names_exactly_the_runnable_tools(self):
        """Bug: a bot is offered a tool the server cannot run."""
        (reply,) = self.mcp(self.request(1, "tools/list"))
        self.assertEqual(sorted(t["name"] for t in reply["result"]["tools"]), ["read", "search"])

    def test_malformed_line_does_not_end_the_session(self):
        """Bug: one malformed line ends the session."""
        bad, ping = self.mcp_lines("this is not json\n", json.dumps(self.request(2, "ping")) + "\n")
        self.assertEqual(bad["error"]["code"], -32700)
        self.assertEqual(ping["id"], 2)
        self.assertIn("result", ping)

    def test_notification_gets_no_reply(self):
        """Bug: a notification gets a reply, which breaks the client's request matching."""
        replies = self.mcp({"jsonrpc": "2.0", "method": "notifications/initialized"},
                           self.request(1, "ping"))
        self.assertEqual([r["id"] for r in replies], [1])

    def test_unknown_tool_and_unknown_method_are_errors(self):
        """Bug: an unknown tool or method is reported as success."""
        tool, method = self.mcp(self.request(1, "tools/call", {"name": "delete", "arguments": {}}),
                                self.request(2, "resources/list"))
        self.assertEqual(tool["error"]["code"], -32602)
        self.assertEqual(method["error"]["code"], -32601)

    def test_bad_arguments_are_an_error_result_not_a_crash(self):
        """Bug: bad arguments crash the server instead of returning an error result."""
        bad, ping = self.mcp(self.request(1, "tools/call", {"name": "search", "arguments": {}}),
                             self.request(2, "ping"))
        self.assertTrue(bad["result"]["isError"])
        self.assertTrue(bad["result"]["content"][0]["text"].startswith("bad arguments:"), bad)
        self.assertEqual(ping["id"], 2)
        self.assertIn("result", ping)

    def test_search_reaches_the_provider(self):
        """Bug: a search through MCP returns nothing, or does not reach the provider."""
        self.serve({"/exa/search": (401, EXA_401), "/tf-search": (200, TINYFISH_SEARCH)})
        (reply,) = self.mcp(self.request(1, "tools/call", {
            "name": "search", "arguments": {"query": "exa search api pricing"}}))
        self.assertFalse(reply["result"]["isError"], reply)
        self.assertIn("https://exa.ai/pricing", reply["result"]["content"][0]["text"])


class RateGate(WebCase):
    URL = "https://example.com/rate-gate-page"
    PAGE = {"results": [{"url": URL, "title": "T", "text": "The page text behind the rate gate. " * 10}],
            "errors": []}   # over the 200-char thin-read threshold, so Exa is not asked too

    def test_a_429_key_is_parked_while_another_is_free(self):
        """Bug: a key that returned 429 is used again while another key is free."""
        limited: list[str] = []   # the first key to arrive is the one that gets limited
        lock = threading.Lock()

        def fetch(handler) -> tuple:
            key = handler.headers.get("X-API-Key")
            with lock:
                if not limited:
                    limited.append(key)
            if key == limited[0]:
                return 429, {"error": "rate limited"}, {"Retry-After": "30"}
            return 200, self.PAGE

        fake = self.serve({"/tf-fetch": fetch})
        p = self.web("read", self.URL, "--no-archive", "--lane", "t")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("The page text behind the rate gate.", p.stdout)
        self.assertEqual(sorted(fake.keys), ["test-a", "test-b"])
        self.assertEqual(fake.keys.count(limited[0]), 1)
        self.assertEqual(self.db().execute("SELECT surface, count(*) FROM blocks GROUP BY surface").fetchall(),
                         [("fetch", 1)])

    def test_every_key_limited_ends_retryable_without_waiting(self):
        """Bug: with every key rate limited the command hangs, or exits 0 with nothing read."""
        self.serve({"/tf-fetch": (429, {"error": "rate limited"}, {"Retry-After": "30"})})
        started = time.monotonic()
        p = self.web("read", self.URL, "--no-archive", "--lane", "t", "--max-wait", "0")
        elapsed = time.monotonic() - started
        self.assertEqual(p.returncode, 75, p.stdout + p.stderr)
        self.assertIn("RETRYABLE", p.stdout + p.stderr)
        self.assertIn(self.URL, p.stdout + p.stderr)
        self.assertLess(elapsed, 5)
        self.assertEqual(self.db().execute("SELECT count(*) FROM blocks WHERE surface='fetch'").fetchone(), (2,))

    def test_concurrent_lanes_never_push_a_key_past_its_limit(self):
        """Bug: concurrent lanes push one key past its per-minute limit."""
        self.serve({"/tf-search": (200, TINYFISH_SEARCH)})
        kid = {k: hashlib.sha1(k.encode()).hexdigest()[:12] for k in ("test-a", "test-b")}
        db = self.db()
        now = time.time()
        # 2 + 3 units are left of the 29 per key; six processes want one each.
        db.executemany("INSERT INTO calls VALUES ('search', ?, ?, ?)",
                       [(kid["test-a"], now, 27), (kid["test-b"], now, 26)])
        procs = [subprocess.Popen(
            [sys.executable, WEB, "search", f"concurrent query {n}", "--provider", "tinyfish",
             "--lane", "t", "--max-wait", "0"],
            env=self._env(), cwd=self.home, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for n in range(6)]
        codes = []
        for p in procs:
            p.communicate(timeout=120)
            codes.append(p.returncode)
        self.assertEqual(sorted(codes), [0, 0, 0, 0, 0, 75])
        load = dict(db.execute("SELECT kid, SUM(cost) FROM calls WHERE surface='search' GROUP BY kid"))
        self.assertEqual(load, {kid["test-a"]: 29, kid["test-b"]: 29})


FAKE_RSRC = """#!{python}
import json, os, sys
with open(os.environ["FAKE_RSRC_LOG"], "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
with open(os.environ["FAKE_RSRC_ENVS"]) as fh:
    envs = json.load(fh)
env = next(envs[k] for k in (" ".join(sys.argv[1:]), " ".join(sys.argv[1:3]), "*") if k in envs)
print(json.dumps(env))
sys.exit(1 if env["error"] else 0 if env["items"] else 66)
"""


def envelope(channel: str, action: str, inp: dict, items: list[dict], backend: str = "fxtwitter",
             error: dict | None = None) -> dict:
    """rsrc's JSON envelope, in the shape rsrc 0.1.0 printed on 2026-11-28."""
    return {"ok": error is None, "channel": channel, "action": action, "input": inp, "backend": backend,
            "items": items, "meta": {"attempts": [], "sources": {}, "rejected": [], "failed": [],
                                     "truncated": None, "notes": []}, "error": error}


def item(url: str, text: str | None, title: str | None = None) -> dict:
    return {"id": url.rsplit("/", 1)[-1], "url": url, "title": title, "author": "alice",
            "published_at": "2026-11-27T15:49:37Z", "text": text, "source": "fxtwitter",
            "engagement": {"likes": 3}, "raw": {}}


class Rsrc(WebCase):
    make_run = LaneScoping.make_run
    POST = "https://x.com/alice/status/100"
    NOTE = "# Q\nDig · as of 2026-11-28 · new-run-2026-10\n{body}\n## Sources\n{sources}\n"

    def fake_rsrc(self, envs: dict[str, dict]) -> dict:
        """A stand-in rsrc that prints the envelope for its arguments and logs each call."""
        script, envs_path = os.path.join(self.home, "rsrc"), os.path.join(self.home, "envs.json")
        self.rsrc_log = os.path.join(self.home, "rsrc.log")
        with open(script, "w") as fh:
            fh.write(FAKE_RSRC.format(python=sys.executable))
        os.chmod(script, 0o755)
        with open(envs_path, "w") as fh:
            json.dump(envs, fh)
        return {"WEB_RSRC_BIN": script, "FAKE_RSRC_ENVS": envs_path, "FAKE_RSRC_LOG": self.rsrc_log}

    def rsrc_calls(self) -> list[list[str]]:
        if not os.path.exists(self.rsrc_log):
            return []
        with open(self.rsrc_log) as fh:
            return [json.loads(line) for line in fh]

    def note_run(self, urls: list[str]) -> str:
        return self.make_run({"NOTE.md": self.NOTE.format(
            body=" ".join(f"Claim [{n}]." for n in range(1, len(urls) + 1)),
            sources="\n".join(f"[{n}] Source {n} · {u}" for n, u in enumerate(urls, 1)))})

    def test_x_thread_reads_count_toward_the_read_floor(self):
        """Bug: check skipped every x.com citation, so an X post nobody read passed, and an
        X post read through web never counted; a short post read whole was flagged thin."""
        reply = "https://x.com/alice/status/101"
        env = self.fake_rsrc({"x thread": envelope("x", "thread", {"post": self.POST},
                                                   [item(self.POST, "first post"), item(reply, "second")])})
        p = self.web("x", "thread", self.POST, "--lane", "new-run-2026-10/dig", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("second", p.stdout)
        unread = "https://x.com/bob/status/999"
        run = self.note_run([self.POST, "https://twitter.com/alice/status/101", unread])
        c = self.web("check", run, env_extra=env)
        fails = [line for line in c.stdout.splitlines() if line.startswith("FAIL")]
        self.assertEqual(len(fails), 1, c.stdout)
        self.assertTrue(fails[0].startswith(f"FAIL UNFETCHED_URL {unread}"), fails)
        self.assertNotIn("THIN_PAGE", c.stdout)
        self.assertIn("2 read by this run", c.stdout)

    def test_web_read_sends_x_posts_to_rsrc_and_falls_back_on_an_outage(self):
        """Bug: `web read` of an X post went to TinyFish, which returns X's page chrome
        with the counts run together; and an rsrc outage must not lose the read."""
        down = "https://x.com/alice/status/200"
        env = self.fake_rsrc({
            f"x read {self.POST}": envelope("x", "read", {"posts": [self.POST]}, [item(self.POST, "the post")]),
            f"x read {down}": envelope("x", "read", {"posts": [down]}, [],
                                       error={"code": "upstream_error", "message": "HTTP 503"})})
        fake = self.serve({"/tf-fetch": (200, {"results": [{"url": down, "title": "T", "text": "page " * 60}],
                                               "errors": []})})
        p = self.web("read", self.POST, down, "--no-archive", "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        headers = [line for line in p.stdout.splitlines() if line.startswith("=====")]
        self.assertTrue(headers[0].startswith(f"===== {self.POST} ") and "via rsrc x read" in headers[0], headers)
        self.assertTrue(headers[1].startswith(f"===== {down} ") and headers[1].endswith("via tinyfish ====="), headers)
        self.assertEqual([r for r in fake.requests if r.startswith("/tf-fetch")], ["/tf-fetch"])
        rows = self.db().execute("SELECT url, surface FROM pages WHERE status='ok' ORDER BY url").fetchall()
        self.assertEqual(rows, [(self.POST, "x"), (down, "fetch")])

    def test_rate_limit_stops_the_source_instead_of_asking_for_a_retry(self):
        """Bug: rsrc's rate_limited mapped to exit 75, which tells a worker to rerun the same
        command; rsrc's rule is to stop that source. Items read before it must still count."""
        got = "https://x.com/carol/status/300"
        env = self.fake_rsrc({"x replies": envelope(
            "x", "replies", {"post": self.POST}, [item(got, "a reply")],
            error={"code": "rate_limited", "message": "HTTP 429"})})
        p = self.web("x", "replies", self.POST, "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("never retry", p.stderr)
        ok = self.db().execute("SELECT url FROM pages WHERE status='ok'").fetchall()
        self.assertEqual(ok, [(got,)])

    def test_x_sessions_are_never_used_and_reddit_goes_through_ego(self):
        """Bug risk: rsrc picks a connected Chrome or X cookies on its own, acting as Nate's X
        account (his public brand); web must pin X to the public route, catch the abbreviated
        flags rsrc's argparse accepts (--back) and operands after `--`, and let Reddit use Ego
        Lite (his call, 2026-11-28) for search and live reads."""
        env = self.fake_rsrc({"*": envelope("x", "search", {"query": "q"}, [])})
        thread = "https://www.reddit.com/r/s/comments/abc123/title/"
        for allowed in (("x", "search", "q"), ("x", "timeline", "alice"), ("reddit", thread),
                        ("x", "search", "--", "--help"), ("reddit", "search", "q"),
                        ("reddit", thread, "--backend", "ego-browser")):
            self.assertEqual(self.web(*allowed, env_extra=env).returncode, 0, allowed)
        for refused in (("x", "timeline", "alice", "--backend", "x-chrome"), ("x", "connect"),
                        ("x", "search", "q", "--backend", "fxtwitter", "--back", "x-chrome"),
                        ("x", "search", "q", "--b=x-graphql")):
            p = self.web(*refused, env_extra=env)
            self.assertEqual(p.returncode, 1, refused)
            self.assertIn("acts as Nate's account", p.stderr)
        self.assertEqual(self.rsrc_calls(), [["x", "search", "--backend", "fxtwitter", "q"],
                                             ["x", "timeline", "--backend", "fxtwitter", "alice"],
                                             ["reddit", "read", "--backend", "arctic-shift", thread],
                                             ["x", "search", "--backend", "fxtwitter", "--", "--help"],
                                             ["reddit", "search", "q"],
                                             ["reddit", "read", thread, "--backend", "ego-browser"]])

    def test_x_search_outage_falls_back_to_the_x_api_as_a_search(self):
        """Bug: rsrc's public X search has answered HTTP 503 since 2026-11-19, so `web x search`
        found nothing; the X API fallback must log a search (leads, not reads) and stop on a rate limit."""
        env = self.fake_rsrc({"x search": envelope("x", "search", {"query": "q"}, [],
                                                   error={"code": "upstream_error", "message": "HTTP 503"})})
        xurl, body = os.path.join(self.home, "xurl"), os.path.join(self.home, "xurl.json")
        with open(xurl, "w") as fh:
            fh.write(f"#!{sys.executable}\nimport os, sys\nprint(open(os.environ['FAKE_XURL_BODY']).read())\n")
        os.chmod(xurl, 0o755)
        env |= {"WEB_XURL_BIN": xurl, "FAKE_XURL_BODY": body}
        with open(body, "w") as fh:
            json.dump({"data": [{"id": "42", "author_id": "7", "created_at": "2026-11-28T16:11:55.000Z",
                                 "text": "short", "note_tweet": {"text": "the full long post"},
                                 "public_metrics": {"like_count": 3}}], "meta": {"result_count": 1}}, fh)
        p = self.web("x", "search", "q", "--limit", "5", "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("https://x.com/i/status/42", p.stdout)
        self.assertIn("the full long post", p.stdout)
        self.assertIn("$0.005", p.stderr)
        db = self.db()
        (provider, n, params), = db.execute("SELECT provider, n, params FROM queries").fetchall()
        self.assertEqual((provider, n, json.loads(params)["backend"]), ("x", 1, "xurl"))
        self.assertEqual(db.execute("SELECT count(*) FROM pages").fetchone(), (0,))
        with open(body, "w") as fh:
            json.dump({"title": "Too Many Requests", "status": 429, "detail": "Too Many Requests"}, fh)
        p = self.web("x", "search", "q", env_extra=env)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("never retry", p.stderr)

    def test_a_later_answer_keeps_the_earlier_evidence(self):
        """Bug: a second `web x timeline alice` rewrote the stored page, so a post only the
        first answer held stayed logged as read but its text was gone from the store."""
        old, new = "https://x.com/alice/status/1", "https://x.com/alice/status/2"
        for url, text in ((old, "the older post"), (new, "the newer post")):
            env = self.fake_rsrc({"x timeline": envelope("x", "timeline", {"account": "alice"}, [item(url, text)])})
            self.assertEqual(self.web("x", "timeline", "alice", "--lane", "t", env_extra=env).returncode, 0)
        path = self.db().execute("SELECT path FROM pages WHERE url=?", (old,)).fetchone()[0]
        with open(path, encoding="utf-8") as fh:
            self.assertIn("the older post", fh.read())

    def test_search_results_are_leads_not_reads(self):
        """Bug risk: logging search listings as reads lets a title stand in for the thread."""
        story = "https://news.ycombinator.com/item?id=1"
        env = self.fake_rsrc({"hn search": envelope("hn", "search", {"query": "q"},
                                                    [item(story, None, "A story")], backend="algolia")})
        p = self.web("hn", "search", "q", "--lane", "new-run-2026-10/dig", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(story, p.stdout)
        db = self.db()
        self.assertEqual(db.execute("SELECT provider, n FROM queries").fetchall(), [("hn", 1)])
        self.assertEqual(db.execute("SELECT count(*) FROM pages").fetchone(), (0,))
        c = self.web("check", self.note_run([story]), env_extra=env)
        self.assertIn(f"FAIL UNFETCHED_URL {story}", c.stdout)

    def test_video_and_comment_citations_match_their_read(self):
        """Bug: a youtu.be link with a timestamp, a redd.it link, or a Reddit comment URL with the
        thread's slug failed against the read rsrc logged under the watch URL and the `_`
        permalink; and a link to a YouTube comment must not pass on the strength of the video read."""
        video = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        post, comment = "https://www.reddit.com/r/s/comments/abc123/", "https://www.reddit.com/r/s/comments/abc123/_/c1/"
        env = self.fake_rsrc({
            "youtube read": envelope("youtube", "read", {"video": "dQw4w9WgXcQ", "words": 5000},
                                     [item(video, "[00:00] hello")], backend="yt-dlp"),
            "reddit read": envelope("reddit", "read", {"post": post}, [item(post, "post"), item(comment, "a comment")],
                                    backend="arctic-shift")})
        for args in (("youtube", "read", "dQw4w9WgXcQ"), ("reddit", post)):
            self.assertEqual(self.web(*args, "--lane", "new-run-2026-10/dig", env_extra=env).returncode, 0)
        comment_link = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&lc=UgxComment"
        run = self.note_run(["https://youtu.be/dQw4w9WgXcQ?t=1m2s",
                             "https://old.reddit.com/r/s/comments/abc123/some_title/c1/",
                             "https://redd.it/abc123", comment_link])
        c = self.web("check", run, env_extra=env)
        fails = [line for line in c.stdout.splitlines() if line.startswith("FAIL")]
        self.assertEqual(len(fails), 1, c.stdout)
        self.assertTrue(fails[0].startswith(f"FAIL UNFETCHED_URL {comment_link}"), fails)
        self.assertIn("3 read by this run", c.stdout)


FAKE_FIRECRAWL = """#!{python}
import json, os, sys
with open(os.environ["FAKE_FC_LOG"], "a") as fh:
    fh.write(json.dumps({{"argv": sys.argv[1:], "cloud": os.environ.get("FIRECRAWL_CLOUD")}}) + "\\n")
with open(os.environ["FAKE_FC_OUT"]) as fh:
    outs = json.load(fh)
out = next(outs[k] for k in (" ".join(sys.argv[1:3]), sys.argv[1]) if k in outs)
if out is None:
    sys.exit("firecrawl-local: crashed")
print(json.dumps(out))
"""


def fc_doc(url: str, markdown: str, status: int = 200, final: str | None = None,
           blocked: bool = False) -> dict:
    """A firecrawl-local 0.1.1 page document, in the shape it printed on 2026-12-02."""
    doc = {"markdown": markdown, "source": "local",
           "metadata": {"title": f"Title of {url}", "sourceURL": url, "url": final or url,
                        "statusCode": status, "engine": "local-fetch", "creditsUsed": 0}}
    if blocked:
        doc.update(blocked=True, warning=f"This site did not serve the page to this machine (status "
                                         f"{status}), so the content is missing or is a bot check.")
    return doc


class FirecrawlLocal(WebCase):
    make_run = LaneScoping.make_run

    def fake_firecrawl(self, outs: dict) -> dict:
        """A stand-in firecrawl-local printing outs[`<cmd> <url>`] or outs[`<cmd>`] (None: exit 1)."""
        script, out_path = os.path.join(self.home, "firecrawl-local"), os.path.join(self.home, "fc.json")
        self.fc_log = os.path.join(self.home, "fc.log")
        with open(script, "w") as fh:
            fh.write(FAKE_FIRECRAWL.format(python=sys.executable))
        os.chmod(script, 0o755)
        with open(out_path, "w") as fh:
            json.dump(outs, fh)
        return {"WEB_FIRECRAWL_BIN": script, "FAKE_FC_OUT": out_path, "FAKE_FC_LOG": self.fc_log}

    def fc_calls(self) -> list[dict]:
        with open(self.fc_log) as fh:
            return [json.loads(line) for line in fh]

    def test_read_tries_the_mac_first_and_refused_or_thin_pages_go_on(self):
        """Bug: a bot-check page (blocked, 401) or a JavaScript stub read on this Mac is logged
        as an ok read and TinyFish is never asked; or the read reaches Firecrawl's cloud."""
        good, refused, thin = "https://a.example/good", "https://a.example/refused", "https://a.example/thin"
        env = self.fake_firecrawl({"scrape": [
            {"success": True, "data": fc_doc(good, "real docs page " * 30)},
            {"success": True, "data": fc_doc(refused, "Please enable JS and disable any ad blocker. " * 6,
                                             401, blocked=True)},
            {"success": True, "data": fc_doc(thin, "This page requires JavaScript.")}]})
        fake = self.serve({"/tf-fetch": (200, {"results": [{"url": u, "title": "T", "text": "page " * 60}
                                                           for u in (refused, thin)], "errors": []})})
        p = self.web("read", good, refused, thin, "--no-archive", "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        headers = [line for line in p.stdout.splitlines() if line.startswith("=====")]
        self.assertEqual([h.rsplit("via ", 1)[1] for h in headers],
                         ["firecrawl-local =====", "tinyfish =====", "tinyfish ====="], headers)
        self.assertEqual(len(fake.requests), 1)
        (call,) = self.fc_calls()
        self.assertEqual(call["cloud"], "off")
        self.assertIn("--public-only", call["argv"])
        ok = self.db().execute("SELECT url, chars FROM pages WHERE status='ok' ORDER BY url").fetchall()
        self.assertEqual(ok, [(good, len("real docs page " * 30)), (refused, 300), (thin, 300)])

    def test_a_crashed_local_read_still_reads_through_tinyfish(self):
        """Bug: firecrawl-local exiting non-zero aborts `web read` instead of handing on."""
        url = "https://a.example/page"
        env = self.fake_firecrawl({"scrape": None})
        self.serve({"/tf-fetch": (200, {"results": [{"url": url, "title": "T", "text": "page " * 60}],
                                        "errors": []})})
        p = self.web("read", url, "--no-archive", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("| via tinyfish =====", p.stdout)

    def test_crawled_pages_are_stored_logged_and_quotable(self):
        """Bug: crawled pages are not logged, so `check` flags every citation of them unread;
        a refused, failed or JavaScript-stub page is logged ok (a stub also replacing the stored
        copy `web read` serves); a quote spanning a markdown link (firecrawl-local keeps links)
        is flagged UNVERIFIED."""
        a, refused, failed, stub = ("https://docs.example/guide/add", "https://docs.example/guide/x",
                                    "https://docs.example/guide/slow", "https://docs.example/guide/stub")
        page = "# Adding\n\nRun [`uv add`](https://docs.example/guide/add#cli) to add a dependency to the project.\n"
        env = self.fake_firecrawl({"crawl": {
            "success": True, "data": [fc_doc(a, page + "More of the guide. " * 20),
                                      fc_doc(refused, "Bot check", 403, blocked=True), fc_doc(stub, "Loading…")],
            "errors": [{"url": failed, "code": "FETCH_FAILED", "error": "timed out"}],
            "robotsBlocked": ["https://docs.example/guide/private"]}})
        p = self.web("crawl", "https://docs.example/guide/", "--limit", "5",
                     "--lane", "new-run-2026-10/CounterThesis", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("robots.txt disallows 1 linked URL(s)", p.stdout)
        self.assertIn("crawled 1 pages, 3 failed", p.stdout)
        (call,) = self.fc_calls()
        self.assertEqual(call["cloud"], "off")
        self.assertEqual(call["argv"][:5], ["crawl", "https://docs.example/guide/", "--limit", "5", "--public-only"])
        rows = self.db().execute("SELECT url, status, surface FROM pages ORDER BY url").fetchall()
        self.assertEqual(rows, [(a, "ok", "crawl"), (failed, "failed", "crawl"), (stub, "failed", "crawl"),
                                (refused, "failed", "crawl")])
        self.assertFalse(os.path.exists(os.path.join(self.web_home, "pages", hashlib.sha1(
            b"docs.example/guide/stub").hexdigest()[:16] + ".md")))
        run = self.make_run({"CounterThesis.json": json.dumps({
            "slice": "CounterThesis", "status": "complete", "stoppedBecause": "done",
            "claims": [{"claim": "uv add adds a dependency to the project.", "kind": "fact",
                        "confidence": "medium", "support": "x" * 400,
                        "sources": [{"url": a, "readDepth": "page", "sourceType": "primary",
                                     "datum": "Run uv add to add a dependency to the project"}]}]})})
        c = self.web("check", os.path.join(run, "CounterThesis.json"), env_extra=env)
        self.assertNotIn("UNFETCHED", c.stdout)
        self.assertNotIn("UNVERIFIED", c.stdout)
        self.assertIn("1 checkable datums, 0 unverified", c.stdout)

    def test_a_start_url_that_redirects_is_crawled_from_where_it_landed(self):
        """Bug: firecrawl-local scopes a crawl to the start URL's path before its redirect, so
        docs.swift.org/swift-book (301 to /latest/...) crawled one page."""
        start, landed = "https://docs.example/book/", "https://docs.example/latest/book/"
        env = self.fake_firecrawl({
            f"crawl {start}": {"success": True, "data": [fc_doc(start, "home " * 50, final=landed)],
                               "errors": [], "robotsBlocked": []},
            f"crawl {landed}": {"success": True, "errors": [], "robotsBlocked": [], "data": [
                fc_doc(landed, "home " * 50), fc_doc(landed + "ch1", "chapter " * 50)]}})
        p = self.web("crawl", start, "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual([c["argv"][1] for c in self.fc_calls()], [start, landed])
        ok = self.db().execute("SELECT url FROM pages WHERE status='ok' ORDER BY url").fetchall()
        self.assertEqual(ok, [(landed,), (landed + "ch1",)])

    def test_map_is_logged_as_leads_not_reads(self):
        """Bug: mapped URLs count as read, so a worker cites a page it never opened."""
        urls = ["https://docs.example/a", "https://docs.example/b"]
        env = self.fake_firecrawl({"map": {"success": True, "links": urls}})
        p = self.web("map", "https://docs.example/", "--search", "guide", "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.splitlines()[:2], urls)
        db = self.db()
        self.assertEqual(db.execute("SELECT count(*) FROM pages").fetchone(), (0,))
        self.assertEqual(db.execute("SELECT query, provider, n FROM queries").fetchall(),
                         [("https://docs.example/", "map", 2)])


FAKE_PDF_TEXT = """#!{python}
import os, sys
with open(sys.argv[-1], "rb") as fh:
    head = fh.read(8)
with open(os.environ["FAKE_PDF_LOG"], "a") as fh:
    fh.write(" ".join(sys.argv[1:-1] + [head.decode("latin-1")]) + "\\n")
print("# Book title\\n\\n" + "every word kept " * 40)
"""


class PdfRead(WebCase):
    fake_firecrawl = FirecrawlLocal.fake_firecrawl

    def fake_pdf_text(self) -> dict:
        script, self.pdf_log = os.path.join(self.home, "pdf_text"), os.path.join(self.home, "pdf.log")
        with open(script, "w") as fh:
            fh.write(FAKE_PDF_TEXT.format(python=sys.executable))
        os.chmod(script, 0o755)
        return {"WEB_PDF_TEXT_BIN": script, "FAKE_PDF_LOG": self.pdf_log}

    def pdf_reads(self) -> list[str]:
        if not os.path.exists(self.pdf_log):
            return []
        with open(self.pdf_log) as fh:
            return fh.read().splitlines()

    def test_pdf_url_is_read_by_pymupdf4llm_not_firecrawl(self):
        """Bug: a PDF goes to firecrawl-local, which drops letters beside soft hyphens (a 1,461-page
        book kept 78% of its words) and refuses any PDF over 32 MB; or its scanned pages are dropped
        silently, or read with a model whose licence excludes work material."""
        fake = self.serve({"/book.pdf": (200, b"%PDF-1.7 fake book")})
        env = {**self.fake_firecrawl({"scrape": None}), **self.fake_pdf_text(), "WEB_PDF_PUBLIC_ONLY": "0"}
        url = f"{fake.url}/book.pdf"
        p = self.web("read", url, "--no-archive", "--lane", "t", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("| Book title |", p.stdout)
        self.assertIn("| via pymupdf4llm =====", p.stdout)
        self.assertEqual(self.pdf_reads(), ["--ocr --work %PDF-1.7"])
        self.assertFalse(os.path.exists(self.fc_log), "firecrawl-local was asked for the PDF")
        ok = self.db().execute("SELECT url, status FROM pages").fetchall()
        self.assertEqual(ok, [(url, "ok")])

    def test_page_firecrawl_reports_as_a_pdf_is_read_again(self):
        """Bug: a PDF whose URL has no .pdf keeps firecrawl-local's garbled text, or never reaches the
        PDF reader because firecrawl-local's own read of it was thin or warned."""
        fake = self.serve({"/paper": (200, b"%PDF-1.5 fake paper")})
        url = f"{fake.url}/paper"
        doc = fc_doc(url, "garbl d")
        doc["metadata"]["contentType"] = "application/pdf"
        env = {**self.fake_firecrawl({"scrape": [{"success": True, "data": doc}]}), **self.fake_pdf_text(),
               "WEB_PDF_PUBLIC_ONLY": "0"}
        p = self.web("read", url, "--no-archive", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("| via pymupdf4llm =====", p.stdout)
        self.assertIn("every word kept", p.stdout)
        self.assertNotIn("garbl d", p.stdout)

    def test_pdf_link_to_a_private_address_is_not_downloaded(self):
        """Bug: a PDF link on a page steers the download to this Mac or the private network."""
        fake = self.serve({"/secret.pdf": (200, b"%PDF-1.7 private")})
        url = f"{fake.url}/secret.pdf"
        env = {**self.fake_firecrawl({"scrape": [{"success": True, "data": fc_doc(url, "page " * 60)}]}),
               **self.fake_pdf_text()}
        p = self.web("read", url, "--no-archive", env_extra=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(fake.requests, [])
        self.assertEqual(self.pdf_reads(), [])
        self.assertIn("| via firecrawl-local =====", p.stdout)


if __name__ == "__main__":
    unittest.main()
