// Preview: pi --no-session --no-extensions -e ./scripts/statusline/pi/matrix.ts
import { homedir } from "node:os";
import { basename, sep } from "node:path";
import { stripVTControlCharacters } from "node:util";
import { VERSION, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

type RGB = readonly [number, number, number];

const colors = {
	border: [76, 86, 108], header: [138, 156, 196], text: [218, 224, 240],
	bright: [245, 248, 255], muted: [130, 140, 165], subtle: [104, 114, 138],
	track: [66, 74, 92], green: [126, 214, 152], yellow: [242, 200, 106],
	red: [244, 114, 134], peach: [250, 162, 100], sky: [112, 214, 226],
} as const;

const reset = "\x1b[0m";
const fg = (color: RGB) => `\x1b[38;2;${color.join(";")}m`;
const bg = (color: RGB) => `\x1b[48;2;${color.join(";")}m`;
const paint = (color: RGB, text: string, bold = false) => fg(color) + (bold ? "\x1b[1m" : "") + text + reset;
const label = (text: string) => stripVTControlCharacters(text).replace(/\p{Cc}/gu, " ");

const states = {
	idle: [colors.muted, "○ idle"],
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

function formatGitDir(stdout: string): string | undefined {
	const [toplevel = "", prefix = ""] = stdout.split(/\r?\n/);
	if (!toplevel) return undefined;
	const repoName = basename(toplevel.replace(/[/\\]+$/, "")) || sep;
	const rel = prefix.replace(/^\/+|\/+$/g, "");
	if (!rel) return label(repoName);
	return label(repoName === sep ? `${sep}${rel}` : `${repoName}/${rel}`);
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

function isRecord(value: unknown): value is Record<string, unknown> {
	return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function matrix(width: number, agent: string[], workspace: string[], percent: number | null | undefined,
	subscription: boolean, foot: string, quotas: Quota[]) {
	if (width < 5) return [];
	const used = Math.max(0, Math.min(100, percent ?? 0));
	const color = percent == null ? colors.muted : used < 60 ? colors.green : used <= 85 ? colors.yellow : colors.red;
	const now = Date.now();
	const windows = quotas.filter(q => q.reset > now);
	function budget(blocks: number, countdown: boolean) {
		const filled = Math.round(used * blocks / 100);
		const meter = paint(color, "▓".repeat(filled)) + paint(colors.track, "░".repeat(blocks - filled))
			+ " " + paint(color, percent == null ? "?" : used.toFixed(0) + "%", true);
		const status = windows.map(q => quotaText(q, now, countdown)).join("  ")
			|| paint(colors.muted, subscription ? "sub" : "API");
		return [meter, status];
	}
	const border = (text: string) => paint(colors.border, text);
	const rule = (n: number) => border("─".repeat(n));
	const bar = border("│");
	function header(title: string, span: number) {
		return span > title.length + 4 ? rule(1) + paint(colors.header, ` ${title} `) + rule(span - title.length - 3) : rule(span);
	}
	function cell(text: string, span: number) {
		const value = truncateToWidth(text, span - 2, "…");
		return " " + value + reset + " ".repeat(span - 1 - visibleWidth(value));
	}
	function pair([start, end]: string[], span: number) {
		if (!end) return cell(start, span);
		const room = span - 2 - visibleWidth(end);
		if (room < 3) return cell(end, span);
		const text = truncateToWidth(start, room - 2, "…");
		return cell(text + " ".repeat(room - visibleWidth(text)) + end, span);
	}
	function bottom(span: number) {
		return span > visibleWidth(foot) + 2 ? rule(span - visibleWidth(foot) - 1) + paint(colors.subtle, foot) + rule(1) : rule(span);
	}
	const available = width - 2;
	const full = budget(8, true);
	const a = visibleWidth(agent.join("  ")) + 2;
	const b = Math.max(visibleWidth(full.join("  ")) + 2, visibleWidth(foot) + 3);
	const workspaceMin = visibleWidth(workspace.join("  ")) + 2;
	const workspaceWidth = Math.max(28, workspaceMin + 4);
	const w = Math.min(available - a - b - 2, workspaceWidth);
	if (width >= 104 && w >= Math.max(16, workspaceMin)) {
		return [
			border("╭") + header("Agent", a) + border("┬") + header("Workspace", w) + border("┬") + header("Budget", b) + border("╮"),
			bar + pair(agent, a) + bar + pair(workspace, w) + bar + pair(full, b) + bar,
			border("╰") + rule(a) + border("┴") + rule(w) + border("┴") + bottom(b) + border("╯"),
		];
	}
	const split = width >= 80 && available - a - 1 >= Math.max(20, visibleWidth(workspace[1]) + 6);
	const span = Math.min(available, Math.max(56, b, split ? a + 1 + workspaceWidth : Math.max(a, workspaceWidth)));
	const summary = b <= span ? full : budget(4, false);
	const summaryRow = visibleWidth(summary.join("  ")) + 2 <= span ? pair(summary, span) : cell(summary.join("  "), span);
	const rows = split ? [pair(agent, a) + bar + pair(workspace, span - a - 1)] : [pair(agent, span), pair(workspace, span)];
	return [
		border("╭") + header(split ? "Agent & Workspace" : "Agent", span) + border("╮"),
		...rows.map(row => bar + row + bar),
		bar + summaryRow + bar,
		border("╰") + bottom(span) + border("╯"),
	];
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
			let git: { cwd: string; path: string; text: string } | undefined;
			let checkingGit = false;
			const refresh = async () => {
				if (signal.aborted || checkingGit) return;
				checkingGit = true;
				const cwd = ctx.cwd;
				try {
					const options = { cwd, signal, timeout: 1000, maxBuffer: 256 * 1024 };
					const [result, revParse] = await Promise.all([
						pi.exec("git", ["--no-optional-locks", "status", "--porcelain=v2", "--branch"], options),
						pi.exec("git", ["--no-optional-locks", "rev-parse", "--show-toplevel", "--show-prefix"], options),
					]);
					const path = (revParse.code === 0 ? formatGitDir(revParse.stdout) : undefined) ?? formatDir(cwd);
					if (!signal.aborted) git = result.code === 0 ? { cwd, path, text: formatGit(result.stdout) } : undefined;
				} catch {
					if (!signal.aborted) git = undefined;
				} finally {
					checkingGit = false;
					if (!signal.aborted) tui.requestRender();
				}
			};
			const timer = setInterval(() => {
				void refreshQuota();
				void refresh();
			}, 5000);
			timer.unref();
			const unsubscribe = footerData.onBranchChange(() => void refresh());
			const dispose = () => {
				if (signal.aborted) return;
				stop.abort();
				clearInterval(timer);
				unsubscribe();
				footer = undefined;
			};
			footer = { dispose, repaint: () => tui.requestRender() };
			void refresh();

			return {
				dispose,
				invalidate() {},
				render(width: number): string[] {
					if (signal.aborted) return [];
					const { model, cwd, thinkingLevel } = ctx;
					const subscription = isUsingSubscription(ctx);
					const target = subscription && model?.provider === "openai-codex" ? model : undefined;
					if (target !== quotaModel) {
						quotaModel = target;
						account = undefined;
						quotas = [];
						if (target) void refreshQuota();
					}
					const [stateColor, stateText] = states[prompt ?? (calls.size ? "tool" : ctx.isIdle() ? "idle" : "work")];
					const agent = [
						paint(colors.bright, label(model?.name || model?.id || "no model"), true)
							+ (model?.reasoning ? effortMeter(thinkingLevel) : ""),
						paint(stateColor, stateText, true),
					];
					const workspace = [
						paint(colors.text, git?.cwd === cwd ? git.path : formatDir(cwd)),
						git?.cwd === cwd ? git.text : "",
					];
					const now = new Date();
					const time = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
					const lines = matrix(width - 2, agent, workspace, ctx.getContextUsage()?.percent, subscription, ` v${VERSION}  ${time} `, quotas);
					const statuses = [...footerData.getExtensionStatuses()].sort(([a], [b]) => a.localeCompare(b))
						.map(([, text]) => label(text).trim()).filter(Boolean).join(" ");
					if (statuses) lines.push(truncateToWidth(statuses, width, ""));
					return lines;
				},
			};
		});
	});
}
