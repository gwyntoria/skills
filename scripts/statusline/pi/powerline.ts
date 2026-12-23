// Preview: pi --no-session --no-extensions -e ./scripts/statusline/pi.ts
// Same Powerline palette and glyphs as antigravity.py. Use a Nerd Font and truecolor.
import { closeSync, fstatSync, openSync, readSync } from "node:fs";
import { homedir, hostname, tmpdir, userInfo } from "node:os";
import { dirname, join, resolve, sep } from "node:path";
import { stripVTControlCharacters } from "node:util";
import { VERSION, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

type RGB = readonly [number, number, number];
type Segment = readonly [background: RGB, text: string];

const colors = {
	base: [30, 30, 46],
	surface0: [49, 50, 68],
	surface1: [69, 71, 90],
	surface2: [88, 91, 112],
	text: [205, 214, 244],
	muted: [166, 173, 200],
	dark: [24, 24, 37],
	mauve: [203, 166, 247],
	green: [166, 227, 161],
	yellow: [249, 226, 175],
	peach: [250, 179, 135],
	red: [243, 139, 168],
	maroon: [235, 160, 172],
	sky: [137, 220, 235],
	blue: [137, 180, 250],
} as const;

const reset = "\x1b[0m";
const bold = "\x1b[1m";
const leftCap = "\ue0b6";
const rightCap = "\ue0b4";
const arrow = "\ue0b0";
const dirIcon = "\uf07c";
const margin = 2; // Same terminal margin as antigravity.py.
const capWidth = visibleWidth(leftCap + rightCap);
const arrowWidth = visibleWidth(arrow);
const fg = (color: RGB) => `\x1b[38;2;${color.join(";")}m`;
const bg = (color: RGB) => `\x1b[48;2;${color.join(";")}m`;
const label = (text: string) => stripVTControlCharacters(text).replace(/\p{Cc}/gu, " ");

function renderRow(row: Segment[]): string {
	return row.map(([color, text], i) => {
		const edge = i === 0 ? fg(color) + leftCap : "";
		const next = row[i + 1];
		const join = next ? bg(next[0]) + arrow : rightCap + reset;
		// Truncation can end in an ANSI reset. Restore the fill for the trailing cell.
		return `${edge}${bg(color)} ${text}${bg(color)} ${reset}${fg(color)}${join}`;
	}).join("");
}

function renderSegments(segments: Segment[], width: number): string[] {
	const maxWidth = width - margin;
	const textWidth = maxWidth - capWidth - 2;
	if (textWidth < 1) return [];

	const lines: string[] = [];
	let row: Segment[] = [];
	let used = capWidth;
	for (const [color, text] of segments) {
		const trimmed = truncateToWidth(text, textWidth, "");
		const size = visibleWidth(trimmed) + 2;
		if (row.length && used + arrowWidth + size > maxWidth) {
			lines.push(renderRow(row));
			row = [];
			used = capWidth;
		}
		used += size + (row.length ? arrowWidth : 0);
		row.push([color, trimmed]);
	}
	if (row.length) lines.push(renderRow(row));
	return lines;
}

function formatDir(cwd: string, width: number): string {
	const home = homedir();
	const display = cwd === home || cwd.startsWith(home + sep) ? `~${cwd.slice(home.length)}` : cwd;
	const parts = display.split(sep).filter(Boolean);
	const prefix = display.startsWith(`~${sep}`) ? `~${sep}` : sep;
	const path = label(parts.length <= 3 ? display : `${prefix}…${sep}${parts.slice(-2).join(sep)}`);
	const available = width - margin - capWidth - 2 - visibleWidth(`${dirIcon} `);
	return parts.length > 1 && visibleWidth(path) > available ? label(parts.at(-1) ?? display) : path;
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
	return `${fg(colors.green)}${bold}\ue725 ${label(branch)}\x1b[22m${details}`;
}

function contextText(percent: number | null | undefined): string {
	if (percent == null) return `${fg(colors.muted)}\uf080 ░░░░░░ ?%`;
	const used = Math.max(0, Math.min(100, percent));
	const color = used < 60 ? colors.green : used <= 85 ? colors.yellow : colors.red;
	const filled = Math.round(used * 6 / 100);
	return `${fg(color)}\uf080 ${"█".repeat(filled)}${"░".repeat(6 - filled)} ${used.toFixed(0)}%`;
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

function readMetadataUsage(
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
			const parsed = parseUsageCost(meta.usage);
			if (parsed?.hasValue) return parsed;
		}
	}
	return undefined;
}

