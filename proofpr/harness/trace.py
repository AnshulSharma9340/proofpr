"""JSONL trace: one line per model call and per tool call."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any


class Trace:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, kind: str, **fields: Any) -> None:
        event = {"ts": round(time.time(), 3), "kind": kind, **fields}
        line = json.dumps(event, default=str, ensure_ascii=False)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def log(self, message: str, **fields: Any) -> None:
        """A human-readable progress line, also printed to the console."""
        try:
            print(message, flush=True)
        except UnicodeEncodeError:  # e.g. a Windows console on cp1252 and a title with "→"
            print(message.encode("ascii", "replace").decode("ascii"), flush=True)
        self.write("log", message=message, **fields)
