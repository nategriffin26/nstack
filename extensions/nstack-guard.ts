/**
 * One gate, then nonblocking reminders at the point where the work can still change.
 *
 * The gate: a session running on a model whose provider trains on what it is sent (`trains-on-inputs.json`) may only
 * read, grep, glob and write inside the staged public inputs folder (plus public URLs to read, and `local://` and
 * `agent://` to write). Every other tool, MCP and extension tools included, is hidden at session start and refused at
 * the call. install.py gives the same agents no shell and no MCP servers; this holds the file tools. Once a session
 * is on such a model, a call the gate cannot check is refused.
 *
 * The reminders:
 * - a review closes at its verdict: the lead writing to a critic that has already reported gets a note (fixes are
 *   not re-reviewed); a critic is an agent whose name says so (critic, review, verdict);
 * - builders do not message critics: a subagent writing to one gets a note;
 * - never stall running agents on a question: an `ask` while agents run gets the rule as a note (it arrives after
 *   the answer, for the next question; omp's `ask.timeout` is what bounds the wait itself);
 * - the ledger holds the current state only: a write or edit to a ledger past LEDGER_BYTES gets a note, once per
 *   ledger per session, to move finished detail and the log to its archive;
 * - comments and maintainer docs describe the code as it is: a write, edit or bash heredoc that adds a comment,
 *   docstring or README/AGENTS.md line in HISTORY's wording ("used to", "before this fix", "as requested") gets a note;
 * - after compaction, the summary carries a pointer back to the ledger and the skill, and a note after the summary and
 *   the tail it kept gives the session's own transcript file and says to grep it before guessing an earlier value.
 *
 * Notes ride on `additionalContext`. Any internal error in a reminder returns nothing, because a throwing handler
 * would block the tool (fail-closed).
 */
