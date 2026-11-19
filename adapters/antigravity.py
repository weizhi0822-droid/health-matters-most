"""Google Antigravity (CLI & Desktop/IDE) local session adapter.

Reads read-only transcripts from:
  - ~/.gemini/antigravity-cli/brain/<conv-id>/.system_generated/logs/transcript*.jsonl
  - ~/.gemini/antigravity/brain/<conv-id>/.system_generated/logs/transcript*.jsonl
  - ~/.gemini/antigravity-cli/history.jsonl (fallback when brain logs are absent)

Intentionally skips ~/.gemini/antigravity-ide/brain and ~/.gemini/antigravity-backup/brain
to avoid triple-counting upgraded installs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, parse_ts, read_lines, texts_of


class AntigravityAdapter:
    name = "antigravity"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    def _candidate_files(self) -> list[Path]:
        files: list[Path] = []
        seen_real: set[str] = set()

        def add_file(p: Path) -> None:
            if not p.is_file():
                return
            rp = os.path.realpath(p)
            if rp not in seen_real:
                seen_real.add(rp)
                files.append(p)

        roots = [
            self.home / ".gemini" / "antigravity-cli" / "brain",
            self.home / ".gemini" / "antigravity" / "brain",
        ]
        for root in roots:
            if root.is_dir():
                for p in sorted(root.glob("*/.system_generated/logs/transcript*.jsonl")):
                    add_file(p)

        # Fallback to index history.jsonl only if no full brain transcripts were found
        if not files:
            add_file(self.home / ".gemini" / "antigravity-cli" / "history.jsonl")

        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() == ".jsonl":
                add_file(ep)
            elif ep.is_dir():
                for p in sorted(ep.glob("**/transcript*.jsonl")):
                    add_file(p)

        return files

    def available(self) -> bool:
        return bool(self._candidate_files())

    def iter_records(self) -> Iterator[Rec]:
        for fpath in self._candidate_files():
            # Conversation UUID is the directory name under brain/<uuid>/
            session_id = None
            parts = fpath.parts
            if "brain" in parts:
                idx = parts.index("brain")
                if idx + 1 < len(parts):
                    session_id = parts[idx + 1]

            source_str = str(fpath)
            for seq, raw_line in enumerate(read_lines(source_str), start=1):
                line = raw_line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue

                role_raw = str(obj.get("role") or obj.get("author") or obj.get("type") or "").lower()
                if role_raw in {"user", "human", "user_message"}:
                    role = "user"
                elif role_raw in {"assistant", "model", "agent", "assistant_message"}:
                    role = "assistant"
                elif "prompt" in obj and not role_raw:
                    role = "user"
                else:
                    continue

                raw_content = (
                    obj.get("content")
                    or obj.get("text")
                    or obj.get("prompt")
                    or (obj.get("message", {}).get("content") if isinstance(obj.get("message"), dict) else None)
                )
                text = clean_text(texts_of(raw_content))
                if not text or (role == "user" and is_system(text)):
                    continue

                ts = parse_ts(
                    obj.get("timestamp")
                    or obj.get("createdAt")
                    or obj.get("created_at")
                    or obj.get("ts")
                )
                if ts is None:
                    continue

                source_id = obj.get("id") or obj.get("message_id") or obj.get("uuid")
                yield Rec(
                    ts=ts,
                    role=role,
                    text=text,
                    platform=self.name,
                    source_id=str(source_id) if source_id else None,
                    source=source_str,
                    seq=seq,
                    agent_id="antigravity",
                    session_id=session_id or obj.get("conversation_id") or obj.get("session_id"),
                )
