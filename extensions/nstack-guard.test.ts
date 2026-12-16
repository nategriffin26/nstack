// The public-only gate: a session on a model that trains on its inputs reaches nothing outside the staged folder.
//   bun test extensions/nstack-guard.test.ts
import { afterAll, describe, expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { publicOnlyRefusal, trainsOnInputs, withTranscriptPointer } from "./nstack-guard.ts";

const base = mkdtempSync(path.join(tmpdir(), "guard-"));
const inputs = path.join(base, "public-inputs");
const job = path.join(inputs, "job");
const secret = path.join(base, "private", "MEMORY.md");
mkdirSync(job, { recursive: true });
mkdirSync(path.dirname(secret));
writeFileSync(path.join(job, "page.md"), "public");
writeFileSync(secret, "private");
symlinkSync(secret, path.join(job, "link.md"));
symlinkSync(path.dirname(secret), path.join(job, "dir-link"));
afterAll(() => rmSync(base, { recursive: true, force: true }));

const refused = (tool: string, input: Record<string, unknown>, cwd = job) => publicOnlyRefusal(tool, input, cwd, inputs) !== undefined;

describe("read", () => {
	test("inside the staged folder, with or without a line selector", () => {
		expect(refused("read", { path: path.join(job, "page.md") })).toBe(false);
		expect(refused("read", { path: "page.md:2-4" })).toBe(false);
		expect(refused("read", { path: "https://example.com/post" })).toBe(false);
	});
	test("anything that leads out", () => {
		expect(refused("read", { path: secret })).toBe(true);
		expect(refused("read", { path: "../../private/MEMORY.md" })).toBe(true);
		expect(refused("read", { path: "~/Dross/self/MEMORY.md" })).toBe(true);
		expect(refused("read", { path: "link.md" })).toBe(true);
		expect(refused("read", { path: "link.md:1-5" })).toBe(true);
		expect(refused("read", { path: "dir-link/MEMORY.md" })).toBe(true);
		expect(refused("read", { path: "local://notes.md" })).toBe(true);
		expect(refused("read", { path: "agent://lead" })).toBe(true);
		expect(refused("read", {})).toBe(true);
	});
});

describe("grep and glob", () => {
	test("the default path is the working folder", () => {
		expect(refused("grep", { pattern: "x" })).toBe(false);
		expect(refused("grep", { pattern: "x" }, base)).toBe(true);
	});
	test("every entry, up to its first glob character", () => {
		expect(refused("glob", { path: `${inputs}/**/*.md` })).toBe(false);
		expect(refused("grep", { pattern: "x", path: `${job};!${job}/skip` })).toBe(false);
		expect(refused("grep", { pattern: "x", path: `${job};${path.dirname(secret)}` })).toBe(true);
		expect(refused("glob", { path: `${inputs}/*/../../private/*` })).toBe(true);
		expect(refused("glob", { path: "*.md" }, base)).toBe(true);
	});
});

describe("write and other tools", () => {
	test("writes stay in the folder or go to the session's artifacts and agents", () => {
		expect(refused("write", { path: "out.md", content: "" })).toBe(false);
		expect(refused("write", { path: "local://out.md", content: "" })).toBe(false);
		expect(refused("write", { path: "agent://lead", content: "" })).toBe(false);
		expect(refused("write", { path: path.join(base, "out.md"), content: "" })).toBe(true);
	});
	test("only the file tools and yield exist", () => {
		for (const tool of ["bash", "eval", "find", "edit", "browser", "mcp__dross_memory_search", "bridge_inbox"])
			expect(refused(tool, { command: "nbrain search x" })).toBe(true);
		expect(refused("yield", { result: {} })).toBe(false);
	});
});

test("the model matches directly and through a gateway", () => {
	const models = ["openrouter/meta/muse-spark-1.3-contributor"];
	expect(trainsOnInputs({ provider: "openrouter", id: "meta/muse-spark-1.3-contributor" }, models)).toBe(true);
	expect(trainsOnInputs({ provider: "omp-gateway", id: "openrouter/meta/muse-spark-1.3-contributor" }, models)).toBe(true);
	expect(trainsOnInputs({ provider: "anthropic", id: "claude-sonnet-5-5" }, models)).toBe(false);
	expect(trainsOnInputs(undefined, models)).toBe(false);
});

// After a compaction the agent is told where its full transcript is, once, after the summary and the tail it kept.
describe("transcript pointer", () => {
	const file = "/home/u/.omp/agent/sessions/x/s.jsonl";
	const summary = { role: "compactionSummary", timestamp: 5 };
	const kept = [{ role: "assistant", timestamp: 3 }, { role: "toolResult", timestamp: 4 }];
	const later = [{ role: "user", timestamp: 6 }, { role: "assistant", timestamp: 7 }];
	const roles = (ms: { role?: string }[]) => ms.map(m => m.role);
	test("goes after the latest summary's kept tail, before newer messages, and names the file", () => {
		const out = withTranscriptPointer([{ role: "compactionSummary", timestamp: 1 }, summary, ...kept, ...later], file);
		expect(roles(out)).toEqual(["compactionSummary", "compactionSummary", "assistant", "toolResult", "custom", "user", "assistant"]);
		expect(String((out[4] as { content?: unknown }).content)).toContain(file);
		expect(out[4].timestamp).toBe(5);
	});
	test("right after a compaction with nothing newer yet, it goes last; later turns land after it", () => {
		const now = withTranscriptPointer([summary, ...kept], file);
		expect(roles(now)).toEqual(["compactionSummary", "assistant", "toolResult", "custom"]);
		const next = withTranscriptPointer([summary, ...kept, ...later], file);
		expect(next.slice(0, now.length)).toEqual(now);
	});
	test("a second pass leaves it as it is", () => {
		const once = withTranscriptPointer([summary, ...kept, ...later], file);
		expect(withTranscriptPointer(once, file)).toBe(once);
	});
	test("nothing to add without a compaction or a session file", () => {
		const plain = [...later];
		expect(withTranscriptPointer(plain, file)).toBe(plain);
		const compacted = [summary, ...later];
		expect(withTranscriptPointer(compacted, undefined)).toBe(compacted);
	});
});
