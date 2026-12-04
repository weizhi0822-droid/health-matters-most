# -*- coding: utf-8 -*-
"""统一的内部记录结构 + 适配器基类 + 解析小工具。"""
import datetime as dt
import os
from dataclasses import dataclass
from typing import Iterator

CN = dt.timezone(dt.timedelta(hours=8))


@dataclass
class Rec:
    ts: dt.datetime
    role: str        # 'user' | 'assistant'
    text: str
    platform: str     # 'openclaw' | 'claude-code' | 'codex' | 'gemini-cli' | ...
    # 稳定来源标识（跨适配器去重用）：同一事件的真实来源 id，如 message_id /
    # session 内序号。没有就为 None，由 collect 退回内容 hash。
    source_id: str = None
    source: str = None        # 数据源标识（session 文件路径 / db 路径 / 文件）
    seq: int = None           # 源内序号（行号 / rowid），无来源 id 时参与去重
    agent_id: str = None      # 记录所属 agent（适配器填入）
    session_id: str = None    # 记录所属会话（适配器填入）
    # 显式跨适配器事件键：同一事件被多个后端/适配器各存一遍时，由适配器填
    # 同一个 canonical key（如 openclaw 的 message_id 跨 sqlite/jsonl 共享）。
    # 填了它才允许跨作用域合并；不填绝不靠「正文相同」跨会话合并。
    event_key: str = None
    # 阶段2c：保守身份标记。当适配器无法取得源内稳定身份（无原生 id、且没有
    # 可区分的事件序号/偏移/位置字段之外的鉴别器）时置 True，提示上层：
    # 该记录的身份仅在同一份源文件重读时稳定，跨文件 replay 不许自动合并。
    # _dedup 对带此标记的记录禁用「正文相同即合并」的内容去重路径。
    identity_uncertain: bool = False


# 旧签名兼容别名
def canonical_event_key(r):
    """稳定事件键：优先显式 event_key，否则 (platform, source, source_id)。

    与阶段2契约一致：event_key 由适配器显式给出时，同一事件跨后端/适配器
    同键即合并；没有 event_key 时退回 (platform, realpath(source), source_id)。
    无 source_id 时，退化到 (platform, agent_id, session_id, source) + 内容 hash
    ——此时 key 里必须带足够 scope（platform/agent/source/session），不得用
    全局正文 hash 当事件键。

    阶段4e 修订（Gemini must-fix-1）：
      * **Tier 2**（有 source_id）：当 ``(platform, agent_id, session_id,
        source_id)`` 已唯一时，从 key 去掉 realpath——日志备份/移动后
        （如 ``~/.claude/projects`` → ``~/backup/claude``）同一事件不再双计。
        仅当 ``session_id`` 缺失（同 source_id 可能跨会话撞号）时才退回
        realpath 兜底。
      * **Tier 3**（无 source_id）：在窄作用域内容 hash 之外补 ts/seq，
        同 session 同文件里重复的短消息（"continue"/"ok"/"fix it"）不再
        被静默合并；完全同位置（同 ts/seq）的重读仍会去重。
    """
    if r.event_key is not None:
        return r.event_key
    if r.source_id is not None:
        sess = getattr(r, "session_id", None)
        if sess:
            # session_id 在场：(platform, agent, session, source_id) 已唯一
            # → 不需要 realpath，跨备份目录同键
            return "%s:%s:%s:%s" % (
                r.platform, r.agent_id or "", sess, r.source_id)
        # session_id 缺失才退回 realpath（保守，防同 sid 跨会话撞号）
        try:
            src = os.path.realpath(r.source).lower() if r.source else ""
        except Exception:
            src = str(r.source or "").lower()
        return "%s:%s:%s" % (r.platform, src, r.source_id)
    # 无 id：用窄作用域内容 hash 当事件键（不是全局正文 hash！）
    try:
        src = os.path.realpath(r.source).lower() if r.source else ""
    except Exception:
        src = str(r.source or "").lower()
    import hashlib
    body = " ".join(str(r.text or "").split())
    h = hashlib.sha1(body.encode("utf-8", "replace")).hexdigest()
    # 加 ts/seq 区分「同 session 同文件里重复发言」与「同位置重读」
    ts_part = r.ts.isoformat() if getattr(r, "ts", None) is not None else ""
    seq_part = str(getattr(r, "seq", None) or "")
    return "%s:%s:%s:%s:%s:%s:%s" % (
        r.platform, r.agent_id or "", r.session_id or "", src, h,
        ts_part, seq_part)


