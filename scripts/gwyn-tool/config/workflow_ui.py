"""Structured TUI workflows for Skill & Rule Install (Workbench), Remove (Workbench), and Browse (Matrix)."""

from __future__ import annotations

import os
import curses
from io import StringIO
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass

from rules import installation
from agents import list_installed as agent_list
from content.paths import ANTIGRAVITY_RULES, SKILL_DIRECTORIES, entry_stat
from content.catalog import GITHUB
from content.removal import AGENTS as REMOVAL_AGENTS, Removal, skill_groups

from .screen import BACK, QUIT, ENTER, Back, Quit, paint
from .execution import AGENTS
from .selection import Selection
from .ui_helpers import (
    SearchState,
    draw_box,
    pad_ansi,
    short_path,
    merge_split,
    visible_width,
    truncate_plain,
    render_search_bar,
)
from .list_local_ui import (
    LOCATION_SHORT,
    LocalItem,
    LocalBucket,
    _scope_pill,
    _window_slice,
    scan_local_rules,
    scan_local_skills,
    _draw_viewport_frame,
)


SKILL_TARGET_TO_LOCAL = {
    "universal": "shared",
    "claude-code": "claude",
}
REMOVAL_LOCATION_LABELS_SKILL = {
    "codex": "Shared",
    "agy": AGENTS["agy"],
    "claude": AGENTS["claude"],
}
REMOVAL_LOCATION_LABELS_RULE = {
    "codex": AGENTS["codex"],
    "pi": "Pi",
    "agy": AGENTS["agy"],
    "claude": AGENTS["claude"],
}


def _flag(value: bool) -> str:
    return "1" if value else "0"


def _capture(operation, *args) -> list[str]:
    result = StringIO()
    with redirect_stdout(result):
        operation(*args)
    return result.getvalue().splitlines()


def _skill_spec(source):
    return (source.kind, f"Skills / {source.repository}", source.repository, "")


def _rule_specs(session, *, browse: bool = False):
    waza = ("rules-waza", "Rules / Waza", "", "")
    gwyn = (
        ("rules-bundled", "Rules / Gwyntoria", "", "")
        if (not browse or session.mode == "archive")
        else ("rules-published", "Rules / Gwyntoria", "", "")
    )
    return gwyn, waza


def _rule_local_snippet(root: Path, name: str) -> tuple[str, tuple[str, ...]]:
    path = root / "rules" / f"{name}.md"
    try:
        if not path.is_file():
            return "", ()
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        heading = lines[0].lstrip("# ").strip() if lines else ""
        snippet = tuple(lines[1:4]) if len(lines) > 1 else ()
        return heading, snippet
    except OSError:
        return "", ()


def _local_lookup(
    buckets: list[LocalBucket], kind: str
) -> dict[str, dict[str, LocalItem]]:
    """Map normalized item name -> {location_key: LocalItem}."""
    mapping: dict[str, dict[str, LocalItem]] = {}
    for bucket in buckets:
        for item in bucket.items:
            if item.is_builtin:
                continue
            key = (
                item.name.removesuffix(".md")
                if kind == "Rule" and item.name.endswith(".md")
                else item.name
            )
            mapping.setdefault(key, {})[bucket.key] = item
    return mapping


def _pane_heading(label: str, active: bool, color: str = "1;96") -> str:
    return paint(color, f"▸ {label}") if active else paint("1", f"  {label}")


# ──────────────────────────────────────────────────────────────────────────────
# Install — Variant A: Unified Workbench (3-pane simultaneous workspace)
# ──────────────────────────────────────────────────────────────────────────────


