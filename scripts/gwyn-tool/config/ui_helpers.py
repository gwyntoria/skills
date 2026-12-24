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
