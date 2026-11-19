# -*- coding: utf-8 -*-
"""发现本机装了哪些 AI 框架，并跨框架收集记录（只读）。

OpenClaw 有两种存储后端，同一台机器可能只有其中一种：

* **文件后端** ``<home>/.openclaw/agents/<agent>/sessions/``
* **SQLite 后端** ``<home>/.openclaw/agents/<agent>/agent/openclaw-agent.sqlite``

两者都归到 ``platform="openclaw"``。若同时存在，**优先 SQLite**
（它通常更完整、更省解析），避免同一批对话被算两遍。
"""
import os

from .openclaw import OpenClawAdapter
from .openclaw_sqlite import OpenClawSqliteAdapter
from .claude_code import ClaudeCodeAdapter
from .codex import CodexAdapter
from .gemini_cli import GeminiCliAdapter
from .cursor import CursorAdapter
from .generic_jsonl import GenericAdapter
from .antigravity import AntigravityAdapter
from .opencode import OpenCodeAdapter
from .cline_roo import ClineAdapter, RooCodeAdapter

# 已知框架的记录目录（相对 home）——新增适配器时往这里加
CANDIDATES = {
    "openclaw":    [".openclaw/agents", "agents"],   # 两种布局：~/.openclaw 与 OPENCLAW_HOME 直指状态根
    "claude-code": ".claude/projects",
    "codex":       ".codex/sessions",
    "gemini-cli":  ".gemini",
    "cursor":      ".cursor",          # 实验：读 state.vscdb（sqlite）
    "generic":     None,               # 用户用 --path / HEALTH_CHAT_PATHS 指定
}

ALL_PLATFORMS = ["openclaw", "claude-code", "codex", "gemini-cli", "cursor", "generic",
                 "antigravity", "opencode", "cline", "roo-code"]


def _openclaw_adapters_for(home, agent):
    """某个 (home, agent) 在所有布局下的适配器列表（双布局真合并）。

    - SQLite 后端优先：同一 agent 任一有正文表的库命中就只走库，不再读文件
      （两者是同一会话的两种后端，双算会翻倍）。
    - 文件后端按 (agents_dir, agent) 每处各建一个：``agents/`` 与
      ``.openclaw/agents/`` 并存时两边的 sessions 都计。
    """
    sqlites = [a for a in OpenClawSqliteAdapter.for_all_layouts(home, agent)
               if a.available()]
    if sqlites:
        return sqlites
    return [a for a in OpenClawAdapter.for_all_layouts(home, agent)
            if a.available()]


def known_adapters(home=None, agent="main", paths=None):
    """按优先级返回适配器列表。

    ``home`` 为 None 时进入**自动模式**：用 probe 把本机上所有真实的会话
    后端都找出来，每个（状态根, agent）建一个适配器。这是「零配置」的关键
    ——用户不需要知道自己的数据在哪。

    显式 home 且 ``agent`` 为 ``*``/``all``/None 时，不再把 ``*`` 当字面路径
    拼进 ``agents/*/agent/openclaw-agent.sqlite``（P0-3），而是调用
    ``probe.agents_in(home)`` 枚举真实 agent，每个建一个适配器。

    同一个后端只保留「真正可用」的那份：SQLite 有正文表就不再走文件后端
    （否则重复计数）。
    """
    if home is None:
        return _auto_adapters(agent, paths)

    want_all = (not agent) or agent in ("*", "all")
    openclaw = []
    if want_all:
        try:
            import probe as _probe
            names = _probe.agents_in(home)
        except Exception:
            names = []
        if not names:
            names = [agent or "main"] if agent not in (None, "*", "all") else []
        for ag in names:
            openclaw.extend(_openclaw_adapters_for(home, ag))
    else:
        openclaw = _openclaw_adapters_for(home, agent)

    return openclaw + _other_adapters(home, paths)


def _other_adapters(home=None, paths=None):
    """非 OpenClaw 的框架适配器（它们的路径不随 OpenClaw 状态根变）。"""
    return [
        ClaudeCodeAdapter(home=home),
        CodexAdapter(home=home),
        GeminiCliAdapter(home=home),
        CursorAdapter(home=home),
        GenericAdapter(paths=paths, home=home),
        AntigravityAdapter(home=home),
        OpenCodeAdapter(home=home),
        ClineAdapter(home=home),
        RooCodeAdapter(home=home),
    ]


