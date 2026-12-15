#!/usr/bin/env python3
"""Custom Powerline statusline script for Antigravity CLI (agy)."""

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
DIM = "\033[2m"
NO_BOLD = "\033[22m"
ITALIC = "\033[3m"
UNDERLINE = "\033[4m"

# Powerline & Powerline Extra Nerd Font glyphs (BMP range)
PL_LEFT_CAP = "\ue0b6"
PL_RIGHT_CAP = "\ue0b4"
PL_SEP = "\ue0b0"
PL_SLASH_SEP = "\ue0b8"
PL_PIXEL_SEP = "\ue0c4"
PL_FLAME_SEP = "\ue0c0"

ICON_DIR = "\uf07c"
ICON_GIT = "\ue725"
ICON_CLOCK = "\uf017"
ICON_HOST = "\uf233"
ICON_MODEL = "\uf0e7"
ICON_CTX = "\uf080"
ICON_IDLE = "\uf00c"
ICON_WORK = "\uf085"
ICON_TOOL = "\uf0ad"
ICON_REVIEW = "\uf06e"
ICON_AUTH = "\uf084"
ICON_ERROR = "\uf06a"
ICON_CONFIRM = "\uf059"
ICON_OTHER = "\uf110"
ICON_MODE_DEFAULT = "\uf132"
ICON_MODE_ACCEPT = "\uf044"
ICON_MODE_AUTO = "\uf135"
ICON_MODE_PLAN = "\uf279"
ICON_MODE_OTHER = "\uf013"
ICON_VERSION = "\uf02b"

# Catppuccin Mocha-inspired 24-bit palette
BG_HOST = (137, 180, 250)  # Blue
FG_HOST = (24, 24, 37)
BG_DIR = (49, 50, 68)  # Surface0
FG_DIR = (205, 214, 244)
BG_GIT = (69, 71, 90)  # Surface1
FG_GIT = (166, 227, 161)
BG_TIME = (30, 30, 46)  # Base
FG_TIME = (166, 173, 200)

BG_MODEL = (203, 166, 247)  # Mauve
FG_MODEL = (24, 24, 37)
BG_STATE = (30, 30, 46)  # Base
FG_STATE_IDLE = (166, 227, 161)  # Green
FG_STATE_WORK = (249, 226, 175)  # Yellow
FG_STATE_TOOL = (250, 179, 135)  # Peach
FG_STATE_REVIEW = (137, 220, 235)  # Sky
FG_STATE_AUTH = (116, 199, 236)  # Sapphire
FG_STATE_ERROR = (243, 139, 168)  # Red
FG_STATE_CONFIRM = (235, 160, 172)  # Maroon
FG_STATE_OTHER = (180, 190, 254)  # Lavender
FG_STATE_SEP = (88, 91, 112)  # Surface2
BG_CTX = (49, 50, 68)
FG_CTX = (205, 214, 244)
BG_TOKENS = (69, 71, 90)
FG_TOKENS_NUM = (137, 220, 235)
FG_MUTED = (166, 173, 200)
BG_QUOTA = (49, 50, 68)
FG_QUOTA_RESET = (147, 153, 178)  # Overlay2
BG_MODE_DEFAULT = (88, 91, 112)  # Surface2
FG_MODE_DEFAULT = (205, 214, 244)
BG_MODE_ACCEPT = (148, 226, 213)  # Teal
BG_MODE_AUTO = (250, 179, 135)  # Peach
BG_MODE_PLAN = (116, 199, 236)  # Sapphire
BG_MODE_OTHER = (180, 190, 254)  # Lavender
FG_MODE_ACCENT = (24, 24, 37)
BG_VERSION = (49, 50, 68)  # Surface0
FG_VERSION = (166, 173, 200)

CTX_GREEN = (166, 227, 161)
CTX_YELLOW = (249, 226, 175)
CTX_RED = (243, 139, 168)

QUOTA_WARN_PCT = 30
QUOTA_ALERT_PCT = 10
WIDTH_MARGIN = 2
ANSI_RE = re.compile(r"\033\[[0-9;:]*m")
EFFORT_SUFFIX_RE = re.compile(
    r"\s*[\(\[]\s*(off|none|minimal|min|low|medium|med|high|max|xhigh)\s*[\)\]]\s*$",
    re.IGNORECASE,
)
ISO_FRAC_RE = re.compile(r"\.(\d+)(?=[+-]\d{2}:?\d{2}$|$)")


@dataclass(frozen=True)
class Segment:
    start_bg: RGB
    end_bg: RGB
    body: str
    right_sep: str = PL_SEP
    right_cap: str = PL_RIGHT_CAP


