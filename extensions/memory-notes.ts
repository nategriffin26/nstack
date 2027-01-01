/**
 * Lets a memory watcher follow a session: posts each step to it as it happens, without waiting, and shows the model the notes
 * it sends back at the end of the latest tool result. A note quotes the owner's record (mail and web pages among it), so it
 * goes with the tool's output, where the model treats text as data; omp gives `additionalContext` the weight of a trusted
 * instruction. Only the model's view of the result carries it: the session's own history and what tools return are unchanged.
 *
 * The watcher is nbrain's (`src/watch` there); its page and `nbrain watch off` are the off switch. With no watcher on
 * MEMORY_NOTES_URL (default http://127.0.0.1:8832) this file does nothing, and tries again a minute later. Subagents are not
 * watched: whoever briefed them is. Neither is a model listed in trains-on-inputs.json: a note could hold private text.
 */
import { randomUUID } from "node:crypto";
import { readFileSync, realpathSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { trainsOnInputs } from "./nstack-guard.ts";

const URL_ = process.env.MEMORY_NOTES_URL ?? "http://127.0.0.1:8832";
const TEXT_MAX = 12_000;
/** Steps that come close together travel together. */
const GATHER_MS = 250;
const REPLY_MS = 3000;
const RETRY_MS = 60_000;

export interface Step { at: string; kind: "ask" | "say" | "call" | "result"; by?: "owner" | "agent"; speaker?: "dross"; tool?: string; text: string; error?: boolean }
interface Note { id: number; text: string }
interface About { project: string; title?: string; cwd: string; root?: string }
interface Session {
	/** From a request, or whatever woke the agent, until it stops. A reply that outlives its run brings nothing into the next. */
	run: string;
	steps: Step[];
	notes: Note[];
	/** An answer in flight at handoff may still contain an acknowledged note. */
	offered: Set<number>;
	handed: number[];
	/** Notes the model has been shown, by the tool call whose result carries them: every later request shows them there too. */
	shown: Map<string, string>;
	about: About;
	timer?: ReturnType<typeof setTimeout>;
	posting: boolean;
}
interface Message { role: string; content?: unknown; toolCallId?: string }

const clip = (text: string): string => (text.length <= TEXT_MAX ? text : `${text.slice(0, TEXT_MAX - 300)}\n…\n${text.slice(-300)}`);

/** The words of a message's content, without images, thinking or tool calls. */
export function wordsOf(content: unknown): string {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content.flatMap(part => (part?.type === "text" && typeof part.text === "string" ? [part.text] : [])).join("\n");
}

/** `messages` with each shown note at the end of its tool result; the same array when none is there. */
export function withNotes(messages: Message[], shown: ReadonlyMap<string, string>): Message[] {
	if (!shown.size || !messages.some(message => message.role === "toolResult" && shown.has(message.toolCallId ?? ""))) return messages;
	return messages.map(message => {
		const note = message.role === "toolResult" ? shown.get(message.toolCallId ?? "") : undefined;
		return note && Array.isArray(message.content) ? { ...message, content: [...message.content, { type: "text", text: `\n\n${note}` }] } : message;
	});
}

/** The models that train on what they read; undefined when the list can't be read, and then no session is watched. */
function trainingModels(): string[] | undefined {
	try {
		const repo = dirname(dirname(realpathSync(fileURLToPath(import.meta.url))));
		return JSON.parse(readFileSync(join(repo, "trains-on-inputs.json"), "utf8")).models;
	} catch {
		return undefined;
	}
}

export default function memoryNotes(pi: ExtensionAPI): void {
	const sessions = new Map<string, Session>();
	const training = trainingModels();
	let quietUntil = 0;

	// The private-input policy on the Luna login isn't confirmed. Treat that as an exclusion, not as proof of training.
	const watched = (ctx: ExtensionContext): boolean => training !== undefined && ctx.agent?.kind !== "sub" && !!ctx.model &&
		!/\bluna\b/i.test(ctx.model.id) && !trainsOnInputs(ctx.model, training);

	const aboutOf = (ctx: ExtensionContext): About => {
		const manager = ctx.sessionManager as unknown as { getSessionName?(): string | undefined; getHeader?(): { parentSession?: string } | null | undefined };
		const root = /([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?:\.jsonl)?$/.exec(manager.getHeader?.()?.parentSession ?? "")?.[1];
		return { project: basename(ctx.cwd), title: manager.getSessionName?.(), cwd: ctx.cwd, root };
	};

	const post = async (id: string, session: Session, ended = false): Promise<void> => {
		clearTimeout(session.timer);
		session.timer = undefined;
		const { steps, handed, run } = session;
		session.steps = [];
		session.handed = [];
		if (Date.now() < quietUntil) return;
		session.posting = true;
		try {
			const reply = await fetch(`${URL_}/steps`, {
				method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(REPLY_MS),
				body: JSON.stringify({ session: id, run, harness: "omp", ...session.about, steps, handed, ended }),
			});
			if (!reply.ok) throw new Error(String(reply.status));
			const { notes } = (await reply.json()) as { notes: Note[] };
			if (session.run === run) for (const note of notes) {
				if (session.offered.has(note.id)) continue;
				session.offered.add(note.id);
				session.notes.push(note);
			}
		} catch {
			quietUntil = Date.now() + RETRY_MS;
		} finally {
			session.posting = false;
			if (session.steps.length || session.handed.length) soon(id, session);
		}
	};
	/** One post at a time per session; steps that come meanwhile go together in the next. */
	const soon = (id: string, session: Session): void => {
		if (!session.posting) session.timer ??= setTimeout(() => void post(id, session), GATHER_MS);
	};

	const add = (ctx: ExtensionContext, step: Omit<Step, "at">): void => {
		if (!watched(ctx)) return;
		const id = ctx.sessionManager.getSessionId();
		let session = sessions.get(id);
		if (session) session.about = aboutOf(ctx);
		else sessions.set(id, (session = { run: randomUUID(), steps: [], notes: [], offered: new Set(), handed: [], shown: new Map(), about: aboutOf(ctx), posting: false }));
		session.steps.push({ at: new Date().toISOString(), ...step, text: clip(step.text) });
		soon(id, session);
	};

	/** Nothing the watcher does may reach the agent as an error. */
	const safely = <T>(run: () => T): T | undefined => {
		try {
			return run();
		} catch {
			return undefined;
		}
	};

	pi.on("message_end", async (event, ctx) => {
		safely(() => {
			const message = event.message as unknown as Message;
			const text = wordsOf(message.content).trim();
			if (!text) return;
			if (message.role === "user") {
				// The launcher types the opening brief in the editor. Identify it before clipping its report footer.
				const first = !sessions.has(ctx.sessionManager.getSessionId());
				const source = process.env.DROSS_JOB_START;
				const launched = first && (source ? source === "agent" :
					/\n\n## Report to the originating [^\n]+ thread\n(?:Your bridge address is registered by omp\. )?Send blockers (?:immediately )?to \S+ on bridge thread \S+/.test(text) ||
					text === "Read BRIEF.md in this folder and do it. Follow its finish contract.");
				const bridge = text.startsWith("[agent-bridge]");
				// Older watchers read only by; they must still accept the post and know this isn't the owner.
				add(ctx, { kind: "ask", by: bridge || launched ? "agent" : "owner", speaker: launched && !bridge ? "dross" : undefined, text });
			}
			else if (message.role === "assistant") add(ctx, { kind: "say", text });
		});
	});

	pi.on("tool_call", async (event, ctx) => {
		safely(() => add(ctx, { kind: "call", tool: event.toolName, text: `${event.toolName} ${JSON.stringify(event.input)}` }));
		return undefined;
	});

	pi.on("tool_result", async (event, ctx) => {
		safely(() => add(ctx, { kind: "result", tool: event.toolName, text: wordsOf(event.content), error: event.isError }));
		return undefined;
	});

	pi.on("context", (event, ctx) =>
		safely(() => {
			const id = ctx.sessionManager.getSessionId();
			const session = sessions.get(id);
			if (!session || !watched(ctx)) return undefined;
			const messages = event.messages as unknown as Message[];
			const last = messages.at(-1);
			// A note waits for a request that follows a tool result: mid-work, and beside other data.
			if (session.notes.length && last?.role === "toolResult" && last.toolCallId && Array.isArray(last.content)) {
				const previous = session.shown.get(last.toolCallId);
				const added = session.notes.map(note => note.text).join("\n\n");
				session.shown.set(last.toolCallId, previous ? `${previous}\n\n${added}` : added);
				session.handed.push(...session.notes.splice(0).map(note => note.id));
				soon(id, session);
			}
			const seen = withNotes(messages, session.shown);
			return seen === messages ? undefined : { messages: seen as unknown as typeof event.messages };
		}),
	);

	pi.on("agent_end", async (_event, ctx) => {
		safely(() => {
			const id = ctx.sessionManager.getSessionId();
			const session = sessions.get(id);
			if (!session) return;
			void post(id, session, true);
			session.notes = [];
			session.offered.clear();
			session.run = randomUUID();
		});
	});

	pi.on("session_shutdown", async (_event, ctx) => {
		safely(() => {
			const id = ctx.sessionManager.getSessionId();
			clearTimeout(sessions.get(id)?.timer);
			sessions.delete(id);
		});
	});
}
