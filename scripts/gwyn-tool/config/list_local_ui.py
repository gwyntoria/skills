"""Structured TUI screens for Skill (Coverage Matrix) and Rule (Split Explorer) List Local."""

from __future__ import annotations

import os
import curses
from io import StringIO
from pathlib import Path
from collections.abc import Callable
from contextlib import redirect_stderr
from dataclasses import field, dataclass

from rules import installation
from content import list_installed
from content.paths import (
    ANTIGRAVITY_RULES,
    SKILL_DIRECTORIES,
    symlink,
    entry_stat,
    target_stat,
)

from .screen import (
    BACK,
    QUIT,
    ENTER,
    TITLE_BURGUNDY,
    COMPACT_WORDMARK,
    Quit,
    wrap,
    paint,
    page_banner,
    wrap_footer,
)
from .ui_helpers import (
    SearchState,
    pad_ansi,
    short_path,
    merge_split,
    visible_width,
    truncate_plain,
    render_search_bar,
)


LOCATION_SHORT = {
    "shared": "SHD",
    "codex": "CDX",
    "claude": "CLD",
    "pi": "PI",
    "agy": "AGY",
    "project": "PRJ",
}

LOCATION_INITIAL = {
    "shared": "S",
    "codex": "X",
    "claude": "C",
    "pi": "P",
    "agy": "A",
    "project": "P",
}

BUILTIN_ORIGIN = list_installed.BUILD_IN
LOCAL_ORIGIN = "Local / unrecorded"
PREVIEW_READ_LIMIT = 65536


@dataclass(frozen=True)
class LocalItem:
    name: str
    origin: str
    path: str
    real_path: Path | None
    link_target: str = ""
    is_link: bool = False
    broken: bool = False
    location_key: str = ""
    location_label: str = ""

    @property
    def is_builtin(self) -> bool:
        return self.origin == BUILTIN_ORIGIN

    @property
    def display_origin(self) -> str:
        if self.broken:
            return "Broken link"
        if self.is_builtin:
            return "Built-in"
        return self.origin or LOCAL_ORIGIN


@dataclass(frozen=True)
class LocalBucket:
    key: str
    label: str
    path: str
    items: tuple[LocalItem, ...] = ()

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def user_count(self) -> int:
        return sum(1 for item in self.items if not item.is_builtin)


@dataclass(frozen=True)
class RulePreview:
    exists: bool = False
    line_count: int = 0
    size_bytes: int = 0
    truncated: bool = False
    heading: str = ""
    snippet: tuple[str, ...] = ()


@dataclass(frozen=True)
class MatrixRow:
    name: str
    origin: str
    is_builtin: bool
    has_broken: bool
    by_location: dict[str, LocalItem] = field(default_factory=dict)


def _read_link_info(file_path: Path | None) -> tuple[bool, str]:
    if file_path is None:
        return False, ""
    try:
        if not symlink(entry_stat(file_path)):
            return False, ""
        return True, short_path(os.readlink(file_path))
    except OSError:
        return False, ""


def _build_local_item(
    name, origin, file_path, location_key: str, location_label: str
) -> LocalItem:
    is_link, link_target = _read_link_info(file_path)
    broken = origin == list_installed.BROKEN
    if not broken and is_link and file_path is not None:
        try:
            broken = target_stat(file_path) is None
        except OSError:
            broken = True
    return LocalItem(
        name=str(name),
        origin="" if broken else str(origin),
        path=short_path(file_path) if file_path is not None else "",
        real_path=Path(file_path) if file_path is not None else None,
        link_target=link_target,
        is_link=is_link,
        broken=broken,
        location_key=location_key,
        location_label=location_label,
    )


def scan_local_skills(home: Path, project: Path, scope: str) -> list[LocalBucket]:
    root = home if scope == "global" else project
    if scope == "global":
        target_defs = [
            ("shared", "Shared", root / ".agents/skills"),
            (
                "codex",
                "Codex",
                Path(
                    os.environ.get("CODEX_HOME") or root / ".codex"
                ).expanduser()
                / "skills",
            ),
            ("claude", "Claude", root / SKILL_DIRECTORIES["claude"]),
            (
                "pi",
                "Pi",
                Path(
                    os.environ.get("PI_CODING_AGENT_DIR") or root / ".pi/agent"
                ).expanduser()
                / "skills",
            ),
            ("agy", "Antigravity", root / SKILL_DIRECTORIES["agy"]),
        ]
        agy = "1"
    else:
        target_defs = [
            ("shared", "Shared", root / ".agents/skills"),
            ("codex", "Codex", root / ".codex/skills"),
            ("claude", "Claude", root / SKILL_DIRECTORIES["claude"]),
            ("pi", "Pi", root / ".pi/skills"),
        ]
        agy = "0"

    label_to_key = {label: key for key, label, _ in target_defs}
    by_title: dict[str, tuple[LocalItem, ...]] = {}

    def collect(title, rows):
        loc_label = title.removeprefix("Skills · ")
        loc_key = label_to_key.get(loc_label, loc_label.lower())
        by_title[title] = tuple(
            _build_local_item(name, origin, file_path, loc_key, loc_label)
            for name, origin, file_path in rows
        )

    try:
        with redirect_stderr(StringIO()):
            list_installed.print_skills(
                collect, root, scope, ("1", "1", "1", "1"), agy
            )
    except OSError:
        pass

    return [
        LocalBucket(
            key=key,
            label=label,
            path=short_path(path),
            items=by_title.get(f"Skills · {label}", ()),
        )
        for key, label, path in target_defs
    ]


