"""Devin CLI adapter — reads ``sessions.db`` (read-only).

Locations checked (first hit wins per layout):
  - ``%APPDATA%\\devin\\cli\\sessions.db``          (Windows)
  - ``~/.local/share/devin/cli/sessions.db``      (Linux XDG)
  - ``~/.config/devin/cli/sessions.db``
  - ``~/Library/Application Support/devin/cli/sessions.db``  (macOS)

Storage model (verified on a live install):
  - ``sessions(id, main_chain_id, ...)``: ``main_chain_id`` is the *head*
    ``node_id`` of the main conversation chain.
  - ``message_nodes(session_id, node_id, parent_node_id, chat_message,
    created_at)``: nodes form **multiple independent chains per session**
    (each chain's root has ``parent_node_id`` NULL). The main chain is the
    ancestor path of ``main_chain_id``; every other chain is a subagent
    (``subagent_heads``) or detached branch.

Human-message rule (hard):
  * only nodes on the **main chain** count — subagent chains contain the
    lead agent's handoffs to subagents (``"This is your first handoff..."``)
    which are also ``role=user`` + ``is_user_input``, i.e. they look like
    human input but are machine-generated;
  * within the main chain, ``role=user`` counts **only** when
    ``chat_message.metadata.is_user_input`` is true — plain ``role=user``
    without the flag are auto-injected "continue" messages after
    compaction/timeout;
  * ``role=assistant`` main-chain nodes = AI replies; ``system``/``tool``
    are skipped.

Sanity check on the reference machine: main-chain ``is_user_input`` user
messages ≈ 61 vs ``prompt_history`` non-shell rows = 39 (same ballpark;
history only stores prompt-box entries, not mid-session replies).

``transcripts/*.json`` (ATIF) mirrors the same sessions — we deliberately
do NOT read it, sessions.db is authoritative and avoids double counting.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, open_sqlite_ro, parse_ts, texts_of


def _candidate_dbs(home: Path, use_system_paths: bool) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        try:
            if p.is_file():
                rp = os.path.realpath(str(p))
                if rp not in seen:
                    seen.add(rp)
                    out.append(p)
        except OSError:
            pass

    if use_system_paths:
        appdata = os.environ.get("APPDATA")
        if appdata:
            add(Path(appdata) / "devin" / "cli" / "sessions.db")
    add(home / ".local" / "share" / "devin" / "cli" / "sessions.db")
    add(home / ".config" / "devin" / "cli" / "sessions.db")
    add(home / "Library" / "Application Support" / "devin" / "cli" / "sessions.db")
    # Windows layout under an explicit home (tests / portable installs)
    add(home / "AppData" / "Roaming" / "devin" / "cli" / "sessions.db")
    return out


class DevinAdapter:
    name = "devin"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.use_system_paths = home is None
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]
        self._dbs = _candidate_dbs(self.home, self.use_system_paths)
        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() in (".db", ".sqlite"):
                self._dbs.append(ep)
            elif ep.is_dir():
                cand = ep / "sessions.db"
                if cand.is_file():
                    self._dbs.append(cand)
        self.db_path = str(self._dbs[0]) if self._dbs else None

    def available(self) -> bool:
        return bool(self._dbs)

    @staticmethod
    def _main_chain(cur, session_id, main_chain_id) -> set:
        """main chain 的 node_id 集合：从 main_chain_id 沿 parent 链回溯。

        ``main_chain_id`` 失效（被清理/缺列）时退回包含最小 node_id 的链——
        那是会话的根链（system prompt 起点），同样不含 subagent 支链。
        """
        parents = {}
        for nid, par in cur.execute(
                "SELECT node_id, parent_node_id FROM message_nodes "
                "WHERE session_id=?", (session_id,)):
            parents[nid] = par
        if not parents:
            return set()
        head = main_chain_id if main_chain_id in parents else min(parents)
        chain = set()
        cur_node = head
        while cur_node is not None and cur_node in parents and cur_node not in chain:
            chain.add(cur_node)
            cur_node = parents[cur_node]
        return chain

    def iter_records(self) -> Iterator[Rec]:
        for db in self._dbs:
            source_str = str(db)
            try:
                with open_sqlite_ro(source_str) as conn:
                    cur = conn.cursor()
                    tables = {r[0] for r in cur.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                    if not {"sessions", "message_nodes"}.issubset(tables):
                        continue
                    main_heads = {}
                    try:
                        for sid, mc in cur.execute(
                                "SELECT id, main_chain_id FROM sessions"):
                            main_heads[sid] = mc
                    except sqlite3.Error:
                        pass
                    sessions = [r[0] for r in cur.execute(
                        "SELECT DISTINCT session_id FROM message_nodes")]
                    for sid in sessions:
                        chain = self._main_chain(cur, sid, main_heads.get(sid))
                        if not chain:
                            continue
                        # 不用 node_id IN (?,?,...)：大会话的链可超 SQLite
                        # 变量上限（默认 999）。整条链按 session 拉出来，
                        # 在 Python 里过滤 main-chain 节点。
                        for nid, cm, row_ts in cur.execute(
                                "SELECT node_id, chat_message, created_at "
                                "FROM message_nodes WHERE session_id=? "
                                "ORDER BY node_id", (sid,)):
                            if nid not in chain:
                                continue
                            try:
                                o = json.loads(cm) if isinstance(cm, str) else {}
                            except json.JSONDecodeError:
                                continue
                            if not isinstance(o, dict):
                                continue
                            role = o.get("role")
                            if role not in ("user", "assistant"):
                                continue
                            meta = o.get("metadata") or {}
                            if role == "user" and not meta.get("is_user_input"):
                                continue
                            text = clean_text(texts_of(o.get("content")))
                            if not text:
                                continue
                            if role == "user" and is_system(text):
                                continue
                            t = parse_ts(row_ts or meta.get("created_at"))
                            if t is None:
                                continue
                            yield Rec(
                                ts=t,
                                role=role,
                                text=text,
                                platform=self.name,
                                source_id=str(o.get("message_id") or
                                              "%s:%s" % (sid, nid)),
                                source=source_str,
                                seq=int(nid),
                                agent_id="devin",
                                session_id=str(sid) if sid else None,
                            )
            except sqlite3.Error:
                continue
