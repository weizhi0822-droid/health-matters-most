# -*- coding: utf-8 -*-
"""Gemini CLI 适配器（实验）：读 <home>/.gemini/**/chats/*.json。

Gemini CLI 把每个会话存成一个 JSON，可能形如：
  {"messages":[{"type":"user"/"gemini","content":[{"text":"..."}],"timestamp":"..."}]}
  或直接是一个 message 数组。字段随版本变化，按「user / (gemini|model)」映射。
"""
import glob
import json
import os

from .base import Adapter, Rec, home_dir, parse_ts, texts_of


def _lines(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return []


_ROLE = {"user": "user", "human": "user", "gemini": "assistant", "model": "assistant",
         "assistant": "assistant", "bot": "assistant"}


class GeminiCliAdapter(Adapter):
    platform = "gemini-cli"

    def __init__(self, home=None):
        self.dir = os.path.join(home or home_dir(), ".gemini")

    def available(self):
        return os.path.isdir(self.dir)

    def iter_records(self):
        for f in glob.glob(os.path.join(self.dir, "**", "*.json"), recursive=True):
            base = os.path.basename(f).lower()
            low = f.lower()
            if "chat" not in low and "session" not in low and "history" not in low:
                continue
            try:
                raw = open(f, encoding="utf-8", errors="replace").read()
                o = json.loads(raw)
            except (OSError, ValueError):
                continue
            msgs = o if isinstance(o, list) else (o.get("messages") or o.get("history") or [])
            if not isinstance(msgs, list):
                continue
            for m in msgs:
                if not isinstance(m, dict):
                    continue
                role = _ROLE.get(str(m.get("role") or m.get("type") or "").lower())
                if role is None:
                    continue
                text = texts_of(m.get("content")) or (m.get("text") if isinstance(m.get("text"), str) else "")
                if not text:
                    continue
                t = parse_ts(m.get("timestamp") or m.get("time") or m.get("created_at"))
                if t is None:
                    continue
                yield Rec(t, role, text, self.platform)
