"""DeepSeek desktop harness (DSH) adapter — read-only.

Reads ``~/.dsh/sessions/*/*/session.v4.jsonl.zstd`` — zstd-compressed JSONL.

Line schema (v4):
  {"type":"user/message","seq":..,"time":ms,"data":{"content":[{"type":"text",
    "text":..}],"source":{"kind":"user",...},"id":..}}
  {"type":"assistant/message","time":ms,"data":{"message":{"role":"assistant",
    "content":[{"type":"reasoning",..},{"type":"text",..},{"type":"tool-call",..}]}}}

Rules:
  * ``user/message`` counts only when ``data.source.kind == "user"`` —
    anything else (e.g. agent inbox splices) is machine-side, not the human;
  * assistant content keeps only ``type=="text"`` parts — ``reasoning`` and
    ``tool-call`` are skipped;
  * ``tool/call`` / ``tool/result`` / ``step/*`` / ``turn/*`` / ``job/*``
    event lines are skipped.

Requires ``zstandard`` (optional dependency). When missing, ``iter_records``
raises so the failure shows up in ``collect.errors`` instead of silently 0.
"""

from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, parse_ts, texts_of

# 飞书投递封套里的引用块：``[Replying to: "...quoted..."]\n\n`` 是被回复的
# 原文，不是人这次敲的字（``[message_id:]`` 行与 ``ou_xxx:`` 前缀由
# ``clean_text`` 剥掉，这里处理剩下的引用段）。
_REPLY_QUOTE_RE = re.compile(
    r'^\s*\[Replying to:\s*"(?:\\.|[^"\\])*"\]\s*', re.DOTALL)


class DeepSeekAdapter:
    name = "deepseek"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    def _files(self) -> list[str]:
        files = glob.glob(
            str(self.home / ".dsh" / "sessions" / "*" / "*" /
                "session.v4.jsonl.zstd"))
        for ep in self.extra_paths:
            if ep.is_file():
                files.append(str(ep))
            elif ep.is_dir():
                files.extend(glob.glob(
                    str(ep / "**" / "session.v4.jsonl.zstd"), recursive=True))
        seen, out = set(), []
        for f in files:
            try:
                rp = os.path.realpath(f)
            except OSError:
                rp = f
            if rp not in seen:
                seen.add(rp)
                out.append(f)
        return out

    def available(self) -> bool:
        return bool(self._files())

    def iter_records(self) -> Iterator[Rec]:
        try:
            import zstandard
        except ImportError as e:
            raise RuntimeError(
                "deepseek 适配器需要 zstandard 才能解压 session.v4.jsonl.zstd") from e
        dctx = zstandard.ZstdDecompressor()
        for f in self._files():
            session_id = os.path.basename(os.path.dirname(f))
            try:
                with open(f, "rb") as fh:
                    with dctx.stream_reader(fh) as reader:
                        data = reader.read()
            except (OSError, zstandard.ZstdError):
                continue
            for ln in data.decode("utf-8", "replace").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    o = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if not isinstance(o, dict):
                    continue
                typ = o.get("type")
                d = o.get("data") or {}
                if typ == "user/message":
                    if (d.get("source") or {}).get("kind") != "user":
                        continue
                    role = "user"
                    text = clean_text(texts_of(d.get("content")))
                    # [Replying to: "..."] 引用段不是新敲的字
                    text = clean_text(_REPLY_QUOTE_RE.sub("", text))
                elif typ == "assistant/message":
                    role = "assistant"
                    msg = d.get("message") or {}
                    parts = [p for p in (msg.get("content") or [])
                             if isinstance(p, dict) and p.get("type") == "text"]
                    text = clean_text(texts_of(parts))
                else:
                    continue
                if not text:
                    continue
                if role == "user" and is_system(text):
                    continue
                t = parse_ts(o.get("time"))
                if t is None:
                    continue
                yield Rec(
                    ts=t,
                    role=role,
                    text=text,
                    platform=self.name,
                    source_id=str(d.get("id") or "%s:%s" % (
                        session_id, o.get("seq"))),
                    source=f,
                    seq=o.get("seq") if isinstance(o.get("seq"), int) else None,
                    agent_id="deepseek",
                    session_id=session_id,
                )
