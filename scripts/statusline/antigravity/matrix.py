#!/usr/bin/env python3
"""Framed Matrix statusline script for Antigravity CLI (agy).

Compact 2D rounded Unicode bento grid with border-embedded headers and footer.
Requires 24-bit truecolor terminal support; does not require a Nerd Font.
"""

import json
import math
import os
import re
import socket
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone


RGB = tuple[int, int, int]

RESET = "\033[0m"
BOLD = "\033[1m"

# Tokyo-Night-inspired 24-bit palette
C_BORDER: RGB = (76, 86, 108)
C_HEADER: RGB = (138, 156, 196)
C_TEXT: RGB = (218, 224, 240)
C_BRIGHT: RGB = (245, 248, 255)
C_MUTED: RGB = (130, 140, 165)
C_SUBTLE: RGB = (104, 114, 138)
C_TRACK: RGB = (66, 74, 92)

C_OK: RGB = (126, 214, 152)
C_WARN: RGB = (242, 200, 106)
C_ERR: RGB = (244, 114, 134)
C_ORANGE: RGB = (250, 162, 100)
C_BLUE: RGB = (126, 178, 255)
C_CYAN: RGB = (112, 214, 226)
C_PURPLE: RGB = (188, 154, 252)

MAX_BADGE: tuple[RGB, RGB] = ((240, 204, 255), (61, 33, 89))
MAX_RAMP: tuple[RGB, ...] = (
    (158, 114, 245),
    (188, 154, 252),
    (212, 174, 255),
    (231, 206, 255),
    (247, 242, 255),
)

# Effort colors matching Antigravity CLI defaults
EFFORT_LOW: RGB = (158, 206, 106)
EFFORT_MEDIUM: RGB = (255, 158, 100)
EFFORT_HIGH: RGB = (247, 118, 142)
XHIGH_GRADIENT: tuple[RGB, RGB] = ((255, 92, 108), (199, 125, 255))

WIDTH_MARGIN = 2
TWO_COLUMN_MIN_WIDTH = 80
THREE_COLUMN_MIN_WIDTH = 104

ANSI_RE = re.compile(r"\033\[[0-9;:?]*[ -/]*[@-~]")
EFFORT_SUFFIX_RE = re.compile(
    r"\s*[\(\[]\s*(off|none|minimal|min|low|medium|med|high|max|xhigh)\s*[\)\]]\s*$",
    re.IGNORECASE,
)
ISO_FRAC_RE = re.compile(r"\.(\d+)(?=[+-]\d{2}:?\d{2}$|$)")

EFFORT_ALIASES: dict[str, str] = {
    "none": "off",
    "off": "off",
    "min": "minimal",
    "minimal": "minimal",
    "low": "low",
    "med": "medium",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "max",
}

EFFORT_META: dict[str, tuple[str, int, RGB]] = {
    "off": ("Off", 0, C_MUTED),
    "minimal": ("Min", 1, (150, 162, 188)),
    "low": ("Low", 2, EFFORT_LOW),
    "medium": ("Med", 3, EFFORT_MEDIUM),
    "high": ("High", 4, EFFORT_HIGH),
    "xhigh": ("XHigh", 5, XHIGH_GRADIENT[0]),
}

STATE_MAP: dict[str, tuple[RGB, str]] = {
    "idle": (C_MUTED, "○ idle"),
    "working": (C_WARN, "● work"),
    "thinking": (C_WARN, "● think"),
    "tool_use": (C_ORANGE, "● tool"),
    "reviewing": (C_CYAN, "● review"),
    "authenticating": (C_BLUE, "● auth"),
    "initializing": (C_PURPLE, "● init"),
    "error": (C_ERR, "▲ err"),
}

MODE_META: dict[str, tuple[str, RGB]] = {
    "accept-edits": ("edits", C_OK),
    "auto": ("auto", C_ORANGE),
    "plan": ("plan", C_CYAN),
}


