// Which process trees are only a server, and which waits the extension ends, on real processes.
//   bun test extensions/server-wait.test.ts
import { afterAll, describe, expect, mock, test } from "bun:test";
import serverWait, { cpuSeconds, type Processes, serverUnder } from "./server-wait.ts";

/** `[pid, parent, command, port?]` rows as a process table. */
function table(...rows: [number, number, string, number?][]): Processes {
	return {
		all: new Map(rows.map(([pid, parent, command]) => [pid, { parent, command, cpu: 1 }])),
		ports: new Map(rows.flatMap(([pid, , , port]) => (port ? [[pid, [port]] as [number, number[]]] : []))),
	};
}

describe("serverUnder", () => {
	test("a static server started with & is one", () => {
		expect(serverUnder([10], table([10, 1, "python3 -m http.server", 18791]))).toEqual({ ports: [18791], cpu: 1 });
	});

	test("so is a dev server under npm with a helper of its own, all of its CPU counted", () => {
		const dev = table([10, 1, "npm run dev"], [11, 10, "sh -c vite"], [12, 11, "node vite", 5173], [13, 12, "esbuild --service"]);
		expect(serverUnder([10], dev)).toEqual({ ports: [5173], cpu: 4 });
	});

	test("a test run that started its own web server is not", () => {
		const run = table([10, 1, "node playwright test"], [11, 10, "node serve.js", 3000], [12, 10, "chromium --headless"]);
		expect(serverUnder([10], run)).toBeUndefined();
	});

	test("a finite command is not, nor a server and a finite command in one job", () => {
		expect(serverUnder([10], table([10, 1, "npx tsx backfill.mts"]))).toBeUndefined();
		expect(serverUnder([10, 20], table([10, 1, "bun serve.ts", 18790], [20, 1, "sleep 600"]))).toBeUndefined();
	});

	test("a job whose processes are gone or unknown is not", () => {
		expect(serverUnder([], table())).toBeUndefined();
		expect(serverUnder([99], table([10, 1, "bun serve.ts", 18790]))).toBeUndefined();
	});
});

test("cpuSeconds reads ps clock times past a minute, an hour and a day", () => {
	expect(cpuSeconds("0:00.12")).toBeCloseTo(0.12);
	expect(cpuSeconds("219:05.50")).toBeCloseTo(13_145.5);
	expect(cpuSeconds("1-02:03:04")).toBeCloseTo(93_784);
});

/** omp's job manager, as far as the extension reads it. */
interface Job {
	id: string;
	type: "bash" | "task";
	startTime: number;
	origin: "shellChild";
	process?: { pids(): number[] };
}
const known = new Map<string, Job>();
mock.module("@oh-my-pi/pi-coding-agent/async/job-manager", () => ({ AsyncJobManager: { instance: () => ({ getJob: (id: string) => known.get(id) }) } }));

const children: { kill(): void }[] = [];
afterAll(() => children.forEach(child => child.kill()));
function job(id: string, command?: string[]): Job {
	const child = command && Bun.spawn(command, { stdout: "ignore", stderr: "ignore" });
	if (child) children.push(child);
	const made: Job = { id, type: child ? "bash" : "task", startTime: known.size, origin: "shellChild", ...(child ? { process: { pids: () => [child.pid] } } : {}) };
	known.set(id, made);
	return made;
}
const server = (id: string) => job(id, [process.execPath, "-e", "Bun.serve({ port: 0, hostname: '127.0.0.1', fetch: () => new Response() })"]);

/** One session of the extension: `fire` is omp's events, `sent` what the agent was told. */
function session(...running: Job[]) {
	const handlers = new Map<string, (event: object, ctx: object) => Promise<void>>();
	const sent: string[] = [];
	serverWait({
		on: (name: string, handler: (event: object, ctx: object) => Promise<void>) => handlers.set(name, handler),
		sendMessage: (message: { content: string }) => sent.push(message.content),
	} as never);
	const ctx = { getAsyncJobSnapshot: () => ({ running }) };
	return { sent, fire: (name: string, event: object = {}) => handlers.get(name)!(event, ctx) };
}

// Real time: the extension compares the CPU real processes used between two samples 10 s apart, which a fake clock
// cannot advance. On a busy Mac a server's own start can fall between the first two, and the third decides. Every session runs at
// once and is read a second after the wait only a server holds has ended.
test("ends a wait only servers hold, once, and no other", async () => {
	const only = session(server("only"));
	const beside = session(server("beside"));
	const task = session(server("with-task"), job("Builder"));
	const finite = session(server("with-finite"), job("finite", ["sleep", "60"]));
	const notifying = session(server("notifying"));
	const over = session(server("over"));

	await notifying.fire("tool_call", { toolName: "bash", input: { command: "serve", notify: "ERROR" } });
	await beside.fire("tool_execution_start", { toolCallId: "b", toolName: "bash" });
	for (const each of [only, beside, task, finite, notifying, over]) await each.fire("tool_execution_start", { toolCallId: "w", toolName: "wait" });
	await over.fire("tool_execution_end", { toolCallId: "w" });
	for (const until = Date.now() + 40_000; !only.sent.length && Date.now() < until; ) await Bun.sleep(100);
	await Bun.sleep(1_000);

	expect(only.sent).toEqual([expect.stringContaining("`only` (port ")]);
	// Its command still runs beside the wait.
	expect(beside.sent).toEqual([]);
	for (const each of [task, finite, notifying, over]) expect(each.sent).toEqual([]);

	await beside.fire("tool_execution_end", { toolCallId: "b" });
	// The agent insists: the same wait straight after is let be.
	await only.fire("tool_execution_end", { toolCallId: "w" });
	await only.fire("tool_execution_start", { toolCallId: "w2", toolName: "wait" });
	await Bun.sleep(24_000);
	expect(beside.sent).toHaveLength(1);
	expect(only.sent).toHaveLength(1);
	for (const each of [only, beside, task, finite, notifying]) await each.fire("session_shutdown");
}, 90_000);
