"""File tools. Every path is confined to the cloned repo; symlinks that point outside are refused."""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path

from . import Tool, ToolError, obj

SKIP_DIRS = {".git", "node_modules", "dist", "build", ".next", "__pycache__", ".venv", "coverage"}
MAX_READ_BYTES = 2_000_000


def _resolve(root: Path, rel: str) -> Path:
    base = root.resolve()
    path = (base / rel).resolve()
    if path != base and not path.is_relative_to(base):
        raise ToolError("That path is outside the repository.")
    if ".git" in path.relative_to(base).parts:
        raise ToolError("The .git folder is off limits.")
    return path


def _read_text(path: Path) -> str:
    if not path.is_file():
        raise ToolError(f"No such file: {path.name}")
    if path.stat().st_size > MAX_READ_BYTES:
        raise ToolError("File is too large to read (over 2 MB).")
    data = path.read_bytes()
    if b"\x00" in data[:8000]:
        raise ToolError("That looks like a binary file.")
    return data.decode("utf-8", errors="replace")


def file_tools(root: Path, writable: bool = False) -> list[Tool]:
    def list_files(inp: dict) -> str:
        start = _resolve(root, inp.get("path", "."))
        max_depth = inp.get("max_depth", 4)
        base_depth = len(start.parts)
        lines: list[str] = []
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            depth = len(Path(dirpath).parts) - base_depth
            if depth >= max_depth:
                dirnames[:] = []
            for name in sorted(filenames):
                p = Path(dirpath) / name
                lines.append(f"{p.relative_to(root.resolve()).as_posix()}  ({p.stat().st_size} bytes)")
                if len(lines) >= 800:
                    return "\n".join(lines) + "\n[... listing stopped at 800 files ...]"
        return "\n".join(lines) or "(no files)"

    def read_file(inp: dict) -> str:
        path = _resolve(root, inp["path"])
        text = _read_text(path)
        all_lines = text.split("\n")
        start = max(1, inp.get("start_line", 1))
        end = min(len(all_lines), inp.get("end_line", len(all_lines)))
        numbered = [f"{i:>5}  {all_lines[i - 1]}" for i in range(start, end + 1)]
        return f"{inp['path']} (lines {start}-{end} of {len(all_lines)})\n" + "\n".join(numbered)

    def search_code(inp: dict) -> str:
        try:
            regex = re.compile(inp["pattern"])
        except re.error as e:
            raise ToolError(f"Invalid regex: {e}")
        start = _resolve(root, inp.get("path", "."))
        glob = inp.get("glob")
        matches: list[str] = []
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                if glob and not fnmatch.fnmatch(name, glob):
                    continue
                p = Path(dirpath) / name
                try:
                    text = _read_text(p)
                except ToolError:
                    continue
                for n, line in enumerate(text.split("\n"), 1):
                    if regex.search(line):
                        rel = p.relative_to(root.resolve()).as_posix()
                        matches.append(f"{rel}:{n}: {line.strip()[:300]}")
                        if len(matches) >= 200:
                            return "\n".join(matches) + "\n[... stopped at 200 matches ...]"
        return "\n".join(matches) or "No matches."

    tools = [
        Tool(
            "list_files",
            "List files in the repository (skips .git, node_modules and build output).",
            obj({
                "path": {"type": "string", "description": "Folder relative to the repo root. Default '.'"},
                "max_depth": {"type": "integer", "description": "How many folder levels to show. Default 4."},
            }),
            list_files,
        ),
        Tool(
            "read_file",
            "Read a text file from the repository, with line numbers.",
            obj({
                "path": {"type": "string", "description": "File path relative to the repo root."},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            }, ["path"]),
            read_file,
        ),
        Tool(
            "search_code",
            "Search the repository with a Python regular expression. Returns file:line: text.",
            obj({
                "pattern": {"type": "string"},
                "path": {"type": "string", "description": "Folder to search. Default '.'"},
                "glob": {"type": "string", "description": "Only file names matching this glob, e.g. '*.js'."},
            }, ["pattern"]),
            search_code,
        ),
    ]

    if writable:
        def edit_file(inp: dict) -> str:
            path = _resolve(root, inp["path"])
            text = _read_text(path)
            old, new = inp["old_text"], inp["new_text"]
            count = text.count(old)
            if count == 0:
                raise ToolError("old_text was not found. Read the file again and copy the text exactly.")
            if count > 1:
                raise ToolError(f"old_text appears {count} times. Include more surrounding lines so it is unique.")
            path.write_bytes(text.replace(old, new, 1).encode("utf-8"))
            return f"Edited {inp['path']}."

        def write_file(inp: dict) -> str:
            path = _resolve(root, inp["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(inp["content"].encode("utf-8"))
            return f"Wrote {inp['path']} ({len(inp['content'])} characters)."

        tools += [
            Tool(
                "edit_file",
                "Replace one exact, unique piece of text in a file. Copy old_text exactly from read_file output (without line numbers).",
                obj({
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                }, ["path", "old_text", "new_text"]),
                edit_file,
            ),
            Tool(
                "write_file",
                "Create a new file, or replace a whole file. Prefer edit_file for small changes.",
                obj({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
                write_file,
            ),
        ]
    return tools
