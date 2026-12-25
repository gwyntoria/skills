"""Load and strictly validate the bundled catalog.toml manifest."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


CATALOG_FILENAME = "catalog.toml"
DEFAULT_CATALOG_PATH = Path(__file__).resolve().parents[1] / CATALOG_FILENAME

SKILL_KINDS = frozenset({"github_archive", "raw_skill_md", "static_list"})
SKILL_TARGET_KEYS = frozenset({"shared", "claude"})
RULE_TARGET_KEYS = frozenset({"codex", "pi", "agy", "claude"})
RULE_SOURCE_KEYS = frozenset({"waza", "gwyntoria"})
SKILL_SOURCE_KEYS = frozenset(
    {
        "repository",
        "kind",
        "defaults",
        "dependencies",
        "items",
        "skill_file",
        "install_source",
    }
)
RULE_STEM = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


@dataclass(frozen=True)
class SkillSource:
    repository: str
    kind: str = "github_archive"
    defaults: tuple[str, ...] = ()
    dependencies: dict[str, tuple[str, ...]] = None
    items: tuple[str, ...] = ()
    skill_file: str = ""
    install_source: str = ""

    def __post_init__(self):
        if self.dependencies is None:
            object.__setattr__(self, "dependencies", {})


@dataclass(frozen=True)
class RuleSource:
    repository: str
    defaults: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatalogManifest:
    skill_sources: tuple[SkillSource, ...]
    skill_default_targets: tuple[str, ...]
    rule_sources: dict[str, RuleSource]
    rule_default_targets: tuple[str, ...]

    def skill_source(self, repository):
        for source in self.skill_sources:
            if source.repository == repository:
                return source
        return None

    @property
    def skill_dependencies(self):
        return {
            source.repository: source.dependencies
            for source in self.skill_sources
            if source.dependencies
        }

    @property
    def waza_repository(self):
        return self.rule_sources["waza"].repository

    @property
    def gwyntoria_repository(self):
        return self.rule_sources["gwyntoria"].repository

    @property
    def waza_defaults(self):
        return frozenset(
            f"waza-{name}" for name in self.rule_sources["waza"].defaults
        )

    @property
    def gwyntoria_defaults(self):
        return frozenset(self.rule_sources["gwyntoria"].defaults)


def _fail(path, field, message):
    raise ValueError(f"Invalid catalog manifest ({path}) at {field}: {message}")


def _expect_table(path, field, value, *, allowed=None, required=None):
    if not isinstance(value, dict):
        _fail(path, field, "expected a TOML table")
    if required is not None:
        missing = sorted(required - value.keys())
        if missing:
            _fail(path, field, f"missing required keys: {', '.join(missing)}")
    if allowed is not None:
        unknown = sorted(value.keys() - allowed)
        if unknown:
            _fail(path, field, f"unknown keys: {', '.join(unknown)}")
    return value


def _expect_nonempty_str(path, field, value):
    if not isinstance(value, str) or not value.strip():
        _fail(path, field, "expected a non-empty string")
    return value


def _expect_str_list(path, field, value, *, allow_empty=True, unique=True):
    if not isinstance(value, list):
        _fail(path, field, "expected a list of strings")
    if not allow_empty and not value:
        _fail(path, field, "list must not be empty")
    result = []
    seen = set()
    for index, item in enumerate(value):
        text = _expect_nonempty_str(path, f"{field}[{index}]", item)
        if unique and text in seen:
            _fail(path, f"{field}[{index}]", f"duplicate entry: {text}")
        seen.add(text)
        result.append(text)
    return tuple(result)


def _expect_targets(path, field, value, allowed):
    targets = _expect_str_list(path, field, value)
    for index, target in enumerate(targets):
        if target not in allowed:
            _fail(
                path,
                f"{field}[{index}]",
                f"unknown target '{target}' (expected one of: {', '.join(sorted(allowed))})",
            )
    return targets


def _check_dependency_cycles(path, field, deps):
    state = {}  # 0 = visiting, 1 = done

    def visit(node, stack):
        state[node] = 0
        for target in deps.get(node, ()):
            if state.get(target) == 0:
                cycle = " -> ".join([*stack[stack.index(target) :], target])
                _fail(path, field, f"circular dependency: {cycle}")
            if target in deps and target not in state:
                visit(target, [*stack, target])
        state[node] = 1

    for skill in deps:
        if skill not in state:
            visit(skill, [skill])


def _parse_dependencies(path, field, value):
    raw = _expect_table(path, field, value)
    deps = {}
    for skill, targets in raw.items():
        name = _expect_nonempty_str(path, f"{field}.{skill}", skill)
        dep_list = _expect_str_list(
            path, f"{field}.{name}", targets, allow_empty=False
        )
        if name in dep_list:
            _fail(path, f"{field}.{name}", "skill cannot depend on itself")
        deps[name] = dep_list
    _check_dependency_cycles(path, field, deps)
    return deps


def _validate_skill_source_kind(path, field, kind, defaults, items, skill_file):
    for required_kind, name, value in (
        ("static_list", "items", items),
        ("raw_skill_md", "skill_file", skill_file),
    ):
        if value and kind != required_kind:
            _fail(
                path,
                f"{field}.{name}",
                f"{name} is only valid for {required_kind}",
            )
    if kind == "static_list":
        if not items:
            _fail(
                path, f"{field}.items", "static_list requires non-empty items"
            )
        unknown = [name for name in defaults if name not in items]
        if unknown:
            _fail(
                path,
                f"{field}.defaults",
                f"defaults not in items: {', '.join(unknown)}",
            )
    elif kind == "raw_skill_md" and (
        not skill_file or skill_file.startswith("/")
    ):
        _fail(
            path,
            f"{field}.skill_file",
            "raw_skill_md requires a relative skill_file path",
        )


def _parse_skill_source(path, field, value):
    entry = _expect_table(
        path,
        field,
        value,
        allowed=SKILL_SOURCE_KEYS,
        required={"repository"},
    )
    repository = _expect_nonempty_str(
        path, f"{field}.repository", entry["repository"]
    )
    kind = entry.get("kind", "github_archive")
    if kind not in SKILL_KINDS:
        _fail(
            path,
            f"{field}.kind",
            f"unknown kind '{kind}' (expected one of: {', '.join(sorted(SKILL_KINDS))})",
        )
    defaults = (
        _expect_str_list(path, f"{field}.defaults", entry["defaults"])
        if "defaults" in entry
        else ()
    )
    dependencies = (
        _parse_dependencies(
            path, f"{field}.dependencies", entry["dependencies"]
        )
        if "dependencies" in entry
        else {}
    )
    items = (
        _expect_str_list(
            path, f"{field}.items", entry["items"], allow_empty=False
        )
        if "items" in entry
        else ()
    )
    skill_file = (
        _expect_nonempty_str(path, f"{field}.skill_file", entry["skill_file"])
        if "skill_file" in entry
        else ""
    )
    install_source = (
        _expect_nonempty_str(
            path, f"{field}.install_source", entry["install_source"]
        )
        if "install_source" in entry
        else ""
    )
    _validate_skill_source_kind(path, field, kind, defaults, items, skill_file)

    return SkillSource(
        repository=repository,
        kind=kind,
        defaults=defaults,
        dependencies=dependencies,
        items=items,
        skill_file=skill_file,
        install_source=install_source,
    )


def _parse_rule_source(path, field, key, value):
    entry = _expect_table(
        path,
        field,
        value,
        allowed={"repository", "defaults"},
        required={"repository"},
    )
    repository = _expect_nonempty_str(
        path, f"{field}.repository", entry["repository"]
    )
    defaults = (
        _expect_str_list(path, f"{field}.defaults", entry["defaults"])
        if "defaults" in entry
        else ()
    )
    for index, name in enumerate(defaults):
        if name.endswith(".md") or not RULE_STEM.fullmatch(name):
            _fail(
                path,
                f"{field}.defaults[{index}]",
                f"expected rule name without .md suffix, got '{name}'",
            )
    return RuleSource(repository=repository, defaults=defaults)


def manifest_path(root=None):
    if root is None:
        return DEFAULT_CATALOG_PATH
    return Path(root) / "scripts/gwyn-tool" / CATALOG_FILENAME


def load_catalog_manifest(path=None, *, root=None):
    target = Path(path) if path is not None else manifest_path(root)
    try:
        with target.open("rb") as stream:
            raw = tomllib.load(stream)
    except (OSError, ValueError) as error:
        raise ValueError(
            f"Cannot load catalog manifest {target}: {error}"
        ) from error

    data = _expect_table(
        target,
        "root",
        raw,
        allowed={"skills", "rules"},
        required={"skills", "rules"},
    )

    skills_raw = _expect_table(
        target,
        "skills",
        data["skills"],
        allowed={"default_targets", "sources"},
        required={"sources"},
    )
    skill_default_targets = (
        _expect_targets(
            target,
            "skills.default_targets",
            skills_raw["default_targets"],
            SKILL_TARGET_KEYS,
        )
        if "default_targets" in skills_raw
        else ("shared",)
    )
    raw_sources = skills_raw["sources"]
    if not isinstance(raw_sources, list) or not raw_sources:
        _fail(target, "skills.sources", "expected a non-empty list")
    skill_sources = []
    seen_repos = set()
    for index, item in enumerate(raw_sources):
        source = _parse_skill_source(target, f"skills.sources[{index}]", item)
        if source.repository in seen_repos:
            _fail(
                target,
                f"skills.sources[{index}].repository",
                f"duplicate repository: {source.repository}",
            )
        seen_repos.add(source.repository)
        skill_sources.append(source)

    rules_raw = _expect_table(
        target,
        "rules",
        data["rules"],
        allowed={"default_targets", "sources"},
        required={"sources"},
    )
    rule_default_targets = (
        _expect_targets(
            target,
            "rules.default_targets",
            rules_raw["default_targets"],
            RULE_TARGET_KEYS,
        )
        if "default_targets" in rules_raw
        else ()
    )
    raw_rule_sources = _expect_table(
        target,
        "rules.sources",
        rules_raw["sources"],
        allowed=RULE_SOURCE_KEYS,
        required=RULE_SOURCE_KEYS,
    )
    rule_sources = {
        key: _parse_rule_source(
            target, f"rules.sources.{key}", key, raw_rule_sources[key]
        )
        for key in ("waza", "gwyntoria")
    }

    return CatalogManifest(
        skill_sources=tuple(skill_sources),
        skill_default_targets=skill_default_targets,
        rule_sources=rule_sources,
        rule_default_targets=rule_default_targets,
    )
