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
from .zcode import ZCodeAdapter
from .cline_roo import ClineAdapter, RooCodeAdapter
from .devin import DevinAdapter
from .deepseek import DeepSeekAdapter
from .workbuddy import WorkBuddyAdapter
from .qoder import QoderAdapter

# 已知框架的记录目录（相对 home）——新增适配器时往这里加
CANDIDATES = {
    "openclaw":    [".openclaw/agents", "agents"],   # 两种布局：~/.openclaw 与 OPENCLAW_HOME 直指状态根
    "claude-code": ".claude/projects",
    "codex":       ".codex/sessions",
    "gemini-cli":  ".gemini",
    "cursor":      ".cursor",          # 实验：读 state.vscdb（sqlite）
    "generic":     None,               # 用户用 --path / HEALTH_CHAT_PATHS 指定
    "antigravity": ".gemini/antigravity",
    "opencode":    ".local/share/opencode",
    "zcode":       ".zcode/cli/db",
    "cline":       None,
    "roo-code":    None,
    "devin":       None,               # %APPDATA%/devin/cli 或 ~/.local/share/devin/cli
    "deepseek":    ".dsh/sessions",
    "workbuddy":   ".workbuddy/projects",
    "codebuddy":   ".codebuddy/projects",
    "qoder":       ".qoder/projects",
}

ALL_PLATFORMS = ["openclaw", "claude-code", "codex", "gemini-cli", "cursor", "generic",
                 "antigravity", "opencode", "cline", "roo-code", "zcode",
                 "devin", "deepseek", "workbuddy", "codebuddy", "qoder"]

# 平台名 → 报告里给人看的标签
PLATFORM_LABELS = {
    "openclaw": "OpenClaw",
    "claude-code": "Claude Code",
    "codex": "Codex CLI",
    "gemini-cli": "Gemini CLI",
    "cursor": "Cursor",
    "generic": "通用目录(--path)",
    "antigravity": "Antigravity",
    "opencode": "OpenCode",
    "cline": "Cline",
    "roo-code": "Roo Code",
    "zcode": "ZCode",
    "devin": "Devin",
    "deepseek": "DeepSeek",
    "workbuddy": "WorkBuddy",
    "codebuddy": "CodeBuddy",
    "qoder": "Qoder",
}

# 已检测到但读不了的工具：presence 检查（只看路径存在，不读内容），
# 在报告的「数据来源总览」里单列原因，不进适配器链。
UNSUPPORTED_TOOLS = (
    {"label": "Windsurf (Codeium Cascade)",
     "paths": (".codeium/windsurf",),
     "reason": "会话存于 protobuf/加密存储，当前版本无法解析"},
    {"label": "Grok CLI",
     "paths": (".grok/sessions/session_search.sqlite",),
     "reason": "索引库无逐条消息时间戳，无法还原时间线"},
    {"label": "Claude Desktop",
     "paths": ("AppData/Roaming/Claude",
               "Library/Application Support/Claude"),
     "reason": "会话在云端，本地无正文"},
)


def _openclaw_adapters_for(home, agent):
    """某个 (home, agent) 在所有布局下的适配器列表（双布局真合并）。

    v3.0：SQLite 与文件后端**都建**——归档会话（deleted/reset/cold）只在
    文件里，active 事件只在库里；同一事件被两边各读一遍时靠
    ``event_key=openclaw:<agent>:<message id>`` 在 collect 层去重，
    二选一不是去重手段，而是丢数据手段。
    """
    sqlites = [a for a in OpenClawSqliteAdapter.for_all_layouts(home, agent)
               if a.available()]
    files = [a for a in OpenClawAdapter.for_all_layouts(home, agent)
             if a.available()]
    for a in sqlites + files:
        a.root = home
    return sqlites + files


