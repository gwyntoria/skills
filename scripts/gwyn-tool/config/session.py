"""Config workflows for Skill, Rule and Agent operations."""

import os
from io import StringIO
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout

from rules import installation
from agents import list_installed as agent_list
from content import list_installed
from content.paths import SKILL_DIRECTORIES
from content.catalog import GITHUB, Catalogs
from content.removal import Removal
from agents.lifecycle import Lifecycle
from content.manifest import load_catalog_manifest
from agents.statusline_settings import BUNDLED_STATUSLINES, PI_POWERLINE_PACKAGE

from .hubs import ContentDeck, AgentWorkbench
from .screen import Back, Quit, paint, number_shortcut
from .results import (
    VIEWS,
    LAYOUTS,
    GroupResult,
    ItemOutcome,
    InstallReport,
    failed_items,
    has_failures,
    picker_labels,
    results_hints,
    results_actions,
    extract_error_reason,
    finalize_retry_report,
    render_install_results,
)
from .execution import (
    AGENTS,
    BUNDLES,
    PI_PACKAGES,
    ACTION_ERRORS,
    Execution,
    require,
    cli_label,
    command_paths,
    node_environment,
    installed_skill_name,
)
from .selection import Selection
from .statusline_ui import StatuslineInspector


WAZA_CATALOG = ("rules-waza", "Rules / Waza", "", "")
BUNDLED_RULES = ("rules-bundled", "Rules / Gwyntoria", "", "")
PUBLISHED_RULES = ("rules-published", "Rules / Gwyntoria", "", "")
SCOPES = ("global", "project")


def capture(operation, *args):
    result = StringIO()
    with redirect_stdout(result):
        operation(*args)
    return result.getvalue().splitlines()


def result_summary(completed, failed):
    success = f"{completed} succeeded"
    errors = f"{failed} failed"
    if completed:
        success = paint("1;32", success)
    if failed:
        errors = paint("1;31", errors)
    return f"Results: {success}, {errors}"


def choose_steps(steps):
    """Return to the nearest displayed step with its current choices intact."""
    index = 0
    visited = []
    while index < len(steps):
        try:
            visible = steps[index]()
        except Back:
            if not visited:
                raise
            index = visited.pop()
            continue
        if visible is not False:
            visited.append(index)
        index += 1


def skill_spec(source):
    return (source.kind, f"Skills / {source.repository}", source.repository, "")


