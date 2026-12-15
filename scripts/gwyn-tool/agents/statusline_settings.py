"""Inspect, install, and uninstall bundled statuslines and Agent settings."""

import os
import json
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from dataclasses import dataclass

from content.paths import safe_root

from .user_paths import reject_json_constant


@dataclass(frozen=True)
class StatuslineVariant:
    id: str
    label: str
    source: str
    summary: str
    nerd_font: bool = False


@dataclass(frozen=True)
class StatuslineSpec:
    label: str
    directory: str
    filename: str
    variants: tuple[StatuslineVariant, ...]
    default_variant: str
    command: str | None = None
    cache: str | None = None
    subdir: str = ""
    env_override: str | None = None

    @property
    def source(self) -> str:
        return self.variant_by_id(self.default_variant).source

    def variant_by_id(self, variant_id: str | None = None) -> StatuslineVariant:
        key = variant_id or self.default_variant
        for item in self.variants:
            if item.id == key:
                return item
        raise ValueError(f"Unknown statusline variant for {self.label}: {key}")

    def variant_ids(self) -> tuple[str, ...]:
        return tuple(item.id for item in self.variants)


@dataclass(frozen=True)
class StatuslineStatus:
    agent: str
    spec: StatuslineSpec
    directory: Path
    script: Path
    settings_path: Path
    source: Path
    cache_path: Path | None
    state: str
    script_state: str
    settings_hook: str
    installed_variant: str | None = None
    configured_command: str = ""
    legacy_powerline: bool = False
    has_cache: bool = False
    error: str = ""


PI_POWERLINE_PACKAGE = "npm:pi-powerline-footer"
STATUSLINE_AGENTS = ("agy", "pi", "claude")

BUNDLED_STATUSLINES = {
    "claude": StatuslineSpec(
        label="Claude statusline",
        directory=".claude",
        filename="statusline.sh",
        command="~/.claude/statusline.sh",
        cache=".cache/waza-statusline/highwater.json",
        default_variant="default",
        variants=(
            StatuslineVariant(
                id="default",
                label="Default",
                source="scripts/statusline/claude/statusline.sh",
                summary="Model, git branch, remaining context, tokens, rate limits",
                nerd_font=False,
            ),
        ),
    ),
    "pi": StatuslineSpec(
        label="Pi statusline",
        directory=".pi/agent",
        filename="pi-statusline.ts",
        subdir="extensions",
        env_override="PI_CODING_AGENT_DIR",
        default_variant="powerline",
        variants=(
            StatuslineVariant(
                id="matrix",
                label="Framed Matrix",
                source="scripts/statusline/pi/matrix.ts",
                summary="2D rounded Bento grid with border headers & footer",
                nerd_font=False,
            ),
            StatuslineVariant(
                id="powerline",
                label="Powerline",
                source="scripts/statusline/pi/powerline.ts",
                summary="Powerline footer matching Antigravity palette",
                nerd_font=True,
            ),
        ),
    ),
    "agy": StatuslineSpec(
        label="Antigravity statusline",
        directory=".gemini/antigravity-cli",
        filename="statusline.py",
        command="~/.gemini/antigravity-cli/statusline.py",
        default_variant="powerline",
        variants=(
            StatuslineVariant(
                id="matrix",
                label="Framed Matrix",
                source="scripts/statusline/antigravity/matrix.py",
                summary="2D rounded Bento grid with border headers & footer",
                nerd_font=False,
            ),
            StatuslineVariant(
                id="powerline",
                label="Powerline",
                source="scripts/statusline/antigravity/powerline.py",
                summary="Catppuccin Mocha Powerline ribbon with effort capsules",
                nerd_font=True,
            ),
            StatuslineVariant(
                id="minimal",
                label="Minimal Editorial",
                source="scripts/statusline/antigravity/minimal.py",
                summary="Zero-chrome warm typographic flow with natural connectors",
                nerd_font=False,
            ),
        ),
    ),
}


def _read_settings(path):
    try:
        settings = {}
        if path.exists():
            settings = json.loads(
                path.read_text(encoding="utf-8"),
                parse_constant=reject_json_constant,
            )
        if not isinstance(settings, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, ValueError) as error:
        raise ValueError(f"Error: cannot parse {path}: {error}") from error
    return settings