def known_adapters(home=None, agent="main", paths=None, deep_scan=None):
    """按优先级返回适配器列表。

    ``home`` 为 None 时进入**自动模式**：用 probe 把本机上所有真实的会话
    后端都找出来（含目录名级深扫发现的状态根），每个（状态根, agent）建
    一个适配器。这是「零配置」的关键——用户不需要知道自己的数据在哪。

    显式 home 且 ``agent`` 为 ``*``/``all``/None 时，不再把 ``*`` 当字面路径
    拼进 ``agents/*/agent/openclaw-agent.sqlite``（P0-3），而是调用
    ``probe.agents_in(home)`` 枚举真实 agent，每个建一个适配器。

    同一后端只保留「真正可用」的那份；sqlite 与文件后端并列时**两个都
    读**（归档只在文件里，事件去重靠 event_key）。
    """
    if home is None:
        return _auto_adapters(agent, paths, deep_scan=deep_scan)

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
        ZCodeAdapter(home=home),
        ClineAdapter(home=home),
        RooCodeAdapter(home=home),
        DevinAdapter(home=home),
        DeepSeekAdapter(home=home),
        WorkBuddyAdapter(home=home),
        QoderAdapter(home=home),
    ]


def _auto_adapters(agent="main", paths=None, deep_scan=None):
    """自动模式：自己找数据，再建适配器。

    ``agent`` 传 "*" / "all" / None 表示全要——用户没指定时，「我被 AI 用了
    多久」理应包含他所有的 agent，而不是只有叫 main 的那个。

    ``deep_scan`` 透传给 ``probe.inventory``：None 默认开（可被
    HEALTH_NO_DEEP_SCAN 关），False 关闭目录名级深扫。
    """
    try:
        import probe as _probe
    except Exception:
        return known_adapters(os.path.expanduser("~"), agent, paths)

    want_all = (not agent) or agent in ("*", "all")
    out, seen = [], set()

    try:
        rep = {"openclaw": [entry for entry in
                            _probe.inventory(deep_scan=deep_scan)["sources"]
                            if entry["platform"] == "openclaw" and
                            entry["status"] == "detected"]}
    except Exception:
        rep = {"openclaw": []}

    for item in rep.get("openclaw", []):
        ag = item.get("agent")
        if not want_all and ag != agent:
            continue
        root = item.get("root")
        # 去重键用 (数据真实路径, agent, kind)：同一 root 双布局下的不同目录
        # 是不同数据，都要建适配器；junction/别名指向同一份的会被 realpath 收掉。
        try:
            key = (os.path.realpath(item.get("path") or root or "").lower(),
                   ag, item.get("kind"))
        except Exception:
            key = (str(item.get("path") or root).lower(), ag, item.get("kind"))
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
        a.root = root
        # 不可用的也保留：collect 会把它标成 absent/empty，让来源总览里
        # 「有这个根但读不了」可见，而不是静默消失。
        out.append(a)

    return out + _other_adapters(None, paths)


def discover(home=None, paths=None, deep_scan=None):
    """返回本机可用的平台名列表（仅探测，保证只读）。"""
    seen = []
    for a in known_adapters(home, paths=paths, deep_scan=deep_scan):
        if a.available() and a.platform not in seen:
            seen.append(a.platform)
    return seen


def _adapter_source_hint(a):
    """适配器的数据落点提示（best-effort，不进统计也不输出真实路径的场合另算）。"""
    for attr in ("db_path", "dir"):
        v = getattr(a, attr, None)
        if v:
            return str(v)
    return None