@dataclass(frozen=True)
class GitInfo:
    branch: str
    staged: int = 0
    modified: int = 0
    untracked: int = 0
    ahead: int = 0
    behind: int = 0


@dataclass(frozen=True)
class QuotaWindow:
    remaining_pct: int
    reset_seconds: float | None = None


@dataclass(frozen=True)
class BudgetData:
    pct: float | None
    in_tokens: int
    out_tokens: int
    quotas: tuple[tuple[str, QuotaWindow], ...]


def fg(rgb: RGB) -> str:
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def bg(rgb: RGB) -> str:
    return f"\033[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def paint(rgb: RGB, text: str, bold: bool = False) -> str:
    return f"{fg(rgb)}{BOLD if bold else ''}{text}{RESET}"


def lerp_rgb(start: RGB, end: RGB, t: float) -> RGB:
    clamped = max(0.0, min(1.0, t))
    return (
        round(start[0] + (end[0] - start[0]) * clamped),
        round(start[1] + (end[1] - start[1]) * clamped),
        round(start[2] + (end[2] - start[2]) * clamped),
    )


def paint_gradient(text: str, start: RGB, end: RGB, bold: bool = False) -> str:
    if not text:
        return ""
    if len(text) == 1:
        return paint(start, text, bold=bold)
    steps = len(text) - 1
    parts = [
        f"{fg(lerp_rgb(start, end, idx / steps))}{ch}" if ch != " " else " "
        for idx, ch in enumerate(text)
    ]
    return f"{BOLD if bold else ''}{''.join(parts)}{RESET}"


def sanitize(text: str) -> str:
    plain = ANSI_RE.sub("", text)
    return "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in plain)


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def display_width(text: str) -> int:
    plain = ANSI_RE.sub("", text)
    return sum(char_width(ch) for ch in plain)


def truncate_ansi(text: str, max_width: int, ellipsis: str = "…") -> str:
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    ellipsis_w = display_width(ellipsis)
    if max_width <= ellipsis_w:
        return f"{ellipsis}{RESET}" if ellipsis_w <= max_width else ""

    target = max_width - ellipsis_w
    out: list[str] = []
    width = 0
    idx = 0
    length = len(text)
    while idx < length:
        match = ANSI_RE.match(text, idx)
        if match:
            out.append(match.group(0))
            idx = match.end()
            continue
        ch = text[idx]
        cw = char_width(ch)
        if width + cw > target:
            break
        out.append(ch)
        width += cw
        idx += 1
    out.append(ellipsis)
    out.append(RESET)
    return "".join(out)


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except ValueError:
            return None
        return parsed if parsed > 0 else None
    return None


def _tty_columns() -> int | None:
    for stream in (sys.stderr, sys.stdout, sys.stdin):
        try:
            cols = os.get_terminal_size(stream.fileno()).columns
        except (AttributeError, OSError, ValueError):
            continue
        if cols > 0:
            return cols

    try:
        tty_fd = os.open("/dev/tty", os.O_RDONLY)
    except OSError:
        return None
    try:
        cols = os.get_terminal_size(tty_fd).columns
    except OSError:
        return None
    finally:
        os.close(tty_fd)
    return cols if cols > 0 else None


def get_terminal_width(payload: dict) -> int | None:
    for key in ("width", "terminal_width", "columns"):
        width = _positive_int(payload.get(key))
        if width is not None:
            return width - WIDTH_MARGIN

    env_cols = _positive_int(os.environ.get("COLUMNS"))
    if env_cols is not None:
        return env_cols - WIDTH_MARGIN

    cols = _tty_columns()
    return (cols - WIDTH_MARGIN) if cols is not None else None


def to_non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)) and math.isfinite(value):
        return max(0, int(value))
    if isinstance(value, str):
        try:
            return max(0, int(value))
        except ValueError:
            return 0
    return 0


