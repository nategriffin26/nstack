/**
 * Ends a `wait` that only servers are left to hold. omp's `wait` blocks up to 30 minutes on every running job and
 * named service, and a preview server never settles: on Dec 21 2026 two workers sat 29 and 30 minutes after the
 * command they meant to wait for had already returned beside the `wait`. The fix belongs in omp's tools/wait.ts;
 * delete this file once the installed omp returns from such a wait by itself.
 *
 * While a `wait` is the only call open, its jobs' processes are sampled every SAMPLE_MS. When two samples in a row show
 * nothing but idle servers, the agent gets a message naming them, which ends the wait. A subagent, an eval cell, a
 * command that is not a server or a service with `notify` leaves the wait alone, and so does anything unreadable.
 * An agent that waits again straight away is let be: Dross's core judges long waits (command/worker-wait.ts there).
 */
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";

const run = promisify(execFile);
const SAMPLE_MS = 10_000;
/** CPU a server may use between samples and still be idle: timers and file watchers, 1% of a core. */
const IDLE_CPU_S = SAMPLE_MS / 100_000;

export interface Process {
	parent: number;
	/** CPU seconds used so far. */
	cpu: number;
	command: string;
}
/** Every process, and the TCP ports each one listens on. */
export interface Processes {
	all: Map<number, Process>;
	ports: Map<number, number[]>;
}

/**
 * The ports and CPU of the process trees under `roots` when they are only a server: something listens, and every other
 * process either belongs to a listener (vite's esbuild) or leads to one (npm, sh). A test runner beside the web server
 * it started is not.
 */
export function serverUnder(roots: readonly number[], { all, ports }: Processes): { ports: number[]; cpu: number } | undefined {
	const children = Map.groupBy(all.keys(), pid => all.get(pid)!.parent);
	const found = { ports: [] as number[], cpu: 0 };
	const cpuUnder = (pid: number): number => all.get(pid)!.cpu + (children.get(pid) ?? []).reduce((sum, child) => sum + cpuUnder(child), 0);
	const onlyServes = (pid: number): boolean => {
		const listening = ports.get(pid);
		if (listening) {
			found.ports.push(...listening);
			found.cpu += cpuUnder(pid);
			return true;
		}
		found.cpu += all.get(pid)!.cpu;
		const under = children.get(pid) ?? [];
		return under.length > 0 && under.every(onlyServes);
	};
	const live = roots.filter(pid => all.has(pid));
	return live.length > 0 && live.every(onlyServes) ? found : undefined;
}

/** `ps` CPU time, `[[days-]hours:]minutes:seconds`, in seconds. */
export function cpuSeconds(time: string): number {
	const [clock, days] = time.split("-").reverse();
	return Number(days ?? 0) * 86_400 + clock.split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
}

async function processes(): Promise<Processes> {
	const [ps, lsof] = await Promise.all([
		run("ps", ["-axo", "pid=,ppid=,time=,command="], { maxBuffer: 1 << 26 }),
		run("lsof", ["-nP", "-iTCP", "-sTCP:LISTEN", "-Fpn"], { maxBuffer: 1 << 26 }),
	]);
	const all = new Map<number, Process>();
	for (const line of ps.stdout.split("\n")) {
		const m = /^\s*(\d+)\s+(\d+)\s+(\S+)\s+(.*)$/.exec(line);
		if (m) all.set(Number(m[1]), { parent: Number(m[2]), cpu: cpuSeconds(m[3]) || 0, command: m[4] });
	}
	const ports = new Map<number, number[]>();
	let pid = 0;
	for (const line of lsof.stdout.split("\n")) {
		if (line.startsWith("p")) pid = Number(line.slice(1));
		const port = line.startsWith("n") ? Number(line.slice(line.lastIndexOf(":") + 1)) : 0;
		if (port) ports.set(pid, [...new Set([...(ports.get(pid) ?? []), port])]);
	}
	return { all, ports };
}

interface Held {
	name: string;
	roots: readonly number[];
}