@dataclass(frozen=True)
class ModelTheme:
    start: RGB
    end: RGB
    icon: str


@dataclass(frozen=True)
class EffortStyle:
    stops: tuple[RGB, ...]
    label: str
    style: str
    fg_override: RGB | None
    in_sep: str = PL_SEP
    out_sep: str = PL_SEP
    right_cap: str = PL_RIGHT_CAP


# Model palettes matching available models (element spectra for Gemini 4 + Orchestrator + Claude)
MODEL_THEMES: tuple[tuple[str, ModelTheme], ...] = (
    ("neon", ModelTheme((255, 72, 52), (255, 148, 56), "\uf0e7")),
    ("carbon", ModelTheme((108, 118, 144), (154, 166, 192), "\uf1b2")),
    ("hydrogen", ModelTheme((238, 108, 178), (132, 202, 255), "\uf069")),
    ("orchestrator", ModelTheme((134, 118, 255), (116, 199, 236), "\uf0e8")),
    ("opus", ModelTheme((214, 108, 76), (240, 158, 112), "\uf135")),
    ("sonnet", ModelTheme((236, 152, 92), (250, 204, 146), "\uf001")),
)

DEFAULT_MODEL_THEME = ModelTheme(BG_MODEL, (180, 190, 254), ICON_MODEL)

EFFORT_STYLES: dict[str, EffortStyle] = {
    "off": EffortStyle(
        stops=((42, 43, 60), (42, 43, 60)),
        label="○ off",
        style=DIM + ITALIC,
        fg_override=FG_MUTED,
    ),
    "minimal": EffortStyle(
        stops=((82, 92, 118), (96, 108, 136)),
        label="◔ min",
        style="",
        fg_override=(222, 230, 248),
    ),
    "low": EffortStyle(
        stops=((84, 178, 198), (116, 214, 216)),
        label="◑ low",
        style=BOLD,
        fg_override=FG_MODEL,
        in_sep=PL_SLASH_SEP,
        out_sep=PL_SLASH_SEP,
    ),
    "medium": EffortStyle(
        stops=((242, 194, 86), (252, 224, 124)),
        label="◕ med",
        style=BOLD,
        fg_override=FG_MODEL,
        in_sep=PL_PIXEL_SEP,
        out_sep=PL_SEP,
    ),
    "high": EffortStyle(
        stops=((250, 124, 62), (242, 74, 134)),
        label="● high",
        style=BOLD,
        fg_override=(255, 250, 245),
        in_sep=PL_FLAME_SEP,
        out_sep=PL_FLAME_SEP,
        right_cap=PL_FLAME_SEP,
    ),
    "xhigh": EffortStyle(
        stops=((240, 68, 96), (216, 78, 174), (156, 96, 242)),
        label="✦ XHIGH",
        style=BOLD + UNDERLINE,
        fg_override=(255, 250, 255),
        in_sep=PL_FLAME_SEP,
        out_sep=PL_FLAME_SEP,
        right_cap=PL_FLAME_SEP,
    ),
    "max": EffortStyle(
        stops=((236, 48, 86), (255, 142, 44), (255, 228, 118)),
        label="✦ MAX",
        style=BOLD + UNDERLINE,
        fg_override=None,
        in_sep=PL_FLAME_SEP,
        out_sep=PL_FLAME_SEP,
        right_cap=PL_FLAME_SEP,
    ),
}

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


def fg(rgb: RGB) -> str:
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def bg(rgb: RGB) -> str:
    return f"\033[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def lerp_rgb(c1: RGB, c2: RGB, t: float) -> RGB:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def multi_lerp(stops: tuple[RGB, ...], t: float) -> RGB:
    if len(stops) == 1:
        return stops[0]
    t = max(0.0, min(1.0, t))
    scaled = t * (len(stops) - 1)
    idx = min(int(scaled), len(stops) - 2)
    return lerp_rgb(stops[idx], stops[idx + 1], scaled - idx)


def contrast_fg(bg_rgb: RGB) -> RGB:
    luma = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
    return FG_MODEL if luma >= 132 else (245, 247, 255)


def gradient_bg_text(
    text: str,
    stops: tuple[RGB, ...],
    *,
    style: str = BOLD,
    fg_override: RGB | None = None,
) -> str:
    """Render text with a smooth per-character horizontal 24-bit background gradient."""
    if not text:
        return ""
    denom = max(1, len(text) - 1)
    parts: list[str] = []
    for idx, ch in enumerate(text):
        cell_bg = multi_lerp(stops, idx / denom)
        cell_fg = fg_override if fg_override is not None else contrast_fg(cell_bg)
        parts.append(f"{bg(cell_bg)}{fg(cell_fg)}{style}{ch}")
    return "".join(parts) + RESET


