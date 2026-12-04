"""Tencent WorkBuddy / CodeBuddy adapter — read-only.

Reads ``~/.workbuddy/projects/*/<uuid>.jsonl`` and the same layout under
``~/.codebuddy/projects`` (platform name differs by root so the two tools
stay distinguishable; ``*.file-rollback.ndjson`` and ``*.meta.json`` are
ignored by extension).

Line schema:
  {"type":"message","role":"user"|"assistant","timestamp":ms,
   "content":[{"type":"input_text"|"output_text","text":..}],"sessionId":..,
   "id":..,"parentId":..}

Other line types (``reasoning`` / ``function_call`` /
``function_call_result`` / ``file-history-snapshot`` / ``ai-title``) are
skipped.

Human rule: user text usually starts with one or more
``<system-reminder ...>...</system-reminder>`` blocks (IDE context the
harness injects). Those are stripped; if nothing human remains, the record
is skipped — an all-reminder "user" line is not a typed prompt.
"""

from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, parse_ts, texts_of

_REMINDER_RE = re.compile(
    r"<system-reminder\b[^>]*>.*?</system-reminder>", re.DOTALL | re.IGNORECASE)

# 29/44 条真人输入被包成 <user_query>...</user_query>——剥掉标签留正文，
# 不然报告的「原声」片段里全是标签
_USER_QUERY_RE = re.compile(
    r"^\s*<user_query>(.*?)</user_query>\s*$", re.DOTALL | re.IGNORECASE)

_ROOTS = (
    (".workbuddy", "workbuddy"),
    (".codebuddy", "codebuddy"),
)


class WorkBuddyAdapter:
    name = "workbuddy"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    def _files(self) -> list[tuple[str, str]]:
        """[(path, platform)] — platform 按根目录区分。"""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()

        def add(f: str, plat: str) -> None:
            try:
                rp = os.path.realpath(f)
            except OSError:
                rp = f
            if rp not in seen:
                seen.add(rp)
                out.append((f, plat))

        for root, plat in _ROOTS:
            base = self.home / root / "projects"
            if base.is_dir():
                for f in sorted(base.glob("*/*.jsonl")):
                    if "file-rollback" in f.name:
                        continue
                    add(str(f), plat)
        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() == ".jsonl":
                add(str(ep), self.name)
            elif ep.is_dir():
                for f in sorted(ep.glob("**/*.jsonl")):
                    add(str(f), self.name)
        return out

    def available(self) -> bool:
        return bool(self._files())

    def iter_records(self) -> Iterator[Rec]:
        for f, plat in self._files():
            try:
                lines = open(f, encoding="utf-8", errors="replace").read().splitlines()
            except OSError:
                continue
            for seq, ln in enumerate(lines, start=1):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    o = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if not isinstance(o, dict) or o.get("type") != "message":
                    continue
                role = o.get("role")
                if role not in ("user", "assistant"):
                    continue
                text = clean_text(texts_of(o.get("content")))
                if role == "user":
                    text = clean_text(_REMINDER_RE.sub(" ", text))
                    m = _USER_QUERY_RE.match(text)
                    if m:
                        text = clean_text(m.group(1))
                    # <cb_summary>/<conversation_history_summary> 等机器压缩
                    # 摘要由 is_system 的前缀表挡掉（adapters/base.py）
                    if not text or is_system(text):
                        continue
                if not text:
                    continue
                t = parse_ts(o.get("timestamp"))
                if t is None:
                    continue
                yield Rec(
                    ts=t,
                    role=role,
                    text=text,
                    platform=plat,
                    source_id=str(o.get("id") or "%s:%d" % (
                        os.path.basename(f), seq)),
                    source=f,
                    seq=seq,
                    agent_id=plat,
                    session_id=str(o.get("sessionId") or
                                   os.path.splitext(os.path.basename(f))[0]),
                )