def _auto_adapters(agent="main", paths=None):
    """自动模式：自己找数据，再建适配器。

    ``agent`` 传 "*" / "all" / None 表示全要——用户没指定时，「我被 AI 用了
    多久」理应包含他所有的 agent，而不是只有叫 main 的那个。
    """
    try:
        import probe as _probe
    except Exception:
        return known_adapters(os.path.expanduser("~"), agent, paths)

    want_all = (not agent) or agent in ("*", "all")
    out, seen = [], set()

    try:
        rep = {"openclaw": [entry for entry in _probe.inventory()["sources"]
                            if entry["platform"] == "openclaw" and entry["status"] == "detected"]}
    except Exception:
        rep = {"openclaw": []}

    for item in rep.get("openclaw", []):
        ag = item.get("agent")
        if not want_all and ag != agent:
            continue
        root = item.get("root")
        # 去重键用 (数据真实路径, agent)：同一 root 双布局下的不同目录
        # 是不同数据，都要建适配器；junction/别名指向同一份的会被 realpath 收掉。
        try:
            key = (os.path.realpath(item.get("path") or root or "").lower(), ag)
        except Exception:
            key = (str(item.get("path") or root).lower(), ag)
        if key in seen:
            continue
        seen.add(key)

        if item.get("kind") == "sqlite":
            a = OpenClawSqliteAdapter(home=root, agent=ag, db_path=item.get("path"))
        else:
            # kind=jsonl：path 是 sessions 目录，回溯出它的 agents_dir，
            # 保证适配器读的就是 probe 探测到的那一份布局。
            sd = item.get("path")
            adir = os.path.dirname(os.path.dirname(sd)) if sd else None
            a = OpenClawAdapter(home=root, agent=ag, agents_dir=adir)
            if sd:
                a.dir = sd
                a.base = os.path.dirname(sd)
        if a.available():
            out.append(a)

    return out + _other_adapters(None, paths)


def discover(home=None, paths=None):
    """返回本机可用的平台名列表（仅探测，保证只读）。"""
    seen = []
    for a in known_adapters(home, paths=paths):
        if a.available() and a.platform not in seen:
            seen.append(a.platform)
    return seen


def collect(platforms=None, home=None, agent="main", paths=None,
            start=None, end=None):
    """跨框架收集，返回按时间排序的 [Rec]。platforms=None 表示全部可用平台。

    - 每个适配器异常单独记到 ``collect.errors``（P0-8 之前是静默吞掉）；
    - 跨适配器按 ``(ts, role, text[:64])`` 去重，避免 ``--path`` 落在已发现
      的 openclaw 根下时被 generic + openclaw 各算一遍（P0-8）；
    - ``start`` / ``end``（datetime.date）给定日期区间时，先调适配器的
      ``set_date_range`` 让它下推（SQLite WHERE / 逐条跳过），并在
      累加前统一再过滤一次——适配器没实现下推也不会漏数据，只慢不慢准。
    """
    from time import monotonic
    from .base import in_range
    deadline = monotonic() + 30
    record_limit = 50_000
    character_limit = 16_000_000
    characters = 0
    inspected = 0
    out = []
    errors = []
    # --path 落进已发现 openclaw 根时，跳过 generic，避免两份数据算两遍
    skip_generic = False
    if paths:
        try:
            import probe as _probe
            for p in (paths if isinstance(paths, (list, tuple)) else [paths]):
                try:
                    pr = os.path.realpath(os.path.expanduser(p)).lower()
                except Exception:
                    continue
                for item in (_probe.scan(home) or {}).get("openclaw", []):
                    root = item.get("root") or ""
                    try:
                        rr = os.path.realpath(root).lower()
                    except Exception:
                        continue
                    # 只在 --path 精确落在某个 openclaw「sessions 根」内才跳过 generic。
                    # 旧实现拿 realpath(文件) 对比未解析的 root，junction/符号链接
                    # （如 C:\recover -> D:\迁移\...）会让父目录前缀误命中，
                    # 导致 --demo / 任意 workspace 内 --path 被整体丢弃。
                    if (pr.startswith(rr + os.sep) or pr == rr) and \
                       os.path.basename(rr.rstrip(os.sep)).lower() == "sessions":
                        skip_generic = True
                    elif pr.startswith(rr + os.sep) and "sessions" in pr[len(rr):].lower().split(os.sep):
                        skip_generic = True
        except Exception:
            pass

    for a in known_adapters(home, agent, paths=paths):
        if monotonic() >= deadline:
            errors.append("扫描总耗时超过 30 秒，已提前中止")
            break
        if platforms and a.platform not in platforms:
            continue
        if skip_generic and a.platform == "generic":
            continue
        if not a.available():
            continue
        # 日期下推：先给适配器区间提示（SQLite WHERE / 逐条跳过），
        # 再累加前统一过滤一次——适配器没实现下推时结果不变，只多扫。
        try:
            a.set_date_range(start, end)
        except Exception:
            pass
        try:
            exhausted = False
            for r in a.iter_records():
                inspected += 1
                if monotonic() >= deadline or inspected > record_limit:
                    exhausted = True
                    break
                if not in_range(r.ts, start, end):
                    continue
                characters += len(r.text or "")
                if characters > character_limit:
                    exhausted = True
                    break
                out.append(r)
            if exhausted:
                errors.append("扫描已达记录条数或字符数上限，结果被截断")
                break
        except Exception as e:  # 适配器异常必须可见，不能静默吞
            errors.append("%s: %r" % (getattr(a, "platform", "?"), e))
            continue
    out.sort(key=lambda r: r.ts)

    dedup = _dedup(out)
    collect.errors = errors
    collect.conflicts = list(getattr(_dedup, "conflicts", []) or [])
    collect.conflict_clusters = list(
        getattr(_dedup, "conflict_clusters", []) or [])
    return dedup