/** The commands and services that hold this session's wait, given the names of the services it started. */
async function held(ctx: ExtensionContext, services: ReadonlySet<string>, { all }: Processes): Promise<Held[]> {
	const running = ctx.getAsyncJobSnapshot()?.running ?? [];
	// Only omp's own binary resolves this module, so a static import would keep the tests from loading the file.
	const { AsyncJobManager } = await import("@oh-my-pi/pi-coding-agent/async/job-manager");
	const jobs = running.map(({ id, startTime }) => {
		const found = AsyncJobManager.instance()?.getJob(id);
		// The manager is the process's first session's; another session's job can have the same id.
		const job = found?.startTime === startTime ? found : undefined;
		// omp's shell runs `sleep` and its other builtins itself, so `server & sleep 90; test` shows only the server's process.
		const alone = job?.origin === "shellChild" || job?.process?.trace?.()?.units.every(unit => unit.nodes.every(node => !node.live || (node.res !== "native" && node.res !== "intrinsic")));
		return { name: id, roots: (alone && job?.process?.pids()) || [] };
	});
	// The daemon runs each named service under a shell whose arguments hold its name.
	const shells = [...services].map(name => ({
		name,
		roots: [...all].filter(([, p]) => p.command.includes("__omp_worker_shell_process") && p.command.includes(`/${name}/shell.sh`)).map(([pid]) => pid),
	}));
	return [...jobs, ...shells.filter(service => service.roots.length > 0)];
}

export default function serverWait(pi: ExtensionAPI): void {
	const open = new Map<string, string>();
	/** Named services this session started. */
	const services = new Set<string>();
	/** Whether a command or service with `notify` was started: its output can end any wait, so none is cut short. */
	let notified = false;
	/** The servers this agent was just told about; any other call clears it. */
	let told = "";

	async function watch(waitId: string, ctx: ExtensionContext): Promise<void> {
		let before: { key: string; cpu: number } | undefined;
		while (open.has(waitId)) {
			const mayStop = open.size === 1 && !notified && (ctx.getAsyncJobSnapshot()?.running ?? []).every(job => job.type === "bash");
			const now = mayStop ? await processes() : undefined;
			const targets = now && (await held(ctx, services, now));
			const servers = targets?.map(target => ({ ...target, server: serverUnder(target.roots, now!) }));
			let sample: typeof before;
			if (servers?.length && servers.every(target => target.server)) {
				const key = servers.map(target => `${target.name}:${target.roots}`).join();
				if (key === told) return;
				sample = { key, cpu: servers.reduce((sum, target) => sum + target.server!.cpu, 0) };
				if (before?.key === key && sample.cpu - before.cpu <= IDLE_CPU_S && open.size === 1 && open.has(waitId)) {
					told = key;
					const list = servers.map(target => `\`${target.name}\` (port ${target.server!.ports.join(", ")})`).join(", ");
					pi.sendMessage(
						{
							customType: "nstack-server-wait",
							content:
								`nstack: this wait could not end. All that is still running is ${list}: a server, idle, that never exits. ` +
								"If you sent a command beside the wait, its result is already above. Go on with the work, or report if it is done. " +
								"Only if you expect a reply, or it does exit by itself, call `wait` again now.",
							display: true,
						},
						{ deliverAs: "steer" },
					);
					return;
				}
			}
			before = sample;
			await Bun.sleep(SAMPLE_MS);
		}
	}

	pi.on("tool_call", async event => {
		const { name, notify } = event.input as { name?: unknown; notify?: unknown };
		if (event.toolName !== "bash") return;
		if (typeof name === "string") services.add(name);
		if (notify) notified = true;
	});
	pi.on("tool_execution_start", async (event, ctx) => {
		open.set(event.toolCallId, event.toolName);
		if (event.toolName !== "wait") told = "";
		// Not awaited: omp runs the tool once its handlers return. A failed look leaves the wait as omp runs it.
		else void watch(event.toolCallId, ctx).catch(() => {});
	});
	pi.on("tool_execution_end", async event => {
		open.delete(event.toolCallId);
	});
	// No call outlives its turn; this also ends the watch when an abort dropped one.
	pi.on("turn_start", async () => open.clear());
	pi.on("session_shutdown", async () => open.clear());
}