class Session:
    def __init__(
        self,
        screen,
        root,
        mode,
        archive_url,
        work,
        *,
        version=None,
        manifest=None,
    ):
        self.screen = screen
        self.root = root
        self.mode = mode
        self.work = work
        self.version = version
        self.manifest = (
            manifest
            if manifest is not None
            else load_catalog_manifest(root=root)
        )
        self.home = Path(os.environ.get("HOME") or "/")
        self.project = Path.cwd().resolve()
        self.catalogs = Catalogs(root, mode, archive_url, work)
        self.failed = False

    def run(self):
        actions = (
            lambda: self.content("Skill"),
            lambda: self.content("Rule"),
            self.agent,
            self.statusline,
        )
        while True:
            try:
                index = self.screen.home(self.version)
                if index == len(actions):
                    break
                actions[index]()
            except Quit:
                break
            except Back:
                continue
            except ACTION_ERRORS as error:
                self.failed = True
                try:
                    self.screen.page(
                        paint("31", "Operation failed"), str(error).splitlines()
                    )
                except Quit:
                    break
        return int(self.failed)

    def page(self, title, lines, *, failed=False, start_at_end=False):
        self.failed |= failed
        self.screen.page(title, lines, start_at_end=start_at_end)

    def scope(self, title, selected):
        return self.screen.choose(
            title,
            [
                ("Global", "User-wide configuration"),
                ("Project", str(self.project)),
            ],
            selected,
        )

    def content(self, kind):
        ContentDeck(self, kind).run()

    def agent(self):
        AgentWorkbench(self).run()

    def statusline(self):
        StatuslineInspector(self.screen, self.home, self.root).run()

    def agent_action(self, action):
        if action == 3:
            self.page("Agent / List", capture(agent_list.main, True))
        elif action == 0:
            self.install_agents()
        elif action in (1, 2):
            self.agent_lifecycle(("Cleanup", "Uninstall")[action - 1])

    def perform(self, title, operation):
        execution = Execution(self.screen, self.work)
        execution.title = title
        with redirect_stdout(execution), redirect_stderr(execution):
            operation(execution)
        self.page(
            title,
            [
                *execution.lines,
                result_summary(execution.completed, execution.failed),
            ],
            failed=bool(execution.failed),
            start_at_end=True,
        )

    def show_install_results(self, title, report, retry):
        """Display structured install results with action bar and retry picker."""
        view_index = 0
        layout_index = 0
        retry_round = 0
        try:
            while True:
                items = failed_items(report)
                hotkeys = (
                    {
                        ord("r"): "retry_all",
                        ord("R"): "retry_all",
                        ord("p"): "pick",
                        ord("P"): "pick",
                    }
                    if items
                    else None
                )
                choice = self.screen.views(
                    title,
                    lambda view, layout, width, current=report: (
                        render_install_results(current, view, layout, width)
                    ),
                    views=VIEWS,
                    layouts=LAYOUTS,
                    actions=results_actions(report, retried=retry_round > 0),
                    extra_hints=results_hints(report),
                    hotkeys=hotkeys,
                    view_index=view_index,
                    layout_index=layout_index,
                )
                if choice is None:
                    return
                action, view_index, layout_index = choice
                targets = (
                    items
                    if action == "retry_all"
                    else self.pick_retry_items(title, items)
                )
                if not targets:
                    continue
                updated = retry(report, targets, retry_round + 1)
                if updated is not report:
                    retry_round += 1
                    report = updated
        finally:
            self.failed |= has_failures(report)

    def pick_retry_items(self, title, items):
        selected = set(range(len(items)))
        footer = (
            f"{number_shortcut(len(items))}  │  ↑↓ Move  │  Space Toggle  │  "
            "a All  │  n None  │  Enter Retry  │  Esc Back  │  q Exit"
        )
        try:
            picked = self.screen.multi(
                f"{title} / Pick failed items to retry",
                picker_labels(items),
                selected,
                footer=footer,
            )
        except Back:
            return []
        return [items[index] for index in picked]

    def select_agents(self, title, labels, selected):
        return [
            list(labels)[index]
            for index in self.screen.multi(
                title, list(labels.values()), selected
            )
        ]

    def install_agents(self, preselected=None):
        selected = set()
        labels = {
            "codex": "Codex",
            "pi": "Pi (with statusline and two packages)",
            "agy": "Antigravity (with statusline)",
            "claude": "Claude Code (with statusline)",
        }
        while True:
            agents = (
                list(preselected)
                if preselected is not None
                else self.select_agents("Agent / Install", labels, selected)
            )
            if not agents:
                return
            try:
                lines = []
                for agent in agents:
                    lines.append(cli_label(agent))
                    lines.extend(
                        f"  {bundle} (bundled)"
                        for bundle in BUNDLES.get(agent, ())
                    )
                    if agent == "pi":
                        lines.append(
                            "  Disable legacy pi-powerline-footer if configured"
                        )
                confirmed = self.screen.confirm(
                    "Execution plan / Agent install",
                    lines,
                    action="Install",
                    default=True,
                )
            except Back:
                if preselected is not None:
                    raise
                continue
            if confirmed:
                self.apply_agent_install(agents)
            return

    def run_agent_install_batch(self, title, plan, statuslines, environment):
        execution = Execution(self.screen, self.work)
        execution.title = title
        groups = {}
        with redirect_stdout(execution), redirect_stderr(execution):
            for agent, wanted in plan:
                outcomes = execution.install_agent(
                    agent,
                    self.home,
                    statuslines.get(agent),
                    environment,
                    items=wanted,
                )
                groups[AGENTS[agent]] = GroupResult(
                    AGENTS[agent],
                    tuple(
                        ItemOutcome(name, ok, reason)
                        for name, ok, reason in outcomes
                    ),
                )
        return groups

    def apply_agent_install(self, agents):
        statuslines = {}
        for agent in agents:
            spec = BUNDLED_STATUSLINES.get(agent)
            if spec is None:
                continue
            source = self.root / spec.source
            if not source.is_file():
                raise ValueError(f"Invalid resource: {source}")
            statuslines[agent] = source
        if set(agents) & {"codex", "claude", "agy"}:
            require("curl")
        environment = None
        if "pi" in agents:
            environment = node_environment(self.home)
            require("npm", environment)

        groups = self.run_agent_install_batch(
            "Agent / Install results",
            [(agent, None) for agent in agents],
            statuslines,
            environment,
        )
        report = InstallReport(
            subtitle=f"User-wide · {', '.join(AGENTS[agent] for agent in agents)}",
            groups=tuple(groups.values()),
            group_heading="Agent",
            group_unit=("agent", "agents"),
            group_short="agents",
            item_unit=("item", "items"),
        )
        agent_by_label = {AGENTS[agent]: agent for agent in agents}

        def retry_agents(current, targets, retry_round):
            by_agent = {}
            for target in targets:
                if target.item is not None and target.group in agent_by_label:
                    by_agent.setdefault(
                        agent_by_label[target.group], []
                    ).append(target.item)
            if not by_agent:
                return current
            retried = self.run_agent_install_batch(
                f"Agent / Retry results (#{retry_round})",
                list(by_agent.items()),
                statuslines,
                environment,
            )
            return finalize_retry_report(current, retried, retry_round)

        self.show_install_results(
            "Agent / Install results", report, retry_agents
        )

    def agent_lifecycle(self, action, preselected=None):
        selected = (
            list(preselected)
            if preselected is not None
            else self.select_agents(f"Agent / {action}", AGENTS, set())
        )
        if not selected:
            return

        def apply(execution):
            for agent in selected:
                spec = BUNDLED_STATUSLINES.get(agent)
                source = self.root / spec.source if spec is not None else None
                statusline = (
                    str(source)
                    if source is not None and source.is_file()
                    else ""
                )

                def lifecycle():
                    operation = Lifecycle(
                        action,
                        agent,
                        command_paths(agent),
                        statusline,
                        (*PI_PACKAGES, PI_POWERLINE_PACKAGE),
                        execution,
                    )
                    if not operation.execute():
                        raise Back

                execution.item(AGENTS[agent], lifecycle)

        self.perform(f"Agent / {action} results", apply)

    def install_content(
        self, kind, *, initial_scope="global", skip_scope=False
    ):
        if kind == "Skill":
            workflow = SkillInstall(
                self, initial_scope=initial_scope, skip_scope=skip_scope
            )
        else:
            workflow = RuleInstall(
                self, initial_scope=initial_scope, skip_scope=skip_scope
            )
        workflow.run()

    def list_local_scope(self, kind, scope_name):
        selected = []
        if kind == "Skill" or scope_name == "global":
            choices = dict(AGENTS)
            if scope_name == "project":
                choices.pop("agy")
            if kind == "Skill":
                choices = {"shared": "Shared", **choices}
            selected_indices = (
                set(range(len(choices))) if scope_name == "global" else {0}
            )
            selected = self.select_agents(
                f"{kind} / List / {scope_name.title()}",
                choices,
                selected_indices,
            )
            if not selected:
                raise Back
        self.list_local(kind, scope_name, selected)

    def list_content(self, kind):
        def mode():
            state["mode"] = self.screen.choose(
                f"{kind} / List",
                [
                    ("Local", "Show installed items"),
                    ("Remote", "Browse source catalogs"),
                ],
                state["mode"],
            )

        def scope():
            if state["mode"] == 1:
                return False
            state["scope"] = self.scope(
                f"{kind} / List / Scope", state["scope"]
            )

        def locations():
            if state["mode"] == 1:
                self.list_remote(kind)
                return
            scope_name = SCOPES[state["scope"]]
            selected = []
            if kind == "Skill" or scope_name == "global":
                choices = dict(AGENTS)
                if scope_name == "project":
                    choices.pop("agy")
                if kind == "Skill":
                    choices = {"shared": "Shared", **choices}
                selected_indices = state["selected"].setdefault(
                    scope_name,
                    set(range(len(choices))) if scope_name == "global" else {0},
                )
                selected = self.select_agents(
                    f"{kind} / List / {scope_name.title()}",
                    choices,
                    selected_indices,
                )
                if not selected:
                    raise Back
            self.list_local(kind, scope_name, selected)

        state = {"mode": 0, "scope": 0, "selected": {}}
        choose_steps((mode, scope, locations))

    def list_local(self, kind, scope, selected):
        root = self.home if scope == "global" else self.project
        agents = tuple(
            flag(name in selected) for name in ("codex", "claude", "pi")
        )
        agy = flag("agy" in selected)
        if kind == "Skill":
            inline, stacked = list_installed.skill_layouts(
                paint, root, scope, (flag("shared" in selected), *agents), agy
            )
            self.screen.page("Skill / List / Local", inline, alternate=stacked)
            return
        rows = capture(
            list_installed.list_rules,
            paint,
            root,
            scope,
            *agents,
            str(installation.pi_rule_path(self.home)),
            agy,
        )
        self.page("Rule / List / Local", rows)

    def list_remote(self, kind):
        specs = [skill_spec(source) for source in self.manifest.skill_sources]
        if kind == "Rule":
            bundled = (
                BUNDLED_RULES if self.mode == "archive" else PUBLISHED_RULES
            )
            specs = [bundled, WAZA_CATALOG]
        data, errors = self.catalogs.load(
            "List / Remote catalogs", specs, self.screen.downloads
        )
        lines = [paint("1;36", "Available · Remote")]
        for spec in specs:
            if spec in data:
                _, label, repository, _ = spec
                repository = repository or (
                    self.manifest.waza_repository
                    if spec == WAZA_CATALOG
                    else self.manifest.gwyntoria_repository
                )
                lines.extend(
                    [
                        "",
                        paint("1;36", label),
                        GITHUB + repository,
                        *[f"  {name}" for name in data[spec][0]],
                    ]
                )
        lines.extend(paint("33", error) for _, error in errors.values())
        self.page(f"{kind} / List / Remote", lines, failed=bool(errors))

    def remove_content(self, kind, *, initial_scope="global", skip_scope=False):
        workflow = ContentRemoval(self, kind, initial_scope=initial_scope)
        steps = (
            (workflow.locations, workflow.choose_targets, workflow.confirm)
            if skip_scope
            else (
                workflow.choose_scope,
                workflow.locations,
                workflow.choose_targets,
                workflow.confirm,
            )
        )
        choose_steps(steps)


