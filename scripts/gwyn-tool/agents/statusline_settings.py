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
class StatuslineSpec:
    label: str
    source: str
    directory: str
    filename: str
    command: str | None = None
    cache: str | None = None
    subdir: str = ""
    env_override: str | None = None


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
    configured_command: str = ""
    legacy_powerline: bool = False
    has_cache: bool = False
    error: str = ""


PI_POWERLINE_PACKAGE = "npm:pi-powerline-footer"
STATUSLINE_AGENTS = ("pi", "agy", "claude")

BUNDLED_STATUSLINES = {
    "claude": StatuslineSpec(
        label="Claude statusline",
        source="scripts/statusline/claude-code.sh",
        directory=".claude",
        filename="statusline.sh",
        command="~/.claude/statusline.sh",
        cache=".cache/waza-statusline/highwater.json",
    ),
    "pi": StatuslineSpec(
        label="Pi statusline",
        source="scripts/statusline/pi.ts",
        directory=".pi/agent",
        filename="pi-statusline.ts",
        subdir="extensions",
        env_override="PI_CODING_AGENT_DIR",
    ),
    "agy": StatuslineSpec(
        label="Antigravity statusline",
        source="scripts/statusline/antigravity.py",
        directory=".gemini/antigravity-cli",
        filename="statusline.py",
        command="~/.gemini/antigravity-cli/statusline.py",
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


def resolve_statusline_paths(agent, home, root):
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
    source = Path(root) / spec.source
    cache_path = home_path / spec.cache if spec.cache else None
    return spec, directory, script, settings_path, source, cache_path


def _inspect_script(script, source):
    try:
        entry = os.lstat(script)
    except FileNotFoundError:
        return "absent", ""
    except OSError as error:
        return "error", f"Cannot inspect {script}: {error}"
    if stat.S_ISDIR(entry.st_mode):
        return "error", f"Target script path is a directory: {script}"
    if not source.is_file():
        return "error", f"Bundled source missing: {source}"
    try:
        installed_bytes = script.read_bytes()
    except FileNotFoundError:
        return "custom", f"Broken symlink at {script}"
    except OSError as error:
        return "error", f"Cannot read {script}: {error}"
    if installed_bytes == source.read_bytes():
        return "bundled", ""
    return "custom", ""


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
    spec, directory, script, settings_path, source, cache_path = (
        resolve_statusline_paths(agent, home, root)
    )
    script_state, script_error = _inspect_script(script, source)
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
        configured_command=configured_command,
        legacy_powerline=legacy_powerline,
        has_cache=has_cache,
        error=error,
    )


def install_statusline(agent, home, root, *, overwrite=False):
    status = inspect_statusline(agent, home, root)
    if status.state == "error":
        raise ValueError(status.error)
    if not status.source.is_file():
        raise ValueError(f"Invalid resource: {status.source}")
    if status.state == "custom" and not overwrite:
        raise ValueError(
            f"{status.spec.label} has custom configuration; confirmation required."
        )
    if status.spec.command is None:
        _, migrated = install_pi_statusline(
            status.directory, status.spec.filename, status.source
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
            temporary.write(status.source.read_bytes())
            temporary.close()
            staged.chmod(0o755)
            staged.replace(status.script)
        finally:
            staged.unlink(missing_ok=True)
    install_setting(status.settings_path, status.spec.command)
    verb = (
        "Overwrote custom config & installed"
        if status.state == "custom"
        else "Installed"
    )
    return f"{verb} {status.spec.label} (updated settings.json)"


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
