"""OpenCode local SQLite session adapter.

Reads read-only session transcripts from:
  - ~/.local/share/opencode/opencode.db
  - $XDG_DATA_HOME/opencode/opencode.db (when set)

Uses adapters.base.open_sqlite_ro so WAL-mode live databases are never modified or locked.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, open_sqlite_ro, parse_ts, texts_of


class OpenCodeAdapter:
    name = "opencode"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.use_system_paths = home is None
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    def _candidate_dbs(self) -> list[Path]:
        dbs: list[Path] = []
        seen: set[str] = set()

        def add_db(p: Path) -> None:
            if p.is_file():
                rp = os.path.realpath(p)
                if rp not in seen:
                    seen.add(rp)
                    dbs.append(p)

        add_db(self.home / ".local" / "share" / "opencode" / "opencode.db")
        xdg = os.environ.get("XDG_DATA_HOME") if self.use_system_paths else None
        if xdg:
            add_db(Path(xdg).expanduser() / "opencode" / "opencode.db")

        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() == ".db":
                add_db(ep)
            elif ep.is_dir():
                add_db(ep / "opencode.db")

        return dbs

    def available(self) -> bool:
        return bool(self._candidate_dbs())

    def iter_records(self) -> Iterator[Rec]:
        for db_path in self._candidate_dbs():
            source_str = str(db_path)
            try:
                with open_sqlite_ro(source_str) as conn:
                    cur = conn.cursor()
                    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if "message" not in tables:
                        continue

                    msg_cols = {r[1] for r in cur.execute("PRAGMA table_info(message)")}
                    if "data" not in msg_cols:
                        continue

                    part_texts: dict[str, list[str]] = defaultdict(list)
                    if "part" in tables:
                        part_cols = {r[1] for r in cur.execute("PRAGMA table_info(part)")}
                        if {"message_id", "data"}.issubset(part_cols):
                            for msg_id, p_raw in cur.execute("SELECT message_id, data FROM part"):
                                try:
                                    p_obj = json.loads(p_raw) if isinstance(p_raw, str) else {}
                                except json.JSONDecodeError:
                                    continue
                                if isinstance(p_obj, dict) and p_obj.get("type") in {None, "text", "input_text"}:
                                    txt = texts_of(p_obj.get("text") or p_obj.get("content"))
                                    if txt.strip():
                                        part_texts[str(msg_id)].append(txt)

                    id_col = "id" if "id" in msg_cols else "rowid"
                    sess_col = "session_id" if "session_id" in msg_cols else "NULL"
                    ts_col = "time_created" if "time_created" in msg_cols else ("created_at" if "created_at" in msg_cols else "NULL")

                    query = f"SELECT rowid, {id_col}, {sess_col}, {ts_col}, data FROM message ORDER BY rowid ASC"
                    for rowid, msg_id, sess_id, raw_ts, raw_data in cur.execute(query):
                        try:
                            obj = json.loads(raw_data) if isinstance(raw_data, str) else {}
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue

                        role_raw = str(obj.get("role", "")).lower()
                        if role_raw in {"user", "human"}:
                            role = "user"
                        elif role_raw in {"assistant", "model"}:
                            role = "assistant"
                        else:
                            continue

                        raw_text = texts_of(obj.get("content") or obj.get("text"))
                        if not raw_text.strip() and str(msg_id) in part_texts:
                            raw_text = "\n".join(part_texts[str(msg_id)])

                        text = clean_text(raw_text)
                        if not text or (role == "user" and is_system(text)):
                            continue

                        time_obj = obj.get("time") if isinstance(obj.get("time"), dict) else {}
                        ts = parse_ts(raw_ts or time_obj.get("created") or obj.get("timestamp"))
                        if ts is None:
                            continue

                        yield Rec(
                            ts=ts,
                            role=role,
                            text=text,
                            platform=self.name,
                            source_id=str(msg_id) if msg_id is not None else None,
                            source=source_str,
                            seq=int(rowid),
                            agent_id="opencode",
                            session_id=str(sess_id) if sess_id is not None else None,
                        )
            except sqlite3.Error:
                continue
