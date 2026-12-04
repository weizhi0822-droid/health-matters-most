# -*- coding: utf-8 -*-
"""OpenClaw SQLite 适配器。

OpenClaw 有两套会话存储后端，同一台机器上可能只存在其中一套：

A. **文件后端** —— ``.openclaw/agents/<agent>/sessions/*.jsonl``
   （另有 ``*.trajectory.jsonl`` 轨迹、``*.jsonl.deleted.*.zst`` 归档）
   由 ``adapters/openclaw.py`` 负责。

B. **SQLite 后端** —— ``.openclaw/agents/<agent>/agent/openclaw-agent.sqlite``
   由本适配器负责。

B 的正文在 ``session_transcript_fts`` 表里，字段极简且扁平：

    text | session_id | message_id | role | timestamp

这比文件后端还好读——不用解析事件流，一行就是一条消息。缺点是它通常
只在会话量较大的实例上才启用（小实例可能只建了记忆索引表，没有正文表），
所以 ``available()`` 必须**真的去查表**，不能只看文件在不在。

新版 schema（``transcript_events`` 表，v3.0 起**优先于 fts**）：

    session_id | seq | event_json | created_at(ms) | event_zstd | message_role | ...

``event_json`` 是 pi 风格事件（``{"type":"session" ...}`` /
``{"type":"message","id":"<uuid>",...,"message":{"role":..,"content":..}}`` /
``{"type":"custom_message",...}``），可能为 NULL——此时正文在
``event_zstd``（zstd 压缩的同一 JSON）。``custom_message``
（如 run-failed-before-reply）既不是人也不是 AI 的消息，跳过。

``transcript_events`` 是 fts 的**源表**：实测它覆盖的历史区间比
fts 索引更全（事件数 ≫ fts 行数），所以两表都有行时优先走 events
后端；fts 只在 events 缺失/为空时兜底。pi 事件顶层 ``id`` 与
fts.message_id 同 uuid——``event_key=openclaw:<agent>:<id>`` 与文件
后端共享命名空间，同一事件跨后端/跨根副本可读多遍仍只计一次。

机器触发的会话（cron / heartbeat）通过 ``session_windows`` 表里的
session_key 剔除，否则会把「被 AI 拽住多久」算歪。
"""
import datetime as dt
import json
import os
import sqlite3

from .base import (Adapter, CN, Rec, agent_base, agents_dirs, clean_text,
                   home_dir, in_range, is_system, open_sqlite_ro, parse_ts,
                   texts_of)

# 正文表必须存在且非空，才算这个后端可用
_TRANSCRIPT_TABLE = "session_transcript_fts"
_EVENTS_TABLE = "transcript_events"

_MACHINE_MARKS = (":cron:", ":heartbeat:", ":schedule:", ":timer:")