class ContentInstallWorkbench:
    """Three-pane Unified Workbench for Skill and Rule installation."""

    def __init__(
        self,
        session,
        kind: str,
        *,
        initial_scope: str = "global",
        preselected: dict[str, set[str]] | None = None,
    ):
        self.session = session
        self.screen = session.screen
        self.kind = kind  # "Skill" | "Rule"
        self.scope = initial_scope
        self.preselected = {
            repo: set(names) for repo, names in (preselected or {}).items()
        }

        self.pane = 1 if preselected else 0  # 0=sources, 1=items, 2=targets
        self.repo_cursor = 0
        self.item_cursor = 0
        self.target_cursor = 0
        self.event = paint("2", "Ready.")

        self.sources: list[str] = []
        self.catalog_items: dict[str, list[str]] = {}
        self.catalog_errors: dict[str, str] = {}
        self.loaded_sources: set[str] = set()
        self.waza_dir: Path | None = None

        self.explicit: set[tuple[str, str]] = set()
        self.selection: Selection | None = None
        self.targets: set[str] = set()
        self.installed_clis: set[str] = set()
        self.local_buckets: list[LocalBucket] = []
        self.local_map: dict[str, dict[str, LocalItem]] = {}

        self._init_scope_state(apply_preselected=True)

    def _init_scope_state(self, *, apply_preselected: bool = False):
        self.installed_clis = agent_list.installed_agents(AGENTS)
        self._refresh_local()
        self.explicit.clear()
        self.catalog_items.clear()
        self.catalog_errors.clear()
        self.loaded_sources.clear()
        self.waza_dir = None

        if self.kind == "Skill":
            self.sources = [
                src.repository for src in self.session.manifest.skill_sources
            ]
            self.targets = self._default_skill_targets()
            initial_repos = []
            if apply_preselected and self.preselected:
                initial_repos = [
                    r for r in self.sources if r in self.preselected
                ]
            elif self.scope == "global":
                initial_repos = [
                    src.repository
                    for src in self.session.manifest.skill_sources
                    if src.defaults
                ]
            elif self.sources:
                initial_repos = [self.sources[0]]
            if initial_repos:
                self._load_skill_repos(
                    initial_repos,
                    apply_defaults=(
                        self.scope == "global" and not (apply_preselected and self.preselected)
                    ),
                )
        else:
            self.sources = ["Gwyntoria", "Waza"]
            self.targets = self._default_rule_targets()
            self._load_rule_catalogs(
                apply_defaults=(
                    self.scope == "global" and not (apply_preselected and self.preselected)
                )
            )

        if apply_preselected and self.preselected:
            for repo, names in self.preselected.items():
                available = set(self.catalog_items.get(repo, ()))
                for name in names:
                    if name in available:
                        self.explicit.add((repo, name))
            # Focus first preselected repo
            for idx, repo in enumerate(self.sources):
                if repo in self.preselected:
                    self.repo_cursor = idx
                    break
            self.preselected.clear()

        self._rebuild_selection()

    def _default_skill_targets(self) -> set[str]:
        if self.scope == "project":
            defaults = {"universal"}
            if "claude" in self.installed_clis:
                defaults.add("claude-code")
            return defaults
        defaults: set[str] = set()
        if "shared" in self.session.manifest.skill_default_targets:
            defaults.add("universal")
        if (
            "claude" in self.session.manifest.skill_default_targets
            or "claude" in self.installed_clis
        ):
            defaults.add("claude-code")
        return defaults or {"universal"}

    def _default_rule_targets(self) -> set[str]:
        if self.scope == "project":
            return {"project"}
        return set(self.session.manifest.rule_default_targets) | set(
            self.installed_clis
        )

    def _refresh_local(self):
        if self.kind == "Skill":
            self.local_buckets = scan_local_skills(
                self.session.home, self.session.project, self.scope
            )
        else:
            self.local_buckets = scan_local_rules(
                self.session.home, self.session.project, self.scope
            )
        self.local_map = _local_lookup(self.local_buckets, self.kind)

    def _target_defs(self) -> list[tuple[str, str, str, bool]]:
        root = self.session.project if self.scope == "project" else self.session.home
        if self.kind == "Skill":
            claude_root = (
                Path(os.environ.get("CLAUDE_CONFIG_DIR") or self.session.home / ".claude")
                if self.scope == "global"
                else root / ".claude"
            )
            defs = [
                ("universal", "Shared", short_path(root / ".agents/skills"), True),
                (
                    "claude-code",
                    AGENTS["claude"],
                    short_path(claude_root / "skills"),
                    "claude" in self.installed_clis,
                ),
            ]
            return defs

        if self.scope == "project":
            return [
                ("project", "Project", short_path(root / "docs/rules"), True)
            ]
        pi_path = installation.pi_rule_path(self.session.home)
        return [
            ("codex", AGENTS["codex"], short_path(self.session.home / ".codex/AGENTS.md"), "codex" in self.installed_clis),
            ("claude", AGENTS["claude"], short_path(self.session.home / ".claude/rules"), "claude" in self.installed_clis),
            ("pi", AGENTS["pi"], short_path(pi_path), "pi" in self.installed_clis),
            ("agy", AGENTS["agy"], short_path(self.session.home / ANTIGRAVITY_RULES), "agy" in self.installed_clis),
        ]

    def _load_skill_repos(self, repos: list[str], *, apply_defaults: bool = False):
        sources_by_repo = {
            src.repository: src for src in self.session.manifest.skill_sources
        }
        specs = [
            _skill_spec(sources_by_repo[r])
            for r in repos
            if r in sources_by_repo
        ]
        if not specs:
            return
        try:
            data, errors = self.session.catalogs.load(
                "Install / Skill catalogs", specs, self.screen.downloads
            )
        except Back:
            self.event = paint("33", "Catalog download cancelled.")
            return
        for r in repos:
            src = sources_by_repo.get(r)
            if src is None:
                continue
            spec = _skill_spec(src)
            if spec in errors:
                self.catalog_errors[r] = errors[spec][1].removeprefix(f"{spec[1]}: ")
                continue
            self.catalog_errors.pop(r, None)
            names = list(data.get(spec, ([], None))[0])
            self.catalog_items[r] = names
            self.loaded_sources.add(r)
            if apply_defaults and src.defaults:
                defaults = set(src.defaults)
                self.explicit.update((r, n) for n in names if n in defaults)
        if self.catalog_errors:
            self.event = paint(
                "33",
                f"{len(self.catalog_errors)} catalog(s) unavailable — press [r] to retry.",
            )

    def _load_rule_catalogs(self, *, apply_defaults: bool = False):
        gwyn_spec, waza_spec = _rule_specs(self.session, browse=False)
        try:
            data, errors = self.session.catalogs.load(
                f"Install / {self.scope.title()} / Rule catalogs",
                [gwyn_spec, waza_spec],
                self.screen.downloads,
            )
        except Back:
            self.event = paint("33", "Rule catalog load cancelled.")
            return
        if gwyn_spec in errors:
            self.catalog_errors["Gwyntoria"] = errors[gwyn_spec][1]
        else:
            self.catalog_errors.pop("Gwyntoria", None)
            self.catalog_items["Gwyntoria"] = list(data[gwyn_spec][0])
            self.loaded_sources.add("Gwyntoria")
            if apply_defaults:
                g_defs = set(self.session.manifest.gwyntoria_defaults)
                self.explicit.update(
                    ("Gwyntoria", n)
                    for n in self.catalog_items["Gwyntoria"]
                    if n in g_defs
                )
        if waza_spec in errors:
            self.catalog_errors["Waza"] = errors[waza_spec][1].removeprefix(
                f"{waza_spec[1]}: "
            )
            self.waza_dir = None
        else:
            self.catalog_errors.pop("Waza", None)
            names, waza_dir = data[waza_spec]
            self.catalog_items["Waza"] = list(names)
            self.waza_dir = waza_dir
            self.loaded_sources.add("Waza")
            if apply_defaults:
                w_defs = set(self.session.manifest.waza_defaults)
                self.explicit.update(
                    ("Waza", n)
                    for n in self.catalog_items["Waza"]
                    if n in w_defs
                )
        if self.catalog_errors:
            self.event = paint(
                "33",
                f"Unavailable: {', '.join(self.catalog_errors)} — press [r] to retry.",
            )

    def _rebuild_selection(self):
        groups = {
            repo: self.catalog_items[repo]
            for repo in self.sources
            if self.catalog_items.get(repo)
        }
        self.selection = Selection(
            groups,
            self.explicit,
            skills=(self.kind == "Skill"),
            dependencies=(
                self.session.manifest.skill_dependencies
                if self.kind == "Skill"
                else None
            ),
        )
        if self.selection.notice:
            self.event = paint("1;33", self.selection.notice)

    def _selected_sets(self) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
        if self.selection is None:
            return set(), set()
        selected = set(self.selection.selected)
        explicit = self.explicit & selected
        return explicit, selected - explicit

    def _item_display_name(self, repo: str, name: str) -> str:
        if self.kind == "Rule" and repo == "Waza":
            return name.removeprefix("waza-")
        return name

    def _is_default(self, repo: str, name: str) -> bool:
        if self.kind == "Skill":
            src = self.session.manifest.skill_source(repo)
            return src is not None and name in src.defaults
        if repo == "Waza":
            return name in self.session.manifest.waza_defaults
        return name in self.session.manifest.gwyntoria_defaults

    def _item_deps(self, repo: str, name: str) -> tuple[str, ...]:
        if self.kind != "Skill":
            return ()
        return tuple(
            self.session.manifest.skill_dependencies.get(repo, {}).get(name, ())
        )

    def _render_body(self, width: int, height: int) -> list[str]:
        self.repo_cursor = max(0, min(self.repo_cursor, max(0, len(self.sources) - 1)))
        active_repo = self.sources[self.repo_cursor] if self.sources else ""
        items = self.catalog_items.get(active_repo, [])
        self.item_cursor = max(0, min(self.item_cursor, max(0, len(items) - 1)))
        target_defs = self._target_defs()
        self.target_cursor = max(0, min(self.target_cursor, max(0, len(target_defs) - 1)))
        explicit, auto_deps = self._selected_sets()
        picked_all = explicit | auto_deps

        three_col = width >= 96
        if three_col:
            w1 = max(22, min(28, int(width * 0.24)))
            w3 = max(28, min(40, int(width * 0.34)))
            w2 = max(24, width - w1 - w3 - 6)
        else:
            w1 = max(20, int(width * 0.35))
            w2 = max(24, width - w1 - 3)
            w3 = w2

        # Pane 0: Sources
        p1 = [
            _pane_heading(f"SOURCES ({len(self.sources)})", self.pane == 0),
            paint("2", "─" * max(8, w1 - 1)),
        ]
        for idx, repo in enumerate(self.sources):
            is_cur = idx == self.repo_cursor
            mark = paint("1;96", "▸") if (is_cur and self.pane == 0) else ("›" if is_cur else " ")
            if repo in self.catalog_errors:
                dot = paint("1;31", "✕")
                badge = paint("1;31", "err")
            elif repo not in self.loaded_sources:
                dot = paint("2", "↓")
                badge = paint("2", "load")
            else:
                r_items = self.catalog_items.get(repo, [])
                r_sel = sum(1 for n in r_items if (repo, n) in picked_all)
                dot = paint("1;32", "●") if r_sel else paint("2", "○")
                badge = paint("1;32" if r_sel else "2", f"{r_sel}/{len(r_items)}")
            lbl_w = max(8, w1 - 5 - visible_width(badge))
            lbl = truncate_plain(repo, lbl_w)
            p1.append(
                f"{mark} {dot} {pad_ansi(paint('1;96' if is_cur else '1', lbl), lbl_w)} {badge}"
            )
        p1.append("")
        p1.append(paint("2", truncate_plain("Space: toggle / load", w1 - 1)))
        p1.append(paint("2", truncate_plain("★ default  ● local", w1 - 1)))

        # Pane 1: Items in active source
        p2 = [
            _pane_heading(
                f"ITEMS · {truncate_plain(active_repo, max(8, w2 - 12))}",
                self.pane == 1,
            ),
            paint("2", "─" * max(8, w2 - 1)),
        ]
        if active_repo in self.catalog_errors:
            p2.append(paint("1;31", "Catalog failed to load:"))
            p2.append(paint("33", truncate_plain(self.catalog_errors[active_repo], w2 - 1)))
            p2.append("")
            p2.append(paint("2", "Press [r] to retry download."))
        elif active_repo not in self.loaded_sources:
            p2.append(paint("2", "Catalog not downloaded yet."))
            p2.append(paint("36", "Press [Space] or [l] to fetch."))
        elif not items:
            p2.append(paint("2", "No items found in this catalog."))
        else:
            list_h = max(3, height - 6)
            start, end = _window_slice(len(items), self.item_cursor, list_h)
            for idx in range(start, end):
                name = items[idx]
                pair = (active_repo, name)
                is_cur = idx == self.item_cursor
                mark = paint("1;96", "▸") if (is_cur and self.pane == 1) else ("›" if is_cur else " ")
                if pair in explicit:
                    box = paint("1;32", "[x]")
                elif pair in auto_deps:
                    box = paint("1;36", "[+]")
                else:
                    box = paint("2", "[ ]")
                badges = ""
                if self._is_default(active_repo, name):
                    badges += paint("33", "★")
                if name in self.local_map:
                    badges += paint("32", "●")
                deps = self._item_deps(active_repo, name)
                if deps:
                    badges += paint("36", f"+{len(deps)}")
                disp = self._item_display_name(active_repo, name)
                name_w = max(8, w2 - 8 - visible_width(badges))
                styled = paint(
                    "1;96" if (is_cur and self.pane == 1) else "1",
                    truncate_plain(disp, name_w),
                )
                line = f"{mark} {box} {styled}"
                if badges:
                    gap = max(1, w2 - visible_width(line) - visible_width(badges))
                    line = f"{line}{' ' * gap}{badges}"
                p2.append(line)

            cur_name = items[self.item_cursor]
            p2.append(paint("2", "─" * max(8, w2 - 1)))
            deps = self._item_deps(active_repo, cur_name)
            if deps:
                p2.append(
                    paint("36", truncate_plain("Requires: " + ", ".join(deps), w2 - 1))
                )
            elif self.kind == "Rule" and active_repo == "Gwyntoria":
                heading, _ = _rule_local_snippet(self.session.root, cur_name)
                p2.append(
                    paint("2", truncate_plain(heading or f"rules/{cur_name}.md", w2 - 1))
                )
            else:
                local_locs = list(self.local_map.get(cur_name, {}).keys())
                info = (
                    "Installed in: " + ", ".join(local_locs)
                    if local_locs
                    else f"Remote · {active_repo}"
                )
                p2.append(paint("2", truncate_plain(info, w2 - 1)))

        # Pane 2: Targets + Execution Preview
        p3 = [
            _pane_heading("TARGETS & LIVE PLAN", self.pane == 2),
            paint("2", "─" * max(8, w3 - 1)),
        ]
        for idx, (key, label, dest, cli_ok) in enumerate(target_defs):
            is_cur = idx == self.target_cursor
            mark = paint("1;96", "▸") if (is_cur and self.pane == 2) else " "
            fixed = self.kind == "Rule" and self.scope == "project"
            box = paint("1;32", "[●]" if fixed else "[x]") if key in self.targets else paint("2", "[ ]")
            cli_tag = paint("32", "CLI") if cli_ok else paint("2", "n/a")
            dest_w = max(6, w3 - 24)
            p3.append(
                f"{mark} {box} {pad_ansi(paint('1', label), 12)} {cli_tag} "
                f"{paint('2', truncate_plain(dest, dest_w))}"
            )

        new_ops = 0
        upd_ops = 0
        active_targets = [k for k, *_ in target_defs if k in self.targets]
        for _, name in picked_all:
            for tk in active_targets:
                loc_key = (
                    SKILL_TARGET_TO_LOCAL.get(tk, tk)
                    if self.kind == "Skill"
                    else tk
                )
                if loc_key in self.local_map.get(name, {}):
                    upd_ops += 1
                else:
                    new_ops += 1

        p3.append("")
        ready = bool(picked_all and active_targets)
        plan_lines = [
            f"Items:  {paint('1;32', str(len(explicit)))} explicit"
            + (f"  + {paint('1;36', str(len(auto_deps)))} deps" if auto_deps else ""),
            f"Writes: {paint('1;32', f'+{new_ops} new')}  {paint('1;33', f'↻{upd_ops} existing')}",
            f"Scope:  {paint('1;96', self.scope.title())} ({len(active_targets)} target{'s' if len(active_targets) != 1 else ''})",
        ]
        if ready:
            max_samples = max(1, min(3, height - len(p3) - 8))
            sample = sorted(picked_all)[:max_samples]
            plan_lines.append(paint("2", "─" * max(8, w3 - 6)))
            for repo, name in sample:
                disp = self._item_display_name(repo, name)
                plan_lines.append(
                    paint("2", truncate_plain(f"→ {disp} ({repo.split('/')[-1]})", w3 - 6))
                )
            if len(picked_all) > max_samples:
                plan_lines.append(paint("2", f"  … +{len(picked_all) - max_samples} more"))
        else:
            plan_lines.append(paint("2", "Pick ≥1 item & ≥1 target."))

        p3.extend(
            draw_box(
                "EXECUTION PREVIEW",
                plan_lines,
                max(20, w3 - 1),
                border_color="32" if ready else "2",
                title_color="1;32" if ready else "2",
            )
        )

        if three_col:
            left_mid = merge_split(p1, p2, w1)
            return merge_split(left_mid, p3, w1 + 3 + w2)
        body = merge_split(p1, p2, w1)
        body.append(paint("2", "─" * width))
        body.extend(p3[: max(3, height - len(body) - 1)])
        return body

    def _toggle_repo_or_load(self, repo: str):
        if repo not in self.loaded_sources:
            if self.kind == "Skill":
                self._load_skill_repos([repo], apply_defaults=(self.scope == "global"))
            else:
                self._load_rule_catalogs(apply_defaults=False)
            self._rebuild_selection()
            return
        items = self.catalog_items.get(repo, [])
        if not items or self.selection is None:
            return
        pairs = {(repo, n) for n in items}
        self.selection.toggle(pairs, not pairs <= self.selection.selected)
        if self.selection.notice:
            self.event = paint("1;33", self.selection.notice)
        else:
            cnt = len(pairs & self.selection.selected)
            self.event = paint("36", f"{repo}: {cnt}/{len(items)} selected.")

    def _execute_install(self) -> bool:
        from .session import RuleInstall, SkillInstall

        explicit, auto_deps = self._selected_sets()
        picked = explicit | auto_deps
        target_defs = self._target_defs()
        agents = [k for k, *_ in target_defs if k in self.targets]
        if not picked or not agents:
            self.event = paint("1;33", "Select at least 1 item and 1 target first.")
            return False

        if self.kind == "Skill":
            wf = SkillInstall(
                self.session, initial_scope=self.scope, skip_scope=True
            )
            wf.explicit = set(explicit)
            wf.selected = {
                repo: [
                    name
                    for name in self.catalog_items.get(repo, [])
                    if (repo, name) in picked
                ]
                for repo in self.sources
                if any((repo, n) in picked for n in self.catalog_items.get(repo, []))
            }
            wf.agents = agents
            wf.errors = {}
            for repo, msg in self.catalog_errors.items():
                src = self.session.manifest.skill_source(repo)
                if src is not None:
                    spec = _skill_spec(src)
                    wf.errors[spec] = (1, f"{spec[1]}: {msg}")
            try:
                wf.confirm()
            except Back:
                self.event = paint("2", "Returned to Install workbench.")
                return False
            return True

        # Rule install
        wf = RuleInstall(self.session, initial_scope=self.scope, skip_scope=True)
        wf.waza = self.waza_dir
        wf.selected = [
            (repo, name)
            for repo in self.sources
            for name in self.catalog_items.get(repo, [])
            if (repo, name) in picked
        ]
        wf.agents = [] if self.scope == "project" else agents
        try:
            wf.confirm()
        except Back:
            self.event = paint("2", "Returned to Install workbench.")
            return False
        return True

    def _handle_key(self, key: int) -> bool:
        """Return True to exit workbench after completed install."""
        if key in (curses.KEY_RIGHT, 9):
            self.pane = (self.pane + 1) % 3
            if self.pane == 1 and self.sources:
                repo = self.sources[self.repo_cursor]
                if repo not in self.loaded_sources and repo not in self.catalog_errors:
                    if self.kind == "Skill":
                        self._load_skill_repos([repo], apply_defaults=(self.scope == "global"))
                        self._rebuild_selection()
            return False
        if key in (curses.KEY_LEFT, curses.KEY_BTAB):
            self.pane = (self.pane - 1) % 3
            return False
        if key in (ord("g"), ord("G")):
            self.scope = "project" if self.scope == "global" else "global"
            self.item_cursor = 0
            self.target_cursor = 0
            self._init_scope_state(apply_preselected=False)
            self.event = paint("36", f"Switched scope to {self.scope.title()}.")
            return False
        if key in (ord("r"), ord("R")):
            failed = list(self.catalog_errors)
            if failed:
                if self.kind == "Skill":
                    self._load_skill_repos(failed, apply_defaults=(self.scope == "global"))
                else:
                    self._load_rule_catalogs(apply_defaults=False)
                self._rebuild_selection()
            else:
                self._refresh_local()
                self.event = paint("36", "Refreshed local status.")
            return False

        active_repo = self.sources[self.repo_cursor] if self.sources else ""
        items = self.catalog_items.get(active_repo, [])
        target_defs = self._target_defs()

        if key in (ord("l"), ord("L")) and active_repo and active_repo not in self.loaded_sources:
            if self.kind == "Skill":
                self._load_skill_repos([active_repo], apply_defaults=(self.scope == "global"))
            else:
                self._load_rule_catalogs(apply_defaults=False)
            self._rebuild_selection()
            return False

        if key in (curses.KEY_UP, ord("k")):
            if self.pane == 0 and self.sources:
                self.repo_cursor = (self.repo_cursor - 1) % len(self.sources)
                self.item_cursor = 0
            elif self.pane == 1 and items:
                self.item_cursor = (self.item_cursor - 1) % len(items)
            elif self.pane == 2 and target_defs:
                self.target_cursor = (self.target_cursor - 1) % len(target_defs)
            return False
        if key in (curses.KEY_DOWN, ord("j")):
            if self.pane == 0 and self.sources:
                self.repo_cursor = (self.repo_cursor + 1) % len(self.sources)
                self.item_cursor = 0
            elif self.pane == 1 and items:
                self.item_cursor = (self.item_cursor + 1) % len(items)
            elif self.pane == 2 and target_defs:
                self.target_cursor = (self.target_cursor + 1) % len(target_defs)
            return False
        if key == ord(" "):
            if self.pane == 0 and active_repo:
                self._toggle_repo_or_load(active_repo)
            elif self.pane == 1 and items and self.selection is not None:
                pair = (active_repo, items[self.item_cursor])
                self.selection.toggle({pair}, pair not in self.selection.selected)
                self.event = (
                    paint("1;33", self.selection.notice)
                    if self.selection.notice
                    else paint(
                        "36",
                        f"{'Selected' if pair in self.selection.selected else 'Unselected'} "
                        f"{self._item_display_name(*pair)}.",
                    )
                )
            elif self.pane == 2 and target_defs:
                if not (self.kind == "Rule" and self.scope == "project"):
                    tk = target_defs[self.target_cursor][0]
                    if tk in self.targets:
                        self.targets.remove(tk)
                    else:
                        self.targets.add(tk)
                    self.event = paint("36", f"Targets: {', '.join(sorted(self.targets)) or 'none'}.")
            return False
        if key in (ord("a"), ord("A")) and items and self.selection is not None:
            self.selection.toggle({(active_repo, n) for n in items}, True)
            self.event = paint("36", f"Selected all in {active_repo}.")
            return False
        if key in (ord("n"), ord("N")) and self.selection is not None:
            if self.pane == 0:
                self.selection.toggle(set(self.selection.requirements), False)
                self.explicit.clear()
                self.event = paint("36", "Cleared selection in all sources.")
            elif self.pane == 1 and items:
                self.selection.toggle({(active_repo, n) for n in items}, False)
                self.event = paint("36", f"Cleared selection in {active_repo}.")
            return False
        if key in ENTER:
            return self._execute_install()
        return False

    def _draw(self):
        title = f"{self.kind} / Install  ·  {_scope_pill(self.scope)}"
        footer = (
            "←→/Tab Pane  │  ↑↓ Move  │  Space Toggle  │  a/n All/None  │  "
            "g Scope  │  r Retry/Refresh  │  Enter Review & Install  │  Esc Back  │  q Exit"
        )
        _draw_viewport_frame(
            self.screen,
            title,
            self._render_body,
            footer,
            event_line=self.event,
            resize_hint=f"Resize terminal to install {self.kind.lower()}s",
        )

    def run(self) -> bool:
        while True:
            self._draw()
            key = self.screen.key()
            if key in QUIT:
                raise Quit
            if key in BACK:
                return False
            if self._handle_key(key):
                return True


