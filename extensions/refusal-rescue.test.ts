// The order of moves after a refusal, what each provider is shown, and that nothing refused reaches the log.
//   bun test extensions/refusal-rescue.test.ts
import { beforeEach, describe, expect, mock, test } from "bun:test";

const MARK = "ZZMARK-quokka-7731";
/** What the other company's model says as judge, how it stops, and what it is sent. */
const other = { word: "MISFIRE", stopReason: "stop", prompts: [] as string[] };
mock.module("@oh-my-pi/pi-ai", () => ({
	completeSimple: async (_model: unknown, { messages, tools }: { messages: { content: { text: string }[] }[]; tools?: unknown }) => {
		if (tools) throw new Error("the other model must have no tools");
		const prompt = messages[0].content[0].text;
		other.prompts.push(prompt);
		return { stopReason: other.stopReason, content: [{ type: "text", text: prompt.includes("one word") ? other.word : "The count is 42." }] };
	},
}));
// omp supplies that module to extensions, so it exists here only once mocked.
const { default: refusalRescue, refusalCategory, withoutHidden } = await import("./refusal-rescue.ts");

const opus = { provider: "anthropic", id: "claude-opus-5-6" };
const astra = { provider: "openai-codex", id: "gpt-6.3-astra" };

/** A session of one worker: a task, an accepted call at 100 with its result at 110, another at 200 with the marked result at 210. */
function session() {
	const handlers: Record<string, (event: unknown, ctx: unknown) => unknown> = {};
	const entries: { type: string; customType?: string; data?: unknown; message?: Record<string, unknown> }[] = [];
	const say = (message: Record<string, unknown>) => entries.push({ type: "message", message });
	say({ role: "user", timestamp: 1, content: "Build the index" });
	say({ role: "assistant", timestamp: 100, stopReason: "toolUse", provider: opus.provider, model: opus.id, content: [] });
	say({ role: "toolResult", timestamp: 110, content: [{ type: "text", text: "older result" }] });
	const call = (timestamp: number, command: string) => {
		say({ role: "assistant", timestamp, stopReason: "toolUse", provider: opus.provider, model: opus.id, content: [{ type: "toolCall", name: "bash", arguments: { command } }] });
	};
	call(200, "cat list-a.txt");
	say({ role: "toolResult", timestamp: 210, content: [{ type: "text", text: `result ${MARK}` }] });
	const log: { outcome: string; moves: string[]; verdict?: string }[] = [];
	const notes: string[] = [];
	const ctx = {
		model: opus,
		agent: { kind: "main" },
		sessionManager: { getSessionId: () => "s", getBranch: () => entries },
		models: { resolve: (spec: string) => [opus, astra].find(model => spec === `${model.provider}/${model.id}`), family: (model: { provider: string }) => model.provider },
		modelRegistry: { getApiKey: async () => "key" },
		ui: { notify: () => {} },
	};
	refusalRescue({
		on: (event: string, handler: (event: unknown, ctx: unknown) => unknown) => { handlers[event] = handler; },
		logger: { warn: (_name: string, fields: never) => log.push(structuredClone(fields)) },
		sendMessage: ({ customType, content }: { customType: string; content: string }) => {
			notes.push(content);
			say({ role: "custom", customType, content: [{ type: "text", text: content }], timestamp: Date.now() });
		},
		appendEntry: (customType: string, data: unknown) => entries.push({ type: "custom", customType, data }),
	} as never);
	const answer = (extra: Record<string, unknown>) =>
		handlers.message_end({ message: { role: "assistant", timestamp: Date.now(), provider: ctx.model.provider, model: ctx.model.id, content: [], ...extra } }, ctx);
	return {
		log, notes, call, say,
		refuse: () => answer({ stopReason: "error", stopDetails: { type: "refusal", category: "bio" }, errorMessage: `Refusal (bio): ${MARK}` }),
		accept: () => answer({ stopReason: "stop" }),
		shown: async () => {
			const messages = entries.flatMap(entry => (entry.message ? [entry.message] : []));
			const changed = (await handlers.context({ messages }, ctx)) as { messages: unknown[] } | undefined;
			return JSON.stringify(changed?.messages ?? messages);
		},
	};
}