def flag(value):
    return "1" if value else "0"


class Installation:
    def __init__(self, session, *, initial_scope="global", skip_scope=False):
        self.session = session
        self.screen = session.screen
        self.scope = initial_scope
        self.scope_index = SCOPES.index(initial_scope)
        self.skip_scope = skip_scope

    def choose_scope(self):
        index = self.session.scope("Install / Choose scope", self.scope_index)
        if index != self.scope_index:
            self.scope_index = index
            self.scope = SCOPES[index]
            self.reset()

    @property
    def title(self):
        return f"Install / {self.scope.title()}"


class SkillInstall(Installation):
    def __init__(self, session, *, initial_scope="global", skip_scope=False):
        super().__init__(
            session, initial_scope=initial_scope, skip_scope=skip_scope
        )
        self.reset()

    def default_targets(self):
        if self.scope == "project":
            keys = ("shared", "claude")
            defaults = {"shared"} | agent_list.installed_agents(("claude",))
        else:
            keys = ("shared", "agy", "claude")
            defaults = set(
                self.session.manifest.skill_default_targets
            ) | agent_list.installed_agents(("agy", "claude"))
        return {index for index, key in enumerate(keys) if key in defaults}

    def reset(self):
        if self.scope == "project":
            self.repositories = set()
        else:
            self.repositories = {
                index
                for index, source in enumerate(
                    self.session.manifest.skill_sources
                )
                if source.defaults
            }
        self.targets = self.default_targets()
        self.explicit = set()
        self.visited = set()
        self.selected = {}
        self.errors = {}
        self.antigravity_selected = False
        self.link_antigravity = False

    def run(self):
        steps = (
            self.choose_repositories,
            self.choose_skills,
            self.choose_agents,
            self.choose_antigravity_links,
            self.confirm,
        )
        if not self.skip_scope:
            steps = (self.choose_scope, *steps)
        choose_steps(steps)

    def choose_repositories(self):
        self.screen.multi(
            f"{self.title} / Skill repositories",
            [
                source.repository
                for source in self.session.manifest.skill_sources
            ],
            self.repositories,
        )

    def choose_skills(self):
        sources = [
            self.session.manifest.skill_sources[index]
            for index in sorted(self.repositories)
        ]
        data, self.errors = self.session.catalogs.load(
            "Install / Skill catalogs",
            [skill_spec(source) for source in sources],
            self.screen.downloads,
        )
        groups = {}
        for source in sources:
            if skill_spec(source) not in data:
                continue
            names = data[skill_spec(source)][0]
            groups[source.repository] = names
            if source.repository not in self.visited:
                self.visited.add(source.repository)
                if self.scope == "global":
                    defaults = set(source.defaults)
                    self.explicit.update(
                        (source.repository, name)
                        for name in names
                        if name in defaults
                    )
        selection = Selection(
            groups,
            self.explicit,
            skills=True,
            dependencies=self.session.manifest.skill_dependencies,
        )
        if groups:
            selection.choose(
                self.screen, f"{self.title} / Skills by repository"
            )
        self.selected = {
            repo: [name for name in names if (repo, name) in selection.selected]
            for repo, names in groups.items()
            if any((repo, name) in selection.selected for name in names)
        }
        return bool(groups)

    def choose_agents(self):
        if not self.selected:
            return False
        choices = {"codex": "Shared"}
        if self.scope == "global":
            choices["agy"] = AGENTS["agy"]
        choices["claude-code"] = AGENTS["claude"]
        self.agents = self.session.select_agents(
            f"{self.title} / Agents for skills", choices, self.targets
        )
        self.antigravity_selected = "agy" in self.agents
        if self.antigravity_selected:
            self.agents.remove("agy")
            if "codex" not in self.agents:
                self.agents.append("codex")

    def choose_antigravity_links(self):
        if not self.selected or not self.antigravity_selected:
            self.link_antigravity = False
            return False
        self.link_antigravity = self.screen.confirm(
            "Skill / Link to Antigravity",
            [
                f"Create individual links in {self.session.home / SKILL_DIRECTORIES['agy']}"
            ],
            action="Link skills",
            cancel="Skip links",
            default=self.link_antigravity,
        )

    def confirm(self):
        lines = (
            [f"Project root: {self.session.project}"]
            if self.scope == "project"
            else []
        )
        lines.extend(paint("33", error) for _, error in self.errors.values())
        if not self.selected or not self.agents:
            self.session.page(
                "Skill / Install",
                lines or ["No installation targets selected."],
                failed=bool(self.errors),
            )
            return
        home = self.session.home
        root = self.session.project if self.scope == "project" else home
        claude = (
            Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
            if self.scope == "global"
            else root / ".claude"
        )
        for repo, names in self.selected.items():
            for name in names:
                lines.extend(
                    [
                        f"{repo} / {name}",
                        f"  Shared -> {root / '.agents/skills' / name}",
                    ]
                )
                if "claude-code" in self.agents:
                    lines.append(f"  Claude -> {claude / 'skills' / name}")
                if self.link_antigravity:
                    directory = installed_skill_name(name)
                    link = home / SKILL_DIRECTORIES["agy"] / directory
                    target = home / SKILL_DIRECTORIES["codex"] / directory
                    lines.append(f"  Antigravity link: {link} -> {target}")
        if self.screen.confirm(
            "Execution plan / Skill install",
            lines,
            action="Install",
            default=True,
        ):
            self.run_install()

    def run_install(self):
        execution = Execution(self.screen, self.session.work)
        execution.title = "Skill / Install results"
        with redirect_stdout(execution), redirect_stderr(execution):
            report = self.apply(execution)
        self.session.show_install_results(
            "Skill / Install results", report, self.retry_items
        )

    def choose_recovered_skills(self, source, names):
        explicit = set()
        if self.scope == "global":
            defaults = set(source.defaults)
            explicit.update(
                (source.repository, name) for name in names if name in defaults
            )
        selection = Selection(
            {source.repository: names},
            explicit,
            skills=True,
            dependencies=self.session.manifest.skill_dependencies,
        )
        try:
            selection.choose(
                self.screen, f"{self.title} / Retry recovered catalog"
            )
        except Back:
            return []
        return [
            name
            for name in names
            if (source.repository, name) in selection.selected
        ]

    def retry_catalogs(self, repositories):
        sources_by_repo = {
            source.repository: source
            for source in self.session.manifest.skill_sources
        }
        sources = [
            sources_by_repo[repo]
            for repo in repositories
            if repo in sources_by_repo
        ]
        if not sources:
            return {}, {}, False
        try:
            data, errors = self.session.catalogs.load(
                "Retry / Skill catalogs",
                [skill_spec(source) for source in sources],
                self.screen.downloads,
            )
        except Back:
            return {}, {}, True
        failed_repos = {}
        retry_selected = {}
        for source in sources:
            spec = skill_spec(source)
            if spec in errors:
                self.errors[spec] = errors[spec]
                failed_repos[source.repository] = GroupResult(
                    source.repository,
                    catalog_error=errors[spec][1].removeprefix(f"{spec[1]}: "),
                )
                continue
            self.errors.pop(spec, None)
            names = data[spec][0]
            chosen = (
                list(names)
                if len(names) == 1
                else self.choose_recovered_skills(source, names)
            )
            if chosen:
                retry_selected[source.repository] = chosen
                self.selected[source.repository] = chosen
        return failed_repos, retry_selected, False

    def retry_items(self, report, targets, retry_round):
        catalog_repos = [
            target.group for target in targets if target.item is None
        ]
        retry_selected = {}
        for target in targets:
            if target.item is not None:
                retry_selected.setdefault(target.group, []).append(target.item)
        retried_repos = {}
        if catalog_repos:
            retried_repos, recovered_selected, cancelled = self.retry_catalogs(
                catalog_repos
            )
            if cancelled:
                return report
            for repository, names in recovered_selected.items():
                retry_selected[repository] = names

        link_notice = ""
        if retry_selected:
            execution = Execution(self.screen, self.session.work)
            execution.title = f"Skill / Retry results (#{retry_round})"
            with redirect_stdout(execution), redirect_stderr(execution):
                try:
                    repo_outcomes, link_outcomes, link_notice = (
                        self.install_selected(execution, retry_selected)
                    )
                except ACTION_ERRORS as error:
                    reason = str(error) or "retry failed"
                    repo_outcomes = {
                        repo: (False, reason) for repo in retry_selected
                    }
                    link_outcomes = {}
            for repository, names in retry_selected.items():
                retried_repos[repository] = self.repo_result(
                    repository, names, repo_outcomes[repository], link_outcomes
                )

        if not retried_repos:
            return report
        return finalize_retry_report(
            report, retried_repos, retry_round, link_notice
        )

    def target_labels(self):
        labels = []
        if "codex" in self.agents:
            labels.append("Shared")
        if "claude-code" in self.agents:
            labels.append("Claude Code")
        if self.link_antigravity:
            labels.append("Antigravity")
        return tuple(labels)

    def repo_result(self, repository, names, outcome, link_outcomes):
        installed, reason = outcome
        if not installed:
            skills = tuple(ItemOutcome(name, False, reason) for name in names)
        else:
            skills = tuple(
                self.skill_outcome(name, link_outcomes.get(name))
                for name in names
            )
        return GroupResult(repository, skills)

    def build_report(
        self, catalog_errors, repo_outcomes, link_outcomes, notice
    ):
        repos = []
        ordered = dict.fromkeys(
            (
                *(
                    source.repository
                    for source in self.session.manifest.skill_sources
                ),
                *self.selected,
                *catalog_errors,
            )
        )
        for repository in ordered:
            if repository in catalog_errors:
                repos.append(
                    GroupResult(
                        repository, catalog_error=catalog_errors[repository]
                    )
                )
                continue
            if repository not in self.selected:
                continue
            repos.append(
                self.repo_result(
                    repository,
                    self.selected[repository],
                    repo_outcomes[repository],
                    link_outcomes,
                )
            )
        return InstallReport(
            subtitle=f"{self.scope.title()} · {', '.join(self.target_labels())}",
            groups=tuple(repos),
            notice=notice,
        )

    @staticmethod
    def skill_outcome(name, link_outcome):
        if link_outcome is None:
            return ItemOutcome(name, True)
        status, detail = link_outcome
        if status == "failed":
            return ItemOutcome(name, False, detail)
        if status == "skipped":
            return ItemOutcome(name, True, detail)
        return ItemOutcome(name, True)

    def install_selected(self, execution, selected_by_repo):
        if self.scope == "project" and self.session.project == Path("/"):
            raise ValueError("Refusing to use / as a project directory.")
        env = node_environment(self.session.home)
        if self.screen.color_enabled:
            env = dict(os.environ if env is None else env)
            # skills detects a pipe as non-interactive and otherwise omits color.
            env.setdefault("FORCE_COLOR", "1")
        npx = require("npx", env)
        scope = ["--global"] if self.scope == "global" else []
        linked_names = []
        repo_outcomes = {}
        for repository, names in selected_by_repo.items():
            spec = self.session.manifest.skill_source(repository)
            source = (
                spec.install_source
                if spec is not None and spec.install_source
                else GITHUB + repository
            )
            command = [
                npx,
                "--yes",
                "skills",
                "add",
                source,
                "--skill",
                *names,
                "--agent",
                *self.agents,
                *scope,
                "--yes",
            ]

            def install(cmd=command):
                execution.command(cmd, cwd=self.session.project, env=env)

            start = len(execution.lines)
            installed = execution.item(
                f"{repository}: {', '.join(names)}", install
            )
            if installed:
                repo_outcomes[repository] = (True, "")
                if self.link_antigravity:
                    linked_names.extend(names)
            else:
                reason = extract_error_reason(
                    execution.last_error, execution.lines[start:]
                )
                repo_outcomes[repository] = (False, reason)
        link_outcomes, notice = ({}, "")
        if linked_names:
            link_outcomes, notice = execution.link_antigravity_skills(
                self.session.home, dict.fromkeys(linked_names)
            )
        return repo_outcomes, link_outcomes, notice

    def apply(self, execution):
        catalog_errors = {}
        for spec, (_, message) in self.errors.items():
            execution.failed += 1
            execution.report(f"Unavailable: {message}")
            catalog_errors[spec[2]] = message.removeprefix(f"{spec[1]}: ")
        repo_outcomes, link_outcomes, notice = self.install_selected(
            execution, self.selected
        )
        return self.build_report(
            catalog_errors, repo_outcomes, link_outcomes, notice
        )


