# -*- coding: utf-8 -*-
"""OpenClaw 适配器。

OpenClaw 的会话数据在磁盘上有三种形态，同一个会话可能同时存在多份：

1. ``<id>.jsonl``                  —— 活会话（type=message 逐条）
2. ``<id>.trajectory.jsonl``       —— 轨迹日志（prompt.submitted / model.completed）
3. ``<id>.jsonl.deleted.<ts>.zst`` —— 清理后压缩归档

过去的实现只读第 1 种、并且**显式跳过**第 2 种，导致「会话被清理过」的机器上
一份数据都读不到（现象是报告全空）。实际上轨迹日志才是最完整的那份：
它记录了每一次提问原文、每一段回复全文和 token 用量。

本适配器的取数规则：

* **同一会话只取一个源**，优先级 live > trajectory > zst，避免重复计数。
* **剔除 cron / heartbeat 等机器触发的 run**：那不是人敲的字，算进去会把
  「被 AI 拽住多久」彻底算歪（这类 run 在某些机器上占七成以上）。
* zst 归档需要本机有 ``zstd`` 命令或 Python ``zstandard`` 包；没有就静默跳过，
  只影响更早的历史，不影响当前数据。
"""
import glob
import json
import os
import re
import shutil
import subprocess

from .base import (Adapter, Rec, agent_base, agent_bases, agents_dirs,
                   home_dir, is_system, parse_ts, read_lines)


# 机器触发的 run 不算人的消耗
_MACHINE_TRIGGERS = {"cron", "heartbeat", "schedule", "timer", "webhook"}

_ZST_RE = re.compile(r"^(?P<sid>[0-9a-fA-F-]{36})\.jsonl\.deleted\..*\.zst$")


def _has_zstd():
    """`zstd` 命令行或 Python 包，二选一即可。"""
    if shutil.which("zstd"):
        return "cli"
    try:
        import zstandard  # noqa: F401
        return "py"
    except ImportError:
        return None


def _zst_lines(path, how):
    """流式解压 .zst，逐行 yield（不落地临时文件）。"""
    if how == "cli":
        proc = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True,
                                encoding="utf-8", errors="replace")
        try:
            for ln in proc.stdout:
                yield ln
        finally:
            proc.stdout.close()
            proc.wait()
    else:
        import zstandard
        with open(path, "rb") as fh:
            dctx = zstandard.ZstdDecompressor()
            with dctx.stream_reader(fh) as r:
                import io
                for ln in io.TextIOWrapper(r, encoding="utf-8", errors="replace"):
                    yield ln


