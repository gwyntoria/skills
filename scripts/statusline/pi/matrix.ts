// Preview: pi --no-session --no-extensions -e ./scripts/statusline/pi/matrix.ts
import { homedir, hostname } from "node:os";
import { sep } from "node:path";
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
const paint = (color: RGB, text: string, bold = false) => fg(color) + (bold ? "\x1b[1m" : "") + text + reset;
const label = (text: string) => stripVTControlCharacters(text).replace(/\p{Cc}/gu, " ");

const states = {
	idle: [colors.green, "○ idle"],
	work: [colors.yellow, "● work"],
	tool: [colors.peach, "● tool"],
	confirm: [colors.red, "▲ confirm"],
	wait: [colors.red, "▲ wait"],
} as const;

const efforts: Record<string, [string, number, RGB]> = {
	off: ["Off", 0, colors.muted], minimal: ["Min", 1, [150, 162, 188]],
	low: ["Low", 2, colors.sky], medium: ["Med", 3, colors.yellow],
	high: ["High", 4, [250, 148, 84]], xhigh: ["XHigh", 5, colors.red], max: ["Max", 5, [255, 96, 128]],
};

function effortMeter(level?: string): string {
	if (!level || !efforts[level]) return "";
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

function sessionMetrics(ctx: ExtensionContext) {
	let input = 0, output = 0;
	for (const entry of ctx.sessionManager.getEntries()) {
		const usage = entry.type === "message"
			? (entry.message.role === "assistant" || entry.message.role === "toolResult" ? entry.message.usage : undefined)
			: (entry.type === "usage" || entry.type === "compaction" || entry.type === "branch_summary" ? entry.usage : undefined);
		if (usage) {
			input += usage.input;
			output += usage.output;
		}
	}
	return { input, output, percent: ctx.getContextUsage()?.percent };
}

function matrix(width: number, agent: string[], workspace: string[], usage: ReturnType<typeof sessionMetrics>, foot: string) {
	if (width < 5) return [];
	const { input, output, percent } = usage;
	const used = Math.max(0, Math.min(100, percent ?? 0));
	const color = percent == null ? colors.muted : used < 60 ? colors.green : used <= 85 ? colors.yellow : colors.red;
	function meter(blocks: number) {
		const filled = Math.round(used * blocks / 100);
		return paint(color, "▓".repeat(filled)) + paint(colors.track, "░".repeat(blocks - filled))
			+ " " + paint(color, (percent == null ? "?" : used.toFixed(0)) + "%", true);
	}
	const incoming = paint(colors.sky, scaleTokens(input));
	const outgoing = paint(colors.sky, scaleTokens(output));
	const tokens = incoming + paint(colors.subtle, " in") + (output ? "  " + outgoing + paint(colors.subtle, " out") : "");
	const budget = [meter(8), tokens];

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
	const summary = [meter(8) + "   " + tokens, meter(8) + "  " + compact, meter(6) + "  " + compact]
		.find(text => visibleWidth(text) <= space) ?? meter(6);
	const first = { title: "Agent", span: a, rows: agent };
	const second = { title: "Workspace & Budget", span, rows: [location, summary] };
	return stacked ? [...frame([first]).slice(0, 3), ...frame([second], true)] : frame([first, second]);
}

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
			let metrics: { leaf: string | null; model: ExtensionContext["model"]; usage: ReturnType<typeof sessionMetrics> } | undefined;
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
			const timer = setInterval(() => void refresh(), 5000);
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
				invalidate() { metrics = undefined; },
				render(width: number): string[] {
					if (signal.aborted) return [];
					const { model, cwd, thinkingLevel } = ctx;
					const leaf = ctx.sessionManager.getLeafId();
					if (!metrics || leaf !== metrics.leaf || model !== metrics.model) {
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
					const lines = matrix(width - 2, agent, workspace, metrics.usage, ` v${VERSION}  ${time} `);
					const statuses = [...footerData.getExtensionStatuses()].sort(([a], [b]) => a.localeCompare(b))
						.map(([, text]) => label(text).trim()).filter(Boolean).join(" ");
					if (statuses) lines.push(truncateToWidth(statuses, width, ""));
					return lines;
				},
			};
		});
	});
}
