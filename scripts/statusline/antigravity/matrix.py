#!/usr/bin/env python3
"""Framed Matrix statusline script for Antigravity CLI (agy).

2D rounded Unicode bento grid with border-embedded section headers and footer.
Requires 24-bit truecolor terminal support; does not require a Nerd Font.
"""

import os
import re
import sys
import json
import math
import socket
import subprocess
import unicodedata
from datetime import datetime, timezone
from dataclasses import dataclass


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

QUOTA_WARN_PCT = 30
QUOTA_ALERT_PCT = 10
WIDTH_MARGIN = 2
TWO_COLUMN_MIN_WIDTH = 80
THREE_COLUMN_MIN_WIDTH = 104
AGENT_MIN_WIDTH = 24
WORKSPACE_MIN_WIDTH = 30

ANSI_RE = re.compile(r"\033\[[0-9;:]*m")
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
    "low": ("Low", 2, C_CYAN),
    "medium": ("Med", 3, C_WARN),
    "high": ("High", 4, (250, 148, 84)),
    "xhigh": ("XHigh", 5, C_ERR),
    "max": ("Max", 5, (255, 96, 128)),
}

STATE_MAP: dict[str, tuple[RGB, str, str]] = {
    "idle": (C_OK, "○", "idle"),
    "working": (C_WARN, "●", "work"),
    "thinking": (C_WARN, "●", "think"),
    "tool_use": (C_ORANGE, "●", "tool"),
    "reviewing": (C_CYAN, "●", "review"),
    "authenticating": (C_BLUE, "●", "auth"),
    "initializing": (C_PURPLE, "●", "init"),
    "error": (C_ERR, "▲", "err"),
}