def home_dir():
    return os.environ.get("OPENCLAW_HOME") or os.path.expanduser("~")


def _nonempty_dir(d):
    try:
        return bool(os.path.isdir(d) and os.listdir(d))
    except OSError:
        return False


def agents_dirs(home=None):
    """把「状态根」归一成一组真实存在的 ``agents/`` 目录（可能不止一个）。

    实例的布局并不统一，同一个参数可能指到三种位置：

    * 用户 home：``C:\\Users\\x``           → 要拼 ``.openclaw/agents``
    * 状态根：  ``C:\\recover``               → 直接拼 ``agents``
    * .openclaw 本身：``~/.openclaw``        → 不能再拼一层

    ``agents/`` 与 ``.openclaw/agents/`` **可能同时存在**（P0-7 复审项）。
    旧实现在两边各挑一边（probe 用顶层、adapters 用 dotted），碰到两者并存
    时探测到但读不到。现在统一返回**两者的并集**：都真实存在就都返回，
    上层按 (agents_dir, agent) 逐枚取数；同一 agent 同时出现在两边时按
    realpath 去重，路径真不同才警告。

    返回顺序固定为 ``agents/`` 在前、` `.openclaw/agents`` 在后。
    参数已经就是 agents 目录时原样返回单元素列表。
    """
    base = os.path.abspath(os.path.expanduser(home or home_dir()))
    # 已经就是 .openclaw 或 agents 目录
    if os.path.basename(base) == "agents" and os.path.isdir(base):
        return [base]
    if os.path.basename(base) == ".openclaw":
        d = os.path.join(base, "agents")
        return [d] if os.path.isdir(d) else [d]

    direct = os.path.join(base, "agents")
    dotted = os.path.join(base, ".openclaw", "agents")
    out = []
    if os.path.isdir(direct):
        out.append(direct)
    if os.path.isdir(dotted) and os.path.normcase(os.path.normpath(dotted)) != \
            os.path.normcase(os.path.normpath(direct)):
        out.append(dotted)
    if not out:
        out.append(direct)      # 都不存在也返回首选，让上层 available() 报空
    return out


def agents_dir(home=None):
    """首选 agents 目录（兼容旧调用）。两边都非空时优先顶层 ``agents``。"""
    return agents_dirs(home)[0]


def agent_bases(home=None, agent="main"):
    """某个 agent 在所有布局下的数据目录列表（只含真实存在的）。"""
    out = []
    for d in agents_dirs(home):
        p = os.path.join(d, agent)
        if os.path.isdir(p) and p not in out:
            out.append(p)
    if not out:
        out.append(os.path.join(agents_dirs(home)[0], agent))
    return out


def agent_base(home=None, agent="main"):
    """某个 agent 的数据目录首选：``<agents>/<agent>``（兼容旧调用）。"""
    return agent_bases(home, agent)[0]


def parse_ts(s):
    """把各种时间戳解析成 GMT+8 的 datetime；失败返回 None。"""
    if s is None:
        return None
    if isinstance(s, (int, float)) or (isinstance(s, str) and s.strip().isdigit()):
        v = float(s)
        if v > 1e17:          # 纳秒
            v /= 1e9
        elif v > 1e14:        # 微秒
            v /= 1e6
        elif v > 1e11:        # 毫秒
            v /= 1e3
        try:
            return dt.datetime.fromtimestamp(v, CN)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=CN)
    return t.astimezone(CN)


def texts_of(content):
    """从各家 content 结构里抽出文本（str 或 [{type,text}]）。"""
    if isinstance(content, str):
        return content
    out = []
    if isinstance(content, list):
        for x in content:
            if isinstance(x, dict):
                if x.get("type") in ("text", "input_text", "output_text") and isinstance(x.get("text"), str):
                    out.append(x["text"])
                elif "text" in x and isinstance(x.get("text"), str) and "type" not in x:
                    out.append(x["text"])
    return " ".join(out)