def _norm_text(t):
    """规范化正文用于稳定 hash：压缩所有空白，避免换行/多空格造成假差异。"""
    return " ".join(str(t or "").split())


def _rec_hash(r):
    """完整规范化正文的稳定 hash。

    **不把 role/ts 混进身份**（阶段 1c 复审）：同一条正文被两个源各存一遍
    时，存储方各自写的时间戳/角色字段可能有微小差异——把 ts 算进 hash
    会把同一事件算成两条，重复计数。去重身份只认「规范化全文」。
    """
    import hashlib
    return hashlib.sha1(_norm_text(r.text).encode("utf-8", "replace")).hexdigest()


def _id_scope(r):
    """source_id 的作用域：``source_id`` 只在 (adapter 平台, 数据源) 内稳定。

    不同适配器/不同库里可能撞同一个 id 值（比如两个 sqlite 都从 1 开始
    编 message_id），直接拿裸 id 当全局键会把不相关的两条消息误删。
    作用域 = platform + 数据源（文件路径/库路径），归一 realpath。

    阶段4e 修订（Gemini must-fix-1 Tier 2）：
      ``(platform, agent_id, session_id, source_id)`` 已唯一时，不再
      把 realpath(source) 算进作用域——日志备份/移动后同一事件不再
      被双计。仅当 ``session_id`` 缺失（同 source_id 可能跨会话撞号）
      才退回 ``realpath(source)`` 兑底。
    """
    sess = getattr(r, "session_id", None)
    if sess:
        return (getattr(r, "platform", "") or "",
                "#session:%s:%s" % (getattr(r, "agent_id", None) or "",
                                      sess))
    src = getattr(r, "source", None) or ""
    try:
        src = os.path.realpath(src).lower() if src else ""
    except Exception:
        src = str(src).lower()
    return (getattr(r, "platform", "") or "", src)


def _content_scope(r):
    """无 id 记录的内容去重作用域。

    契约（阶段1d）：同一来源/同一会话内相同规范化正文才能去重；跨
    agent、跨 session、跨 source 的相同正文一律视为不同的合法发言，
    不许合并。作用域元组内任一字段缺失就退到「只跟自己比」——
    宁多留不误删。
    """
    raw_src = getattr(r, "source", None) or ""
    try:
        # 空 source 不能 realpath（会落到 cwd 造成假同源）
        src = os.path.realpath(raw_src).lower() if raw_src else ""
    except Exception:
        src = str(raw_src).lower()
    return (getattr(r, "platform", "") or "",
            getattr(r, "agent_id", None),
            getattr(r, "session_id", None),
            src)


def _scope_tuple(r):
    """事件键/冲突判定用的作用域三元组。

    ``(platform, agent_id, session_id)`` ——不含 source 路径。同一事件被
    live jsonl 与 sqlite 两个后端各存一份时 ``source`` 不同（一个文件一个
    库），但 (platform, agent, session) 相同，这正是我们要合并的场景。

    返回 tuple 中允许出现 None；调用方需要自行决定 None 算不算同作用域。
    """
    return (getattr(r, "platform", None) or None,
            getattr(r, "agent_id", None),
            getattr(r, "session_id", None))