def solid_segment(seg_bg: RGB, text: str) -> Segment:
    return Segment(start_bg=seg_bg, end_bg=seg_bg, body=f"{bg(seg_bg)} {text} ")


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


def wrap_segments(
    segments: list[Segment], max_width: int | None
) -> list[list[Segment]]:
    if not segments:
        return []
    if max_width is None:
        return [segments]

    lines: list[list[Segment]] = []
    current: list[Segment] = []
    current_width = 2

    for segment in segments:
        seg_width = display_width(segment.body)
        added = seg_width if not current else seg_width + 1
        if current and current_width + added > max_width:
            lines.append(current)
            current = [segment]
            current_width = 2 + seg_width
        else:
            current.append(segment)
            current_width += added

    if current:
        lines.append(current)
    return lines


def render_powerline(segments: list[Segment]) -> str:
    """Render contiguous Powerline segments with rounded caps and custom transitions."""
    if not segments:
        return ""
    parts: list[str] = [f"{fg(segments[0].start_bg)}{PL_LEFT_CAP}"]
    for idx, seg in enumerate(segments):
        parts.append(seg.body)
        if idx + 1 < len(segments):
            next_seg = segments[idx + 1]
            parts.append(
                f"{RESET}{fg(seg.end_bg)}{bg(next_seg.start_bg)}{seg.right_sep}"
            )
        else:
            parts.append(f"{RESET}{fg(seg.end_bg)}{seg.right_cap}{RESET}")
    return "".join(parts)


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


def _parse_git_porcelain(stdout: str) -> dict:
    branch = ""
    oid = ""
    info = {
        "ahead": 0,
        "behind": 0,
        "staged": 0,
        "modified": 0,
        "untracked": 0,
    }
    for line in stdout.splitlines():
        if line.startswith("# branch.head "):
            branch = line[len("# branch.head ") :].strip()
        elif line.startswith("# branch.oid "):
            oid = line[len("# branch.oid ") :].strip()
        elif line.startswith("# branch.ab "):
            info["ahead"], info["behind"] = _parse_branch_ab(line)
        elif line.startswith(("1 ", "2 ")):
            xy = line.split(" ", 2)[1]
            info["staged"] += int(len(xy) >= 2 and xy[0] != ".")
            info["modified"] += int(len(xy) >= 2 and xy[1] != ".")
        elif line.startswith("u "):
            info["modified"] += 1
        elif line.startswith("? "):
            info["untracked"] += 1

    if branch == "(detached)":
        branch = f"@{oid[:7]}" if oid and oid != "(initial)" else "@HEAD"
    elif not branch:
        branch = "HEAD"
    return {"branch": branch, **info}


def get_git_status(cwd: str) -> dict | None:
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


def build_git_text(info: dict) -> str:
    pieces = [
        f"{fg(FG_GIT)}{BOLD}{ICON_GIT} {info['branch']}{RESET}{bg(BG_GIT)}"
    ]
    counts: list[str] = []
    if info["staged"]:
        counts.append(f"{fg((166, 227, 161))}+{info['staged']}")
    if info["modified"]:
        counts.append(f"{fg((249, 226, 175))}~{info['modified']}")
    if info["untracked"]:
        counts.append(f"{fg((243, 139, 168))}?{info['untracked']}")
    if info["ahead"]:
        counts.append(f"{fg((137, 220, 235))}↑{info['ahead']}")
    if info["behind"]:
        counts.append(f"{fg((250, 179, 135))}↓{info['behind']}")
    if counts:
        pieces.append(" " + " ".join(counts))
    return "".join(pieces)


def build_context_text(ctx: dict) -> str:
    pct = float(ctx.get("used_percentage") or 0.0)
    pct = max(0.0, min(100.0, pct))

    if pct < 60.0:
        bar_color = CTX_GREEN
    elif pct <= 85.0:
        bar_color = CTX_YELLOW
    else:
        bar_color = CTX_RED

    bar_width = 6
    filled = int(round((pct / 100.0) * bar_width))
    bar = "█" * filled + "░" * (bar_width - filled)
    return f"{fg(bar_color)}{ICON_CTX} {bar} {pct:.0f}%"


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


def scale_tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count // 1_000_000}.{(count % 1_000_000) // 100_000}M"
    if count >= 1_000:
        return f"{count // 1_000}.{(count % 1_000) // 100}K"
    return str(count)


