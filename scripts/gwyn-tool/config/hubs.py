"""Interactive hub screens for Skill, Rule (Command Deck) and Agent (Overview)."""

import os
import curses
from io import StringIO
from pathlib import Path
from contextlib import redirect_stderr
from dataclasses import field, dataclass

from rules import installation
from content import list_installed
from content.paths import (
    ANTIGRAVITY_RULES,
    SKILL_DIRECTORIES,
    symlink,
    entry_stat,
)
from agents.profiles import PROFILES
from agents.list_installed import AGENTS, executable_entries
from agents.statusline_settings import STATUSLINE_AGENTS, inspect_statusline

from .screen import BACK, QUIT, ENTER, Back, Quit, paint
from .execution import BUNDLES, PI_PACKAGES
from .ui_helpers import (
    draw_box,
    pad_ansi,
    short_path,
    merge_split,
    merge_columns,
    truncate_plain,
    draw_page_frame,
)
from .statusline_ui import statusline_badge


AGENT_ORDER = ("codex", "pi", "agy", "claude")


@dataclass
class InstalledEntry:
    name: str
    origin: str = ""
    path: str = ""
    is_link: bool = False
    broken: bool = False


@dataclass
class LocationBucket:
    key: str
    label: str
    path: str
    items: list[InstalledEntry] = field(default_factory=list)
    note: str = ""

    @property
    def count(self):
        return len(self.items)

    @property
    def user_count(self):
        return sum(1 for item in self.items if item.origin != "build-in")


@dataclass
class AgentSnapshot:
    key: str
    name: str
    cli_paths: list[tuple[str, str]] = field(default_factory=list)
    profile_dir: str = ""
    profile_exists: bool = False
    cleanable_entries: list[str] = field(default_factory=list)
    content_entries: list[str] = field(default_factory=list)
    statusline_state: str = "n/a"
    statusline_detail: str = ""
    bundles: tuple[str, ...] = ()

    @property
    def installed(self):
        return bool(self.cli_paths)


def _scan_skills_scope(home, project, scope):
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

    by_title = {}

    def collect(title, rows):
        entries = []
        for name, origin, file_path in rows:
            is_link = False
            if file_path is not None:
                try:
                    is_link = symlink(entry_stat(file_path))
                except OSError:
                    is_link = False
            entries.append(
                InstalledEntry(
                    name=str(name),
                    origin=""
                    if origin == list_installed.BROKEN
                    else str(origin),
                    path=short_path(file_path) if file_path is not None else "",
                    is_link=is_link,
                    broken=(origin == list_installed.BROKEN),
                )
            )
        by_title[title] = entries

    try:
        with redirect_stderr(StringIO()):
            list_installed.print_skills(
                collect, root, scope, ("1", "1", "1", "1"), agy
            )
    except OSError:
        pass

    return [
        LocationBucket(
            key=key,
            label=label,
            path=short_path(path),
            items=by_title.get(f"Skills · {label}", []),
        )
        for key, label, path in target_defs
    ]


def _scan_rules_scope(home, project, scope):
    root = home if scope == "global" else project
    pi_path = installation.pi_rule_path(home)
    by_title = {}

    def collect(title, rows):
        entries = []
        for name, origin, file_path in rows:
            is_link = False
            if file_path is not None:
                try:
                    is_link = symlink(entry_stat(file_path))
                except OSError:
                    is_link = False
            entries.append(
                InstalledEntry(
                    name=str(name),
                    origin=""
                    if origin == list_installed.BROKEN
                    else str(origin),
                    path=short_path(file_path) if file_path is not None else "",
                    is_link=is_link,
                    broken=(origin == list_installed.BROKEN),
                )
            )
        by_title[title] = entries

    try:
        with redirect_stderr(StringIO()):
            list_installed.print_rules(
                collect, root, scope, "1", "1", "1", str(pi_path), "1"
            )
    except OSError:
        pass

    if scope == "project":
        return [
            LocationBucket(
                key="project",
                label="Project Rules",
                path=short_path(root / "docs/rules"),
                items=by_title.get("Rules · Shared project rules", []),
            )
        ]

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
    return [
        LocationBucket(
            key=key,
            label=label,
            path=short_path(path),
            items=by_title.get(title, []),
        )
        for key, label, path, title in defs
    ]


