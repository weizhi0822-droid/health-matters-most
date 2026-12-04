"""Qoder adapter — read-only.

Reads ``~/.qoder/projects/*/*.jsonl`` (Claude-Code-like schema).

Line schema:
  {"type":"user","uuid":..,"timestamp":iso,"message":{"role":"user",
    "content":[...]},"origin":{"kind":"human"},"humanInput":{"text":..},
   "sessionId":..,"isSidechain":false}
  {"type":"assistant","timestamp":iso,"message":{"role":"assistant",
    "content":[...]}}

Other line types (``attachment`` / ``runtime-config`` / ``active-leaf`` /
``workspace-directories`` / ``last-prompt``) are skipped.

Human rule: ``type=="user"`` alone is NOT enough — the same ``user`` type
also carries tool_result lines and skill-content injections. Only lines
with ``origin.kind == "human"`` are typed prompts; ``humanInput.text`` is
the cleanest source of the typed text (falls back to message.content).
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, parse_ts, texts_of


class QoderAdapter:
    name = "qoder"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    def _files(self) -> list[str]:
        files = glob.glob(
            str(self.home / ".qoder" / "projects" / "*" / "*.jsonl"))
        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() == ".jsonl":
                files.append(str(ep))
            elif ep.is_dir():
                files.extend(glob.glob(str(ep / "**" / "*.jsonl"),
                                       recursive=True))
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
        for f in self._files():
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
                if not isinstance(o, dict):
                    continue
                typ = o.get("type")
                if o.get("isSidechain"):
                    continue
                m = o.get("message") or {}
                if typ == "user":
                    if (o.get("origin") or {}).get("kind") != "human":
                        continue
                    role = "user"
                    hi = o.get("humanInput") or {}
                    text = clean_text(hi.get("text") or
                                      texts_of(m.get("content")))
                elif typ == "assistant":
                    role = "assistant"
                    text = clean_text(texts_of(m.get("content")))
                else:
                    continue
                if not text:
                    continue
                if role == "user" and is_system(text):
                    continue
                t = parse_ts(o.get("timestamp"))
                if t is None:
                    continue
                yield Rec(
                    ts=t,
                    role=role,
                    text=text,
                    platform=self.name,
                    source_id=str(o.get("uuid") or "%s:%d" % (
                        os.path.basename(f), seq)),
                    source=f,
                    seq=seq,
                    agent_id="qoder",
                    session_id=str(o.get("sessionId") or
                                   os.path.splitext(os.path.basename(f))[0]),
                )