def _write_settings(path, settings):
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as temporary:
        staged = Path(temporary.name)
        try:
            json.dump(settings, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
            temporary.close()
            if path.exists():
                staged.chmod(path.stat().st_mode & 0o777)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def install_setting(path, command):
    settings = _read_settings(path)
    settings["statusLine"] = {"type": "command", "command": command}
    _write_settings(path, settings)


def install_pi_statusline(directory, filename, source):
    settings_path = directory / "settings.json"
    settings = _read_settings(settings_path)
    packages = settings.get("packages", [])
    if not isinstance(packages, list):
        raise ValueError(f"Expected a packages array in {settings_path}")

    migrated = False
    for index, package in enumerate(packages):
        entry = package if isinstance(package, dict) else {"source": package}
        name = entry.get("source")
        if (
            isinstance(name, str)
            and (
                name == PI_POWERLINE_PACKAGE
                or name.startswith(PI_POWERLINE_PACKAGE + "@")
            )
            and entry.get("extensions") != []
        ):
            packages[index] = {**entry, "extensions": []}
            migrated = True

    script = directory / "extensions" / filename
    if script.is_dir():
        raise IsADirectoryError(script)
    script.parent.mkdir(parents=True, exist_ok=True)
    # Keep the staged file outside Pi's .ts discovery until the old footer is disabled.
    with NamedTemporaryFile(dir=script.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(source.read_bytes())
            temporary.close()
            staged.chmod(0o644)
            if migrated:
                _write_settings(settings_path, settings)
            staged.replace(script)
        finally:
            staged.unlink(missing_ok=True)
    return script, migrated


def _is_pi_powerline_active(settings):
    packages = settings.get("packages", [])
    if not isinstance(packages, list):
        raise ValueError("Expected a packages array in settings.json")
    for package in packages:
        entry = package if isinstance(package, dict) else {"source": package}
        name = entry.get("source")
        if (
            isinstance(name, str)
            and (
                name == PI_POWERLINE_PACKAGE
                or name.startswith(PI_POWERLINE_PACKAGE + "@")
            )
            and entry.get("extensions") != []
        ):
            return True
    return False


def resolve_statusline_paths(agent, home, root, *, variant=None):
    if agent not in BUNDLED_STATUSLINES:
        raise ValueError(f"Unsupported statusline agent: {agent}")
    home_path = safe_root(str(home), "HOME")
    spec = BUNDLED_STATUSLINES[agent]
    directory = home_path / spec.directory
    if spec.env_override:
        override = os.environ.get(spec.env_override)
        if override:
            directory = safe_root(
                str(Path(override).expanduser()), spec.env_override
            )
    script = (
        directory / spec.subdir / spec.filename
        if spec.subdir
        else directory / spec.filename
    )
    settings_path = directory / "settings.json"
    chosen = spec.variant_by_id(variant)
    source = Path(root) / chosen.source
    cache_path = home_path / spec.cache if spec.cache else None
    return spec, directory, script, settings_path, source, cache_path


def _inspect_script(script, spec, root):
    try:
        entry = os.lstat(script)
    except FileNotFoundError:
        return "absent", None, ""
    except OSError as error:
        return "error", None, f"Cannot inspect {script}: {error}"
    if stat.S_ISDIR(entry.st_mode):
        return "error", None, f"Target script path is a directory: {script}"
    try:
        installed_bytes = script.read_bytes()
    except FileNotFoundError:
        return "custom", None, f"Broken symlink at {script}"
    except OSError as error:
        return "error", None, f"Cannot read {script}: {error}"

    root_path = Path(root)
    checked_any = False
    for variant in spec.variants:
        candidate = root_path / variant.source
        if not candidate.is_file():
            continue
        checked_any = True
        if installed_bytes == candidate.read_bytes():
            return "bundled", variant.id, ""

    if not checked_any:
        default_source = root_path / spec.source
        return "error", None, f"Bundled source missing: {default_source}"
    return "custom", None, ""


def _inspect_settings(spec, script, settings_path):
    if not settings_path.exists():
        return ("auto" if spec.command is None else "none"), "", False, ""
    try:
        settings = _read_settings(settings_path)
    except ValueError as error:
        return "error", "", False, str(error)
    if spec.command is None:
        try:
            legacy = _is_pi_powerline_active(settings)
        except ValueError as error:
            return "error", "", False, str(error)
        return "auto", "", legacy, ""
    configured = settings.get("statusLine")
    if configured is None:
        return "none", "", False, ""
    if (
        isinstance(configured, dict)
        and configured.get("type") in (None, "command")
        and configured.get("command") in (spec.command, str(script))
    ):
        return "configured", str(configured.get("command")), False, ""
    command = (
        str(configured.get("command"))
        if isinstance(configured, dict) and configured.get("command")
        else json.dumps(configured, ensure_ascii=False)
    )
    return "custom", command, False, ""


def _derive_state(spec, script_state, settings_hook, legacy_powerline):
    if script_state == "error" or settings_hook == "error":
        return "error"
    if spec.command is None:
        if script_state == "bundled":
            return "partial" if legacy_powerline else "bundled"
        return script_state
    if script_state == "custom" or settings_hook == "custom":
        return "custom"
    if script_state == "bundled" and settings_hook == "configured":
        return "bundled"
    if script_state == "bundled" or settings_hook == "configured":
        return "partial"
    return "absent"


def inspect_statusline(agent, home, root):
    spec, directory, script, settings_path, default_source, cache_path = (
        resolve_statusline_paths(agent, home, root)
    )
    script_state, installed_variant, script_error = _inspect_script(
        script, spec, root
    )
    settings_hook, configured_command, legacy_powerline, settings_error = (
        _inspect_settings(spec, script, settings_path)
    )
    error = script_error or settings_error
    has_cache = False
    if cache_path is not None:
        try:
            cache_stat = os.lstat(cache_path)
            has_cache = stat.S_ISREG(cache_stat.st_mode) or stat.S_ISLNK(
                cache_stat.st_mode
            )
        except OSError:
            has_cache = False
    state = _derive_state(spec, script_state, settings_hook, legacy_powerline)
    source = (
        Path(root) / spec.variant_by_id(installed_variant).source
        if installed_variant is not None
        else default_source
    )
    return StatuslineStatus(
        agent=agent,
        spec=spec,
        directory=directory,
        script=script,
        settings_path=settings_path,
        source=source,
        cache_path=cache_path,
        state=state,
        script_state=script_state,
        settings_hook=settings_hook,
        installed_variant=installed_variant,
        configured_command=configured_command,
        legacy_powerline=legacy_powerline,
        has_cache=has_cache,
        error=error,
    )


def install_statusline(agent, home, root, *, variant=None, overwrite=False):
    status = inspect_statusline(agent, home, root)
    if status.state == "error":
        raise ValueError(status.error)
    chosen_id = variant or status.installed_variant or status.spec.default_variant
    chosen = status.spec.variant_by_id(chosen_id)
    target_source = Path(root) / chosen.source
    if not target_source.is_file():
        raise ValueError(f"Invalid resource: {target_source}")
    if status.state == "custom" and not overwrite:
        raise ValueError(
            f"{status.spec.label} has custom configuration; confirmation required."
        )
    if status.spec.command is None:
        _, migrated = install_pi_statusline(
            status.directory, status.spec.filename, target_source
        )
        suffix = (
            f" (disabled {PI_POWERLINE_PACKAGE})" if migrated else ""
        )
        verb = (
            "Overwrote custom script & installed"
            if status.state == "custom"
            else "Installed"
        )
        return f"{verb} {status.spec.label}{suffix}"

    status.directory.mkdir(parents=True, exist_ok=True)
    if status.script.is_dir() and not status.script.is_symlink():
        raise IsADirectoryError(status.script)
    with NamedTemporaryFile(dir=status.directory, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(target_source.read_bytes())
            temporary.close()
            staged.chmod(0o755)
            staged.replace(status.script)
        finally:
            staged.unlink(missing_ok=True)
    install_setting(status.settings_path, status.spec.command)
    style_note = (
        f" ({chosen.label})" if len(status.spec.variants) > 1 else ""
    )
    if status.state == "custom":
        return f"Overwrote custom config & installed {status.spec.label}{style_note} (updated settings.json)"
    if (
        status.installed_variant is not None
        and status.installed_variant != chosen.id
    ):
        return (
            f"Switched {status.spec.label}: "
            f"{status.installed_variant} → {chosen.id} (updated settings.json)"
        )
    return f"Installed {status.spec.label}{style_note} (updated settings.json)"


def uninstall_statusline(agent, home, root, *, remove_custom=False):
    status = inspect_statusline(agent, home, root)
    if status.state == "error":
        raise ValueError(status.error)
    if status.state == "absent" and not status.has_cache:
        return False, f"{status.spec.label} is not installed"
    if status.state == "custom" and not remove_custom:
        raise ValueError(
            f"{status.spec.label} has custom configuration; confirmation required."
        )
    notes = []
    try:
        entry = os.lstat(status.script)
    except FileNotFoundError:
        entry = None
    if entry is not None:
        if stat.S_ISDIR(entry.st_mode):
            raise IsADirectoryError(status.script)
        status.script.unlink(missing_ok=True)
        notes.append("removed script")
    if (
        status.spec.command is not None
        and status.settings_path.is_file()
        and status.settings_hook in ("configured", "custom")
    ):
        settings = _read_settings(status.settings_path)
        if "statusLine" in settings:
            del settings["statusLine"]
            _write_settings(status.settings_path, settings)
            notes.append("removed settings.json hook")
    if status.cache_path is not None and status.has_cache:
        status.cache_path.unlink(missing_ok=True)
        notes.append("cleared highwater cache")
    verb = (
        "Force-uninstalled custom"
        if status.state == "custom"
        else "Uninstalled"
    )
    suffix = f" ({', '.join(notes)})" if notes else ""
    return True, f"{verb} {status.spec.label}{suffix}"
