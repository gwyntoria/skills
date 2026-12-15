"""Split Gallery TUI for inspecting, switching, installing, and uninstalling Agent statuslines."""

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

from .screen import BACK, QUIT, ENTER, Back, Quit, paint
from .ui_helpers import (
    draw_box,
    pad_ansi,
    short_path,
    merge_split,
    truncate_plain,
    draw_page_frame,
)


STATE_META = {
    "bundled": ("●", "Bundled", "1;32"),
    "partial": ("◐", "Partial", "1;33"),
    "custom": ("▲", "Custom", "1;35"),
    "absent": ("○", "Not installed", "2"),
    "error": ("✕", "Error", "1;31"),
}

VARIANT_PREVIEWS = {
    ("pi", "powerline"): (
        paint("1;35", " Gemini 4 Neon ")
        + paint("1;32", " ● idle ")
        + paint("36", " ~/skills · main ")
        + paint("33", " 45% 52K in"),
    ),
    ("pi", "matrix"): (
        paint("36", "╭─ Agent ─────────────────┬─ Workspace & Budget ───────╮"),
        paint("36", "│ Pi  High ▰▰▰▰▱          │ ~/skills       ⎇ main +2   │"),
        paint("36", "│ project:trusted  ○ idle │ ▓▓▓▓░░░░ 45%   52K in      │"),
        paint("36", "╰─────────────────────────┴─────────── v1.10.0  14:30 ─╯"),
    ),
    ("agy", "powerline"): (
        paint("1;35", " Gemini 4 Neon ")
        + paint("1;33", " ● high ")
        + paint("1;32", " tool · 2 sub ")
        + paint("36", " main +2 ~3 ")
        + paint("32", " ████░░ 68% "),
    ),
    ("agy", "matrix"): (
        paint("2", "╭─ ")
        + paint("1;36", "AGENT")
        + paint("2", " ──────────────────┬─ ")
        + paint("1;36", "WORKSPACE & BUDGET")
        + paint("2", " ─────────╮"),
        paint("2", "│ ")
        + paint("1;97", "Gemini 4 Neon ")
        + paint("1;33", "HIGH ▰▰▰▰▱")
        + paint("2", " │ ")
        + paint("37", "~/skills ")
        + paint("32", "⎇ main +2 ~3")
        + paint("2", "        │"),
        paint("2", "│ ")
        + paint("2", "mode:")
        + paint("33", "auto")
        + paint("1;33", " ● tool · 2 sub")
        + paint("2", " │ ")
        + paint("33", "▓▓▓▓▓░░░ 68%")
        + paint("2", " │ ")
        + paint("36", "142K")
        + paint("2", " │ ")
        + paint("32", "5h:72%")
        + paint("2", " │"),
        paint("2", "╰──────────────────────────┴───────────── v0.4.2 · 17:30 ─╯"),
    ),
    ("agy", "minimal"): (
        paint("1;33", "● tool")
        + paint("2", " (2 sub) · ")
        + paint("1;97", "Gemini 4 Neon ")
        + paint("1;33", "◆ high ")
        + paint("2", "/")
        + paint("33", "auto")
        + paint("2", " · in ")
        + paint("37", "~/skills")
        + paint("2", " on ")
        + paint("1;32", "main"),
        paint("2", "ctx ")
        + paint("33", "●●●○○ 68%")
        + paint("2", " (142K in / 18K out) · 5h ")
        + paint("32", "72%")
        + paint("2", " / 7d ")
        + paint("32", "88%")
        + paint("2", " · v0.4.2 17:30"),
    ),
    ("claude", "default"): (
        paint("1;36", "Opus 4.6")
        + paint("2", " | ")
        + paint("32", "~/skills on main")
        + paint("2", " | ")
        + paint("33", "ctx 74% left")
        + paint("2", " | ")
        + paint("37", "5h 80%"),
    ),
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
        style_suffix = ""
        if status.installed_variant and len(status.spec.variants) > 1:
            label = status.spec.variant_by_id(status.installed_variant).label
            style_suffix = f" ({label})"
        if status.settings_hook == "custom":
            return paint(
                "1;35",
                f"Bundled script{style_suffix}, but settings.json uses custom command",
            )
        if status.settings_hook == "none":
            return paint(
                "33",
                f"Bundled script{style_suffix} installed, settings.json hook missing",
            )
        if status.legacy_powerline:
            return paint(
                "33", "Bundled script installed, legacy powerline still active"
            )
        return paint("32", f"Matches bundled script{style_suffix}")
    if status.script_state == "custom":
        return paint("1;35", "Modified locally (differs from bundled scripts)")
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


def _install_intent(status, variant_id):
    script = short_path(status.script)
    settings = short_path(status.settings_path)
    if status.state == "error":
        return "error", [f"Fix error first: {status.error}"]

    target = status.spec.variant_by_id(variant_id)
    steps = []
    if status.script_state == "custom":
        action_label = f"Overwrite → {target.label}"
        steps.append(
            f"⚠ Overwrite custom {script} with {target.label} ({target.source})"
        )
    elif status.script_state == "bundled":
        if status.installed_variant == target.id:
            verb = "Repair" if status.state == "partial" else "Refresh"
            action_label = f"{verb} {target.label}"
            steps.append(f"Keep/refresh {script} ({target.source})")
        else:
            prev = status.installed_variant or "bundled"
            action_label = f"Switch {prev} → {target.id}"
            steps.append(
                f"Switch {script}: {prev} → {target.id} ({target.source})"
            )
    else:
        action_label = f"Install {target.label}"
        steps.append(f"Write {script} from {target.source}")

    if status.spec.command is None:
        if status.legacy_powerline:
            steps.append(f"Disable {PI_POWERLINE_PACKAGE} in {settings}")
    elif status.settings_hook == "custom":
        steps.append(f"⚠ Replace custom statusLine in {settings}")
    elif status.settings_hook != "configured":
        steps.append(f"Set statusLine -> {status.spec.command} in {settings}")
    else:
        steps.append(f"Keep statusLine -> {status.spec.command} in {settings}")
    return action_label, steps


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
        style_note = (
            f" ({status.installed_variant})"
            if status.installed_variant and len(status.spec.variants) > 1
            else ""
        )
        steps.append(f"Remove {script}{style_note}")
    if status.spec.command is not None:
        if status.settings_hook == "custom":
            steps.append(f"⚠ Remove custom statusLine key from {settings}")
        elif status.settings_hook == "configured":
            steps.append(f"Remove statusLine key from {settings}")
    if status.has_cache and status.cache_path is not None:
        steps.append(f"Clear cache {short_path(status.cache_path)}")
    return steps or ["Nothing to remove"]


def _preview_lines(agent, variant):
    lines = VARIANT_PREVIEWS.get((agent, variant.id))
    if lines:
        return list(lines)
    return [paint("2", f"{variant.label} ({variant.source})")]


class StatuslineInspector:
    """Split Gallery workbench for Pi, Antigravity, and Claude statuslines."""

    def __init__(self, screen, home, root):
        self.screen = screen
        self.home = home
        self.root = root
        self.cursor = 0
        self.chosen = {}
        self.show_plan = False
        self.statuses = {}
        self.last_event = paint("2", "Ready.")
        self.refresh(sync_chosen=True)

    def refresh(self, *, announce=False, sync_chosen=False):
        self.statuses = {
            agent: inspect_statusline(agent, self.home, self.root)
            for agent in STATUSLINE_AGENTS
        }
        for agent, status in self.statuses.items():
            if sync_chosen or agent not in self.chosen:
                self.chosen[agent] = (
                    status.installed_variant or status.spec.default_variant
                )
        if announce:
            self.last_event = paint("36", "Refreshed status from disk.")

    def current_agent(self):
        return STATUSLINE_AGENTS[self.cursor]

    def current_status(self):
        return self.statuses[self.current_agent()]

    def current_variant(self):
        status = self.current_status()
        return status.spec.variant_by_id(self.chosen[status.agent])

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

    def _render_agent_rail(self, rail_w):
        lines = [paint("1", "AGENTS"), paint("2", "─" * rail_w)]
        name_w = min(12, max(8, rail_w - 14))
        for idx, agent in enumerate(STATUSLINE_AGENTS):
            status = self.statuses[agent]
            cur = idx == self.cursor
            mark = paint("1;96", "▸") if cur else " "
            name = (
                paint("1;96", AGENTS[agent])
                if cur
                else paint("1", AGENTS[agent])
            )
            icon, _, color = STATE_META.get(status.state, ("?", status.state, "2"))
            style_note = (
                status.installed_variant
                if status.installed_variant
                else "custom"
                if status.script_state == "custom"
                else "error"
                if status.state == "error"
                else "none"
            )
            lines.append(
                f"{mark} {pad_ansi(name, name_w)} {paint(color, icon)} "
                + paint("2", truncate_plain(style_note, max(4, rail_w - name_w - 5)))
            )
            if len(status.spec.variants) > 1:
                lines.append(
                    f"   {paint('2', f'{len(status.spec.variants)} styles bundled')}"
                )
            elif status.has_cache:
                lines.append(f"   {paint('33', 'cache present')}")
            else:
                lines.append("")

        lines.extend(
            [
                paint("2", "─" * rail_w),
                paint("2", "↑↓   Switch agent"),
                paint("2", "1-3  Pick style"),
                paint("2", "←→   Cycle style"),
                paint("2", "⏎    Install / switch"),
                paint("2", "u    Uninstall"),
                paint("2", "p    Plan / preview"),
            ]
        )
        return lines

    def _render_studio_pane(self, pane_w):
        status = self.current_status()
        target = self.current_variant()
        action_label, install_steps = _install_intent(status, target.id)

        lines = [
            f"{paint('1;97', AGENTS[status.agent].upper())}  "
            f"{statusline_badge(status.state)}  {_ownership_text(status)}",
            paint("2", "─" * pane_w),
        ]

        tabs = []
        for idx, variant in enumerate(status.spec.variants, start=1):
            is_picked = variant.id == target.id
            is_installed = status.installed_variant == variant.id
            dot = "●" if is_installed else "○"
            raw = f"[{idx}] {dot} {variant.label}"
            tabs.append(paint("1;96", raw) if is_picked else paint("2", raw))
        lines.append("  ".join(tabs))

        font_badge = (
            paint("33", "[Nerd Font]")
            if target.nerd_font
            else paint("32", "[Pure Unicode]")
        )
        lines.append(
            f"{paint('2', truncate_plain(target.summary, max(12, pane_w - 16)))}  {font_badge}"
        )

        if self.show_plan:
            step_w = max(14, pane_w - 14)
            plan_lines = [paint("1;97", f"Install ({action_label}):")]
            for step in install_steps:
                color = "1;33" if step.startswith("⚠") else "32"
                plan_lines.append(
                    f"  {paint(color, '· ' + truncate_plain(step, step_w))}"
                )
            plan_lines.append(paint("1;97", "Uninstall:"))
            for step in _uninstall_preview(status):
                color = "1;33" if step.startswith("⚠") else "2"
                plan_lines.append(
                    f"  {paint(color, '· ' + truncate_plain(step, step_w))}"
                )
            lines.extend(
                draw_box(
                    f"Step Plan · {target.label}",
                    plan_lines,
                    min(pane_w, 78),
                )
            )
        else:
            border_color = (
                "32"
                if status.installed_variant == target.id
                and status.state == "bundled"
                else "36"
            )
            lines.extend(
                draw_box(
                    f"Preview · {target.label}",
                    _preview_lines(status.agent, target),
                    min(pane_w, 78),
                    border_color=border_color,
                )
            )

        path_w = max(12, pane_w - 11)
        lines.append(
            f"{paint('2', 'Script:  ')} {truncate_plain(short_path(status.script), path_w)}"
        )
        lines.append(
            f"{paint('2', 'Source:  ')} {truncate_plain(target.source, path_w)}"
        )
        lines.append(f"{paint('2', 'Settings:')} {_settings_text(status)}")
        if status.cache_path is not None:
            cache_state = (
                paint("33", "present (cleared on uninstall)")
                if status.has_cache
                else paint("2", "absent")
            )
            lines.append(
                f"{paint('2', 'Cache:   ')} "
                + truncate_plain(short_path(status.cache_path), max(10, pane_w - 30))
                + f" · {cache_state}"
            )

        action_color = (
            "1;31"
            if status.state == "error"
            else "1;35"
            if status.script_state == "custom"
            else "1;32"
        )
        can_uninstall = status.state != "absent" or status.has_cache
        toggle_label = (
            "[p] Show preview" if self.show_plan else "[p] Step plan"
        )
        lines.append(
            paint(action_color, f"[Enter/i] {action_label}")
            + "   "
            + paint("1;33" if can_uninstall else "2", "[u] Uninstall")
            + "   "
            + paint("36", toggle_label)
        )
        return lines

    def _render_body(self, width):
        if width < 72:
            rail = self._render_agent_rail(width)
            pane = self._render_studio_pane(width)
            return [*rail[: 2 + len(STATUSLINE_AGENTS) * 2], paint("2", "─" * width), *pane]
        left_w = max(24, min(30, width // 3))
        right_w = max(36, width - left_w - 3)
        return merge_split(
            self._render_agent_rail(left_w),
            self._render_studio_pane(right_w),
            left_w,
        )

    def _footer(self):
        return (
            "↑↓ Agent  │  1-3 / ←→ Style  │  Enter/i Install  │  "
            "u Uninstall  │  p Plan/Preview  │  r Refresh  │  Esc Back  │  q Exit"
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

    def _cycle_style(self, delta):
        status = self.current_status()
        ids = status.spec.variant_ids()
        if len(ids) <= 1:
            return
        idx = ids.index(self.chosen[status.agent])
        new_id = ids[(idx + delta) % len(ids)]
        self.chosen[status.agent] = new_id
        variant = status.spec.variant_by_id(new_id)
        self.last_event = paint(
            "36", f"{AGENTS[status.agent]} style selected: {variant.label}"
        )

    def _pick_style_index(self, index):
        status = self.current_status()
        variants = status.spec.variants
        if index >= len(variants):
            return
        variant = variants[index]
        self.chosen[status.agent] = variant.id
        self.last_event = paint(
            "36", f"{AGENTS[status.agent]} style selected: {variant.label}"
        )

    def _build_plan_lines(self, action):
        status = self.current_status()
        target = self.current_variant()
        header = f"{paint('1', AGENTS[status.agent])}  {statusline_badge(status.state)}"
        if action == "install" and len(status.spec.variants) > 1:
            header += paint("36", f"  →  {target.label}")
        lines = [header]
        steps = (
            _install_intent(status, target.id)[1]
            if action == "install"
            else _uninstall_preview(status)
        )
        for step in steps:
            color = (
                "1;31"
                if status.state == "error"
                else "1;33"
                if step.startswith("⚠")
                else "2"
            )
            lines.append(f"  {paint(color, '· ' + step)}")
        return lines

    def _trigger_install(self):
        status = self.current_status()
        agent = status.agent
        if status.state == "error":
            self.last_event = paint(
                "1;31", f"✕ Cannot install {AGENTS[agent]}: {abbreviate_home(status.error)}"
            )
            return
        target = self.current_variant()
        action_label, _ = _install_intent(status, target.id)
        try:
            confirmed = self.screen.confirm(
                f"Execution plan / {AGENTS[agent]} statusline",
                self._build_plan_lines("install"),
                action=action_label,
                default=True,
                destructive=status.state == "custom",
            )
        except Back:
            confirmed = False
        if not confirmed:
            self.last_event = paint("2", "Cancelled statusline install.")
            return
        try:
            message = install_statusline(
                agent,
                self.home,
                self.root,
                variant=target.id,
                overwrite=(status.state == "custom"),
            )
            self.last_event = paint("1;32", f"✓ {message}")
        except (OSError, ValueError) as error:
            self.last_event = paint(
                "1;31", f"✕ {AGENTS[agent]} ({abbreviate_home(str(error))})"
            )
        self.refresh()

    def _trigger_uninstall(self):
        status = self.current_status()
        agent = status.agent
        if status.state == "error":
            self.last_event = paint(
                "1;31",
                f"✕ Cannot uninstall {AGENTS[agent]}: {abbreviate_home(status.error)}",
            )
            return
        if status.state == "absent" and not status.has_cache:
            self.last_event = paint(
                "2", f"– {AGENTS[agent]} statusline is not installed."
            )
            return
        try:
            confirmed = self.screen.confirm(
                f"Execution plan / Uninstall {AGENTS[agent]} statusline",
                self._build_plan_lines("uninstall"),
                action="Uninstall",
                default=False,
                destructive=True,
            )
        except Back:
            confirmed = False
        if not confirmed:
            self.last_event = paint("2", "Cancelled statusline uninstall.")
            return
        try:
            changed, message = uninstall_statusline(
                agent,
                self.home,
                self.root,
                remove_custom=(status.state == "custom"),
            )
            color = "1;33" if changed else "2"
            prefix = "✓ " if changed else "– "
            self.last_event = paint(color, f"{prefix}{message}")
        except (OSError, ValueError) as error:
            self.last_event = paint(
                "1;31", f"✕ {AGENTS[agent]} ({abbreviate_home(str(error))})"
            )
        self.refresh()

    def _handle_key(self, key):
        if key in (curses.KEY_UP, ord("k")):
            self.cursor = (self.cursor - 1) % len(STATUSLINE_AGENTS)
        elif key in (curses.KEY_DOWN, ord("j")):
            self.cursor = (self.cursor + 1) % len(STATUSLINE_AGENTS)
        elif key in (curses.KEY_LEFT, ord("h"), curses.KEY_BTAB):
            self._cycle_style(-1)
        elif key in (curses.KEY_RIGHT, ord("l"), 9):
            self._cycle_style(1)
        elif ord("1") <= key <= ord("9"):
            self._pick_style_index(key - ord("1"))
        elif key in ENTER or key in (ord("i"), ord("I")):
            self._trigger_install()
        elif key in (ord("u"), ord("U")):
            self._trigger_uninstall()
        elif key in (ord("p"), ord("P")):
            self.show_plan = not self.show_plan
        elif key in (ord("r"), ord("R")):
            self.refresh(announce=True, sync_chosen=True)

    def run(self):
        while True:
            self._draw()
            key = self.screen.key()
            if key in QUIT:
                raise Quit
            if key in BACK:
                return
            self._handle_key(key)