import { mkdirSync, readFileSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

/** Models whose provider trains on what they are sent, and the one folder their sessions may use. */
interface TrainsOnInputs {
	models: string[];
	inputs: string;
}
const TRAINS: TrainsOnInputs | undefined = (() => {
	try {
		// The extension is installed as a symlink; the list sits at the root of the nstack repo it points into.
		const repo = path.dirname(path.dirname(realpathSync(fileURLToPath(import.meta.url))));
		return JSON.parse(readFileSync(path.join(repo, "trains-on-inputs.json"), "utf8")) as TrainsOnInputs;
	} catch {
		return undefined;
	}
})();
/** The tools a public-only session keeps; `yield` returns a structured subagent's result. */
const PUBLIC_TOOLS: Record<string, true> = { read: true, grep: true, glob: true, write: true, yield: true };
const SCHEME = /^[a-z][\w+.-]*:\/\//i;

/** Whether `model` is one of `models`, whether omp reaches it directly (`openrouter`/`meta/…`) or through a gateway. */
export function trainsOnInputs(model: { provider: string; id: string } | undefined, models: string[]): boolean {
	if (!model) return false;
	const full = `${model.provider}/${model.id}`;
	return models.some(m => m === full || m === model.id || full.endsWith(`/${m}`) || m.endsWith(`/${model.id}`));
}

/** The real path `p` leads to: symlinks are followed through its nearest existing ancestor, so no link leads out. */
function realTarget(p: string): string {
	const rest: string[] = [];
	for (let head = p; ; head = path.dirname(head)) {
		try {
			return path.join(realpathSync(head), ...rest);
		} catch {
			if (path.dirname(head) === head) return p;
			rest.unshift(path.basename(head));
		}
	}
}

/**
 * Why a public-only session may not make this call, or undefined when it may. A path counts only if it, and every
 * prefix of it that ends before a `:` (read's line and member selectors), stays inside `inputs`.
 */
export function publicOnlyRefusal(
	toolName: string,
	input: Record<string, unknown>,
	cwd: string,
	inputs: string,
): string | undefined {
	const why = `This model trains on what it is sent, so it may only use the public inputs staged under ${inputs}/`;
	if (!PUBLIC_TOOLS[toolName]) return `${why}; ${toolName} is not available to it.`;
	if (toolName === "yield") return undefined;
	const root = realTarget(path.resolve(inputs));
	const inside = (p: string) => {
		const cuts = [...p.matchAll(/:/g)].map(m => p.slice(0, m.index));
		return [p, ...cuts].every(c => {
			const real = realTarget(path.resolve(cwd, c.startsWith("~/") ? path.join(homedir(), c.slice(2)) : c));
			return real === root || real.startsWith(root + path.sep);
		});
	};
	const outside = (p: string) => `${why}; ${p} is outside it.`;
	const raw = typeof input.path === "string" ? input.path.trim() : "";
	if (toolName === "read" || toolName === "write") {
		if (!raw) return `${why}; ${toolName} needs a path inside it.`;
		if (toolName === "read" && /^https?:\/\//i.test(raw)) return undefined;
		if (toolName === "write" && /^(local|agent):\/\//i.test(raw)) return undefined;
		return !SCHEME.test(raw) && inside(raw) ? undefined : outside(raw);
	}
	// grep and glob: every `;`-separated entry (`!` entries only narrow), checked up to its first glob character.
	for (const entry of (raw || ".").split(";").map(e => e.trim()).filter(e => e && !e.startsWith("!"))) {
		const glob = entry.search(/[*?[{]/);
		const fixed = glob < 0 ? entry : path.dirname(`${entry.slice(0, glob)}x`);
		if (SCHEME.test(entry) || (glob >= 0 && /(^|\/)\.\.(\/|$)/.test(entry.slice(glob))) || !inside(fixed)) return outside(entry);
	}
	return undefined;
}

/** The gate's settings when this session runs on a model that trains on its inputs. */
function publicOnly(ctx: { models: { current(): { provider: string; id: string } | undefined } }): TrainsOnInputs | undefined {
	if (!TRAINS) return undefined;
	let model: { provider: string; id: string } | undefined;
	try {
		model = ctx.models.current();
	} catch {
		return undefined;
	}
	return trainsOnInputs(model, TRAINS.models) ? TRAINS : undefined;
}

/** Agent names that mark a critic or reviewer. */
const REVIEW = /critic|review|verdict/i;
/** Ledger size past which it carries history rather than the current state. */
const LEDGER_BYTES = 12_000;
/** A ledger is `local/nstack/<slug>.md`; files in its subdirectories and `<slug>.archive.md` are not. */
const LEDGER = /(?:^|\/)local\/nstack\/([^/]+)\.md$/;

/**
 * Wording that describes earlier code, the edit that changed it, or the conversation behind it, after astral-sh/uv's
 * AGENTS.md rule. Kept narrow on purpose: in the comments Nate's agents committed, "old", "previous", "no longer",
 * "after the commit" and "in this chat" mostly name runtime states (the previous page, a database commit, the code a
 * hot reload keeps serving), so only phrasings that were mostly history there are listed.
 */
const HISTORY = new RegExp(
	[
		// Habitual "used to": "the map used to drop them"; not the passive "a key used to sign" or "is used to".
		String.raw`(?<![,(:;—]\s?)(?<!\b(?:is|are|was|were|be|been|being|get|gets|got|never|only|also|not|and|or)\s)\bused to (?:be|have|call|send|return|drop|ship|leave|give|publish|kill|come|reach|default|collapse|pass|close|count|run|use|read|write|take|show|go|lose|live|do|make|put|start|stop|break|fail|crash|land|need|wait|throw|skip|print|log|render|emit|load|save|store|fire|match|miss|hang|block|work|freeze|ignore|report|treat|accept|reject|refuse|leak|overwrite|truncate|wrap|import|export|require|depend|rely|expect)\b`,
		String.raw`\b(?:before|after) this (?:change|fix|rewrite|refactor|patch)\b|\b(?:before|after) the fix\b|\bas it did before\b`,
		String.raw`\bin (?:this|the|a|this lane's) next commit\b|\bnow lives? (?:in|at|under)\b|\bpreviously\b[^.]*\bnow\b`,
		String.raw`\bported (?:unchanged )?from (?:the )?(?:old|earlier|previous|former)\b|\bport of the (?:old|earlier|previous)\b|\bmoved here (?:\w+ )?from\b`,
		String.raw`\b(?:the|its) (?:old|previous|prior|former) (?:implementation|approach|behaviou?r|logic|regex|estimate|heuristic|algorithm|wording)\b`,
		String.raw`\b(?:preserve|keep|retain)s? (?:the )?(?:existing|original|old|previous|prior) (?:behaviou?r|rules?|semantics|logic)\b`,
		String.raw`\bas (?:you )?(?:requested|discussed)\b|\bper (?:your|our) (?:request|feedback|instructions?|discussion|conversation)\b`,
	].join("|"),
	"i",
);
/** The line-comment marker of each source file type; `//` types also take block and doc-comment lines. */
const COMMENT_MARKER: Record<string, "#" | "//" | "--"> = Object.fromEntries([
	...[".py", ".sh", ".bash", ".zsh", ".rb", ".toml", ".yaml", ".yml", ".nix", ".tf", ".ex", ".exs"].map(e => [e, "#"]),
	...[".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".go", ".swift", ".kt", ".java", ".c", ".h", ".cc", ".cpp",
		".hpp", ".m", ".mm", ".css", ".scss", ".vue", ".svelte", ".zig", ".cs", ".php", ".dart", ".scala"].map(e => [e, "//"]),
	...[".lua", ".sql", ".hs"].map(e => [e, "--"]),
]);
/** Maintainer docs whose every line is prose for the next maintainer; a CHANGELOG is history by design. */
const MAINTAINER_DOCS = /(?:^|\/)(?:README|AGENTS|CLAUDE)\.md$/i;

type Session = { ledgersNoted: Set<string> };
const sessions = new Map<string, Session>();

function sessionFor(id: string): Session {
	let s = sessions.get(id);
	if (!s) {
		s = { ledgersNoted: new Set() };
		sessions.set(id, s);
	}
	return s;
}

function note(text: string) {
	return { additionalContext: `nstack: ${text} Nate's explicit requests stand.` };
}

/** Paths a write or edit call targets: `path`, or the `[PATH#TAG]` headers of a hashline edit. */
function targetPaths(toolName: string, input: Record<string, unknown>): string[] {
	if (typeof input.path === "string") return [input.path];
	if (toolName !== "edit") return [];
	return Array.from(String(input.input ?? "").matchAll(/^\[(.+)#[0-9A-Fa-f]{4}\]\s*$/gm), m => m[1]);
}

/**
 * The prose on each line of `lines`, a run of consecutive lines from `file`, or undefined where the line holds none:
 * own-line, trailing, block and doc comments, Python docstrings, and every line of a README or AGENTS.md.
 */
export function proseLines(file: string, lines: string[]): (string | undefined)[] {
	if (MAINTAINER_DOCS.test(file)) return lines.map(line => line.trim() || undefined);
	const ext = path.extname(file).toLowerCase();
	let python: "code" | "docstring" | "string" = "code";
	return lines.map(line => {
		const s = line.trim();
		if (ext === ".py") {
			const quotes = (s.match(/"""|'''/g) ?? []).length;
			const state = python;
			if (quotes % 2 === 1) python = state !== "code" ? "code" : /^[rbuf]*("""|''')/i.test(s) ? "docstring" : "string";
			if (state === "docstring" || (state === "code" && /^[rbuf]*("""|''')/i.test(s))) return s.replace(/"""|'''/g, "").trim() || undefined;
			if (state === "string") return undefined;
		}
		const marker = COMMENT_MARKER[ext];
		if (marker === "#") {
			if (s.startsWith("#!")) return undefined;
			if (s.startsWith("#")) return s.replace(/^#+/, "").trim() || undefined;
			const quotes = (s.match(/["']/g) ?? []).length;
			return quotes % 2 === 0 ? /\s#\s+(.+)$/.exec(s)?.[1] : undefined;
		}
		if (marker === "//") {
			const own = /^(?:\/\/[/!]?|\/\*\*?|\*(?!\/))\s*(.*?)\s*(?:\*\/)?$/.exec(s);
			if (own) return own[1] || undefined;
			return /(?<![:"'\w])\s\/\/\s+(.+)$/.exec(s)?.[1];
		}
		if (marker === "--") return s.startsWith("--") ? s.slice(2).trim() || undefined : undefined;
		return /^<!--\s*(.*?)\s*(?:-->)?$/.exec(s)?.[1] || undefined;
	});
}

/** The history wording in one line of prose, or undefined. */
export function historyWording(prose: string): string | undefined {
	return HISTORY.exec(prose)?.[0];
}

/**
 * Lines a call puts in each file: a write's content, the `+` rows of a hashline edit's sections, or a bash heredoc
 * redirected into a file (`cat > src/a.ts <<'EOF'`).
 */
function writtenLines(toolName: string, input: Record<string, unknown>): [string, string[]][] {
	if (toolName === "write") {
		return typeof input.path === "string" ? [[input.path, String(input.content ?? "").split("\n")]] : [];
	}
	if (toolName === "bash") {
		const command = String(input.command ?? "");
		if (!command.includes("<<")) return [];
		const heredocs = command.matchAll(/>\s*(['"]?)([^\s'"<>|&;]+)\1[^\n]*?<<-?\s*(['"]?)(\w+)\3[^\n]*\n([\s\S]*?)\n\s*\4\s*$/gm);
		return Array.from(heredocs, m => [m[2], m[5].split("\n")]);
	}
	const sections: [string, string[]][] = [];
	for (const line of String(input.input ?? "").split("\n")) {
		const header = /^\[(.+)#[0-9A-Fa-f]{4}\]\s*$/.exec(line);
		if (header) sections.push([header[1], []]);
		else if (line.startsWith("+") && sections.length > 0) sections[sections.length - 1][1].push(line.slice(1));
	}
	return sections;
}

/** At most this many findings, each quoted to at most EXCERPT characters, go into one note. */
const FINDINGS = 3;
const EXCERPT = 160;

function historyNote(cwd: string, toolName: string, input: Record<string, unknown>) {
	const found: string[] = [];
	scan: for (const [target, lines] of writtenLines(toolName, input)) {
		if (target.includes("://")) continue;
		const file = path.resolve(cwd, target);
		const prose = proseLines(file, lines);
		let existing: Set<string> | undefined;
		for (const [i, text] of prose.entries()) {
			const wording = text && historyWording(text);
			if (!wording) continue;
			// A line the file already holds was not written by this call (a hashline range repeats its keepers).
			existing ??= new Set(
				statSync(file, { throwIfNoEntry: false })?.isFile() ? readFileSync(file, "utf8").split("\n").map(l => l.trim()) : [],
			);
			if (existing.has(lines[i].trim())) continue;
			const start = Math.max(0, text.indexOf(wording) - EXCERPT / 2);
			const excerpt = text.length <= EXCERPT ? text : `…${text.slice(start, start + EXCERPT)}…`;
			found.push(`${target}: "${excerpt}" ("${wording}")`);
			if (found.length === FINDINGS) break scan;
		}
	}
	if (found.length === 0) return undefined;
	return note(
		`This may add wording about earlier code or the conversation to maintainer-facing prose: ${found.join("; ")}. ` +
			"Comments, docstrings and docs describe the code as it is and why, for a reader who never saw the edit or the chat: " +
			"state the current behavior or the constraint behind it, or delete the line. A line that already does, and text " +
			"that is runtime data or a fixture, stays.",
	);
}

function ledgerNote(s: Session, cwd: string, toolName: string, input: Record<string, unknown>) {
	for (const target of targetPaths(toolName, input)) {
		const file = path.resolve(cwd, target);
		const m = LEDGER.exec(file);
		if (!m || m[1].endsWith(".archive") || s.ledgersNoted.has(file)) continue;
		const bytes =
			toolName === "write"
				? Buffer.byteLength(String(input.content ?? ""))
				: (statSync(file, { throwIfNoEntry: false })?.size ?? 0);
		if (bytes <= LEDGER_BYTES) continue;
		s.ledgersNoted.add(file);
		const archive = path.join(path.dirname(target), `${m[1]}.archive.md`);
		return note(
			`The ledger ${target} is ${Math.round(bytes / 1000)} KB. Keep only the current state in it (frame, decisions, slice checklist, ` +
				`what is running with the next action), edited in place; move finished detail and the log to ${archive}.`,
		);
	}
	return undefined;
}

/** The note that follows a compaction summary: where the full record is, and to look there before guessing. */
export function transcriptPointer(sessionFile: string): string {
	return (
		"This context was compacted; the summary above is lossy, not the record. The full original transcript of this " +
		`session, tool results included, is the JSONL file ${sessionFile}. Before you say you don't know something from ` +
		"earlier in this session, or act on a remembered value (a path, number, commit, command, source or decision), " +
		"grep that file for it and use what it says."
	);
}

const TRANSCRIPT_POINTER = "nstack-transcript-pointer";
type ContextMessage = { role?: string; timestamp?: number; customType?: string };

/**
 * `messages` with the transcript pointer placed after the compaction summary and the tail it kept, before the first
 * message newer than the summary; or `messages` itself when there is no summary, no session file or the pointer is
 * already there. The kept tail stays next to the summary because a native compaction replays it as signed bytes.
 * The pointer carries the summary's timestamp and a fixed position, so every request after a compaction sends the
 * same bytes and the prompt cache holds.
 */
export function withTranscriptPointer<T extends ContextMessage>(messages: T[], sessionFile: string | undefined): T[] {
	if (!sessionFile) return messages;
	const at = messages.findLastIndex(m => m.role === "compactionSummary");
	if (at < 0 || messages.slice(at + 1).some(m => m.customType === TRANSCRIPT_POINTER)) return messages;
	const since = messages[at].timestamp ?? 0;
	const newer = messages.findIndex((m, i) => i > at && (m.timestamp ?? 0) > since);
	const put = newer < 0 ? messages.length : newer;
	const pointer = {
		role: "custom",
		customType: TRANSCRIPT_POINTER,
		content: transcriptPointer(sessionFile),
		display: false,
		timestamp: since,
	} as unknown as T;
	return [...messages.slice(0, put), pointer, ...messages.slice(put)];
}

export default function nstackGuard(pi: ExtensionAPI): void {
	pi.on("session_start", async (_event, ctx) => {
		const gate = publicOnly(ctx);
		if (!gate) return;
		try {
			mkdirSync(gate.inputs, { recursive: true });
			await pi.setActiveTools(pi.getActiveTools().filter(name => PUBLIC_TOOLS[name]));
		} catch {
			// Hiding the tools only spares the model offers it can't use; the tool_call gate refuses them either way.
		}
	});

	pi.on("tool_call", async (event, ctx) => {
		const gate = publicOnly(ctx);
		if (gate) {
			let reason: string | undefined;
			try {
				reason = publicOnlyRefusal(event.toolName, event.input as Record<string, unknown>, ctx.cwd, gate.inputs);
			} catch (error) {
				reason = `This model trains on what it is sent, and this call could not be checked (${String(error)}), so it is refused.`;
			}
			if (reason) return { block: true, reason };
		}
		try {
			const s = sessionFor(ctx.sessionManager.getSessionId());
			const input = event.input as Record<string, unknown>;
			const sub = ctx.agent?.kind === "sub";

			const running = ctx.getAsyncJobSnapshot()?.running.filter(j => j.type === "task") ?? [];

			if (event.toolName === "ask" && !sub && running.length > 0) {
				return note(
					`${running.length} agent(s) were running while this question waited on Nate. Send the question and your ` +
						"recommendation without blocking independent work. A deadline you invent is not his approval.",
				);
			}

			if (event.toolName === "write" || event.toolName === "edit") {
				const ledger = ledgerNote(s, ctx.cwd, event.toolName, input);
				if (ledger) return ledger;
			}

			if (event.toolName === "write" || event.toolName === "edit" || event.toolName === "bash") {
				const history = historyNote(ctx.cwd, event.toolName, input);
				if (history) return history;
			}

			if (event.toolName === "write") {
				const m = /^agent:\/\/([^/]+)/.exec(String(input.path ?? ""));
				if (!m || m[1] === "all") return undefined;
				const target = m[1];
				if (REVIEW.test(target) && (sub || !running.some(j => j.id === target || j.agentId === target))) {
					return note(
						sub
							? "Builders do not message critics or reviewers. Weigh the findings with what you know, fix what you take, and report to your lead."
							: "A review closes at its verdict, and fixes are not re-reviewed. Take or leave its findings on your own judgment and move on.",
					);
				}
			}
		} catch {
			// A guard failure must never block a tool call.
		}
		return undefined;
	});

	pi.on("session.compacting", async () => {
		try {
			return {
				context: [
					"nstack: re-read skill://nstack. If there is a ledger (local/nstack/<slug>.md), resume from it rather than repeating finished work.",
				],
			};
		} catch {
			return undefined;
		}
	});

	pi.on("context", async (event, ctx) => {
		try {
			const messages = withTranscriptPointer(event.messages, ctx.sessionManager.getSessionFile());
			return messages === event.messages ? undefined : { messages };
		} catch {
			return undefined;
		}
	});

	pi.on("session_shutdown", async (_event, ctx) => {
		try {
			sessions.delete(ctx.sessionManager.getSessionId());
		} catch {
			// Nothing to clean up.
		}
	});
}