class RuleInstall(Installation):
    def __init__(self, session, *, initial_scope="global", skip_scope=False):
        super().__init__(
            session, initial_scope=initial_scope, skip_scope=skip_scope
        )
        self.reset()

    def reset(self):
        self.explicit = set()
        defaults = set(
            self.session.manifest.rule_default_targets
        ) | agent_list.installed_agents(AGENTS)
        self.targets = {
            index for index, key in enumerate(AGENTS) if key in defaults
        }
        self.visited = False

    def run(self):
        steps = (
            self.choose_rules,
            self.choose_agents,
            self.confirm,
        )
        if not self.skip_scope:
            steps = (self.choose_scope, *steps)
        choose_steps(steps)

    def choose_rules(self):
        title = f"{self.title} / Rule catalogs"
        while True:
            data, errors = self.session.catalogs.load(
                title, [BUNDLED_RULES, WAZA_CATALOG], self.screen.downloads
            )
            if BUNDLED_RULES in errors:
                raise ValueError(errors[BUNDLED_RULES][1])
            if WAZA_CATALOG not in errors:
                break
            options = ["Retry", "Continue without Waza rules", "Back"]
            choice = self.screen.choose(
                title + " / " + paint("1;33", "Waza unavailable"), options
            )
            if choice == 1:
                break
            if choice == 2:
                raise Back
        self.waza = data.get(WAZA_CATALOG, ([], None))[1]
        groups = {}
        if self.waza:
            groups["Waza"] = data[WAZA_CATALOG][0]
        groups["Gwyntoria"] = data[BUNDLED_RULES][0]
        if self.scope == "global" and not self.visited:
            waza_defaults = self.session.manifest.waza_defaults
            gwyntoria_defaults = self.session.manifest.gwyntoria_defaults
            self.explicit.update(
                ("Waza", name)
                for name in groups.get("Waza", [])
                if name in waza_defaults
            )
            self.explicit.update(
                ("Gwyntoria", name)
                for name in groups.get("Gwyntoria", [])
                if name in gwyntoria_defaults
            )
        self.visited = True
        selection = Selection(
            {name: items for name, items in groups.items() if items},
            self.explicit,
        )
        selection.choose(
            self.screen,
            f"{self.title} / Rules",
            label=lambda group, name: (
                name.removeprefix("waza-") if group == "Waza" else name
            ),
        )
        self.selected = [
            (group, name)
            for group, items in groups.items()
            for name in items
            if (group, name) in selection.selected
        ]

    def choose_agents(self):
        if not self.selected or self.scope == "project":
            self.agents = []
            return False
        self.agents = self.session.select_agents(
            f"{self.title} / Agents for rules", AGENTS, self.targets
        )

    def confirm(self):
        if not self.selected or (self.scope == "global" and not self.agents):
            self.session.page(
                "Rule / Install", ["No installation targets selected."]
            )
            return
        lines = []
        for group, name in self.selected:
            paths = installation.destinations(
                self.session.home,
                self.session.project,
                self.scope,
                self.agents,
                name,
            )
            if group == "Waza":
                origin = f"{self.session.manifest.waza_repository} @ {self.waza_ref()} / rules/{name.removeprefix('waza-')}.md"
            elif self.session.mode == "archive":
                origin = f"{self.session.manifest.gwyntoria_repository} @ main / rules/{name}.md"
            else:
                origin = str(self.session.root / "rules" / f"{name}.md")
            lines.extend(
                [
                    f"Rule source: {origin}",
                    *[
                        f"  {target} -> {path}"
                        for target, path in paths.items()
                    ],
                ]
            )
        if self.screen.confirm(
            "Execution plan / Rule install",
            lines,
            action="Install",
            default=True,
        ):
            self.run_install()

    def run_install(self):
        execution = Execution(self.screen, self.session.work)
        execution.title = "Rule / Install results"
        with redirect_stdout(execution), redirect_stderr(execution):
            groups = self.install_pairs(execution, self.selected)
        subtitle = (
            f"Global · {', '.join(AGENTS[agent] for agent in self.agents)}"
            if self.scope == "global"
            else f"Project · {self.session.project}"
        )
        report = InstallReport(
            subtitle=subtitle,
            groups=tuple(groups.values()),
            group_heading="Source",
            group_unit=("source", "sources"),
            group_short="sources",
            item_unit=("rule", "rules"),
        )
        self.session.show_install_results(
            "Rule / Install results", report, self.retry_items
        )

    def retry_items(self, report, targets, retry_round):
        pairs = [
            (target.group, target.item)
            for target in targets
            if target.item is not None
        ]
        if not pairs:
            return report
        execution = Execution(self.screen, self.session.work)
        execution.title = f"Rule / Retry results (#{retry_round})"
        with redirect_stdout(execution), redirect_stderr(execution):
            try:
                retried = self.install_pairs(execution, pairs)
            except ACTION_ERRORS as error:
                reason = str(error) or "retry failed"
                grouped = {}
                for group, name in pairs:
                    grouped.setdefault(group, []).append(
                        ItemOutcome(name, False, reason)
                    )
                retried = {
                    group: GroupResult(group, tuple(items))
                    for group, items in grouped.items()
                }
        return finalize_retry_report(report, retried, retry_round)

    def waza_ref(self):
        return (self.waza / "resolved-commit").read_text().strip()

    def fetch_waza(self, execution, pairs):
        if not self.waza:
            return {}
        rules = self.waza / "rules"
        specs = [
            ("waza-body", f"Rule / {name}", name, self.waza_ref())
            for group, name in pairs
            if group == "Waza" and not (rules / f"{name}.md").is_file()
        ]
        if not specs:
            return {}

        def loading(title, jobs):
            self.screen.downloads(title, jobs, cancel=False)

        title = "Install / Download Waza rules"
        data, errors = self.session.catalogs.load(title, specs, loading)
        for spec, (_, directory) in data.items():
            (directory / "rule.md").replace(rules / f"{spec[2]}.md")
        retry = [spec for spec, (status, _) in errors.items() if status != 2]
        download_errors = {}
        for spec, (_, message) in errors.items():
            execution.report(message)
            download_errors[spec[2]] = message.removeprefix(f"{spec[1]}: ")
        if retry:
            self.fetch_waza_fallback(execution, title, retry, loading, rules)
        return {
            name: reason
            for name, reason in download_errors.items()
            if not (rules / f"{name}.md").is_file()
        }

    def fetch_waza_fallback(self, execution, title, retry, loading, rules):
        spec = (
            "waza-fallback",
            "Rules / Waza Git fallback",
            "",
            self.waza_ref(),
        )
        fallback, errors = self.session.catalogs.load(title, [spec], loading)
        if spec in errors:
            execution.report(errors[spec][1])
            return
        for _, _, name, _ in retry:
            path = fallback[spec][1] / "rules" / f"{name}.md"
            if path.is_file():
                (rules / path.name).write_bytes(path.read_bytes())

    def install_pairs(self, execution, pairs):
        download_errors = self.fetch_waza(execution, pairs)
        grouped = {}
        for group, name in pairs:
            waza = group == "Waza"
            directory = self.waza if waza else self.session.root
            source = directory / "rules" / f"{name}.md"
            start = len(execution.lines)
            ok = execution.item(
                f"{group} / {name}",
                installation.install,
                self.session.home,
                self.session.project,
                self.scope,
                self.agents,
                name,
                source,
                waza,
            )
            if ok:
                outcome = ItemOutcome(name, True)
            else:
                reason = (
                    download_errors.get(name)
                    if waza and not source.is_file() and name in download_errors
                    else extract_error_reason(
                        execution.last_error, execution.lines[start:]
                    )
                )
                outcome = ItemOutcome(name, False, reason)
            grouped.setdefault(group, []).append(outcome)
        return {
            group: GroupResult(group, tuple(items))
            for group, items in grouped.items()
        }


