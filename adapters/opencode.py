"""OpenCode local SQLite session adapter.

Reads read-only session transcripts from:
  - ~/.local/share/opencode/opencode.db
  - $XDG_DATA_HOME/opencode/opencode.db (when set)

Two schema generations are supported:
  * old: ``message(id, session_id, time_created, data)`` + ``part(message_id, data)``
  * new: ``session_message(id, session_id, type, seq, time_created, time_updated, data)``
    where ``type`` is user/assistant/system/idle/compaction/model-switched.
    user text = ``data.text`` (or ``data.metadata.displayText``);
    assistant text = ``data.content`` list (may be empty when finish=error → skipped).

Uses adapters.base.open_sqlite_ro so WAL-mode live databases are never modified or locked.

Subclasses can override ``_candidate_dbs`` to read the same schemas from a
different product's db (e.g. ZCode's ``~/.zcode/cli/db/db.sqlite`` — old schema).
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
    agent_label = name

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
                    if "message" in tables:
                        yield from self._iter_old_schema(cur, tables, source_str)
                    elif "session_message" in tables:
                        yield from self._iter_session_message(cur, source_str)
            except sqlite3.Error:
                continue

    # ---------------------------------------------------------- new schema
    def _iter_session_message(self, cur, source_str: str) -> Iterator[Rec]:
        cols = {r[1] for r in cur.execute("PRAGMA table_info(session_message)")}
        if "data" not in cols:
            return
        ts_col = "time_created" if "time_created" in cols else "NULL"
        seq_col = "seq" if "seq" in cols else "rowid"
        query = (f"SELECT rowid, id, session_id, type, {seq_col}, {ts_col}, data "
                 "FROM session_message ORDER BY time_created, seq")
        for rowid, msg_id, sess_id, mtype, seq, raw_ts, raw_data in cur.execute(query):
            if mtype not in ("user", "assistant"):
                # system / idle / compaction / model-switched 都不是对话消息
                continue
            try:
                obj = json.loads(raw_data) if isinstance(raw_data, str) else {}
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue

            if mtype == "user":
                raw_text = obj.get("text")
                if not raw_text:
                    meta = obj.get("metadata") or {}
                    raw_text = meta.get("displayText")
                role = "user"
            else:
                raw_text = texts_of(obj.get("content"))
                role = "assistant"

            text = clean_text(raw_text or "")
            # finish=error 的 assistant 消息 content 为空 → 跳过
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
                seq=int(seq if seq is not None else rowid),
                agent_id=self.agent_label,
                session_id=str(sess_id) if sess_id is not None else None,
            )

    # ---------------------------------------------------------- old schema
    def _iter_old_schema(self, cur, tables, source_str: str) -> Iterator[Rec]:
        msg_cols = {r[1] for r in cur.execute("PRAGMA table_info(message)")}
        if "data" not in msg_cols:
            return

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
                        p_meta = p_obj.get("metadata") or {}
                        # zcode: synthetic / model-only parts 不是真人正文
                        if (p_obj.get("synthetic") or p_meta.get("runtimeMessage")
                                or p_meta.get("visibility") == "model-only"):
                            continue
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

            # ZCode 派生 schema：role=user 的消息里有大量运行时注入
            # （环境快照 / skills 列表 / 日期 / 模型元信息），不是人敲的字。
            # 判据：semantics.origin == "agent_runtime"（real_user 才是真人），
            # 或 metadata.runtimeMessage / visibility=model-only。
            sem = obj.get("semantics") or {}
            meta = obj.get("metadata") or {}
            if role == "user" and (
                    sem.get("origin") == "agent_runtime"
                    or meta.get("runtimeMessage")
                    or meta.get("visibility") == "model-only"):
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
                agent_id=self.agent_label,
                session_id=str(sess_id) if sess_id is not None else None,
            )