def build_tokens_text(ctx: dict) -> str:
    in_tokens = to_non_negative_int(ctx.get("total_input_tokens"))
    out_tokens = to_non_negative_int(ctx.get("total_output_tokens"))
    text = f"{fg(FG_TOKENS_NUM)}{scale_tokens(in_tokens)} {fg(FG_MUTED)}in"
    if out_tokens > 0:
        text += (
            f" {fg(FG_MUTED)}· {fg(FG_TOKENS_NUM)}{scale_tokens(out_tokens)}"
            f" {fg(FG_MUTED)}out"
        )
    return text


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


@dataclass(frozen=True)
class QuotaWindow:
    remaining_pct: int
    reset_seconds: float | None = None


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


def quota_color(remaining_pct: int) -> tuple[int, int, int]:
    if remaining_pct <= QUOTA_ALERT_PCT:
        return CTX_RED
    if remaining_pct <= QUOTA_WARN_PCT:
        return CTX_YELLOW
    return CTX_GREEN


def build_quota_text(payload: dict) -> str | None:
    quota = payload.get("quota")
    if not isinstance(quota, dict) or not quota:
        return None
    model = payload.get("model") or {}
    model_hint = (
        f"{model.get('id') or ''} {model.get('display_name') or ''}".lower()
    )
    if "gemini" in model_hint:
        prefixes: tuple[str, ...] = ("gemini-", "gemini_")
    elif model_hint.strip():
        prefixes = ("3p-", "3p_", "claude-", "claude_", "gpt-", "gpt_")
    else:
        prefixes = ()

    now_utc = datetime.now(timezone.utc)
    parts: list[str] = []
    for label, window in (("5h", "5h"), ("7d", "weekly")):
        q_win = select_quota_window(quota, window, prefixes, now_utc)
        if q_win is not None:
            entry = (
                f"{fg(FG_MUTED)}{label} "
                f"{fg(quota_color(q_win.remaining_pct))}{q_win.remaining_pct}%"
            )
            countdown = format_reset_countdown(q_win.reset_seconds)
            if countdown is not None:
                entry += f" {fg(FG_QUOTA_RESET)}{countdown}"
            parts.append(entry)
    if not parts:
        return None
    return f" {fg(FG_MUTED)}· ".join(parts)


def build_state_segment(payload: dict) -> tuple[RGB, str]:
    raw_state = payload.get("agent_state")
    state = (
        raw_state.strip()
        if isinstance(raw_state, str) and raw_state.strip()
        else "idle"
    )
    if payload.get("tool_confirmation_pending") is True:
        state_key = "confirm"
        accent, state_icon, label = FG_STATE_CONFIRM, ICON_CONFIRM, "confirm"
    else:
        state_key = state.lower()
        state_map = {
            "idle": (FG_STATE_IDLE, ICON_IDLE, "idle"),
            "working": (FG_STATE_WORK, ICON_WORK, "work"),
            "thinking": (FG_STATE_WORK, ICON_WORK, "think"),
            "tool_use": (FG_STATE_TOOL, ICON_TOOL, "tool"),
            "reviewing": (FG_STATE_REVIEW, ICON_REVIEW, "review"),
            "authenticating": (FG_STATE_AUTH, ICON_AUTH, "auth"),
            "initializing": (FG_STATE_OTHER, ICON_OTHER, "init"),
            "error": (FG_STATE_ERROR, ICON_ERROR, "err"),
        }
        accent, state_icon, label = state_map.get(
            state_key, (FG_STATE_OTHER, ICON_OTHER, state)
        )

    extras: list[str] = []
    subagents = payload.get("subagents")
    if isinstance(subagents, list):
        running_subagents = sum(
            1
            for item in subagents
            if isinstance(item, dict)
            and str(item.get("status") or "").strip().lower() == "running"
        )
        if running_subagents > 0:
            extras.append(f"{running_subagents} sub")

    task_count = to_non_negative_int(payload.get("task_count"))
    if task_count > 0:
        extras.append(f"{task_count} bg")

    weight = BOLD if state_key != "idle" else ""
    body = f"{fg(accent)}{BOLD}{state_icon} {NO_BOLD}{fg(accent)}{weight}{label}"
    if extras:
        sep = f" {fg(FG_STATE_SEP)}· {fg(FG_MUTED)}"
        body += f"{NO_BOLD}{sep}{sep.join(extras)}"
    return BG_STATE, body


