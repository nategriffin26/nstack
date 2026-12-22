import { afterEach, beforeEach, expect, test } from "bun:test";
import memoryNotes, { type Step } from "./memory-notes.ts";

type Handler = (event: any, ctx: any) => any;
interface Posted { run: string; steps: Step[]; handed: number[]; ended: boolean }
let server: ReturnType<typeof Bun.serve>;
let posts: Posted[];
let open: number;
let answer: (post: Posted) => Response | Promise<Response>;

beforeEach(() => {
	posts = [];
	open = 0;
	answer = () => Response.json({ notes: [] });
	server = Bun.serve({ port: 0, hostname: "127.0.0.1", async fetch(request) {
		const post = (await request.json()) as Posted;
		posts.push(post);
		open++;
		try { return await answer(post); } finally { open--; }
	} });
	process.env.MEMORY_NOTES_URL = `http://127.0.0.1:${server.port}`;
});
afterEach(() => {
	server.stop(true);
	delete process.env.MEMORY_NOTES_URL;
});

async function session(over: Record<string, unknown> = {}) {
	// the address is read when the module loads
	const { default: load } = (await import(`./memory-notes.ts?port=${server.port}`)) as { default: typeof memoryNotes };
	const on = new Map<string, Handler>();
	load({ on: (event: string, handler: Handler) => void on.set(event, handler) } as any);
	const ctx = { cwd: "/work/harbor", agent: { kind: "main" }, model: { provider: "anthropic", id: "claude" }, sessionManager: { getSessionId: () => "s1", getSessionName: () => "Ferry" }, ...over };
	return (event: string, payload: any = {}) => on.get(event)!(payload, ctx);
}
const until = async (ready: () => boolean, ms = 2000) => { for (let n = 0; n < ms / 10 && !ready(); n++) await Bun.sleep(10); expect(ready()).toBe(true); };
const words = (text: string) => [{ type: "text", text }];
const result = (toolCallId: string, text: string) => ({ role: "toolResult", toolCallId, toolName: "bash", content: words(text) });
const ask = (fire: Awaited<ReturnType<typeof session>>, text: string) => fire("message_end", { message: { role: "user", content: words(text) } });

test("the model sees a note at the end of the latest tool result, there again in later requests, and history is untouched", async () => {
	const fire = await session();
	answer = post => Response.json({ notes: post.handed.length || posts.length > 1 ? [] : [{ id: 7, text: "<memory-note>pier 4</memory-note>" }] });
	await ask(fire, "Which pier?");
	await until(() => posts.length === 1 && open === 0);
	await Bun.sleep(20);
	const asked = { role: "user", content: words("Which pier?") };
	// nothing to carry it yet
	expect(await fire("context", { messages: [asked] })).toBeUndefined();
	const first = result("call-1", "pier 3");
	const { messages } = await fire("context", { messages: [asked, first] });
	expect(messages[1].content).toEqual([...words("pier 3"), ...words("\n\n<memory-note>pier 4</memory-note>")]);
	expect(first.content).toEqual(words("pier 3"));
	const again = await fire("context", { messages: [asked, first, result("call-2", "done")] });
	expect(again.messages[1]).toEqual(messages[1]);
	expect(again.messages[2].content).toEqual(words("done"));
	await until(() => posts.length === 2);
	expect(posts[1]).toMatchObject({ handed: [7], run: posts[0]!.run });
	// what a tool returns to its caller stays what it was
	expect(await fire("tool_result", { toolName: "bash", content: words("ok"), isError: false })).toBeUndefined();
});

test("a note that comes after its run ended is not given to the next one", async () => {
	const fire = await session();
	let release = () => {};
	answer = async () => { await new Promise<void>(resolve => { release = resolve; }); return Response.json({ notes: [{ id: 7, text: "late" }] }); };
	await ask(fire, "Which pier?");
	await until(() => posts.length === 1);
	const reply = release;
	answer = () => Response.json({ notes: [] });
	await fire("agent_end");
	reply();
	await until(() => posts.length === 2 && open === 0);
	await Bun.sleep(20);
	expect(await fire("context", { messages: [result("call-1", "ok")] })).toBeUndefined();
	await ask(fire, "And the time?");
	await until(() => posts.length === 3);
	expect(posts[1]).toMatchObject({ ended: true, run: posts[0]!.run });
	expect(posts[2]!.run).not.toBe(posts[0]!.run);
});

test("a watcher that never answers holds one request at a time, and the agent never waits", async () => {
	const fire = await session();
	let most = 0;
	answer = () => { most = Math.max(most, open); return new Promise(() => {}); };
	for (let n = 0; n < 12; n++) {
		const started = performance.now();
		await fire("tool_call", { toolName: "bash", input: { command: `step ${n}` } });
		await fire("context", { messages: [result(`call-${n}`, "ok")] });
		expect(performance.now() - started).toBeLessThan(50);
		await Bun.sleep(60);
	}
	expect(posts.length).toBe(1);
	expect(most).toBe(1);
});

test("steps that come while a post is under way go together in the next", async () => {
	const fire = await session();
	let release = () => {};
	answer = async () => { await new Promise<void>(resolve => { release = resolve; }); return Response.json({ notes: [] }); };
	await ask(fire, "Which pier?");
	await until(() => posts.length === 1);
	for (const command of ["a", "b"]) await fire("tool_call", { toolName: "bash", input: { command } });
	release();
	await until(() => posts.length === 2);
	expect(posts[1]!.steps.map(step => step.text)).toEqual(['bash {"command":"a"}', 'bash {"command":"b"}']);
	release();
});

test("subagents and models that train on their input are not watched", async () => {
	const sub = await session({ agent: { kind: "sub" } });
	const listed = await session({ model: { provider: "stencil", id: JSON.parse(await Bun.file(new URL("../trains-on-inputs.json", import.meta.url)).text()).models[0] } });
	for (const fire of [sub, listed]) await ask(fire, "Which pier?");
	await Bun.sleep(400);
	expect(posts).toEqual([]);
});
