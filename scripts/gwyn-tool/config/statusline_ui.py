"""Matrix Workbench TUI for inspecting, installing, and uninstalling Agent statuslines."""

import os
import curses

from content.paths import abbreviate_home
from agents.list_installed import AGENTS, executable_entries
from agents.statusline_settings import (
    STATUSLINE_AGENTS,
    PI_POWERLINE_PACKAGE,
    inspect_statusline,
    install_statusline,
    uninstall_statusline,
)

from .screen import BACK, QUIT, ENTER, Back, Quit, paint
from .ui_helpers import pad_ansi, short_path, truncate_plain, draw_page_frame


STATE_META = {
    "bundled": ("●", "Bundled", "1;32"),
    "partial": ("◐", "Partial", "1;33"),
    "custom": ("▲", "Custom", "1;35"),
    "absent": ("○", "Not installed", "2"),
    "error": ("✕", "Error", "1;31"),
}


def statusline_badge(state):
    if state == "n/a":
        return paint("2", "—")
    icon, label, color = STATE_META.get(state, ("?", state, "2"))
    return paint(color, f"{icon} {label}")


def _ownership_text(status):
    if status.state == "error":
        return paint("1;31", status.error or "Inspection error")
    if status.script_state == "bundled":
        if status.settings_hook == "custom":
            return paint(
                "1;35", "Bundled script, but settings.json uses custom command"
            )
        if status.settings_hook == "none":
            return paint(
                "33", "Bundled script installed, settings.json hook missing"
            )
        if status.legacy_powerline:
            return paint(
                "33", "Bundled script installed, legacy powerline still active"
            )
        return paint("32", "Matches bundled repo script")
    if status.script_state == "custom":
        return paint("1;35", "Modified locally (differs from bundled script)")
    if status.settings_hook == "custom":
        return paint(
            "1;35", "No bundled script; custom statusLine in settings.json"
        )
    if status.settings_hook == "configured":
        return paint(
            "33", "settings.json configured, but script file is missing"
        )
    return paint("2", "Not installed")


def _settings_text(status):
    path = short_path(status.settings_path)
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
        return paint(
            "32", f"{path} (statusLine -> {status.configured_command})"
        )
    if status.settings_hook == "custom":
        return paint(
            "1;35", f"{path} (statusLine -> {status.configured_command})"
        )
    return paint("2", f"{path} (no statusLine entry)")


def _hook_badge(status):
    if status.settings_hook == "error":
        return paint("1;31", "error")
    if status.spec.command is None:
        return paint("2", "auto-loaded")
    if status.settings_hook == "configured":
        return paint("32", "configured")
    if status.settings_hook == "custom":
        return paint("1;35", "custom hook")
    if status.script_state != "absent":
        return paint("33", "hook missing")
    return paint("2", "none")


def _script_badge(status):
    if status.script_state == "bundled":
        return paint("32", "bundled")
    if status.script_state == "custom":
        return paint("1;35", "custom")
    return paint("2", "absent")


def _note_badge(status, limit):
    notes = []
    if status.legacy_powerline:
        notes.append("legacy powerline ON")
    if status.has_cache:
        notes.append("cache present")
    if status.error:
        notes.append(status.error)
    if not notes:
        return paint("2", "—")
    color = (
        "1;31"
        if status.error
        else "33"
        if (status.legacy_powerline or status.has_cache)
        else "2"
    )
    return paint(color, truncate_plain(", ".join(notes), limit))


def _install_preview(status):
    script = short_path(status.script)
    settings = short_path(status.settings_path)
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
    script = short_path(status.script)
    settings = short_path(status.settings_path)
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
        steps.append(f"Clear cache {short_path(status.cache_path)}")
    return steps or ["Nothing to remove"]


def _installed_statusline_agents():
    cwd = os.getcwd()
    directories = [
        os.path.join(cwd, directory) for directory in os.get_exec_path()
    ]
    installed = set()
    for agent in STATUSLINE_AGENTS:
        try:
            if next(executable_entries(agent, directories), None) is not None:
                installed.add(agent)
        except OSError:
            continue
    return installed


