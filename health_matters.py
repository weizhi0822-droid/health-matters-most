#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · Health Matters Most
统计"人的消耗"，输出分享卡片。支持 日 / 周 / 月 / 年 四种窗口。

数据来源：OpenClaw 会话记录 agents/<agent>/sessions/*.jsonl
一条命令出图 + JSON：  python3 health_matters.py --period week

⚠️ 出图：程序化渲染只是「低保真占位」（数字准、颜值低）。
   正式卡片交给生图模型，用 promptkit.py 出提示词（默认 --model auto 自己选）。
作者：NAS Agent 🐳
"""
import argparse, glob, json, os, sys, datetime as dt

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

CN = dt.timezone(dt.timedelta(hours=8))

# 已支持的平台名白名单（health_matters/report 共用，P0-5）
KNOWN_PLATFORMS = ("auto", "all", "openclaw", "claude-code", "codex",
                   "gemini-cli", "cursor", "generic", "antigravity", "opencode",
                   "cline", "roo-code", "zcode", "devin", "deepseek",
                   "workbuddy", "codebuddy", "qoder")

# 粘贴的大块文本（日志/代码/报错）不该按「人敲的字」计价：
# 单条人类消息计入 敲字/token 的字符数封顶 4000，原值另存 chars_raw/tokens_raw。
HUMAN_MSG_CHAR_CAP = 4000

# ---------------- 可移植：不绑定任何机器的绝对路径 ----------------
def default_home():
    """会话数据根目录：优先 $OPENCLAW_HOME，否则用户 home。"""
    return os.environ.get("OPENCLAW_HOME") or os.path.expanduser("~")


def default_sessions(agent="main"):
    """仅用于“单个真实 agent 名”的场景；``*``/all 不许拼出字面 ``*`` 路径。

    四入口一致性修复：agent 为 ``*``/``all``/空时返回 None，调用方一律
    改走 adapters.collect 的枚举逻辑，不再把 ``*`` 当目录名拼进路径里。
    """
    if not agent or agent in ("*", "all"):
        return None
    return os.path.join(default_home(), ".openclaw", "agents", agent, "sessions")


# 常见 CJK 字体候选（Linux / macOS / Windows 都列上，找得到就用）
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)
_FONT_LAT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/arialbd.ttf",
)


def _first_existing(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return paths[0]


def default_font():
    return os.environ.get("HEALTH_FONT") or _first_existing(_FONT_CANDIDATES)


def default_font_lat():
    return os.environ.get("HEALTH_FONT_LAT") or _first_existing(_FONT_LAT_CANDIDATES)


DEFAULTS = {
    "out_dir": os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"),
    "agent": "main",
    "gap_min": 15,          # 相邻消息间隔 <= 15 分钟算"连续工作"
    "think_gap_min": 10,    # AI 答完 -> 人下一条，间隔 <= 10 分钟才算"人在思考"
    "theme": "warm",
}

# ---------------- 配色主题（整体配色，一套数据多套皮肤） ----------------
# bg=背景 ink=主文字 sub=次要文字 a1=主色 a2=强调色 card=卡片底 note=提醒条底
THEMES = {
    "warm":     {"cn": "暖米",   "bg": (250, 246, 238), "ink": (43, 43, 50),   "sub": (128, 128, 140),
                 "a1": (47, 179, 154), "a2": (255, 122, 89),  "card": (255, 255, 255), "note": (255, 238, 232)},
    "midnight": {"cn": "午夜",   "bg": (24, 26, 34),    "ink": (236, 238, 244), "sub": (150, 156, 170),
                 "a1": (90, 200, 250), "a2": (255, 120, 140), "card": (34, 37, 48),  "note": (40, 44, 58)},
    "morandi":  {"cn": "莫兰迪", "bg": (240, 238, 233), "ink": (70, 66, 62),   "sub": (140, 134, 126),
                 "a1": (150, 170, 150), "a2": (200, 150, 120), "card": (252, 251, 248), "note": (226, 224, 216)},
    "cyber":    {"cn": "赛博",   "bg": (12, 14, 26),    "ink": (230, 240, 255), "sub": (140, 150, 180),
                 "a1": (0, 229, 255),  "a2": (255, 0, 180),   "card": (22, 26, 44),  "note": (30, 34, 58)},
    "forest":   {"cn": "森系",   "bg": (240, 244, 236), "ink": (46, 56, 44),   "sub": (120, 132, 116),
                 "a1": (76, 140, 90),  "a2": (210, 140, 70),  "card": (255, 255, 255), "note": (228, 238, 222)},
    "sunset":   {"cn": "落日",   "bg": (255, 244, 235), "ink": (58, 40, 40),   "sub": (150, 120, 110),
                 "a1": (255, 140, 90), "a2": (220, 80, 110),  "card": (255, 255, 255), "note": (255, 228, 214)},
}

PERIOD_CN = {"day": "本日", "week": "本周", "month": "本月", "year": "年度",
             "all": "全部"}
GRADE_LABEL = {"day": "本日健康评级", "week": "本周健康评级",
               "month": "本月健康评级", "year": "年度健康评级"}


# ---------------- 读取 ----------------
def _text_of(c):
    """从 message.content（str 或 content 数组）提取纯文本。"""
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(x.get("text", "") for x in c
                        if isinstance(x, dict) and x.get("type") == "text")
    return ""


# 运行时注入的"伪 user 消息"前缀 —— 收口为共享常量。
# P0-1 NAS 实测：两份前缀表曾分叉，adapters/base.py 有 openclaw 专属前缀
# 而这里没有，导致 `A background task completed.` 这类伪 user 消息被算成
# 真人指令。现在两边引用同一份 RUNTIME_INJECTED_PREFIXES，杜绝再分叉。
try:
    from adapters.base import RUNTIME_INJECTED_PREFIXES as _SYSTEM_PREFIXES
except Exception:
    # adapters 不可用时的最低限度兜表（与 adapters.base 保持同步）
    _SYSTEM_PREFIXES = (
        "[OpenClaw",
        "[Subagent Context]",
        "[Subagent Task]",
        "[Subagent Result]",
        "[Runtime Context]",
        "[System Message]",
        "A background task completed.",
        "A background task failed.",
    )


def _is_system(c):
    """判断一条 user 角色的消息其实是系统/运行时注入，而非真人输入。

    P0-1：直接委托 adapters.base.is_system（包含中段扫描与大小写不敏感）；
    adapters 不可用时退到本地前缀表实现。
    """
    try:
        from adapters.base import is_system as _impl
        return _impl(c)
    except Exception:
        pass
    c = c or ""
    s = c.lstrip()
    s_lower = s.lower()
    for p in _SYSTEM_PREFIXES:
        if s_lower.startswith(p.lower()):
            return True
    if "<<<BEGIN_OPENCLAW_INTERNAL_CONTEXT>>>" in c:
        return True
    if "<<<END_OPENCLAW_INTERNAL_CONTEXT>>>" in c:
        return True
    if "heartbeat poll" in s[:40]:
        return True
    return False


def load_records(sessions_dir):
    """读全部会话，返回按时间排序的 [(ts, role, text)]（user + assistant，已滤系统消息）。

    统一走适配器链，保证与 --platform 完全是同一套取数逻辑。
    旧实现自己只读 *.jsonl 并跳过 .trajectory.jsonl，结果是：
      * 会话被清理过的机器 → 一份数据都读不到（report 全空）
      * 用 SQLite 后端的实例 → 完全读不到（正文不在文件里）
    这两个坑都在这段代码里踩过，别再自建一套。
    """
    from adapters import collect as _collect

    # 目录形如 <home>/.openclaw/agents/<agent>/sessions 或 <home>/agents/<agent>/sessions
    d = os.path.normpath(sessions_dir)
    agent = "main"
    home = None
    if os.path.basename(d) == "sessions":
        agent = os.path.basename(os.path.dirname(d)) or "main"
        parent = os.path.dirname(os.path.dirname(d))
        # parent 可能是 .../agents 或 .../.openclaw/agents
        if os.path.basename(parent) == "agents":
            home = os.path.dirname(parent)

    try:
        recs = _collect({"openclaw"}, home, agent)
        if not recs:
            # 布局不常规时退回直接用给定目录
            from adapters.openclaw import OpenClawAdapter
            ad = OpenClawAdapter(home=home, agent=agent)
            ad.dir = sessions_dir
            ad.base = os.path.dirname(sessions_dir)
            recs = list(ad.iter_records())
    except Exception:
        return []
    out = [(r.ts, r.role, r.text) for r in recs]
    out.sort(key=lambda r: r[0])
    return out


def parse_day(sessions_dir, day, gap_min=15):
    """（兼容旧调用）返回某天的人类消息 [(t, text)]。"""
    return [(t, c) for t, role, c in load_records(sessions_dir)
            if role == "user" and t.date() == day]


def _selected_missing_platforms(platforms, found, paths=None):
    """返回 (选中的已知平台, 选中但本次没读到数据的平台)。

    仅做确定性推导，不做二次探测：
    - ``auto``（未显式选择）→ 没有「已选」概念，missing 恒空。
    - ``all`` → 以 ``adapters.discover.ALL_PLATFORMS`` 为全集口径；
    - 逗号分隔 → 只计 KNOWN_PLATFORMS 内的名字（未知名在 main 已拒掉）；
      ``--path`` 下的 ``generic`` 视为路径命中，不再列入 missing；
    - ``found`` 可以是平台名集合/列表，或带 ``.platform`` 的 Rec 列表。
    """
    sel_raw = (platforms or "auto").strip()
    if sel_raw in ("auto", ""):
        return [], []
    if sel_raw == "all":
        try:
            from adapters.discover import ALL_PLATFORMS
            selected = list(ALL_PLATFORMS)
        except Exception:
            selected = [p for p in KNOWN_PLATFORMS if p not in ("auto", "all")]
    else:
        selected = [x.strip() for x in sel_raw.split(",") if x.strip()]
    selected = [p for p in selected if p in KNOWN_PLATFORMS
                and p not in ("auto", "all")]
    seen = set()
    for f in (found or []):
        seen.add(getattr(f, "platform", f))
    missing = [p for p in selected if p not in seen]
    if paths and "generic" in missing:
        # --path 存在但 generic 没读到 → 数据为空由上层报错，不归咎「来源缺失」
        missing = [p for p in missing if p != "generic"]
    return selected, missing


def _terms_block(records):
    """从同一份已收集记录里的真人 user 输入算「常用语」。

    返回 ``(terms, meta)``：``terms`` 是 ``[{word, count}]``；``meta``
    是开放 n-gram 抽取的方法、来源平台覆盖与过滤计数。只输出聚合短语，
    不输出原文；keywords.py 不可用时返回 (None, None)。
    """
    try:
        import keywords as _kw
    except Exception:
        return None, None
    try:
        a = _kw.extract_real_phrases(records)
    except Exception:
        return None, None
    return a.get("terms") or [], a


def collect_recs(agent, platforms, sessions, home, start, end, paths=None,
                 progress=None, deep_scan=None):
    """按平台选择记录来源，返回窗口内的 [Rec]（保留 platform 字段）。"""
    sel_raw = (platforms or "auto").strip()

    # 显式 --path + platform 未指定（auto）时：只读用户给的通用目录，
    # 不把默认 home 自动扫描 / HEALTH_CHAT_PATHS / platform fallback 混进来。
    # 用户给了 --path 就是在说「别处不要看」（P0-4 复审）。
    if paths and sel_raw in ("auto", ""):
        sel_raw = "generic"

    # auto：先探测本机到底有什么，避免默认绑死 OpenClaw
    if sel_raw in ("auto", ""):
        try:
            from adapters import discover as _discover
            found = _discover(home, paths=paths, deep_scan=deep_scan)
        except Exception:
            found = []
        if not found:
            found = ["openclaw"]
        sel_raw = "openclaw" if found == ["openclaw"] else ",".join(found)

    # 注意：这里曾经有一条「openclaw 快路径」直接读 sessions/*.jsonl，
    # 绕过了适配器链，结果在 SQLite 后端的实例上永远读到空。现已删除，
    # 所有平台统一走 adapters.collect。
    from adapters import collect
    sel = None if sel_raw == "all" else {x.strip() for x in sel_raw.split(",") if x.strip()}
    # start/end 一并传下去：SQLite 适配器把它下推成 WHERE，少扫少攒；
    # collect 内部累加前还会再过滤一次，数值口径不变。
    recs = collect(sel, home, agent, paths=paths, start=start, end=end,
                   progress=progress, deep_scan=deep_scan)
    return [r for r in recs if start <= r.ts.date() <= end]


def collect_events(agent, platforms, sessions, home, start, end, paths=None):
    """按平台选择记录来源，返回 ([events], {platforms})。

    platforms 支持：
      auto（默认）—— 自动发现本机所有可用平台
      openclaw    —— 只读 OpenClaw（走快路径）
      all         —— 所有可用适配器
      逗号分隔     —— 指定平台
    """
    recs = collect_recs(agent, platforms, sessions, home, start, end, paths=paths)
    ev = [(r.ts, r.role, r.text) for r in recs]
    plats = {r.platform for r in recs}
    return ev, plats


def _cn_time(t):
    """把 aware/naive datetime 统一折到 GMT+8；naive 按报告口径视为 GMT+8。"""
    if t is None:
        return None
    if t.tzinfo is None:
        return t.replace(tzinfo=CN)
    return t.astimezone(CN)


def night_clock_minutes(t):
    """「熬夜钟」分钟数：00:00–05:00 记作前一日的 24:00–29:00。

    这里的右端沿用产品既有熬夜区 ``hour < 5``（即 00:00–04:59；
    文案里的 05:00 是自然语言终点/开区间）。这样「最晚一次」与
    24 小时柱状图的红色熬夜区使用同一小时口径、同一 GMT+8 时区。
    """
    local = _cn_time(t)
    if local is None:
        return None
    hour = local.hour + (24 if local.hour < 5 else 0)
    return (hour * 60 + local.minute + local.second / 60.0 +
            local.microsecond / 60000000.0)


def latest_on_night_clock(times):
    """按熬夜语义取整段统计期里「最晚」的一次人类活动。

    比较的第一键是当夜钟点而不是日历先后：01:37（熬夜钟 25:37）
    比 23:50 更晚；若钟点完全相同，再取日期较新的那次作代表。
    返回统一折算到 GMT+8 的 datetime；无输入返回 None。
    """
    best = None
    best_key = None
    for t in times or []:
        local = _cn_time(t)
        if local is None:
            continue
        mins = night_clock_minutes(local)
        key = (mins, local.date().toordinal())
        if best_key is None or key > best_key:
            best_key = key
            best = local
    return best


def breakdown_stats(recs):
    """从窗口内 Rec 计算分享卡用的派生指标（全部基于真实记录，无数据则缺省）。

    返回 dict：
      by_platform        —— {平台: {"messages": n, "tokens": est}}（人类消息口径）
      by_hour            —— 24 长度人类消息小时分布（GMT+8）
      late_night_msgs    —— 23:00–05:00 人类消息数
      night_latest_time  —— 按熬夜钟计算的整窗最晚人类活动时间（GMT+8）
      ai_msgs/ai_chars   —— AI 侧条数与字数（供人机杠杆等字段）
    """
    human = [(_cn_time(r.ts), r.text) for r in recs if r.role == "user"]
    by_platform = {}
    for r in recs:
        if r.role != "user":
            continue
        slot = by_platform.setdefault(r.platform or "unknown",
                                      {"messages": 0, "tokens": 0})
        slot["messages"] += 1
        slot["tokens"] += est_tokens((r.text or "")[:HUMAN_MSG_CHAR_CAP])

    by_hour = [0] * 24
    late = 0
    for t, _ in human:
        by_hour[t.hour] += 1
        if t.hour >= 23 or t.hour < 5:
            late += 1
    night_latest = latest_on_night_clock([t for t, _ in human])
    ai = [(_cn_time(r.ts), r.text) for r in recs if r.role == "assistant"]
    return {
        "by_platform": by_platform,
        "by_hour": by_hour,
        "late_night_msgs": late,
        "night_latest_time": night_latest,
        "night_latest_minutes": (round(night_clock_minutes(night_latest), 2)
                                 if night_latest else None),
        "ai_msgs": len(ai),
        "ai_chars": sum(len(c) for _, c in ai),
    }


# ---------------- 计算 ----------------
def est_tokens(s: str) -> int:
    cjk = sum(1 for c in s if '\u4e00' <= c <= '\u9fff')
    other = len(s) - cjk
    return int(cjk / 1.5 + other / 4)


def _think_minutes(events, gap_min):
    """人对着 AI 的回复思考/操作的时间：assistant 活动 -> 下一条 user，间隔 <= 阈值。"""
    total, last_asst = 0.0, None
    for t, role, _ in events:
        if role == "assistant":
            last_asst = t
        else:  # user
            if last_asst is not None:
                g = (t - last_asst).total_seconds() / 60
                if 0 <= g <= gap_min:
                    total += g
            last_asst = None
    return total


def _streaks(times, gap_min):
    blocks, cur = [], [times[0]]
    for t in times[1:]:
        if (t - cur[-1]).total_seconds() <= gap_min * 60:
            cur.append(t)
        else:
            blocks.append(cur); cur = [t]
    blocks.append(cur)
    return blocks


def compute_window(events, gap_min=15, think_gap_min=10):
    """统一窗口聚合（日/周/月/年复用）。events 已按时间排序。"""
    human = [(t, c) for t, r, c in events if r == "user"]
    if not human:
        return None
    times = [t for t, _ in human]
    chars_raw = sum(len(c) for _, c in human)
    chars = sum(min(len(c), HUMAN_MSG_CHAR_CAP) for _, c in human)
    tokens_raw = sum(est_tokens(c) for _, c in human)
    tokens = sum(est_tokens(c[:HUMAN_MSG_CHAR_CAP]) for _, c in human)
    blocks = _streaks(times, gap_min)
    longest = max(blocks, key=lambda b: b[-1] - b[0])
    # 活跃时长（去空窗）：各「连续工作块」跨度之和；块间 > gap_min 的空窗不计
    active_min = sum((b[-1] - b[0]).total_seconds() / 60 for b in blocks)
    first, last = times[0], times[-1]

    byday = {}
    for t, _ in human:
        byday.setdefault(t.date(), []).append(t)
    day_spans = {d: (min(v), max(v)) for d, v in byday.items()}
    total_span = sum((mx - mn).total_seconds() / 60 for mn, mx in day_spans.values())
    late_days = [d for d, (mn, mx) in day_spans.items() if mx.hour >= 23 or mx.hour < 5]
    latest_day = max(day_spans, key=lambda d: day_spans[d][1])
    night_latest = latest_on_night_clock(times)

    return {
        "count": len(human),
        "chars": chars,
        "chars_raw": chars_raw,
        "tokens": tokens,
        "tokens_raw": tokens_raw,
        "char_cap": HUMAN_MSG_CHAR_CAP,
        "first": first,
        "last": last,
        "span_min": (last - first).total_seconds() / 60,
        "total_span_min": total_span,
        "active_min": active_min,
        "active_days": len(byday),
        "longest_min": (longest[-1] - longest[0]).total_seconds() / 60,
        "longest_count": len(longest),
        "longest_from": longest[0],
        "longest_to": longest[-1],
        "blocks": len(blocks),
        "late_days": len(late_days),
        "latest_day": latest_day,
        "latest_time": day_spans[latest_day][1],
        "night_latest_time": night_latest,
        "night_latest_minutes": (round(night_clock_minutes(night_latest), 2)
                                 if night_latest else None),
        "think_min": _think_minutes(events, think_gap_min),
    }


# 兼容旧接口
def compute(msgs, gap_min=15):
    if not msgs:
        return None
    ev = [(t, "user", c) for t, c in msgs]
    return compute_window(ev, gap_min, DEFAULTS["think_gap_min"])


# ---------------- 文案 / 评级 ----------------
def health_line(s, period="day"):
    if period == "day":
        last = s["last"].hour + s["last"].minute / 60
        if last >= 23 or last < 5:
            return f"都 {s['last'].strftime('%H:%M')} 了还在敲，身体是自己的，早点睡"
        if s["longest_min"] >= 60:
            return f"一口气连坐 {s['longest_min']:.0f} 分钟，起来倒杯水走两步"
        if s["span_min"] >= 12 * 60:
            return f"从 {s['first'].strftime('%H:%M')} 到 {s['last'].strftime('%H:%M')} 都有你，记得歇会儿"
        if s["tokens"] >= 2000:
            return "今天说的话有点多，键盘也需要休息"
        return "今天节奏还行，继续保持"

    u = {"week": "这周", "month": "这个月", "year": "这一年"}.get(period, "这段时间")
    if s["late_days"] >= 3:
        return f"{u}你有 {s['late_days']} 天熬到半夜，早点睡，身体是自己的"
    if s["longest_min"] >= 90:
        return f"一口气连坐 {s['longest_min']:.0f} 分钟，起来走两步"
    if s["active_days"] >= 5:
        return f"{s['active_days']} 天都有你，记得留点时间给自己"
    if s["count"] >= 100:
        return f"{u}是真的投入，辛苦了，也歇会儿"
    return f"{u}节奏还行，继续保持"


def grade(s, period="day"):
    score = 100
    if period == "day":
        last = s["last"].hour + s["last"].minute / 60
        if last >= 23 or last < 5:
            score -= 30
        if s["longest_min"] >= 90:
            score -= 25
        elif s["longest_min"] >= 45:
            score -= 12
        if s["span_min"] >= 14 * 60:
            score -= 15
        if s["tokens"] >= 3000:
            score -= 10
    else:
        if s["late_days"] >= 4:
            score -= 35
        elif s["late_days"] >= 2:
            score -= 18
        if s["longest_min"] >= 120:
            score -= 25
        elif s["longest_min"] >= 60:
            score -= 12
        if s["tokens"] >= 15000:
            score -= 10
    score = max(score, 5)
    for th, g in [(85, "优秀"), (65, "还行"), (40, "注意"), (0, "危险")]:
        if score >= th:
            return g
    return "危险"


# ---------------- 渲染 ----------------
def render_card(model, out_path, cjk_path, lat_path, theme="warm"):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        sys.stderr.write(
            "✗ 需要 Pillow 才能出图（可选依赖）：pip install Pillow\n"
            "  · 只想要数据 → --no-image\n"
            "  · 零依赖入口 → report.py --demo\n")
        raise SystemExit(2)

    W, H = 1080, 1440
    th = THEMES.get(theme, THEMES["warm"])
    BG = th["bg"]; INK = th["ink"]; SUB = th["sub"]
    TEAL = th["a1"]; CORAL = th["a2"]; CARD = th["card"]; PINK = th["note"]

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _c = {}

    def font(path, size):
        k = (path, size)
        if k not in _c:
            _c[k] = ImageFont.truetype(path, size)
        return _c[k]

    def ffor(ch, size):
        return font(cjk_path if ord(ch) >= 0x2E80 else lat_path, size)

    def tw(text, size):
        return sum(d.textlength(ch, font=ffor(ch, size)) for ch in text)

    def text(x, y, t, size, fill):
        for ch in t:
            f = ffor(ch, size)
            d.text((x, y), ch, font=f, fill=fill)
            x += d.textlength(ch, font=f)

    def rtext(rx, y, t, size, fill):
        text(rx - tw(t, size), y, t, size, fill)

    def wrap(t, size, maxw):
        lines, cur = [], ""
        for ch in t:
            if tw(cur + ch, size) > maxw and cur:
                lines.append(cur); cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines

    M = 80
    d.rectangle([0, 0, W, 14], fill=TEAL)
    text(M, 84, model["title"], 78, INK)
    text(M, 202, model["subtitle"], 34, SUB)

    # 平台徽标（右上角小圆标）
    plats = model.get("platforms") or []
    if plats and not model.get("empty"):
        PL = {"openclaw": "OpenClaw", "claude-code": "Claude Code",
              "codex": "Codex", "gemini-cli": "Gemini"}
        bh = 46
        bx = W - M
        by = 196
        for pk in reversed(plats):
            lab = PL.get(pk, pk)
            bw2 = tw(lab, 26) + 32
            d.rounded_rectangle([bx - bw2, by, bx, by + bh], radius=bh / 2, fill=(236, 243, 241))
            text(bx - bw2 + 16, by + 10, lab, 26, TEAL)
            bx -= bw2 + 12

    if model.get("empty"):
        text(M, 360, model.get("empty_text", "这段时间还没有对话记录"), 46, SUB)
        text(M, 440, "去歇着，也是极好的", 30, SUB)
        img.save(out_path); return out_path

    # HERO 卡片
    d.rounded_rectangle([M, 288, W - M, 640], radius=40, fill=CARD)
    text(M + 52, 330, model["hero_label"], 34, SUB)
    hv = model["hero_value"]
    hu = model["hero_unit"]
    hero_avail = W - 2 * M - 104
    hv_size = 172
    while hv_size > 96 and (tw(hv, hv_size) + tw(hu, 54) + 24) > hero_avail:
        hv_size -= 8
    text(M + 52, 378, hv, hv_size, CORAL)
    text(M + 52 + tw(hv, hv_size) + 24, 378 + (hv_size - 54) * 0.9, hu, 54, CORAL)
    text(M + 52, 578, model["hero_sub"], 34, SUB)
    rtext(W - M - 52, 334, model["grade_label"], 30, SUB)
    rtext(W - M - 52, 384, model["grade"], 72, INK)

    # 小指标（2~4 个自适应，数字自适应字号防溢出）
    y = 692
    gap = 28
    items = model["items"]
    n = len(items)
    bw = (W - 2 * M - (n - 1) * gap) // n
    inner = bw - 52
    for i, (lab, val, unit) in enumerate(items):
        x = M + i * (bw + gap)
        d.rounded_rectangle([x, y, x + bw, y + 200], radius=30, fill=CARD)
        text(x + 26, y + 30, lab, 28, SUB)
        vsz = 74
        while vsz > 40 and tw(val, vsz) > inner:
            vsz -= 6
        text(x + 26, y + 84 + (74 - vsz) * 0.8, val, vsz, TEAL)
        text(x + 26, y + 152, unit, 30, SUB)

    # 一句话健康提醒
    y2 = 940
    lines = wrap(model["note"], 38, W - 2 * M - 80)
    bh = 60 + len(lines) * 58
    d.rounded_rectangle([M, y2, W - M, y2 + bh], radius=30, fill=PINK)
    for i, ln in enumerate(lines):
        text(M + 40, y2 + 40 + i * 58, ln, 38, CORAL)

    for i, ft in enumerate(model["footers"]):
        text(M, H - 128 + i * 48, ft, 30 if i == 0 else 26, SUB)

    img.save(out_path)
    return out_path


# ---------------- 周期 / 模型 ----------------
def resolve_range(period, anchor):
    if period == "all":
        # 全历史：不绑 anchor，取一个能包住所有本地日志的区间
        start, end = dt.date(2000, 1, 1), dt.date(2100, 12, 31)
        label = "all"
        line = "全部历史 · 人类消耗总报告"
    elif period == "day":
        start = end = anchor
        label = anchor.strftime("%Y-%m-%d")
        line = f"{anchor.strftime('%Y.%m.%d')} · 本日人类消耗报告"
    elif period == "week":
        start = anchor - dt.timedelta(days=anchor.weekday())
        end = start + dt.timedelta(days=6)
        iso = start.isocalendar()
        label = f"{iso[0]}-W{iso[1]:02d}"
        line = f"{start.strftime('%Y.%m.%d')} - {end.strftime('%m.%d')} · 本周人类消耗报告"
    elif period == "month":
        start = anchor.replace(day=1)
        end = (start + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        label = start.strftime("%Y-%m")
        line = f"{start.year} 年 {start.month} 月 · 本月人类消耗报告"
    else:  # year
        start = anchor.replace(month=1, day=1)
        end = anchor.replace(month=12, day=31)
        label = start.strftime("%Y")
        line = f"{start.year} 年 · 年度人类消耗报告"
    return start, end, label, line


def build_model(period, s, start, end, line, platforms=None):
    if not s:
        return {"title": "健康最重要", "subtitle": line, "empty": True}
    g = grade(s, period)
    if period == "day":
        hero_val = f"{s['active_min'] / 60:.1f}"
        hero_unit = "小时"
        hero_label = "被 AI 拽住的时长（活跃）"
        hero_sub = f"{s['first'].strftime('%H:%M')} -> {s['last'].strftime('%H:%M')}（去空窗）"
        items = [("你按下的指令", str(s["count"]), "条"),
                 ("你自己敲的字", str(s["chars"]), "字"),
                 ("最长连坐", f"{s['longest_min']:.0f}", "分钟"),
                 ("你为它想的(估)", f"{s['think_min']:.0f}", "分钟")]
        footers = [f"人的输出 token ≈ {s['tokens']} · 在线跨度 {s['span_min'] / 60:.1f}h",
                   "健康最重要 · 由 OpenClaw 会话记录生成 · 开源"]
    else:
        hero_val = f"{s['active_min'] / 60:.1f}"
        hero_unit = "小时"
        hero_label = "被 AI 拽住的时长（活跃·去空窗）"
        hero_sub = f"{start.strftime('%m.%d')} - {end.strftime('%m.%d')} · 活跃 {s['active_days']} 天"
        items = [("你按下的指令", str(s["count"]), "条"),
                 ("你自己敲的字", str(s["chars"]), "字"),
                 ("最长连坐", f"{s['longest_min']:.0f}", "分钟"),
                 ("活跃天数", str(s["active_days"]), "天")]
        footers = [f"人在线 token ≈ {s['tokens']} · 在线跨度累计 {s['total_span_min'] / 60:.0f}h · 最晚 {s['latest_day'].strftime('%m.%d')} {s['latest_time'].strftime('%H:%M')}",
                   "健康最重要 · 由 OpenClaw 会话记录生成 · 开源"]
    if platforms:
        pass  # 平台已作为右上角徽标渲染，这里不再重复写入 footer
    return {
        "title": "健康最重要", "subtitle": line,
        "platforms": sorted(platforms or []),
        "hero_label": hero_label, "hero_value": hero_val,
        "hero_unit": hero_unit, "hero_sub": hero_sub,
        "grade_label": GRADE_LABEL[period], "grade": g,
        "items": items, "note": health_line(s, period), "footers": footers,
    }


def _jsonable(s):
    if s is None:
        return None
    out = {}
    for k, v in s.items():
        out[k] = v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else v
    return out


def main():
    ap = argparse.ArgumentParser(description="健康最重要 · 人类消耗统计卡")
    ap.add_argument("--period", choices=["day", "week", "month", "year"], default="day")
    ap.add_argument("--date", default=None, help="锚点日期 YYYY-MM-DD（GMT+8），默认今天")
    ap.add_argument("--agent", default=DEFAULTS["agent"])
    ap.add_argument("--sessions", default=None)
    ap.add_argument("--platform", default="auto",
                    help="auto（自动发现）| all | openclaw | 逗号分隔(claude-code,codex,gemini-cli)")
    ap.add_argument("--path", default=None,
                    help="通用目录/文件：任何存 JSONL/JSON 对话的路径（多个用系统路径分隔符隔开）")
    ap.add_argument("--home", default=None, help="各框架记录目录的上级 home，默认 $OPENCLAW_HOME 或 ~")
    ap.add_argument("--gap-min", type=float, default=DEFAULTS["gap_min"])
    ap.add_argument("--think-gap-min", type=float, default=DEFAULTS["think_gap_min"])
    ap.add_argument("--theme", default=DEFAULTS["theme"], choices=list(THEMES.keys()),
                    help="整体配色主题: " + ", ".join(f"{k}({v['cn']})" for k, v in THEMES.items()))
    ap.add_argument("--font", default=default_font())
    ap.add_argument("--font-lat", default=default_font_lat())
    ap.add_argument("--out", default=None)
    ap.add_argument("--json-out", default=None)
    ap.add_argument("--no-image", action="store_true", help="只出 JSON，不出图")
    ap.add_argument("--json", action="store_true",
                    help="把结构化 JSON 打到 stdout（与 report.py --json 同语义：\n"
                         "默认精简，dedup.conflicts 详情落到 dedup-<label>.json，\n"
                         "要看全部请加 --verbose；仍会同时写 out/health-<label>.json）")
    ap.add_argument("--verbose", action="store_true",
                    help="--json 时带上完整 dedup.conflicts 明细（默认精简）")
    ap.add_argument("--raw", action="store_true",
                    help="dedup 冲突元数据不脱敏（默认已脱敏 event_key/source_id/路径/数字/凭据）")
    a = ap.parse_args()
    agent_selected = any(arg == "--agent" or arg.startswith("--agent=") for arg in sys.argv[1:])
    if a.platform == "auto" and (agent_selected or a.home) and not a.path:
        a.platform = "openclaw"

    if not (a.path or a.home or a.platform != "auto" or a.agent != ap.get_default("agent")) and not a.date:
        try:
            import probe as _probe
            _inv = _probe.inventory()
            _safe = _probe.describe_inventory(_inv, default_period=a.period)
        except Exception as e:
            _safe = ("本机数据清点失败：{}\n"
                     "请显式给 --platform / --agent / --home / --path /"
                     " --period 后重试。".format(e))
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        print(_safe)
        return 0

    if getattr(a, "raw", False):
        sys.stderr.write(
            "⚠️ --raw 已开启：dedup 冲突元数据（event_key/source_id/agent_id/session_id）\n"
            "    将保留原值，可能含路径片段/open_id/token 等敏感信息，分享前请先自行检查。\n")

    # 显式参数校验（P0-5 / P1-2）：非法 --date / 未知 --platform / 无效路径
    # 要在「写看起来合法的 JSON」之前就 fail loudly，exit=2。
    if a.date:
        try:
            dt.datetime.strptime(a.date, "%Y-%m-%d")
        except ValueError:
            sys.stderr.write(
                "✗ --date 需要形如 2026-10-22 的日期，当前是 {!r}\n".format(a.date))
            sys.exit(2)

    sel_raw = (a.platform or "auto").strip()
    if sel_raw not in ("auto", "all", ""):
        _given = {x.strip() for x in sel_raw.split(",") if x.strip()}
        _bad = _given - set(KNOWN_PLATFORMS) - {"auto", "all"}
        if _bad:
            sys.stderr.write(
                "✗ 未知 --platform：{}（可选：{}）\n".format(
                    ",".join(sorted(_bad)), ", ".join(KNOWN_PLATFORMS)))
            sys.exit(2)

    def _bad_path(p):
        try:
            return not os.path.exists(os.path.expanduser(p))
        except Exception:
            return True

    if a.home and _bad_path(a.home):
        sys.stderr.write(
            "✗ 您指定的 --home 路径不存在：{!r}\n"
            "  （不给 --home 时会自动探测，给了就只认你给的这个位置）\n".format(a.home))
        sys.exit(2)
    if a.path:
        _plist = [p for p in str(a.path).split(os.pathsep) if p]
        for _p in _plist:
            if _bad_path(_p):
                sys.stderr.write(
                    "✗ 您指定的 --path 不存在：{!r}\n"
                    "  （通用路径只认真实存在的目录/文件）\n".format(_p))
                sys.exit(2)

    for _out_arg in (a.out, a.json_out):
        if _out_arg:
            _d = os.path.dirname(os.path.abspath(os.path.expanduser(_out_arg)))
            try:
                os.makedirs(_d, exist_ok=True)
            except OSError as e:
                sys.stderr.write("✗ 输出目录 {!r} 创建失败：{}\n".format(_d, e))
                sys.exit(2)

    if not (a.path or a.home or a.platform != "auto" or a.agent != ap.get_default("agent")):
        import probe
        print(probe.describe_inventory(probe.inventory(a.home), default_period=a.period))
        return 0

    anchor = (dt.datetime.strptime(a.date, "%Y-%m-%d").date() if a.date
              else dt.datetime.now(CN).date())
    start, end, label, line = resolve_range(a.period, anchor)
    sess = a.sessions or default_sessions(a.agent)

    # load_records(sess) 旧调用已删：sess 只代表“用户显式给的 sessions 目录”，
    # agent=* 时为 None；统一数据通路在 collect_events → adapters.collect。
    recs = collect_recs(a.agent, a.platform, sess, a.home, start, end,
                        paths=getattr(a, 'path', None))
    events = [(r.ts, r.role, r.text) for r in recs]
    platforms = {r.platform for r in recs}
    s = compute_window(events, a.gap_min, a.think_gap_min)

    # 空数据保护（P0-5）：不再写「看起来合法」的空 JSON 然后 exit=0。
    # 147 字节空报告是最坏的失败方式——用户分不清是「跑通了但没数据」还是
    # 「参数给错了」。现在没数据就 exit=2 + 人话。
    if not s:
        sys.stderr.write(
            "✗ 选定周期内没有读到对话数据（platform={}，agent={}）。\n"
            "  · 想先看看有什么 → python3 report.py --doctor\n"
            "  · 想换个周期     → --period week|month|year\n"
            "  · 想只验证安装   → python3 report.py --demo\n".format(
                a.platform, a.agent))
        sys.exit(2)

    payload = {"period": a.period, "label": label,
               "range": [start.isoformat(), end.isoformat()],
               "agent": a.agent, "platforms": sorted(platforms),
               "human": _jsonable(s)}
    # 分享卡字段契约：平台排行 / 24h 分布 / 深夜占比全部来自真实记录，
    # 由 card_html 直接消费；缺记录时字段留空数组/零值，由前端显式标注「未统计」。
    payload["human"].update(_jsonable(breakdown_stats(recs)))

    # 常用语从同一份已收集记录里的真人 user 输入做开放 n-gram 统计；
    # 缺失来源按「显式选择的平台 vs 实际读到数据的平台」确定性推导。
    _terms, _kwres = _terms_block(recs)
    if _terms is not None:
        payload["human"]["terms"] = _terms
    if _kwres is not None:
        payload["keywords"] = _kwres
    _sel, _missing = _selected_missing_platforms(a.platform, platforms,
                                                 paths=getattr(a, "path", None))
    if _sel:
        payload["scope"] = {"selected_platforms": _sel,
                            "missing_platforms": _missing}
    if _missing:
        payload["missing_sources"] = _missing
    # 阶段2b：复用 report._conflicts_safe —— event_key/source_id/agent_id/
    # session_id 默认走 redact.mask，不出现真实路径或原文；--raw 才透传。
    try:
        from report import (_conflicts_safe as _cs,
                            _collect_errors as _ce,
                            _conflict_clusters_safe as _ccs)
        _raw_flag = bool(getattr(a, "raw", False))
        payload["dedup"] = {"conflicts": _cs(raw_flag=_raw_flag),
                            "errors": _ce(),
                            "conflict_clusters": _ccs()}
    except Exception:
        # report.py 不可用时退守到仅错表（绝不直出未脱敏字段）
        try:
            from adapters.discover import collect as _collect
            payload["dedup"] = {
                "conflicts": [],
                "errors": [str(e) for e in
                           (getattr(_collect, "errors", []) or [])],
            }
        except Exception:
            pass

    os.makedirs(DEFAULTS["out_dir"], exist_ok=True)
    jout = a.json_out or os.path.join(DEFAULTS["out_dir"], f"health-{label}.json")

    # --json 时 stdout 只留纯 JSON（可直接管道），其余信息走 stderr
    def info(*x):
        print(*x, file=sys.stderr) if a.json else print(*x)

    if a.json:
        # 与 report.py --json 同语义：默认精简，dedup.conflicts 详情落旁路文件。
        # --verbose 才透传完整列表到 stdout。
        out_payload = payload
        dedup_full = (payload.get("dedup") or {})
        confs = dedup_full.get("conflicts") or []
        if confs and not getattr(a, "verbose", False):
            from collections import Counter
            reason_counts = Counter(str(c.get("reason") or "conflict")
                                    for c in confs)
            dedup_summary = {
                "conflict_total": len(confs),
                "conflict_reasons": dict(reason_counts),
                "conflict_clusters": dedup_full.get("conflict_clusters") or [],
                "errors": dedup_full.get("errors") or [],
            }
            dedup_path = os.path.join(DEFAULTS["out_dir"],
                                      "dedup-%s.json" % label)
            try:
                with open(dedup_path, "w", encoding="utf-8") as fh:
                    json.dump({"label": label, "dedup": dedup_full}, fh,
                              ensure_ascii=False, indent=2, default=str)
                sys.stderr.write("ℹ %d 条冲突详情已写入 %s（--verbose 可打到 stdout）\n"
                                 % (len(confs), dedup_path))
            except OSError:
                pass
            out_payload = dict(payload)
            out_payload["dedup"] = dedup_summary
        print(json.dumps(out_payload, ensure_ascii=False, indent=2))

    if a.no_image or not a.out:
        with open(jout, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        info(jout)
        if not a.json:
            info(f"{line} | 你的消息 {s['count']} 条 | 约 {s['tokens']} token")
            info("[CONFIRM_REQUIRED] 未生成 HTML，请先确认 AI 出图方式（生图或模板）")
        return

    out = a.out or os.path.join(DEFAULTS["out_dir"], f"health-{label}.png")
    render_card(build_model(a.period, s, start, end, line, platforms), out, a.font, a.font_lat, a.theme)
    with open(jout, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    info(out)
    info(jout)
    info("⚠️  程序化渲染=低保真占位，非成品。出正式图前请先与使用者确认出图方式："
         "AI 生图（promptkit.py --render-mode image）或 HTML 模板（card_html.py / "
         "promptkit.py --render-mode html）——未经确认不要擅自生图。")
    if s:
        info(f"[{label}] {PERIOD_CN[a.period]} 指令 {s['count']} 条 · 敲字 {s['chars']} · "
             f"≈{s['tokens']} token(估) · 活跃 {s['active_min'] / 60:.1f}h · "
             f"最长连坐 {s['longest_min']:.0f}min · 想 {s['think_min']:.0f}min(估) · "
             f"活跃 {s['active_days']} 天 · {health_line(s, a.period)}")
    else:
        info(f"[{label}] 无数据")


if __name__ == "__main__":
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    main()
