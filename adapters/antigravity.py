"""Google Antigravity (IDE & CLI) local session adapter — read-only.

Best-fidelity sources, in order:

1. ``~/.gemini/antigravity/brain/<conv-id>/.system_generated/logs/transcript.jsonl``
   ``~/.gemini/antigravity-cli/brain/<conv-id>/...`` (same layout)
      Step-level JSONL: ``{"step_index":N,"source","type","created_at",
      "content","thinking"}``.
      * ``source=USER_EXPLICIT & type=USER_INPUT`` → human; the typed text
        lives inside ``<USER_REQUEST>...</USER_REQUEST>`` (the rest of the
        content is harness-injected metadata like ADDITIONAL_METADATA /
        USER_SETTINGS_CHANGE, stripped).
      * ``source=MODEL & type=PLANNER_RESPONSE`` with ``content`` → AI
        (``thinking`` is not counted — it is not text shown to the user).
      * ``MODEL/GENERIC`` = tool-run records, ``SYSTEM/*`` = harness
        notices — skipped.
      ``transcript_full.jsonl`` is a superset (adds thinking); read only when
      ``transcript.jsonl`` is absent. ``chunks/`` mirrors the same data —
      never read it, that would double-count.

2. ``conversation_summaries.db`` → ``conversations_fts`` (fallback for
   conversations that have no brain transcript dir). ``user_body`` /
   ``agent_body`` are per-chunk concatenations of user/agent step texts;
   ``user_step_byte_offsets`` / ``agent_step_byte_offsets`` (JSON
   ``[[step,byte_offset],...]``) mark where each message begins, so the
   bodies can be split back into per-message records.
   COARSE TIMESTAMPS: the fts rows carry no per-message times — user
   records get ``conversation_summaries.last_user_input_time``, agent
   records get ``last_modified_time``. Counting/chars are accurate;
   intra-conversation ordering within a chunk is synthetic (stable sort
   by step index).

``~/.gemini/antigravity-ide`` and ``-backup`` remain intentionally skipped
(upgraded installs mirror the same conversations — counting them would
triple-count).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Iterator, Optional

from .base import Rec, clean_text, is_system, open_sqlite_ro, parse_ts, read_lines, texts_of

_BRAIN_ROOTS = ("antigravity-cli", "antigravity")

_USER_REQUEST_RE = re.compile(
    r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL | re.IGNORECASE)
# 兜底：去掉已知的注入块（就算 USER_REQUEST 标签缺失也不把元数据当人话）
_INJECTED_BLOCK_RE = re.compile(
    r"<(ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_[A-Z_]+|"
    r"ENVIRONMENT_[A-Z_]+)>.*?</\1>", re.DOTALL | re.IGNORECASE)


def _user_text(content: str) -> str:
    m = _USER_REQUEST_RE.search(content or "")
    if m:
        return clean_text(m.group(1))
    return clean_text(_INJECTED_BLOCK_RE.sub(" ", content or ""))


def _split_body(body: str, offsets) -> list:
    """按 ``[[step, byte_offset],...]`` 把拼接正文切回逐条消息（utf-8 字节）。"""
    if not body:
        return []
    try:
        offs = json.loads(offsets) if isinstance(offsets, (str, bytes)) else None
    except (ValueError, TypeError):
        offs = None
    data = body.encode("utf-8", "replace")
    if not isinstance(offs, list) or not offs:
        return [body]
    cuts = []
    for ent in offs:
        try:
            step, off = int(ent[0]), int(ent[1])
            cuts.append((step, off))
        except (TypeError, ValueError, IndexError):
            continue
    cuts.sort(key=lambda x: x[1])
    out = []
    for i, (_step, off) in enumerate(cuts):
        end = cuts[i + 1][1] if i + 1 < len(cuts) else len(data)
        if 0 <= off < end <= len(data):
            piece = data[off:end].decode("utf-8", "replace").strip()
            if piece:
                out.append(piece)
    return out or [body]


class AntigravityAdapter:
    name = "antigravity"
    platform = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        self.home = Path(home).expanduser() if home else Path.home()
        self.extra_paths = [Path(p).expanduser() for p in (paths or [])]

    # ------------------------------------------------------------ 候选
    def _brain_files(self) -> list[Path]:
        files: list[Path] = []
        seen_real: set[str] = set()

        def add_file(p: Path) -> None:
            if not p.is_file():
                return
            rp = os.path.realpath(p)
            if rp not in seen_real:
                seen_real.add(rp)
                files.append(p)

        for app in _BRAIN_ROOTS:
            root = self.home / ".gemini" / app / "brain"
            if root.is_dir():
                for conv in sorted(root.iterdir()):
                    logdir = conv / ".system_generated" / "logs"
                    main = logdir / "transcript.jsonl"
                    full = logdir / "transcript_full.jsonl"
                    # transcript_full 是 transcript 的超集，只能取其一
                    if main.is_file():
                        add_file(main)
                    elif full.is_file():
                        add_file(full)
        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() == ".jsonl":
                add_file(ep)
            elif ep.is_dir():
                for p in sorted(ep.glob("**/transcript*.jsonl")):
                    if "chunks" in p.parts:
                        continue
                    add_file(p)
        return files

    def _summary_dbs(self) -> list[Path]:
        dbs = []
        for app in _BRAIN_ROOTS:
            p = self.home / ".gemini" / app / "conversation_summaries.db"
            if p.is_file():
                dbs.append(p)
        return dbs

    def available(self) -> bool:
        return bool(self._brain_files() or self._summary_dbs() or
                    (self.home / ".gemini" / "antigravity-cli" /
                     "history.jsonl").is_file())

    # ------------------------------------------------------------ 主入口
    def iter_records(self) -> Iterator[Rec]:
        covered = set()
        for fpath in self._brain_files():
            parts = fpath.parts
            session_id = None
            if "brain" in parts:
                idx = parts.index("brain")
                if idx + 1 < len(parts):
                    session_id = parts[idx + 1]
            if session_id:
                covered.add(session_id)
            yield from self._iter_brain(fpath, session_id)

        # fts 兜底：只补 brain 覆盖不到的会话，避免双计
        for db in self._summary_dbs():
            yield from self._iter_fts(db, covered)

        if not covered and not self._summary_dbs():
            hist = self.home / ".gemini" / "antigravity-cli" / "history.jsonl"
            if hist.is_file():
                yield from self._iter_history(hist)

    # ------------------------------------------------------------ brain
    def _iter_brain(self, fpath: Path, session_id) -> Iterator[Rec]:
        source_str = str(fpath)
        for seq, raw_line in enumerate(read_lines(source_str), start=1):
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue

            source = str(obj.get("source") or "").upper()
            typ = str(obj.get("type") or "").upper()
            if source == "USER_EXPLICIT" and typ == "USER_INPUT":
                role = "user"
                text = _user_text(obj.get("content") or "")
            elif source == "MODEL" and typ == "PLANNER_RESPONSE":
                role = "assistant"
                text = clean_text(obj.get("content") or "")
            elif "role" in obj or "author" in obj or "prompt" in obj:
                # 旧版/其它布局：role/author/prompt 风格
                role_raw = str(obj.get("role") or obj.get("author") or
                               "").lower()
                if role_raw in {"user", "human", "user_message"}:
                    role = "user"
                elif role_raw in {"assistant", "model", "agent",
                                  "assistant_message"}:
                    role = "assistant"
                elif "prompt" in obj and not role_raw:
                    role = "user"
                else:
                    continue
                raw_content = (obj.get("content") or obj.get("text")
                               or obj.get("prompt"))
                text = clean_text(texts_of(raw_content))
            else:
                continue

            if not text:
                continue
            if role == "user" and is_system(text):
                continue

            ts = parse_ts(obj.get("created_at") or obj.get("timestamp")
                          or obj.get("createdAt") or obj.get("ts"))
            if ts is None:
                continue

            source_id = obj.get("id") or obj.get("message_id") or \
                obj.get("uuid") or obj.get("step_index")
            yield Rec(
                ts=ts,
                role=role,
                text=text,
                platform=self.name,
                source_id=("%s:%s" % (session_id or "?", source_id))
                if source_id is not None else None,
                source=source_str,
                seq=obj.get("step_index") if isinstance(
                    obj.get("step_index"), int) else seq,
                agent_id="antigravity",
                session_id=session_id or obj.get("conversation_id")
                or obj.get("session_id"),
            )

    # ------------------------------------------------------------ fts 兜底
    def _iter_fts(self, db: Path, covered: set) -> Iterator[Rec]:
        source_str = str(db)
        try:
            with open_sqlite_ro(source_str) as con:
                tables = {r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                if "conversations_fts" not in tables:
                    return
                conv_ts = {}
                if "conversation_summaries" in tables:
                    try:
                        for cid, lut, lmt in con.execute(
                                "SELECT conversation_id, "
                                "last_user_input_time, last_modified_time "
                                "FROM conversation_summaries"):
                            conv_ts[cid] = (parse_ts(lut), parse_ts(lmt))
                    except Exception:
                        pass
                meta_ts = {}
                rows = list(con.execute(
                    "SELECT conversation_id, chunk_index, "
                    "last_step_created_at, user_body, agent_body, "
                    "user_step_byte_offsets, agent_step_byte_offsets "
                    "FROM conversations_fts"))
        except Exception:
            return
        for cid, cidx, lsc, ubody, abody, uoff, aoff in rows:
            if cidx == -1:
                meta_ts[cid] = parse_ts(lsc)
                continue
            if cid in covered:
                continue
            u_ts, a_ts = conv_ts.get(cid, (None, None))
            if u_ts is None:
                u_ts = meta_ts.get(cid)
            if a_ts is None:
                a_ts = meta_ts.get(cid)
            for i, piece in enumerate(_split_body(ubody, uoff)):
                text = clean_text(piece)
                if not text or is_system(text):
                    continue
                if u_ts is None:
                    continue
                yield Rec(u_ts, "user", text, self.name,
                          source_id="%s:u%d:%d" % (cid, cidx, i),
                          source=source_str, seq=i,
                          agent_id="antigravity",
                          session_id=str(cid))
            for i, piece in enumerate(_split_body(abody, aoff)):
                text = clean_text(piece)
                if not text or a_ts is None:
                    continue
                yield Rec(a_ts, "assistant", text, self.name,
                          source_id="%s:a%d:%d" % (cid, cidx, i),
                          source=source_str, seq=i,
                          agent_id="antigravity",
                          session_id=str(cid))

    # ------------------------------------------------------------ 旧兜底
    def _iter_history(self, fpath: Path) -> Iterator[Rec]:
        source_str = str(fpath)
        for seq, raw_line in enumerate(read_lines(source_str), start=1):
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            role_raw = str(obj.get("role") or obj.get("author") or
                           obj.get("type") or "").lower()
            if role_raw in {"user", "human", "user_message"}:
                role = "user"
            elif role_raw in {"assistant", "model", "agent",
                              "assistant_message"}:
                role = "assistant"
            elif "prompt" in obj and not role_raw:
                role = "user"
            else:
                continue
            raw_content = (obj.get("content") or obj.get("text")
                           or obj.get("prompt"))
            text = clean_text(texts_of(raw_content))
            if not text or (role == "user" and is_system(text)):
                continue
            ts = parse_ts(obj.get("timestamp") or obj.get("createdAt")
                          or obj.get("created_at") or obj.get("ts"))
            if ts is None:
                continue
            source_id = obj.get("id") or obj.get("message_id") or obj.get("uuid")
            yield Rec(ts=ts, role=role, text=text, platform=self.name,
                      source_id=str(source_id) if source_id else None,
                      source=source_str, seq=seq,
                      agent_id="antigravity",
                      session_id=obj.get("conversation_id")
                      or obj.get("session_id"))