class OpenClawAdapter(Adapter):
    platform = "openclaw"

    def __init__(self, home=None, agent="main", agents_dir=None):
        """``agents_dir`` 显式指定某个布局下的 agents 目录。

        不给时取 ``agent_base`` 首选；给了就只读这一个布局——
        ``agents/`` 与 ``.openclaw/agents/`` 并存时，discover 会按
        (agents_dir, agent) 对每处各建一个适配器，实现双布局真合并。
        """
        if agents_dir:
            self.base = os.path.join(agents_dir, agent)
        else:
            self.base = agent_base(home, agent)
        self.agent = agent
        self.dir = os.path.join(self.base, "sessions")
        self._meta = None      # sessionId -> 是否机器触发
        self._date_range = (None, None)
        self.stats = {"live": 0, "trajectory": 0, "zst": 0,
                      "skipped_machine": 0, "date_filtered": 0}

    def set_date_range(self, start, end):
        """限定只产出落在 [start, end]（GMT+8 闭区间）内的记录。"""
        self._date_range = (start, end)

    @classmethod
    def for_all_layouts(cls, home=None, agent="main"):
        """双布局合并：对 ``agents/`` 与 ``.openclaw/agents/`` 各建一个适配器。"""
        return [cls(agents_dir=d, agent=agent) for d in agents_dirs(home)]

    def available(self):
        return os.path.isdir(self.dir)

    # ---------------------------------------------------------------- 元数据
    def _session_meta(self):
        """建 sessionId -> 是否机器触发的映射（一次读、全量用）。

        sessions.json 的真实结构是 **按 sessionKey 索引的字典**：
            {"agent:main:main": {"sessionId": "...", "channel": "feishu", ...},
             "agent:main:cron:xxx": {"sessionId": "..."}}
        所以机器触发的判定要看**键名**（含 :cron: / :heartbeat:），
        而 sessionId 在**值**里。旧的实现当成数组处理，导致映射永远为空。
        """
        if self._meta is not None:
            return self._meta
        self._meta = {}
        p = os.path.join(self.dir, "sessions.json")
        if not os.path.exists(p):
            return self._meta
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return self._meta

        def machine_of(key, obj):
            key = str(key or "")
            if any(t in key for t in (":cron:", ":heartbeat:", ":schedule:", ":timer:")):
                return True
            if isinstance(obj, dict):
                trig = str(obj.get("trigger") or "").lower()
                if trig in _MACHINE_TRIGGERS:
                    return True
                sk = str(obj.get("sessionKey") or obj.get("key") or "")
                if any(t in sk for t in (":cron:", ":heartbeat:", ":schedule:", ":timer:")):
                    return True
            return False

        # 形态 A：{sessionKey: {sessionId, ...}}
        if isinstance(data, dict) and data and not str(next(iter(data.values())))[:1].isdigit():
            for key, obj in data.items():
                if not isinstance(obj, dict):
                    continue
                sid = obj.get("sessionId") or obj.get("id")
                if sid:
                    self._meta[str(sid)] = machine_of(key, obj)
                # usageFamilySessionIds 里的旧会话继承同一个判定
                for old in (obj.get("usageFamilySessionIds") or []):
                    if old:
                        self._meta[str(old)] = machine_of(key, obj)
            if self._meta:
                return self._meta

        # 形态 B（兼容）：{"sessions": [...]} 或直接数组
        items = data.get("sessions") if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = list(items.values())
        if not isinstance(items, list):
            return self._meta
        for it in items:
            if not isinstance(it, dict):
                continue
            sid = it.get("sessionId") or it.get("id")
            if sid:
                self._meta[str(sid)] = machine_of(it.get("sessionKey") or it.get("key"), it)
        return self._meta

    def _is_machine_session(self, sid):
        return bool(self._session_meta().get(sid))

    # ---------------------------------------------------------------- 分源读取
    def _iter_live(self, path):
        """活会话：type=message 的逐条记录。"""
        for seq, ln in enumerate(read_lines(path)):
            ln = ln.strip()
            if not ln:
                continue
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            if o.get("type") != "message":
                continue
            m = o.get("message") or {}
            role = m.get("role")
            if role not in ("user", "assistant"):
                continue
            c = m.get("content")
            if isinstance(c, list):
                text = " ".join(x.get("text", "") for x in c
                                if isinstance(x, dict) and x.get("type") == "text")
            elif isinstance(c, str):
                text = c
            else:
                continue
            if role == "user" and is_system(text):
                continue
            t = parse_ts(o.get("timestamp"))
            if t is None:
                continue
            mid = (m.get("id") or m.get("messageId") or m.get("message_id")
                   or o.get("id") or o.get("messageId"))
            sid = os.path.basename(path).split(".")[0] or None
            yield Rec(t, role, text, self.platform,
                      source_id=str(mid) if mid else None,
                      source=path, seq=seq,
                      # 与 sqlite 后端共享 message_id 命名空间 → 同一事件
                      # 跨后端可读两遍时靠 event_key 链接去重。
                      event_key=("openclaw:%s:%s" % (self.agent, mid))
                      if mid else None,
                      agent_id=self.agent, session_id=sid)

    # 轨迹事件里可能存在的稳定事件 id 字段（按优先级；各 agent 实现不一）
    _TRAJ_ID_KEYS = (
        "eventId", "event_id", "id", "messageId", "message_id",
        "requestId", "promptId", "completionId", "uuid",
    )

    def _traj_stable_id(self, o, typ, rid, text, line_no):
        """阶段2c：保守身份契约——只信任事件自带 id，或源内可区分的位置
        （行号）。绝不把 (正文+ts) 当唯一身份——两个不同事件完全可能正文、
        ts、runId、type 全同（如同一会话里重复提交同一句话）。

        契约：
          * 事件自带 id → ``traj:<runId>:<type>:<id>``（同一事件重读/重放
            同键，跨后端/跨文件可由 event_key+scope 合并）
          * 无 id → ``traj:<runId>:<type>:<line_no>#h<sha1(正文|ts)>``：
            - ``line_no`` 是该事件在**当前源文件**中的行号（0-based），同一
              文件重读稳定；插入/重排会让后续事件行号变化，但这只让「同一
              事件」被当成新事件（**多保留**，绝不把不同事件错并）。
            - ``h<sha1>`` 保留正文指纹便于人工核对，但不参与唯一性。
            - 该 id **只在同一源文件内稳定**；跨文件 replay 另一文件里的
              同文同事会因 session_id 不同在 _dedup 被 scope 判为不同事件，
              **不会误合并**，但也不声称跨文件必然稳定。
          * 无 id 的记录同时打 ``identity_uncertain=True``，提示 _dedup 与
            上层：该身份不可跨源合并。
        """
        if isinstance(o, dict):
            for k in self._TRAJ_ID_KEYS:
                v = o.get(k) or (o.get("data") or {}).get(k) if isinstance(o.get("data"), dict) else o.get(k)
                if v not in (None, ""):
                    return "traj:%s:%s:%s" % (rid or "-", typ, v), False
        # 无原生 id：正文+ts 只是指纹，**行号**才是当前源内的唯一鉴别器。
        import hashlib
        body = " ".join(str(text or "").split())
        ts = str(o.get("ts") or "") if isinstance(o, dict) else ""
        h = hashlib.sha1((body + "|" + ts).encode("utf-8", "replace")).hexdigest()[:12]
        return "traj:%s:%s:%d#h%s" % (rid or "-", typ, line_no, h), True

    def _iter_trajectory(self, path):
        """轨迹日志：一次 run 一次提问 + 一段回复，比活会话还干净。

        同一条轨迹文件里可能包含多次 run（一次用户提问算一次），每个 run 带
        runId 和 trigger。streaming 单遍即可判断该 run 是否机器触发。

        阶段2c：无原生 id 的事件用「行号 + 正文指纹」当保守身份，并打
        ``identity_uncertain=True``——行号是同一文件重读的稳定鉴别器，
        但跨文件 replay 不合并；不同事件绝不被错并。
        ``event_key`` 保留 scope：``openclaw-traj:<agent>:<session>:<stable_id>``。
        """
        trigger_of = {}          # runId -> trigger
        sid = os.path.basename(path).split(".")[0] or None

        for line_no, ln in enumerate(read_lines(path)):
            ln = ln.strip()
            if not ln:
                continue
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            typ = o.get("type")
            rid = o.get("runId") or ""

            if typ == "session.started":
                d = o.get("data") or {}
                trigger_of[rid] = str(d.get("trigger") or "").lower()
                continue

            if rid and trigger_of.get(rid) in _MACHINE_TRIGGERS:
                continue          # 机器触发，整段丢弃

            if typ == "prompt.submitted":
                d = o.get("data") or {}
                text = (d.get("prompt") or "").strip()
                if not text or is_system(text):
                    continue
                t = parse_ts(o.get("ts"))
                if t:
                    eid, uncertain = self._traj_stable_id(o, typ, rid, text,
                                                          line_no)
                    yield Rec(t, "user", text, self.platform,
                              source_id=eid, source=path,
                              event_key="openclaw-traj:%s:%s:%s" % (
                                  self.agent, sid, eid),
                              agent_id=self.agent, session_id=sid,
                              identity_uncertain=uncertain)

            elif typ == "model.completed":
                d = o.get("data") or {}
                texts = d.get("assistantTexts") or []
                if isinstance(texts, str):
                    texts = [texts]
                body = " ".join(x for x in texts if isinstance(x, str)).strip()
                if not body:
                    continue
                t = parse_ts(o.get("ts"))
                if t:
                    eid, uncertain = self._traj_stable_id(o, typ, rid, body,
                                                          line_no)
                    yield Rec(t, "assistant", body, self.platform,
                              source_id=eid, source=path,
                              event_key="openclaw-traj:%s:%s:%s" % (
                                  self.agent, sid, eid),
                              agent_id=self.agent, session_id=sid,
                              identity_uncertain=uncertain)

    def _iter_zst(self, path, how):
        """归档：解压后按活会话同样的结构解析。"""
        for ln in _zst_lines(path, how):
            ln = ln.strip()
            if not ln:
                continue
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            if o.get("type") != "message":
                continue
            m = o.get("message") or {}
            role = m.get("role")
            if role not in ("user", "assistant"):
                continue
            c = m.get("content")
            if isinstance(c, list):
                text = " ".join(x.get("text", "") for x in c
                                if isinstance(x, dict) and x.get("type") == "text")
            elif isinstance(c, str):
                text = c
            else:
                continue
            if role == "user" and is_system(text):
                continue
            t = parse_ts(o.get("timestamp"))
            if t is None:
                continue
            mid = (m.get("id") or m.get("messageId") or m.get("message_id")
                   or o.get("id") or o.get("messageId"))
            sid = os.path.basename(path).split(".")[0] or None
            yield Rec(t, role, text, self.platform,
                      source_id=str(mid) if mid else None,
                      source=path,
                      event_key=("openclaw:%s:%s" % (self.agent, mid))
                      if mid else None,
                      agent_id=self.agent, session_id=sid)

    # ---------------------------------------------------------------- 主入口
    def iter_records(self):
        if not self.available():
            return

        live, traj, zst = {}, {}, {}
        for f in os.listdir(self.dir):
            if f.startswith("."):
                continue
            if f.endswith(".trajectory.jsonl"):
                traj[f[:-len(".trajectory.jsonl")]] = os.path.join(self.dir, f)
            elif f.endswith(".jsonl"):
                live[f[:-len(".jsonl")]] = os.path.join(self.dir, f)
            else:
                m = _ZST_RE.match(f)
                if m:
                    zst[m.group("sid")] = os.path.join(self.dir, f)

        how = _has_zstd() if zst else None
        seen = set()
        for group, kind in ((live, "live"), (traj, "trajectory"), (zst, "zst")):
            for sid, path in sorted(group.items()):
                if sid in seen:
                    continue
                if self._is_machine_session(sid):
                    self.stats["skipped_machine"] += 1
                    seen.add(sid)
                    continue
                if kind == "live":
                    it = self._iter_live(path)
                elif kind == "trajectory":
                    it = self._iter_trajectory(path)
                else:
                    if not how:
                        continue
                    it = self._iter_zst(path, how)
                got = False
                for rec in it:
                    got = True
                    # 日期过滤在产出前做：文件后端无法按时间跳过文件，
                    # 但至少不把区间外的 Rec 交上去攒进结果集。
                    if not self._in_date_range(rec.ts):
                        self.stats["date_filtered"] += 1
                        continue
                    yield rec
                if got:
                    seen.add(sid)
                    self.stats[kind] += 1