class _InstallPlanScreen:
    """Shared interactive confirm loop for Skill and Rule execution plans."""

    def _plan_title(self) -> str:
        raise NotImplementedError

    def _frame_width(self, width: int, *, show_paths: bool) -> int:
        raise NotImplementedError

    def _render_manifest(self, width: int) -> list[str]:
        raise NotImplementedError

    def _render_paths(self, width: int) -> list[str]:
        raise NotImplementedError

    def run(self) -> bool:
        selected = True
        show_paths = False
        offset = 0
        title = self._plan_title()

        while True:
            height, columns = self.screen.window.getmaxyx()
            width = columns - 1
            if height < 7 or width < 32:
                self.screen.display(
                    "Resize terminal", [], "Esc Back  │  q Exit"
                )
                self.screen.navigate(self.screen.key())
                continue

            lines = (
                self._render_paths(width)
                if show_paths
                else self._render_manifest(width)
            )
            view_hint = "v Manifest" if show_paths else "v Paths"
            base_footer = f"←→ Choose  │  {view_hint}  │  Enter Select  │  Esc Back  │  q Exit"
            scroll_footer = f"←→ Choose  │  ↑↓ Scroll  │  {view_hint}  │  Enter Select  │  Esc Back  │  q Exit"
            body_h = max(
                1,
                self.screen.body_height(
                    action_rows=1,
                    footer_rows=self.screen.footer_row_count(scroll_footer),
                ),
            )
            overflow = len(lines) > body_h
            footer = scroll_footer if overflow else base_footer
            body_h = max(
                1,
                self.screen.body_height(
                    action_rows=1,
                    footer_rows=self.screen.footer_row_count(footer),
                ),
            )
            max_offset = max(0, len(lines) - body_h)
            offset = max(0, min(offset, max_offset))

            primary = paint("1;96", "▸ 1. Install") if selected else "  1. Install"
            secondary = "  2. Cancel" if selected else paint("1;96", "▸ 2. Cancel")
            actions = f"{primary}    {secondary}"
            if overflow:
                up = "▲" if offset > 0 else " "
                dn = "▼" if offset < max_offset else " "
                end_row = min(len(lines), offset + body_h)
                scroll_tag = paint(
                    "2", f"{up} {dn}  {offset + 1}-{end_row}/{len(lines)}"
                )
                cap_w = self._frame_width(width, show_paths=show_paths)
                if visible_width(actions) + visible_width(scroll_tag) + 2 <= cap_w:
                    gap = cap_w - visible_width(actions) - visible_width(scroll_tag)
                    actions = actions + (" " * gap) + scroll_tag

            self.screen.display(
                title,
                lines,
                footer,
                offset=offset,
                actions=actions,
            )

            key = self.screen.key()
            if key in ENTER:
                return selected
            if key in BACK:
                raise Back
            if key in QUIT:
                raise Quit
            if key in (curses.KEY_LEFT, curses.KEY_RIGHT, 9, curses.KEY_BTAB):
                selected = not selected
            elif key in (ord("y"), ord("Y")):
                return True
            elif key in (ord("n"), ord("N")):
                return False
            elif key in (ord("v"), ord("V")):
                show_paths = not show_paths
                offset = 0
            elif key in (curses.KEY_UP, ord("k")):
                offset = max(0, offset - 1)
            elif key in (curses.KEY_DOWN, ord("j")):
                offset = min(max_offset, offset + 1)
            elif key == curses.KEY_PPAGE:
                offset = max(0, offset - body_h)
            elif key == curses.KEY_NPAGE:
                offset = min(max_offset, offset + body_h)
            elif key == curses.KEY_HOME:
                offset = 0
            elif key == curses.KEY_END:
                offset = max_offset


