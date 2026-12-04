# -*- coding: utf-8 -*-
"""Claude Code 适配器（实验）：读 <home>/.claude/projects/**/*.jsonl。

Claude Code 每行一条 JSON，形如：
  {"type":"user"/"assistant","message":{"role":...,"content":[{"type":"text","text":...}]},
   "timestamp":"...","isSidechain":false,"entrypoint":"cli","cwd":"...",...}

程序化会话不算「人跟 AI 说话」，一律剔除：
  * ``entrypoint`` 以 ``"sdk"`` 开头的记录（sdk-cli / sdk-python 等——
    是别的程序在驱动 claude，不是本人在敲）；
  * 工作目录落在**临时目录**里的会话（``.../AppData/Local/Temp/...``、
    ``/tmp``、``/var/tmp``、``$TMPDIR``）——一次性 harness 起的工作目录。
    判定时先看每条记录的 ``cwd``，记录缺 cwd 才退回项目目录名
    （``C--Users-...-Temp-...``）的编码特征。
"""
import glob
import json
import os
import tempfile

from .base import Adapter, Rec, home_dir, is_system, parse_ts, read_lines, texts_of


def _temp_dirs():
    out = []
    try:
        out.append(os.path.normpath(tempfile.gettempdir()).lower())
    except Exception:
        pass
    for e in ("TMPDIR", "TEMP", "TMP"):
        v = os.environ.get(e)
        if v:
            out.append(os.path.normpath(os.path.expanduser(v)).lower())
    out += ["/tmp", "/var/tmp", "/private/tmp"]
    return [d for d in set(out) if d]


def _is_temp_path(p):
    """路径（cwd 或目录名）是否落在临时目录里。"""
    if not p:
        return False
    s = str(p).replace("/", os.sep).replace("\\", os.sep).lower()
    try:
        s = os.path.normpath(s)
    except Exception:
        pass
    for d in _temp_dirs():
        if s == d or s.startswith(d.rstrip(os.sep) + os.sep):
            return True
    # 编码后的项目目录名特征（claude 把 C:\Users\x\AppData\Local\Temp\y
    # 编成 C--Users-x-AppData-Local-Temp-y）
    if "appdata-local-temp" in s.replace(os.sep, "-"):
        return True
    return False


class ClaudeCodeAdapter(Adapter):
    platform = "claude-code"

    def __init__(self, home=None):
        self.dir = os.path.join(home or home_dir(), ".claude", "projects")
        # 被「程序驱动」过滤掉的记录数（sdk entrypoint / 临时目录），
        # 供报告的来源总览在备注里说明「不是没数据，是被过滤了」
        self.excluded = 0
        self.excluded_note = "条程序调用(sdk)/临时目录会话"

    def available(self):
        return os.path.isdir(self.dir)

    def iter_records(self):
        self.excluded = 0
        for f in glob.glob(os.path.join(self.dir, "**", "*.jsonl"), recursive=True):
            # 项目目录名本身就是编码后的 cwd：命中临时目录的整个项目跳过
            proj = os.path.basename(os.path.dirname(f))
            temp_proj = _is_temp_path(proj.replace("-", os.sep))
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
                ep = str(o.get("entrypoint") or "")
                if ep.startswith("sdk"):
                    self.excluded += 1
                    continue
                if temp_proj or _is_temp_path(o.get("cwd")):
                    self.excluded += 1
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
                yield Rec(t, role, text, self.platform,
                          source_id=str(o.get("uuid") or o.get("requestId")
                                        or "") or None,
                          source=f,
                          agent_id="claude-code",
                          session_id=str(o.get("sessionId") or "") or None)