class ContentRemoval:
    def __init__(self, session, kind, *, initial_scope="global"):
        self.session = session
        self.screen = session.screen
        self.kind = kind
        self.scope_index = SCOPES.index(initial_scope)
        self.selected_locations = set(AGENTS)
        self.scan_signature = None
        self.explicit = set()

    def choose_scope(self):
        self.scope_index = self.session.scope(
            "Remove / Choose scope", self.scope_index
        )

    @property
    def title(self):
        return f"Remove / {SCOPES[self.scope_index].title()}"

    def locations(self):
        labels = {"codex": "Shared" if self.kind == "Skill" else "Codex"}
        if self.scope_index == 0 and self.kind == "Rule":
            labels["pi"] = "Pi (rules only)"
        if self.scope_index == 0:
            labels["agy"] = AGENTS["agy"]
        labels["claude"] = AGENTS["claude"]
        keys = list(labels)
        selected = {
            index
            for index, agent in enumerate(keys)
            if agent in self.selected_locations
        }
        try:
            self.agents = self.session.select_agents(
                f"{self.title} / Agents", labels, selected
            )
        finally:
            self.selected_locations = {keys[index] for index in selected}
        if not self.agents:
            raise Back

    def choose_targets(self):
        signature = (self.scope_index, *self.agents)
        if signature != self.scan_signature:
            self.scan()
            self.scan_signature = signature
        if not self.rows:
            self.selected = []
            return False
        groups = {}
        labels = {}
        for row in self.rows:
            identifier, _, group, label = row.split("\t", 3)
            groups.setdefault(
                group if self.kind == "Skill" else "Rules", []
            ).append(identifier)
            labels[identifier] = label
        if self.kind == "Skill":
            selector = Selection(groups, self.explicit)
            selector.choose(
                self.screen,
                f"{self.title} / Skills by repository",
                label=lambda _group, identifier: labels[identifier],
            )
            self.selected = [
                identifier
                for _, identifier in sorted(
                    selector.selected,
                    key=lambda item: int(item[1].split(",")[0]),
                )
            ]
        else:
            identifiers = list(labels)
            picked = {
                index
                for index, identifier in enumerate(identifiers)
                if identifier in self.explicit
            }
            try:
                self.screen.multi(
                    f"{self.title} / Rules", list(labels.values()), picked
                )
            finally:
                self.explicit = {identifiers[index] for index in picked}
            self.selected = [
                identifier
                for identifier in identifiers
                if identifier in self.explicit
            ]

    def scan(self):
        session = self.session
        self.explicit.clear()
        self.inventory = Removal(
            str(session.home),
            str(session.project),
            SCOPES[self.scope_index],
            str(session.work / "removal.json"),
            str(installation.pi_rule_path(session.home)),
        )
        warnings = StringIO()
        with redirect_stderr(warnings):
            self.inventory.run(
                "scan",
                [
                    flag("codex" in self.agents),
                    flag("claude" in self.agents),
                    flag(self.kind == "Rule"),
                    flag(self.kind == "Skill"),
                    flag("pi" in self.agents),
                    flag("agy" in self.agents),
                ],
            )
        self.warnings = warnings.getvalue().splitlines()
        self.rows = capture(self.inventory.run, "rows", [])

    def confirm(self):
        if not self.selected:
            self.session.page(
                self.title, ["No removal targets selected.", *self.warnings]
            )
            return
        self.inventory.run("select", self.selected)
        links = capture(self.inventory.run, "linked-skills", [])
        if links and self.screen.confirm(
            "Also remove these skill links?",
            links,
            action="Include",
            cancel="Keep",
            destructive=True,
        ):
            self.inventory.run("include-links", [])
        preview = capture(self.inventory.run, "preview", [])
        if self.screen.confirm(
            self.title,
            [
                paint("1;33", f"Targets: {preview[0]}"),
                *preview[1:],
                *self.warnings,
            ],
            action="Remove",
            default=True,
            destructive=True,
        ):
            self.session.perform(f"{self.title} / Results", self.apply)

    def apply(self, execution):
        if self.inventory.run("remove", []):
            execution.failed += 1
        else:
            execution.completed += 1
