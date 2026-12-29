"""Shared layout and rendering helpers for hub TUI screens."""

import curses

from content.paths import abbreviate_home

from .screen import (
    TITLE_BURGUNDY,
    COMPACT_WORDMARK,
    wrap,
    paint,
    chunks,
    cells_for,
    page_banner,
    wrap_footer,
)


def visible_width(text):
    total = 0
    for part, _, _ in chunks(text):
        for char in part:
            total += cells_for(char)
    return total


def truncate_plain(text, limit):
    if limit <= 0:
        return ""
    out = []
    used = 0
    for char in str(text):
        width = cells_for(char)
        if used + width > limit:
            if limit >= 1 and out:
                while out and used + 1 > limit:
                    used -= cells_for(out.pop())
                out.append("…")
            break
        out.append(char)
        used += width
    return "".join(out)


def clip_ansi(text, limit):
    if limit <= 0:
        return ""
    if visible_width(text) <= limit:
        return text
    plain = "".join(part for part, _, _ in chunks(text))
    return truncate_plain(plain, limit)


def pad_ansi(text, target):
    width = visible_width(text)
    if width > target:
        text = clip_ansi(text, target)
        width = visible_width(text)
    return text + (" " * max(0, target - width))


def short_path(path):
    return abbreviate_home(str(path))


def _tail_truncate(text, limit):
    if limit <= 0:
        return ""
    if visible_width(text) <= limit:
        return str(text)
    if limit == 1:
        return "…"
    out = []
    used = 1
    for char in reversed(str(text)):
        width = cells_for(char)
        if used + width > limit:
            break
        out.append(char)
        used += width
    return "…" + "".join(reversed(out))


class SearchState:
    """Shared real-time filter state for TUI list views."""

    def __init__(self):
        self.active = False
        self.query = ""

    @property
    def has_query(self):
        return bool(self.query.strip())

    @property
    def visible(self):
        return self.active or self.has_query

    @property
    def tokens(self):
        return tuple(self.query.lower().split())

    def open(self):
        self.active = True

    def clear(self):
        self.active = False
        self.query = ""

    def matches(self, *fields):
        tokens = self.tokens
        if not tokens:
            return True
        haystack = " ".join(str(field) for field in fields if field).lower()
        return all(token in haystack for token in tokens)

    def handle_input(self, key):
        """Process one key in search input mode.

        Returns one of: 'commit', 'cancel', 'edit', 'nav', 'noop'.
        """
        if key == -1 or key == curses.KEY_RESIZE:
            return "noop"
        if isinstance(key, str):
            code = ord(key) if len(key) == 1 else -1
            ch = key
        else:
            code = key
            ch = chr(key) if 32 <= key <= 0x10FFFF and key != 127 else ""

        if code in (10, 13, curses.KEY_ENTER):
            self.active = False
            if not self.query.strip():
                self.query = ""
            return "commit"
        if code == 27:
            self.clear()
            return "cancel"
        if code in (curses.KEY_BACKSPACE, 8, 127):
            if self.query:
                self.query = self.query[:-1]
            return "edit"
        if code == 21:  # Ctrl+U
            self.query = ""
            return "edit"
        if code in (
            curses.KEY_UP,
            curses.KEY_DOWN,
            curses.KEY_PPAGE,
            curses.KEY_NPAGE,
            curses.KEY_HOME,
            curses.KEY_END,
        ):
            return "nav"
        if ch and ch.isprintable() and code != 127:
            self.query += ch
            return "edit"
        return "noop"


def render_search_bar(search, matched, total, width):
    """Render an inline search/filter bar for active input or locked filter."""
    count_color = "1;32" if matched else "1;31"
    if search.active:
        badge = paint("1;30;46", " SEARCH ")
        right = paint(count_color, f"{matched}/{total} matches")
        reserved = visible_width(badge) + visible_width(right) + 5
        query_w = max(4, width - reserved)
        shown = _tail_truncate(search.query, query_w)
        left = f"{badge} {paint('1;97', '/' + shown)}{paint('1;96', '▌')}"
    else:
        badge = paint("1;30;43", " FILTER ")
        count_txt = paint(count_color, f"({matched}/{total})")
        hint = paint("2", "/ edit · Esc clear")
        reserved = visible_width(badge) + visible_width(count_txt) + 5
        hint_w = visible_width(hint) + 2
        if width - reserved - hint_w >= 8:
            right = hint
            query_w = max(4, width - reserved - hint_w)
        else:
            right = ""
            query_w = max(4, width - reserved)
        shown = _tail_truncate(search.query.strip(), query_w)
        left = f"{badge} {paint('1;97', '/' + shown)}  {count_txt}"

    if right and visible_width(left) + visible_width(right) + 2 <= width:
        gap = width - visible_width(left) - visible_width(right)
        return left + (" " * gap) + right
    return left


def draw_box(title, body_lines, width, *, border_color="2", title_color="1;97"):
    """Render a rounded Unicode box of exact visible width."""
    inner = max(4, width - 4)
    title_clip = truncate_plain(title, max(1, inner - 1))
    top_fill = max(0, width - 5 - visible_width(title_clip))
    top = (
        paint(border_color, "╭─ ")
        + paint(title_color, title_clip)
        + paint(border_color, " " + "─" * top_fill + "╮")
    )
    rows = [top]
    for line in body_lines:
        rows.append(
            paint(border_color, "│ ")
            + pad_ansi(line, inner)
            + paint(border_color, " │")
        )
    rows.append(paint(border_color, "╰" + "─" * max(0, width - 2) + "╯"))
    return rows


def merge_columns(columns, gap=1):
    """Horizontally join lists of rendered lines."""
    if not columns:
        return []
    height = max(len(col) for col in columns)
    widths = [
        max((visible_width(line) for line in col), default=0) for col in columns
    ]
    spacer = " " * gap
    rows = []
    for index in range(height):
        parts = []
        for col, col_w in zip(columns, widths):
            line = col[index] if index < len(col) else ""
            parts.append(pad_ansi(line, col_w))
        rows.append(spacer.join(parts))
    return rows


def merge_split(left_lines, right_lines, left_w):
    """Join two vertical panes with a dimmed vertical divider."""
    total = max(len(left_lines), len(right_lines))
    divider = paint("2", " │ ")
    rows = []
    for index in range(total):
        left = left_lines[index] if index < len(left_lines) else ""
        right = right_lines[index] if index < len(right_lines) else ""
        rows.append(pad_ansi(left, left_w) + divider + right)
    return rows


def draw_page_frame(
    screen,
    title,
    render_body,
    footer,
    *,
    compact=False,
    event_line=None,
    resize_hint="Resize terminal to view screen",
):
    """Draw wordmark banner, title, body, optional status event line, and footer."""
    window = screen.window
    rows, columns = window.getmaxyx()
    window.erase()
    width = columns - 1
    min_rows = 7 if event_line is not None else 6
    if rows < min_rows or width < 22:
        if rows >= 1 and width >= 1:
            screen.draw_row(0, next(wrap(resize_hint, width)))
        window.refresh()
        return

    banner = () if compact else page_banner(rows, width)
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
        1, rows - len(headings) - (2 if event_line is not None else 1)
    )
    footer_lines = wrap_footer(footer, width)[:max_footer]
    footer_start = rows - len(footer_lines)
    content_end = footer_start - (1 if event_line is not None else 0)
    body_start = len(headings) + (1 if rows > 26 else 0)
    body_limit = max(0, content_end - body_start)

    body = render_body(width)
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