def _scan_bundled_rules(root):
    rules_dir = root / "rules"
    try:
        if not rules_dir.is_dir():
            return []
        return sorted(
            path.stem for path in rules_dir.glob("*.md") if path.is_file()
        )
    except OSError:
        return []


def _inspect_agent_profile(key, profile, prof_path):
    cleanable = []
    content = []
    try:
        if not prof_path.is_dir():
            return False, cleanable, content
        known_entries = set(profile.get("entries", ()))
        patterns = tuple(profile.get("patterns", ()))
        known_content = set(profile.get("content", ()))
        for child in sorted(prof_path.iterdir()):
            name = child.name
            if name in known_content:
                content.append(name)
            elif (
                name in known_entries
                or any(pattern.search(name) for pattern in patterns)
                or (key == "agy" and name != "statusline.py")
            ):
                cleanable.append(name)
        return True, cleanable, content
    except OSError:
        return False, cleanable, content


def _inspect_agent_statusline(key, home, root):
    if key not in STATUSLINE_AGENTS:
        return "n/a", "No bundled statusline"
    try:
        status = inspect_statusline(key, home, root)
    except OSError as error:
        return "error", short_path(error)
    detail = (
        status.error
        if status.state == "error"
        else f"{status.state} ({short_path(status.script)})"
    )
    return status.state, detail


def inspect_agents(home, root):
    cwd = os.getcwd()
    directories = [
        os.path.join(cwd, directory) for directory in os.get_exec_path()
    ]
    snapshots = []
    for key in AGENT_ORDER:
        profile = PROFILES[key]
        override = profile.get("override")
        configured = os.environ.get(override) if override else None
        prof_path = (
            Path(configured).expanduser()
            if configured
            else home / profile["fallback"]
        )
        try:
            cli_paths = [
                (short_path(entry), short_path(executable))
                for entry, executable in executable_entries(key, directories)
            ]
        except OSError:
            cli_paths = []
        exists, cleanable, content = _inspect_agent_profile(
            key, profile, prof_path
        )
        sl_state, sl_detail = _inspect_agent_statusline(key, home, root)
        snapshots.append(
            AgentSnapshot(
                key=key,
                name=AGENTS[key],
                cli_paths=cli_paths,
                profile_dir=short_path(prof_path),
                profile_exists=exists,
                cleanable_entries=cleanable,
                content_entries=content,
                statusline_state=sl_state,
                statusline_detail=sl_detail,
                bundles=BUNDLES.get(key, ()),
            )
        )
    return snapshots


