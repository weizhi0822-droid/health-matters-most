# -*- coding: utf-8 -*-
"""Gemini CLI 适配器（实验）：读 <home>/.gemini 下的会话记录。

已知落点（都不存在就返回空）：
  * ``tmp/<project>/chats/*.json`` —— checkpoint 式会话快照
  * ``tmp/<project>/logs.json``   —— 用户 prompt 日志（带时间戳）
  * ``history/<project>/**.json`` —— 历史记录目录（部分版本）

``~/.gemini/antigravity*`` 属于 Antigravity（IDE / CLI），**不归 Gemini
CLI 管**——一律跳过，避免同一个对话被两个适配器各算一遍。

Gemini CLI 各版本字段漂移较大，本适配器按宽松口径解析：
role/type ∈ user|human → 人；gemini|model|assistant|bot → AI；
正文取 content/prompt/message/text/query/input；时间取
timestamp/time/created_at。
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

_TEXT_KEYS = ("prompt", "message", "text", "query", "input")
_TS_KEYS = ("timestamp", "time", "created_at", "createdAt", "ts")


def _skip(path):
    """Antigravity 目录与明显非会话文件不收。"""
    low = path.lower().replace("/", os.sep).replace("\\", os.sep)
    if "antigravity" in low:
        return True
    return False


def _text_of(m):
    """从一条消息 dict 里尽量挖出正文。"""
    if not isinstance(m, dict):
        return ""
    t = texts_of(m.get("content"))
    if t:
        return t
    for k in _TEXT_KEYS:
        v = m.get(k)
        if isinstance(v, str) and v.strip():
            return v
        if isinstance(v, (list, dict)):
            t = texts_of(v.get("content") if isinstance(v, dict) else v)
            if t:
                return t
    return ""


def _ts_of(m):
    for k in _TS_KEYS:
        t = parse_ts(m.get(k))
        if t is not None:
            return t
    return None


class GeminiCliAdapter(Adapter):
    platform = "gemini-cli"

    def __init__(self, home=None):
        self.dir = os.path.join(home or home_dir(), ".gemini")

    def available(self):
        return os.path.isdir(self.dir)

    def _candidate_files(self):
        out = []
        # 1) tmp/<project>/chats/*.json（老落点）
        for f in glob.glob(os.path.join(self.dir, "tmp", "*", "chats", "*.json")):
            out.append(f)
        # 2) tmp/<project>/logs.json（prompt 日志）
        for f in glob.glob(os.path.join(self.dir, "tmp", "*", "logs.json")):
            out.append(f)
        # 3) history/<project>/**.json
        for f in glob.glob(os.path.join(self.dir, "history", "*", "**", "*.json"),
                           recursive=True):
            out.append(f)
        return [f for f in out if not _skip(f)]

    def _iter_file(self, f):
        try:
            raw = open(f, encoding="utf-8", errors="replace").read()
            o = json.loads(raw)
        except (OSError, ValueError):
            return
        msgs = o if isinstance(o, list) else (
            o.get("messages") or o.get("history") or o.get("entries") or [])
        if not isinstance(msgs, list):
            return
        is_prompt_log = os.path.basename(f).lower() == "logs.json"
        for seq, m in enumerate(msgs):
            if not isinstance(m, dict):
                continue
            role = _ROLE.get(str(m.get("role") or m.get("type") or "").lower())
            if role is None and is_prompt_log:
                # logs.json 是 prompt 日志：有 prompt/message 即视为人的输入
                if any(isinstance(m.get(k), str) and m.get(k).strip()
                       for k in ("prompt", "message", "text", "query", "input")):
                    role = "user"
            if role is None:
                continue
            text = _text_of(m)
            if not text:
                continue
            t = _ts_of(m)
            if t is None:
                continue
            yield Rec(t, role, text, self.platform,
                      source_id=str(m.get("id") or m.get("messageId")
                                    or "%s:%d" % (os.path.basename(f), seq)),
                      source=f, seq=seq,
                      agent_id="gemini-cli")

    def iter_records(self):
        for f in self._candidate_files():
            yield from self._iter_file(f)