def to_optional_pct(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return max(0.0, min(100.0, parsed))


def scale_tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count // 1_000_000}.{(count % 1_000_000) // 100_000}M"
    if count >= 1_000:
        return f"{count // 1_000}.{(count % 1_000) // 100}K"
    return str(count)


def format_dir(cwd: str) -> str:
    if not cwd:
        return "~"
    home = os.path.expanduser("~")
    display = (
        "~" + cwd[len(home) :]
        if cwd == home or cwd.startswith(home + os.sep)
        else cwd
    )
    parts = [p for p in display.split(os.sep) if p]
    if display.startswith("~"):
        result = (
            os.path.join("~", "…", parts[-2], parts[-1])
            if len(parts) > 3
            else display
        )
    else:
        result = (
            os.path.join(os.sep, "…", parts[-2], parts[-1])
            if len(parts) > 3
            else display
        )
    return sanitize(result)


def _parse_branch_ab(line: str) -> tuple[int, int]:
    ahead = 0
    behind = 0
    for token in line[len("# branch.ab ") :].split():
        if token.startswith("+"):
            ahead = int(token[1:] or 0)
        elif token.startswith("-"):
            behind = int(token[1:] or 0)
    return ahead, behind


def _parse_git_porcelain(stdout: str) -> GitInfo:
    branch = ""
    oid = ""
    ahead = behind = staged = modified = untracked = 0
    for line in stdout.splitlines():
        if line.startswith("# branch.head "):
            branch = line[len("# branch.head ") :].strip()
        elif line.startswith("# branch.oid "):
            oid = line[len("# branch.oid ") :].strip()
        elif line.startswith("# branch.ab "):
            ahead, behind = _parse_branch_ab(line)
        elif line.startswith(("1 ", "2 ")):
            xy = line.split(" ", 2)[1]
            staged += int(len(xy) >= 2 and xy[0] != ".")
            modified += int(len(xy) >= 2 and xy[1] != ".")
        elif line.startswith("u "):
            modified += 1
        elif line.startswith("? "):
            untracked += 1

    if branch == "(detached)":
        branch = f"@{oid[:7]}" if oid and oid != "(initial)" else "@HEAD"
    elif not branch:
        branch = "HEAD"
    return GitInfo(branch, staged, modified, untracked, ahead, behind)


def get_git_status(cwd: str) -> GitInfo | None:
    if not cwd or not os.path.isdir(cwd):
        return None
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                cwd,
                "status",
                "--porcelain=v2",
                "--branch",
            ],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return _parse_git_porcelain(proc.stdout)


def _format_git_dir(toplevel: str, prefix: str) -> str:
    root = toplevel.rstrip("/\\")
    repo_name = os.path.basename(root) or os.sep
    rel = prefix.strip("/")
    if not rel:
        return sanitize(repo_name)
    if repo_name == os.sep:
        return sanitize(f"{os.sep}{rel}")
    return sanitize(f"{repo_name}/{rel}")


def get_git_dir(cwd: str) -> str | None:
    if not cwd or not os.path.isdir(cwd):
        return None
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                cwd,
                "rev-parse",
                "--show-toplevel",
                "--show-prefix",
            ],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    lines = proc.stdout.splitlines()
    if not lines or not lines[0]:
        return None
    toplevel = lines[0]
    prefix = lines[1] if len(lines) > 1 else ""
    return _format_git_dir(toplevel, prefix)


def matches_quota_window(bucket_id: str, window: str) -> bool:
    lowered = bucket_id.lower()
    tokens = set(re.split(r"[^a-z0-9]+", lowered))
    if window == "5h":
        return (
            "5h" in tokens or "five_hour" in lowered or "five-hour" in lowered
        )
    return (
        "weekly" in tokens
        or "7d" in tokens
        or "seven_day" in lowered
        or "seven-day" in lowered
    )