class ContentDeck:
    """Command Deck hub (Variant C) for Skill and Rule workflows."""

    def __init__(self, session, kind):
        self.session = session
        self.screen = session.screen
        self.kind = kind  # "Skill" | "Rule"
        self.scope = "global"
        self.cursor = 0
        self.buckets = {"global": [], "project": []}
        self.bundled_rules = []
        self.last_event = paint("2", "Ready.")
        self.refresh()

    def refresh(self, *, announce=False):
        scanner = (
            _scan_skills_scope if self.kind == "Skill" else _scan_rules_scope
        )
        self.buckets = {
            "global": scanner(
                self.session.home, self.session.project, "global"
            ),
            "project": scanner(
                self.session.home, self.session.project, "project"
            ),
        }
        if self.kind == "Rule":
            self.bundled_rules = _scan_bundled_rules(self.session.root)
        if announce:
            self.last_event = paint(
                "36", "Refreshed local inventory from disk."
            )

    def _actions(self):
        current = self.buckets[self.scope]
        total = sum(bucket.count for bucket in current)
        if self.kind == "Skill":
            return [
                ("install", "Install", f"Add skills ({self.scope})", "32"),
                ("remove", "Remove", f"Clean installed ({total})", "33"),
                (
                    "local",
                    "List Local",
                    f"Inspect {total} in {self.scope}",
                    "36",
                ),
                (
                    "remote",
                    "Browse Remote",
                    f"{len(self.session.manifest.skill_sources)} catalog repos",
                    "36",
                ),
            ]
        return [
            ("install", "Install", f"Add rules ({self.scope})", "32"),
            ("remove", "Remove", f"Clean installed ({total})", "33"),
            ("local", "List Local", f"Inspect {total} in {self.scope}", "36"),
            ("remote", "Browse Remote", "Waza & Gwyntoria sources", "36"),
        ]

    def _catalog_lines(self, max_w):
        manifest = self.session.manifest
        if self.kind == "Skill":
            lines = [
                paint(
                    "1", f"CATALOG REPOSITORIES ({len(manifest.skill_sources)})"
                )
            ]
            for source in manifest.skill_sources:
                dot = paint("1;32", "●") if source.defaults else paint("2", "○")
                deps = (
                    f" · {len(source.dependencies)} deps"
                    if source.dependencies
                    else ""
                )
                info = f"{len(source.defaults)} defaults{deps}"
                lines.append(
                    f"  {dot} {pad_ansi(paint('1', source.repository), 24)} "
                    + paint("2", truncate_plain(info, max(8, max_w - 30)))
                )
            return lines

        waza = manifest.rule_sources["waza"]
        gwyn = manifest.rule_sources["gwyntoria"]
        waza_defaults = ", ".join(waza.defaults) or "none"
        return [
            paint("1", "RULE CATALOG SOURCES"),
            f"  {paint('1;32', '●')} {pad_ansi(paint('1', waza.repository), 22)} "
            + paint(
                "2",
                truncate_plain(
                    f"defaults: {waza_defaults}", max(8, max_w - 28)
                ),
            ),
            f"  {paint('1;36', '●')} {pad_ansi(paint('1', gwyn.repository), 22)} "
            + paint("2", f"{len(self.bundled_rules)} bundled local rules"),
        ]

    def _render_cards(self, width):
        g_buckets = self.buckets["global"]
        p_buckets = self.buckets["project"]
        g_cnt = sum(bucket.count for bucket in g_buckets)
        p_cnt = sum(bucket.count for bucket in p_buckets)
        if width < 72:
            return [
                f"Global: {paint('1;32', str(g_cnt))}  ·  "
                f"Project: {paint('1;36', str(p_cnt))}  ·  "
                f"Scope: {paint('1;96', self.scope.title())}"
            ]

        card_w = max(20, (width - 2) // 3)
        g_top = (
            " ".join(f"{b.label}({b.count})" for b in g_buckets if b.count)
            or "None installed"
        )
        p_top = (
            " ".join(f"{b.label}({b.count})" for b in p_buckets if b.count)
            or "Empty project"
        )
        manifest = self.session.manifest
        if self.kind == "Skill":
            repo_n = len(manifest.skill_sources)
            def_n = sum(len(s.defaults) for s in manifest.skill_sources)
            repo_names = [
                s.repository.split("/", 1)[-1] for s in manifest.skill_sources
            ]
            preview = " · ".join(repo_names[:3]) + (
                f" +{len(repo_names) - 3}" if len(repo_names) > 3 else ""
            )
            cat_l1 = paint("1;36", f"{repo_n} repos · {def_n} defaults")
            cat_l2 = paint("2", truncate_plain(preview, card_w - 4))
        else:
            cat_l1 = paint("1;36", "2 sources · Waza + Gwyntoria")
            cat_l2 = paint(
                "2",
                truncate_plain(
                    f"{len(manifest.waza_defaults)} waza · {len(self.bundled_rules)} bundled",
                    card_w - 4,
                ),
            )

        c1 = draw_box(
            "GLOBAL (~)" + (" ★" if self.scope == "global" else ""),
            [
                paint(
                    "1;32" if g_cnt else "2",
                    f"{'●' if g_cnt else '○'} {g_cnt} installed",
                ),
                paint("2", truncate_plain(g_top, card_w - 4)),
            ],
            card_w,
            border_color="96" if self.scope == "global" else "2",
        )
        c2 = draw_box(
            f"PROJECT ({self.session.project.name})"
            + (" ★" if self.scope == "project" else ""),
            [
                paint(
                    "1;32" if p_cnt else "2",
                    f"{'●' if p_cnt else '○'} {p_cnt} installed",
                ),
                paint("2", truncate_plain(p_top, card_w - 4)),
            ],
            card_w,
            border_color="96" if self.scope == "project" else "2",
        )
        c3 = draw_box("CATALOGS", [cat_l1, cat_l2], card_w, border_color="2")
        return merge_columns([c1, c2, c3], gap=1)

    def _render_preview(self, action_id, action_label, right_w):
        lines = [
            paint("1;97", f"LIVE PREVIEW · {action_label}"),
            paint("2", "─" * max(12, right_w - 2)),
        ]
        buckets = self.buckets[self.scope]
        if action_id == "install":
            lines.append(
                f"{paint('2', 'Active scope:')}  {paint('1;96', self.scope.title())} "
                + paint("2", "(press g to toggle)")
            )
            lines.extend(self._catalog_lines(right_w))
        elif action_id == "remove":
            removable = [
                bucket
                for bucket in buckets
                if (bucket.user_count if self.kind == "Skill" else bucket.count)
                > 0
            ]
            if not removable:
                lines.append(
                    paint("2", f"Nothing removable in {self.scope} scope.")
                )
            else:
                lines.append(
                    paint(
                        "2", f"Removable items across {self.scope} locations:"
                    )
                )
                for bucket in removable:
                    cnt = (
                        bucket.user_count
                        if self.kind == "Skill"
                        else bucket.count
                    )
                    sample = ", ".join(
                        item.name
                        for item in bucket.items
                        if self.kind == "Rule" or item.origin != "build-in"
                    )
                    lines.append(
                        f"  {paint('1;33', f'{bucket.label} ({cnt})')}  "
                        + paint(
                            "2", truncate_plain(sample, max(10, right_w - 22))
                        )
                    )
        elif action_id == "local":
            lines.append(paint("2", f"Installed inventory ({self.scope}):"))
            for bucket in buckets:
                dot = paint("1;32", "●") if bucket.count else paint("2", "○")
                lines.append(
                    f"  {dot} {pad_ansi(paint('1', bucket.label), 13)} {bucket.count:>2} items  "
                    + paint(
                        "2", truncate_plain(bucket.path, max(10, right_w - 28))
                    )
                )
        else:
            lines.extend(self._catalog_lines(right_w))
        return lines

    def _render_body(self, width):
        cards = self._render_cards(width)
        actions = self._actions()
        self.cursor = max(0, min(self.cursor, len(actions) - 1))

        left_w = max(24, min(30, width // 3))
        right_w = max(24, width - left_w - 3)
        left = [
            paint("1", "COMMAND DECK"),
            paint("2", "─" * max(8, left_w - 2)),
        ]
        for idx, (_aid, label, desc, color) in enumerate(actions):
            sel = idx == self.cursor
            mark = paint("1;96", f"▸ [{idx + 1}]") if sel else f"  [{idx + 1}]"
            title = paint(f"1;{color}" if sel else color, label)
            left.append(f"{mark} {title}")
            left.append(
                f"       {paint('2', truncate_plain(desc, left_w - 8))}"
            )

        active_id, active_label, _, _ = actions[self.cursor]
        right = self._render_preview(active_id, active_label, right_w)
        body = [*cards, ""]
        if width < 76:
            body.extend([*left, "", *right])
        else:
            body.extend(merge_split(left, right, left_w))
        return body

    def _draw(self):
        scope_pill = (
            f"{paint('1;96', '[Global]')} / {paint('2', 'Project')}"
            if self.scope == "global"
            else f"{paint('2', 'Global')} / {paint('1;96', '[Project]')}"
        )
        title = f"{self.kind}  ·  {scope_pill}"
        footer = (
            "↑↓ Action  │  Enter/1-4 Run  │  Tab/g Scope  │  "
            "r Refresh  │  Esc Back  │  q Exit"
        )
        draw_page_frame(
            self.screen,
            title,
            self._render_body,
            footer,
            event_line=f"Last: {self.last_event}",
            resize_hint=f"Resize terminal to view {self.kind}",
        )

    def _dispatch(self, index):
        actions = self._actions()
        if not 0 <= index < len(actions):
            return
        self.cursor = index
        action_id = actions[index][0]
        try:
            if action_id == "install":
                self.session.install_content(
                    self.kind, initial_scope=self.scope, skip_scope=True
                )
            elif action_id == "remove":
                self.session.remove_content(
                    self.kind, initial_scope=self.scope, skip_scope=True
                )
            elif action_id == "local":
                self.session.list_local_scope(self.kind, self.scope)
            elif action_id == "remote":
                self.session.list_remote(self.kind, scope=self.scope)
        except Back:
            self.last_event = paint("2", f"Returned from {actions[index][1]}.")
        else:
            self.last_event = paint(
                "36", f"Finished {actions[index][1]} ({self.scope})."
            )
        self.refresh()

    def run(self):
        while True:
            self._draw()
            key = self.screen.key()
            if key in QUIT:
                raise Quit
            if key in BACK:
                return
            if key in (9, ord("g"), ord("G")):
                self.scope = "project" if self.scope == "global" else "global"
                target = (
                    self.session.home
                    if self.scope == "global"
                    else self.session.project
                )
                self.last_event = paint(
                    "36",
                    f"Active scope: {self.scope.title()} ({short_path(target)}).",
                )
            elif key in (ord("r"), ord("R")):
                self.refresh(announce=True)
            elif key in (curses.KEY_UP, ord("k")):
                self.cursor = (self.cursor - 1) % len(self._actions())
            elif key in (curses.KEY_DOWN, ord("j")):
                self.cursor = (self.cursor + 1) % len(self._actions())
            elif key in ENTER:
                self._dispatch(self.cursor)
            elif ord("1") <= key <= ord("4"):
                self._dispatch(key - ord("1"))


class AgentWorkbench:
    """Agent overview with independent row selection and batch action focus."""

    ACTIONS = ("install", "cleanup", "uninstall")

    def __init__(self, session):
        self.session = session
        self.screen = session.screen
        self.cursor = 0
        self.action_index = 0
        self.show_paths = False
        self.agents = []
        self.selected = set()
        self.last_event = paint("2", "Ready.")
        self.refresh(init_selection=True)

    def refresh(self, *, init_selection=False, announce=False):
        self.agents = inspect_agents(self.session.home, self.session.root)
        if init_selection:
            self.selected = {ag.key for ag in self.agents if ag.installed} or {
                AGENT_ORDER[0]
            }
        if announce:
            self.last_event = paint(
                "36", "Refreshed agent status from PATH and disk."
            )

    def ordered_selected(self):
        return [ag.key for ag in self.agents if ag.key in self.selected]

    def _render_matrix_rows(self, width):
        rule_line = paint("2", "─" * max(12, width))
        if width < 76:
            lines = [paint("1", "AGENTS (Space to select)"), rule_line]
            for idx, ag in enumerate(self.agents):
                cur = idx == self.cursor
                checked = ag.key in self.selected
                mark = paint("1;96", "▸") if cur else " "
                box = paint("1;32", "[x]") if checked else paint("2", "[ ]")
                name = paint("1;96", ag.name) if cur else paint("1", ag.name)
                cli = (
                    paint("1;32", "● Active")
                    if ag.installed
                    else paint("2", "○ Missing")
                )
                lines.append(f"{mark}{box} {name}  {cli}")
            return lines

        if width < 95:
            w_name, w_cli, w_data, w_cont, w_sl = 11, 9, 12, 17, 15
        else:
            w_name, w_cli, w_data, w_cont, w_sl = 13, 12, 16, 18, 16
        w_bun = width - (10 + w_name + w_cli + w_data + w_cont + w_sl)
        if w_bun < 10:
            w_bun = 0
        header = (
            f"{paint('2', 'SEL')}  "
            + pad_ansi(paint("1", "AGENT"), w_name)
            + " "
            + pad_ansi(paint("1", "CLI"), w_cli)
            + " "
            + pad_ansi(paint("1", "DATA DIR"), w_data)
            + " "
            + pad_ansi(paint("1", "CONTENT"), w_cont)
            + " "
            + pad_ansi(paint("1", "STATUSLINE"), w_sl)
            + " "
            + (paint("1", "BUNDLES") if w_bun else "")
        )
        lines = [header, rule_line]
        for idx, ag in enumerate(self.agents):
            cur = idx == self.cursor
            checked = ag.key in self.selected
            mark = paint("1;96", "▸") if cur else " "
            box = paint("1;32", "[x]") if checked else paint("2", "[ ]")
            name = paint("1;96", ag.name) if cur else paint("1", ag.name)
            cli = (
                paint("1;32", "● Active")
                if ag.installed
                else paint("2", "○ Missing")
            )
            data_txt = (
                paint("33", f"{len(ag.cleanable_entries)} cleanable")
                if ag.cleanable_entries
                else (
                    paint("2", "clean")
                    if ag.profile_exists
                    else paint("2", "absent")
                )
            )
            cont_txt = (
                paint(
                    "36", truncate_plain(", ".join(ag.content_entries), w_cont)
                )
                if ag.content_entries
                else paint("2", "—")
            )
            sl_txt = statusline_badge(ag.statusline_state)
            bun_txt = (
                paint("2", truncate_plain(f"{len(PI_PACKAGES)} pkgs+SL", w_bun))
                if ag.key == "pi"
                else paint(
                    "2",
                    truncate_plain(
                        "Statusline" if ag.bundles else "CLI only", w_bun
                    ),
                )
            )
            lines.append(
                f"{mark}{box} "
                + pad_ansi(name, w_name)
                + " "
                + pad_ansi(cli, w_cli)
                + " "
                + pad_ansi(data_txt, w_data)
                + " "
                + pad_ansi(cont_txt, w_cont)
                + " "
                + pad_ansi(sl_txt, w_sl)
                + " "
                + bun_txt
            )
        return lines

    def _render_detail(self, width):
        ag = self.agents[self.cursor]
        if self.show_paths:
            lines = [paint("1;97", f"PATH & BUNDLES · {ag.name}")]
            if ag.cli_paths:
                for idx, (cmd_path, bin_path) in enumerate(ag.cli_paths[:3]):
                    tag = (
                        paint("1;32", " (Active)")
                        if idx == 0
                        else paint("2", " (Shadowed)")
                    )
                    lines.append(
                        f"  {paint('33', cmd_path)}{tag}  →  "
                        + truncate_plain(bin_path, max(12, width - 34))
                    )
            else:
                lines.append(f"  {paint('2', 'No executable found on PATH.')}")
            lines.append(
                f"  {paint('2', 'Statusline:')} {truncate_plain(ag.statusline_detail, max(12, width - 16))}"
            )
            return lines

        return [
            paint("1;96", f"{ag.name} / Profile"),
            f"Directory    {ag.profile_dir}",
            "Preserved    "
            + paint("36", ", ".join(ag.content_entries) or "None"),
            "Cleanable    "
            + paint(
                "33",
                truncate_plain(
                    f"{len(ag.cleanable_entries)} · "
                    + ", ".join(ag.cleanable_entries)
                    if ag.cleanable_entries
                    else "None",
                    width - 13,
                ),
            ),
        ]

    def _render_body(self, width):
        rule_line = paint("2", "─" * width)
        names = " · ".join(AGENTS[key] for key in self.ordered_selected())
        detail = self._render_detail(width)
        toggle = "[4] Show profile" if self.show_paths else "[4] Show PATH"
        detail[0] = pad_ansi(detail[0], width - len(toggle)) + paint(
            "36", toggle
        )
        actions = []
        for index, action in enumerate(self.ACTIONS):
            focused = index == self.action_index
            label = f"[{index + 1}] {action.title()}"
            color = ("32", "33", "31")[index]
            actions.append(
                paint(
                    "1;" + color if focused else color,
                    ("▸ " if focused else "  ") + label,
                )
            )
        return [
            *self._render_matrix_rows(width),
            rule_line,
            *detail,
            rule_line,
            paint("1", f"Batch · {len(self.selected)} selected  ")
            + paint("36", truncate_plain(names or "None", width - 20)),
            "   ".join(actions) if width >= 48 else actions[self.action_index],
        ]

    def _draw(self):
        installed = sum(1 for ag in self.agents if ag.installed)
        title = f"Agent  ·  {installed}/{len(self.agents)} on PATH"
        footer = (
            f"Tab Switch  │  Enter {self.ACTIONS[self.action_index].title()}  │  "
            "↑↓ Row  │  Space Select  │  a/n All/None  │  r Refresh  │  Esc Back  │  q Exit"
        )
        draw_page_frame(
            self.screen,
            title,
            self._render_body,
            footer,
            compact=True,
            event_line=f"Last: {self.last_event}",
            resize_hint="Resize terminal to view Agent",
        )

    def _run_batch(self, action):
        targets = self.ordered_selected()
        if not targets:
            self.last_event = paint(
                "33", "Select at least one agent with Space first."
            )
            return
        names = ", ".join(AGENTS[key] for key in targets)
        try:
            if action == "install":
                self.session.install_agents(preselected=targets)
            elif action == "cleanup":
                self.session.agent_lifecycle("Cleanup", preselected=targets)
            elif action == "uninstall":
                self.session.agent_lifecycle("Uninstall", preselected=targets)
        except Back:
            self.last_event = paint("2", f"Cancelled {action} for {names}.")
        else:
            self.last_event = paint("36", f"Finished {action} for {names}.")
        self.refresh()

    def _handle_selection_key(self, key):
        if key in (curses.KEY_UP, ord("k")):
            self.cursor = (self.cursor - 1) % len(self.agents)
        elif key in (curses.KEY_DOWN, ord("j")):
            self.cursor = (self.cursor + 1) % len(self.agents)
        elif key == ord(" "):
            self.selected.symmetric_difference_update(
                {self.agents[self.cursor].key}
            )
        elif key in (ord("a"), ord("A")):
            self.selected = {ag.key for ag in self.agents}
        elif key in (ord("n"), ord("N")):
            self.selected.clear()
        else:
            return False
        return True

    def _handle_action_key(self, key):
        if key == ord("4"):
            self.show_paths = not self.show_paths
        elif key in (9, curses.KEY_BTAB):
            step = 1 if key == 9 else -1
            self.action_index = (self.action_index + step) % len(self.ACTIONS)
        elif key in ENTER or ord("1") <= key <= ord("3"):
            if key not in ENTER:
                self.action_index = key - ord("1")
            self._run_batch(self.ACTIONS[self.action_index])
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
