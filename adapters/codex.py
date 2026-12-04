# -*- coding: utf-8 -*-
"""Codex CLI 适配器（实验）。

Rollout JSONL 落点（都试，按 realpath 去重）：
  * ``~/.codex/sessions/**/*.jsonl``
  * ``~/.codex/archived_sessions/**/*.jsonl``
  * 新版状态库 ``~/.codex/state_*.sqlite`` 的 ``threads.rollout_path``
    （threads 表在无数据时为空，此时仅靠 sessions 目录）

Rollout 每行一条 JSON，常见两类：
  {"timestamp":"...","type":"event_msg","payload":{"type":"user_message","message":"..."}}
  {"timestamp":"...","type":"response_item","payload":{"type":"message","role":"assistant",
      "content":[{"type":"output_text","text":"..."}]}}
不同版本字段略有差异，本适配器按「event_msg 取用户输入 + response_item 取助手消息」处理。
"""
import glob
import json
import os

from .base import Adapter, Rec, home_dir, open_sqlite_ro, parse_ts, read_lines, texts_of


class CodexAdapter(Adapter):
    platform = "codex"

    def __init__(self, home=None):
        self.home = home or home_dir()
        self.dir = os.path.join(self.home, ".codex", "sessions")

    def _candidate_files(self):
        files = []
        seen = set()

        def add(f):
            try:
                rp = os.path.realpath(f)
            except OSError:
                rp = f
            if rp not in seen:
                seen.add(rp)
                files.append(f)

        base = os.path.join(self.home, ".codex")
        for sub in ("sessions", "archived_sessions"):
            for f in glob.glob(os.path.join(base, sub, "**", "*.jsonl"),
                               recursive=True):
                add(f)

        # 新版状态库：threads.rollout_path 指向每个会话的 rollout 文件
        for db in glob.glob(os.path.join(base, "state_*.sqlite")):
            try:
                with open_sqlite_ro(db) as con:
                    tables = {r[0] for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                    if "threads" not in tables:
                        continue
                    cols = {r[1] for r in con.execute(
                        "PRAGMA table_info(threads)")}
                    if "rollout_path" not in cols:
                        continue
                    for (rp,) in con.execute(
                            "SELECT rollout_path FROM threads "
                            "WHERE rollout_path IS NOT NULL"):
                        if rp and os.path.isfile(rp):
                            add(rp)
            except Exception:
                continue
        return files

    def available(self):
        return bool(self._candidate_files()) or os.path.isdir(self.dir)

    def iter_records(self):
        for f in self._candidate_files():
            for ln in read_lines(f):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    o = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                t = parse_ts(o.get("timestamp"))
                if t is None:
                    continue
                typ = o.get("type")
                p = o.get("payload") or {}
                if typ == "event_msg":
                    pt = p.get("type")
                    if pt == "user_message":
                        text = p.get("message") or ""
                        if text:
                            yield Rec(t, "user", text, self.platform,
                                      source=f,
                                      agent_id="codex")
                    elif pt in ("agent_message", "assistant_message"):
                        text = p.get("message") or ""
                        if text:
                            yield Rec(t, "assistant", text, self.platform,
                                      source=f,
                                      agent_id="codex")
                elif typ == "response_item" and p.get("type") == "message":
                    role = p.get("role")
                    if role in ("user", "assistant"):
                        text = texts_of(p.get("content"))
                        if text:
                            yield Rec(t, role, text, self.platform,
                                      source_id=str(p.get("id") or "") or None,
                                      source=f,
                                      agent_id="codex")