class SkillInstallPlan(_InstallPlanScreen):
    """Compact pre-flight manifest for Skill install with on-demand exact path toggle."""

    def _plan_title(self) -> str:
        return f"Execution plan / Skill install  {_scope_pill(self.scope)}"

    def __init__(
        self,
        session,
        *,
        scope: str,
        selected: dict[str, list[str]],
        agents: list[str],
        explicit: set[tuple[str, str]] | None = None,
        errors: dict | None = None,
    ):
        self.session = session
        self.screen = session.screen
        self.scope = scope
        self.selected = {repo: list(names) for repo, names in selected.items() if names}
        self.agents = list(agents)
        self.explicit = set(explicit or ())
        self.errors = [msg for _, msg in (errors or {}).values()]
        self.targets = self._build_targets()
        self.status_map = self._inspect_statuses()

    def _build_targets(self) -> list[tuple[str, str, str, Path]]:
        home = self.session.home
        root = self.session.project if self.scope == "project" else home
        claude_root = (
            Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
            if self.scope == "global"
            else root / ".claude"
        )
        shared_label = "Shared" if "universal" in self.agents else "Shared (base)"
        targets: list[tuple[str, str, str, Path]] = [
            ("universal", "SHR", shared_label, root / ".agents/skills"),
        ]
        if "claude-code" in self.agents:
            targets.append(
                ("claude-code", "CLD", AGENTS["claude"], claude_root / "skills")
            )
        return targets

    def _inspect_statuses(self) -> dict[tuple[str, str], str]:
        """Return (skill_name, target_key) -> 'new' | 'refresh' | 'broken'."""
        statuses: dict[tuple[str, str], str] = {}
        seen_names: set[str] = set()
        for names in self.selected.values():
            seen_names.update(names)
        for name in seen_names:
            for key, _, _, base_dir in self.targets:
                dest = base_dir / name
                if dest.is_symlink() and not dest.exists():
                    statuses[(name, key)] = "broken"
                elif dest.exists():
                    statuses[(name, key)] = "refresh"
                else:
                    statuses[(name, key)] = "new"
        return statuses

    def _counts(self) -> tuple[int, int, int, int, int, int, dict[str, tuple[int, int, int]]]:
        total_skills = sum(len(names) for names in self.selected.values())
        total_repos = len(self.selected)
        dep_count = (
            sum(
                1
                for repo, names in self.selected.items()
                for name in names
                if (repo, name) not in self.explicit
            )
            if self.explicit
            else 0
        )
        per_target: dict[str, list[int]] = {
            key: [0, 0, 0] for key, _, _, _ in self.targets
        }
        all_new = all_refresh = all_broken = 0
        for names in self.selected.values():
            for name in names:
                for key, _, _, _ in self.targets:
                    st = self.status_map.get((name, key), "new")
                    if st == "broken":
                        per_target[key][2] += 1
                        all_broken += 1
                    elif st == "refresh":
                        per_target[key][1] += 1
                        all_refresh += 1
                    else:
                        per_target[key][0] += 1
                        all_new += 1
        return (
            total_skills,
            total_repos,
            dep_count,
            all_new,
            all_refresh,
            all_broken,
            {k: (v[0], v[1], v[2]) for k, v in per_target.items()},
        )

    @staticmethod
    def _impact_str(
        new_n: int, refresh_n: int, broken_n: int, *, compact: bool = False
    ) -> str:
        parts: list[str] = []
        if new_n:
            parts.append(paint("1;32", f"+{new_n}" if compact else f"+{new_n} new"))
        if refresh_n:
            parts.append(
                paint("1;33", f"↻{refresh_n}" if compact else f"↻{refresh_n} refresh")
            )
        if broken_n:
            parts.append(
                paint("1;31", f"✕{broken_n}" if compact else f"✕{broken_n} broken")
            )
        return "  ".join(parts)

    @staticmethod
    def _status_glyph(status: str, col_w: int = 1) -> str:
        sym, color = {
            "new": ("+", "1;32"),
            "refresh": ("↻", "1;33"),
            "broken": ("✕", "1;31"),
        }[status]
        return paint(color, f"{sym:^{col_w}}")

    def _frame_width(self, width: int, *, show_paths: bool) -> int:
        if show_paths:
            return max(36, min(width, 88))
        max_w = max(36, min(width, 78))
        label_w = max(6, *(len(label) for _, _, label, _ in self.targets))
        target_natural = max(
            2 + len(code) + 2 + label_w + 2 + len(short_path(base_dir).rstrip("/") + "/") + 14
            for _, code, label, base_dir in self.targets
        )
        longest_skill = max(
            (len(name) for names in self.selected.values() for name in names),
            default=16,
        )
        longest_repo = max((len(r) for r in self.selected), default=16)
        cols_w = len(self.targets) * 5
        matrix_natural = max(longest_skill + 10, longest_repo + 8, 28) + 2 + cols_w
        natural = max(target_natural, matrix_natural, 62)
        return max(36, min(max_w, natural))

    def _render_header(
        self, cap_w: int, *, show_paths: bool
    ) -> tuple[
        list[str],
        tuple[int, int, int, int, int, int, dict[str, tuple[int, int, int]]],
    ]:
        counts = self._counts()
        (
            total_skills,
            total_repos,
            dep_count,
            all_new,
            all_refresh,
            all_broken,
            _,
        ) = counts
        count_txt = paint(
            "1",
            f"{total_skills} {'skill' if total_skills == 1 else 'skills'}, "
            f"{total_repos} {'repo' if total_repos == 1 else 'repos'}",
        )
        if dep_count:
            count_txt += paint(
                "36", f" (+{dep_count} {'dep' if dep_count == 1 else 'deps'})"
            )
        impact = self._impact_str(all_new, all_refresh, all_broken)
        summary_left = f"{count_txt}   {impact}" if impact else count_txt

        view_badge = paint("2", "View ") + paint(
            "1;96", "Paths" if show_paths else "Manifest"
        )
        if visible_width(summary_left) + visible_width(view_badge) + 2 <= cap_w:
            gap = cap_w - visible_width(summary_left) - visible_width(view_badge)
            lines = [summary_left + (" " * gap) + view_badge]
        elif visible_width(summary_left) <= cap_w:
            lines = [summary_left]
        else:
            if visible_width(count_txt) + visible_width(view_badge) + 2 <= cap_w:
                gap = cap_w - visible_width(count_txt) - visible_width(view_badge)
                first = count_txt + (" " * gap) + view_badge
            else:
                first = count_txt
            lines = [first]
            if impact:
                lines.append(impact)

        if self.scope == "project":
            proj = truncate_plain(short_path(self.session.project), max(12, cap_w - 9))
            lines.append(f"{paint('2', 'Project')}  {proj}")
        for err in self.errors:
            lines.append(paint("33", f"! {truncate_plain(err, max(12, cap_w - 2))}"))
        return lines, counts

    def _render_manifest(self, width: int) -> list[str]:
        cap_w = self._frame_width(width, show_paths=False)
        lines, counts = self._render_header(cap_w, show_paths=False)
        _, _, dep_count, all_new, all_refresh, all_broken, per_target = counts

        # Targets directory map (factored out once)
        lines.append("")
        lines.append(paint("1", "Targets"))
        label_w = max(6, *(len(label) for _, _, label, _ in self.targets))
        for key, code, label, base_dir in self.targets:
            dir_str = short_path(base_dir).rstrip("/") + "/"
            t_new, t_ref, t_brk = per_target[key]
            impact = self._impact_str(t_new, t_ref, t_brk, compact=True)
            prefix = f"  {paint('1;36', code)}  {pad_ansi(paint('1', label), label_w)}  "
            prefix_w = 2 + len(code) + 2 + label_w + 2
            if cap_w >= 54 and impact:
                imp_w = visible_width(impact)
                path_w = max(12, cap_w - prefix_w - imp_w - 2)
                path_txt = truncate_plain(dir_str, path_w)
                row_left = prefix + path_txt
                gap = max(2, cap_w - visible_width(row_left) - imp_w)
                lines.append(row_left + (" " * gap) + impact)
            else:
                path_w = max(12, cap_w - prefix_w)
                lines.append(prefix + truncate_plain(dir_str, path_w))

        # Grouped skill × target diff matrix
        lines.append("")
        col_w = 5
        cols_w = len(self.targets) * col_w
        name_col_w = max(14, cap_w - cols_w - 2)
        col_hdr = "".join(f"{code:^{col_w}}" for _, code, _, _ in self.targets)
        rule = paint("2", "─" * cap_w)
        lines.append(
            f"{pad_ansi(paint('1', 'Skills'), name_col_w)}  {paint('1;36', col_hdr)}"
        )
        lines.append(rule)

        for repo_idx, (repo, names) in enumerate(self.selected.items()):
            if repo_idx:
                lines.append("")
            repo_txt = truncate_plain(repo, max(10, cap_w - 8))
            lines.append(
                f"{paint('1;36', '▸')} {paint('1', repo_txt)}  {paint('2', str(len(names)))}"
            )
            for name in names:
                is_dep = bool(self.explicit) and (repo, name) not in self.explicit
                if is_dep:
                    name_max = max(8, name_col_w - 7)
                    left_raw = f"  {truncate_plain(name, name_max)}"
                    gap = max(2, name_col_w - visible_width(left_raw) - 3)
                    left_cell = left_raw + (" " * gap) + paint("36", "dep")
                else:
                    name_max = max(8, name_col_w - 2)
                    left_cell = pad_ansi(
                        f"  {truncate_plain(name, name_max)}", name_col_w
                    )
                cells = "".join(
                    self._status_glyph(
                        self.status_map.get((name, key), "new"), col_w
                    )
                    for key, _, _, _ in self.targets
                )
                lines.append(f"{left_cell}  {cells}")

        lines.append(rule)
        legend_parts: list[str] = []
        if all_new:
            legend_parts.append(f"{paint('1;32', '+')} new")
        if all_refresh:
            legend_parts.append(f"{paint('1;33', '↻')} refresh")
        if all_broken:
            legend_parts.append(f"{paint('1;31', '✕')} broken link")
        if dep_count:
            legend_parts.append(f"{paint('36', 'dep')} auto-dep")
        if legend_parts:
            legend = "   ".join(legend_parts)
            lines.append(
                legend
                if visible_width(legend) <= cap_w
                else "  ".join(legend_parts)
            )
        lines.append("")
        return lines

    def _render_paths(self, width: int) -> list[str]:
        cap_w = self._frame_width(width, show_paths=True)
        lines, _ = self._render_header(cap_w, show_paths=True)
        rule = paint("2", "─" * cap_w)
        lines.append(rule)
        for repo_idx, (repo, names) in enumerate(self.selected.items()):
            if repo_idx:
                lines.append("")
            repo_txt = truncate_plain(repo, max(10, cap_w - 8))
            lines.append(
                f"{paint('1;36', '▸')} {paint('1', repo_txt)}  {paint('2', str(len(names)))}"
            )
            for name in names:
                is_dep = bool(self.explicit) and (repo, name) not in self.explicit
                dep_txt = f"  {paint('36', 'dep')}" if is_dep else ""
                lines.append(
                    f"  {paint('1', truncate_plain(name, max(10, cap_w - 8)))}{dep_txt}"
                )
                for key, code, _, base_dir in self.targets:
                    st = self.status_map.get((name, key), "new")
                    glyph = self._status_glyph(st, 1)
                    full = truncate_plain(
                        short_path(base_dir / name), max(10, cap_w - 11)
                    )
                    lines.append(f"    {glyph} {paint('36', code)}  {full}")
        lines.append(rule)
        lines.append("")
        return lines


