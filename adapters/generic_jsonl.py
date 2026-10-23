# -*- coding: utf-8 -*-
"""通用适配器：不挑工具，任何 JSONL / JSON 会话记录都能读。

设计目标是「通适」——不绑定 OpenClaw。只要你的 AI 工具把对话存成
常见的 JSONL 结构，这个适配器就能读出来：

  {"role":"user",      "content":"...", "timestamp":"..."}
  {"role":"assistant", "content":[{"type":"text","text":"..."}], "timestamp":...}
  {"message":{"role":"user","content":"..."}, "timestamp":"..."}
  {"type":"message","message":{"role":..,"content":..}, "timestamp":...}
  {"author":"user","text":"...","created_at":...}

用法：
  python3 health_matters.py --platform generic --path ~/my-chat-logs

它只读，不写，不上传。
"""
import glob
import json
import os

from .base import Adapter, Rec, home_dir, is_system, parse_ts, read_lines, texts_of

# 能识别的时间字段（按优先级）
_TS_KEYS = ("timestamp", "created_at", "create_time", "time", "ts", "date", "datetime")
# 能识别的角色字段
_ROLE_KEYS = ("role", "author", "sender", "from", "speaker")
# 能识别的文本字段
_TEXT_KEYS = ("content", "text", "message", "body", "prompt", "response")

_ROLE_MAP = {
    "user": "user", "human": "user", "me": "user", "you": "user",
    "assistant": "assistant", "ai": "assistant", "bot": "assistant",
    "model": "assistant", "gemini": "assistant", "gpt": "assistant",
    "claude": "assistant", "system": None, "tool": None, "function": None,
}


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def _normalize(o):
    """把任意一条记录标准化成 (role, text, ts_raw)；不认识的返回 (None, None, None)。"""
    if not isinstance(o, dict):
        return None, None, None

    # 常见包装层：{"message": {...}}
    inner = o.get("message")
    node = inner if isinstance(inner, dict) else o

    role_raw = _first(node, _ROLE_KEYS) or _first(o, _ROLE_KEYS)
    role = _ROLE_MAP.get(str(role_raw or "").strip().lower())
    if role is None:
        return None, None, None

    text = texts_of(_first(node, _TEXT_KEYS) or _first(o, _TEXT_KEYS) or "")
    if not isinstance(text, str) or not text.strip():
        return None, None, None

    ts = _first(o, _TS_KEYS) or _first(node, _TS_KEYS)
    return role, text, ts


class GenericAdapter(Adapter):
    """在用户指定目录里，自动识别 JSONL / JSON 会话文件。"""

    platform = "generic"

    def __init__(self, paths=None, home=None):
        if isinstance(paths, str):
            paths = [p for p in paths.split(os.pathsep) if p]
        if not paths and home is None:
            # 只在“完全没指路”时才吃 HEALTH_CHAT_PATHS；显式 --home/--path
            # 的调用不许把环境变量里的路径偷渡进来（环境污染，P0-4 复审）。
            env = os.environ.get("HEALTH_CHAT_PATHS")
            if env:
                paths = [p for p in env.split(os.pathsep) if p]
        self.paths = [os.path.expanduser(p) for p in (paths or [])]

    def available(self):
        return any(os.path.exists(p) for p in self.paths)

    def _files(self):
        for p in self.paths:
            if os.path.isfile(p):
                yield p
            elif os.path.isdir(p):
                for pat in ("**/*.jsonl", "**/*.json", "**/*.ndjson"):
                    yield from glob.glob(os.path.join(p, pat), recursive=True)

    def iter_records(self):
        for f in self._files():
            if f.endswith((".jsonl", ".ndjson")):
                for seq, ln in enumerate(read_lines(f)):
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        o = json.loads(ln)
                    except ValueError:
                        continue
                    role, text, ts_raw = _normalize(o)
                    if role is None:
                        continue
                    if role == "user" and is_system(text):
                        continue
                    t = parse_ts(ts_raw)
                    if t is None:
                        continue
                    mid = (o.get("id") or o.get("messageId")
                           or o.get("message_id") or o.get("mid"))
                    yield Rec(t, role, text, self.platform,
                              source_id=str(mid) if mid else None,
                              source=f, seq=seq,
                              session_id=os.path.splitext(
                                  os.path.basename(f))[0] or None)
            else:
                # .json：可能是数组，也可能是 {"messages":[...]}
                try:
                    o = json.load(open(f, encoding="utf-8", errors="replace"))
                except (OSError, ValueError):
                    continue
                if isinstance(o, dict):
                    o = (o.get("messages") or o.get("history")
                         or o.get("conversation") or o.get("data") or [])
                if not isinstance(o, list):
                    continue
                for seq, item in enumerate(o):
                    role, text, ts_raw = _normalize(item)
                    if role is None:
                        continue
                    if role == "user" and is_system(text):
                        continue
                    t = parse_ts(ts_raw)
                    if t is None:
                        continue
                    mid = (item.get("id") or item.get("messageId")
                           or item.get("message_id") or item.get("mid")
                           if isinstance(item, dict) else None)
                    yield Rec(t, role, text, self.platform,
                              source_id=str(mid) if mid else None,
                              source=f, seq=seq,
                              session_id=os.path.splitext(
                                  os.path.basename(f))[0] or None)
