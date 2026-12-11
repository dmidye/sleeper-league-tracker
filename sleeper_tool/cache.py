"""The raw JSON cache under data/raw: one file per API response, as Sleeper sent it."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


class Cache:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.raw = self.data_dir / "raw"

    def path(self, rel):
        return self.raw / rel

    def read(self, rel, default=None):
        p = self.path(rel)
        if not p.exists():
            return default
        with p.open(encoding="utf-8") as f:
            return json.load(f)

    def write(self, rel, data):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, p)

    def delete(self, rel):
        p = self.path(rel)
        if p.exists():
            p.unlink()

    def age_seconds(self, rel):
        p = self.path(rel)
        return time.time() - p.stat().st_mtime if p.exists() else None

    def list(self, rel_dir, suffix=".json"):
        d = self.path(rel_dir)
        if not d.is_dir():
            return []
        return sorted(f.name for f in d.iterdir() if f.name.endswith(suffix))

    def read_meta(self, name):
        """A file of our own next to raw/ (not an API response), e.g. sync.json."""
        p = self.data_dir / name
        if not p.exists():
            return None
        with p.open(encoding="utf-8") as f:
            return json.load(f)

    def write_meta(self, name, data):
        p = self.data_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, p)