def build_mode_segment(payload: dict) -> tuple[tuple[int, int, int], str]:
    raw_mode = payload.get("cycle_mode")
    mode = (
        raw_mode.strip()
        if isinstance(raw_mode, str) and raw_mode.strip()
        else "default"
    )
    mode_map = {
        "default": (BG_MODE_DEFAULT, FG_MODE_DEFAULT, ICON_MODE_DEFAULT, ""),
        "accept-edits": (
            BG_MODE_ACCEPT,
            FG_MODE_ACCENT,
            ICON_MODE_ACCEPT,
            BOLD,
        ),
        "auto": (BG_MODE_AUTO, FG_MODE_ACCENT, ICON_MODE_AUTO, BOLD),
        "plan": (BG_MODE_PLAN, FG_MODE_ACCENT, ICON_MODE_PLAN, BOLD),
    }
    mode_bg, mode_fg, mode_icon, weight = mode_map.get(
        mode.lower(), (BG_MODE_OTHER, FG_MODE_ACCENT, ICON_MODE_OTHER, BOLD)
    )
    return mode_bg, f"{fg(mode_fg)}{weight}{mode_icon} {mode}"


def build_version_text(payload: dict) -> str | None:
    raw = payload.get("version")
    if not isinstance(raw, str):
        return None
    version = raw.strip()
    if not version:
        return None
    label = version if version.startswith(("v", "V")) else f"v{version}"
    return f"{fg(FG_VERSION)}{ICON_VERSION} {label}"


def resolve_model_theme(model: dict, clean_name: str) -> ModelTheme:
    hint = f"{model.get('id') or ''} {clean_name}".lower()
    for keyword, theme in MODEL_THEMES:
        if re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", hint):
            return theme
    return DEFAULT_MODEL_THEME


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


def build_model_and_effort_segments(model: dict) -> list[Segment]:
    clean_name, effort = extract_model_and_effort(model)
    theme = resolve_model_theme(model, clean_name)
    model_body = gradient_bg_text(
        f" {theme.icon} {clean_name} ",
        (theme.start, theme.end),
        style=BOLD,
    )

    if effort is None:
        return [Segment(start_bg=theme.start, end_bg=theme.end, body=model_body)]

    effort_style = EFFORT_STYLES.get(effort)
    if effort_style is None:
        effort_style = EffortStyle(
            stops=((148, 156, 196), (180, 190, 254)),
            label=f"◈ {effort}",
            style=BOLD,
            fg_override=FG_MODEL,
        )

    effort_body = gradient_bg_text(
        f" {effort_style.label} ",
        effort_style.stops,
        style=effort_style.style,
        fg_override=effort_style.fg_override,
    )
    return [
        Segment(
            start_bg=theme.start,
            end_bg=theme.end,
            body=model_body,
            right_sep=effort_style.in_sep,
        ),
        Segment(
            start_bg=effort_style.stops[0],
            end_bg=effort_style.stops[-1],
            body=effort_body,
            right_sep=effort_style.out_sep,
            right_cap=effort_style.right_cap,
        ),
    ]


def build_statusline(payload: dict) -> str:
    segments: list[Segment] = []

    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        host = socket.gethostname().split(".")[0]
        segments.append(
            solid_segment(BG_HOST, f"{fg(FG_HOST)}{BOLD}{ICON_HOST} {host}")
        )

    model = payload.get("model") or {}
    segments.extend(build_model_and_effort_segments(model))

    segments.append(solid_segment(*build_state_segment(payload)))

    workspace = payload.get("workspace") or {}
    cwd = workspace.get("current_dir") or payload.get("cwd") or ""
    segments.append(
        solid_segment(BG_DIR, f"{fg(FG_DIR)}{ICON_DIR} {format_dir(cwd)}")
    )

    git_info = get_git_status(cwd)
    if git_info:
        segments.append(solid_segment(BG_GIT, build_git_text(git_info)))

    ctx = payload.get("context_window") or {}
    segments.append(solid_segment(BG_CTX, build_context_text(ctx)))
    segments.append(solid_segment(BG_TOKENS, build_tokens_text(ctx)))

    quota_text = build_quota_text(payload)
    if quota_text:
        segments.append(solid_segment(BG_QUOTA, quota_text))

    segments.append(solid_segment(*build_mode_segment(payload)))

    version_text = build_version_text(payload)
    if version_text:
        segments.append(solid_segment(BG_VERSION, version_text))

    now = datetime.now().strftime("%H:%M")
    segments.append(solid_segment(BG_TIME, f"{fg(FG_TIME)}{ICON_CLOCK} {now}"))

    max_width = get_terminal_width(payload)
    return "\n".join(
        render_powerline(line) for line in wrap_segments(segments, max_width)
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