def quota_remaining_pct(bucket: object) -> int | None:
    if not isinstance(bucket, dict) or bucket.get("disabled") is True:
        return None
    remaining = bucket.get("remaining_fraction")
    if (
        isinstance(remaining, bool)
        or not isinstance(remaining, (int, float))
        or not math.isfinite(remaining)
    ):
        return None
    clamped = max(0.0, min(1.0, float(remaining)))
    return round(clamped * 100.0)


def quota_reset_seconds(bucket: dict, now: datetime) -> float | None:
    raw_time = bucket.get("reset_time")
    if isinstance(raw_time, str):
        text = raw_time.strip()
        if text:
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            normalized = ISO_FRAC_RE.sub(
                lambda m: "." + m.group(1)[:6].ljust(6, "0"), text
            )
            try:
                reset_dt = datetime.fromisoformat(normalized)
            except ValueError:
                reset_dt = None
            if reset_dt is not None:
                if reset_dt.tzinfo is None:
                    reset_dt = reset_dt.replace(tzinfo=timezone.utc)
                delta = (reset_dt - now).total_seconds()
                return delta if delta > 0 else None

    raw_seconds = bucket.get("reset_in_seconds")
    if (
        not isinstance(raw_seconds, bool)
        and isinstance(raw_seconds, (int, float))
        and math.isfinite(raw_seconds)
    ):
        return float(raw_seconds) if raw_seconds > 0 else None
    return None


def format_reset_countdown(seconds: float | None) -> str | None:
    if seconds is None or not math.isfinite(seconds) or seconds <= 0:
        return None
    if seconds < 60:
        return "<1m"
    total_minutes = math.ceil(seconds / 60.0)
    if total_minutes < 60:
        return f"{total_minutes}m"
    total_hours, mins = divmod(total_minutes, 60)
    if total_hours < 24:
        return f"{total_hours}h" if mins == 0 else f"{total_hours}h{mins}m"
    days, hours = divmod(total_hours, 24)
    return f"{days}d" if hours == 0 else f"{days}d{hours}h"


def select_quota_window(
    quota: dict,
    window: str,
    preferred_prefixes: tuple[str, ...],
    now: datetime | None = None,
) -> QuotaWindow | None:
    now_utc = now or datetime.now(timezone.utc)
    fallback: QuotaWindow | None = None
    for bucket_id, bucket in quota.items():
        if not isinstance(bucket_id, str) or not matches_quota_window(
            bucket_id, window
        ):
            continue
        remaining_pct = quota_remaining_pct(bucket)
        if remaining_pct is None:
            continue
        item = QuotaWindow(
            remaining_pct=remaining_pct,
            reset_seconds=quota_reset_seconds(bucket, now_utc),
        )
        if preferred_prefixes and bucket_id.lower().startswith(
            preferred_prefixes
        ):
            return item
        if fallback is None:
            fallback = item
    return fallback


def quota_color(remaining_pct: int) -> RGB:
    if remaining_pct > 50:
        return C_OK
    if remaining_pct >= 20:
        return C_WARN
    return C_ERR


def extract_model_and_effort(model: dict) -> tuple[str, str | None]:
    raw_name = sanitize(
        str(model.get("display_name") or model.get("id") or "no model")
    ).strip() or "no model"
    raw_effort = str(model.get("effort") or "").strip()

    match = EFFORT_SUFFIX_RE.search(raw_name)
    if match:
        if not raw_effort:
            raw_effort = match.group(1)
        clean_name = raw_name[: match.start()].strip() or raw_name
    else:
        clean_name = raw_name

    if not raw_effort:
        return clean_name, None
    normalized = EFFORT_ALIASES.get(raw_effort.lower(), raw_effort.lower())
    return clean_name, normalized