def scan_local_rules(home: Path, project: Path, scope: str) -> list[LocalBucket]:
    root = home if scope == "global" else project
    pi_path = installation.pi_rule_path(home)
    if scope == "project":
        defs = [
            (
                "project",
                "Project Rules",
                root / "docs/rules",
                "Rules · Shared project rules",
            )
        ]
    else:
        defs = [
            ("codex", "Codex", root / ".codex/AGENTS.md", "Rules · Codex"),
            ("claude", "Claude", root / ".claude/rules", "Rules · Claude"),
            ("pi", "Pi", pi_path, "Rules · Pi"),
            (
                "agy",
                "Antigravity",
                root / ANTIGRAVITY_RULES,
                "Rules · Antigravity",
            ),
        ]

    title_to_meta = {title: (key, label) for key, label, _, title in defs}
    by_title: dict[str, tuple[LocalItem, ...]] = {}

    def collect(title, rows):
        loc_key, loc_label = title_to_meta.get(title, ("rule", title))
        by_title[title] = tuple(
            _build_local_item(name, origin, file_path, loc_key, loc_label)
            for name, origin, file_path in rows
        )

    try:
        with redirect_stderr(StringIO()):
            list_installed.print_rules(
                collect, root, scope, "1", "1", "1", str(pi_path), "1"
            )
    except OSError:
        pass

    return [
        LocalBucket(
            key=key,
            label=label,
            path=short_path(path),
            items=by_title.get(title, ()),
        )
        for key, label, path, title in defs
    ]


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    return f"{size_bytes / 1024:.1f} KB"


def _read_rule_preview(
    item: LocalItem, cache: dict[Path, RulePreview]
) -> RulePreview:
    if item.real_path is None or item.broken:
        return RulePreview(exists=False)
    if item.real_path in cache:
        return cache[item.real_path]

    preview = RulePreview(exists=False)
    try:
        stat_info = item.real_path.stat()
        if item.real_path.is_file():
            with item.real_path.open("rb") as handle:
                raw_bytes = handle.read(PREVIEW_READ_LIMIT)
            truncated = stat_info.st_size > PREVIEW_READ_LIMIT
            text = raw_bytes.decode("utf-8", errors="replace")
            lines = text.splitlines()
            heading = ""
            snippet: list[str] = []
            for line in lines[:80]:
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith("<!--") and stripped.endswith("-->"):
                    continue
                if not heading and stripped.startswith("#"):
                    heading = stripped.lstrip("#").strip()
                    continue
                snippet.append(stripped)
                if len(snippet) >= 10:
                    break
            preview = RulePreview(
                exists=True,
                line_count=len(lines),
                size_bytes=stat_info.st_size,
                truncated=truncated,
                heading=heading,
                snippet=tuple(snippet),
            )
    except OSError:
        preview = RulePreview(exists=False)

    cache[item.real_path] = preview
    return preview


def _item_glyph(item: LocalItem) -> str:
    if item.broken:
        return paint("1;31", "✕")
    if item.is_builtin:
        return paint("35", "◇")
    if item.is_link:
        return paint("36", "↪")
    return paint("1;32", "●")


def _scope_pill(scope: str) -> str:
    if scope == "global":
        return f"{paint('1;96', '[Global]')} / {paint('2', 'Project')}"
    return f"{paint('2', 'Global')} / {paint('1;96', '[Project]')}"


def _abs_path(path: Path) -> Path:
    return Path(os.path.abspath(path))


def _skill_item_removable(item: LocalItem, root: Path, scope: str) -> bool:
    allowed = {"shared", "claude", "agy"} if scope == "global" else {"shared", "claude"}
    if item.location_key not in allowed or item.is_builtin or item.real_path is None:
        return False
    if item.location_key == "agy" and _abs_path(item.real_path) == _abs_path(
        root / SKILL_DIRECTORIES["agy"]
    ):
        return False
    return True


def _window_slice(total: int, cursor: int, limit: int) -> tuple[int, int]:
    if total <= limit or limit <= 0:
        return 0, total
    half = limit // 2
    start = max(0, min(cursor - half, total - limit))
    return start, min(total, start + limit)


def _draw_viewport_frame(
    screen,
    title: str,
    render_body,
    footer: str,
    *,
    event_line: str | None = None,
    resize_hint: str = "Resize terminal to view screen",
):
    """Draw standard wordmark frame while passing both (width, body_height) to render_body."""
    window = screen.window
    rows, columns = window.getmaxyx()
    window.erase()
    width = columns - 1
    min_rows = 9 if event_line is not None else 8
    if rows < min_rows or width < 32:
        if rows >= 1 and width >= 1:
            screen.draw_row(0, next(wrap(resize_hint, width)))
        window.refresh()
        return

    banner = page_banner(rows, width)
    if not banner:
        title = f"{COMPACT_WORDMARK} · {title}"
    title_color = (
        TITLE_BURGUNDY
        if screen.color_enabled and curses.COLORS >= 256
        else curses.COLOR_RED
    )
    headings = (*banner, title)
    for index, heading in enumerate(headings):
        screen.draw_row(
            index,
            next(wrap(paint("1", heading), width)),
            default_colors=(title_color, -1),
        )

    max_footer = max(
        1, min(2, rows - len(headings) - (3 if event_line is not None else 2))
    )
    footer_lines = wrap_footer(footer, width)[:max_footer]
    footer_start = rows - len(footer_lines)
    content_end = footer_start - (1 if event_line is not None else 0)
    body_start = len(headings) + (1 if rows > 26 else 0)
    body_limit = max(3, content_end - body_start)

    body = render_body(width, body_limit)
    for index, line in enumerate(body[:body_limit]):
        row = body_start + index
        if 0 <= row < content_end:
            screen.draw_row(row, next(wrap(line, width)))

    if event_line is not None and 0 <= content_end < footer_start:
        screen.draw_row(content_end, next(wrap(event_line, width)))

    for offset_row, spans in enumerate(footer_lines):
        target_row = footer_start + offset_row
        if target_row < rows:
            screen.draw_row(target_row, spans, curses.A_DIM)
    window.refresh()


