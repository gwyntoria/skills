// Preview: pi --no-session --no-extensions -e ./scripts/statusline/pi/matrix.ts
import { closeSync, fstatSync, openSync, readSync } from "node:fs";
import { homedir, hostname, tmpdir, userInfo } from "node:os";
import { dirname, join, resolve, sep } from "node:path";
import { stripVTControlCharacters } from "node:util";
import { VERSION, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

type RGB = readonly [number, number, number];

const colors = {
	border: [76, 86, 108], header: [138, 156, 196], text: [218, 224, 240],
	bright: [245, 248, 255], muted: [130, 140, 165], subtle: [104, 114, 138],
	track: [66, 74, 92], green: [126, 214, 152], yellow: [242, 200, 106],
	red: [244, 114, 134], peach: [250, 162, 100], blue: [126, 178, 255], sky: [112, 214, 226],
} as const;

const reset = "\x1b[0m";
const fg = (color: RGB) => `\x1b[38;2;${color.join(";")}m`;
const bg = (color: RGB) => `\x1b[48;2;${color.join(";")}m`;
const paint = (color: RGB, text: string, bold = false) => fg(color) + (bold ? "\x1b[1m" : "") + text + reset;
const label = (text: string) => stripVTControlCharacters(text).replace(/\p{Cc}/gu, " ");

const states = {
	idle: [colors.green, "○ idle"],
	work: [colors.yellow, "● work"],
	tool: [colors.peach, "● tool"],
	confirm: [colors.red, "▲ confirm"],
	wait: [colors.red, "▲ wait"],
} as const;

const maxBadge: readonly [fg: RGB, bg: RGB] = [[240, 204, 255], [61, 33, 89]];
const maxRamp: readonly RGB[] = [
	[158, 114, 245], [188, 154, 252], [212, 174, 255], [231, 206, 255], [247, 242, 255],
];

const efforts: Record<string, [string, number, RGB]> = {
	off: ["Off", 0, colors.muted], minimal: ["Min", 1, [150, 162, 188]],
	low: ["Low", 2, colors.sky], medium: ["Med", 3, colors.yellow],
	high: ["High", 4, [250, 148, 84]], xhigh: ["XHigh", 5, colors.red],
};

function effortMeter(level?: string): string {
	if (!level) return "";
	if (level === "max") {
		const [text, surface] = maxBadge;
		const badge = bg(surface) + fg(text) + "\x1b[1m Max " + reset;
		const bars = maxRamp.map(color => fg(color) + "▰").join("") + reset;
		return "  " + badge + " " + bars;
	}
	if (!efforts[level]) return "";
	const [name, filled, color] = efforts[level];
	return "  " + paint(color, name + " " + "▰".repeat(filled)) + paint(colors.track, "▱".repeat(5 - filled));
}

function formatDir(cwd: string): string {
	const home = homedir();
	const display = cwd === home || cwd.startsWith(home + sep) ? `~${cwd.slice(home.length)}` : cwd;
	const parts = display.split(sep).filter(Boolean);
	const prefix = display.startsWith(`~${sep}`) ? `~${sep}` : sep;
	return label(parts.length <= 3 ? display : `${prefix}…${sep}${parts.slice(-2).join(sep)}`);
}

function formatGit(stdout: string): string {
	let branch = "HEAD";
	let oid = "";
	let staged = 0, modified = 0, untracked = 0, ahead = 0, behind = 0;
	for (const line of stdout.split("\n")) {
		if (line.startsWith("# branch.head ")) branch = line.slice(14).trim();
		else if (line.startsWith("# branch.oid ")) oid = line.slice(13).trim();
		else if (line.startsWith("# branch.ab ")) {
			const counts = /^# branch\.ab \+(\d+) -(\d+)/.exec(line);
			if (counts) [ahead, behind] = [Number(counts[1]), Number(counts[2])];
		} else if (line.startsWith("1 ") || line.startsWith("2 ")) {
			if (line[2] !== ".") staged++;
			if (line[3] !== ".") modified++;
		} else if (line.startsWith("u ")) modified++;
		else if (line.startsWith("? ")) untracked++;
	}
	if (branch === "(detached)") branch = `@${oid && oid !== "(initial)" ? oid.slice(0, 7) : "HEAD"}`;
	const counts: [number, string, RGB][] = [
		[staged, "+", colors.green], [modified, "~", colors.yellow], [untracked, "?", colors.red],
		[ahead, "↑", colors.sky], [behind, "↓", colors.peach],
	];
	const details = counts.filter(([count]) => count > 0)
		.map(([count, icon, color]) => ` ${fg(color)}${icon}${count}`).join("");
	return paint(colors.green, `⎇ ${label(branch)}`) + (details ? " " + details + reset : "");
}

function scaleTokens(count: number): string {
	if (count >= 1_000_000) return `${(Math.floor(count / 100_000) / 10).toFixed(1)}M`;
	if (count >= 1_000) return `${(Math.floor(count / 100) / 10).toFixed(1)}K`;
	return String(count);
}

function formatCost(cost: number): string {
	return `$${(Number.isFinite(cost) && cost > 0 ? cost : 0).toFixed(3)}`;
}

function isUsingSubscription(ctx: ExtensionContext): boolean {
	const { model } = ctx;
	if (!model) return false;
	return model.provider === "kimi-coding"
		|| (ctx.modelRegistry.isUsingOAuth(model)
			&& ctx.modelRegistry.getProvider(model.provider)?.auth.oauth?.isSubscription === true);
}

const OPENAI_BILLING = "matrix:openai-subscription";

type Quota = { label: "5h" | "7d"; remaining: number; reset: number };

function codexWindows(body: unknown): Quota[] {
	if (!isRecord(body) || !isRecord(body.rate_limit)) return [];
	const windows: Quota[] = [];
	for (const w of [body.rate_limit.primary_window, body.rate_limit.secondary_window]) {
		if (!isRecord(w)) continue;
		const label = w.limit_window_seconds === 18000 ? "5h" : w.limit_window_seconds === 604800 ? "7d" : undefined;
		const used = w.used_percent;
		if (!label || typeof used !== "number" || !Number.isFinite(used) || used < 0 || used > 100) continue;
		if (typeof w.reset_at !== "number" || !Number.isFinite(w.reset_at)) continue;
		windows.push({ label, remaining: Math.floor(100 - used), reset: w.reset_at * 1000 });
	}
	return windows.sort((a, b) => a.label.localeCompare(b.label));
}

function quotaText(q: Quota, now: number, countdown: boolean) {
	const color = q.remaining > 50 ? colors.green : q.remaining >= 20 ? colors.yellow : colors.red;
	const minutes = Math.ceil((q.reset - now) / 60000);
	const hours = Math.floor(minutes / 60);
	const time = hours >= 24 ? `${Math.floor(hours / 24)}d${hours % 24}h` : hours ? `${hours}h${minutes % 60}m` : `${minutes}m`;
	return paint(colors.subtle, q.label + " ") + paint(color, `${q.remaining}%`, true)
		+ (countdown ? paint(colors.muted, " " + time) : "");
}

const MAX_JSON_BYTES = 2 * 1024 * 1024;
const SAFE_RUN_ID = /^[A-Za-z0-9._-]+$/;
const SUBAGENT_EVENTS = ["subagent:async-complete", "subagent:foreground-complete", "subagent:jobs-changed"] as const;

type UnknownRecord = Record<string, unknown>;
type SubagentDetails = {
	mode: string;
	runId?: string;
	asyncId?: string;
	results: unknown[];
	completions?: unknown[];
};

function isRecord(value: unknown): value is UnknownRecord {
	return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readJsonFile(filePath: string): UnknownRecord | undefined {
	let fd: number | undefined;
	try {
		fd = openSync(filePath, "r");
		const stat = fstatSync(fd);
		if (!stat.isFile() || stat.size > MAX_JSON_BYTES) return undefined;
		const buf = Buffer.allocUnsafe(stat.size);
		let offset = 0;
		while (offset < buf.length) {
			const n = readSync(fd, buf, offset, buf.length - offset, null);
			if (n <= 0) return undefined;
			offset += n;
		}
		const parsed: unknown = JSON.parse(buf.toString("utf-8"));
		return isRecord(parsed) ? parsed : undefined;
	} catch {
		return undefined;
	} finally {
		if (fd !== undefined) closeSync(fd);
	}
}

function parseUsageCost(value: unknown): { cost: number; hasValue: boolean } | undefined {
	if (!isRecord(value)) return undefined;
	const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : 0);
	const rawCost = isRecord(value.cost) ? value.cost.total : value.cost;
	const cost = num(rawCost);
	const hasValue = cost > 0 || num(value.input) > 0 || num(value.output) > 0
		|| num(value.cacheRead) > 0 || num(value.cacheWrite) > 0 || num(value.turns) > 0;
	return { cost, hasValue };
}

function isSubagentDetails(value: unknown): value is SubagentDetails {
	return isRecord(value) && typeof value.mode === "string" && Array.isArray(value.results);
}

function extractSubagentDetails(entry: unknown): { details: SubagentDetails; alreadyAccounted: boolean } | undefined {
	if (!isRecord(entry)) return undefined;
	if (entry.type === "custom_message" && entry.customType === "subagent-slash-result") {
		const details = isRecord(entry.details) && isRecord(entry.details.result) ? entry.details.result.details : undefined;
		return isSubagentDetails(details) ? { details, alreadyAccounted: false } : undefined;
	}
	if (entry.type === "message" && isRecord(entry.message) && entry.message.role === "toolResult") {
		const { toolName, details } = entry.message;
		if (!isSubagentDetails(details)) return undefined;
		if (toolName === "subagent" || toolName === "subagent_wait"
			|| "asyncId" in details || "completions" in details || "runId" in details) {
			return { details, alreadyAccounted: Boolean(entry.message.usage) };
		}
	}
	return undefined;
}

function extractAccountedUsageRunId(entry: unknown): string | undefined {
	if (!isRecord(entry) || entry.type !== "usage" || entry.kind !== "subagent") return undefined;
	if (!parseUsageCost(entry.usage)?.hasValue || typeof entry.note !== "string") return undefined;
	const parts = entry.note.trim().split(/\s+/);
	const runId = parts.length >= 2 ? parts[parts.length - 1] : parts[0];
	return runId && SAFE_RUN_ID.test(runId) ? runId : undefined;
}

function extractNotifiedAsyncRuns(entry: unknown): { runId: string; workflow: boolean }[] {
	if (!isRecord(entry) || entry.type !== "custom_message" || entry.customType !== "subagent-notify") return [];
	const runs = isRecord(entry.details) && Array.isArray(entry.details.runs) ? entry.details.runs : [];
	const out: { runId: string; workflow: boolean }[] = [];
	for (const run of runs) {
		if (isRecord(run) && typeof run.runId === "string" && run.source !== "foreground") {
			out.push({ runId: run.runId, workflow: run.workflowRunId === run.runId });
		}
	}
	return out;
}

function subagentTempRoot(): string {
	const configured = process.env.PI_SUBAGENTS_TEMP_ROOT?.trim();
	if (configured) return resolve(configured);
	const sanitize = (s: string) => s.trim().replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "unknown";
	let scope = "shared";
	if (typeof process.getuid === "function") {
		scope = `uid-${process.getuid()}`;
	} else {
		let user = process.env.USERNAME || process.env.USER || process.env.LOGNAME || "";
		if (!user) {
			try { user = userInfo().username; } catch { /* ignore */ }
		}
		if (user) scope = `user-${sanitize(user)}`;
		else {
			const home = process.env.USERPROFILE || process.env.HOME || homedir();
			if (home) scope = `home-${sanitize(home)}`;
		}
	}
	return join(tmpdir(), `pi-subagents-${scope}`);
}

function subscriptionCost(provider: unknown, openaiSubscription: boolean) {
	return provider === "openai-codex" || (provider === "openai" && openaiSubscription);
}

function childUsage(item: UnknownRecord, openaiSubscription: boolean) {
	const usage = parseUsageCost(item.usage);
	const provider = item.provider ?? (typeof item.model === "string" ? item.model.split("/")[0] : undefined);
	if (usage && subscriptionCost(provider, openaiSubscription)) usage.cost = 0;
	return usage;
}

function readMetadataUsage(
	openaiSubscription: boolean,
	artifactsDirs: Iterable<string>,
	runId: string,
	agent: string,
	indexes: (number | undefined)[] = [0, undefined],
): { cost: number; hasValue: boolean } | undefined {
	if (!SAFE_RUN_ID.test(runId)) return undefined;
	const safeAgent = agent.replace(/[^\w.-]/g, "_");
	for (const dir of artifactsDirs) {
		for (const index of indexes) {
			const suffix = index !== undefined ? `_${index}` : "";
			const meta = readJsonFile(join(dir, `${runId}_${safeAgent}${suffix}_meta.json`));
			if (!meta || meta.runId !== runId || meta.agent !== agent) continue;
			const parsed = childUsage(meta, openaiSubscription);
			if (parsed?.hasValue) return parsed;
		}
	}
	return undefined;
}

function collectSubagentCost(ctx: ExtensionContext, entries: ReturnType<ExtensionContext["sessionManager"]["getEntries"]>, openaiSubscription: boolean) {
	let cost = 0;
	let hasPendingAsync = false;
	const seen = new Set<string>();
	const workflowRunIds = new Set<string>();
	const asyncRunIds = new Set<string>();
	const completedRunIds = new Set<string>();

	const addChild = (usage: { cost: number; hasValue: boolean } | undefined, identity?: string): boolean => {
		if (!usage?.hasValue) return false;
		if (identity) {
			if (seen.has(identity)) return true;
			seen.add(identity);
		}
		cost += usage.cost;
		return true;
	};
	const resultIdentity = (r: UnknownRecord, fallbackRunId?: string) =>
		typeof r.runId === "string" && r.runId ? `run:${r.runId}`
			: typeof fallbackRunId === "string" && fallbackRunId ? `run:${fallbackRunId}`
				: typeof r.sessionFile === "string" && r.sessionFile ? `session:${r.sessionFile}` : undefined;

	for (const entry of entries) {
		const accountedRunId = extractAccountedUsageRunId(entry);
		if (accountedRunId) seen.add(`run:${accountedRunId}`);
	}

	for (const entry of entries) {
		if (entry.type === "custom" && entry.customType === OPENAI_BILLING && typeof entry.data === "boolean") openaiSubscription = entry.data;
		for (const run of extractNotifiedAsyncRuns(entry)) {
			(run.workflow ? workflowRunIds : asyncRunIds).add(run.runId);
		}
		const extracted = extractSubagentDetails(entry);
		if (!extracted) continue;
		const { details, alreadyAccounted } = extracted;
		if (details.mode === "workflow" && typeof details.runId === "string" && details.asyncId) {
			workflowRunIds.add(details.runId);
		} else if (typeof details.asyncId === "string" && details.results.length === 0) {
			asyncRunIds.add(details.asyncId);
		}
		const singleFallbackRunId = details.results.length === 1 ? details.runId : undefined;
		for (const item of details.results) {
			if (!isRecord(item)) continue;
			const identity = resultIdentity(item, singleFallbackRunId);
			if (alreadyAccounted) {
				if (identity) seen.add(identity);
			} else {
				addChild(childUsage(item, openaiSubscription), identity);
			}
		}
		if (Array.isArray(details.completions)) {
			for (const completion of details.completions) {
				if (!isRecord(completion)) continue;
				if (typeof completion.runId === "string") {
					if (completion.mode === "workflow") workflowRunIds.add(completion.runId);
					completedRunIds.add(completion.runId);
				}
				if (Array.isArray(completion.results)) {
					const completionFallbackRunId = completion.results.length === 1 && typeof completion.runId === "string" ? completion.runId : undefined;
					for (const item of completion.results) {
						if (!isRecord(item)) continue;
						const identity = resultIdentity(item, completionFallbackRunId);
						if (alreadyAccounted) {
							if (identity) seen.add(identity);
						} else {
							addChild(childUsage(item, openaiSubscription), identity);
						}
					}
				}
			}
		}
	}

	if (workflowRunIds.size === 0 && asyncRunIds.size === 0) {
		return { cost, hasPendingAsync };
	}

	const tempRoot = subagentTempRoot();
	const asyncRoot = join(tempRoot, "async-subagent-runs");
	const artifactsDirs = new Set<string>();
	let sessionFile: string | undefined;
	try { sessionFile = ctx.sessionManager.getSessionFile(); } catch { /* ignore */ }
	if (sessionFile) artifactsDirs.add(join(dirname(sessionFile), "subagent-artifacts"));
	const addProjectArtifacts = (dir: unknown) => {
		if (typeof dir === "string" && dir) artifactsDirs.add(join(dir, ".pi", "subagents", "artifacts"));
	};
	addProjectArtifacts(ctx.cwd);
	artifactsDirs.add(join(tempRoot, "artifacts"));

	for (const workflowRunId of workflowRunIds) {
		if (!SAFE_RUN_ID.test(workflowRunId)) continue;
		const status = readJsonFile(join(asyncRoot, workflowRunId, "status.json"));
		addProjectArtifacts(status?.cwd);
		const receipt = readJsonFile(join(asyncRoot, workflowRunId, "workflow-receipt.json"));
		if (!receipt || receipt.workflowRunId !== workflowRunId || !isRecord(receipt.entries)) {
			hasPendingAsync = true;
			continue;
		}
		const summaryChildren = new Map<string, UnknownRecord>();
		if (isRecord(receipt.workflowChildren) && Array.isArray(receipt.workflowChildren.children)) {
			for (const child of receipt.workflowChildren.children) {
				if (isRecord(child) && typeof child.childId === "string") summaryChildren.set(child.childId, child);
			}
		}
		const refs = new Map<string, string | undefined>();
		const addRef = (runId: unknown, agent: unknown) => {
			if (typeof runId !== "string" || !runId) return;
			const name = typeof agent === "string" && agent ? agent : undefined;
			if (!refs.has(runId) || (!refs.get(runId) && name)) refs.set(runId, name);
		};
		for (const [key, item] of Object.entries(receipt.entries)) {
			if (!isRecord(item)) continue;
			const summaryChild = summaryChildren.get(key);
			const cont = isRecord(item.continuation) && Array.isArray(item.continuation.runIds) ? item.continuation.runIds : [];
			const runIds = cont.length ? cont : item.latestRunId ? [item.latestRunId] : summaryChild?.runId ? [summaryChild.runId] : [];
			const agent = item.agent ?? summaryChild?.agent;
			for (const runId of runIds) addRef(runId, agent);
		}
		for (const [childId, child] of summaryChildren) {
			if (!Object.hasOwn(receipt.entries, childId)) addRef(child.runId, child.agent);
		}
		for (const [runId, agent] of refs) {
			if (seen.has(`run:${runId}`)) continue;
			if (!agent || !addChild(readMetadataUsage(openaiSubscription, artifactsDirs, runId, agent), `run:${runId}`)) {
				hasPendingAsync = true;
			}
		}
	}

	for (const asyncRunId of asyncRunIds) {
		if (completedRunIds.has(asyncRunId) || !SAFE_RUN_ID.test(asyncRunId)) continue;
		const status = readJsonFile(join(asyncRoot, asyncRunId, "status.json"));
		const steps = status && Array.isArray(status.steps) ? status.steps : undefined;
		if (!steps?.length) {
			hasPendingAsync = true;
			continue;
		}
		addProjectArtifacts(status?.cwd);
		steps.forEach((step, index) => {
			if (!isRecord(step) || typeof step.agent !== "string") {
				hasPendingAsync = true;
				return;
			}
			const flatIndex = steps.length > 1 ? index : undefined;
			const identity = flatIndex === undefined ? `run:${asyncRunId}` : `run:${asyncRunId}:${flatIndex}`;
			if (seen.has(identity)) return;
			const usage = readMetadataUsage(openaiSubscription, artifactsDirs, asyncRunId, step.agent, flatIndex === undefined ? [undefined, 0] : [flatIndex]);
			const resolved = addChild(usage, identity);
			if (!resolved || step.status === "pending" || step.status === "running") hasPendingAsync = true;
		});
	}

	return { cost, hasPendingAsync };
}

function sessionMetrics(ctx: ExtensionContext) {
	const entries = ctx.sessionManager.getEntries();
	let input = 0, output = 0, cost = 0;
	// Older sessions lack billing markers. Use the first known mode, then the configured login.
	const first = entries.find(e => e.type === "custom" && e.customType === OPENAI_BILLING);
	const openai = ctx.model?.provider === "openai" ? ctx.model : ctx.modelRegistry.getAll().find(m => m.provider === "openai");
	const initial = first?.type === "custom" && typeof first.data === "boolean" ? first.data
		: Boolean(openai && ctx.modelRegistry.isUsingOAuth(openai));
	let openaiSubscription = initial;
	let provider = ctx.model?.provider;
	for (const entry of entries) {
		if (entry.type === "custom" && entry.customType === OPENAI_BILLING && typeof entry.data === "boolean") openaiSubscription = entry.data;
		if (entry.type === "model_change") provider = entry.provider;
		if (entry.type === "message" && entry.message.role === "assistant") provider = entry.message.provider;
		const usage = entry.type === "message"
			? (entry.message.role === "assistant" || entry.message.role === "toolResult" ? entry.message.usage : undefined)
			: (entry.type === "usage" || entry.type === "compaction" || entry.type === "branch_summary" ? entry.usage : undefined);
		if (usage) {
			input += usage.input;
			output += usage.output;
			const source = entry.type === "usage" ? entry.provider : provider;
			const details = extractSubagentDetails(entry)?.details;
			const children = details?.results.filter(isRecord).map(item => childUsage(item, openaiSubscription));
			if (children?.length && children.every(child => child?.hasValue)) {
				for (const child of children) cost += child?.cost ?? 0;
			} else if (!subscriptionCost(source, openaiSubscription) && Number.isFinite(usage.cost?.total)) {
				cost += usage.cost.total;
			}
		}
	}
	const subagent = collectSubagentCost(ctx, entries, initial);
	return {
		input,
		output,
		cost: cost + subagent.cost,
		hasPendingAsync: subagent.hasPendingAsync,
		subscription: isUsingSubscription(ctx),
		openai: ctx.model?.provider === "openai" || ctx.model?.provider === "openai-codex",
		percent: ctx.getContextUsage()?.percent,
	};
}

function matrix(width: number, agent: string[], workspace: string[], usage: ReturnType<typeof sessionMetrics>, foot: string, quotas: Quota[] = []) {
	if (width < 5) return [];
	const { input, output, cost, subscription, percent } = usage;
	const used = Math.max(0, Math.min(100, percent ?? 0));
	const color = percent == null ? colors.muted : used < 60 ? colors.green : used <= 85 ? colors.yellow : colors.red;
	function meter(blocks: number) {
		const filled = Math.round(used * blocks / 100);
		return paint(color, "▓".repeat(filled)) + paint(colors.track, "░".repeat(blocks - filled))
			+ " " + paint(color, (percent == null ? "?" : used.toFixed(0)) + "%", true);
	}
	const now = Date.now();
	const windows = quotas.filter(q => q.reset > now);
	const showQuota = subscription && usage.openai;
	const costShort = showQuota ? windows.map(q => quotaText(q, now, false)).join("  ") || paint(colors.muted, "sub --")
		: paint(colors.yellow, formatCost(cost));
	const costText = showQuota && windows.length ? windows.map(q => quotaText(q, now, true)).join("  ")
		: costShort + (subscription && !showQuota ? paint(colors.subtle, " (sub)") : "");
	const incoming = paint(colors.sky, scaleTokens(input));
	const outgoing = paint(colors.sky, scaleTokens(output));
	const tokens = incoming + paint(colors.subtle, " in") + (output ? "  " + outgoing + paint(colors.subtle, " out") : "");
	const budget = [meter(8) + "  " + costText, tokens];
	if (showQuota && windows.length) {
		const rows = [meter(8), tokens];
		const col = Math.max(...rows.map(row => visibleWidth(row))) + 2;
		const full = col + Math.max(...windows.map(q => visibleWidth(quotaText(q, now, true))));
		const countdown = full + Math.max(24, ...agent.map(row => visibleWidth(row) + 2)) + 36 <= width;
		windows.forEach((q, i) => { budget[i] = rows[i] + " ".repeat(col - visibleWidth(rows[i])) + quotaText(q, now, countdown); });
	}

	const border = (text: string) => paint(colors.border, text);
	const rule = (n: number) => "─".repeat(n);
	const need = (rows: string[]) => Math.max(...rows.map(row => visibleWidth(row))) + 2;
	const cell = (text: string, span: number) => {
		const value = truncateToWidth(text, span - 2, "…");
		return " " + value + reset + " ".repeat(span - 1 - visibleWidth(value));
	};
	type Column = { title: string; span: number; rows: string[] };
	function frame(columns: Column[], middle = false) {
		const headers = columns.map(({ title, span }) => span > title.length + 4
			? border("─") + paint(colors.header, " " + title + " ") + border(rule(span - title.length - 3))
			: border(rule(span)));
		const lines = [border(middle ? "├" : "╭") + headers.join(border("┬")) + border(middle ? "┤" : "╮")];
		for (const i of [0, 1]) {
			lines.push(border("│") + columns.map(c => cell(c.rows[i], c.span)).join(border("│")) + border("│"));
		}
		const bottom = columns.map(({ span }, i) => i === columns.length - 1 && span > visibleWidth(foot) + 2
			? border(rule(span - visibleWidth(foot) - 1)) + paint(colors.subtle, foot) + border("─")
			: border(rule(span)));
		lines.push(border("╰") + bottom.join(border("┴")) + border("╯"));
		return lines;
	}

	const left = Math.max(24, need(agent));
	const right = Math.max(need(budget), visibleWidth(foot) + 4);
	if (width >= 104 && left + right + 30 <= width - 4) {
		const total = width - 4;
		const spare = Math.max(0, total - left - right - Math.max(30, need(workspace)));
		const a = left + Math.max(0, Math.min(2, spare, 36 - left, Math.floor(total * 0.28) - left));
		const b = right + Math.max(0, Math.min(2, spare - (a - left), 44 - right, Math.floor(total * 0.36) - right));
		const w = Math.min(total - a - b, Math.max(30, need(workspace) + 2));
		return frame([
			{ title: "Agent", span: a, rows: agent },
			{ title: "Workspace", span: w, rows: workspace },
			{ title: "Budget", span: b, rows: budget },
		]);
	}

	const stacked = width < 80;
	const a = stacked ? width - 2 : Math.min(width - 45, Math.max(left, Math.min(left + 2, Math.floor((width - 3) * 0.33))));
	const span = stacked ? a : width - 3 - a;
	const space = span - 2;
	const [path, git] = workspace;
	const location = git ? path + " ".repeat(Math.max(2, space - visibleWidth(path) - visibleWidth(git))) + git : path;
	const compact = incoming + (output ? "/" + outgoing : "");
	const summary = [
		meter(8) + "   " + tokens + "   " + costText,
		meter(8) + "  " + tokens + "  " + costText,
		meter(8) + "  " + compact + "  " + costText,
		meter(6) + "  " + compact + "  " + costText,
		meter(6) + "  " + compact + "  " + costShort,
		meter(6) + "  " + costShort,
		...(showQuota ? [costShort] : []),
	].find(text => visibleWidth(text) <= space) ?? meter(6);
	const first = { title: "Agent", span: a, rows: agent };
	const second = { title: "Workspace & Budget", span, rows: [location, summary] };
	return stacked ? [...frame([first]).slice(0, 3), ...frame([second], true)] : frame([first, second]);
}

export default function (pi: ExtensionAPI) {
	let footer: { repaint: () => void; dispose: () => void } | undefined;
	let prompt: "confirm" | "wait" | undefined;
	const calls = new Set<string>();
	const repaint = () => footer?.repaint();

	// Pi records the provider but not whether an OpenAI turn used OAuth or an API key.
	pi.on("before_agent_start", (_event, ctx) => {
		if (ctx.mode !== "tui" || ctx.model?.provider !== "openai") return;
		const last = ctx.sessionManager.getEntries().findLast(e => e.type === "custom" && e.customType === OPENAI_BILLING);
		const subscription = isUsingSubscription(ctx);
		if (last?.type !== "custom" || last.data !== subscription) pi.appendEntry(OPENAI_BILLING, subscription);
	});
	pi.on("agent_start", repaint);
	pi.on("agent_settled", () => { calls.clear(); repaint(); });
	pi.on("model_select", repaint);
	pi.on("thinking_level_select", repaint);
	pi.on("tool_execution_start", (event) => { calls.add(event.toolCallId); repaint(); });
	pi.on("tool_execution_end", (event) => { calls.delete(event.toolCallId); repaint(); });
	pi.on("ui_prompt_start", (event) => { prompt = event.kind === "confirm" ? "confirm" : "wait"; repaint(); });
	pi.on("ui_prompt_end", () => { prompt = undefined; repaint(); });
	pi.on("session_shutdown", () => footer?.dispose());

	pi.on("session_start", (_event, ctx) => {
		if (ctx.mode !== "tui") return;
		ctx.ui.setFooter((tui, _theme, footerData) => {
			const stop = new AbortController();
			const signal = stop.signal;
			const host = process.env.SSH_CONNECTION || process.env.SSH_TTY ? label(hostname().split(".")[0]) : "";
			let metrics: { leaf: string | null; model: ExtensionContext["model"]; usage: ReturnType<typeof sessionMetrics> } | undefined;
			let quotas: Quota[] = [];
			let quotaModel: ExtensionContext["model"];
			let account: string | undefined;
			let nextQuery = 0;
			let checkingQuota = false;
			const refreshQuota = async () => {
				const model = ctx.model;
				if (checkingQuota || signal.aborted || model?.provider !== "openai-codex" || !isUsingSubscription(ctx)
					|| model.baseUrl !== "https://chatgpt.com/backend-api") return;
				checkingQuota = true;
				try {
					const login = await ctx.modelRegistry.getProviderAuth(model.provider);
					if (signal.aborted || model !== ctx.model) return;
					const token = login?.source === "OAuth" ? login.auth.apiKey : undefined;
					if (!token) { quotas = []; return; }
					const claims = JSON.parse(Buffer.from(token.split(".")[1] ?? "", "base64url").toString());
					const id = claims["https://api.openai.com/auth"]?.chatgpt_account_id;
					if (typeof id !== "string" || !id) { quotas = []; return; }
					if (account === id && Date.now() < nextQuery) return;
					if (account !== id) quotas = [];
					account = id;
					nextQuery = Date.now() + 5 * 60_000;
					const response = await fetch("https://chatgpt.com/backend-api/wham/usage", {
						headers: { Authorization: `Bearer ${token}`, "ChatGPT-Account-Id": id },
						redirect: "error", signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
					});
					const result = response.ok ? codexWindows(await response.json()) : [];
					if (signal.aborted || model !== ctx.model || account !== id) return;
					quotas = result;
					for (const q of quotas) if (q.reset > Date.now()) nextQuery = Math.min(nextQuery, q.reset);
				} catch {
					quotas = [];
				} finally {
					checkingQuota = false;
					if (!signal.aborted) tui.requestRender();
				}
			};
			let git: { cwd: string; text: string } | undefined;
			let checkingGit = false;
			const refresh = async () => {
				if (signal.aborted || checkingGit) return;
				checkingGit = true;
				const cwd = ctx.cwd;
				try {
					const result = await pi.exec("git", ["--no-optional-locks", "status", "--porcelain=v2", "--branch"], {
						cwd, signal, timeout: 1000, maxBuffer: 256 * 1024,
					});
					if (!signal.aborted) git = result.code === 0 ? { cwd, text: formatGit(result.stdout) } : undefined;
				} catch {
					if (!signal.aborted) git = undefined;
				} finally {
					checkingGit = false;
					if (!signal.aborted) tui.requestRender();
				}
			};
			const invalidateMetrics = () => {
				metrics = undefined;
				if (!signal.aborted) tui.requestRender();
			};
			const timer = setInterval(() => {
				if (metrics?.usage.hasPendingAsync) metrics = undefined;
				void refreshQuota();
				void refresh();
			}, 5000);
			timer.unref();
			const unsubscribe = footerData.onBranchChange(() => void refresh());
			const unsubEvents = pi.events ? SUBAGENT_EVENTS.map((channel) => pi.events.on(channel, invalidateMetrics)) : [];
			const dispose = () => {
				if (signal.aborted) return;
				stop.abort();
				clearInterval(timer);
				unsubscribe();
				for (const off of unsubEvents) off();
				footer = undefined;
			};
			footer = { dispose, repaint: () => tui.requestRender() };
			void refresh();

			return {
				dispose,
				invalidate() { metrics = undefined; },
				render(width: number): string[] {
					if (signal.aborted) return [];
					const { model, cwd, thinkingLevel } = ctx;
					const leaf = ctx.sessionManager.getLeafId();
					const subscription = isUsingSubscription(ctx);
					const target = subscription && model?.provider === "openai-codex" ? model : undefined;
					if (target !== quotaModel) {
						quotaModel = target;
						account = undefined;
						quotas = [];
						if (target) void refreshQuota();
					}
					if (!metrics || leaf !== metrics.leaf || model !== metrics.model || subscription !== metrics.usage.subscription) {
						metrics = { leaf, model, usage: sessionMetrics(ctx) };
					}
					const [stateColor, stateText] = states[prompt ?? (calls.size ? "tool" : ctx.isIdle() ? "idle" : "work")];
					const agent = [
						paint(colors.bright, label(model?.name || model?.id || "no model"), true)
							+ (model?.reasoning ? effortMeter(thinkingLevel) : ""),
						paint(colors.muted, "project:") + (ctx.isProjectTrusted()
							? paint(colors.blue, "trusted", true) : paint(colors.yellow, "untrusted", true))
							+ "  " + paint(stateColor, stateText, true),
					];
					const workspace = [
						(host ? paint(colors.blue, "@" + host, true) + "  " : "") + paint(colors.text, formatDir(cwd)),
						git?.cwd === cwd ? git.text : "",
					];
					const now = new Date();
					const time = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
					const lines = matrix(width - 2, agent, workspace, metrics.usage, ` v${VERSION}  ${time} `, quotas);
					const statuses = [...footerData.getExtensionStatuses()].sort(([a], [b]) => a.localeCompare(b))
						.map(([, text]) => label(text).trim()).filter(Boolean).join(" ");
					if (statuses) lines.push(truncateToWidth(statuses, width, ""));
					return lines;
				},
			};
		});
	});
}