def effort_meter(level: str | None) -> str:
    if not level:
        return ""
    if level == "max":
        text_rgb, surface_rgb = MAX_BADGE
        badge = f"{bg(surface_rgb)}{fg(text_rgb)}{BOLD} Max {RESET}"
        bars = "".join(f"{fg(c)}▰" for c in MAX_RAMP) + RESET
        return f"  {badge} {bars}"
    meta = EFFORT_META.get(level)
    if meta is None:
        return ""
    name, filled, color = meta
    filled_text = f"{name} " + "▰" * filled
    if level == "xhigh":
        rendered = paint_gradient(filled_text, *XHIGH_GRADIENT)
    else:
        rendered = paint(color, filled_text)
    empty = paint(C_TRACK, "▱" * (5 - filled)) if filled < 5 else ""
    return f"  {rendered}{empty}"


def build_agent_pair(payload: dict, model: dict) -> tuple[str, str]:
    clean_name, effort = extract_model_and_effort(model)
    left = paint(C_BRIGHT, clean_name, bold=True) + effort_meter(effort)

    right_parts: list[str] = []

    raw_mode = payload.get("cycle_mode")
    mode = (
        sanitize(raw_mode).strip()
        if isinstance(raw_mode, str) and raw_mode.strip()
        else "default"
    )
    if mode.lower() != "default":
        mode_label, mode_rgb = MODE_META.get(mode.lower(), (mode, C_PURPLE))
        right_parts.append(paint(mode_rgb, mode_label, bold=True))

    if payload.get("tool_confirmation_pending") is True:
        state_rgb, state_text = C_ERR, "▲ confirm"
    else:
        raw_state = payload.get("agent_state")
        state = (
            sanitize(raw_state).strip()
            if isinstance(raw_state, str) and raw_state.strip()
            else "idle"
        )
        state_rgb, state_text = STATE_MAP.get(
            state.lower(), (C_PURPLE, f"● {state}")
        )
    right_parts.append(paint(state_rgb, state_text, bold=True))

    subagents = payload.get("subagents")
    if isinstance(subagents, list):
        running = sum(
            1
            for item in subagents
            if isinstance(item, dict)
            and str(item.get("status") or "").strip().lower() == "running"
        )
        if running > 0:
            right_parts.append(
                f"{paint(C_TEXT, str(running))} {paint(C_SUBTLE, 'sub')}"
            )

    task_count = to_non_negative_int(payload.get("task_count"))
    if task_count > 0:
        right_parts.append(
            f"{paint(C_TEXT, str(task_count))} {paint(C_SUBTLE, 'bg')}"
        )

    return left, "  ".join(right_parts)


def build_workspace_pair(payload: dict) -> tuple[str, str]:
    loc_parts: list[str] = []
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        host = sanitize(socket.gethostname().split(".")[0])
        if host:
            loc_parts.append(paint(C_BLUE, f"@{host}", bold=True))

    workspace = payload.get("workspace")
    workspace = workspace if isinstance(workspace, dict) else {}
    cwd = workspace.get("current_dir") or payload.get("cwd") or ""
    cwd_str = str(cwd) if isinstance(cwd, str) else ""

    git = get_git_status(cwd_str)
    dir_text = (get_git_dir(cwd_str) if git else None) or format_dir(cwd_str)
    loc_parts.append(paint(C_TEXT, dir_text))
    location = "  ".join(loc_parts)

    if not git:
        return location, ""

    git_text = paint(C_OK, f"⎇ {sanitize(git.branch)}")
    counts: list[str] = []
    if git.staged:
        counts.append(f" {fg(C_OK)}+{git.staged}")
    if git.modified:
        counts.append(f" {fg(C_WARN)}~{git.modified}")
    if git.untracked:
        counts.append(f" {fg(C_ERR)}?{git.untracked}")
    if git.ahead:
        counts.append(f" {fg(C_CYAN)}↑{git.ahead}")
    if git.behind:
        counts.append(f" {fg(C_ORANGE)}↓{git.behind}")
    if counts:
        git_text += " " + "".join(counts) + RESET
    return location, git_text