class RuleInstallPlan(_InstallPlanScreen):
    """Compact pre-flight manifest for Rule install with on-demand exact path toggle."""

    def __init__(
        self,
        session,
        *,
        scope: str,
        selected: list[tuple[str, str]],
        agents: list[str],
        waza_ref: str = "",
    ):
        self.session = session
        self.screen = session.screen
        self.scope = scope
        self.selected = list(selected)
        self.agents = list(agents)
        self.waza_ref = waza_ref
        self.grouped = self._group_selected()
        self.targets = self._build_targets()
        self.warnings = self._collect_warnings()
        self.dest_map, self.status_map = self._inspect_statuses()

    def _plan_title(self) -> str:
        return f"Execution plan / Rule install  {_scope_pill(self.scope)}"

    def _group_selected(self) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for group, name in self.selected:
            grouped.setdefault(group, []).append(name)
        return grouped

    def _build_targets(self) -> list[tuple[str, str, str, str]]:
        """Return (key, short_code, label, display_destination)."""
        home = self.session.home
        if self.scope == "project":
            dest = short_path(self.session.project / "docs/rules").rstrip("/") + "/"
            return [("project", LOCATION_SHORT["project"], "Project", dest)]

        all_names = [name for _, name in self.selected]
        only_agent_behavior = bool(all_names) and all(
            n == "agent-behavior" for n in all_names
        )
        claude_dest = (
            short_path(home / ".claude/CLAUDE.md")
            if only_agent_behavior
            else short_path(home / ".claude/rules").rstrip("/") + "/"
        )
        defs = {
            "codex": (
                "codex",
                LOCATION_SHORT["codex"],
                AGENTS["codex"],
                short_path(home / ".codex/AGENTS.md"),
            ),
            "claude": (
                "claude",
                LOCATION_SHORT["claude"],
                AGENTS["claude"],
                claude_dest,
            ),
            "pi": (
                "pi",
                LOCATION_SHORT["pi"],
                AGENTS["pi"],
                short_path(installation.pi_rule_path(home)),
            ),
            "agy": (
                "agy",
                LOCATION_SHORT["agy"],
                AGENTS["agy"],
                short_path(home / ANTIGRAVITY_RULES).rstrip("/") + "/",
            ),
        }
        return [defs[agent] for agent in self.agents if agent in defs]

    def _collect_warnings(self) -> list[str]:
        if self.scope != "global":
            return []
        warnings: list[str] = []
        home = self.session.home
        checks = {
            "codex": home / ".codex/AGENTS.md",
            "pi": installation.pi_rule_path(home),
        }
        for key in self.agents:
            target_path = checks.get(key)
            if target_path and (target_path.parent / "AGENTS.override.md").is_file():
                warnings.append(
                    f"AGENTS.override.md takes precedence over {short_path(target_path)}"
                )
        return warnings

    def _inspect_statuses(
        self,
    ) -> tuple[dict[tuple[str, str], Path], dict[tuple[str, str], str]]:
        """Return ((name, target_key) -> Path, (name, target_key) -> 'new' | 'append' | 'skip')."""
        dest_map: dict[tuple[str, str], Path] = {}
        status_map: dict[tuple[str, str], str] = {}
        created_in_batch: set[Path] = set()
        for _, name in self.selected:
            paths = installation.destinations(
                self.session.home,
                self.session.project,
                self.scope,
                self.agents,
                name,
            )
            for key, dest in paths.items():
                dest_map[(name, key)] = dest
                if key in ("project", "agy"):
                    exists = entry_stat(dest) is not None or dest in created_in_batch
                    if exists:
                        status_map[(name, key)] = "skip"
                    else:
                        status_map[(name, key)] = "new"
                        created_in_batch.add(dest)
                else:
                    exists = dest.is_file() or dest in created_in_batch
                    if exists:
                        status_map[(name, key)] = "append"
                    else:
                        status_map[(name, key)] = "new"
                        created_in_batch.add(dest)
        return dest_map, status_map

    def _counts(
        self,
    ) -> tuple[int, int, int, int, int, dict[str, tuple[int, int, int]]]:
        total_rules = len(self.selected)
        total_sources = len(self.grouped)
        per_target: dict[str, list[int]] = {
            key: [0, 0, 0] for key, _, _, _ in self.targets
        }
        all_new = all_append = all_skip = 0
        for _, name in self.selected:
            for key, _, _, _ in self.targets:
                st = self.status_map.get((name, key), "new")
                if st == "append":
                    per_target[key][1] += 1
                    all_append += 1
                elif st == "skip":
                    per_target[key][2] += 1
                    all_skip += 1
                else:
                    per_target[key][0] += 1
                    all_new += 1
        return (
            total_rules,
            total_sources,
            all_new,
            all_append,
            all_skip,
            {k: (v[0], v[1], v[2]) for k, v in per_target.items()},
        )

    @staticmethod
    def _impact_str(
        new_n: int, append_n: int, skip_n: int, *, compact: bool = False
    ) -> str:
        parts: list[str] = []
        if new_n:
            parts.append(paint("1;32", f"+{new_n}" if compact else f"+{new_n} new"))
        if append_n:
            parts.append(
                paint("1;36", f"»{append_n}" if compact else f"»{append_n} append")
            )
        if skip_n:
            parts.append(
                paint("1;33", f"⊘{skip_n}" if compact else f"⊘{skip_n} skip")
            )
        return "  ".join(parts)

    @staticmethod
    def _status_glyph(status: str, col_w: int = 1) -> str:
        sym, color = {
            "new": ("+", "1;32"),
            "append": ("»", "1;36"),
            "skip": ("⊘", "1;33"),
        }[status]
        return paint(color, f"{sym:^{col_w}}")

    def _source_origin(self, group: str, *, short_ref: bool = True) -> str:
        if group == "Waza":
            ref = self.waza_ref[:7] if (short_ref and self.waza_ref) else self.waza_ref
            return (
                f"{self.session.manifest.waza_repository} @ {ref}"
                if ref
                else self.session.manifest.waza_repository
            )
        if self.session.mode == "archive":
            return f"{self.session.manifest.gwyntoria_repository} @ main"
        return short_path(self.session.root / "rules").rstrip("/") + "/"

    def _source_file_label(self, group: str, name: str) -> str:
        if group == "Waza":
            return f"rules/{name.removeprefix('waza-')}.md"
        return f"{name}.md"

    def _frame_width(self, width: int, *, show_paths: bool) -> int:
        if show_paths:
            return max(36, min(width, 88))
        max_w = max(36, min(width, 78))
        label_w = max(6, *(len(label) for _, _, label, _ in self.targets))
        target_natural = max(
            2 + 3 + 2 + label_w + 2 + len(dest) + 12
            for _, _, label, dest in self.targets
        )
        longest_rule = max((len(name) for _, name in self.selected), default=16)
        longest_group = max(
            (
                len(g) + len(self._source_origin(g, short_ref=True)) + 10
                for g in self.grouped
            ),
            default=24,
        )
        cols_w = len(self.targets) * 5
        matrix_natural = max(longest_rule + 12, longest_group, 28) + 2 + cols_w
        natural = max(target_natural, matrix_natural, 62)
        return max(36, min(max_w, natural))

    def _render_header(
        self, cap_w: int, *, show_paths: bool
    ) -> tuple[
        list[str],
        tuple[int, int, int, int, int, dict[str, tuple[int, int, int]]],
    ]:
        counts = self._counts()
        total_rules, total_sources, all_new, all_append, all_skip, _ = counts
        count_txt = paint(
            "1",
            f"{total_rules} {'rule' if total_rules == 1 else 'rules'}, "
            f"{total_sources} {'source' if total_sources == 1 else 'sources'}",
        )
        impact = self._impact_str(all_new, all_append, all_skip)
        summary_left = f"{count_txt}   {impact}" if impact else count_txt

        view_badge = paint("2", "View ") + paint(
            "1;96", "Paths" if show_paths else "Manifest"
        )
        if visible_width(summary_left) + visible_width(view_badge) + 2 <= cap_w:
            gap = cap_w - visible_width(summary_left) - visible_width(view_badge)
            lines = [summary_left + (" " * gap) + view_badge]
        elif visible_width(summary_left) <= cap_w:
            lines = [summary_left]
        else:
            if visible_width(count_txt) + visible_width(view_badge) + 2 <= cap_w:
                gap = cap_w - visible_width(count_txt) - visible_width(view_badge)
                first = count_txt + (" " * gap) + view_badge
            else:
                first = count_txt
            lines = [first]
            if impact:
                lines.append(impact)

        if self.scope == "project":
            proj = truncate_plain(short_path(self.session.project), max(12, cap_w - 9))
            lines.append(f"{paint('2', 'Project')}  {proj}")
        for warn in self.warnings:
            lines.append(paint("33", f"! {truncate_plain(warn, max(12, cap_w - 2))}"))
        return lines, counts

    def _render_manifest(self, width: int) -> list[str]:
        cap_w = self._frame_width(width, show_paths=False)
        lines, counts = self._render_header(cap_w, show_paths=False)
        _, _, all_new, all_append, all_skip, per_target = counts

        # Targets destination map (factored out once)
        lines.append("")
        lines.append(paint("1", "Targets"))
        label_w = max(6, *(len(label) for _, _, label, _ in self.targets))
        for key, code, label, dest_str in self.targets:
            t_new, t_app, t_skp = per_target[key]
            impact = self._impact_str(t_new, t_app, t_skp, compact=True)
            code_pad = f"{code:<3}"
            prefix = f"  {paint('1;36', code_pad)}  {pad_ansi(paint('1', label), label_w)}  "
            prefix_w = 2 + 3 + 2 + label_w + 2
            if cap_w >= 54 and impact:
                imp_w = visible_width(impact)
                path_w = max(12, cap_w - prefix_w - imp_w - 2)
                path_txt = truncate_plain(dest_str, path_w)
                row_left = prefix + path_txt
                gap = max(2, cap_w - visible_width(row_left) - imp_w)
                lines.append(row_left + (" " * gap) + impact)
            else:
                path_w = max(12, cap_w - prefix_w)
                lines.append(prefix + truncate_plain(dest_str, path_w))

        # Grouped rule × target diff matrix
        lines.append("")
        col_w = 5
        cols_w = len(self.targets) * col_w
        name_col_w = max(14, cap_w - cols_w - 2)
        col_hdr = "".join(f"{code:^{col_w}}" for _, code, _, _ in self.targets)
        rule = paint("2", "─" * cap_w)
        lines.append(
            f"{pad_ansi(paint('1', 'Rules'), name_col_w)}  {paint('1;36', col_hdr)}"
        )
        lines.append(rule)

        has_claude_mixed = (
            self.scope == "global"
            and "claude" in self.agents
            and any(name == "agent-behavior" for _, name in self.selected)
            and any(name != "agent-behavior" for _, name in self.selected)
        )

        for group_idx, (group, names) in enumerate(self.grouped.items()):
            if group_idx:
                lines.append("")
            origin = self._source_origin(group, short_ref=True)
            prefix_g = f"{paint('1;36', '▸')} {paint('1', group)}  {paint('2', str(len(names)))}"
            rem = cap_w - visible_width(prefix_g) - 2
            if rem >= 10:
                lines.append(f"{prefix_g}  {paint('2', truncate_plain(origin, rem))}")
            else:
                lines.append(prefix_g)

            for name in names:
                note = "CLAUDE.md" if (has_claude_mixed and name == "agent-behavior") else ""
                if note and name_col_w >= len(name) + len(note) + 6:
                    left_raw = f"  {name}"
                    gap = max(2, name_col_w - visible_width(left_raw) - len(note))
                    left_cell = left_raw + (" " * gap) + paint("2", note)
                else:
                    name_max = max(8, name_col_w - 2)
                    left_cell = pad_ansi(
                        f"  {truncate_plain(name, name_max)}", name_col_w
                    )
                cells = "".join(
                    self._status_glyph(
                        self.status_map.get((name, key), "new"), col_w
                    )
                    for key, _, _, _ in self.targets
                )
                lines.append(f"{left_cell}  {cells}")

        lines.append(rule)
        legend_parts: list[str] = []
        if all_new:
            legend_parts.append(f"{paint('1;32', '+')} new")
        if all_append:
            legend_parts.append(f"{paint('1;36', '»')} append")
        if all_skip:
            legend_parts.append(f"{paint('1;33', '⊘')} skip existing")
        if legend_parts:
            legend = "   ".join(legend_parts)
            lines.append(
                legend
                if visible_width(legend) <= cap_w
                else "  ".join(legend_parts)
            )
        lines.append("")
        return lines

    def _render_paths(self, width: int) -> list[str]:
        cap_w = self._frame_width(width, show_paths=True)
        lines, _ = self._render_header(cap_w, show_paths=True)
        rule = paint("2", "─" * cap_w)
        lines.append(rule)
        for group_idx, (group, names) in enumerate(self.grouped.items()):
            if group_idx:
                lines.append("")
            origin = self._source_origin(group, short_ref=False)
            prefix_g = f"{paint('1;36', '▸')} {paint('1', group)}  {paint('2', str(len(names)))}"
            rem = cap_w - visible_width(prefix_g) - 2
            if rem >= 12:
                lines.append(f"{prefix_g}  {paint('2', truncate_plain(origin, rem))}")
            else:
                lines.append(prefix_g)
                lines.append(f"  {paint('2', truncate_plain(origin, max(10, cap_w - 2)))}")

            for name in names:
                src_file = self._source_file_label(group, name)
                name_part = f"  {paint('1', truncate_plain(name, max(10, cap_w - 4)))}"
                src_note = paint("2", f"({src_file})")
                if visible_width(name_part) + visible_width(src_note) + 2 <= cap_w:
                    lines.append(f"{name_part}  {src_note}")
                else:
                    lines.append(name_part)
                for key, code, _, _ in self.targets:
                    dest = self.dest_map.get((name, key))
                    if dest is None:
                        continue
                    st = self.status_map.get((name, key), "new")
                    glyph = self._status_glyph(st, 1)
                    code_pad = f"{code:<3}"
                    full = truncate_plain(short_path(dest), max(10, cap_w - 11))
                    lines.append(f"    {glyph} {paint('36', code_pad)}  {full}")
        lines.append(rule)
        lines.append("")
        return lines


# ──────────────────────────────────────────────────────────────────────────────
# Remove — Variant A: Unified Workbench (3-pane with live Blast Radius)
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RemovalRow:
    row_id: str
    entry_ids: tuple[int, ...]
    name: str
    group: str
    agents: tuple[str, ...]
    paths: tuple[str, ...]
    types: tuple[str, ...]
    abs_paths: tuple[Path, ...] = ()


