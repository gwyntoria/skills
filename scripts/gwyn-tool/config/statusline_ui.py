"""Split Inspector TUI for installing and uninstalling Agent statuslines."""

import curses

from content.paths import abbreviate_home
from agents.list_installed import AGENTS
from agents.statusline_settings import (
    STATUSLINE_AGENTS,
    PI_POWERLINE_PACKAGE,
    inspect_statusline,
    install_statusline,
    uninstall_statusline,
)

from .screen import (
    BACK,
    QUIT,
    ENTER,
    COMPACT_WORDMARK,
    TITLE_BURGUNDY,
    Quit,
    wrap,
    paint,
    chunks,
    cells_for,
    page_banner,
)


STATE_META = {
    "bundled": ("●", "Bundled", "1;32"),
    "partial": ("◐", "Partial", "1;33"),
    "custom": ("▲", "Custom", "1;35"),
    "absent": ("○", "Not installed", "2"),
    "error": ("✕", "Error", "1;31"),
}


def _visible_width(text):
    total = 0
    for part, _, _ in chunks(text):
        for char in part:
            total += cells_for(char)
    return total


def _pad_ansi(text, target):
    gap = target - _visible_width(text)
    return text + (" " * gap if gap > 0 else "")


def _truncate_plain(text, limit):
    if limit <= 0:
        return ""
    out = []
    used = 0
    for char in text:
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


def _short_path(path):
    return abbreviate_home(str(path))


def _ownership_text(status):
    if status.state == "error":
        return paint("1;31", status.error or "Inspection error")
    if status.script_state == "bundled":
        if status.settings_hook == "custom":
            return paint("1;35", "Bundled script, but settings.json uses custom command")
        if status.settings_hook == "none":
            return paint("33", "Bundled script installed, settings.json hook missing")
        if status.legacy_powerline:
            return paint("33", "Bundled script installed, legacy powerline still active")
        return paint("32", "Matches bundled repo script")
    if status.script_state == "custom":
        return paint("1;35", "Modified locally (differs from bundled script)")
    if status.settings_hook == "custom":
        return paint("1;35", "No bundled script; custom statusLine in settings.json")
    if status.settings_hook == "configured":
        return paint("33", "settings.json configured, but script file is missing")
    return paint("2", "Not installed")


def _settings_text(status):
    path = _short_path(status.settings_path)
    if status.settings_hook == "error":
        return paint("1;31", f"{path} ({status.error})")
    if status.spec.command is None:
        if status.legacy_powerline:
            return paint(
                "33",
                f"{path} ({PI_POWERLINE_PACKAGE} active — install disables it)",
            )
        return paint("2", f"{path} (extensions auto-loaded)")
    if status.settings_hook == "configured":
        return paint("32", f"{path} (statusLine -> {status.configured_command})")
    if status.settings_hook == "custom":
        return paint(
            "1;35",
            f"{path} (statusLine -> {status.configured_command})",
        )
    return paint("2", f"{path} (no statusLine entry)")


def _install_preview(status):
    script = _short_path(status.script)
    settings = _short_path(status.settings_path)
    if status.state == "error":
        return [f"Fix error first: {status.error}"]
    steps = []
    if status.script_state == "custom":
        steps.append(f"⚠ Overwrite custom {script}")
    elif status.script_state == "bundled":
        steps.append(f"Keep/refresh {script} from {status.spec.source}")
    else:
        steps.append(f"Write {script} from {status.spec.source}")
    if status.spec.command is None:
        if status.legacy_powerline:
            steps.append(f"Disable {PI_POWERLINE_PACKAGE} in {settings}")
    elif status.settings_hook == "custom":
        steps.append(f"⚠ Replace custom statusLine in {settings}")
    else:
        steps.append(f"Set statusLine in {settings}")
    return steps


