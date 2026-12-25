"""Start the config TUI or run a catalog worker."""

import os
import re
import sys
import signal
import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from content.paths import abbreviate_home


SOURCE_ARCHIVE_URL = (
    "https://codeload.github.com/gwyntoria/skills/tar.gz/refs/heads/main"
)
VERSION_PATH = Path(__file__).resolve().with_name("version.yaml")
SECTION_LINE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*$")
PART_LINE = re.compile(r"^\s+(major|minor|patch)\s*:(.*)$")
REP_CAPABILITY = re.compile(r"^\s*rep=")


def build_no_rep_terminfo(curses_mod, work):
    """Strip terminfo 'rep' for ncurses < 6.1, where %p1%c truncates wide chars."""
    version = getattr(curses_mod, "ncurses_version", None)
    term = os.environ.get("TERM", "")
    if version is None or version >= (6, 1) or not term:
        return None
    try:
        source = subprocess.check_output(
            ["infocmp", "-1", "-x", "--", term],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = source.splitlines()
    if not any(REP_CAPABILITY.match(line) for line in lines):
        return None
    patched = (
        "\n".join(line for line in lines if not REP_CAPABILITY.match(line))
        + "\n"
    )
    terminfo_dir = work / "terminfo"
    terminfo_src = work / "terminfo.src"
    try:
        terminfo_dir.mkdir(exist_ok=True)
        terminfo_src.write_text(patched, encoding="utf-8")
        subprocess.run(
            ["tic", "-x", "-o", str(terminfo_dir), str(terminfo_src)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return str(terminfo_dir)


def load_version(path=VERSION_PATH, section="gwyn-tool"):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    current = None
    parts = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0]
        if not line.strip():
            continue
        match = SECTION_LINE.match(line)
        if match:
            current = match.group(1)
            continue
        if not line[0].isspace():
            current = None
            continue
        if current != section:
            continue
        match = PART_LINE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if not value.isascii() or not value.isdigit():
            return None
        parts[key] = int(value)
    if set(parts) != {"major", "minor", "patch"}:
        return None
    return f"{parts['major']}.{parts['minor']}.{parts['patch']}"


def interrupted(signum, _frame):
    raise SystemExit(128 + signum)


def start(mode, archive_url):
    if (
        not sys.stdin.isatty()
        or not sys.stdout.isatty()
        or os.environ.get("TERM", "dumb") == "dumb"
    ):
        print(
            "Error: Agent configuration requires an interactive terminal with a usable TERM.",
            file=sys.stderr,
        )
        return 2
    try:
        import curses
    except ImportError:
        print(
            "Error: config requires Python with curses support.",
            file=sys.stderr,
        )
        return 2
    from config.screen import Quit, Screen
    from config.session import Session
    from content.manifest import load_catalog_manifest

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    root = Path(__file__).resolve().parents[2]
    version = load_version()
    try:
        manifest = load_catalog_manifest(root=root)
    except ValueError as error:
        print(abbreviate_home(f"Error: {error}"), file=sys.stderr)
        return 2
    try:
        with TemporaryDirectory(prefix="gwyn-tool-") as work:
            work_path = Path(work)
            patched_terminfo = build_no_rep_terminfo(curses, work_path)
            previous_terminfo = os.environ.get("TERMINFO")
            restored = False

            def restore_terminfo():
                nonlocal restored
                if restored or patched_terminfo is None:
                    return
                restored = True
                if previous_terminfo is None:
                    os.environ.pop("TERMINFO", None)
                else:
                    os.environ["TERMINFO"] = previous_terminfo

            def run_session(window):
                restore_terminfo()
                return Session(
                    Screen(window),
                    root,
                    mode,
                    archive_url,
                    work_path,
                    version=version,
                    manifest=manifest,
                ).run()

            if patched_terminfo is not None:
                os.environ["TERMINFO"] = patched_terminfo
            try:
                return curses.wrapper(run_session)
            finally:
                restore_terminfo()
    except Quit:
        return 0
    except KeyboardInterrupt:
        return 130
    except curses.error as error:
        print(
            abbreviate_home(f"Error: unable to run the config TUI: {error}"),
            file=sys.stderr,
        )
        return 2


def main(args):
    if sys.version_info < (3, 11):
        print("Error: gwyn tool requires Python 3.11 or later.", file=sys.stderr)
        return 2
    if args and args[0] == "--worker":
        from content.catalog import InvalidRule, worker

        root, mode, archive_url, kind, value, ref, directory = args[1:]
        try:
            worker(
                kind, value, ref, Path(directory), Path(root), mode, archive_url
            )
        except InvalidRule as error:
            print(abbreviate_home(str(error)), file=sys.stderr)
            return 2
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            subprocess.SubprocessError,
        ) as error:
            print(abbreviate_home(str(error)), file=sys.stderr)
            return 1
        return 0
    if len(args) == 2 and args[0] in ("local", "archive"):
        return start(*args)
    parser = argparse.ArgumentParser(
        description="Open the Agent configuration menu from this checkout."
    )
    _, unknown = parser.parse_known_args(args)
    if unknown:
        parser.error(
            abbreviate_home(f"unrecognized arguments: {' '.join(unknown)}")
        )
    return start("local", SOURCE_ARCHIVE_URL)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