class OpenClawSqliteAdapter(Adapter):
    platform = "openclaw"

    def __init__(self, home=None, agent="main", db_path=None, agents_dir=None):
        self.home = home or home_dir()
        self.agent = agent
        self._agents_dir = agents_dir
        self.db_path = db_path or self._locate()
        self._machine = None
        self._date_range = (None, None)
        self.stats = {"rows": 0, "skipped_machine": 0, "sql_filtered": 0}

    def set_date_range(self, start, end):
        """把 (start_date, end_date) 下推成 SQL WHERE——不用全表扫。"""
        self._date_range = (start, end)

    def _ts_bounds_ms(self):
        """把日期区间换算成 timestamp(ms) 的 [lo, hi) 边界。

        库里的 ``timestamp`` 是 epoch 毫秒（实测 float ms）。换算统一在
        CN 时区进行，与 ``parse_ts`` 的口径一致；端点缺失返回 None 不限。
        """
        start, end = self._date_range
        lo = hi = None
        if start is not None:
            lo = dt.datetime.combine(start, dt.time.min, tzinfo=CN
                                     ).timestamp() * 1000.0
        if end is not None:
            hi = dt.datetime.combine(end + dt.timedelta(days=1),
                                     dt.time.min, tzinfo=CN
                                     ).timestamp() * 1000.0
        return lo, hi

    @classmethod
    def for_all_layouts(cls, home=None, agent="main"):
        """双布局合并：对 ``agents/`` 与 ``.openclaw/agents/`` 各建一个适配器。"""
        return [cls(home=home, agent=agent, agents_dir=d)
                for d in agents_dirs(home)]

    def _candidates(self):
        """OpenClaw 的目录布局不止一种，得都试：

        * 常规：      <home>/.openclaw/agents/<agent>/agent/openclaw-agent.sqlite
        * HOME 即状态根：<home>/agents/<agent>/agent/openclaw-agent.sqlite
           （实例把 OPENCLAW_HOME 指到了状态目录本身时就长这样）
        * home 就是 .openclaw：<home>/agents/<agent>/agent/openclaw-agent.sqlite

        显式 ``agents_dir`` 时只在该布局下拼（双布局由 discover 分头建适配器）。
        """
        out = []
        if self._agents_dir:
            out.append(os.path.join(self._agents_dir, self.agent,
                                    "agent", "openclaw-agent.sqlite"))
            return out
        for d in agents_dirs(self.home):
            p = os.path.join(d, self.agent, "agent", "openclaw-agent.sqlite")
            if p not in out:
                out.append(p)
        return out

    def _locate(self):
        for p in self._candidates():
            if os.path.exists(p):
                return p
        return self._candidates()[0]

    # ---------------------------------------------------------------- 探测
    @staticmethod
    def _file_uri(path):
        """把文件路径转成 SQLite URI；路径里的 ? # % 必须 percent-encode，
        否则会被当成 query 参数/fragment 截断（真实踩坑：目录名含 # 直接连不上）。

        阶段4e（Gemini must-fix-2）：保留本函数只为兼容外部调用，适配器内部
        已改走 ``open_sqlite_ro``（immutable=1 优先、WAL 兑底副本）。
        """
        p = os.path.abspath(path).replace("\\", "/")
        try:
            from urllib.parse import quote
            return "file:" + quote(p, safe="/:@") + "?mode=ro"
        except Exception:
            return "file:{}?mode=ro".format(p)

    def _connect(self):
        """打开只读连接。

        阶段4e：改用 ``open_sqlite_ro`` 上下文管理器——返回的 con 在
        with-block 结束后才关闭；但本函数旧语义是「返回一个裸 connection，
        调用方管 close」，适配器内部所有调用点均已配套改造。
        """
        return open_sqlite_ro(self.db_path, timeout=5)

    def _has_table(self, con, name=None):
        try:
            r = con.execute(
                "select name from sqlite_master where type='table' and name=?",
                (name or _TRANSCRIPT_TABLE,)).fetchone()
        except sqlite3.Error:
            return False
        return bool(r)

    @staticmethod
    def _table_has_rows(con, name):
        try:
            n = con.execute('select 1 from "%s" limit 1' % name).fetchone()
        except sqlite3.Error:
            return False
        return bool(n)

    def _backend(self, con):
        """当前库走哪套正文后端：'events' | 'fts' | None。

        v3.0 起 events 优先：``transcript_events`` 是 fts 的源表，覆盖
        区间通常更全（fts 只是消息体的检索索引）。
        """
        if self._has_table(con, _EVENTS_TABLE) and \
                self._table_has_rows(con, _EVENTS_TABLE):
            return "events"
        if self._has_table(con) and self._table_has_rows(con, _TRANSCRIPT_TABLE):
            return "fts"
        return None

    def available(self):
        if not os.path.exists(self.db_path):
            return False
        try:
            with self._connect() as con:
                try:
                    return self._backend(con) is not None
                except sqlite3.Error:
                    return False
        except sqlite3.Error:
            return False

    # ---------------------------------------------------------------- 机器会话
    def _machine_sessions(self, con):
        """用 session_windows 的 session_key 找出 cron/heartbeat 会话。"""
        if self._machine is not None:
            return self._machine
        self._machine = set()
        try:
            rows = con.execute(
                "select session_id, session_key from session_windows").fetchall()
        except sqlite3.Error:
            return self._machine
        for sid, key in rows:
            key = str(key or "")
            if sid and any(m in key for m in _MACHINE_MARKS):
                self._machine.add(sid)
        return self._machine

    # ---------------------------------------------------------------- 主入口
    def iter_records(self):
        if not self.available():
            return
        # 阶段4e（Gemini must-fix-2）：open_sqlite_ro 上下文管理器
        try:
            with self._connect() as con:
                backend = self._backend(con)
                if backend == "events":
                    yield from self._iter_events_con(con)
                else:
                    yield from self._iter_records_con(con)
        except sqlite3.Error:
            return

    # ---------------------------------------------------------------- 新 schema
    @staticmethod
    def _decode_event(event_json, event_zstd):
        """``event_json`` 文本优先；NULL 时解 zstd blob。失败返回 None。"""
        raw = event_json
        if raw is None and event_zstd:
            try:
                import zstandard
                dctx = zstandard.ZstdDecompressor()
                try:
                    raw = dctx.decompress(
                        event_zstd,
                        max_output_size=64 * 1024 * 1024)
                except Exception:
                    # 帧头未带解压大小时走流式读
                    raw = dctx.stream_reader(bytes(event_zstd)).read(
                        64 * 1024 * 1024)
                raw = raw.decode("utf-8", "replace") \
                    if isinstance(raw, (bytes, bytearray)) else None
            except Exception:
                return None
        if not raw:
            return None
        try:
            o = json.loads(raw)
        except ValueError:
            return None
        return o if isinstance(o, dict) else None

    def _iter_events_con(self, con):
        """新 schema：``transcript_events`` 事件流（zstd blob 兜底）。"""
        machine = self._machine_sessions(con)
        lo_ms, hi_ms = self._ts_bounds_ms()
        where = ""
        params = []
        guard = ("typeof(created_at) not in ('integer','real') or "
               "created_at <= 1e11 or created_at > 1e14 or ")
        if lo_ms is not None:
            where += " where (%screated_at >= ?)" % guard
            params.append(lo_ms)
        if hi_ms is not None:
            where += (" and" if where else " where") + \
                " (%screated_at < ?)" % guard
            params.append(hi_ms)
        cur = con.execute(
            'select session_id, seq, event_json, created_at, event_zstd, '
            'message_role from "%s"%s order by created_at, seq'
            % (_EVENTS_TABLE, where), params)
        for sid, seq, event_json, created_at, event_zstd, mrole in cur:
            # 快速跳过：message_role 已被分类为非人非 AI 的行（toolResult
            # 等占大头）不解 JSON / 不碰 zstd；NULL 的角色未分类，必须
            # 解开看 type（实测约有三成 zstd NULL 行是 message）。
            if mrole not in (None, "user", "assistant"):
                continue
            if event_json is not None and '"type":"message"' not in \
                    event_json and '"type": "message"' not in event_json:
                continue
            if sid in machine:
                self.stats["skipped_machine"] += 1
                continue
            t = parse_ts(created_at)
            if t is None:
                continue
            o = self._decode_event(event_json, event_zstd)
            if o is None:
                continue
            etype = o.get("type")
            # session 头 / custom_message（run-failed-before-reply 等）/
            # 其它非消息事件都不算人或 AI 的发言
            if etype != "message":
                continue
            m = o.get("message") or {}
            role = m.get("role") or mrole
            if role not in ("user", "assistant"):
                continue
            body = clean_text(texts_of(m.get("content")))
            if not body:
                continue
            if role == "user" and is_system(body):
                continue
            if not in_range(t, *self._date_range):
                self.stats["sql_filtered"] += 1
                continue
            self.stats["rows"] += 1
            # pi 事件顶层 ``id`` 就是 canonical 事件 uuid（= fts.message_id、
            # = 文件归档里的同一事件 id）。没有它 event_key 会失配，
            # 同一事件在 sqlite 与 jsonl 两边各算一遍。
            mid = (m.get("id") or m.get("messageId") or o.get("id")
                   or o.get("message_id") or o.get("uuid"))
            yield Rec(t, role, body, self.platform,
                      source_id=str(mid) if mid else
                      ("%s:%s" % (sid, seq)),
                      source=self.db_path,
                      seq=seq,
                      event_key=("openclaw:%s:%s" % (self.agent, mid))
                      if mid else None,
                      agent_id=self.agent,
                      session_id=str(sid) if sid else None)

    def _iter_records_con(self, con):
        try:
            machine = self._machine_sessions(con)
            # message_id 不一定存在于所有 schema 版本；先看列名再决定 select
            try:
                cols = {r[1] for r in con.execute(
                    'pragma table_info("%s")' % _TRANSCRIPT_TABLE)}
            except sqlite3.Error:
                cols = set()
            has_mid = "message_id" in cols
            lo_ms, hi_ms = self._ts_bounds_ms()
            # 注意：timestamp 字段在不同库内类型不一（生产是 float ms，
            # 但也有 ISO 字符串的实例）。数值下推只对 integer/real 生效；
            # 文本时间戳放行到 Python 端用 parse_ts+in_range 过滤，
            # 否则 SQLite 类型序（numeric < text）会把字符串行静默剔除。
            # 写法：`(typeof(...) not in ('integer','real') or <数值比较>)`
            # —— 非数值行一律通过 SQL，由 in_range 兜底决定留舍。
            where = ""
            params = []
            guard = "typeof(timestamp) not in ('integer','real') or timestamp <= 1e11 or timestamp > 1e14 or "
            if lo_ms is not None:
                where += " where (%stimestamp >= ?)" % guard
                params.append(lo_ms)
            if hi_ms is not None:
                where += (" and" if where else " where") + \
                    " (%stimestamp < ?)" % guard
                params.append(hi_ms)
            cur = con.execute(
                'select text, session_id, role, timestamp%s from "%s"%s '
                'order by timestamp' % (", message_id" if has_mid else "",
                                        _TRANSCRIPT_TABLE, where),
                params)
            for row in cur:
                if has_mid:
                    text, sid, role, ts, mid = row
                else:
                    text, sid, role, ts = row
                    mid = None
                if role not in ("user", "assistant"):
                    continue
                if sid in machine:
                    self.stats["skipped_machine"] += 1
                    continue
                body = clean_text(text)
                if not body:
                    continue
                if role == "user" and is_system(body):
                    continue
                t = parse_ts(ts)
                if t is None:
                    continue
                # SQL 下推后仍逐条过一遍 in_range 兜底：库内 timestamp
                # 精度/时区有偏差时不让边界数据静默进出（数值一致性）。
                if not in_range(t, *self._date_range):
                    self.stats["sql_filtered"] += 1
                    continue
                self.stats["rows"] += 1
                # message_id 是稳定来源 id：同一事件即便被文件/其他适配器
                # 再读一遍，collect 也能按它去重（P0-8 复审）。
                yield Rec(t, role, body, self.platform,
                          source_id=str(mid) if mid else None,
                          source=self.db_path,
                          # sqlite 与文件后端共享同一 message_id 时，event_key
                          # 提供跨后端的同一事件链接（阶段1d契约）。
                          event_key=("openclaw:%s:%s" % (self.agent, mid))
                          if mid else None,
                          agent_id=self.agent,
                          session_id=str(sid) if sid else None)
        except sqlite3.Error:
            return
