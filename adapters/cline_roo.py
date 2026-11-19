"""Cline and Roo Code local session adapters (VS Code / Cursor / Windsurf globalStorage).

Reads read-only task history files from:
  - <Editor>/User/globalStorage/saoudrizwan.claude-dev/tasks/<taskId>/api_conversation_history.json (Cline)
  - <Editor>/User/globalStorage/rooveterinaryinc.roo-cline/tasks/<taskId>/api_conversation_history.json (Roo Code)
"""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, parse_ts, texts_of


def _global_storage_roots(home: Path, use_system_paths: bool) -> list[Path]:
    system = platform.system()
    editors = ["Code", "Code - Insiders", "Cursor", "Windsurf", "VSCodium"]
    roots: list[Path] = []
    for app in editors:
        if system == "Darwin":
            p = home / "Library" / "Application Support" / app / "User" / "globalStorage"
        elif system == "Windows":
            appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming"))) if use_system_paths else home / "AppData" / "Roaming"
            p = appdata / app / "User" / "globalStorage"
        else:
            p = home / ".config" / app / "User" / "globalStorage"
        if p.is_dir():
            roots.append(p)
    return roots


class _BaseVscodeTaskAdapter:
    name = "cline"
    extension_id = "saoudrizwan.claude-dev"

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.use_system_paths = home is None
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    @property
    def platform(self) -> str:
        return self.name

    def _candidate_files(self) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()

        def add_file(p: Path) -> None:
            if p.is_file():
                rp = os.path.realpath(p)
                if rp not in seen:
                    seen.add(rp)
                    files.append(p)

        for gs in _global_storage_roots(self.home, self.use_system_paths):
            tasks_dir = gs / self.extension_id / "tasks"
            if tasks_dir.is_dir():
                for f in sorted(tasks_dir.glob("*/api_conversation_history.json")):
                    add_file(f)

        for ep in self.extra_paths:
            if ep.is_file() and ep.name == "api_conversation_history.json":
                add_file(ep)
            elif ep.is_dir():
                for f in sorted(ep.glob("**/api_conversation_history.json")):
                    add_file(f)

        return files

    def available(self) -> bool:
        return bool(self._candidate_files())

    def iter_records(self) -> Iterator[Rec]:
        for fpath in self._candidate_files():
            task_id = fpath.parent.name
            source_str = str(fpath)
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8", errors="ignore"))
                fallback_mtime = fpath.stat().st_mtime
            except (OSError, json.JSONDecodeError):
                continue

            if not isinstance(raw, list):
                continue

            for seq, item in enumerate(raw, start=1):
                if not isinstance(item, dict):
                    continue
                role_raw = str(item.get("role", "")).lower()
                if role_raw in {"user", "human"}:
                    role = "user"
                elif role_raw == "assistant":
                    role = "assistant"
                else:
                    continue

                content = item.get("content")
                # Skip Anthropic-style pure tool_result arrays
                if isinstance(content, list) and content and all(
                    isinstance(b, dict) and b.get("type") == "tool_result" for b in content
                ):
                    continue

                text = clean_text(texts_of(content))
                if not text or (role == "user" and is_system(text)):
                    continue

                ts = parse_ts(item.get("timestamp") or item.get("ts") or fallback_mtime)
                if ts is None:
                    continue

                yield Rec(
                    ts=ts,
                    role=role,
                    text=text,
                    platform=self.name,
                    source_id=f"{task_id}:{seq}",
                    source=source_str,
                    seq=seq,
                    agent_id=self.name,
                    session_id=task_id,
                )


class ClineAdapter(_BaseVscodeTaskAdapter):
    name = "cline"
    extension_id = "saoudrizwan.claude-dev"


class RooCodeAdapter(_BaseVscodeTaskAdapter):
    name = "roo-code"
    extension_id = "rooveterinaryinc.roo-cline"