def _scopes_compatible(sa, sb):
    """两个作用域是否可认为同一事件空间。

    规则（阶段2b 契约）：
      * platform 不相等 → 不兼容（跨平台只有 canonical registry 才能合并）
      * agent_id / session_id 双方都给出且不相等 → 不兼容
      * 一方为 None 视为「未声明」，不阻止合并（适配器没拿到这个字段不
        能反而把它当不同）——但双方都 None 时，只要 event_key 相等仍合并
        （event_key 本身由适配器显式给出，它已经承担了跨 scope 的判断）
    """
    if sa[0] != sb[0]:
        return False
    for i in (1, 2):
        va, vb = sa[i], sb[i]
        if va is not None and vb is not None and va != vb:
            return False
    return True


def _dedup(out):
    """跨适配器去重契约（阶段 2b 定稿，覆盖 1d/2a）：

    * **有 source_id**：去重键 = (platform, realpath(source), source_id)。
      同作用域同 id 同正文 → 去重；同作用域同 id **不同正文 → 两条都保留**
      并把冲突记进 ``_dedup.conflicts``，绝不静默丢数据。
    * **event_key 显式链接（已作用域化）**：适配器声明的 canonical 事件键
      不再全局去重——同一 event_key 只在 ``(platform, agent_id, session_id)``
      兼容的作用域内合并；跨 agent、跨 session、跨 platform 即便同
      event_key 同正文也**保留两条**并记 ``event_key_scope_mismatch``。
      这阻止了「不同会话恰好撞上同一个 event_key」的误合并。
    * **无 source_id 且无 event_key**：只在 ``(platform, agent_id,
      session_id, source)`` 这一窄作用域内按完整规范化正文 hash 去重。
      ``text[:64]`` 截断依旧禁止。

    ``_dedup.conflicts`` 元素为结构化 dict：
      ``{reason, platform, agent_id, session_id, event_key, source_id,
        scope, kept, cluster_key, cluster_count}``
    ``scope`` 只含 ``{platform, same_source, backend}``，不含真实路径。
    ``cluster_key`` 是冲突的稳定聚合键 ``reason|platform|backend``，
    ``cluster_count`` 是同 cluster 下冲突总数；同一类冲突（如同一组
    source_id_mismatch）会共享 cluster_key，便于上层聚合展示。
    上层（report/health_matters）输出前再走一层 redact.mask。
    """
    seen_ids = {}            # (id_scope, source_id) -> text hash
    seen_events = {}         # event_key -> [(scope_tuple, text_hash)]
    seen_content = {}        # (content_scope, text_hash) -> True
    dedup = []
    conflicts = []
    for r in out:
        try:
            hk = _rec_hash(r)
        except Exception:
            hk = None
        sid = getattr(r, "source_id", None)
        ek = getattr(r, "event_key", None)
        # 阶段2d：未登记 namespace 的 event_key 视同未声明（不跨源合并）
        if ek is not None and not _event_key_allowed(ek):
            ek = None
        plat = getattr(r, "platform", "?") or "?"
        aid = getattr(r, "agent_id", None)
        sess = getattr(r, "session_id", None)
        scope = _id_scope(r)
        sc_t = _scope_tuple(r)

        # backend 提示：源路径的扩展名或文件类型（用于审计元数据，不输出真实路径）。
        # 阶段4e：scope[1] 在 session_id 在场时是 ``#session:`` 占位
        # （不再是路径）——backend 必须直接从 ``r.source`` 判，不再从
        # scope[1] 推测，否则 jsonl/sqlite 全被错划为 ``file``。
        _src = str(getattr(r, "source", None) or "").lower()
        backend = ("sqlite" if _src.endswith(".sqlite") else
                   ("jsonl" if _src.endswith((".jsonl", ".ndjson")) else
                    ("file" if _src else "unknown")))

        def _conflict(reason, prev_scope=None, prev_source=None):
            # same_source 记录「冲突双方是否同一存储源」
            # prev_scope/prev_source 缺省时退化到「本方是否有 source」
            if prev_source is not None and scope[1]:
                same_source = (prev_source == scope[1])
            else:
                same_source = False
            # 冲突聚合键：reason + platform + backend + scope digest。
            # 阶段 2e：digest 是 (platform, agent, session, backend) 的稳定
            # sha1 前 10 位，不含原始 agent/session 字符串；同一类冲突在
            # 同 scope 下共享 cluster_key，跨 scope 冲突自动分桶、不会
            # 被「同 reason 不同会话」错误地汇总成一条。
            # 输出仍是枚举值 + 脱敏摘要，不含真实 source 路径 / 原文。
            scope_digest = _scope_digest(plat, aid, sess, backend)
            cluster_key = "%s|%s|%s|sd:%s" % (
                reason, plat or "?", backend or "unknown", scope_digest)
            conflicts.append({
                "reason": reason,
                "platform": plat,
                # agent/session 留在 dict 里给上层用，输出前由 redact.mask 过
                "agent_id": aid,
                "session_id": sess,
                "event_key": ek,
                "source_id": sid,
                "scope": {"platform": scope[0],
                          "same_source": same_source,
                          "backend": backend,
                          "digest": scope_digest},
                "kept": 2,
                "cluster_key": cluster_key,
            })

        if sid is not None:
            # 显式事件键：同 event_key 且 scope 兼容 且正文同 → 合并
            if ek is not None and ek in seen_events:
                merged = False
                mismatch = False
                scope_incompat = False
                prev_any_source = None
                for prev_scope, prev_hk, prev_src in seen_events[ek]:
                    if not _scopes_compatible(prev_scope, sc_t):
                        scope_incompat = True
                        prev_any_source = prev_any_source or prev_src
                        continue
                    prev_any_source = prev_src
                    if hk is not None and hk == prev_hk:
                        merged = True
                        break
                    mismatch = True
                if merged:
                    continue
                if mismatch:
                    _conflict("event_key_mismatch",
                              prev_source=prev_any_source)
                elif scope_incompat:
                    # 同 event_key 但所有已知 scope 都不兼容 → 不同事件
                    _conflict("event_key_scope_mismatch",
                              prev_source=prev_any_source)
            key = (scope, sid)
            if key in seen_ids:
                if hk is not None and hk == seen_ids[key][0]:
                    continue                     # 同一事件重复读取
                _conflict("source_id_mismatch",
                          prev_source=seen_ids[key][1])
            else:
                seen_ids[key] = (hk, scope[1])
            dedup.append(r)
            if ek is not None:
                seen_events.setdefault(ek, []).append((sc_t, hk, scope[1]))
            continue

        if ek is not None:
            merged = False
            mismatch = False
            scope_incompat = False
            prev_any_source = None
            if ek in seen_events:
                for prev_scope, prev_hk, prev_src in seen_events[ek]:
                    if not _scopes_compatible(prev_scope, sc_t):
                        scope_incompat = True
                        prev_any_source = prev_any_source or prev_src
                        continue
                    prev_any_source = prev_src
                    if hk is not None and hk == prev_hk:
                        merged = True
                        break
                    mismatch = True
                if merged:
                    continue
                if mismatch:
                    _conflict("event_key_mismatch",
                              prev_source=prev_any_source)
                elif scope_incompat:
                    _conflict("event_key_scope_mismatch",
                              prev_source=prev_any_source)
            else:
                seen_events[ek] = []
            dedup.append(r)
            # 阶段4e：seen_events 记原始 r.source 供 same_source 对比
            # （scope[1] 在 session_id 在场时是 #session: 占位，不再是路径）。
            raw_src = str(getattr(r, "source", None) or "").lower()
            seen_events[ek].append((sc_t, hk, raw_src))
            continue

        # 无 id 无事件键：窄作用域内容去重。
        # 阶段4e 修订（Gemini must-fix-1 Tier 3）：
        #   同 session 同文件里重复发的短消息（"continue"/"ok"/"fix it"）
        #   原 key (cscope, content_hash) 会把除第一条外全静默丢弃——
        #   typing count、session duration、catchphrase 全被低估。
        #   修复：去重键补 ts/seq——同位置重读才合并，不同时间重复发言保留。
        cscope = _content_scope(r)
        if hk is not None and (cscope[3] or cscope[2]):
            ts_key = (r.ts.isoformat()
                      if getattr(r, "ts", None) is not None else "")
            seq_key = str(getattr(r, "seq", None) or "")
            ckey = (cscope, hk, ts_key, seq_key)
            if ckey in seen_content:
                continue
            seen_content[ckey] = True
        dedup.append(r)
    # 后处理：写入 cluster_count（按 cluster_key 分组计数）
    from collections import Counter
    cl_counts = Counter(c["cluster_key"] for c in conflicts)
    for c in conflicts:
        c["cluster_count"] = cl_counts[c["cluster_key"]]
    _dedup.conflicts = conflicts
    _dedup.conflict_clusters = sorted(
        ({"cluster_key": k, "cluster_count": v,
          "reason": k.split("|", 1)[0],
          "platform": k.split("|", 2)[1] if "|" in k else "?",
          "backend": (k.rsplit("|", 2)[-2]
                      if k.count("|") >= 3 else
                      (k.rsplit("|", 1)[-1] if "|" in k else "unknown")),
          "scope_digest": (k.rsplit("|sd:", 1)[-1]
                           if "|sd:" in k else None)}
         for k, v in cl_counts.items()),
        key=lambda x: (-x["cluster_count"], x["cluster_key"]))
    return dedup


