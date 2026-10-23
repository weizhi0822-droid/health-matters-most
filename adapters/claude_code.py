# -*- coding: utf-8 -*-
"""Claude Code 适配器（实验）：读 <home>/.claude/projects/**/*.jsonl。

Claude Code 每行一条 JSON，形如：
  {"type":"user"/"assistant","message":{"role":...,"content":[{"type":"text","text":...}]},
   "timestamp":"...","isSidechain":false,...}
"""
import glob
import json
import os

from .base import Adapter, Rec, home_dir, is_system, parse_ts, read_lines, texts_of


class ClaudeCodeAdapter(Adapter):
    platform = "claude-code"

    def __init__(self, home=None):
        self.dir = os.path.join(home or home_dir(), ".claude", "projects")

    def available(self):
        return os.path.isdir(self.dir)

    def iter_records(self):
        for f in glob.glob(os.path.join(self.dir, "**", "*.jsonl"), recursive=True):
            for ln in read_lines(f):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    o = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(o, dict) or o.get("isSidechain"):
                    continue
                m = o.get("message") or {}
                role = m.get("role") or o.get("type")
                if role not in ("user", "assistant"):
                    continue
                text = texts_of(m.get("content"))
                if not text or is_system(text):
                    continue
                t = parse_ts(o.get("timestamp"))
                if t is None:
                    continue
                yield Rec(t, role, text, self.platform)