class StatuslineInspector:
    """Matrix Workbench for Pi, Antigravity, and Claude statuslines."""

    def __init__(self, screen, home, root):
        self.screen = screen
        self.home = home
        self.root = root
        self.cursor = 0
        self.selected = _installed_statusline_agents()
        self.show_previews = False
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

    def ordered_selected(self):
        return [agent for agent in STATUSLINE_AGENTS if agent in self.selected]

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

    def _render_matrix_rows(self, width):
        rule_line = paint("2", "─" * max(12, width))
        if width < 76:
            lines = [paint("1", "AGENTS (Space to select)"), rule_line]
            for idx, agent in enumerate(STATUSLINE_AGENTS):
                status = self.statuses[agent]
                cur = idx == self.cursor
                checked = agent in self.selected
                mark = paint("1;96", "▸") if cur else " "
                box = paint("1;32", "[x]") if checked else paint("2", "[ ]")
                name = (
                    paint("1;96", AGENTS[agent])
                    if cur
                    else paint("1", AGENTS[agent])
                )
                lines.append(
                    f"{mark}{box} {name}  {statusline_badge(status.state)}"
                )
            return lines

        w_name = 13
        w_state = 15
        w_script = 11
        w_hook = 16
        w_note = max(12, width - (5 + w_name + w_state + w_script + w_hook + 5))
        header = (
            f"{paint('2', 'SEL')}  "
            + pad_ansi(paint("1", "AGENT"), w_name)
            + " "
            + pad_ansi(paint("1", "STATE"), w_state)
            + " "
            + pad_ansi(paint("1", "SCRIPT"), w_script)
            + " "
            + pad_ansi(paint("1", "SETTINGS HOOK"), w_hook)
            + " "
            + paint("1", "CACHE / NOTE")
        )
        lines = [header, rule_line]
        for idx, agent in enumerate(STATUSLINE_AGENTS):
            status = self.statuses[agent]
            cur = idx == self.cursor
            checked = agent in self.selected
            mark = paint("1;96", "▸") if cur else " "
            box = paint("1;32", "[x]") if checked else paint("2", "[ ]")
            name = (
                paint("1;96", AGENTS[agent])
                if cur
                else paint("1", AGENTS[agent])
            )
            lines.append(
                f"{mark}{box} "
                + pad_ansi(name, w_name)
                + " "
                + pad_ansi(statusline_badge(status.state), w_state)
                + " "
                + pad_ansi(_script_badge(status), w_script)
                + " "
                + pad_ansi(_hook_badge(status), w_hook)
                + " "
                + _note_badge(status, w_note)
            )
        return lines

    def _render_detail(self, width):
        status = self.current_status()
        name = AGENTS[status.agent]
        if self.show_previews:
            step_w = max(14, width - 15)
            lines = [paint("1;97", f"STEP PREVIEWS · {name}")]
            for step in _install_preview(status):
                scolor = "1;33" if step.startswith("⚠") else "32"
                lines.append(
                    f"  {paint('2', 'Install:  ')} {paint(scolor, truncate_plain(step, step_w))}"
                )
            for step in _uninstall_preview(status):
                scolor = "1;33" if step.startswith("⚠") else "33"
                lines.append(
                    f"  {paint('2', 'Uninstall:')} {paint(scolor, truncate_plain(step, step_w))}"
                )
            return lines

        lines = [
            f"{paint('1;97', f'INSPECT · {name}')}   {_ownership_text(status)}",
            f"  {paint('2', 'Script:  ')} {truncate_plain(short_path(status.script), max(12, width - 15))}  "
            + paint("2", f"(source: {status.spec.source})"),
            f"  {paint('2', 'Settings:')} {_settings_text(status)}",
        ]
        if status.cache_path is not None:
            cache_state = (
                paint("33", "present (cleared on uninstall)")
                if status.has_cache
                else paint("2", "absent")
            )
            lines.append(
                f"  {paint('2', 'Cache:   ')} {truncate_plain(short_path(status.cache_path), max(10, width - 30))} · {cache_state}"
            )
        return lines

    def _render_body(self, width):
        rule_line = paint("2", "─" * max(12, width))
        lines = [
            *self._render_matrix_rows(width),
            rule_line,
            *self._render_detail(width),
            rule_line,
        ]
        sel_n = len(self.selected)
        toggle_label = (
            "[3] Show inspect detail"
            if self.show_previews
            else "[3] Toggle step preview"
        )
        lines.append(
            paint("1", f"BATCH ({sel_n} selected): ")
            + paint("1;32" if sel_n else "2", f"[1] Install / Repair ({sel_n})")
            + "   "
            + paint("1;33" if sel_n else "2", f"[2] Uninstall ({sel_n})")
            + "   "
            + paint("36", toggle_label)
        )
        return lines

    def _footer(self):
        return (
            "↑↓ Row  │  Space Select  │  a/n All/None  │  "
            "1 Install  │  2 Uninstall  │  3/Tab Preview  │  r Refresh  │  Esc Back  │  q Exit"
        )

    def _draw(self):
        title = f"Statusline  ·  {self._summary_counts()}"
        draw_page_frame(
            self.screen,
            title,
            self._render_body,
            self._footer(),
            event_line=f"Last: {self.last_event}",
            resize_hint="Resize terminal to view Statusline",
        )

    def _apply_batch(self, action, targets, *, force=False):
        succeeded = []
        skipped = []
        errors = []
        for agent in targets:
            status = self.statuses[agent]
            if status.state == "error":
                errors.append(
                    f"{AGENTS[agent]} ({abbreviate_home(status.error)})"
                )
                continue
            try:
                if action == "install":
                    install_statusline(
                        agent, self.home, self.root, overwrite=force
                    )
                    succeeded.append(AGENTS[agent])
                else:
                    changed, _ = uninstall_statusline(
                        agent, self.home, self.root, remove_custom=force
                    )
                    if changed:
                        succeeded.append(AGENTS[agent])
                    else:
                        skipped.append(AGENTS[agent])
            except (OSError, ValueError) as error:
                errors.append(
                    f"{AGENTS[agent]} ({abbreviate_home(str(error))})"
                )

        verb = "Installed" if action == "install" else "Uninstalled"
        parts = []
        if succeeded:
            color = "1;32" if action == "install" else "1;33"
            parts.append(paint(color, f"✓ {verb} {', '.join(succeeded)}"))
        if skipped:
            parts.append(
                paint("2", f"– Skipped {', '.join(skipped)} (not installed)")
            )
        if errors:
            parts.append(paint("1;31", f"✕ Failed: {'; '.join(errors)}"))
        self.last_event = (
            "  ".join(parts) if parts else paint("2", "No changes.")
        )
        self.refresh()

    def _build_plan(self, action, targets):
        lines = []
        preview_fn = (
            _install_preview if action == "install" else _uninstall_preview
        )
        for agent in targets:
            status = self.statuses[agent]
            lines.append(
                f"{paint('1', AGENTS[agent])}  {statusline_badge(status.state)}"
            )
            for step in preview_fn(status):
                color = (
                    "1;31"
                    if status.state == "error"
                    else "1;33"
                    if step.startswith("⚠")
                    else "2"
                )
                lines.append(f"  {paint(color, '· ' + step)}")
        return lines

    def _trigger(self, action):
        targets = self.ordered_selected()
        if not targets:
            self.last_event = paint(
                "33", "Select at least one agent with Space first."
            )
            return
        if all(self.statuses[agent].state == "error" for agent in targets):
            self.last_event = paint(
                "1;31", f"✕ Cannot {action}: all selected agents have errors."
            )
            return
        if action == "uninstall":
            active = [
                agent
                for agent in targets
                if self.statuses[agent].state != "absent"
                or self.statuses[agent].has_cache
            ]
            if not active:
                self.last_event = paint(
                    "2", "– Selected statusline(s) are not installed."
                )
                return
        is_install = action == "install"
        try:
            confirmed = self.screen.confirm(
                f"Execution plan / Statusline {action}",
                self._build_plan(action, targets),
                action="Install" if is_install else "Uninstall",
                default=is_install,
                destructive=not is_install,
            )
        except Back:
            confirmed = False
        if not confirmed:
            self.last_event = paint("2", f"Cancelled statusline {action}.")
            return
        has_custom = any(
            self.statuses[agent].state == "custom" for agent in targets
        )
        self._apply_batch(action, targets, force=has_custom)

    def _handle_selection_key(self, key):
        if key in (curses.KEY_UP, ord("k")):
            self.cursor = (self.cursor - 1) % len(STATUSLINE_AGENTS)
        elif key in (curses.KEY_DOWN, ord("j")):
            self.cursor = (self.cursor + 1) % len(STATUSLINE_AGENTS)
        elif key == ord(" "):
            self.selected.symmetric_difference_update({self.current_agent()})
        elif key in (ord("a"), ord("A")):
            self.selected = set(STATUSLINE_AGENTS)
        elif key in (ord("n"), ord("N")):
            self.selected.clear()
        else:
            return False
        return True

    def _handle_action_key(self, key):
        if key in (ord("3"), 9, curses.KEY_BTAB):
            self.show_previews = not self.show_previews
        elif key == ord("1") or key in ENTER:
            self._trigger("install")
        elif key == ord("2"):
            self._trigger("uninstall")
        elif key in (ord("r"), ord("R")):
            self.refresh(announce=True)

    def run(self):
        while True:
            self._draw()
            key = self.screen.key()
            if key in QUIT:
                raise Quit
            if key in BACK:
                return
            if not self._handle_selection_key(key):
                self._handle_action_key(key)
