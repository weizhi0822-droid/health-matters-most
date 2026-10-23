# -*- coding: utf-8 -*-
"""Cursor 适配器（实验 / 尽力而为）：读 Cursor 的 VSCode 风格 SQLite。

Cursor 把对话存在 `state.vscdb` 的 `ItemTable` 里，键名随版本变化
（如 aiService.prompts / ...aichat.chatdata / composer.composerData）。
不同版本结构差异很大，这里只做「能读多少读多少」：
  - 扫描 ~/.cursor 与 ~/.config/Cursor 下的 state.vscdb（只读打开）
  - 解析 ItemTable 中含 prompt/chat/composer/aichat 的键
  - 递归找带 role/type + text + 时间戳的节点；**无时间戳的记录跳过**（不污染按天统计）

⚠️ Cursor 各版本格式不稳，本适配器可能读不到或读不全，属正常。
"""
import glob
import json
import os
import sqlite3

from .base import Adapter, Rec, home_dir, open_sqlite_ro, parse_ts, texts_of


class CursorAdapter(Adapter):
    platform = "cursor"

    def __init__(self, home=None):
        h = home or home_dir()
        self.dirs = [os.path.join(h, ".cursor"),
                     os.path.join(h, ".config", "Cursor")]

    def available(self):
        return any(os.path.isdir(d) for d in self.dirs)

    def _dbs(self):
        for d in self.dirs:
            if os.path.isdir(d):
                for f in glob.glob(os.path.join(d, "**", "state.vscdb"), recursive=True):
                    yield f

    def iter_records(self):
        for db in self._dbs():
            try:
                # 阶段4e（Gemini must-fix-2）：走 open_sqlite_ro ——
                # ``?mode=ro&immutable=1`` 优先，不在源目录写 -wal/-shm/
                # -journal；WAL 活跃库退到 copy-到-temp 读副本，不被锁卡死。
                with open_sqlite_ro(db) as con:
                    rows = con.execute(
                        "SELECT key, value FROM ItemTable").fetchall()
            except sqlite3.Error:
                continue
            for key, val in rows:
                k = (key or "").lower()
                if not any(w in k for w in ("prompt", "chat", "composer", "aichat")):
                    continue
                for rec in self._parse(val):
                    yield rec

    def _parse(self, val):
        if isinstance(val, (bytes, bytearray)):
            val = val.decode("utf-8", "replace")
        try:
            o = json.loads(val)
        except (ValueError, TypeError):
            return
        stack = [o]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(x)
                continue
            if not isinstance(x, dict):
                continue
            r = str(x.get("type") or x.get("role") or "").lower()
            role = ("user" if r in ("user", "human")
                    else "assistant" if r in ("ai", "assistant", "bot", "gemini", "model") else None)
            text = x.get("text") or x.get("message") or ""
            if isinstance(text, list):
                text = texts_of(text)
            ts = parse_ts(x.get("timestamp") or x.get("createdAt") or x.get("time"))
            if role and isinstance(text, str) and text and ts:
                yield Rec(ts, role, text, self.platform)
            for v in x.values():
                if isinstance(v, (list, dict)):
                    stack.append(v)