# 运行时注入的"伪 user 消息"前缀。这些不是人敲的字，绝不能算进人的消耗，
# 更不能进损耗信号（否则会凭空造出"催促/重复追问"）。
# NAS 实测发现的漏网前缀：openclaw 子任务完成/失败回执以 user 落盘
# （type=prompt.submitted role=user），必须过滤。
RUNTIME_INJECTED_PREFIXES = (
    "[OpenClaw",              # [OpenClaw exec completion] / session event / cron wake
    "[Inter-session message]",
    "[Subagent Context]",
    "[Subagent Task]",
    "[Subagent Result]",
    "[Runtime Context]",
    "[System Message]",
    "[System]",
    "[Queued user message",
    "[cron:",
    "[heartbeat",
    "[schedule:",
    # 纯媒体占位：不是人敲的字，计进去会把「指令数」注水
    "[Image]",
    "[media attached:",
    # OpenClaw 子任务/后台任务回执：以 user 角色落盘但绝非真人输入
    "A background task completed.",
    "A background task failed.",
    # 机器压缩摘要：以 user 角色落盘的上下文续传摘要，不是人敲的字
    "<cb_summary>",
    "<conversation_history_summary>",
    "Summary of the conversation so far",
    "This session is being continued from a previous conversation",
)

# 兼容旧引用：原 SYSTEM_PREFIXES 名字保留
SYSTEM_PREFIXES = RUNTIME_INJECTED_PREFIXES


def is_system(text):
    """判断一条 user 角色的消息其实是系统/运行时注入，而非真人输入。"""
    raw = text or ""
    s = raw.lstrip()
    # 前缀匹配不区分大小写：运行时注入的标签大小写各版本不完全稳定
    s_lower = s.lower()
    for p in SYSTEM_PREFIXES:
        if s_lower.startswith(p.lower()):
            return True
    if "<<<BEGIN_OPENCLAW_INTERNAL_CONTEXT>>>" in raw:
        return True
    if "<<<END_OPENCLAW_INTERNAL_CONTEXT>>>" in raw:
        return True
    if "heartbeat poll" in s[:40]:
        return True
    # 全局扫一遍：系统注入经常埋在正文中间（前面还挂着渠道前缀）
    head = s[:400]
    head_lower = head.lower()
    for mark in ("[Subagent Context]", "[Subagent Task]", "[Subagent Result]",
                 "[Inter-session message]", "[OpenClaw exec completion]",
                 "a background task completed.", "a background task failed.",
                 "<<<BEGIN_OPENCLAW_INTERNAL_CONTEXT>>>"):
        if mark.lower() in head_lower:
            return True
    return False


def clean_text(text):
    """归一化一条消息正文。

    SQLite 后端的正文有时会带上渠道前缀，形如：
        [message_id: om_xxx] ou_xxxx: 真正的用户发言
    这些前缀是投递元数据，不是人敲的字，必须剥掉——否则会污染
    字数统计，也会让「催促/纠错」这类关键词判定失真。
    """
    if text is None:
        return ""
    s = str(text)
    if not isinstance(s, str):
        return ""
    # 剥掉开头的 [message_id: ...] 与发送者 open_id
    while True:
        t = s.lstrip()
        if t.startswith("[message_id:"):
            end = t.find("]")
            if end == -1:
                break
            s = t[end + 1:]
            continue
        break
    s = s.strip()
    # 剥掉紧随其后的 "ou_xxx:" 或 "open_id:" 形式的前缀
    if s.startswith("ou_"):
        i = s.find(":")
        if 0 < i < 60:
            s = s[i + 1:].strip()
        else:
            i = s.find("：")
            if 0 < i < 60:
                s = s[i + 1:].strip()
    return s.strip()