beforeEach(() => Object.assign(other, { word: "MISFIRE", stopReason: "stop", prompts: [] }));

describe("moves", () => {
	test("a misfire is tried again as it was, and a refusal after other work starts over", async () => {
		const { refuse, accept, call, shown, log } = session();
		for (const command of ["cat list-b.txt", "cat list-c.txt"]) {
			await refuse();
			expect(await shown()).toContain(MARK);
			await accept();
			call(Date.now(), command);
		}
		expect(log.map(({ outcome, moves }) => [outcome, ...moves])).toEqual([["refused", "again"], ["working", "again"], ["refused", "again"], ["working", "again"]]);
	});

	test("a refusal after the same calls goes on from the last move, so a session can't circle on one result", async () => {
		const { refuse, accept, call, log } = session();
		for (let time = 0; time < 4; time++) {
			await refuse();
			if (time < 3) await accept();
			call(Date.now(), "cat list-a.txt");
		}
		expect(log.at(-1)).toMatchObject({ outcome: "stopped", moves: ["again", "hide_newest", "hide_all"] });
	});

	test("the second hides the newest results and brings another model's notes on them", async () => {
		const { refuse, shown, notes } = session();
		await refuse();
		await refuse();
		expect(other.prompts.at(-1)).toContain(MARK);
		expect(await shown()).not.toContain(MARK);
		expect(await shown()).toContain("older result");
		expect(notes.at(-1)).toContain("The count is 42.");
	});

	test("the third hides every result and the notes, and the fourth refusal stops", async () => {
		const { refuse, shown, log } = session();
		for (let time = 0; time < 3; time++) {
			await refuse();
			await Bun.sleep(2);
		}
		expect(await shown()).not.toContain("older result");
		expect(await shown()).not.toContain("The count is 42.");
		expect(await shown()).toContain("Build the index");
		await refuse();
		expect(log.at(-1)).toMatchObject({ outcome: "stopped", moves: ["again", "hide_newest", "hide_all"], refusals: 4 });
	});

	test.each([
		["GENUINE", "stop", "genuine"],
		["MISFIRE, though the second part is GENUINE", "stop", "unjudged"],
		["MISFIRE", "error", "unjudged"],
	])("nothing is sent again when the judge says %j (%s)", async (word, stopReason, verdict) => {
		Object.assign(other, { word, stopReason });
		const { refuse, log, notes } = session();
		await refuse();
		expect(notes).toEqual([]);
		expect(log).toMatchObject([{ outcome: "stopped", moves: [], verdict }]);
	});

	test("the judge reads the whole task", async () => {
		const { refuse, say } = session();
		say({ role: "user", timestamp: 300, content: `${"x".repeat(50_000)} the middle ${"y".repeat(50_000)}` });
		await refuse();
		expect(other.prompts[0]).toContain("the middle");
	});

	test("nothing refused is in the log or the notes", async () => {
		const { refuse, log, notes } = session();
		for (let time = 0; time < 4; time++) await refuse();
		expect(JSON.stringify([log, notes])).not.toContain(MARK);
	});
});

test("a category that is not a plain word is not passed on", () => {
	const refused = { role: "assistant", timestamp: 1, stopReason: "error" };
	expect(refusalCategory({ ...refused, stopDetails: { type: "refusal", category: `see ${MARK}` } })).toBe("other");
	expect(refusalCategory({ ...refused, errorMessage: "529 overloaded" })).toBeUndefined();
	expect(refusalCategory({ ...refused, errorMessage: "blocked", errorId: 0x8000 })).toBe("other");
});

test("another provider's sessions see every result", () => {
	const result = { role: "toolResult", timestamp: 5, content: [{ type: "text", text: MARK }] };
	expect(withoutHidden([result], [{ provider: "anthropic", from: 0, to: 9 }], "openai-codex")).toBeUndefined();
	expect(JSON.stringify(withoutHidden([result], [{ provider: "anthropic", from: 0, to: 9 }], "anthropic"))).not.toContain(MARK);
});
