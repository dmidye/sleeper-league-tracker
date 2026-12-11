"""Where config and data live, shared by the CLI and the desktop app.

Default home: ~/Library/Application Support/sleeper-league on macOS, else
$XDG_DATA_HOME/sleeper-league. SLEEPER_HOME overrides it. The repo's config.json is the
template copied there on first run.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

APP_DIR = "sleeper-league"
TEMPLATE_CONFIG = Path(__file__).resolve().parent.parent / "config.json"


def default_home():
    env = os.environ.get("SLEEPER_HOME")
    if env:
        return Path(env).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR


def ensure_config(home):
    path = Path(home) / "config.json"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(TEMPLATE_CONFIG, path)
    return path


def read_state(home):
    path = Path(home) / "state.json"
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(home, **changes):
    state = read_state(home)
    state.update(changes)
    path = Path(home) / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("state.json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, path)
    return state