def read_lines(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return []


# ------------------------------------------------------------------ SQLite 只读
import contextlib
import shutil
import sqlite3
import tempfile


def _sqlite_uri_ro(path):
    """把文件路径转成 ``file:...?mode=ro`` URI；? # % 需 percent-encode。"""
    p = os.path.abspath(path).replace("\\", "/")
    try:
        from urllib.parse import quote
        return "file:" + quote(p, safe="/:@") + "?mode=ro"
    except Exception:
        return "file:{}?mode=ro".format(p)


def _sqlite_uri(path, params):
    p = os.path.abspath(path).replace("\\", "/")
    try:
        from urllib.parse import quote
        return "file:" + quote(p, safe="/:@") + "?" + params
    except Exception:
        return "file:{}?{}".format(p, params)


@contextlib.contextmanager
def open_sqlite_ro(path, timeout=5):
    """严格只读打开 SQLite，不在源目录写 -wal/-shm/-journal。

    阶段4e 修订（Gemini must-fix-2）：
      * 优先 ``file:...?mode=ro&immutable=1`` —— ``immutable`` 告诉
        SQLite 「此库不会被改」，跳过 shm/lock、直接按 db+wal 现状读；
        不产生任何 -wal/-shm/-journal，也不被 WAL 锁卡死。
      * 老 SQLite（<3.22，不认识 immutable）或库正被写时退回
        ``?mode=ro``；再不行才 copy db+wal+shm 到临时目录读副本。

    返回 ``sqlite3.Connection`` 上下文管理器；调用方负责 ``con.close()``
    （出 with 块时自动调）。
    """
    wal = path + "-wal"
    shm = path + "-shm"

    def _try_open(params):
        """尝试连接 + 试读 sqlite_master；成功返回 con，失败返回 None。"""
        try:
            con = sqlite3.connect(_sqlite_uri(path, params),
                                  uri=True, timeout=timeout)
            con.execute("select 1 from sqlite_master limit 1").fetchone()
            return con
        except sqlite3.Error:
            try:
                con.close()
            except Exception:
                pass
            return None

    # 快路径 1：immutable=1（零副作用、含 WAL 场景）
    con = _try_open("mode=ro&immutable=1")
    if con is None:
        # 快路径 2：mode=ro（无 WAL 场景稳过）
        con = _try_open("mode=ro")
    if con is not None:
        try:
            yield con
        finally:
            con.close()
        return

    # 兑底：copy db+wal(+shm) 到临时目录，以 ro 打开副本
    tmpdir = tempfile.mkdtemp(prefix="hmm-sqlite-ro-")
    try:
        base_name = os.path.basename(path)
        tmp_db = os.path.join(tmpdir, base_name)
        shutil.copyfile(path, tmp_db)
        for ext in ("-wal", "-shm"):
            try:
                shutil.copyfile(path + ext, tmp_db + ext)
            except OSError:
                pass
        con = sqlite3.connect(
            _sqlite_uri(tmp_db, "mode=ro"), uri=True, timeout=timeout)
        try:
            yield con
        finally:
            con.close()
    finally:
        try:
            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass


def in_range(t, start, end):
    """``t``（aware datetime）是否落在 [start, end] 闭区间内。

    ``start`` / ``end`` 是 ``datetime.date`` 或 ``None``；比较统一在
    GMT+8 下进行（与 ``parse_ts`` 同一时区口径）。``None`` 端不限制。
    """
    if t is None:
        return False
    if start is None and end is None:
        return True
    d = t.date() if hasattr(t, "date") else t
    if start is not None and d < start:
        return False
    if end is not None and d > end:
        return False
    return True


class Adapter:
    platform = "base"

    def available(self) -> bool:
        raise NotImplementedError

    def set_date_range(self, start, end):
        """可选：给适配器一个 (start_date, end_date) 闭区间提示。

        实现了的适配器用它把日期过滤**下推**（SQL WHERE / 逐条跳过），
        少读少攒；不实现的适配器走基类默认——上层 ``collect`` 仍会在
        累加前按同一区间过滤，口径不会漏。两端为 ``datetime.date``，
        ``None`` 表示不限。
        """
        self._date_range = (start, end)

    def _in_date_range(self, t):
        """适配器内部便捷判断：``t`` 是否在 set_date_range 给的区间内。"""
        start, end = getattr(self, "_date_range", (None, None))
        return in_range(t, start, end)

    def iter_records(self) -> Iterator[Rec]:
        raise NotImplementedError