def collect_budget_data(payload: dict, model: dict) -> BudgetData:
    ctx = payload.get("context_window")
    ctx = ctx if isinstance(ctx, dict) else {}
    pct = to_optional_pct(ctx.get("used_percentage"))
    in_tokens = to_non_negative_int(ctx.get("total_input_tokens"))
    out_tokens = to_non_negative_int(ctx.get("total_output_tokens"))

    quotas: list[tuple[str, QuotaWindow]] = []
    quota = payload.get("quota")
    if isinstance(quota, dict) and quota:
        hint = (
            f"{model.get('id') or ''} {model.get('display_name') or ''}".lower()
        )
        if "gemini" in hint:
            prefixes: tuple[str, ...] = ("gemini-", "gemini_")
        elif hint.strip():
            prefixes = ("3p-", "3p_", "claude-", "claude_", "gpt-", "gpt_")
        else:
            prefixes = ()
        now_utc = datetime.now(timezone.utc)
        for label, window in (("5h", "5h"), ("7d", "weekly")):
            q_win = select_quota_window(quota, window, prefixes, now_utc)
            if q_win is not None:
                quotas.append((label, q_win))

    return BudgetData(pct, in_tokens, out_tokens, tuple(quotas))


def format_context_meter(pct: float | None, blocks: int = 8) -> str:
    used = 0.0 if pct is None else max(0.0, min(100.0, pct))
    color = (
        C_MUTED
        if pct is None
        else (C_OK if used < 60.0 else (C_WARN if used <= 85.0 else C_ERR))
    )
    filled = int(round((used / 100.0) * blocks))
    label = "?" if pct is None else f"{used:.0f}%"
    return (
        paint(color, "▓" * filled)
        + paint(C_TRACK, "░" * (blocks - filled))
        + " "
        + paint(color, label, bold=True)
    )


def format_tokens_compact(in_tokens: int, out_tokens: int) -> str:
    in_s = scale_tokens(in_tokens)
    if out_tokens <= 0:
        return paint(C_CYAN, in_s)
    out_s = scale_tokens(out_tokens)
    return f"{paint(C_CYAN, in_s)}{paint(C_SUBTLE, '/')}{paint(C_CYAN, out_s)}"


def format_quota_entry(
    label: str, q_win: QuotaWindow, include_countdown: bool = True
) -> str:
    entry = paint(C_SUBTLE, f"{label} ") + paint(
        quota_color(q_win.remaining_pct), f"{q_win.remaining_pct}%", bold=True
    )
    if include_countdown:
        countdown = format_reset_countdown(q_win.reset_seconds)
        if countdown is not None:
            entry += paint(C_MUTED, f" {countdown}")
    return entry


def build_budget_pair(
    budget: BudgetData, blocks: int, countdown: bool
) -> tuple[str, str]:
    meter = format_context_meter(budget.pct, blocks=blocks)
    if budget.quotas:
        status = "  ".join(
            format_quota_entry(label, q_win, include_countdown=countdown)
            for label, q_win in budget.quotas
        )
    else:
        status = format_tokens_compact(budget.in_tokens, budget.out_tokens)
    return meter, status


def build_footer_label(payload: dict) -> str:
    bits: list[str] = []
    raw_version = payload.get("version")
    if isinstance(raw_version, str) and raw_version.strip():
        ver = sanitize(raw_version).strip()
        bits.append(ver if ver.startswith(("v", "V")) else f"v{ver}")
    bits.append(datetime.now().strftime("%H:%M"))
    return f" {'  '.join(bits)} "


def _join_pair(pair_items: tuple[str, str]) -> str:
    start, end = pair_items
    return f"{start}  {end}" if end else start