class ContentRemovalWorkbench:
    """Three-pane Unified Workbench for scoped Skill and Rule removal."""

    def __init__(
        self,
        session,
        kind: str,
        *,
        initial_scope: str = "global",
        preselected_paths: set[Path] | None = None,
    ):
        self.session = session
        self.screen = session.screen
        self.kind = kind  # "Skill" | "Rule"
        self.scope = initial_scope
        self.preselected_paths: set[Path] = {
            Path(os.path.abspath(p)) for p in (preselected_paths or ())
        }

        self.pane = 1  # 0=locations, 1=installed items, 2=blast radius
        self.loc_cursor = 0
        self.item_cursor = 0
        self.cascade_links = True
        self.search = SearchState()
        self.event = paint("2", "Ready.")

        self.active_locations: set[str] = set()
        self.inventory: Removal | None = None
        self.manifest_data: dict | None = None
        self.rows: list[RemovalRow] = []
        self.selected_row_ids: set[str] = set()
        self.warnings: list[str] = []
        self.scan_error: str = ""

        self._reset_locations()
        self._rescan(apply_preselected=True)

    def _location_defs(self) -> list[tuple[str, str]]:
        if self.kind == "Rule" and self.scope == "project":
            return [("project", "Project Rules")]
        if self.kind == "Skill":
            defs = [("codex", REMOVAL_LOCATION_LABELS_SKILL["codex"])]
            if self.scope == "global":
                defs.append(("agy", REMOVAL_LOCATION_LABELS_SKILL["agy"]))
            defs.append(("claude", REMOVAL_LOCATION_LABELS_SKILL["claude"]))
            return defs
        defs = [
            ("codex", REMOVAL_LOCATION_LABELS_RULE["codex"]),
            ("pi", REMOVAL_LOCATION_LABELS_RULE["pi"]),
            ("agy", REMOVAL_LOCATION_LABELS_RULE["agy"]),
            ("claude", REMOVAL_LOCATION_LABELS_RULE["claude"]),
        ]
        return defs

    def _reset_locations(self):
        self.active_locations = {k for k, _ in self._location_defs()}
        self.loc_cursor = 0

    def _rescan(self, *, apply_preselected: bool = False):
        self.selected_row_ids.clear()
        self.rows = []
        self.warnings = []
        self.scan_error = ""
        self.manifest_data = None

        if not self.active_locations:
            self.inventory = None
            return

        self.inventory = Removal(
            str(self.session.home),
            str(self.session.project),
            self.scope,
            str(self.session.work / "removal.json"),
            str(installation.pi_rule_path(self.session.home)),
        )
        warnings = StringIO()
        try:
            with redirect_stderr(warnings):
                self.inventory.run(
                    "scan",
                    [
                        _flag("codex" in self.active_locations),
                        _flag("claude" in self.active_locations),
                        _flag(self.kind == "Rule"),
                        _flag(self.kind == "Skill"),
                        _flag("pi" in self.active_locations),
                        _flag("agy" in self.active_locations),
                    ],
                )
            self.manifest_data = self.inventory.load_manifest()
        except (OSError, ValueError) as error:
            self.scan_error = str(error)
            self.warnings = warnings.getvalue().splitlines()
            self.event = paint("1;31", f"Scan error: {truncate_plain(self.scan_error, 60)}")
            if apply_preselected:
                self.preselected_paths.clear()
            return

        self.warnings = warnings.getvalue().splitlines()
        entries = self.manifest_data.get("entries", [])
        built: list[RemovalRow] = []
        if self.kind == "Rule":
            for entry in entries:
                if entry["kind"] != "rules":
                    continue
                full_path = self.inventory.full(entry["relative"])
                built.append(
                    RemovalRow(
                        row_id=str(entry["id"]),
                        entry_ids=(entry["id"],),
                        name=str(entry["name"]),
                        group=REMOVAL_AGENTS.get(entry["agent"], entry["agent"]),
                        agents=(entry["agent"],),
                        paths=(short_path(full_path),),
                        types=(entry["type"],),
                        abs_paths=(full_path,),
                    )
                )
        else:
            skills = [e for e in entries if e["kind"] == "skills"]
            if self.scope == "global":
                for name, group, members in skill_groups(skills):
                    ids = tuple(e["id"] for e in members)
                    full_paths = tuple(
                        self.inventory.full(e["relative"]) for e in members
                    )
                    built.append(
                        RemovalRow(
                            row_id=",".join(str(i) for i in ids),
                            entry_ids=ids,
                            name=str(name),
                            group=str(group),
                            agents=tuple(e["agent"] for e in members),
                            paths=tuple(short_path(p) for p in full_paths),
                            types=tuple(e["type"] for e in members),
                            abs_paths=full_paths,
                        )
                    )
            else:
                for entry in skills:
                    full_path = self.inventory.full(entry["relative"])
                    built.append(
                        RemovalRow(
                            row_id=str(entry["id"]),
                            entry_ids=(entry["id"],),
                            name=str(entry["name"]),
                            group=str(entry["group"]),
                            agents=(entry["agent"],),
                            paths=(short_path(full_path),),
                            types=(entry["type"],),
                            abs_paths=(full_path,),
                        )
                    )
        self.rows = built
        if apply_preselected and self.preselected_paths:
            requested = set(self.preselected_paths)
            matched_paths: set[Path] = set()
            first_match: int | None = None
            for idx, row in enumerate(self.rows):
                overlap = requested & set(row.abs_paths)
                if overlap:
                    self.selected_row_ids.add(row.row_id)
                    matched_paths.update(overlap)
                    if first_match is None:
                        first_match = idx
            if first_match is not None:
                self.item_cursor = first_match
            unmatched = len(requested - matched_paths)
            if not self.selected_row_ids:
                self.event = paint(
                    "1;33",
                    "Selected item(s) could not be matched in removable targets.",
                )
            elif unmatched:
                self.event = paint(
                    "1;33",
                    f"Preselected {len(self.selected_row_ids)} item(s); {unmatched} path(s) outside removal scan.",
                )
            else:
                self.event = paint(
                    "36",
                    f"Preselected {len(self.selected_row_ids)} item(s) for removal.",
                )
            self.preselected_paths.clear()
        visible = self._visible_rows()
        self.item_cursor = max(0, min(self.item_cursor, max(0, len(visible) - 1)))

    def _visible_rows(self) -> list[RemovalRow]:
        if not self.search.has_query:
            return self.rows
        return [
            row
            for row in self.rows
            if self.search.matches(
                row.name,
                row.group,
                *row.agents,
                *(self._agent_short(a) for a in row.agents),
                *row.paths,
            )
        ]

    def _restore_cursor(self, focused_row_id: str | None):
        visible = self._visible_rows()
        if focused_row_id is not None:
            for idx, row in enumerate(visible):
                if row.row_id == focused_row_id:
                    self.item_cursor = idx
                    return
        self.item_cursor = 0

    def _selected_entries(self) -> list[dict]:
        if not self.manifest_data:
            return []
        wanted: set[int] = set()
        for row in self.rows:
            if row.row_id in self.selected_row_ids:
                wanted.update(row.entry_ids)
        return [
            entry
            for entry in self.manifest_data.get("entries", [])
            if entry["id"] in wanted
        ]

    def _linked_preview(self, selected_entries: list[dict]) -> list[tuple[str, str]]:
        """Return [(agent, short_path)] for removable external symlinks."""
        if (
            self.inventory is None
            or self.kind != "Skill"
            or self.scope != "global"
            or not selected_entries
        ):
            return []
        found: list[tuple[str, str]] = []
        try:
            for agent, path, _, shared in self.inventory.related_links(
                selected_entries
            ):
                folder = self.inventory.full(SKILL_DIRECTORIES[agent])
                if (
                    shared
                    or path == folder
                    or path.is_relative_to(folder / ".system")
                ):
                    continue
                found.append((agent, short_path(path)))
        except (OSError, ValueError):
            return []
        return found

    def _agent_short(self, agent: str) -> str:
        if self.kind == "Skill" and agent == "codex":
            return LOCATION_SHORT["shared"]
        return LOCATION_SHORT.get(agent, agent[:3].upper())

    def _render_body(self, width: int, height: int) -> list[str]:
        loc_defs = self._location_defs()
        visible_rows = self._visible_rows()
        self.loc_cursor = max(0, min(self.loc_cursor, max(0, len(loc_defs) - 1)))
        self.item_cursor = max(
            0, min(self.item_cursor, max(0, len(visible_rows) - 1))
        )

        search_bar = (
            render_search_bar(
                self.search, len(visible_rows), len(self.rows), width
            )
            if self.search.visible
            else None
        )
        pane_height = max(5, height - (1 if search_bar is not None else 0))

        entries = (self.manifest_data or {}).get("entries", [])
        selected_entries = self._selected_entries()
        linked = self._linked_preview(selected_entries)

        three_col = width >= 96
        if three_col:
            w1 = max(20, min(26, int(width * 0.22)))
            w3 = max(30, min(42, int(width * 0.36)))
            w2 = max(24, width - w1 - w3 - 6)
        else:
            w1 = max(20, int(width * 0.33))
            w2 = max(24, width - w1 - 3)
            w3 = w2

        # Pane 0: Locations
        p1 = [
            _pane_heading("LOCATIONS", self.pane == 0, "1;33"),
            paint("2", "─" * max(8, w1 - 1)),
        ]
        fixed_project_rule = self.kind == "Rule" and self.scope == "project"
        for idx, (key, label) in enumerate(loc_defs):
            is_cur = idx == self.loc_cursor
            mark = paint("1;33", "▸") if (is_cur and self.pane == 0) else " "
            box = (
                paint("1;33", "[●]" if fixed_project_rule else "[x]")
                if key in self.active_locations
                else paint("2", "[ ]")
            )
            cnt = sum(1 for e in entries if e["agent"] == key)
            cnt_s = paint("1;33" if cnt else "2", f"({cnt})")
            lbl_w = max(8, w1 - 7 - visible_width(cnt_s))
            p1.append(f"{mark} {box} {pad_ansi(paint('1', truncate_plain(label, lbl_w)), lbl_w)} {cnt_s}")
        p1.append("")
        p1.append(paint("2", truncate_plain("Space toggles scan", w1 - 1)))
        if self.warnings:
            p1.append(paint("33", truncate_plain(f"! {len(self.warnings)} warning(s)", w1 - 1)))

        # Pane 1: Removable items
        installed_title = (
            f"INSTALLED ({len(visible_rows)}/{len(self.rows)})"
            if self.search.has_query
            else f"INSTALLED ({len(self.rows)})"
        )
        p2 = [
            _pane_heading(installed_title, self.pane == 1, "1;33"),
            paint("2", "─" * max(8, w2 - 1)),
        ]
        if self.scan_error:
            p2.append(paint("1;31", "Scan blocked:"))
            p2.append(paint("33", truncate_plain(self.scan_error, w2 - 1)))
        elif not self.rows:
            p2.append(paint("2", f"No removable {self.kind.lower()}s in selected locations."))
        elif not visible_rows:
            msg = f"No {self.kind.lower()}s match '/{self.search.query.strip()}'."
            hint = (
                "Edit query, Ctrl+U to clear, or Esc to cancel."
                if self.search.active
                else "Esc to clear search or / to edit."
            )
            p2.append(paint("2", truncate_plain(msg, w2 - 1)))
            p2.append(paint("2", truncate_plain(hint, w2 - 1)))
        else:
            list_h = max(3, pane_height - 5)
            start, end = _window_slice(len(visible_rows), self.item_cursor, list_h)
            for idx in range(start, end):
                row = visible_rows[idx]
                is_cur = idx == self.item_cursor
                marked = row.row_id in self.selected_row_ids
                mark = paint("1;33", "▸") if (is_cur and self.pane == 1) else ("›" if is_cur else " ")
                box = paint("1;31", "[✕]") if marked else paint("2", "[ ]")
                loc_tags = " ".join(self._agent_short(a) for a in row.agents)
                n_col = "1;31" if marked else ("1;96" if (is_cur and self.pane == 1) else "1")
                name_w = max(8, w2 - 8 - len(loc_tags))
                p2.append(
                    f"{mark} {box} {pad_ansi(paint(n_col, truncate_plain(row.name, name_w)), name_w)} "
                    f"{paint('2', loc_tags)}"
                )
            cur_row = visible_rows[self.item_cursor]
            p2.append(paint("2", "─" * max(8, w2 - 1)))
            p2.append(
                paint("2", truncate_plain(f"Group: {cur_row.group} · {cur_row.paths[0]}", w2 - 1))
            )

        # Pane 2: Blast Radius
        p3 = [
            _pane_heading("BLAST RADIUS", self.pane == 2, "1;31"),
            paint("2", "─" * max(8, w3 - 1)),
        ]
        included_links = linked if self.cascade_links else []
        blast_lines = [
            f"Direct:   {paint('1;31' if selected_entries else '2', f'{len(selected_entries)} path(s)')}",
        ]
        if self.kind == "Skill" and self.scope == "global":
            blast_lines.append(
                f"Linked:   {paint('1;33' if linked else '2', f'{len(linked)} symlink(s)')}"
            )
            blast_lines.append(
                paint("1;33", "[x] Include linked symlinks [l]")
                if self.cascade_links
                else paint("2", "[ ] Keep linked symlinks [l]")
            )
        if selected_entries and self.inventory is not None:
            max_preview = max(1, min(4, pane_height - 12))
            blast_lines.append(paint("2", "─" * max(8, w3 - 6)))
            shown = 0
            for entry in selected_entries[:max_preview]:
                path_s = short_path(self.inventory.full(entry["relative"]))
                blast_lines.append(
                    f"{paint('1;31', '✕')} {truncate_plain(path_s, max(10, w3 - 8))}"
                )
                shown += 1
            for _, link_path in included_links[: max(0, max_preview - shown)]:
                blast_lines.append(
                    f"{paint('1;33', '⊘')} {truncate_plain(link_path, max(10, w3 - 8))}"
                )
                shown += 1
            total_aff = len(selected_entries) + len(included_links)
            if total_aff > shown:
                blast_lines.append(paint("2", f"  … +{total_aff - shown} more paths"))
        else:
            blast_lines.append(paint("2", "Press Space on items to mark."))

        p3.extend(
            draw_box(
                "DESTRUCTIVE PREVIEW",
                blast_lines,
                max(20, w3 - 1),
                border_color="31" if selected_entries else "2",
                title_color="1;31" if selected_entries else "2",
            )
        )
        if visible_rows and len(p3) + 3 < pane_height:
            cur = visible_rows[self.item_cursor]
            p3.append("")
            p3.append(paint("1", truncate_plain(f"Focused: {cur.name}", w3 - 1)))
            for agent, path_s, etype in zip(cur.agents, cur.paths, cur.types):
                if len(p3) >= pane_height:
                    break
                glyph = paint("36", "↪") if etype == "link" else paint("32", "●")
                p3.append(
                    f"  {glyph} {self._agent_short(agent)}: {paint('2', truncate_plain(path_s, max(8, w3 - 11)))}"
                )

        if three_col:
            left_mid = merge_split(p1, p2, w1)
            body = merge_split(left_mid, p3, w1 + 3 + w2)
        else:
            body = merge_split(p1, p2, w1)
            body.append(paint("2", "─" * width))
            body.extend(p3[: max(3, pane_height - len(body) - 1)])
        return [search_bar, *body] if search_bar is not None else body

    def _execute_remove(self) -> bool:
        if self.inventory is None or not self.selected_row_ids:
            self.event = paint("1;33", "Mark at least 1 item to remove.")
            return False

        ordered_ids = [
            row.row_id
            for row in self.rows
            if row.row_id in self.selected_row_ids
        ]
        try:
            self.inventory.run("select", ordered_ids)
            links = _capture(self.inventory.run, "linked-skills", [])
            if links and self.cascade_links:
                self.inventory.run("include-links", [])
            preview = _capture(self.inventory.run, "preview", [])
        except (OSError, ValueError) as error:
            self.event = paint("1;31", f"Removal check failed: {error}")
            self._rescan()
            return False

        title = f"Remove / {self.scope.title()}"
        try:
            confirmed = self.screen.confirm(
                title,
                [
                    paint("1;33", f"Targets: {preview[0]}"),
                    *preview[1:],
                    *self.warnings,
                ],
                action="Remove",
                default=True,
                destructive=True,
            )
        except Back:
            self.event = paint("2", "Returned to Remove workbench.")
            return False

        if not confirmed:
            self.event = paint("2", "Removal cancelled.")
            return False

        def apply(execution):
            if self.inventory.run("remove", []):
                execution.failed += 1
            else:
                execution.completed += 1

        self.session.perform(f"{title} / Results", apply)
        return True

    def _handle_key(self, key: int | str) -> bool:
        visible_rows = self._visible_rows()
        if self.search.active:
            focused_id = (
                visible_rows[
                    max(0, min(self.item_cursor, len(visible_rows) - 1))
                ].row_id
                if visible_rows
                else None
            )
            action = self.search.handle_input(key)
            if action == "nav" and visible_rows:
                self.item_cursor = max(
                    0, min(self.item_cursor, len(visible_rows) - 1)
                )
                if key == curses.KEY_UP:
                    self.item_cursor = (self.item_cursor - 1) % len(visible_rows)
                elif key == curses.KEY_DOWN:
                    self.item_cursor = (self.item_cursor + 1) % len(visible_rows)
                elif key == curses.KEY_PPAGE:
                    self.item_cursor = max(0, self.item_cursor - 8)
                elif key == curses.KEY_NPAGE:
                    self.item_cursor = min(
                        len(visible_rows) - 1, self.item_cursor + 8
                    )
                elif key == curses.KEY_HOME:
                    self.item_cursor = 0
                elif key == curses.KEY_END:
                    self.item_cursor = len(visible_rows) - 1
            elif action in ("edit", "cancel"):
                self._restore_cursor(focused_id)
                if action == "cancel":
                    self.event = paint("2", "Cleared search filter.")
            return False

        if key == ord("/"):
            self.pane = 1
            self.search.open()
            return False
        if key == 27 and self.search.has_query:
            focused_id = (
                visible_rows[
                    max(0, min(self.item_cursor, len(visible_rows) - 1))
                ].row_id
                if visible_rows
                else None
            )
            self.search.clear()
            self._restore_cursor(focused_id)
            self.event = paint("2", "Cleared search filter.")
            return False

        if key in (curses.KEY_RIGHT, 9):
            self.pane = (self.pane + 1) % 3
            return False
        if key in (curses.KEY_LEFT, curses.KEY_BTAB):
            self.pane = (self.pane - 1) % 3
            return False
        if key in (ord("g"), ord("G")):
            self.scope = "project" if self.scope == "global" else "global"
            self.search.clear()
            self._reset_locations()
            self._rescan()
            self.event = paint("36", f"Switched scope to {self.scope.title()}.")
            return False
        if key in (ord("r"), ord("R")):
            self._rescan()
            self.event = paint("36", "Rescanned removable targets.")
            return False
        if key in (ord("l"), ord("L")):
            self.cascade_links = not self.cascade_links
            self.event = paint(
                "33",
                f"Linked symlink cascade: {'ON (include)' if self.cascade_links else 'OFF (keep)'}.",
            )
            return False

        loc_defs = self._location_defs()
        if key in (curses.KEY_UP, ord("k")):
            if self.pane == 0 and loc_defs:
                self.loc_cursor = (self.loc_cursor - 1) % len(loc_defs)
            elif visible_rows:
                self.item_cursor = (self.item_cursor - 1) % len(visible_rows)
            return False
        if key in (curses.KEY_DOWN, ord("j")):
            if self.pane == 0 and loc_defs:
                self.loc_cursor = (self.loc_cursor + 1) % len(loc_defs)
            elif visible_rows:
                self.item_cursor = (self.item_cursor + 1) % len(visible_rows)
            return False
        if self.pane != 0 and visible_rows:
            if key == curses.KEY_PPAGE:
                self.item_cursor = max(0, self.item_cursor - 8)
                return False
            if key == curses.KEY_NPAGE:
                self.item_cursor = min(
                    len(visible_rows) - 1, self.item_cursor + 8
                )
                return False
            if key == curses.KEY_HOME:
                self.item_cursor = 0
                return False
            if key == curses.KEY_END:
                self.item_cursor = len(visible_rows) - 1
                return False
        if key == ord(" "):
            if self.pane == 0 and loc_defs:
                if not (self.kind == "Rule" and self.scope == "project"):
                    lk = loc_defs[self.loc_cursor][0]
                    if lk in self.active_locations:
                        self.active_locations.remove(lk)
                    else:
                        self.active_locations.add(lk)
                    self._rescan()
                    self.event = paint("36", "Updated scanned locations.")
            elif visible_rows:
                self.item_cursor = max(
                    0, min(self.item_cursor, len(visible_rows) - 1)
                )
                rid = visible_rows[self.item_cursor].row_id
                if rid in self.selected_row_ids:
                    self.selected_row_ids.remove(rid)
                else:
                    self.selected_row_ids.add(rid)
            return False
        if key in (ord("a"), ord("A")) and visible_rows:
            if self.search.has_query:
                visible_ids = {row.row_id for row in visible_rows}
                self.selected_row_ids.update(visible_ids)
                self.event = paint(
                    "33",
                    f"Marked {len(visible_ids)} matching item(s) ({len(self.selected_row_ids)} total).",
                )
            else:
                self.selected_row_ids = {row.row_id for row in self.rows}
                self.event = paint("33", f"Marked all {len(self.rows)} item(s).")
            return False
        if key in (ord("n"), ord("N")):
            if self.search.has_query:
                visible_ids = {row.row_id for row in visible_rows}
                removed = len(self.selected_row_ids & visible_ids)
                self.selected_row_ids.difference_update(visible_ids)
                rem = len(self.selected_row_ids)
                suffix = f" ({rem} marked remain)." if rem else "."
                self.event = paint(
                    "2", f"Unmarked {removed} matching item(s){suffix}"
                )
            else:
                self.selected_row_ids.clear()
                self.event = paint("2", "Cleared removal selection.")
            return False
        if key in ENTER:
            return self._execute_remove()
        return False

    def _draw(self):
        title = f"{self.kind} / Remove  ·  {_scope_pill(self.scope)}"
        if self.search.active:
            footer = (
                "Type to filter  │  ↑↓ Item  │  Enter Apply  │  "
                "Ctrl+U Clear  │  Esc Cancel"
            )
        else:
            link_hint = (
                "l Link Cascade  │  "
                if (self.kind == "Skill" and self.scope == "global")
                else ""
            )
            esc_hint = "Esc Clear" if self.search.has_query else "Esc Back"
            footer = (
                f"←→/Tab Pane  │  ↑↓ Move  │  / Search  │  Space Mark  │  a/n All/None  │  "
                f"{link_hint}g Scope  │  r Rescan  │  Enter Review & Remove  │  {esc_hint}  │  q Exit"
            )
        _draw_viewport_frame(
            self.screen,
            title,
            self._render_body,
            footer,
            event_line=self.event,
            resize_hint=f"Resize terminal to remove {self.kind.lower()}s",
        )

    def run(self) -> bool:
        while True:
            self._draw()
            key = (
                self.screen.read_key()
                if self.search.active
                else self.screen.key()
            )
            if self.search.active:
                self._handle_key(key)
                continue
            if key in QUIT:
                raise Quit
            if key == 27 and self.search.has_query:
                self._handle_key(key)
                continue
            if key in BACK:
                return False
            if self._handle_key(key):
                return True