MODE_COLORS: dict[str, RGB] = {
    "default": C_MUTED,
    "accept-edits": C_OK,
    "auto": C_ORANGE,
    "plan": C_CYAN,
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


def fg(rgb: RGB) -> str:
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def display_width(text: str) -> int:
    plain = ANSI_RE.sub("", text)
    width = 0
    for ch in plain:
        if unicodedata.combining(ch):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def truncate_ansi(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    target = max(1, max_width - 1)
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
        cw = (
            0
            if unicodedata.combining(ch)
            else (2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1)
        )
        if width + cw > target:
            break
        out.append(ch)
        width += cw
        idx += 1
    out.append("…")
    out.append(RESET)
    return "".join(out)


def pad_cell(text: str, target_width: int) -> str:
    w = display_width(text)
    if w >= target_width:
        return truncate_ansi(text, target_width)
    return text + " " * (target_width - w)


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
            return max(1, width - WIDTH_MARGIN)

    env_cols = _positive_int(os.environ.get("COLUMNS"))
    if env_cols is not None:
        return max(1, env_cols - WIDTH_MARGIN)

    cols = _tty_columns()
    return max(1, cols - WIDTH_MARGIN) if cols is not None else None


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


def to_clamped_pct(value: object) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(parsed):
        return 0.0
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
        if len(parts) > 3:
            return os.path.join("~", "…", parts[-2], parts[-1])
        return display
    if len(parts) > 3:
        return os.path.join(os.sep, "…", parts[-2], parts[-1])
    return display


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


def quota_reset_seconds(
    bucket: dict, now: datetime
) -> float | None:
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
    if remaining_pct <= QUOTA_ALERT_PCT:
        return C_ERR
    if remaining_pct <= QUOTA_WARN_PCT:
        return C_WARN
    return C_OK


def extract_model_and_effort(model: dict) -> tuple[str, str | None]:
    raw_name = str(
        model.get("display_name") or model.get("id") or "unknown"
    ).strip()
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


def build_agent_lines(payload: dict, model: dict) -> tuple[str, str]:
    clean_name, effort = extract_model_and_effort(model)
    line1 = f"{fg(C_BRIGHT)}{BOLD}{clean_name}{RESET}"
    if effort is not None:
        label, level, color = EFFORT_META.get(
            effort, (effort.capitalize(), 3, C_PURPLE)
        )
        pips = (
            f"{fg(color)}{'▰' * level}{fg(C_TRACK)}{'▱' * (5 - level)}{RESET}"
        )
        line1 += f"  {fg(color)}{label}{RESET} {pips}"

    if payload.get("tool_confirmation_pending") is True:
        state_rgb, dot, state_label = C_ERR, "▲", "confirm"
    else:
        raw_state = payload.get("agent_state")
        state = (
            raw_state.strip()
            if isinstance(raw_state, str) and raw_state.strip()
            else "idle"
        )
        state_rgb, dot, state_label = STATE_MAP.get(
            state.lower(), (C_PURPLE, "●", state)
        )

    raw_mode = payload.get("cycle_mode")
    mode = (
        raw_mode.strip()
        if isinstance(raw_mode, str) and raw_mode.strip()
        else "default"
    )
    mode_rgb = MODE_COLORS.get(mode.lower(), C_PURPLE)
    mode_part = f"{fg(C_MUTED)}mode:{RESET}{fg(mode_rgb)}{BOLD}{mode}{RESET}"

    state_part = f"{fg(state_rgb)}{BOLD}{dot} {state_label}{RESET}"

    subagents = payload.get("subagents")
    if isinstance(subagents, list):
        running = sum(
            1
            for item in subagents
            if isinstance(item, dict)
            and str(item.get("status") or "").strip().lower() == "running"
        )
        if running > 0:
            state_part += (
                f"  {fg(C_TEXT)}{running}{RESET} {fg(C_SUBTLE)}sub{RESET}"
            )

    task_count = to_non_negative_int(payload.get("task_count"))
    if task_count > 0:
        state_part += (
            f"  {fg(C_TEXT)}{task_count}{RESET} {fg(C_SUBTLE)}bg{RESET}"
        )

    line2 = f"{mode_part}  {state_part}"
    return line1, line2


def build_workspace_parts(payload: dict) -> tuple[str, str]:
    loc_parts: list[str] = []
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        host = socket.gethostname().split(".")[0]
        loc_parts.append(f"{fg(C_BLUE)}{BOLD}@{host}{RESET}")

    workspace = payload.get("workspace")
    workspace = workspace if isinstance(workspace, dict) else {}
    cwd = workspace.get("current_dir") or payload.get("cwd") or ""
    cwd_str = str(cwd) if isinstance(cwd, str) else ""
    loc_parts.append(f"{fg(C_TEXT)}{format_dir(cwd_str)}{RESET}")
    location_line = "  ".join(loc_parts)

    git = get_git_status(cwd_str)
    if not git:
        return location_line, ""

    git_text = f"{fg(C_OK)}⎇ {git.branch}{RESET}"
    counts: list[str] = []
    if git.staged:
        counts.append(f"{fg(C_OK)}+{git.staged}{RESET}")
    if git.modified:
        counts.append(f"{fg(C_WARN)}~{git.modified}{RESET}")
    if git.untracked:
        counts.append(f"{fg(C_ERR)}?{git.untracked}{RESET}")
    if git.ahead:
        counts.append(f"{fg(C_CYAN)}↑{git.ahead}{RESET}")
    if git.behind:
        counts.append(f"{fg(C_ORANGE)}↓{git.behind}{RESET}")
    if counts:
        git_text += "  " + " ".join(counts)
    return location_line, git_text


@dataclass(frozen=True)
class BudgetData:
    pct: float
    in_tokens: int
    out_tokens: int
    quotas: tuple[tuple[str, QuotaWindow], ...]


def collect_budget_data(payload: dict, model: dict) -> BudgetData:
    ctx = payload.get("context_window")
    ctx = ctx if isinstance(ctx, dict) else {}
    pct = to_clamped_pct(ctx.get("used_percentage"))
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


def format_context_meter(pct: float, blocks: int = 8) -> str:
    ctx_rgb = C_OK if pct < 60.0 else (C_WARN if pct <= 85.0 else C_ERR)
    filled = int(round((pct / 100.0) * blocks))
    bar = (
        f"{fg(ctx_rgb)}{'▓' * filled}"
        f"{fg(C_TRACK)}{'░' * (blocks - filled)}{RESET}"
    )
    return f"{bar} {fg(ctx_rgb)}{BOLD}{pct:.0f}%{RESET}"


def format_tokens(in_tokens: int, out_tokens: int, compact: bool = False) -> str:
    in_s = scale_tokens(in_tokens)
    if out_tokens <= 0:
        return (
            f"{fg(C_CYAN)}{in_s}{RESET}"
            if compact
            else f"{fg(C_CYAN)}{in_s}{RESET} {fg(C_SUBTLE)}in{RESET}"
        )
    out_s = scale_tokens(out_tokens)
    if compact:
        return (
            f"{fg(C_CYAN)}{in_s}{RESET}"
            f"{fg(C_SUBTLE)}/{RESET}"
            f"{fg(C_CYAN)}{out_s}{RESET}"
        )
    return (
        f"{fg(C_CYAN)}{in_s}{RESET} {fg(C_SUBTLE)}in{RESET}"
        f"  {fg(C_CYAN)}{out_s}{RESET} {fg(C_SUBTLE)}out{RESET}"
    )


def format_quota_entry(
    label: str, q_win: QuotaWindow, include_countdown: bool = True
) -> str:
    entry = (
        f"{fg(C_MUTED)}{label}{RESET} "
        f"{fg(quota_color(q_win.remaining_pct))}{BOLD}{q_win.remaining_pct}%{RESET}"
    )
    if include_countdown:
        countdown = format_reset_countdown(q_win.reset_seconds)
        if countdown is not None:
            entry += f" {fg(C_SUBTLE)}{countdown}{RESET}"
    return entry


def build_budget_lines(budget: BudgetData) -> tuple[str, str]:
    meter = format_context_meter(budget.pct, blocks=8)
    tokens = format_tokens(budget.in_tokens, budget.out_tokens, compact=False)

    if not budget.quotas:
        return meter, tokens

    q_entries = [
        format_quota_entry(label, q_win, include_countdown=True)
        for label, q_win in budget.quotas
    ]
    q_left = q_entries[0]
    q_right = q_entries[1] if len(q_entries) > 1 else ""

    col_a_w = max(display_width(meter), display_width(q_left))
    gutter = "   "
    line1 = f"{pad_cell(meter, col_a_w)}{gutter}{tokens}"
    line2 = (
        f"{pad_cell(q_left, col_a_w)}{gutter}{q_right}"
        if q_right
        else q_left
    )
    return line1, line2


def spread_two(
    left: str, right: str, target_width: int, min_gap: int = 3
) -> str:
    if not right:
        return left
    if not left:
        return right
    lw = display_width(left)
    rw = display_width(right)
    if lw + rw + min_gap <= target_width:
        return f"{left}{' ' * (target_width - lw - rw)}{right}"
    tight_gap = min(min_gap, 2)
    return f"{left}{' ' * tight_gap}{right}"


def align_two(
    left: str,
    right: str,
    target_width: int,
    align_col: int | None,
    min_gap: int = 3,
) -> str:
    if not right:
        return left
    if not left:
        return right
    if align_col is None:
        return spread_two(left, right, target_width, min_gap=min_gap)
    lw = display_width(left)
    rw = display_width(right)
    tight_gap = min(min_gap, 2)
    start = max(lw + tight_gap, min(align_col, target_width - rw))
    return f"{left}{' ' * (start - lw)}{right}"


def _build_combined_budget_line(
    budget: BudgetData, target_width: int
) -> tuple[str, int | None]:
    variants = (
        (8, False, True, "   ", "  "),
        (8, True, True, "  ", "  "),
        (6, True, True, "  ", "  "),
        (6, True, False, "  ", "  "),
    )
    candidate = ""
    candidate_quota_col: int | None = None
    for blocks, compact_tok, show_cd, sep, q_sep in variants:
        parts = [
            format_context_meter(budget.pct, blocks=blocks),
            format_tokens(
                budget.in_tokens, budget.out_tokens, compact=compact_tok
            ),
        ]
        if budget.quotas:
            q_text = q_sep.join(
                format_quota_entry(label, q_win, include_countdown=show_cd)
                for label, q_win in budget.quotas
            )
            parts.append(q_text)
        candidate = sep.join(parts)
        if len(parts) == 3:
            sep_w = display_width(sep)
            candidate_quota_col = (
                display_width(parts[0])
                + sep_w
                + display_width(parts[1])
                + sep_w
            )
        else:
            candidate_quota_col = None
        if display_width(candidate) <= target_width:
            if len(parts) == 3:
                w0 = display_width(parts[0])
                w1 = display_width(parts[1])
                total_w = w0 + w1 + display_width(parts[2])
                spare = target_width - total_w
                if spare >= 6:
                    g1 = min(6, spare // 2)
                    g2 = min(6, spare - g1)
                    return (
                        f"{parts[0]}{' ' * g1}{parts[1]}{' ' * g2}{parts[2]}",
                        w0 + g1 + w1 + g2,
                    )
                return candidate, candidate_quota_col
            if len(parts) == 2:
                return (
                    spread_two(parts[0], parts[1], target_width, min_gap=3),
                    None,
                )
            return candidate, candidate_quota_col
    return candidate, candidate_quota_col


def build_combined_budget_line(budget: BudgetData, target_width: int) -> str:
    return _build_combined_budget_line(budget, target_width)[0]


def build_footer_label(payload: dict) -> str:
    bits: list[str] = []
    raw_version = payload.get("version")
    if isinstance(raw_version, str) and raw_version.strip():
        ver = raw_version.strip()
        bits.append(ver if ver.startswith(("v", "V")) else f"v{ver}")
    bits.append(datetime.now().strftime("%H:%M"))
    return f" {'  '.join(bits)} "


def _border_title(title: str, span: int, left_ch: str, right_ch: str) -> str:
    label = f" {title} "
    label_w = display_width(label)
    if span <= label_w + 2:
        return f"{fg(C_BORDER)}{left_ch}{'─' * max(0, span)}{right_ch}{RESET}"
    rem = span - label_w - 1
    return (
        f"{fg(C_BORDER)}{left_ch}─{RESET}"
        f"{fg(C_HEADER)}{label}{RESET}"
        f"{fg(C_BORDER)}{'─' * rem}{right_ch}{RESET}"
    )


def _bottom_segment(span: int, foot_label: str, right_corner: str) -> str:
    foot_w = display_width(foot_label)
    if span > foot_w + 2:
        return (
            f"{fg(C_BORDER)}{'─' * (span - foot_w - 1)}{RESET}"
            f"{fg(C_SUBTLE)}{foot_label}{RESET}"
            f"{fg(C_BORDER)}─{right_corner}{RESET}"
        )
    return f"{fg(C_BORDER)}{'─' * max(0, span)}{right_corner}{RESET}"


def _allocate_three_columns(
    inner_total: int,
    need_agent: int,
    need_workspace: int,
    need_budget: int,
    foot_min: int,
) -> tuple[int, int, int] | None:
    agent_floor = max(AGENT_MIN_WIDTH, need_agent)
    budget_floor = max(need_budget, foot_min)
    if inner_total < agent_floor + budget_floor + WORKSPACE_MIN_WIDTH:
        return None

    agent_cap = max(agent_floor, min(36, int(inner_total * 0.28)))
    budget_cap = max(budget_floor, min(44, int(inner_total * 0.36)))

    agent_w = min(agent_cap, agent_floor + 2)
    budget_w = min(budget_cap, budget_floor + 2)
    workspace_w = inner_total - agent_w - budget_w

    if workspace_w < need_workspace:
        deficit = need_workspace - workspace_w
        spare_budget = max(0, budget_w - budget_floor)
        take_budget = min(deficit, spare_budget)
        budget_w -= take_budget
        workspace_w += take_budget
        deficit -= take_budget

        if deficit > 0:
            spare_agent = max(0, agent_w - agent_floor)
            take_agent = min(deficit, spare_agent)
            agent_w -= take_agent
            workspace_w += take_agent

    if workspace_w < WORKSPACE_MIN_WIDTH:
        return None
    workspace_cap = max(WORKSPACE_MIN_WIDTH, need_workspace + 2)
    workspace_w = min(workspace_w, workspace_cap)
    return agent_w, workspace_w, budget_w


def _allocate_two_columns(
    inner_total: int, need_agent: int, need_right: int, foot_min: int
) -> tuple[int, int]:
    agent_floor = max(AGENT_MIN_WIDTH, need_agent)
    max_agent_share = max(AGENT_MIN_WIDTH, int(inner_total * 0.33))
    target_agent = min(agent_floor + 2, max(agent_floor, max_agent_share))
    min_right = max(42, foot_min)
    agent_w = max(AGENT_MIN_WIDTH, min(target_agent, inner_total - min_right))
    right_w = inner_total - agent_w

    if need_right > right_w and agent_w > agent_floor:
        borrow = min(need_right - right_w, agent_w - agent_floor)
        agent_w -= borrow
        right_w += borrow

    return agent_w, right_w


def build_statusline(payload: dict) -> str:
    model = payload.get("model")
    model = model if isinstance(model, dict) else {}

    a1, a2 = build_agent_lines(payload, model)
    w1, w2 = build_workspace_parts(payload)
    budget = collect_budget_data(payload, model)
    b1, b2 = build_budget_lines(budget)
    foot_label = build_footer_label(payload)

    max_width = get_terminal_width(payload)
    need_agent = max(display_width(a1), display_width(a2)) + 2
    need_workspace = max(display_width(w1), display_width(w2)) + 2
    need_budget = max(display_width(b1), display_width(b2)) + 2
    foot_min = display_width(foot_label) + 4

    three_cols: tuple[int, int, int] | None = None
    if max_width is None:
        three_cols = (
            max(AGENT_MIN_WIDTH, need_agent + 2),
            max(36, need_workspace + 4),
            max(need_budget + 2, foot_min),
        )
    elif max_width >= THREE_COLUMN_MIN_WIDTH:
        three_cols = _allocate_three_columns(
            max_width - 4,
            need_agent,
            need_workspace,
            need_budget,
            foot_min,
        )

    if three_cols is not None:
        agent_w, workspace_w, budget_w = three_cols
        top = (
            _border_title("Agent", agent_w, "╭", "")
            + _border_title("Workspace", workspace_w, "┬", "")
            + _border_title("Budget", budget_w, "┬", "╮")
        )
        row_a = (
            f"{fg(C_BORDER)}│{RESET} {pad_cell(a1, agent_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(w1, workspace_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(b1, budget_w - 2)} "
            f"{fg(C_BORDER)}│{RESET}"
        )
        row_b = (
            f"{fg(C_BORDER)}│{RESET} {pad_cell(a2, agent_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(w2, workspace_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(b2, budget_w - 2)} "
            f"{fg(C_BORDER)}│{RESET}"
        )
        bot = (
            f"{fg(C_BORDER)}╰{'─' * agent_w}┴{'─' * workspace_w}┴{RESET}"
            + _bottom_segment(budget_w, foot_label, "╯")
        )
        return "\n".join((top, row_a, row_b, bot))

    if max_width is not None and max_width >= TWO_COLUMN_MIN_WIDTH:
        inner_total = max_width - 3
        combined_r1_min = (
            display_width(w1) + (display_width(w2) + 3 if w2 else 0) + 2
        )
        combined_r2_min = display_width(
            build_combined_budget_line(budget, inner_total)
        ) + 2
        need_right = max(combined_r1_min, combined_r2_min)
        left_w, right_w = _allocate_two_columns(
            inner_total, need_agent, need_right, foot_min
        )
        r2, quota_col = _build_combined_budget_line(budget, right_w - 2)
        r1 = align_two(w1, w2, right_w - 2, quota_col, min_gap=3)
        top = _border_title("Agent", left_w, "╭", "") + _border_title(
            "Workspace & Budget", right_w, "┬", "╮"
        )
        row_a = (
            f"{fg(C_BORDER)}│{RESET} {pad_cell(a1, left_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(r1, right_w - 2)} "
            f"{fg(C_BORDER)}│{RESET}"
        )
        row_b = (
            f"{fg(C_BORDER)}│{RESET} {pad_cell(a2, left_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(r2, right_w - 2)} "
            f"{fg(C_BORDER)}│{RESET}"
        )
        bot = f"{fg(C_BORDER)}╰{'─' * left_w}┴{RESET}" + _bottom_segment(
            right_w, foot_label, "╯"
        )
        return "\n".join((top, row_a, row_b, bot))

    inner = max(20, (max_width or 76) - 2)
    r2, quota_col = _build_combined_budget_line(budget, inner - 2)
    r1 = align_two(w1, w2, inner - 2, quota_col, min_gap=2)
    top = _border_title("Agent", inner, "╭", "╮")
    mid = _border_title("Workspace & Budget", inner, "├", "┤")
    bot = f"{fg(C_BORDER)}╰{RESET}" + _bottom_segment(inner, foot_label, "╯")
    return "\n".join(
        (
            top,
            f"{fg(C_BORDER)}│{RESET} {pad_cell(a1, inner - 2)} {fg(C_BORDER)}│{RESET}",
            f"{fg(C_BORDER)}│{RESET} {pad_cell(a2, inner - 2)} {fg(C_BORDER)}│{RESET}",
            mid,
            f"{fg(C_BORDER)}│{RESET} {pad_cell(r1, inner - 2)} {fg(C_BORDER)}│{RESET}",
            f"{fg(C_BORDER)}│{RESET} {pad_cell(r2, inner - 2)} {fg(C_BORDER)}│{RESET}",
            bot,
        )
    )


def main() -> int:
    raw = sys.stdin.read().strip()
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = {}

    if not isinstance(payload, dict):
        payload = {}

    sys.stdout.write(f"{build_statusline(payload)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