def render_matrix(
    width: int | None,
    agent: tuple[str, str],
    workspace: tuple[str, str],
    budget: BudgetData,
    foot: str,
) -> str:
    if width is not None and width < 5:
        return ""

    border = lambda text: paint(C_BORDER, text)
    rule = lambda n: border("─" * max(0, n))
    bar = border("│")

    def header(title: str, span: int) -> str:
        if span > len(title) + 4:
            return (
                rule(1)
                + paint(C_HEADER, f" {title} ")
                + rule(span - len(title) - 3)
            )
        return rule(span)

    def cell(text: str, span: int) -> str:
        value = truncate_ansi(text, span - 2)
        pad = max(0, span - 1 - display_width(value))
        return " " + value + RESET + (" " * pad)

    def pair(items: tuple[str, str], span: int) -> str:
        start, end = items
        if not end:
            return cell(start, span)
        room = span - 2 - display_width(end)
        if room < 3:
            return cell(end, span)
        text = truncate_ansi(start, room - 2)
        gap = max(0, room - display_width(text))
        return cell(text + (" " * gap) + end, span)

    def bottom(span: int) -> str:
        foot_w = display_width(foot)
        if span > foot_w + 2:
            return rule(span - foot_w - 1) + paint(C_SUBTLE, foot) + rule(1)
        return rule(span)

    full = build_budget_pair(budget, blocks=8, countdown=True)
    a = display_width(_join_pair(agent)) + 2
    b = max(display_width(_join_pair(full)) + 2, display_width(foot) + 3)
    workspace_min = display_width(_join_pair(workspace)) + 2
    workspace_width = max(28, workspace_min + 4)

    if width is None:
        w = workspace_width
        return "\n".join(
            (
                border("╭")
                + header("Agent", a)
                + border("┬")
                + header("Workspace", w)
                + border("┬")
                + header("Budget", b)
                + border("╮"),
                bar
                + pair(agent, a)
                + bar
                + pair(workspace, w)
                + bar
                + pair(full, b)
                + bar,
                border("╰")
                + rule(a)
                + border("┴")
                + rule(w)
                + border("┴")
                + bottom(b)
                + border("╯"),
            )
        )

    available = width - 2
    w = min(available - a - b - 2, workspace_width)
    if width >= THREE_COLUMN_MIN_WIDTH and w >= max(16, workspace_min):
        return "\n".join(
            (
                border("╭")
                + header("Agent", a)
                + border("┬")
                + header("Workspace", w)
                + border("┬")
                + header("Budget", b)
                + border("╮"),
                bar
                + pair(agent, a)
                + bar
                + pair(workspace, w)
                + bar
                + pair(full, b)
                + bar,
                border("╰")
                + rule(a)
                + border("┴")
                + rule(w)
                + border("┴")
                + bottom(b)
                + border("╯"),
            )
        )

    split = width >= TWO_COLUMN_MIN_WIDTH and (available - a - 1) >= max(
        20, display_width(workspace[1]) + 6
    )
    span = min(
        available,
        max(
            56,
            b,
            (a + 1 + workspace_width) if split else max(a, workspace_width),
        ),
    )
    summary = (
        full if b <= span else build_budget_pair(budget, blocks=4, countdown=False)
    )
    summary_text = _join_pair(summary)
    summary_row = (
        pair(summary, span)
        if display_width(summary_text) + 2 <= span
        else cell(summary_text, span)
    )
    rows = (
        [pair(agent, a) + bar + pair(workspace, span - a - 1)]
        if split
        else [pair(agent, span), pair(workspace, span)]
    )
    return "\n".join(
        (
            border("╭")
            + header("Agent & Workspace" if split else "Agent", span)
            + border("╮"),
            *(bar + row + bar for row in rows),
            bar + summary_row + bar,
            border("╰") + bottom(span) + border("╯"),
        )
    )


def build_statusline(payload: dict) -> str:
    model = payload.get("model")
    model = model if isinstance(model, dict) else {}

    agent = build_agent_pair(payload, model)
    workspace = build_workspace_pair(payload)
    budget = collect_budget_data(payload, model)
    foot = build_footer_label(payload)
    width = get_terminal_width(payload)

    return render_matrix(width, agent, workspace, budget, foot)


def main() -> int:
    raw = sys.stdin.read().strip()
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = {}

    if not isinstance(payload, dict):
        payload = {}

    output = build_statusline(payload)
    if output:
        sys.stdout.write(f"{output}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
