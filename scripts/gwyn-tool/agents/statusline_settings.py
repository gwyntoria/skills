"""Install bundled statuslines and update Agent settings."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from dataclasses import dataclass

from .user_paths import reject_json_constant


@dataclass(frozen=True)
class StatuslineSpec:
    label: str
    source: str
    directory: str
    filename: str
    command: str | None = None
    cache: str | None = None


PI_POWERLINE_PACKAGE = "npm:pi-powerline-footer"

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
