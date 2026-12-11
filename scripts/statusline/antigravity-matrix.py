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
TWO_COLUMN_MIN_WIDTH = 88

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
    "off": ("OFF", 0, C_MUTED),
    "minimal": ("MIN", 1, (150, 162, 188)),
    "low": ("LOW", 2, C_CYAN),
    "medium": ("MED", 3, C_WARN),
    "high": ("HIGH", 4, (250, 148, 84)),
    "xhigh": ("XHIGH", 5, C_ERR),
    "max": ("MAX", 5, (255, 96, 128)),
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
            effort, (effort.upper(), 3, C_PURPLE)
        )
        pips = (
            f"{fg(color)}{'▰' * level}{fg(C_TRACK)}{'▱' * (5 - level)}{RESET}"
        )
        line1 += f"  {fg(color)}{BOLD}{label}{RESET} {pips}"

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
                f" {fg(C_MUTED)}·{RESET} {fg(C_TEXT)}{running} sub{RESET}"
            )

    task_count = to_non_negative_int(payload.get("task_count"))
    if task_count > 0:
        state_part += (
            f" {fg(C_MUTED)}·{RESET} {fg(C_TEXT)}{task_count} bg{RESET}"
        )

    line2 = f"{mode_part}  {state_part}"
    return line1, line2


def build_workspace_lines(payload: dict, model: dict) -> tuple[str, str]:
    env_parts: list[str] = []
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        host = socket.gethostname().split(".")[0]
        env_parts.append(f"{fg(C_BLUE)}{BOLD}@{host}{RESET}")

    workspace = payload.get("workspace")
    workspace = workspace if isinstance(workspace, dict) else {}
    cwd = workspace.get("current_dir") or payload.get("cwd") or ""
    cwd_str = str(cwd) if isinstance(cwd, str) else ""
    env_parts.append(f"{fg(C_TEXT)}{format_dir(cwd_str)}{RESET}")

    git = get_git_status(cwd_str)
    if git:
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
            git_text += " " + " ".join(counts)
        env_parts.append(git_text)
    line1 = "  ".join(env_parts)

    ctx = payload.get("context_window")
    ctx = ctx if isinstance(ctx, dict) else {}
    pct = to_clamped_pct(ctx.get("used_percentage"))
    ctx_rgb = C_OK if pct < 60.0 else (C_WARN if pct <= 85.0 else C_ERR)
    filled = int(round((pct / 100.0) * 8))
    bar = f"{fg(ctx_rgb)}{'▓' * filled}{fg(C_TRACK)}{'░' * (8 - filled)}{RESET}"

    budget_parts = [f"{bar} {fg(ctx_rgb)}{BOLD}{pct:.0f}%{RESET}"]

    in_tokens = to_non_negative_int(ctx.get("total_input_tokens"))
    out_tokens = to_non_negative_int(ctx.get("total_output_tokens"))
    tok_text = (
        f"{fg(C_CYAN)}{scale_tokens(in_tokens)}{RESET}{fg(C_MUTED)}in{RESET}"
    )
    if out_tokens > 0:
        tok_text += (
            f"{fg(C_MUTED)}/{RESET}"
            f"{fg(C_CYAN)}{scale_tokens(out_tokens)}{RESET}{fg(C_MUTED)}out{RESET}"
        )
    budget_parts.append(tok_text)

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
        q_parts: list[str] = []
        for label, window in (("5h", "5h"), ("7d", "weekly")):
            q_win = select_quota_window(quota, window, prefixes, now_utc)
            if q_win is not None:
                entry = (
                    f"{fg(C_MUTED)}{label}:{RESET}"
                    f"{fg(quota_color(q_win.remaining_pct))}{q_win.remaining_pct}%{RESET}"
                )
                countdown = format_reset_countdown(q_win.reset_seconds)
                if countdown is not None:
                    entry += f"{fg(C_MUTED)}({countdown}){RESET}"
                q_parts.append(entry)
        if q_parts:
            budget_parts.append(" ".join(q_parts))

    line2 = f" {fg(C_BORDER)}│{RESET} ".join(budget_parts)
    return line1, line2


