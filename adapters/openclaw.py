# -*- coding: utf-8 -*-
"""OpenClaw 适配器。

OpenClaw 的会话数据在磁盘上有多种形态，同一个会话可能同时存在多份：

1. ``<id>.jsonl``                        —— 活会话（type=message 逐条）
2. ``<id>.trajectory.jsonl``             —— 轨迹日志（prompt.submitted / model.completed）
3. ``<id>.jsonl.deleted.<ts>.<gen>.zst`` —— 清理后压缩归档（.zst 可缺省成明文）
4. ``<id>.jsonl.reset.<ts>``             —— 重置快照（明文 JSONL）
5. ``<iso>_<id>.jsonl.deleted.<ts>``     —— 带时间戳前缀的归档（明文或 .zst）
6. ``cold/<sha256>.jsonl.zst``           —— 冷归档：序列化的 transcript_events
   行（``{"kind":"header","sessionId":..}`` + ``{"kind":"event","row":{...,
   "event_json":"<转义 JSON>"}}``）

归档（deleted / reset / cold）是**按生成快照**存的：同一会话反复清理会
留多份，相邻快照大量重叠，但每份也可能独有更早的历史。所以读取策略是
**全部读、按事件 id 去重**（``event_key = openclaw:<agent>:<message id>``），
而不是旧实现的「同一会话只取一个源」——那会直接丢掉整段归档历史。

* **剔除 cron / heartbeat 等机器触发的 run**：那不是人敲的字。
* 跨根副本去重：同名同大小的归档文件（deleted 文件名含随机 generation、
  cold 文件名即内容 sha256）在本进程内只解一次（``_SEEN_BLOBS``）。
* zst 归档需要本机有 ``zstd`` 命令或 Python ``zstandard`` 包；没有就静默跳过。
* 无原生 id 的消息用 ``openclaw:<agent>:auto:<sid>:<ts>:<hash>`` 当事件键，
  保证副本根下同一事件仍可合并，并打 ``identity_uncertain``。
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess

from .base import (Adapter, Rec, agent_base, agent_bases, agents_dirs,
                   clean_text, home_dir, is_system, parse_ts, read_lines)


# 机器触发的 run 不算人的消耗
_MACHINE_TRIGGERS = {"cron", "heartbeat", "schedule", "timer", "webhook"}

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

# 跨适配器实例（跨状态根）的归档内容去重：同名同大小的归档按内容视为同一份。
# deleted 归档文件名含会话 uuid + 时间戳 + 随机 generation，cold 文件名就是
# 内容 sha256——同名同大小即同一快照，副本根下跳过整文件解压。
_SEEN_BLOBS = set()


def _sid_of(path):
    """从文件名提取 session id：uuid 优先，否则取 ``.jsonl`` 前的词干。"""
    base = os.path.basename(path)
    m = _UUID_RE.search(base)
    if m:
        return m.group(0)
    stem = base.split(".jsonl")[0]
    return stem or None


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


# 快速行过滤针（紧凑 JSON 与转义 JSON 两种形态；带空格变体兜底靠 _want_any）
_MSG_NEEDLES = ('"type":"message"', '"type": "message"')
_COLD_MSG_NEEDLES = ('\\"type\\":\\"message\\"', '\\"type\\": \\"message\\"')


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
        # 事件级去重（本适配器内）：同一事件被 live/归档/冷归档重复存时只发一次。
        # mid -> 规范化正文：同 id 不同正文**不丢**——那是改写/冲突事件，
        # 交给 _dedup 记 event_key_mismatch 并两条都留，这里只合并真重复。
        self._seen_ids = {}
        self.stats = {"live": 0, "trajectory": 0, "archive": 0, "cold": 0,
                      "skipped_machine": 0, "date_filtered": 0,
                      "skipped_blob": 0, "dup_events": 0}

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

    # ---------------------------------------------------------------- 统一事件解析
    def _emit(self, t, role, text, path, seq, sid, mid):
        """按事件 id / 内容指纹在本适配器内去重后产出 Rec。"""
        if mid:
            body = " ".join(str(text or "").split())
            if self._seen_ids.get(mid) == body:
                self.stats["dup_events"] += 1
                return None
            self._seen_ids[mid] = body
            return Rec(t, role, text, self.platform,
                       source_id=str(mid), source=path, seq=seq,
                       # 与 sqlite 后端共享 message_id 命名空间 → 同一事件
                       # 跨后端可读两遍时靠 event_key 链接去重。
                       event_key="openclaw:%s:%s" % (self.agent, mid),
                       agent_id=self.agent, session_id=sid)
        # 无原生 id：会话+时间+正文指纹当事件键——副本根/多份归档下的
        # 同一事件仍能合并；不同事件（同 ts 同正文同会话）误合概率极低，
        # 标 identity_uncertain 明示这是启发式身份。
        h = hashlib.sha1(("%s|%s" % (
            t.isoformat() if t else "",
            " ".join(str(text or "").split()))).encode(
            "utf-8", "replace")).hexdigest()[:16]
        ek = "openclaw:%s:auto:%s:%s" % (self.agent, sid or "-", h)
        if ek in self._seen_ids:
            self.stats["dup_events"] += 1
            return None
        self._seen_ids[ek] = True
        return Rec(t, role, text, self.platform,
                   source_id=ek, source=path, seq=seq,
                   event_key=ek,
                   agent_id=self.agent, session_id=sid,
                   identity_uncertain=True)

    def _rec_from_event(self, o, path, seq, sid):
        """pi 风格事件 dict → Rec（非 message / 非 user|assistant → None）。

        ``sid`` 为文件名给出的兜底会话 id；事件流的 ``{"type":"session",
        "id":..}`` 头会在调用方循环里更新它。
        """
        if o.get("type") != "message":
            return None
        m = o.get("message") or {}
        role = m.get("role")
        if role not in ("user", "assistant"):
            return None
        c = m.get("content")
        if isinstance(c, list):
            text = " ".join(x.get("text", "") for x in c
                            if isinstance(x, dict) and x.get("type") == "text")
        elif isinstance(c, str):
            text = c
        else:
            return None
        text = clean_text(text)
        if not text:
            return None
        if role == "user" and is_system(text):
            return None
        t = parse_ts(o.get("timestamp") or o.get("created_at"))
        if t is None:
            return None
        # pi 事件的顶层 ``id`` 就是 canonical 事件 uuid（= sqlite 的
        # session_transcript_fts.message_id / transcript_events 事件 id）。
        mid = (m.get("id") or m.get("messageId") or m.get("message_id")
               or o.get("id") or o.get("messageId"))
        return self._emit(t, role, text, path, seq, sid, mid)

    def _iter_lines(self, lines, path, sid):
        """统一解析 JSONL 行流：pi 风格逐事件行 + cold 的 ``kind`` 包装行。"""
        for seq, ln in enumerate(lines):
            ln = ln.strip()
            if not ln:
                continue
            is_cold = '"kind"' in ln
            if is_cold:
                if '"header"' in ln:
                    try:
                        o = json.loads(ln)
                    except ValueError:
                        continue
                    if o.get("kind") == "header" and o.get("sessionId"):
                        sid = str(o["sessionId"])
                    continue
                if '"event"' not in ln or \
                        not any(n in ln for n in _COLD_MSG_NEEDLES):
                    continue
                try:
                    o = json.loads(ln)
                except ValueError:
                    continue
                if o.get("kind") != "event":
                    continue
                row = o.get("row") or {}
                raw = row.get("event_json")
                if raw is None and row.get("event_zstd"):
                    try:
                        import base64
                        import zstandard
                        blob = base64.b64decode(row["event_zstd"])
                        raw = zstandard.ZstdDecompressor().decompress(
                            blob, max_output_size=64 * 1024 * 1024).decode(
                                "utf-8", "replace")
                    except Exception:
                        raw = None
                if not raw:
                    continue
                try:
                    inner = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(inner, dict):
                    continue
                if inner.get("type") == "session" and inner.get("id"):
                    sid = str(inner["id"])
                    continue
                rec = self._rec_from_event(inner, path, seq, sid)
            else:
                if '"session"' in ln and not any(
                        n in ln for n in _MSG_NEEDLES):
                    try:
                        o = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(o, dict) and o.get("type") == "session" \
                            and o.get("id"):
                        sid = str(o["id"])
                    continue
                if not any(n in ln for n in _MSG_NEEDLES):
                    continue
                try:
                    o = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                if o.get("type") == "session" and o.get("id"):
                    sid = str(o["id"])
                    continue
                rec = self._rec_from_event(o, path, seq, sid)
            if rec is None:
                continue
            if not self._in_date_range(rec.ts):
                self.stats["date_filtered"] += 1
                continue
            yield rec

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

    # ---------------------------------------------------------------- 主入口
    def _archive_new(self, path):
        """跨根归档去重：同名同大小的归档文件全进程只解一次。"""
        try:
            key = (os.path.basename(path), os.path.getsize(path))
        except OSError:
            key = (os.path.basename(path), -1)
        if key in _SEEN_BLOBS:
            return False
        _SEEN_BLOBS.add(key)
        return True

    def iter_records(self):
        if not self.available():
            return

        live, traj, archives = {}, {}, []
        for f in os.listdir(self.dir):
            if f.startswith("."):
                continue
            p = os.path.join(self.dir, f)
            if not os.path.isfile(p):
                continue
            if f.endswith(".trajectory.jsonl"):
                traj[f[:-len(".trajectory.jsonl")]] = p
            elif ".jsonl.deleted." in f or ".jsonl.reset." in f:
                archives.append(p)
            elif f.endswith(".jsonl"):
                live[f[:-len(".jsonl")]] = p
        cold_dir = os.path.join(self.dir, "cold")
        if os.path.isdir(cold_dir):
            for f in os.listdir(cold_dir):
                p = os.path.join(cold_dir, f)
                if f.endswith(".jsonl.zst") and os.path.isfile(p):
                    archives.append(p)

        how = _has_zstd()
        seen_sids = set()
        # live / trajectory：同一会话只取一个源（live 优先），其余源是同一
        # 内容的另一种序列化，读了也只是重复。
        for group, kind in ((live, "live"), (traj, "trajectory")):
            for sid, path in sorted(group.items()):
                sid = _sid_of(path) or sid
                if sid in seen_sids:
                    continue
                if self._is_machine_session(sid):
                    self.stats["skipped_machine"] += 1
                    seen_sids.add(sid)
                    continue
                it = (self._iter_lines(read_lines(path), path, sid)
                      if kind == "live" else self._iter_trajectory(path))
                got = False
                for rec in it:
                    got = True
                    if kind == "trajectory" and not self._in_date_range(rec.ts):
                        self.stats["date_filtered"] += 1
                        continue
                    yield rec
                if got:
                    seen_sids.add(sid)
                    self.stats[kind] += 1

        # 归档（deleted/reset/cold）：每份是独立快照，全部读、按事件去重。
        for path in sorted(archives):
            if path.endswith(".zst") and not how:
                continue
            if not self._archive_new(path):
                self.stats["skipped_blob"] += 1
                continue
            sid = _sid_of(path)
            if sid and self._is_machine_session(sid):
                self.stats["skipped_machine"] += 1
                continue
            lines = (_zst_lines(path, how) if path.endswith(".zst")
                     else read_lines(path))
            kind = "cold" if os.sep + "cold" + os.sep in path else "archive"
            got = False
            for rec in self._iter_lines(lines, path, sid):
                got = True
                yield rec
            if got:
                self.stats[kind] += 1
