#!/usr/bin/env python3
"""Minimal Editorial statusline script for Antigravity CLI (agy).

Zero-chrome single-line typographic flow with warm ink palette and natural connectors.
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
from datetime import datetime
from dataclasses import dataclass


RGB = tuple[int, int, int]

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
ITALIC = "\033[3m"
UNDERLINE = "\033[4m"

# Warm paper-and-ink 24-bit palette
C_INK: RGB = (234, 229, 220)
C_STONE: RGB = (138, 132, 124)
C_FAINT: RGB = (94, 90, 84)
C_SAGE: RGB = (146, 196, 148)
C_OCHRE: RGB = (228, 184, 102)
C_AMBER: RGB = (228, 152, 98)
C_TERRA: RGB = (226, 118, 104)
C_SLATE: RGB = (134, 174, 206)
C_PLUM: RGB = (192, 158, 206)

QUOTA_WARN_PCT = 30
QUOTA_ALERT_PCT = 10
WIDTH_MARGIN = 2

ANSI_RE = re.compile(r"\033\[[0-9;:]*m")
EFFORT_SUFFIX_RE = re.compile(
    r"\s*[\(\[]\s*(off|none|minimal|min|low|medium|med|high|max|xhigh)\s*[\)\]]\s*$",
    re.IGNORECASE,
)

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

EFFORT_STYLE: dict[str, tuple[str, str, RGB, str]] = {
    "off": ("○", "off", C_FAINT, DIM + ITALIC),
    "minimal": ("◇", "min", C_STONE, ""),
    "low": ("◈", "low", C_SLATE, ""),
    "medium": ("◈", "med", C_OCHRE, BOLD),
    "high": ("◆", "high", (232, 146, 94), BOLD),
    "xhigh": ("✦", "xhigh", C_TERRA, BOLD),
    "max": ("✦", "max", (242, 98, 106), BOLD + UNDERLINE),
}

STATE_MAP: dict[str, tuple[RGB, str, str]] = {
    "idle": (C_SAGE, "○", "idle"),
    "working": (C_OCHRE, "●", "work"),
    "thinking": (C_OCHRE, "●", "think"),
    "tool_use": (C_AMBER, "●", "tool"),
    "reviewing": (C_SLATE, "●", "review"),
    "authenticating": (C_SLATE, "●", "auth"),
    "initializing": (C_PLUM, "●", "init"),
    "error": (C_TERRA, "◆", "err"),
}

MODE_COLORS: dict[str, RGB] = {
    "default": C_STONE,
    "accept-edits": C_SAGE,
    "auto": C_AMBER,
    "plan": C_SLATE,
}


@dataclass(frozen=True)
class GitInfo:
    branch: str
    staged: int = 0
    modified: int = 0
    untracked: int = 0
    ahead: int = 0
    behind: int = 0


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


def select_quota_remaining_pct(
    quota: dict, window: str, preferred_prefixes: tuple[str, ...]
) -> int | None:
    fallback: int | None = None
    for bucket_id, bucket in quota.items():
        if not isinstance(bucket_id, str) or not matches_quota_window(
            bucket_id, window
        ):
            continue
        remaining_pct = quota_remaining_pct(bucket)
        if remaining_pct is None:
            continue
        if preferred_prefixes and bucket_id.lower().startswith(
            preferred_prefixes
        ):
            return remaining_pct
        if fallback is None:
            fallback = remaining_pct
    return fallback


def quota_color(remaining_pct: int) -> RGB:
    if remaining_pct <= QUOTA_ALERT_PCT:
        return C_TERRA
    if remaining_pct <= QUOTA_WARN_PCT:
        return C_OCHRE
    return C_SAGE


def extract_model_and_effort(model: dict) -> tuple[str, str | None]:
    raw_name = str(model.get("display_name") or model.get("id") or "unknown").strip()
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


def build_state_chunk(payload: dict) -> str:
    if payload.get("tool_confirmation_pending") is True:
        state_rgb, sym, label = C_TERRA, "◆", "confirm"
    else:
        raw_state = payload.get("agent_state")
        state = (
            raw_state.strip()
            if isinstance(raw_state, str) and raw_state.strip()
            else "idle"
        )
        state_rgb, sym, label = STATE_MAP.get(state.lower(), (C_PLUM, "●", state))

    text = f"{fg(state_rgb)}{BOLD}{sym} {label}{RESET}"

    extras: list[str] = []
    subagents = payload.get("subagents")
    if isinstance(subagents, list):
        running = sum(
            1
            for item in subagents
            if isinstance(item, dict)
            and str(item.get("status") or "").strip().lower() == "running"
        )
        if running > 0:
            extras.append(f"{running} sub")

    task_count = to_non_negative_int(payload.get("task_count"))
    if task_count > 0:
        extras.append(f"{task_count} bg")

    if extras:
        text += f" {fg(C_STONE)}({', '.join(extras)}){RESET}"
    return text


def build_model_chunk(payload: dict, model: dict) -> str:
    clean_name, effort = extract_model_and_effort(model)
    text = f"{fg(C_INK)}{BOLD}{clean_name}{RESET}"
    if effort is not None:
        glyph, label, color, weight = EFFORT_STYLE.get(
            effort, ("◈", effort, C_PLUM, BOLD)
        )
        text += f" {fg(color)}{weight}{glyph} {label}{RESET}"

    raw_mode = payload.get("cycle_mode")
    mode = (
        raw_mode.strip()
        if isinstance(raw_mode, str) and raw_mode.strip()
        else "default"
    )
    mode_rgb = MODE_COLORS.get(mode.lower(), C_PLUM)
    text += f" {fg(C_FAINT)}/{RESET}{fg(mode_rgb)}{ITALIC}{mode}{RESET}"
    return text


def build_location_chunk(payload: dict) -> str:
    workspace = payload.get("workspace")
    workspace = workspace if isinstance(workspace, dict) else {}
    cwd = workspace.get("current_dir") or payload.get("cwd") or ""
    cwd_str = str(cwd) if isinstance(cwd, str) else ""
    dir_display = format_dir(cwd_str)

    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        host = socket.gethostname().split(".")[0]
        path_text = f"{fg(C_SLATE)}@{host}{fg(C_FAINT)}:{RESET}{fg(C_INK)}{dir_display}{RESET}"
    else:
        path_text = f"{fg(C_INK)}{dir_display}{RESET}"

    text = f"{fg(C_STONE)}in{RESET} {path_text}"

    git = get_git_status(cwd_str)
    if git:
        text += f" {fg(C_STONE)}on{RESET} {fg(C_SAGE)}{BOLD}{git.branch}{RESET}"
        counts: list[str] = []
        if git.staged:
            counts.append(f"{fg(C_SAGE)}+{git.staged}{RESET}")
        if git.modified:
            counts.append(f"{fg(C_OCHRE)}~{git.modified}{RESET}")
        if git.untracked:
            counts.append(f"{fg(C_TERRA)}?{git.untracked}{RESET}")
        if git.ahead:
            counts.append(f"{fg(C_SLATE)}↑{git.ahead}{RESET}")
        if git.behind:
            counts.append(f"{fg(C_AMBER)}↓{git.behind}{RESET}")
        if counts:
            text += f" {fg(C_FAINT)}({RESET}{' '.join(counts)}{fg(C_FAINT)}){RESET}"
    return text


def build_usage_chunk(payload: dict) -> str:
    ctx = payload.get("context_window")
    ctx = ctx if isinstance(ctx, dict) else {}
    pct = to_clamped_pct(ctx.get("used_percentage"))
    ctx_rgb = C_SAGE if pct < 60.0 else (C_OCHRE if pct <= 85.0 else C_TERRA)
    dots_on = int(round((pct / 100.0) * 5))
    dots = f"{fg(ctx_rgb)}{'●' * dots_on}{fg(C_FAINT)}{'○' * (5 - dots_on)}{RESET}"
    ctx_text = f"{fg(C_STONE)}ctx{RESET} {dots} {fg(ctx_rgb)}{pct:.0f}%{RESET}"

    in_tokens = to_non_negative_int(ctx.get("total_input_tokens"))
    out_tokens = to_non_negative_int(ctx.get("total_output_tokens"))
    tok_text = f"{fg(C_INK)}{scale_tokens(in_tokens)}{fg(C_STONE)} in{RESET}"
    if out_tokens > 0:
        tok_text += (
            f" {fg(C_FAINT)}/{RESET} "
            f"{fg(C_INK)}{scale_tokens(out_tokens)}{fg(C_STONE)} out{RESET}"
        )
    return f"{ctx_text} {fg(C_FAINT)}({RESET}{tok_text}{fg(C_FAINT)}){RESET}"


def build_quota_chunk(payload: dict, model: dict) -> str | None:
    quota = payload.get("quota")
    if not isinstance(quota, dict) or not quota:
        return None
    hint = f"{model.get('id') or ''} {model.get('display_name') or ''}".lower()
    if "gemini" in hint:
        prefixes: tuple[str, ...] = ("gemini-", "gemini_")
    elif hint.strip():
        prefixes = ("3p-", "3p_", "claude-", "claude_", "gpt-", "gpt_")
    else:
        prefixes = ()

    parts: list[str] = []
    for label, window in (("5h", "5h"), ("7d", "weekly")):
        remaining = select_quota_remaining_pct(quota, window, prefixes)
        if remaining is not None:
            parts.append(
                f"{fg(C_STONE)}{label}{RESET} {fg(quota_color(remaining))}{remaining}%{RESET}"
            )
    if not parts:
        return None
    return f" {fg(C_FAINT)}/{RESET} ".join(parts)


def build_tail_chunk(payload: dict) -> str:
    parts: list[str] = []
    raw_version = payload.get("version")
    if isinstance(raw_version, str) and raw_version.strip():
        ver = raw_version.strip()
        label = ver if ver.startswith(("v", "V")) else f"v{ver}"
        parts.append(f"{fg(C_FAINT)}{label}{RESET}")
    parts.append(f"{fg(C_STONE)}{datetime.now().strftime('%H:%M')}{RESET}")
    return " ".join(parts)


def wrap_chunks(chunks: list[str], max_width: int | None, joiner: str) -> str:
    if not chunks:
        return ""
    if max_width is None:
        return joiner.join(chunks)

    joiner_w = display_width(joiner)
    lines: list[list[str]] = []
    current: list[str] = []
    current_w = 0

    for chunk in chunks:
        cw = display_width(chunk)
        added = cw if not current else joiner_w + cw
        if current and current_w + added > max_width:
            lines.append(current)
            current = [chunk]
            current_w = cw
        else:
            current.append(chunk)
            current_w += added

    if current:
        lines.append(current)
    return "\n".join(joiner.join(line) for line in lines)


def build_statusline(payload: dict) -> str:
    model = payload.get("model")
    model = model if isinstance(model, dict) else {}

    chunks: list[str] = [
        build_state_chunk(payload),
        build_model_chunk(payload, model),
        build_location_chunk(payload),
        build_usage_chunk(payload),
    ]

    quota_chunk = build_quota_chunk(payload, model)
    if quota_chunk:
        chunks.append(quota_chunk)

    chunks.append(build_tail_chunk(payload))

    max_width = get_terminal_width(payload)
    return wrap_chunks(chunks, max_width, f"  {fg(C_FAINT)}·{RESET}  ")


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
