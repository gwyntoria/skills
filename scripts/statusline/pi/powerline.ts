// Preview: pi --no-session --no-extensions -e ./scripts/statusline/pi.ts
// Same Powerline palette and glyphs as antigravity.py. Use a Nerd Font and truecolor.
import { homedir, hostname } from "node:os";
import { sep } from "node:path";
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

function sessionMetrics(ctx: ExtensionContext): Segment[] {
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
	const token = (count: number, unit: string) => `${fg(colors.sky)}${scaleTokens(count)} ${fg(colors.muted)}${unit}`;
	return [
		[colors.surface0, contextText(ctx.getContextUsage()?.percent)],
		[colors.surface1, `${token(input, "in")}${output ? ` · ${token(output, "out")}` : ""}`],
	];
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
			let metrics: { leaf: string | null; model: ExtensionContext["model"]; segments: Segment[] } | undefined;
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
						metrics = { leaf, model, segments: sessionMetrics(ctx) };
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