function collectSubagentCost(ctx: ExtensionContext, entries: ReturnType<ExtensionContext["sessionManager"]["getEntries"]>) {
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
				addChild(parseUsageCost(item.usage), identity);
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
							addChild(parseUsageCost(item.usage), identity);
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
			if (!agent || !addChild(readMetadataUsage(artifactsDirs, runId, agent), `run:${runId}`)) {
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
			const usage = readMetadataUsage(artifactsDirs, asyncRunId, step.agent, flatIndex === undefined ? [undefined, 0] : [flatIndex]);
			const resolved = addChild(usage, identity);
			if (!resolved || step.status === "pending" || step.status === "running") hasPendingAsync = true;
		});
	}

	return { cost, hasPendingAsync };
}

function sessionMetrics(ctx: ExtensionContext): { segments: Segment[]; hasPendingAsync: boolean } {
	const entries = ctx.sessionManager.getEntries();
	let input = 0, output = 0, cost = 0;
	for (const entry of entries) {
		const usage = entry.type === "message"
			? (entry.message.role === "assistant" || entry.message.role === "toolResult" ? entry.message.usage : undefined)
			: (entry.type === "usage" || entry.type === "compaction" || entry.type === "branch_summary" ? entry.usage : undefined);
		if (usage) {
			input += usage.input;
			output += usage.output;
			if (Number.isFinite(usage.cost?.total)) cost += usage.cost.total;
		}
	}
	const subagent = collectSubagentCost(ctx, entries);
	const token = (count: number, unit: string) => `${fg(colors.sky)}${scaleTokens(count)} ${fg(colors.muted)}${unit}`;
	const costText = `${fg(colors.yellow)}${formatCost(cost + subagent.cost)}${isUsingSubscription(ctx) ? ` ${fg(colors.muted)}(sub)` : ""}`;
	return {
		hasPendingAsync: subagent.hasPendingAsync,
		segments: [
			[colors.surface0, contextText(ctx.getContextUsage()?.percent)],
			[colors.surface1, `${token(input, "in")}${output ? ` · ${token(output, "out")}` : ""}`],
			[colors.surface0, costText],
		],
	};
}

const states = {
	idle: [colors.green, "\uf00c idle"],
	work: [colors.yellow, "\uf085 work"],
	tool: [colors.peach, "\uf0ad tool"],
	confirm: [colors.maroon, "\uf059 confirm"],
	wait: [colors.maroon, "\uf059 wait"],
} as const;

export default function (pi: ExtensionAPI) {
	let footer: { repaint: () => void; dispose: () => void } | undefined;
	let prompt: "confirm" | "wait" | undefined;
	const calls = new Set<string>();
	const repaint = () => footer?.repaint();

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
			let metrics: { leaf: string | null; model: ExtensionContext["model"]; segments: Segment[]; hasPendingAsync: boolean } | undefined;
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
				if (metrics?.hasPendingAsync) metrics = undefined;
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
					if (!metrics || leaf !== metrics.leaf || model !== metrics.model) {
						metrics = { leaf, model, ...sessionMetrics(ctx) };
					}
					const [stateColor, stateText] = states[prompt ?? (calls.size ? "tool" : ctx.isIdle() ? "idle" : "work")];
					const effort = model?.reasoning && thinkingLevel && thinkingLevel !== "off" ? ` [${thinkingLevel}]` : "";
					const segments: Segment[] = [];
					if (host) segments.push([colors.blue, `${fg(colors.dark)}${bold}\uf233 ${host}`]);
					segments.push(
						[colors.mauve, `${fg(colors.dark)}${bold}\uf0e7 ${label(model?.name || model?.id || "no model")}${effort}`],
						[stateColor, `${fg(colors.dark)}${bold}${stateText}`],
						[colors.surface0, `${fg(colors.text)}${dirIcon} ${formatDir(cwd, width)}`],
					);
					if (git?.cwd === cwd) segments.push([colors.surface1, git.text]);
					const now = new Date();
					const time = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
					segments.push(
						...metrics.segments,
						[colors.surface2, `${fg(colors.text)}\uf132 ${ctx.isProjectTrusted() ? "trusted" : "untrusted"}`],
						[colors.surface0, `${fg(colors.muted)}\uf02b v${VERSION}`],
						[colors.base, `${fg(colors.muted)}\uf017 ${time}`],
					);
					const lines = renderSegments(segments, width);
					const statuses = [...footerData.getExtensionStatuses()].sort(([a], [b]) => a.localeCompare(b))
						.map(([, text]) => label(text).trim()).filter(Boolean).join(" ");
					if (statuses) lines.push(truncateToWidth(statuses, width, ""));
					return lines;
				},
			};
		});
	});
}
