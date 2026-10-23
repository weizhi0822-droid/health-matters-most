# -*- coding: utf-8 -*-
"""Codex CLI 适配器（实验）：读 <home>/.codex/sessions/**/*.jsonl。

Codex rollout 每行一条 JSON，常见两类：
  {"timestamp":"...","type":"event_msg","payload":{"type":"user_message","message":"..."}}
  {"timestamp":"...","type":"response_item","payload":{"type":"message","role":"assistant",
      "content":[{"type":"output_text","text":"..."}]}}
不同版本字段略有差异，本适配器按「event_msg 取用户输入 + response_item 取助手消息」处理。
"""
import glob
import json
import os

from .base import Adapter, Rec, home_dir, parse_ts, read_lines, texts_of


class CodexAdapter(Adapter):
    platform = "codex"

    def __init__(self, home=None):
        self.dir = os.path.join(home or home_dir(), ".codex", "sessions")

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
                            yield Rec(t, "user", text, self.platform)
                    elif pt in ("agent_message", "assistant_message"):
                        text = p.get("message") or ""
                        if text:
                            yield Rec(t, "assistant", text, self.platform)
                elif typ == "response_item" and p.get("type") == "message":
                    role = p.get("role")
                    if role in ("user", "assistant"):
                        text = texts_of(p.get("content"))
                        if text:
                            yield Rec(t, role, text, self.platform)