def collect(platforms=None, home=None, agent="main", paths=None,
            start=None, end=None, progress=None, deep_scan=None):
    """跨框架收集，返回按时间排序的 [Rec]。platforms=None 表示全部可用平台。

    - 每个适配器异常单独记到 ``collect.errors``（P0-8 之前是静默吞掉）；
    - 跨适配器按 ``(ts, role, text[:64])`` 去重，避免 ``--path`` 落在已发现
      的 openclaw 根下时被 generic + openclaw 各算一遍（P0-8）；
    - ``start`` / ``end``（datetime.date）给定日期区间时，先调适配器的
      ``set_date_range`` 让它下推（SQLite WHERE / 逐条跳过），并在
      累加前统一再过滤一次——适配器没实现下推也不会漏数据，只慢不慢准。

    限额口径（阶段5a）：
    - 计数只算**在区间内、最终被保留**的记录——历史总量不再提前烧光配额；
    - 每个适配器独立计数：单源触顶记 ``truncated`` 并继续下一个适配器，
      不再 ``break`` 掉所有后续来源；
    - 全局 120 秒预算兜底：命中后当前适配器截断、其余标记 skipped。

    ``collect.source_stats``：每个适配器一条
    ``{platform, label, path, status, user_msgs, assistant_msgs,
      first_ts, last_ts, error, truncated, excluded, excluded_note}``，
    status ∈ ok / empty / absent / error / skipped——报告的「数据来源
    总览」直接消费这份清单。

    ``progress``：可调用对象或 True——每个适配器扫完打印/回调一行
    ``扫描 X … N 条 (M.Ms)``（True 时打到 stderr）。

    ``deep_scan``：OpenClaw 状态根的目录名级深扫（有界遍历，不读文件
    内容）。None → 默认开（可被 HEALTH_NO_DEEP_SCAN 环境变量否决）；
    False 时只查已知位置与显式配置根。

    ``collect.openclaw_roots``：每个 OpenClaw 状态根一行
    ``{root, agents, user_msgs, assistant_msgs, first_ts, last_ts}``，
    供报告「数据来源总览」按根展示。
    """
    from time import monotonic
    import sys
    from .base import in_range
    if progress is True:
        progress = lambda msg: print(msg, file=sys.stderr)
    elif not callable(progress):
        progress = None
    deadline = monotonic() + 120
    record_limit = 1_000_000          # 每适配器：区间内保留条数上限
    character_limit = 16_000_000      # 每适配器：区间内保留字符数上限
    out = []
    errors = []
    stats = []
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
                for item in (_probe.scan(home, deep_scan=deep_scan) or {}
                             ).get("openclaw", []):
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

    adapters = known_adapters(home, agent, paths=paths,
                              deep_scan=deep_scan)
    global_deadline_hit = False
    if progress:
        try:
            import probe as _probe
            ds = getattr(_probe.deep_scan_roots, "stats", {}) or {}
            if ds.get("ran"):
                progress("扫描 OpenClaw 数据目录 … 找到 %d 个（%.1fs%s）" % (
                    len(ds.get("found") or []),
                    ds.get("elapsed", 0.0),
                    "，已超时截断" if ds.get("truncated") else ""))
        except Exception:
            pass
    for a in adapters:
        plat = getattr(a, "platform", "?") or "?"
        entry = {"platform": plat,
                 "label": PLATFORM_LABELS.get(plat, plat),
                 "path": _adapter_source_hint(a),
                 "root": getattr(a, "root", None),
                 "agent": getattr(a, "agent", None),
                 "status": "skipped",
                 "user_msgs": 0, "assistant_msgs": 0,
                 "first_ts": None, "last_ts": None,
                 "error": None, "truncated": False,
                 "excluded": 0, "excluded_note": None}
        stats.append(entry)

        if global_deadline_hit:
            entry["error"] = "扫描总耗时超过 120 秒，未继续探测"
            continue
        if platforms and a.platform not in platforms:
            continue
        if skip_generic and a.platform == "generic":
            entry["error"] = "--path 与已发现的 openclaw 数据重叠，已跳过"
            continue
        try:
            avail = a.available()
        except Exception as e:
            entry["status"] = "error"
            entry["error"] = repr(e)
            errors.append("%s: %r" % (plat, e))
            continue
        if not avail:
            entry["status"] = "absent"
            if progress:
                progress("扫描 %s … 未发现" % entry["label"])
            continue
        entry["status"] = "empty"
        # 日期下推：先给适配器区间提示（SQLite WHERE / 逐条跳过），
        # 再累加前统一过滤一次——适配器没实现下推时结果不变，只多扫。
        try:
            a.set_date_range(start, end)
        except Exception:
            pass
        kept = 0
        kept_chars = 0
        t0 = monotonic()
        try:
            for r in a.iter_records():
                if not in_range(r.ts, start, end):
                    continue
                kept += 1
                kept_chars += len(r.text or "")
                if kept > record_limit or kept_chars > character_limit:
                    entry["truncated"] = True
                    errors.append(
                        "%s: 达到单源上限（%d 条 / %d 字符），结果被截断"
                        % (plat, record_limit, character_limit))
                    break
                if monotonic() >= deadline:
                    entry["truncated"] = True
                    global_deadline_hit = True
                    errors.append("扫描总耗时超过 120 秒，已提前中止")
                    break
                out.append(r)
                if r.role == "user":
                    entry["user_msgs"] += 1
                elif r.role == "assistant":
                    entry["assistant_msgs"] += 1
                if r.ts is not None:
                    if entry["first_ts"] is None or r.ts < entry["first_ts"]:
                        entry["first_ts"] = r.ts
                    if entry["last_ts"] is None or r.ts > entry["last_ts"]:
                        entry["last_ts"] = r.ts
            if entry["user_msgs"] or entry["assistant_msgs"]:
                entry["status"] = "ok"
        except Exception as e:  # 适配器异常必须可见，不能静默吞
            entry["status"] = "error"
            entry["error"] = repr(e)
            errors.append("%s: %r" % (plat, e))
        # 适配器自报的「程序生成过滤」计数（如 Claude Code 的 sdk/temp 排除）
        try:
            entry["excluded"] = int(getattr(a, "excluded", 0) or 0)
            entry["excluded_note"] = getattr(a, "excluded_note", None)
        except Exception:
            pass
        if progress:
            n = entry["user_msgs"] + entry["assistant_msgs"]
            extra = ""
            if entry["excluded"]:
                extra = "（另排除 %d 条程序生成记录）" % entry["excluded"]
            elif entry["status"] == "error":
                extra = "（读取失败）"
            progress("扫描 %s … %d 条%s（%.1fs）" % (
                entry["label"], n, extra, monotonic() - t0))
        continue
    out.sort(key=lambda r: r.ts)

    dedup = _dedup(out)
    collect.errors = errors
    collect.source_stats = stats
    # 每个 OpenClaw 状态根聚合一行（跨 agent × 后端），给来源总览用。
    roots_agg = {}
    for e in stats:
        if e["platform"] != "openclaw" or not e.get("root"):
            continue
        g = roots_agg.setdefault(
            e["root"], {"root": e["root"], "agents": set(),
                        "user_msgs": 0, "assistant_msgs": 0,
                        "first_ts": None, "last_ts": None,
                        "status": e["status"]})
        if e.get("agent"):
            g["agents"].add(e["agent"])
        g["user_msgs"] += e["user_msgs"]
        g["assistant_msgs"] += e["assistant_msgs"]
        for k_src, k_dst in (("first_ts", "first_ts"), ("last_ts", "last_ts")):
            v = e.get(k_src)
            if v is None:
                continue
            cur = g[k_dst]
            if cur is None or (k_dst == "first_ts" and v < cur) or \
                    (k_dst == "last_ts" and v > cur):
                g[k_dst] = v
    oc_roots = []
    for g in roots_agg.values():
        g["agents"] = sorted(g["agents"])
        oc_roots.append(g)
    oc_roots.sort(key=lambda g: -(g["user_msgs"] + g["assistant_msgs"]))
    collect.openclaw_roots = oc_roots
    collect.conflicts = list(getattr(_dedup, "conflicts", []) or [])
    collect.conflict_clusters = list(
        getattr(_dedup, "conflict_clusters", []) or [])
    return dedup


def unsupported_tools(home=None):
    """已检测到但读不了的 AI 工具（只看路径存在性，不读内容）。

    返回 ``[{"label", "path", "reason"}]``；路径不存在的工具不返回。
    """
    home = home or os.path.expanduser("~")
    out = []
    for spec in UNSUPPORTED_TOOLS:
        hit = None
        for rel in spec["paths"]:
            p = os.path.join(home, rel)
            if os.path.exists(p):
                hit = p
                break
        if hit:
            out.append({"label": spec["label"], "path": hit,
                        "reason": spec["reason"]})
    return out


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
# docs/dev/canonical-event-identity.md）。适配器提供的 event_key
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
collect.source_stats = []
collect.openclaw_roots = []
_dedup.conflict_clusters = []