class SkillLocalMatrix:
    """Coverage Matrix view for Skill / List / Local (deduplicated Skill × Agent grid)."""

    def __init__(
        self,
        screen,
        home: Path,
        project: Path,
        *,
        scope: str = "global",
        on_remove: Callable[[str, set[Path]], bool] | None = None,
    ):
        self.screen = screen
        self.home = home
        self.project = project
        self.scope = scope
        self.on_remove = on_remove
        self.cursor = 0
        self.source_index = 0
        self.show_builtins = False
        self.buckets: list[LocalBucket] = []
        self.queued: set[str] = set()
        self.search = SearchState()
        self.last_event: str | None = None
        self.refresh(auto_builtins=True)

    @property
    def _scope_root(self) -> Path:
        return self.home if self.scope == "global" else self.project

    @property
    def builtin_count(self) -> int:
        return sum(
            1
            for bucket in self.buckets
            for item in bucket.items
            if item.is_builtin
        )

    @property
    def user_count(self) -> int:
        return sum(bucket.user_count for bucket in self.buckets)

    def _removable_paths_by_name(self) -> dict[str, set[Path]]:
        root = self._scope_root
        by_name: dict[str, set[Path]] = {}
        for bucket in self.buckets:
            for item in bucket.items:
                if _skill_item_removable(item, root, self.scope) and item.real_path is not None:
                    by_name.setdefault(item.name, set()).add(_abs_path(item.real_path))
        return by_name

    def _row_removable_paths(self, row: MatrixRow) -> set[Path]:
        root = self._scope_root
        return {
            _abs_path(item.real_path)
            for item in row.by_location.values()
            if _skill_item_removable(item, root, self.scope) and item.real_path is not None
        }

    def _unremovable_reason(self, row: MatrixRow) -> str:
        if row.is_builtin:
            return "Built-in skills cannot be removed."
        root = self._scope_root
        agy_dir = _abs_path(root / SKILL_DIRECTORIES["agy"])
        non_builtin = [it for it in row.by_location.values() if not it.is_builtin]
        if non_builtin and all(
            it.location_key == "agy"
            and it.real_path is not None
            and _abs_path(it.real_path) == agy_dir
            for it in non_builtin
        ):
            return "Antigravity skills directory symlink is retained and cannot be removed here."
        return "Only Codex/Pi-local entries exist; outside managed removal locations."

    def refresh(self, *, auto_builtins: bool = False, announce: bool = False):
        self.buckets = scan_local_skills(self.home, self.project, self.scope)
        self.queued &= set(self._removable_paths_by_name())
        if auto_builtins:
            self.show_builtins = self.user_count == 0 and self.builtin_count > 0
        if announce:
            self.last_event = paint("36", "Refreshed local skill inventory.")

    def _build_rows_with_total(self) -> tuple[list[str], list[MatrixRow], int]:
        by_name: dict[str, dict[str, LocalItem]] = {}
        for bucket in self.buckets:
            for item in bucket.items:
                if not self.show_builtins and item.is_builtin:
                    continue
                by_name.setdefault(item.name, {})[bucket.key] = item

        all_rows: list[MatrixRow] = []
        for name, loc_map in by_name.items():
            origins = [
                it.origin
                for it in loc_map.values()
                if it.origin and it.origin != BUILTIN_ORIGIN
            ]
            is_builtin = all(it.is_builtin for it in loc_map.values())
            has_broken = any(it.broken for it in loc_map.values())
            origin = (
                origins[0]
                if origins
                else ("Built-in" if is_builtin else LOCAL_ORIGIN)
            )
            all_rows.append(
                MatrixRow(
                    name=name,
                    origin=origin,
                    is_builtin=is_builtin,
                    has_broken=has_broken,
                    by_location=loc_map,
                )
            )

        all_rows.sort(
            key=lambda row: (
                row.is_builtin,
                row.origin == LOCAL_ORIGIN,
                row.origin.lower(),
                row.name.lower(),
            )
        )
        sources = ["All sources"] + list(
            dict.fromkeys(row.origin for row in all_rows)
        )
        self.source_index = max(0, min(self.source_index, len(sources) - 1))
        selected_source = sources[self.source_index]
        source_filtered = (
            all_rows
            if self.source_index == 0
            else [row for row in all_rows if row.origin == selected_source]
        )
        if self.search.has_query:
            filtered = [
                row
                for row in source_filtered
                if self.search.matches(row.name, row.origin)
            ]
        else:
            filtered = source_filtered
        return sources, filtered, len(source_filtered)

    def _build_rows(self) -> tuple[list[str], list[MatrixRow]]:
        sources, filtered, _ = self._build_rows_with_total()
        return sources, filtered

    def _restore_cursor(self, focused_name: str | None):
        _, rows = self._build_rows()
        if focused_name is not None:
            for idx, row in enumerate(rows):
                if row.name == focused_name:
                    self.cursor = idx
                    return
        self.cursor = 0

    @staticmethod
    def _cell(item: LocalItem | None) -> str:
        if item is None:
            return paint("2", " · ")
        if item.broken:
            return paint("1;31", " ✕ ")
        if item.is_builtin:
            return paint("35", " ◇ ")
        if item.is_link:
            return paint("36", " ↪ ")
        return paint("1;32", " ● ")

    def _render_detail_strip(self, row: MatrixRow, width: int) -> list[str]:
        origin_color = (
            "1;31"
            if row.has_broken
            else "35"
            if row.is_builtin
            else "2"
            if row.origin == LOCAL_ORIGIN
            else "1;33"
        )
        title = truncate_plain(f"INSPECT · {row.name}", max(12, width - len(row.origin) - 5))
        lines = [f"{paint('1;97', title)}  {paint(origin_color, f'[{row.origin}]')}"]
        present = []
        absent = []
        for bucket in self.buckets:
            item = row.by_location.get(bucket.key)
            if item is None:
                absent.append(bucket.label)
            else:
                present.append((bucket, item))

        avail_w = max(12, width - 18)
        for bucket, item in present[:5]:
            glyph = _item_glyph(item)
            path_txt = item.path or "(virtual built-in)"
            if item.is_link:
                path_lim = max(10, avail_w // 2 - 2)
                target_lim = max(8, avail_w - path_lim - 4)
                line_body = truncate_plain(path_txt, path_lim)
                target_txt = truncate_plain(item.link_target, target_lim)
                link_part = (
                    f"  {paint('1;31' if item.broken else '36', '→ ' + target_txt)}"
                )
            else:
                line_body = truncate_plain(path_txt, avail_w)
                link_part = ""
            lines.append(
                f"  {pad_ansi(paint('1', bucket.label), 12)} {glyph}  {line_body}{link_part}"
            )
        if absent:
            absent_txt = truncate_plain(
                "Absent in:   " + ", ".join(absent), max(10, width - 2)
            )
            lines.append(f"  {paint('2', absent_txt)}")
        return lines

    def render_body(self, width: int, height: int) -> list[str]:
        sources, rows, total_before_search = self._build_rows_with_total()
        src_label = sources[self.source_index]
        src_pill = paint(
            "1;30;46" if self.source_index else "1;30;47", f" {src_label} "
        )
        bi_txt = ""
        if self.builtin_count:
            bi_txt = (
                f"  {paint('2', f'(+{self.builtin_count} built-in [i])')}"
                if not self.show_builtins
                else f"  {paint('35', f'({self.builtin_count} built-in ON [i])')}"
            )
        legend = (
            f"{paint('1;32', '●')} File  {paint('36', '↪')} Link  "
            f"{paint('35', '◇')} Built-in  {paint('1;31', '✕')} Broken  {paint('2', '·')} None"
        )
        q_pill = (
            f"  {paint('1;97;41', f' Marked: {len(self.queued)} ')}"
            if self.queued
            else ""
        )
        top_left = f"{paint('1', f'{len(rows)} unique')}  {src_pill}{bi_txt}{q_pill}"
        if visible_width(top_left) + visible_width(legend) + 3 <= width:
            gap = width - visible_width(top_left) - visible_width(legend)
            top_bar = top_left + (" " * gap) + legend
        else:
            top_bar = top_left

        search_bar = (
            render_search_bar(self.search, len(rows), total_before_search, width)
            if self.search.visible
            else None
        )
        top_section = [top_bar, search_bar] if search_bar is not None else [top_bar]

        rule = paint("2", "─" * max(12, width))
        if not rows:
            if self.search.has_query:
                empty_msg = (
                    f"No skills match '/{self.search.query.strip()}' in {src_label}."
                )
                hint_msg = (
                    "Edit query, press [Ctrl+U] to clear, or [Esc] to cancel."
                    if self.search.active
                    else "Press [Esc] to clear search, [/] to edit, or [Tab] to switch source."
                )
            else:
                root_str = "~" if self.scope == "global" else short_path(self.project)
                empty_msg = f"No skills installed in {self.scope} scope ({root_str})."
                hint_msg = (
                    "Press [i] to show built-in skills or [g] to switch scope."
                    if self.builtin_count and not self.show_builtins
                    else "Press [g] to switch scope or [r] to refresh."
                )
            return [
                *top_section,
                rule,
                "",
                f"  {paint('2', truncate_plain(empty_msg, max(10, width - 2)))}",
                f"  {paint('2', truncate_plain(hint_msg, max(10, width - 2)))}",
            ]

        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        focused = rows[self.cursor]
        detail_lines = self._render_detail_strip(focused, width)

        table_h = max(
            3, height - (6 if search_bar is not None else 5) - len(detail_lines)
        )
        start, end = _window_slice(len(rows), self.cursor, table_h)

        col_buckets = self.buckets
        agent_cols_w = len(col_buckets) * 5
        show_source = width >= 68
        w_src = (18 if width >= 82 else 13) if show_source else 0
        reserved = agent_cols_w + (w_src + 2 if show_source else 0) + 4
        w_name = max(12, min(34, width - reserved))

        col_headers = "".join(
            f"{LOCATION_SHORT.get(b.key, b.label[:3].upper()):^5}"
            for b in col_buckets
        )
        if show_source:
            header = (
                "  "
                + pad_ansi(paint("1", "SKILL"), w_name)
                + "  "
                + pad_ansi(paint("1", "SOURCE"), w_src)
                + "  "
                + paint("1;36", col_headers)
            )
        else:
            header = (
                "  "
                + pad_ansi(paint("1", "SKILL"), w_name)
                + "  "
                + paint("1;36", col_headers)
            )

        table_lines = [header, rule]
        for idx in range(start, end):
            row = rows[idx]
            is_cur = idx == self.cursor
            marked = row.name in self.queued
            mark = paint("1;96", "▸") if is_cur else " "
            q_dot = paint("1;31", "-") if marked else " "
            name_color = (
                "1;96"
                if is_cur
                else "1;31"
                if (marked or row.has_broken)
                else "35"
                if row.is_builtin
                else "1"
            )
            name_s = paint(name_color, truncate_plain(row.name, w_name))
            cells = "".join(
                f" {self._cell(row.by_location.get(b.key))} "
                for b in col_buckets
            )
            if show_source:
                src_color = (
                    "35"
                    if row.is_builtin
                    else "2"
                    if row.origin == LOCAL_ORIGIN
                    else "33"
                )
                src_s = paint(src_color, truncate_plain(row.origin, w_src))
                table_lines.append(
                    f"{mark}{q_dot}"
                    + pad_ansi(name_s, w_name)
                    + "  "
                    + pad_ansi(src_s, w_src)
                    + "  "
                    + cells
                )
            else:
                table_lines.append(f"{mark}{q_dot}{pad_ansi(name_s, w_name)}  {cells}")

        totals = "".join(
            f"{sum(1 for r in rows if b.key in r.by_location):^5}"
            for b in col_buckets
        )
        pos = f"Row {self.cursor + 1}/{len(rows)}"
        pos_w = w_name + (w_src + 2 if show_source else 0)
        pos_row = f"  {pad_ansi(paint('2', pos), pos_w)}  {paint('2', totals)}"

        return [*top_section, *table_lines, pos_row, rule, *detail_lines]

    def handle_key(self, key: int | str) -> bool:
        sources, rows = self._build_rows()
        if self.search.active:
            focused_name = (
                rows[max(0, min(self.cursor, len(rows) - 1))].name if rows else None
            )
            action = self.search.handle_input(key)
            if action == "nav" and rows:
                self.cursor = max(0, min(self.cursor, len(rows) - 1))
                if key == curses.KEY_UP:
                    self.cursor = (self.cursor - 1) % len(rows)
                elif key == curses.KEY_DOWN:
                    self.cursor = (self.cursor + 1) % len(rows)
                elif key == curses.KEY_PPAGE:
                    self.cursor = max(0, self.cursor - 8)
                elif key == curses.KEY_NPAGE:
                    self.cursor = min(len(rows) - 1, self.cursor + 8)
                elif key == curses.KEY_HOME:
                    self.cursor = 0
                elif key == curses.KEY_END:
                    self.cursor = len(rows) - 1
            elif action in ("edit", "cancel"):
                self._restore_cursor(focused_name)
                if action == "cancel":
                    self.last_event = paint("2", "Cleared search filter.")
            return True

        if key == ord("/"):
            self.search.open()
            return True
        if key == 27 and self.search.has_query:
            focused_name = (
                rows[max(0, min(self.cursor, len(rows) - 1))].name if rows else None
            )
            self.search.clear()
            self._restore_cursor(focused_name)
            self.last_event = paint("2", "Cleared search filter.")
            return True
        if key in (curses.KEY_RIGHT, 9, ord("f"), ord("F")):
            self.source_index = (self.source_index + 1) % len(sources)
            self.cursor = 0
            return True
        if key in (curses.KEY_LEFT, curses.KEY_BTAB):
            self.source_index = (self.source_index - 1) % len(sources)
            self.cursor = 0
            return True
        if key in (ord("i"), ord("I")):
            self.show_builtins = not self.show_builtins
            self.source_index = 0
            self.cursor = 0
            self.last_event = paint(
                "35",
                "Built-in skills shown."
                if self.show_builtins
                else "Built-in skills hidden.",
            )
            return True
        if key in (ord("g"), ord("G")):
            self.scope = "project" if self.scope == "global" else "global"
            self.source_index = 0
            self.cursor = 0
            self.search.clear()
            cleared = len(self.queued)
            self.queued.clear()
            target = self.home if self.scope == "global" else self.project
            cleared_note = f" (cleared {cleared} marked)" if cleared else ""
            self.last_event = paint(
                "36",
                f"Scope: {self.scope.title()} ({short_path(target)}){cleared_note}.",
            )
            self.refresh(auto_builtins=True)
            return True
        if key in (ord("r"), ord("R")):
            self.refresh(announce=True)
            return True
        if key in ENTER and self.queued and self.on_remove is not None:
            removable_map = self._removable_paths_by_name()
            paths: set[Path] = set()
            for name in self.queued:
                paths.update(removable_map.get(name, ()))
            if not paths:
                self.queued.clear()
                self.last_event = paint(
                    "1;33", "Marked skills are no longer removable."
                )
                return True
            removed = bool(self.on_remove(self.scope, paths))
            if removed:
                self.queued.clear()
            self.refresh()
            self.last_event = (
                paint("36", "Removal completed; refreshed local inventory.")
                if removed
                else paint("2", "Returned from Remove; refreshed local inventory.")
            )
            return True
        if not rows:
            return False
        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        if key == ord(" "):
            focused = rows[self.cursor]
            if focused.name in self.queued:
                self.queued.remove(focused.name)
                self.last_event = paint("2", f"Unmarked {focused.name}.")
            elif self._row_removable_paths(focused):
                self.queued.add(focused.name)
                self.last_event = paint("33", f"Marked {focused.name} for removal.")
            else:
                self.last_event = paint("1;33", self._unremovable_reason(focused))
            return True
        if key in ENTER:
            if self.on_remove is None:
                return False
            focused = rows[self.cursor]
            paths = self._row_removable_paths(focused)
            if not paths:
                self.last_event = paint("1;33", self._unremovable_reason(focused))
                return True
            removed = bool(self.on_remove(self.scope, paths))
            if removed:
                self.queued.clear()
            self.refresh()
            self.last_event = (
                paint("36", "Removal completed; refreshed local inventory.")
                if removed
                else paint("2", "Returned from Remove; refreshed local inventory.")
            )
            return True
        if key in (curses.KEY_UP, ord("k")):
            self.cursor = (self.cursor - 1) % len(rows)
            return True
        if key in (curses.KEY_DOWN, ord("j")):
            self.cursor = (self.cursor + 1) % len(rows)
            return True
        if key == curses.KEY_PPAGE:
            self.cursor = max(0, self.cursor - 8)
            return True
        if key == curses.KEY_NPAGE:
            self.cursor = min(len(rows) - 1, self.cursor + 8)
            return True
        if key == curses.KEY_HOME:
            self.cursor = 0
            return True
        if key == curses.KEY_END:
            self.cursor = len(rows) - 1
            return True
        return False

    def _draw(self):
        title = f"Skill / List / Local  ·  {_scope_pill(self.scope)}"
        if self.search.active:
            footer = (
                "Type to filter  │  ↑↓ Row  │  Enter Apply  │  "
                "Ctrl+U Clear  │  Esc Cancel"
            )
        else:
            action_hint = (
                "Space Mark  │  Enter Remove  │  "
                if self.on_remove is not None
                else ""
            )
            esc_hint = "Esc Clear" if self.search.has_query else "Esc Back"
            footer = (
                f"↑↓ Row  │  ←→/Tab/f Source  │  / Search  │  {action_hint}"
                f"i Built-ins  │  g Scope  │  r Refresh  │  {esc_hint}  │  q Exit"
            )
        _draw_viewport_frame(
            self.screen,
            title,
            self.render_body,
            footer,
            event_line=self.last_event,
            resize_hint="Resize terminal to view local skills",
        )

    def run(self):
        while True:
            self._draw()
            key = (
                self.screen.read_key()
                if self.search.active
                else self.screen.key()
            )
            if self.search.active:
                self.handle_key(key)
                continue
            if key in QUIT:
                raise Quit
            if key == 27 and self.search.has_query:
                self.handle_key(key)
                continue
            if key in BACK:
                return
            self.handle_key(key)


class RuleLocalExplorer:
    """Split Explorer view for Rule / List / Local (Location Rail + Grouped List + Live Inspector)."""

    def __init__(
        self,
        screen,
        home: Path,
        project: Path,
        *,
        scope: str = "global",
        on_remove: Callable[[str, set[Path]], bool] | None = None,
    ):
        self.screen = screen
        self.home = home
        self.project = project
        self.scope = scope
        self.on_remove = on_remove
        self.tab_index = 0
        self.cursor = 0
        self.buckets: list[LocalBucket] = []
        self.queued: set[Path] = set()
        self.search = SearchState()
        self.preview_cache: dict[Path, RulePreview] = {}
        self.last_event: str | None = None
        self.refresh()

    @staticmethod
    def _item_path(item: LocalItem) -> Path | None:
        return _abs_path(item.real_path) if item.real_path is not None else None

    def _all_item_paths(self) -> set[Path]:
        return {
            _abs_path(item.real_path)
            for bucket in self.buckets
            for item in bucket.items
            if item.real_path is not None
        }

    def refresh(self, *, announce: bool = False):
        self.preview_cache.clear()
        self.buckets = scan_local_rules(self.home, self.project, self.scope)
        self.queued &= self._all_item_paths()
        if announce:
            self.last_event = paint("36", "Refreshed local rule inventory.")

    def _tabs(self) -> list[tuple[str, str, int]]:
        if len(self.buckets) == 1:
            only = self.buckets[0]
            return [(only.key, only.label, only.count)]
        total = sum(bucket.count for bucket in self.buckets)
        return [("all", "All", total)] + [
            (bucket.key, bucket.label, bucket.count) for bucket in self.buckets
        ]

    def _visible_rows_with_total(
        self,
    ) -> tuple[list[tuple[str, object]], list[int], int]:
        tabs = self._tabs()
        self.tab_index = max(0, min(self.tab_index, len(tabs) - 1))
        active_key = tabs[self.tab_index][0]

        rows: list[tuple[str, object]] = []
        selectable: list[int] = []
        total_before_search = 0
        if active_key == "all":
            for bucket in self.buckets:
                if not bucket.items:
                    continue
                total_before_search += len(bucket.items)
                matched_items = (
                    [
                        item
                        for item in bucket.items
                        if self.search.matches(
                            item.name, item.display_origin, item.origin
                        )
                    ]
                    if self.search.has_query
                    else list(bucket.items)
                )
                if not matched_items:
                    continue
                rows.append(
                    (
                        "header",
                        (f"{bucket.label} · {bucket.path}", len(matched_items)),
                    )
                )
                for item in matched_items:
                    selectable.append(len(rows))
                    rows.append(("item", item))
        else:
            for bucket in self.buckets:
                if bucket.key != active_key:
                    continue
                total_before_search += len(bucket.items)
                matched_items = (
                    [
                        item
                        for item in bucket.items
                        if self.search.matches(
                            item.name, item.display_origin, item.origin
                        )
                    ]
                    if self.search.has_query
                    else list(bucket.items)
                )
                for item in matched_items:
                    selectable.append(len(rows))
                    rows.append(("item", item))
        return rows, selectable, total_before_search

    def _visible_rows(self) -> tuple[list[tuple[str, object]], list[int]]:
        rows, selectable, _ = self._visible_rows_with_total()
        return rows, selectable

    @staticmethod
    def _item_key(item: LocalItem) -> tuple[str, str, str]:
        return (item.location_key, item.name, item.path)

    def _restore_cursor(self, focused_key: tuple[str, str, str] | None):
        rows, selectable = self._visible_rows()
        if focused_key is not None:
            for idx, row_idx in enumerate(selectable):
                item = rows[row_idx][1]
                assert isinstance(item, LocalItem)
                if self._item_key(item) == focused_key:
                    self.cursor = idx
                    return
        self.cursor = 0

    def _render_top_bar(self, width: int) -> str:
        tabs = self._tabs()
        self.tab_index = max(0, min(self.tab_index, len(tabs) - 1))
        q_pill = (
            f"  {paint('1;97;41', f' Marked: {len(self.queued)} ')}"
            if self.queued
            else ""
        )
        if len(tabs) == 1:
            only = self.buckets[0]
            q_w = visible_width(q_pill)
            return (
                f"{paint('1;36', only.label)}  "
                f"{paint('2', truncate_plain(only.path, max(10, width - len(only.label) - 10 - q_w)))}  "
                f"{paint('1', f'({only.count})')}{q_pill}"
            )
        compact = width < 84
        pills = []
        for idx, (key, label, cnt) in enumerate(tabs):
            shown = (
                "All"
                if key == "all"
                else (LOCATION_SHORT.get(key, label[:3]) if compact else label)
            )
            tag = f"{idx + 1}:{shown} {cnt}"
            if idx == self.tab_index:
                pills.append(paint("1;30;46", f" {tag} "))
            elif cnt == 0:
                pills.append(paint("2", f" {tag} "))
            else:
                pills.append(
                    f" {paint('2', f'{idx + 1}:')}{paint('1', shown)} {paint('2', str(cnt))} "
                )
        return " ".join(pills) + q_pill

    def render_body(self, width: int, height: int) -> list[str]:
        tabs = self._tabs()
        tab_bar = self._render_top_bar(width)
        rule = paint("2", "─" * max(12, width))
        rows, selectable, total_before_search = self._visible_rows_with_total()
        search_bar = (
            render_search_bar(
                self.search, len(selectable), total_before_search, width
            )
            if self.search.visible
            else None
        )
        top_section = [tab_bar, search_bar] if search_bar is not None else [tab_bar]
        avail = max(4, height - (3 if search_bar is not None else 2))

        if not selectable:
            loc_label = tabs[self.tab_index][1]
            if self.search.has_query:
                empty_msg = (
                    f"No rules match '/{self.search.query.strip()}' in {loc_label}."
                )
                hint_msg = (
                    "Edit query, press [Ctrl+U] to clear, or [Esc] to cancel."
                    if self.search.active
                    else (
                        "Press [Esc] to clear search, [/] to edit, or [←/→] for another location."
                        if len(tabs) > 1
                        else "Press [Esc] to clear search or [/] to edit."
                    )
                )
            else:
                root_str = "~" if self.scope == "global" else short_path(self.project)
                empty_msg = f"No rules installed in {loc_label} ({self.scope}: {root_str})."
                hint_msg = (
                    "Press [←/→] for another agent or [g] to switch scope."
                    if len(tabs) > 1
                    else "Press [g] to switch scope or [r] to refresh."
                )
            return [
                *top_section,
                rule,
                "",
                f"  {paint('2', truncate_plain(empty_msg, max(10, width - 2)))}",
                f"  {paint('2', truncate_plain(hint_msg, max(10, width - 2)))}",
            ]

        self.cursor = max(0, min(self.cursor, len(selectable) - 1))
        focused_row_idx = selectable[self.cursor]
        focused_item = rows[focused_row_idx][1]
        assert isinstance(focused_item, LocalItem)

        peers = [
            (bucket.label, item)
            for bucket in self.buckets
            for item in bucket.items
            if item.name == focused_item.name
            and bucket.key != focused_item.location_key
        ]

        wide = width >= 76
        left_w = max(28, min(46, int(width * 0.44))) if wide else width
        right_w = max(26, width - left_w - 3) if wide else width
        list_h = avail if wide else max(4, avail - 7)

        active_key = tabs[self.tab_index][0]
        left_header: list[str] = []
        if active_key != "all" and len(tabs) > 1:
            bucket = next(b for b in self.buckets if b.key == active_key)
            left_header.append(
                paint("2", truncate_plain(f"Dir: {bucket.path}", left_w))
            )

        scroll_h = max(2, list_h - len(left_header) - 1)
        start, end = _window_slice(len(rows), focused_row_idx, scroll_h)
        if start > 0 and rows[start][0] == "item" and rows[start - 1][0] == "header":
            if focused_row_idx - (start - 1) < scroll_h:
                start -= 1
                end = min(len(rows), start + scroll_h)

        left_lines = list(left_header)
        for row_idx in range(start, end):
            kind_tag, payload = rows[row_idx]
            if kind_tag == "header":
                title_txt, cnt = payload  # type: ignore[misc]
                hdr = truncate_plain(f"{title_txt} ({cnt})", max(8, left_w - 1))
                left_lines.append(paint("1;33", hdr))
            else:
                item = payload
                assert isinstance(item, LocalItem)
                is_cur = row_idx == focused_row_idx
                item_path = self._item_path(item)
                marked = item_path is not None and item_path in self.queued
                mark = paint("1;96", "▸") if is_cur else " "
                q_dot = paint("1;31", "-") if marked else " "
                glyph = _item_glyph(item)
                loc_tag = (
                    f"[{LOCATION_INITIAL.get(item.location_key, '?')}]"
                    if active_key == "all"
                    else ""
                )
                name_max = max(8, left_w - 6 - (len(loc_tag) + 1 if loc_tag else 0))
                short_name = truncate_plain(item.name, name_max)
                styled_name = (
                    paint("1;96", short_name)
                    if is_cur
                    else paint("1;31", short_name)
                    if marked
                    else paint("1", short_name)
                )
                line = f"{mark}{q_dot} {glyph} {styled_name}"
                if loc_tag:
                    pad_gap = max(1, left_w - visible_width(line) - len(loc_tag))
                    line = f"{line}{' ' * pad_gap}{paint('2', loc_tag)}"
                left_lines.append(line)

        up_arrow = "▲" if start > 0 else " "
        dn_arrow = "▼" if end < len(rows) else " "
        left_lines.append(
            paint("2", f"  {up_arrow} {dn_arrow}  {self.cursor + 1}/{len(selectable)} items")
        )

        # Right pane: Live Inspector
        preview = _read_rule_preview(focused_item, self.preview_cache)
        kind_badge = (
            paint("1;31", "BROKEN LINK")
            if focused_item.broken
            else paint("1;36", "SYMLINK")
            if focused_item.is_link
            else paint("1;32", "LOCAL RULE")
        )
        right_lines = [
            f"{paint('1;97', truncate_plain(focused_item.name, max(10, right_w - 14)))}  {kind_badge}",
            paint("2", "─" * max(10, right_w)),
            f"{paint('2', 'Location:')}  {paint('1', focused_item.location_label)} {paint('2', f'({self.scope})')}",
            f"{paint('2', 'Source:  ')}  {paint('1;33' if focused_item.origin else '2', focused_item.display_origin)}",
            f"{paint('2', 'Path:    ')}  {truncate_plain(focused_item.path, max(10, right_w - 11))}",
        ]
        if focused_item.is_link:
            target_color = "1;31" if focused_item.broken else "36"
            right_lines.append(
                f"{paint('2', 'Target:  ')}  {paint(target_color, truncate_plain('→ ' + focused_item.link_target, max(10, right_w - 11)))}"
            )
        if peers:
            peer_str = ", ".join(
                f"{lbl} ({'↪' if it.is_link else '●'})" for lbl, it in peers
            )
            right_lines.append(
                f"{paint('2', 'Also in: ')}  {paint('36', truncate_plain(peer_str, max(10, right_w - 11)))}"
            )
        if preview.exists:
            line_note = (
                f"{preview.line_count}+ lines"
                if preview.truncated
                else f"{preview.line_count} lines"
            )
            right_lines.append(
                f"{paint('2', 'File:    ')}  {line_note} · {_format_size(preview.size_bytes)}"
            )

        if wide and len(right_lines) + 2 < avail:
            right_lines.append("")
            right_lines.append(paint("1", "PREVIEW"))
            right_lines.append(paint("2", "─" * max(10, right_w)))
            remaining = max(0, avail - len(right_lines))
            if preview.heading and remaining > 0:
                right_lines.append(
                    paint("1;37", truncate_plain(preview.heading, right_w))
                )
                remaining -= 1
            if preview.snippet and remaining > 0:
                for snip in preview.snippet[:remaining]:
                    right_lines.append(paint("2", truncate_plain(snip, right_w)))
            elif not preview.heading and remaining > 0:
                msg = (
                    "Broken symlink target cannot be read."
                    if focused_item.broken
                    else "No readable preview for this rule file."
                )
                right_lines.append(paint("2", truncate_plain(msg, right_w)))

        body = [*top_section, rule]
        if wide:
            body.extend(merge_split(left_lines, right_lines, left_w))
        else:
            body.extend(left_lines[:list_h])
            body.append(rule)
            body.extend(right_lines[:6])
        return body

    def handle_key(self, key: int | str) -> bool:
        tabs = self._tabs()
        _rows, selectable = self._visible_rows()
        if self.search.active:
            focused_key = None
            if selectable:
                cur_item = _rows[
                    selectable[max(0, min(self.cursor, len(selectable) - 1))]
                ][1]
                assert isinstance(cur_item, LocalItem)
                focused_key = self._item_key(cur_item)
            action = self.search.handle_input(key)
            if action == "nav" and selectable:
                self.cursor = max(0, min(self.cursor, len(selectable) - 1))
                if key == curses.KEY_UP:
                    self.cursor = (self.cursor - 1) % len(selectable)
                elif key == curses.KEY_DOWN:
                    self.cursor = (self.cursor + 1) % len(selectable)
                elif key == curses.KEY_PPAGE:
                    self.cursor = max(0, self.cursor - 8)
                elif key == curses.KEY_NPAGE:
                    self.cursor = min(len(selectable) - 1, self.cursor + 8)
                elif key == curses.KEY_HOME:
                    self.cursor = 0
                elif key == curses.KEY_END:
                    self.cursor = len(selectable) - 1
            elif action in ("edit", "cancel"):
                self._restore_cursor(focused_key)
                if action == "cancel":
                    self.last_event = paint("2", "Cleared search filter.")
            return True

        if key == ord("/"):
            self.search.open()
            return True
        if key == 27 and self.search.has_query:
            focused_key = None
            if selectable:
                cur_item = _rows[
                    selectable[max(0, min(self.cursor, len(selectable) - 1))]
                ][1]
                assert isinstance(cur_item, LocalItem)
                focused_key = self._item_key(cur_item)
            self.search.clear()
            self._restore_cursor(focused_key)
            self.last_event = paint("2", "Cleared search filter.")
            return True
        if len(tabs) > 1:
            if key in (curses.KEY_RIGHT, 9):
                self.tab_index = (self.tab_index + 1) % len(tabs)
                self.cursor = 0
                return True
            if key in (curses.KEY_LEFT, curses.KEY_BTAB):
                self.tab_index = (self.tab_index - 1) % len(tabs)
                self.cursor = 0
                return True
            if ord("1") <= key <= ord("9"):
                idx = key - ord("1")
                if idx < len(tabs):
                    self.tab_index = idx
                    self.cursor = 0
                    return True
        if key in (ord("g"), ord("G")):
            self.scope = "project" if self.scope == "global" else "global"
            self.tab_index = 0
            self.cursor = 0
            self.search.clear()
            cleared = len(self.queued)
            self.queued.clear()
            target = self.home if self.scope == "global" else self.project
            cleared_note = f" (cleared {cleared} marked)" if cleared else ""
            self.last_event = paint(
                "36",
                f"Scope: {self.scope.title()} ({short_path(target)}){cleared_note}.",
            )
            self.refresh()
            return True
        if key in (ord("r"), ord("R")):
            self.refresh(announce=True)
            return True
        if key in ENTER and self.queued and self.on_remove is not None:
            removed = bool(self.on_remove(self.scope, set(self.queued)))
            if removed:
                self.queued.clear()
            self.refresh()
            self.last_event = (
                paint("36", "Removal completed; refreshed local inventory.")
                if removed
                else paint("2", "Returned from Remove; refreshed local inventory.")
            )
            return True
        if not selectable:
            return False
        self.cursor = max(0, min(self.cursor, len(selectable) - 1))
        if key == ord(" "):
            focused = _rows[selectable[self.cursor]][1]
            assert isinstance(focused, LocalItem)
            item_path = self._item_path(focused)
            if item_path is None:
                self.last_event = paint("1;33", "Selected rule has no removable path.")
                return True
            if item_path in self.queued:
                self.queued.remove(item_path)
                self.last_event = paint(
                    "2", f"Unmarked {focused.name} ({focused.location_label})."
                )
            else:
                self.queued.add(item_path)
                self.last_event = paint(
                    "33",
                    f"Marked {focused.name} ({focused.location_label}) for removal.",
                )
            return True
        if key in ENTER:
            if self.on_remove is None:
                return False
            focused = _rows[selectable[self.cursor]][1]
            assert isinstance(focused, LocalItem)
            item_path = self._item_path(focused)
            if item_path is None:
                self.last_event = paint(
                    "1;33", "Selected rule has no removable path."
                )
                return True
            removed = bool(self.on_remove(self.scope, {item_path}))
            if removed:
                self.queued.clear()
            self.refresh()
            self.last_event = (
                paint("36", "Removal completed; refreshed local inventory.")
                if removed
                else paint("2", "Returned from Remove; refreshed local inventory.")
            )
            return True
        if key in (curses.KEY_UP, ord("k")):
            self.cursor = (self.cursor - 1) % len(selectable)
            return True
        if key in (curses.KEY_DOWN, ord("j")):
            self.cursor = (self.cursor + 1) % len(selectable)
            return True
        if key == curses.KEY_PPAGE:
            self.cursor = max(0, self.cursor - 8)
            return True
        if key == curses.KEY_NPAGE:
            self.cursor = min(len(selectable) - 1, self.cursor + 8)
            return True
        if key == curses.KEY_HOME:
            self.cursor = 0
            return True
        if key == curses.KEY_END:
            self.cursor = len(selectable) - 1
            return True
        return False

    def _draw(self):
        title = f"Rule / List / Local  ·  {_scope_pill(self.scope)}"
        if self.search.active:
            footer = (
                "Type to filter  │  ↑↓ Item  │  Enter Apply  │  "
                "Ctrl+U Clear  │  Esc Cancel"
            )
        else:
            loc_hint = "←→/Tab/1-5 Location  │  " if len(self._tabs()) > 1 else ""
            action_hint = (
                "Space Mark  │  Enter Remove  │  "
                if self.on_remove is not None
                else ""
            )
            esc_hint = "Esc Clear" if self.search.has_query else "Esc Back"
            footer = (
                f"↑↓ Item  │  {loc_hint}/ Search  │  {action_hint}"
                f"g Scope  │  r Refresh  │  {esc_hint}  │  q Exit"
            )
        _draw_viewport_frame(
            self.screen,
            title,
            self.render_body,
            footer,
            event_line=self.last_event,
            resize_hint="Resize terminal to view local rules",
        )

    def run(self):
        while True:
            self._draw()
            key = (
                self.screen.read_key()
                if self.search.active
                else self.screen.key()
            )
            if self.search.active:
                self.handle_key(key)
                continue
            if key in QUIT:
                raise Quit
            if key == 27 and self.search.has_query:
                self.handle_key(key)
                continue
            if key in BACK:
                return
            self.handle_key(key)