def _uninstall_preview(status):
    script = _short_path(status.script)
    settings = _short_path(status.settings_path)
    if status.state == "error":
        return [f"Fix error first: {status.error}"]
    if status.state == "absent" and not status.has_cache:
        return ["Nothing to remove (not installed)"]
    steps = []
    if status.script_state == "custom":
        steps.append(f"⚠ Remove custom {script}")
    elif status.script_state == "bundled":
        steps.append(f"Remove {script}")
    if status.spec.command is not None:
        if status.settings_hook == "custom":
            steps.append(f"⚠ Remove custom statusLine key from {settings}")
        elif status.settings_hook == "configured":
            steps.append(f"Remove statusLine key from {settings}")
    if status.has_cache and status.cache_path is not None:
        steps.append(f"Clear cache {_short_path(status.cache_path)}")
    return steps or ["Nothing to remove"]


class StatuslineInspector:
    """Split-pane master-detail inspector for Pi, Antigravity, and Claude statuslines."""

    def __init__(self, screen, home, root):
        self.screen = screen
        self.home = home
        self.root = root
        self.cursor = 0
        self.action_cursor = 0  # 0 = install, 1 = uninstall
        self.pending_confirm = None  # None | "install" | "uninstall"
        self.statuses = {}
        self.last_event = paint("2", "Ready.")
        self.refresh()

    def refresh(self, *, announce=False):
        self.statuses = {
            agent: inspect_statusline(agent, self.home, self.root)
            for agent in STATUSLINE_AGENTS
        }
        if announce:
            self.last_event = paint("36", "Refreshed status from disk.")

    def current_agent(self):
        return STATUSLINE_AGENTS[self.cursor]

    def current_status(self):
        return self.statuses[self.current_agent()]

    def _summary_counts(self):
        counts = {key: 0 for key in STATE_META}
        for status in self.statuses.values():
            counts[status.state] = counts.get(status.state, 0) + 1
        parts = []
        for state in ("bundled", "partial", "custom", "absent", "error"):
            if counts[state]:
                _, label, color = STATE_META[state]
                parts.append(paint(color, f"{counts[state]} {label.lower()}"))
        return " · ".join(parts)

    def _left_lines(self, left_w):
        lines = [
            paint("1", "AGENTS"),
            paint("2", "─" * max(8, left_w - 2)),
        ]
        for idx, agent in enumerate(STATUSLINE_AGENTS):
            status = self.statuses[agent]
            icon, label, color = STATE_META[status.state]
            selected = idx == self.cursor
            prefix = paint("1;96", "▸ ") if selected else "  "
            name_txt = (
                paint("1;96", AGENTS[agent])
                if selected
                else paint("1", AGENTS[agent])
            )
            lines.append(f"{prefix}{name_txt}")
            lines.append(f"    {paint(color, f'{icon} {label}')}")
            if agent == "pi" and status.legacy_powerline:
                lines.append(f"    {paint('33', '↳ legacy footer ON')}")
            elif status.state == "partial":
                lines.append(f"    {paint('33', '↳ needs repair')}")
            elif status.has_cache:
                lines.append(f"    {paint('2', '↳ cache present')}")
        lines.append(paint("2", "─" * max(8, left_w - 2)))
        lines.append(paint("2", "Summary: ") + self._summary_counts())
        return lines

    def _right_lines(self, right_w):
        status = self.current_status()
        name = AGENTS[status.agent]
        icon, label, color = STATE_META[status.state]
        val_w = max(12, right_w - 14)

        lines = [
            f"{paint('1;97', name + ' Statusline')}   {paint(color, f'[ {icon} {label.upper()} ]')}",
            paint("2", "─" * max(12, right_w - 2)),
            f"{paint('2', 'Ownership:')}  {_ownership_text(status)}",
            f"{paint('2', 'Script:   ')}  {_truncate_plain(_short_path(status.script), val_w)}",
            f"{paint('2', 'Source:   ')}  {_truncate_plain(status.spec.source, val_w)}",
            f"{paint('2', 'Settings: ')}  {_settings_text(status)}",
        ]
        if status.cache_path is not None:
            cache_state = (
                paint("33", "present (cleared on uninstall)")
                if status.has_cache
                else paint("2", "absent")
            )
            lines.append(
                f"{paint('2', 'Cache:    ')}  "
                f"{_truncate_plain(_short_path(status.cache_path), max(10, val_w - 14))} · {cache_state}"
            )

        lines.append("")
        lines.append(paint("1", "ACTIONS  (Tab / 1 / 2)"))

        install_verb = (
            "Install bundled"
            if status.state == "absent"
            else "Complete / repair bundled setup"
            if status.state == "partial"
            else "Overwrite custom with bundled"
            if status.state == "custom"
            else "Reinstall bundled"
        )
        uninstall_verb = (
            "Uninstall (not installed)"
            if status.state == "absent" and not status.has_cache
            else "Force-remove custom statusline"
            if status.state == "custom"
            else "Uninstall bundled statusline"
        )

        step_w = max(12, right_w - 10)
        mark_1 = paint("1;96", "▸ [1]") if self.action_cursor == 0 else "  [1]"
        if status.state == "error":
            title_1 = paint("2", install_verb)
        else:
            title_1 = (
                paint("1;32", install_verb)
                if self.action_cursor == 0
                else paint("32", install_verb)
            )
        lines.append(f"{mark_1} {title_1}")
        for step in _install_preview(status):
            step_color = "1;33" if step.startswith("⚠") else "2"
            lines.append(
                f"       {paint(step_color, '· ' + _truncate_plain(step, step_w))}"
            )

        mark_2 = paint("1;96", "▸ [2]") if self.action_cursor == 1 else "  [2]"
        if status.state == "error" or (
            status.state == "absent" and not status.has_cache
        ):
            title_2 = paint("2", uninstall_verb)
        elif status.state == "custom":
            title_2 = paint("1;31", uninstall_verb)
        else:
            title_2 = (
                paint("1;33", uninstall_verb)
                if self.action_cursor == 1
                else paint("33", uninstall_verb)
            )
        lines.append(f"{mark_2} {title_2}")
        for step in _uninstall_preview(status):
            step_color = "1;33" if step.startswith("⚠") else "2"
            lines.append(
                f"       {paint(step_color, '· ' + _truncate_plain(step, step_w))}"
            )

        if self.pending_confirm is not None:
            verb = "OVERWRITE" if self.pending_confirm == "install" else "REMOVE"
            lines.append(
                paint("1;33", f"⚠ Confirm {verb} custom {name}? ")
                + paint("1;32", "[y] Yes")
                + "  "
                + paint("2", "[n] Cancel")
            )
        return lines

    def _render_body(self, width):
        if width < 76:
            return [
                *self._left_lines(width),
                "",
                *self._right_lines(width),
                f"Last: {self.last_event}",
            ]

        left_w = max(24, min(32, width // 3))
        right_w = width - left_w - 3
        left = self._left_lines(left_w)
        right = self._right_lines(right_w)
        total = max(len(left), len(right))
        divider = paint("2", " │ ")
        merged = []
        for idx in range(total):
            l_line = left[idx] if idx < len(left) else ""
            r_line = right[idx] if idx < len(right) else ""
            if _visible_width(l_line) > left_w:
                l_line = _truncate_plain(
                    "".join(part for part, _, _ in chunks(l_line)), left_w
                )
            merged.append(_pad_ansi(l_line, left_w) + divider + r_line)
        merged.append(f"Last: {self.last_event}")
        return merged

    def _footer(self):
        if self.pending_confirm is not None:
            return "y Confirm  │  n / Esc Cancel  │  q Exit"
        return (
            "↑↓ Agent  │  Tab Focus Action  │  Enter / 1 / 2 Run  │  "
            "r Refresh  │  Esc Back  │  q Exit"
        )

    def _draw(self):
        window = self.screen.window
        rows, columns = window.getmaxyx()
        window.erase()
        width = columns - 1
        if rows < 6 or width < 20:
            if rows >= 1 and width >= 1:
                self.screen.draw_row(
                    0, next(wrap("Resize terminal to view Statusline", width))
                )
            window.refresh()
            return

        banner = page_banner(rows, width)
        title = "Statusline"
        if not banner:
            title = f"{COMPACT_WORDMARK} · {title}"
        title_color = (
            TITLE_BURGUNDY
            if self.screen.color_enabled and curses.COLORS >= 256
            else curses.COLOR_RED
        )
        headings = (*banner, title)
        for idx, heading in enumerate(headings):
            self.screen.draw_row(
                idx,
                next(wrap(paint("1", heading), width)),
                default_colors=(title_color, -1),
            )

        footer_row = rows - 1
        body_start = len(headings) + (1 if rows > 26 else 0)
        body_limit = max(0, footer_row - body_start)
        body = self._render_body(width)
        for idx, line in enumerate(body[:body_limit]):
            row = body_start + idx
            if 0 <= row < footer_row:
                self.screen.draw_row(row, next(wrap(line, width)))

        footer = self._footer()
        if _visible_width(footer) > width:
            footer = footer.replace("  │  ", " │ ")
        self.screen.draw_row(footer_row, next(wrap(footer, width)), curses.A_DIM)
        window.refresh()

    def _apply(self, action, *, force=False):
        agent = self.current_agent()
        try:
            if action == "install":
                message = install_statusline(
                    agent, self.home, self.root, overwrite=force
                )
                self.last_event = paint("1;32", f"✓ {message}")
            else:
                changed, message = uninstall_statusline(
                    agent, self.home, self.root, remove_custom=force
                )
                style = "1;33" if changed else "2"
                prefix = "✓" if changed else "–"
                self.last_event = paint(style, f"{prefix} {message}")
        except (OSError, ValueError) as error:
            self.last_event = paint("1;31", f"✕ {abbreviate_home(str(error))}")
        finally:
            self.refresh()

    def _trigger(self, action):
        status = self.current_status()
        if status.state == "error":
            self.last_event = paint(
                "1;31", f"✕ Cannot {action}: {abbreviate_home(status.error)}"
            )
            return
        if action == "uninstall" and status.state == "absent" and not status.has_cache:
            self.last_event = paint(
                "2", f"– {AGENTS[status.agent]} statusline is not installed."
            )
            return
        if status.state == "custom":
            self.pending_confirm = action
            return
        self._apply(action)

    def run(self):
        while True:
            self._draw()
            key = self.screen.key()
            if key in QUIT:
                raise Quit
            if self.pending_confirm is not None:
                if key in (ord("y"), ord("Y"), *ENTER):
                    action = self.pending_confirm
                    self.pending_confirm = None
                    self._apply(action, force=True)
                elif key in (ord("n"), ord("N"), *BACK):
                    self.pending_confirm = None
                    self.last_event = paint(
                        "2", "Cancelled action on custom statusline."
                    )
                continue
            if key in (curses.KEY_UP, ord("k")):
                self.cursor = (self.cursor - 1) % len(STATUSLINE_AGENTS)
            elif key in (curses.KEY_DOWN, ord("j")):
                self.cursor = (self.cursor + 1) % len(STATUSLINE_AGENTS)
            elif key in (9, curses.KEY_BTAB):
                self.action_cursor = 1 - self.action_cursor
            elif key == ord("1"):
                self.action_cursor = 0
                self._trigger("install")
            elif key == ord("2"):
                self.action_cursor = 1
                self._trigger("uninstall")
            elif key in ENTER:
                self._trigger("install" if self.action_cursor == 0 else "uninstall")
            elif key in (ord("r"), ord("R")):
                self.refresh(announce=True)
            elif key in BACK:
                return