def _scope_digest(plat, aid, sess, backend):
    """冲突作用域的稳定脱敏摘要（阶段 2e）。

    计算 ``sha1(platform|agent|session|backend)`` 前 10 位十六进制。
    输入可能含真实 agent/session id —— digest 只留 hash 前缀，
    上层默认输出不会暴露原值；不同 scope 的冲突能可靠分桶，
    同 scope 的同类冲突依然共享 cluster_key。
    """
    import hashlib
    parts = [str(plat or ""), str(aid or ""), str(sess or ""),
             str(backend or "")]
    return hashlib.sha1("|".join(parts).encode("utf-8", "replace")).hexdigest()[:10]


# 已登记的 canonical event_key namespace 白名单（阶段2d 最小策略，
# 阶段2e 起加显式 register/unregister/list API，详见
# docs/canonical-event-identity.md）。适配器提供的 event_key
# 必须以其中任一前缀开头才被视为「显式 canonical 链接」；未登记的
# event_key 在 _dedup 中被视同无 canonical id（保守，不跨源合并）。
#
# 新增平台的接入约定：
#   1. 在适配器 docstring 里声明 ``event_key`` 字段映射
#      （哪个源字段 → canonical id，是否 1:1）；
#   2. 选择稳定的 namespace 前缀（``<platform>:``），避免与现有
#      ``openclaw:`` / ``openclaw-traj:`` 冲突；
#   3. 在适配器模块 import 时调用 ``register_canonical_namespace(prefix)``，
#      或由集成方在初始化阶段显式注册；
#   4. **绝不**在运行时按输入数据动态登记——白名单是设计时契约，
#      不是数据驱动；
#   5. 未登记前缀视同未声明：不报错、不合并、不警告，按 C 档内容指纹走。
_CANONICAL_SEED = (
    "openclaw:",
    "openclaw-traj:",
)
CANONICAL_NAMESPACES = tuple(_CANONICAL_SEED)