# ──────────────────────────────────────────────────────────────────────────────
# Browse Remote — Variant C: Action Matrix (Remote Catalog × Local Coverage)
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RemoteRow:
    repo: str
    repo_url: str
    name: str
    display_name: str
    is_default: bool
    deps: tuple[str, ...] = ()


class RemoteBrowseMatrix:
    """Remote Catalog × Local Agent Coverage Matrix with queue-to-install handoff."""

    STATUS_FILTERS = ("All", "Missing", "Installed", "Defaults")

    def __init__(self, session, kind: str, *, scope: str = "global"):
        self.session = session
        self.screen = session.screen
        self.kind = kind  # "Skill" | "Rule"
        self.scope = scope

        self.cursor = 0
        self.source_index = 0
        self.status_index = 0
        self.queued: dict[str, set[str]] = {}
        self.search = SearchState()
        self.rows: list[RemoteRow] = []
        self.sources: list[str] = ["All sources"]
        self.errors: list[str] = []
        self.local_buckets: list[LocalBucket] = []
        self.local_map: dict[str, dict[str, LocalItem]] = {}
        self.merged_rule_locs: set[str] = set()
        self.event = paint("2", "Ready.")

        self._load_remote()
        self._refresh_local()

    def _load_remote(self):
        manifest = self.session.manifest
        if self.kind == "Skill":
            specs = [_skill_spec(src) for src in manifest.skill_sources]
        else:
            gwyn_spec, waza_spec = _rule_specs(self.session, browse=True)
            specs = [gwyn_spec, waza_spec]

        data, errors = self.session.catalogs.load(
            "List / Remote catalogs", specs, self.screen.downloads
        )
        self.errors = [msg for _, msg in errors.values()]
        if self.errors:
            self.session.failed = True
            self.event = paint("33", truncate_plain(self.errors[0], 76))

        rows: list[RemoteRow] = []
        source_names: list[str] = ["All sources"]
        for spec in specs:
            if spec not in data:
                continue
            _, label, repository, _ = spec
            if self.kind == "Skill":
                src = manifest.skill_source(repository)
                defaults = set(src.defaults) if src else set()
                deps_map = manifest.skill_dependencies.get(repository, {})
                repo_key = repository
                repo_url = GITHUB + repository
            else:
                is_waza = spec[0] == "rules-waza"
                repo_key = "Waza" if is_waza else "Gwyntoria"
                repository = (
                    manifest.waza_repository
                    if is_waza
                    else manifest.gwyntoria_repository
                )
                repo_url = GITHUB + repository
                defaults = set(
                    manifest.waza_defaults
                    if is_waza
                    else manifest.gwyntoria_defaults
                )
                deps_map = {}
            source_names.append(repo_key)
            for name in data[spec][0]:
                disp = (
                    name.removeprefix("waza-")
                    if self.kind == "Rule" and repo_key == "Waza"
                    else name
                )
                rows.append(
                    RemoteRow(
                        repo=repo_key,
                        repo_url=repo_url,
                        name=name,
                        display_name=disp,
                        is_default=name in defaults,
                        deps=tuple(deps_map.get(name, ())),
                    )
                )
        self.rows = rows
        self.sources = source_names
        self.source_index = 0

    def _refresh_local(self):
        if self.kind == "Skill":
            self.local_buckets = scan_local_skills(
                self.session.home, self.session.project, self.scope
            )
            self.merged_rule_locs = set()
        else:
            self.local_buckets = scan_local_rules(
                self.session.home, self.session.project, self.scope
            )
            self.merged_rule_locs = {
                b.key
                for b in self.local_buckets
                if b.key in ("codex", "pi") and b.count > 0
            }
        self.local_map = _local_lookup(self.local_buckets, self.kind)

    def _filtered_rows_with_total(self) -> tuple[list[RemoteRow], int]:
        rows = self.rows
        if self.source_index > 0 and self.source_index < len(self.sources):
            wanted = self.sources[self.source_index]
            rows = [r for r in rows if r.repo == wanted]
        status = self.STATUS_FILTERS[self.status_index]
        if status == "Missing":
            rows = [r for r in rows if r.name not in self.local_map]
        elif status == "Installed":
            rows = [r for r in rows if r.name in self.local_map]
        elif status == "Defaults":
            rows = [r for r in rows if r.is_default]
        total_before_search = len(rows)
        if self.search.has_query:
            rows = [
                r
                for r in rows
                if self.search.matches(r.display_name, r.name, r.repo)
            ]
        return rows, total_before_search

    def _filtered_rows(self) -> list[RemoteRow]:
        rows, _ = self._filtered_rows_with_total()
        return rows

    def _restore_cursor(self, focused_key: tuple[str, str] | None):
        rows = self._filtered_rows()
        if focused_key is not None:
            for idx, row in enumerate(rows):
                if (row.repo, row.name) == focused_key:
                    self.cursor = idx
                    return
        self.cursor = 0

    def _cell(self, row: RemoteRow, bucket: LocalBucket) -> str:
        item = self.local_map.get(row.name, {}).get(bucket.key)
        if item is not None:
            if item.broken:
                return paint("1;31", "  ✕  ")
            if item.is_link:
                return paint("36", "  ↪  ")
            return paint("1;32", "  ●  ")
        if self.kind == "Rule" and bucket.key in self.merged_rule_locs:
            return paint("2", "  ≡  ")
        return paint("2", "  ·  ")

    def _render_body(self, width: int, height: int) -> list[str]:
        rows, total_before_search = self._filtered_rows_with_total()
        self.cursor = max(0, min(self.cursor, max(0, len(rows) - 1)))

        src_lbl = self.sources[self.source_index % len(self.sources)]
        st_lbl = self.STATUS_FILTERS[self.status_index]
        queued_total = sum(len(v) for v in self.queued.values())
        q_pill = (
            f"  {paint('1;30;42', f' Queued: {queued_total} ')}"
            if queued_total
            else ""
        )
        top_left = (
            f"{paint('1;30;46', f' Source[Tab]: {src_lbl} ')}  "
            f"{paint('1;30;47', f' Status[f]: {st_lbl} ')}  "
            f"{paint('2', f'{len(rows)} remote')}{q_pill}"
        )
        legend = (
            f"{paint('1;32', '●')} File  {paint('36', '↪')} Link"
            + (f"  {paint('2', '≡')} AGENTS.md" if self.kind == "Rule" and self.merged_rule_locs else "")
            + f"  {paint('2', '·')} None"
        )
        if visible_width(top_left) + visible_width(legend) + 2 <= width:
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
            lines = [*top_section, rule, ""]
            if self.search.has_query:
                msg = (
                    f"No remote items match '/{self.search.query.strip()}' "
                    f"({src_lbl} · {st_lbl})."
                )
                hint = (
                    "Edit query, press [Ctrl+U] to clear, or [Esc] to cancel."
                    if self.search.active
                    else "Press [Esc] to clear search, [/] to edit, or adjust Source/Status filters."
                )
                lines.append(f"  {paint('2', truncate_plain(msg, max(10, width - 2)))}")
                lines.append(f"  {paint('2', truncate_plain(hint, max(10, width - 2)))}")
            elif self.errors:
                for err in self.errors[:4]:
                    lines.append(f"  {paint('33', truncate_plain(err, max(10, width - 2)))}")
            else:
                lines.append(f"  {paint('2', 'No remote items match the active filter.')}")
            return lines

        col_buckets = self.local_buckets
        cols_w = len(col_buckets) * 5
        show_src = width >= 84
        w_src = 16 if show_src else 0
        reserved = cols_w + (w_src + 2 if show_src else 0) + 14
        w_name = max(14, min(32, width - reserved))

        col_hdr = "".join(
            f"{LOCATION_SHORT.get(b.key, b.label[:3].upper()):^5}"
            for b in col_buckets
        )
        hdr = (
            f"  {pad_ansi(paint('1', 'REMOTE CATALOG'), w_name)}"
            + (f"  {pad_ansi(paint('1', 'SOURCE'), w_src)}" if show_src else "")
            + f"  {pad_ansi(paint('1', 'DEF/DEP'), 8)}  {paint('1;36', col_hdr)}"
        )

        inspector_h = 4
        table_h = max(
            3, height - (6 if search_bar is not None else 5) - inspector_h
        )
        start, end = _window_slice(len(rows), self.cursor, table_h)

        lines = [*top_section, rule, hdr, rule]
        for idx in range(start, end):
            row = rows[idx]
            is_cur = idx == self.cursor
            mark = paint("1;96", "▸") if is_cur else " "
            q_dot = (
                paint("1;36", "+")
                if row.name in self.queued.get(row.repo, ())
                else " "
            )
            meta = (paint("33", "★") if row.is_default else "·") + (
                paint("36", f" +{len(row.deps)}") if row.deps else paint("2", "  -")
            )
            cells = "".join(self._cell(row, b) for b in col_buckets)
            name_s = paint(
                "1;96" if is_cur else "1",
                truncate_plain(row.display_name, w_name),
            )
            line = f"{mark}{q_dot}{pad_ansi(name_s, w_name)}"
            if show_src:
                line += f"  {pad_ansi(paint('33', truncate_plain(row.repo, w_src)), w_src)}"
            line += f"  {pad_ansi(meta, 8)}  {cells}"
            lines.append(line)

        # Bottom split inspector
        cur = rows[self.cursor]
        lines.append(rule)
        locs = self.local_map.get(cur.name, {})
        loc_str = ", ".join(locs.keys()) if locs else (
            "Merged AGENTS.md (check List Local)"
            if self.kind == "Rule" and self.merged_rule_locs
            else "Not installed locally"
        )
        left_w = max(24, width // 2 - 2)
        right_w = max(22, width - left_w - 3)
        l_pane = [
            f"{paint('1;97', truncate_plain(cur.display_name, max(8, left_w - 14)))}  {paint('33', truncate_plain(cur.repo, 14))}",
            paint("2", truncate_plain(cur.repo_url, left_w)),
        ]
        if self.kind == "Rule" and cur.repo == "Gwyntoria":
            heading, snippet = _rule_local_snippet(self.session.root, cur.name)
            l_pane.append(
                paint("2", truncate_plain(snippet[0] if snippet else heading, left_w))
            )
        else:
            l_pane.append(
                paint(
                    "2",
                    truncate_plain(
                        f"Default: {'Yes ★' if cur.is_default else 'No'}  ·  Row {self.cursor + 1}/{len(rows)}",
                        left_w,
                    ),
                )
            )
        r_pane = [
            f"{paint('1', 'Deps: ')} {paint('36', truncate_plain(', '.join(cur.deps) or 'none', max(8, right_w - 7)))}",
            f"{paint('1', 'Local:')} {paint('32' if locs else '2', truncate_plain(loc_str, max(8, right_w - 7)))}",
            f"{paint('1;36', 'Space')} Queue  ·  {paint('1;32', 'Enter')} Open in Install",
        ]
        if width >= 68:
            lines.extend(merge_split(l_pane, r_pane, left_w))
        else:
            lines.extend(l_pane[:2])
            lines.extend(r_pane[:2])
        return lines

    def _jump_to_install(self, focused: RemoteRow):
        preselected = {
            repo: set(names) for repo, names in self.queued.items() if names
        }
        if not preselected:
            preselected = {focused.repo: {focused.name}}
        ContentInstallWorkbench(
            self.session,
            self.kind,
            initial_scope=self.scope,
            preselected=preselected,
        ).run()
        self._refresh_local()
        self.queued.clear()
        self.event = paint("36", "Returned from Install; refreshed local coverage.")

    def _handle_key(self, key: int | str):
        rows = self._filtered_rows()
        if self.search.active:
            focused_key = None
            if rows:
                cur = rows[max(0, min(self.cursor, len(rows) - 1))]
                focused_key = (cur.repo, cur.name)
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
                self._restore_cursor(focused_key)
                if action == "cancel":
                    self.event = paint("2", "Cleared search filter.")
            return

        if key == ord("/"):
            self.search.open()
            return
        if key == 27 and self.search.has_query:
            focused_key = None
            if rows:
                cur = rows[max(0, min(self.cursor, len(rows) - 1))]
                focused_key = (cur.repo, cur.name)
            self.search.clear()
            self._restore_cursor(focused_key)
            self.event = paint("2", "Cleared search filter.")
            return
        if len(self.sources) > 1:
            if key in (curses.KEY_RIGHT, 9, ord("s"), ord("S")):
                self.source_index = (self.source_index + 1) % len(self.sources)
                self.cursor = 0
                return
            if key in (curses.KEY_LEFT, curses.KEY_BTAB):
                self.source_index = (self.source_index - 1) % len(self.sources)
                self.cursor = 0
                return
        if key in (ord("f"), ord("F")):
            self.status_index = (self.status_index + 1) % len(self.STATUS_FILTERS)
            self.cursor = 0
            return
        if key in (ord("g"), ord("G")):
            self.scope = "project" if self.scope == "global" else "global"
            self.search.clear()
            self.cursor = 0
            self._refresh_local()
            self.event = paint("36", f"Scope: {self.scope.title()}.")
            return
        if key in (ord("r"), ord("R")):
            self._refresh_local()
            self.event = paint("36", "Refreshed local coverage.")
            return

        if not rows:
            return
        if key in (curses.KEY_UP, ord("k")):
            self.cursor = (self.cursor - 1) % len(rows)
        elif key in (curses.KEY_DOWN, ord("j")):
            self.cursor = (self.cursor + 1) % len(rows)
        elif key == curses.KEY_PPAGE:
            self.cursor = max(0, self.cursor - 8)
        elif key == curses.KEY_NPAGE:
            self.cursor = min(len(rows) - 1, self.cursor + 8)
        elif key == curses.KEY_HOME:
            self.cursor = 0
        elif key == curses.KEY_END:
            self.cursor = len(rows) - 1
        elif key == ord(" "):
            cur = rows[self.cursor]
            bucket = self.queued.setdefault(cur.repo, set())
            if cur.name in bucket:
                bucket.remove(cur.name)
                if not bucket:
                    self.queued.pop(cur.repo, None)
                self.event = paint("2", f"Unqueued {cur.display_name}.")
            else:
                bucket.add(cur.name)
                self.event = paint("36", f"Queued {cur.display_name} for Install.")
        elif key in ENTER:
            self._jump_to_install(rows[self.cursor])

    def _draw(self):
        title = f"{self.kind} / Browse Remote  ·  {_scope_pill(self.scope)}"
        if self.search.active:
            footer = (
                "Type to filter  │  ↑↓ Row  │  Enter Apply  │  "
                "Ctrl+U Clear  │  Esc Cancel"
            )
        else:
            esc_hint = "Esc Clear" if self.search.has_query else "Esc Back"
            footer = (
                "↑↓ Row  │  ←→/Tab/s Source  │  f Status  │  / Search  │  "
                "Space Queue  │  Enter Install  │  g Scope  │  r Refresh  │  "
                f"{esc_hint}  │  q Exit"
            )
        _draw_viewport_frame(
            self.screen,
            title,
            self._render_body,
            footer,
            event_line=self.event,
            resize_hint=f"Resize terminal to browse remote {self.kind.lower()}s",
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
                self._handle_key(key)
                continue
            if key in QUIT:
                raise Quit
            if key == 27 and self.search.has_query:
                self._handle_key(key)
                continue
            if key in BACK:
                return
            self._handle_key(key)