def build_footer_label(payload: dict) -> str:
    bits: list[str] = []
    raw_version = payload.get("version")
    if isinstance(raw_version, str) and raw_version.strip():
        ver = raw_version.strip()
        bits.append(ver if ver.startswith(("v", "V")) else f"v{ver}")
    bits.append(datetime.now().strftime("%H:%M"))
    return f" {' · '.join(bits)} "


def _border_title(title: str, span: int, left_ch: str, right_ch: str) -> str:
    label = f" {title} "
    label_w = display_width(label)
    if span <= label_w + 2:
        return f"{fg(C_BORDER)}{left_ch}{'─' * max(0, span)}{right_ch}{RESET}"
    rem = span - label_w - 1
    return (
        f"{fg(C_BORDER)}{left_ch}─{RESET}"
        f"{fg(C_HEADER)}{BOLD}{label}{RESET}"
        f"{fg(C_BORDER)}{'─' * rem}{right_ch}{RESET}"
    )


def _bottom_segment(span: int, foot_label: str, right_corner: str) -> str:
    foot_w = display_width(foot_label)
    if span > foot_w + 2:
        return (
            f"{fg(C_BORDER)}{'─' * (span - foot_w - 1)}{RESET}"
            f"{fg(C_MUTED)}{foot_label}{RESET}"
            f"{fg(C_BORDER)}─{right_corner}{RESET}"
        )
    return f"{fg(C_BORDER)}{'─' * max(0, span)}{right_corner}{RESET}"


def build_statusline(payload: dict) -> str:
    model = payload.get("model")
    model = model if isinstance(model, dict) else {}

    l1, l2 = build_agent_lines(payload, model)
    r1, r2 = build_workspace_lines(payload, model)
    foot_label = build_footer_label(payload)

    max_width = get_terminal_width(payload)
    need_left = max(display_width(l1), display_width(l2)) + 2
    need_right = max(display_width(r1), display_width(r2)) + 2

    if max_width is None:
        left_w = max(32, need_left)
        right_w = max(44, need_right, display_width(foot_label) + 4)
        use_two_col = True
    elif max_width >= TWO_COLUMN_MIN_WIDTH:
        inner_total = max_width - 3
        min_right = min(need_right, max(44, int(inner_total * 0.48)))
        left_w = max(
            32,
            min(
                max(need_left, int(inner_total * 0.40)), inner_total - min_right
            ),
        )
        right_w = inner_total - left_w
        if need_right > right_w:
            min_left = max(32, need_left)
            if left_w > min_left:
                borrow = min(need_right - right_w, left_w - min_left)
                left_w -= borrow
                right_w += borrow
        use_two_col = True
    else:
        use_two_col = False

    if use_two_col:
        top = _border_title("AGENT", left_w, "╭", "") + _border_title(
            "WORKSPACE & BUDGET", right_w, "┬", "╮"
        )
        row_a = (
            f"{fg(C_BORDER)}│{RESET} {pad_cell(l1, left_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(r1, right_w - 2)} "
            f"{fg(C_BORDER)}│{RESET}"
        )
        row_b = (
            f"{fg(C_BORDER)}│{RESET} {pad_cell(l2, left_w - 2)} "
            f"{fg(C_BORDER)}│{RESET} {pad_cell(r2, right_w - 2)} "
            f"{fg(C_BORDER)}│{RESET}"
        )
        bot = f"{fg(C_BORDER)}╰{'─' * left_w}┴{RESET}" + _bottom_segment(
            right_w, foot_label, "╯"
        )
        return "\n".join((top, row_a, row_b, bot))

    inner = max(20, (max_width or 76) - 2)
    top = _border_title("AGENT", inner, "╭", "╮")
    mid = _border_title("WORKSPACE & BUDGET", inner, "├", "┤")
    bot = f"{fg(C_BORDER)}╰{RESET}" + _bottom_segment(inner, foot_label, "╯")
    return "\n".join(
        (
            top,
            f"{fg(C_BORDER)}│{RESET} {pad_cell(l1, inner - 2)} {fg(C_BORDER)}│{RESET}",
            f"{fg(C_BORDER)}│{RESET} {pad_cell(l2, inner - 2)} {fg(C_BORDER)}│{RESET}",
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