def register_canonical_namespace(prefix):
    """登记一个 canonical namespace 前缀（幂等）。

    ``prefix`` 必须以 ``:`` 结尾、长度 ≥ 2、且只含
    ``[a-z0-9][a-z0-9_-]*:`` 形态，拒绝模糊前缀（防误吞）。
    重复登记返回 False；不合法前缀抛 ``ValueError``。
    """
    if not isinstance(prefix, str) or not prefix.endswith(":"):
        raise ValueError("namespace prefix must end with ':'")
    stem = prefix[:-1]
    if len(stem) < 2 or not all(
            ch.islower() or ch.isdigit() or ch in "-_" for ch in stem):
        raise ValueError("namespace stem must be lowercase [a-z0-9_-]{2,}")
    global CANONICAL_NAMESPACES
    if prefix in CANONICAL_NAMESPACES:
        return False
    CANONICAL_NAMESPACES = CANONICAL_NAMESPACES + (prefix,)
    return True


def unregister_canonical_namespace(prefix):
    """从白名单移除一个前缀；返回是否实际移除。"""
    global CANONICAL_NAMESPACES
    if prefix in CANONICAL_NAMESPACES:
        CANONICAL_NAMESPACES = tuple(
            ns for ns in CANONICAL_NAMESPACES if ns != prefix)
        return True
    return False


def list_canonical_namespaces():
    """返回当前已登记的 canonical namespace 元组（只读副本）。"""
    return tuple(CANONICAL_NAMESPACES)


def _event_key_allowed(ek):
    """``event_key`` 是否落在已登记的 canonical namespace 白名单。"""
    if not ek or not isinstance(ek, str):
        return False
    return any(ek.startswith(ns) for ns in CANONICAL_NAMESPACES)


_dedup.conflicts = []


collect.errors = []
collect.conflicts = []
collect.conflict_clusters = []
_dedup.conflict_clusters = []
