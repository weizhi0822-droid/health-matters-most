#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · 自省层：本地 HTML 报告
=====================================

「卡片」是给别人看的，「报告」是给自己看的。

本脚本把会话记录摊开成一份**单文件、零依赖、纯本地**的 HTML：
双击就能开，不联网、不上传、不需要服务器、没有任何按钮、没有任何追踪。

它只回答三个问题：
  1. 这周/这月，我跟 AI 干了什么？
  2. 我的时间花在哪了？
  3. 其中多少是白花的？

样式基座：Simple.css (MIT) —— 见 vendor/simple.min.css，运行时内联进单文件。
作者：NAS Agent 🐳
"""
import argparse, datetime as dt, html, json, os, sys

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

try:
    import redact as _redact
except Exception:  # pragma: no cover - redact 不存在时退化为原样
    _redact = None

from health_matters import (CN, DEFAULTS, KNOWN_PLATFORMS, breakdown_stats,
                            collect_events, collect_recs, compute_window,
                            default_sessions, resolve_range,
                            _selected_missing_platforms, _terms_block)


def _mask(s, raw=False):
    return _redact.mask(s, raw=raw) if _redact else s

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR_CSS = os.path.join(HERE, "vendor", "simple.min.css")

# ---------------------------------------------------------------- 信号词典
# 这些不是"情绪分析"，是"沟通损耗的显性痕迹"。
SIGNALS = {
    "催促": {
        "desc": "进度不可见时，人只能用催来获取状态",
        "words": ["还要多久", "多久", "进度", "抓紧", "赶紧", "快点", "还没",
                  "没动静", "这么慢", "咋样", "在吗", "人呢", "好了没",
                  "怎么还没", "什么时候"],
        "lone": ["？", "?", "。。", "。。。", "啧", "嗯？"],
    },
    "重复追问": {
        "desc": "同一诉求反复下达 —— 说明指令没有固化",
        # P1 误报修复：
        #   「我说过」太宽——会命中「我记得你是不是跟我说过…」这种正常回忆提问。
        #   换成带强度的组合「我说过多少次 / 我跟你说过 / 我都说过」。
        #   「重复」单词也太宽——会命中「重复利用」「重复造轮子」等技术讨论。
        #   换成「重复说」「又重复」「别再重复」这种明确指 AI 行为的组合。
        "words": ["我说过多少次", "我跟你说过", "我都说过", "说过多少", "说过几遍",
                  "多少遍", "不是说了", "怎么又", "又开始", "还没解决",
                  "重申", "再强调", "重复说", "又重复", "别再重复",
                  "又错", "又来", "八百遍"],
    },
    "纠错": {
        "desc": "AI 的事实/记忆出错，人被迫当校对",
        "words": ["记错", "记忆错", "不对呀", "错了", "有偏差", "搞错", "你确定",
                  "不是这个", "又忘了", "错位", "没找对", "不是你说的"],
    },
    "情绪": {
        "desc": "损耗累积到情绪层的表现（这一项越低越好）",
        "words": ["服了", "气死", "难受", "吐了", "头大", "无语", "崩溃",
                  "头疼", "醉了", "离谱", "卧槽", "我靠", "草"],
    },
}

# 用户明确下达过的「流程指令」——重复出现说明没变成配置
PROCESS_RULES = {
    "派子任务 / 并行": ["派子任务", "并行", "子任务"],
    "先自查再问": ["先自己查", "自己找一下", "先查", "别问我", "别直接问", "偷懒"],
    # P1 误报修复（阶段4d 再收紧）：「html」单词太泛，纯技术讨论都会命中；
    # 「榜单」「登记」「看板」单词也太宽——正常夸「这个看板不错」「记得登记进度」
    # 都会撞上。全部换成明确指向流程的组合词。
    "问题先登记": ["登记到 html", "html 榜单", "登记到榜单", "放到看板", "记到看板",
                  "登记一下", "先登记", "记入榜单"],
    "先测再宣布": ["先测", "先开子会话", "dry-run", "先验证"],
    "要结论不要过程": ["我要的是结论", "只看结果", "不要过程", "费曼", "验证过的"],
}


# 信号权重：不是所有损耗都等价。
# 说明（也是公开算法的一部分）：
#   重复追问 1.3  —— 规则没被固化，= 同一件事要白做两遍，代价最高
#   催促     1.0  —— 进度不可见，人只能用催换状态，一轮完整的往返被浪费
#   纠错     1.0  —— AI 出错后人被迫当校对，等于人工重做了一遍事实核查
#   情绪     0.7  —— 情绪是前三种的「结果」而非独立浪费，计低权避免重复计算
SIGNAL_WEIGHTS = {"催促": 1.0, "重复追问": 1.3, "纠错": 1.0, "情绪": 0.7}


def _hit(text, words):
    """关键词命中判断。

    P1/阶段4d 短消息保护：过短消息（<6 字，去空格后）只允许被多字词命中。
    - 单字词（如「错」「了」）在「嗯」「是吧」这种 2-3 字消息里靠运气都能撞上，
      幻影率太高，直接跳过。
    - 多字词（含 2 字词如「还没」「在吗」「人呢」「好了没」）本身判别力足够，
      直接按子串匹配——「还没好呢」(4字) 也是真实催促，不该被一刀切。
      （阶段4c 曾要求 2 字词「消息本体≈关键词±1」，误杀了「还没好呢」，4d 撤销该限制。）
    - 单字类催促另有「催促 lone」专用通道（整句完全等于 ? / 啧 / 嗯？ 才算）。
    """
    t = (text or "").replace(" ", "")
    if not t:
        return False
    is_short = len(t) < 6  # 短消息阈值：去空格后不足 6 字
    for w in words:
        if not w:
            continue
        w = w.replace(" ", "")  # 关键词与正文同口径去空格，否则含空格词永不命中
        if not w:
            continue
        if is_short and len(w) < 2:
            # 短消息：只有单字词无判别力，跳过；≥2 字词一律允许
            continue
        if w in t:
            return True
    return False


def _is_lone(text):
    t = text.strip()
    return t in SIGNALS["催促"]["lone"]


def analyze(events, gap_min=15, think_gap_min=10):
    """把会话事件摊开成「消耗」+「损耗」两套指标。"""
    human = [(t, c) for t, r, c in events if r == "user"]
    asst = [(t, c) for t, r, c in events if r == "assistant"]
    if not human:
        return None

    base = compute_window(events, gap_min, think_gap_min)

    u_chars = sum(len(c) for _, c in human)
    a_chars = sum(len(c) for _, c in asst)
    u_avg = u_chars / len(human) if human else 0
    a_avg = a_chars / len(asst) if asst else 0

    # 阅读负担：按 500 字/分钟估算（中文默读速度）
    read_min = a_chars / 500.0

    # 每日分布
    byday = {}
    for t, c in human:
        e = byday.setdefault(t.date(), {"u": 0, "uc": 0, "a": 0, "ac": 0})
        e["u"] += 1
        e["uc"] += len(c)
    for t, c in asst:
        e = byday.setdefault(t.date(), {"u": 0, "uc": 0, "a": 0, "ac": 0})
        e["a"] += 1
        e["ac"] += len(c)

    # 低效信号命中（一条消息按信号分别计数；另算去重消息数 lose_msgs）
    sig = {k: {"count": 0, "hits": []} for k in SIGNALS}
    weighted = 0.0
    lose_msg_idx = set()   # P2：去重的「涉及损耗」消息下标
    raw_text = bool(getattr(analyze, "_raw", False))
    for idx, (t, c) in enumerate(human):
        best_w = 0.0
        hit_any = False
        for k, s in SIGNALS.items():
            if _hit(c, s["words"]) or (k == "催促" and _is_lone(c)):
                sig[k]["count"] += 1
                hit_any = True
                best_w = max(best_w, SIGNAL_WEIGHTS.get(k, 1.0))
                if len(sig[k]["hits"]) < 8:
                    sig[k]["hits"].append({
                        "time": t.strftime("%m-%d %H:%M"),
                        "text": _mask(c.strip().replace("\n", " ")[:90], raw_text),
                    })
        if hit_any:
            lose_msg_idx.add(idx)
        weighted += best_w
    lose_total = sum(sig[k]["count"] for k in sig)   # 命中次数（允许一条消息多信号）
    lose_msgs = len(lose_msg_idx)                    # 去重后的涉及消息数
    # P0-2：lose_pct 的分子必须与展示句子同口径。
    # 正文/hero 用「命中次数 / 总消息数」占比；加权值独立作「损耗当量」。
    lose_pct = min(100.0, lose_total / len(human) * 100) if human else 0.0
    # 损耗当量（加权后占总消息的比重）：单独展示，不与命中占比混用
    lose_weighted_pct = min(100.0, weighted / len(human) * 100) if human else 0.0

    # 沉默黑洞：人发了消息，之后 30 分钟内没有任何 AI 回复，人又发了一条
    blackholes = []
    raw_text = bool(getattr(analyze, "_raw", False))
    for i, (t, c) in enumerate(human):
        nxt_asst = next((at for at, _ in asst if at > t), None)
        if nxt_asst is None or (nxt_asst - t).total_seconds() > 30 * 60:
            if i + 1 < len(human):
                wait = (human[i + 1][0] - t).total_seconds() / 60
                if wait > 30:
                    blackholes.append({
                        "from": t.strftime("%m-%d %H:%M"),
                        "wait_min": round(wait),
                        "text": _mask(c.strip().replace("\n", " ")[:70], raw_text),
                    })
    blackholes = blackholes[:10]

    rules = {name: sum(1 for _, c in human if _hit(c, words))
             for name, words in PROCESS_RULES.items()}

    days = sorted(byday)
    busiest = max(byday, key=lambda d: byday[d]["u"]) if byday else None
    latest = max(human, key=lambda x: x[0])[0] if human else None

    return {
        "base": base,
        "user": {"count": len(human), "chars": u_chars, "avg": round(u_avg, 1)},
        "asst": {"count": len(asst), "chars": a_chars, "avg": round(a_avg, 1)},
        "ratio": round(a_chars / u_chars, 2) if u_chars else 0,
        "read_min": round(read_min),
        "byday": {str(d): v for d, v in byday.items()},
        "signals": sig,
        "lose_total": lose_total,
        "lose_msgs": lose_msgs,
        "lose_weighted": round(weighted, 2),
        "lose_pct": round(lose_pct, 1),
        "lose_weighted_pct": round(lose_weighted_pct, 1),
        "lose_min": round(min(base["active_min"], read_min) * lose_weighted_pct / 100),
        "blackholes": blackholes,
        "rules": rules,
        "busiest": str(busiest) if busiest else None,
        "latest": latest.strftime("%m-%d %H:%M") if latest else None,
        "dedup": {"conflicts": _conflicts_safe(raw_flag=bool(getattr(analyze, "_raw", False))),
                  "errors": _collect_errors(),
                  "conflict_clusters": _conflict_clusters_safe()},
    }


def _collect_errors():
    try:
        from adapters.discover import collect as _collect
        return [str(e) for e in (getattr(_collect, "errors", []) or [])]
    except Exception:
        return []


def shift_period(period, anchor, back=1):
    """向前推 N 个周期（用于对比上一周/上一月/上一年）。"""
    if period == "day":
        return anchor - dt.timedelta(days=back)
    if period == "week":
        return anchor - dt.timedelta(weeks=back)
    if period == "month":
        y, m = anchor.year, anchor.month - back
        while m <= 0:
            m += 12
            y -= 1
        day = min(anchor.day, 28)
        return dt.date(y, m, day)
    return dt.date(anchor.year - back, anchor.month, min(anchor.day, 28))


def metrics_of(a):
    """把一期的分析结果抽成可对比的精简指标表。"""
    if not a:
        return None
    b = a["base"]
    return {
        "active_h": round(b["active_min"] / 60, 1),
        "longest_min": round(b["longest_min"]),
        "msgs": a["user"]["count"],
        "chars": a["user"]["chars"],
        "asst_chars": a["asst"]["chars"],
        "read_min": a["read_min"],
        "lose_pct": a["lose_pct"],
        "lose_total": a["lose_total"],
        "active_days": b["active_days"],
        "think_min": round(b["think_min"]),
    }


# ---------------------------------------------------------------- 样式
# 自定义层：只补 Simple.css 不提供的组件（卡片网格、条形、柱状图）。
CUSTOM_CSS = """
:root{--a1:#0f9d76;--a2:#e2543a;--a3:#2f7fd8;--line:#d9dbe3}
/* 只许浅色：不随 prefers-color-scheme 切暗色。报告是给别人看的产物，
   暗色版本在长截图/打印场景会糊，统一强制 light。 */
:root{color-scheme:light only}
body{max-width:940px;margin:0 auto;padding:2.2rem 1.2rem 4rem}
h1{letter-spacing:-.5px;margin-bottom:.2rem}
h1 small{display:block;font-size:.78rem;font-weight:400;opacity:.7;letter-spacing:0;
  margin-top:.5rem;line-height:1.6}
h2{font-size:1.05rem;margin:2.4rem 0 .9rem;padding-left:.7rem;
  border-left:3px solid var(--a1)}
h2 .en{opacity:.55;font-weight:400;font-size:.72rem;margin-left:.5rem}
.hero{display:flex;gap:.8rem;flex-wrap:wrap;margin-top:1.4rem}
.hero .big{flex:1;min-width:200px;border:1px solid var(--line);border-radius:14px;
  padding:1.3rem;background:color-mix(in srgb,var(--a1) 5%,transparent)}
.hero .big .v{font-size:2.5rem;font-weight:800;color:var(--a1);line-height:1.1}
.hero .big .v span{font-size:.9rem;font-weight:400;opacity:.65;margin-left:.3rem}
.hero .big .l{font-size:.76rem;opacity:.7;margin-top:.35rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));
  gap:.7rem;margin-top:.9rem}
.cell{border:1px solid var(--line);border-radius:11px;padding:.9rem 1rem}
.cell .v{font-size:1.45rem;font-weight:700;line-height:1.2}
.cell .v span{font-size:.72rem;font-weight:400;opacity:.6;margin-left:.2rem}
.cell .l{font-size:.74rem;opacity:.65;margin-top:.2rem}
.bar{height:32px;border-radius:8px;overflow:hidden;display:flex;
  border:1px solid var(--line);margin-top:.5rem}
.bar i{display:block;height:100%;font-style:normal}
.bar .ok{background:linear-gradient(90deg,#2f7d68,#4dd4ac)}
.bar .bad{background:linear-gradient(90deg,#c0432f,#ff7a59)}
.legend{display:flex;gap:1.2rem;font-size:.74rem;opacity:.72;margin-top:.5rem;flex-wrap:wrap}
.legend b{font-weight:700}
.sig{margin-top:.8rem;border:1px solid var(--line);border-radius:11px;overflow:hidden}
.sig h3{font-size:.86rem;margin:0;padding:.8rem 1rem;display:flex;
  justify-content:space-between;align-items:baseline;
  background:color-mix(in srgb,var(--a1) 6%,transparent)}
.sig h3 .d{font-size:.68rem;opacity:.65;font-weight:400;display:block;margin-top:.15rem}
.sig h3 .n{color:var(--a2);font-weight:800;font-size:1.2rem}
.sig ul{list-style:none;padding:.5rem 1rem .8rem;margin:0}
.sig li{font-size:.8rem;opacity:.78;padding:.28rem 0;border-bottom:1px dashed var(--line)}
.sig li:last-child{border:0}
.sig li em{color:var(--a3);font-style:normal;margin-right:.6rem;font-size:.7rem}
.daychart{display:flex;align-items:flex-end;gap:5px;height:150px;margin-top:.6rem}
/* .col 必须占满容器高，否则 align-items:flex-end 下子元素 % 高度全部塌成
   min-height（柱图只剩一条 2px 底线） */
.daychart .col{flex:1;height:100%;display:flex;flex-direction:column;
  justify-content:flex-end;align-items:center;gap:2px}
.daychart .bu{width:100%;background:var(--a3);border-radius:3px 3px 0 0;min-height:2px}
.daychart .ba{width:100%;background:color-mix(in srgb,var(--a3) 32%,transparent);
  border-radius:0 0 3px 3px;min-height:2px}
.daychart .lb{font-size:.58rem;opacity:.6;margin-top:.3rem;writing-mode:vertical-rl}
.rulelist{margin-top:.5rem}
.rulelist .row{display:flex;align-items:center;gap:.8rem;padding:.5rem 0;
  border-bottom:1px solid var(--line)}
.rulelist .row:last-child{border:0}
.rulelist .nm{flex:1;font-size:.86rem}
.rulelist .cnt{font-size:.78rem;opacity:.65}
.rulelist .tag{font-size:.68rem;padding:.12rem .6rem;border-radius:20px;font-weight:700}
.tag.hot{background:#ffe8e2;color:#c0432f}
.tag.cold{background:#e3f4ec;color:#0f7d5c}
.tag.mid{background:#fdf1da;color:#a06a00}
.concl{border:1px solid var(--line);border-left:3px solid var(--a2);
  border-radius:11px;padding:1.1rem 1.2rem;margin-top:.8rem;font-size:.86rem;line-height:1.85}
.concl p+p{margin-top:.6rem}
.cmp{margin-top:.6rem;overflow-x:auto}
.cmp table{width:100%;border-collapse:collapse;font-size:.84rem}
.cmp th{text-align:left;font-weight:600;font-size:.74rem;opacity:.6;
  padding:.45rem .6rem;border-bottom:2px solid var(--line)}
.cmp td{padding:.5rem .6rem;border-bottom:1px solid var(--line)}
.cmp tr:last-child td{border-bottom:0}
.cmp .nm{width:38%}
.cmp .pv{opacity:.55}
.cmp .cv{font-weight:700}
.cmp small{font-size:.68rem;opacity:.55;margin-left:.15rem;font-weight:400}
.cmp .dv{font-weight:700;font-size:.8rem}
.cmp .dv.good{color:var(--a1)}
.cmp .dv.bad{color:var(--a2)}
.cmp .dv.flat{opacity:.45}
.foot{margin-top:3rem;opacity:.55;font-size:.72rem;text-align:center;line-height:2}
.src td.st{white-space:nowrap}
"""


def _css():
    """内联 Simple.css（MIT）作基座；缺失则只出自定义层。"""
    base = ""
    if os.path.exists(VENDOR_CSS):
        with open(VENDOR_CSS, encoding="utf-8") as fh:
            base = fh.read()
    return base + "\n" + CUSTOM_CSS


def _esc(s):
    return html.escape(str(s))


def _bar(ok, bad):
    tot = ok + bad or 1
    op = ok / tot * 100
    return (f'<div class="bar"><i class="ok" style="width:{op:.1f}%"></i>'
            f'<i class="bad" style="width:{100 - op:.1f}%"></i></div>')


_SOURCE_STATUS_CN = {
    "ok": "已读取",
    "empty": "已发现，周期内无记录",
    "absent": "未安装 / 未发现",
    "error": "读取失败",
    "skipped": "未探测",
}


def _render_sources(sources, unsupported, oc_roots=None):
    """数据来源总览：每个已知来源读到多少、什么时间范围、或为什么没数据。

    排序：已读取（按你的消息数降序）→ 已检测到但无法读取 → 已发现但无记录
    → 未安装（折叠成一行列出名字）。
    """
    if not sources and not unsupported and not oc_roots:
        return ""
    ok_rows, err_rows, empty_rows, absent_names, skipped_names = \
        [], [], [], [], []

    def _row(s, status_cn, remark="", tip=""):
        u, aa = s.get("user_msgs") or 0, s.get("assistant_msgs") or 0
        n_txt = "%d / %d" % (u, aa) if (u or aa) else "—"
        first, last = s.get("first_ts"), s.get("last_ts")
        rng = ("%s ~ %s" % (str(first)[:10], str(last)[:10])) if first else "—"
        return ('<tr%s><td class="nm">%s</td><td class="st">%s</td>'
                '<td>%s</td><td>%s</td><td>%s</td></tr>' % (
                    tip, _esc(s.get("label") or s.get("platform") or "?"),
                    _esc(status_cn), _esc(n_txt), _esc(rng),
                    _esc(remark or "—")))

    for s in sources or []:
        status = s.get("status") or "empty"
        remark = ""
        if s.get("truncated"):
            remark = "已达单源上限被截断"
        if s.get("excluded"):
            base_note = s.get("excluded_note") or "条程序生成记录"
            remark = (remark + "；" if remark else "") + \
                     "已排除 %d %s" % (s["excluded"], base_note)
        if status == "ok":
            ok_rows.append((-(s.get("user_msgs") or 0),
                            _row(s, _SOURCE_STATUS_CN["ok"], remark)))
        elif status == "error":
            tip = ' title="%s"' % _esc(s["error"]) if s.get("error") else ""
            err_rows.append(_row(s, _SOURCE_STATUS_CN["error"], remark, tip))
        elif status == "empty":
            empty_rows.append(_row(s, _SOURCE_STATUS_CN["empty"], remark))
        elif status == "skipped":
            skipped_names.append(s.get("label") or s.get("platform") or "?")
        else:
            absent_names.append(s.get("label") or s.get("platform") or "?")
    for u in unsupported or []:
        err_rows.append(
            '<tr><td class="nm">%s</td><td class="st">%s</td><td>—</td>'
            '<td>—</td><td>%s</td></tr>' % (
                _esc(u.get("label") or "?"), _esc("已检测到但无法读取"),
                _esc(u.get("reason") or "")))
    body = [r for _n, r in sorted(ok_rows, key=lambda x: x[0])]
    body += err_rows + empty_rows
    if skipped_names:
        body.append(
            '<tr><td class="nm">%s</td><td class="st">%s</td><td>—</td>'
            '<td>—</td><td>—</td></tr>' % (
                _esc("、".join(skipped_names)), _esc("未探测（未选中）")))
    if absent_names:
        body.append(
            '<tr><td class="nm">%s</td><td class="st">%s</td><td>—</td>'
            '<td>—</td><td>—</td></tr>' % (
                _esc("、".join(absent_names)), _esc("未安装 / 未发现")))
    # OpenClaw 按状态根的小表：多份副本根/数据搬过家时让用户看见每个根
    # 各自的贡献（行内计数为读取条数，跨根重复事件已在下游去重）。
    roots_html = ""
    if oc_roots:
        rows = []
        for g in oc_roots:
            rng = ("%s ~ %s" % (str(g.get("first_ts"))[:10],
                                str(g.get("last_ts"))[:10])
                   if g.get("first_ts") else "—")
            rows.append(
                "<tr><td class=\"nm\">%s</td><td>%s</td>"
                "<td>%d / %d</td><td>%s</td></tr>" % (
                    _esc(g.get("root") or "?"),
                    _esc("、".join(g.get("agents") or []) or "—"),
                    g.get("user_msgs") or 0,
                    g.get("assistant_msgs") or 0,
                    _esc(rng)))
        roots_html = (
            '<h3 style="margin:1.2em 0 .4em">OpenClaw 数据根'
            '<span class="en">共 %d 个（junction/副本已按真实路径去重）'
            '</span></h3>'
            '<div class="cmp src"><table><tr><th>状态根</th><th>Agents</th>'
            '<th>你的消息 / AI 消息</th><th>时间范围</th></tr>%s</table></div>'
            % (len(oc_roots), "".join(rows)))
    return ('<h2>数据来源总览<span class="en">本机 AI 工具读取情况</span></h2>'
            '%s'
            '<div class="cmp src"><table><tr><th>来源</th>'
            '<th style="width:9.5em">状态</th>'
            '<th>你的消息 / AI 消息</th><th>时间范围</th><th>备注</th></tr>'
            '%s</table></div>'
            '<div class="legend"><span style="opacity:.6">'
            '注：总览为读取条数，「按平台分布」等下游指标是去重、过滤后的口径'
            '</span></div>' % (roots_html, "".join(body)))


def _render_platform_breakdown(by_platform, platform_labels=None):
    """按平台的人类消息分布（「哪个工具拽住你最多」）。"""
    items = [(p, v) for p, v in (by_platform or {}).items()
             if (v or {}).get("messages")]
    if len(items) < 2:
        return ""  # 单一平台没必要拆
    items.sort(key=lambda kv: -kv[1]["messages"])
    total = sum(v["messages"] for _, v in items) or 1
    rows = []
    for p, v in items:
        label = (platform_labels or {}).get(p, p)
        pct = v["messages"] / total * 100
        rows.append('<tr><td class="nm">%s</td><td class="cv">%d<small>条</small></td>'
                    '<td class="pv">≈%d<small>token</small></td>'
                    '<td>%.0f%%</td></tr>' % (
                        _esc(label), v["messages"], v.get("tokens") or 0, pct))
    return ('<h2>哪个工具拽住你最多<span class="en">按平台分布（你的指令）</span></h2>'
            '<div class="cmp"><table><tr><th>平台</th><th>指令数</th>'
            '<th>字数估计</th><th>占比</th></tr>%s</table></div>' % "".join(rows))


def _render_webai(web_ai):
    """网页版 AI 使用：每站点访问表 + 24h 分布。访问≠消息，不混进指令指标。"""
    if not web_ai:
        return ""
    if not web_ai.get("enabled"):
        return ""
    sites = web_ai.get("sites") or {}
    if not sites:
        return ""
    rows = []
    by_hour_total = [0] * 24
    for name, s in sites.items():
        for h, n in enumerate(s.get("by_hour") or []):
            by_hour_total[h] += n
        first = (s.get("first") or "")[:10]
        last = (s.get("last") or "")[:10]
        rng = "%s ~ %s" % (first, last) if first else "—"
        rows.append('<tr><td class="nm">%s</td><td class="cv">%d<small>次</small></td>'
                    '<td>%d<small>天</small></td><td>%.0f<small>分钟(估)</small></td>'
                    '<td>%s</td></tr>' % (
                        _esc(name), s.get("visits") or 0,
                        s.get("active_days") or 0,
                        s.get("est_minutes") or 0, _esc(rng)))
    mx = max(by_hour_total) or 1
    cols = "".join(
        '<div class="col" title="%02d:00 %d 次">'
        '<div class="bu" style="height:%d%%"></div>'
        '<div class="lb">%02d</div></div>' % (h, n, n / mx * 100, h)
        for h, n in enumerate(by_hour_total))
    errs = web_ai.get("errors") or []
    err_html = ("<div class=legend>⚠️ %s</div>"
                % _esc(" · ".join(errs[:3]))) if errs else ""
    return ('<h2>网页版 AI<span class="en">浏览器访问统计 · 不计入指令</span></h2>'
            '<div class="cmp"><table><tr><th>站点</th><th>访问</th>'
            '<th>活跃天数</th><th>估算停留</th><th>时间范围</th></tr>'
            '%s</table></div>'
            '<div class="daychart" style="height:90px">%s</div>'
            '<div class="legend"><span><b style="color:var(--a3)">■</b> '
            '按小时的访问分布</span>'
            '<span style="opacity:.6">合计 %d 次访问 · 约 %.0f 分钟 · '
            '访问≠指令，不与上面的消息指标合并</span></div>%s' % (
                "".join(rows), cols,
                web_ai.get("total_visits") or 0,
                web_ai.get("total_est_minutes") or 0, err_html))


def render_html(a, label, line, platform_note, compare=None,
                platform_labels=None):
    if not a:
        return ("<!doctype html><meta charset=utf-8><title>健康最重要</title>"
                "<body><p style='padding:3rem;text-align:center'>该周期没有会话记录。</p>")

    base = a["base"]
    active_h = base["active_min"] / 60
    lose = a["lose_total"]
    lose_msgs = a.get("lose_msgs", lose)
    lose_pct = a["lose_pct"]
    lose_w_pct = a.get("lose_weighted_pct", lose_pct)

    days = sorted(a["byday"])
    mx = max((v["u"] + v["a"]) for v in a["byday"].values()) if days else 1
    cols = []
    for d in days:
        v = a["byday"][d]
        # 阶段4e XSS 防御：日期/数值虽由代码生成，仍统一 _esc
        d_esc = _esc(d)
        d_short = _esc(d[5:])
        cols.append(f'<div class="col" title="{d_esc} 你{v["u"]}条 / AI{v["a"]}条">'
                    f'<div class="bu" style="height:{v["u"]/mx*100:.0f}%"></div>'
                    f'<div class="ba" style="height:{v["a"]/mx*100:.0f}%"></div>'
                    f'<div class="lb">{d_short}</div></div>')

    sig_html = []
    for k, s in a["signals"].items():
        if s["count"] == 0:
            continue
        # 阶段4e XSS 防御：signal 名/时间/desc 虽来自 hardcoded 表，
        # 但 hits.text 是用户原文——全部走 _esc。
        hits = "".join(f'<li><em>{_esc(h["time"])}</em>{_esc(h["text"])}</li>'
                       for h in s["hits"])
        sig_html.append(
            f'<div class="sig"><h3><span>{_esc(k)}<span class="d">{_esc(SIGNALS[k]["desc"])}'
            f'</span></span><span class="n">{s["count"]}</span></h3>'
            f'<ul>{hits}</ul></div>')

    rule_html = []
    for name, n in sorted(a["rules"].items(), key=lambda x: -x[1]):
        tag = "hot" if n >= 4 else ("mid" if n >= 2 else "cold")
        wtxt = "反复重申" if n >= 4 else ("提过几次" if n >= 2 else "已固化")
        rule_html.append(f'<div class="row"><span class="nm">{_esc(name)}</span>'
                         f'<span class="cnt">{n} 次</span>'
                         f'<span class="tag {tag}">{wtxt}</span></div>')

    bh_html = ""
    if a["blackholes"]:
        items = "".join(
            f'<li><em>{_esc(h["from"])} · 等了 {h["wait_min"]} 分钟</em>{_esc(h["text"])}</li>'
            for h in a["blackholes"])
        bh_html = ('<h2>沉默黑洞<span class="en">你发完消息后 AI 长时间无响应</span></h2>'
                   f'<div class="sig"><h3><span>最长的几次等待</span>'
                   f'<span class="n">{len(a["blackholes"])}</span></h3>'
                   f'<ul>{items}</ul></div>')

    ratio_txt = f'{a["ratio"]}:1' if a["ratio"] else "—"
    note = f'　|　{_esc(platform_note)}' if platform_note else ""
    # 网页版 AI 的一句话摘要进标题行——它是独立口径（访问≠指令），
    # 只在标题提一笔，明细在下方「网页版 AI」区块
    _w = a.get("web_ai") or {}
    if _w.get("enabled") and (_w.get("total_visits") or 0) > 0:
        note += ("　|　网页版 AI：%d 次访问 · 约 %.1f 小时(估)"
                 % (_w["total_visits"], (_w.get("total_est_minutes") or 0) / 60))
    compare_html = _render_compare(compare)
    dedup_html = _render_dedup(a.get("dedup") or {})
    plat_html = _render_platform_breakdown(
        (a.get("breakdown") or {}).get("by_platform"), platform_labels)
    webai_html = _render_webai(a.get("web_ai"))
    sources_html = _render_sources(a.get("sources"),
                                   a.get("unsupported_sources"),
                                   a.get("openclaw_roots"))

    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>健康最重要 · {_esc(label)} 自省报告</title>
<style>{_css()}</style></head>
<body>
<h1>健康最重要 · 自省报告
<small>{_esc(line)}　|　数据来自本地会话记录，未上传任何内容{note}</small></h1>

<div class="hero">
  <div class="big"><div class="v">{active_h:.1f}<span>小时</span></div>
  <div class="l">被 AI 拽住的时长（活跃 · 去空窗）</div></div>
  <div class="big" style="background:color-mix(in srgb,var(--a2) 5%,transparent)">
  <div class="v" style="color:var(--a2)">{lose}<span>条</span></div>
  <div class="l">带有「损耗信号」的消息 · 占 {lose_pct}%</div></div>
  <div class="big" style="background:color-mix(in srgb,var(--a2) 5%,transparent)">
  <div class="v" style="color:var(--a2)">{a["lose_weighted"]}<span>当量</span></div>
  <div class="l">损耗当量（加权后）· 占 {lose_w_pct}%</div></div>
</div>

<div class="grid">
  <div class="cell"><div class="v">{a["user"]["count"]}<span>条</span></div>
  <div class="l">你按下的指令</div></div>
  <div class="cell"><div class="v">{a["asst"]["count"]}<span>条</span></div>
  <div class="l">AI 的回复</div></div>
  <div class="cell"><div class="v">{a["user"]["chars"]:,}<span>字</span></div>
  <div class="l">你自己敲的字</div></div>
  <div class="cell"><div class="v">{a["asst"]["chars"]:,}<span>字</span></div>
  <div class="l">AI 塞给你的字</div></div>
  <div class="cell"><div class="v">{a["read_min"]}<span>分钟(估)</span></div>
  <div class="l">光读 AI 回复就要<small style="opacity:.65">按 500 字/分估算</small></div></div>
  <div class="cell"><div class="v">{ratio_txt}</div>
  <div class="l">AI / 你 的产出字数比</div></div>
</div>

{sources_html}

<h2>你花的时间 vs 白花的时间<span class="en">有效 / 损耗</span></h2>
{_bar(100 - lose_pct, lose_pct)}
<div class="legend">
  <span><b style="color:var(--a1)">■</b> 推进中 {round(100 - lose_pct, 1)}%</span>
  <span><b style="color:var(--a2)">■</b> 损耗 {lose_pct}%（≈{a["lose_min"]} 分钟·估算）</span>
</div>

<h2>损耗从哪来<span class="en">低效信号拆解</span></h2>
{''.join(sig_html) or '<div class="sig" style="padding:1rem">本期没有明显损耗信号，很好。</div>'}

{bh_html}

<h2>每天是怎么过的<span class="en">每日消息分布</span></h2>
<div class="daychart">{''.join(cols)}</div>
<div class="legend"><span><b style="color:var(--a3)">■</b> 你的指令</span>
<span><b style="opacity:.5">■</b> AI 回复</span></div>

<h2>你说过不止一次的规则<span class="en">没被固化的指令</span></h2>
<div class="rulelist">{''.join(rule_html)}</div>

{plat_html}

{webai_html}

{compare_html}

{dedup_html}

<h2>结论</h2>
<div class="concl">
<p>这个周期里，你被 AI 拽住 <b>{active_h:.1f} 小时</b>，按下 <b>{a["user"]["count"]}</b> 条指令，
敲了 <b>{a["user"]["chars"]:,}</b> 字；而 AI 回给你 <b>{a["asst"]["chars"]:,}</b> 字，
是 <b>{ratio_txt}</b>，光读完就要约 <b>{a["read_min"]} 分钟</b>（按 500 字/分估算）。</p>
<p>其中有 <b>{lose} 次命中（{lose_pct}%），涉及 {lose_msgs} 条消息</b>是催促、重复追问、纠错或情绪——
这部分多半不是表达问题，而是<b>进度看不见、规则没固化</b>造成的。</p>
<p>把它压下去的办法不是"更努力"，而是：汇报只看结论、进度做成可查的看板、
把反复说的规则写进配置。</p>
</div>

<h2>损耗是怎么算的<span class="en">算法公开 · 请重点看局限</span></h2>
<div class="concl" style="border-left-color:var(--a3)">
<p><b>一句话：</b>用关键词命中「沟通损耗痕迹」，按严重程度加权，再除以你的消息总数。</p>
<p><b>权重：</b>重复追问 ×1.3 ｜ 催促 ×1.0 ｜ 纠错 ×1.0 ｜ 情绪 ×0.7。<br>
<small>重复追问最贵（同一件事要白做两遍）；情绪是前三者的结果，计低权避免重复计算。
一条消息只计一次，取命中的最高权重。</small></p>
<p><b>损耗时长：</b>{a["lose_min"]} 分钟 = min（活跃时长, 阅读时长）× 损耗占比。<br>
<small>取 min 是为了不把"你根本没在电脑前"的时间算进损失。</small></p>
<p><b>敲字口径：</b>单条消息计入「敲字/token」的字符数封顶 {base.get("char_cap", 4000)}，
粘贴进来的大段日志/代码不按敲字计价。<br>
<small>本期原始合计 {base.get("chars_raw", base["chars"]):,} 字，
封顶后计 {base["chars"]:,} 字。</small></p>
<p style="opacity:.8"><b>⚠️ 局限（请当参考，不要当判决书）：</b></p>
<ul style="font-size:.82rem;opacity:.78;line-height:1.8;margin-top:.3rem">
<li>这是<b>启发式</b>，不是语义理解。「还要多久能到公司」这类正常发问也会被算成催促。</li>
<li>「损耗」≠「浪费」。被催也可能是需求真变了，不是谁的错。</li>
<li>只统计你打的字，读文档、看代码、开会这些时间<b>完全没算进去</b>。</li>
<li>停用词与权重是按中文日常对话调的，英文/其他语言的准确率会下降。</li>
<li>样本少于 20 条消息时占比波动很大，别太当真。</li>
</ul>
</div>

<div class="foot">健康最重要 · Health Matters Most　·　样式基座 Simple.css (MIT)<br>
本报告由本地会话记录生成，纯静态、零上传、无任何追踪</div>
</body></html>"""


# 冲突原因 → 页面可见中文文案（技术原值放 tooltip，不直露出）
_REASON_CN = {
    "event_key_mismatch":       "同键异文",
    "event_key_scope_mismatch": "同键跨域",
    "source_id_mismatch":       "同源同号异文",
    "adapter_error":            "适配器读取失败",
    "conflict":                 "冲突",
}
_BACKEND_CN = {
    "sqlite":  "数据库",
    "jsonl":   "文件",
    "file":    "文件",
    "unknown": "未标明",
}


def _render_dedup(dedup):
    """去重 / 冲突结构化输出（脱敏后）。

    页面可见文本全部中文；技术原值（reason/backend/event_key/source_id）
    只出现在 ``title=`` tooltip 或小字 ``<code>`` 里，绝不浮到正文。
    不输出原始 source 路径与正文。
    """
    if not dedup:
        return ""
    confs = dedup.get("conflicts") or []
    errs = dedup.get("errors") or []
    clusters = dedup.get("conflict_clusters") or []
    if not confs and not errs and not clusters:
        return ""
    lis = []
    # 冲突 cluster 汇总（脱敏）：同键异文×N 同键跨域×M 同源同号异文×K
    if clusters:
        cluster_txt = []
        for cl in clusters:
            reason_cn = _REASON_CN.get(cl.get("reason") or "conflict", "冲突")
            plat = cl.get("platform") or "?"
            backend_raw = str(cl.get("backend") or "unknown")
            backend_cn = _BACKEND_CN.get(backend_raw, "其他")
            cnt = cl.get("cluster_count") or 1
            cluster_txt.append(
                "%s × %d（%s / %s）" % (reason_cn, cnt, plat, backend_cn))
        lis.append(
            '<li title="冲突按类型聚合：%s">'
            '<em>汇总</em>%s</li>' % (
                _esc(", ".join(c.get("cluster_key") or "?" for c in clusters)),
                _esc(" · ".join(cluster_txt))))
    for c in confs[:50]:
        reason_raw = str(c.get("reason") or "conflict")
        reason_cn = _REASON_CN.get(reason_raw, "冲突")
        plat = c.get("platform") or "?"
        sc = c.get("scope") or {}
        backend_raw = str(sc.get("backend") or "unknown")
        backend_cn = _BACKEND_CN.get(backend_raw, "其他")
        same_src = "同一来源" if sc.get("same_source") else "不同来源"
        agent = _esc(c.get("agent_id") or "—")
        sess = _esc(c.get("session_id") or "—")
        kept = _esc(c.get("kept") or 2)
        # tooltip 里的技术原值（原因/backend/event_key/source_id）；event_key
        # 已脱敏（mask 过），露出也只会是 <id>/<hex> 占位
        tip = "原始字段 reason=%s · backend=%s · event_key=%s · source_id=%s" % (
            _esc(reason_raw), _esc(backend_raw),
            _esc(c.get("event_key") or "—"),
            _esc(c.get("source_id") or "—"))
        lis.append(
            '<li title="%s"><em>%s</em>%s · %s · %s · '
            '代理 %s · 会话 %s · 保留 %s 条'
            '%s</li>' % (
                tip, _esc(plat), reason_cn, backend_cn, same_src,
                agent, sess, kept,
                (' · 同类×%d' % c["cluster_count"])
                if c.get("cluster_count", 1) > 1 else ""))
    for e in errs[:50]:
        lis.append('<li><em>适配器错误</em>%s</li>' % _esc(e))
    more = ""
    if len(confs) > 50:
        more = "<div class=legend>… 还有 %d 条，未在页面列出</div>" % (len(confs) - 50)
    return ('<h2>去重与冲突<span class="en">跨后端同一事件 / 同键异文</span></h2>'
            '<div class="sig"><h3><span>检测到 %d 条冲突 · %d 条适配器错误</span>'
            '<span class="n">%d</span></h3><ul>%s</ul></div>%s' % (
                len(confs), len(errs), len(confs) + len(errs),
                "".join(lis) or "<li>无</li>", more))



    """返回相对变化文本 + 颜色 class（好/坏/持平）。

    注意指标方向：活跃时长/消息数/损耗占比 越低越好，活跃天数 越高越好。
    """
    if prev in (None, 0):
        return "—", "flat"
    d = (cur - prev) / prev * 100
    return f"{d:+.0f}%", "flat"


def _conflicts_safe(raw_flag=False):
    """返回 collect 阶段冲突的脱敏结构化列表。

    默认安全输出：不含原始 source 路径、不输出正文原文；platform、
    agent_id、session_id、event_key、source_id 全部过 redact.mask；
    scope 只保留 platform/same_source/backend 三个可审计字段。

    raw_flag=True 时透传原值（仅 --raw 开关下使用）。
    """
    try:
        from adapters.discover import collect as _collect
        raw = list(getattr(_collect, "conflicts", []) or [])
    except Exception:
        return []
    out = []
    for c in raw:
        if not isinstance(c, dict):
            # 旧版本是字符串，不脱敏不输出：跳过避免泄露
            continue
        item = {
            "reason": c.get("reason"),
            "platform": c.get("platform"),
            "agent_id": _mask(c.get("agent_id"), raw_flag),
            "session_id": _mask(c.get("session_id"), raw_flag),
            "event_key": _mask(c.get("event_key"), raw_flag),
            "source_id": _mask(c.get("source_id"), raw_flag),
            "kept": c.get("kept", 2),
            "cluster_key": c.get("cluster_key"),
            "cluster_count": c.get("cluster_count", 1),
        }
        sc = c.get("scope") or {}
        item["scope"] = {"platform": sc.get("platform"),
                         "same_source": bool(sc.get("same_source")),
                         "backend": sc.get("backend"),
                         "digest": sc.get("digest")}
        out.append(item)
    return out


def _conflict_clusters_safe():
    """返回冲突 cluster 聚合的脱敏列表。

    每个 cluster 是 ``{cluster_key, cluster_count, reason, platform, backend}``，
    按数量倒序；不含 agent/session/正文，仅枚举值。
    """
    try:
        from adapters.discover import collect as _collect
        raw = list(getattr(_collect, "conflict_clusters", []) or [])
    except Exception:
        return []
    out = []
    for c in raw:
        if not isinstance(c, dict):
            continue
        out.append({
            "cluster_key": c.get("cluster_key"),
            "cluster_count": c.get("cluster_count", 1),
            "reason": c.get("reason"),
            "platform": c.get("platform"),
            "backend": c.get("backend"),
            "scope_digest": c.get("scope_digest"),
        })
    return out


def _render_compare(compare):
    """多周期对比表。compare = [{"label":..., "metrics": {...}}, ...] 旧→新。"""
    rows = [c for c in (compare or []) if c and c.get("metrics")]
    if len(rows) < 2:
        return ""

    # (key, 显示名, 单位, 越低越好?, 小数位)
    SPEC = [
        ("active_h",     "被拽住的时长", "h",   True,  1),
        ("msgs",         "你按下的指令", "条",  True,  0),
        ("chars",        "你敲的字",     "字",  True,  0),
        ("read_min",     "光读 AI 回复", "分钟", True,  0),
        ("lose_pct",     "损耗占比",     "%",   True,  1),
        ("active_days",  "活跃天数",     "天",   False, 0),
        ("longest_min",  "最长连坐",     "分钟", True,  0),
        ("think_min",    "思考时间",     "分钟", False, 0),
    ]

    cur = rows[-1]["metrics"]
    prev = rows[-2]["metrics"]

    body = []
    for key, name, unit, lower_better, nd in SPEC:
        c = cur.get(key)
        p = prev.get(key)
        if c is None:
            continue
        if p in (None, 0):
            delta_html = '<span class="dv flat">—</span>'
        else:
            d = (c - p) / p * 100
            good = (d < 0) if lower_better else (d > 0)
            cls = "good" if (abs(d) >= 1 and good) else ("bad" if abs(d) >= 1 else "flat")
            arrow = "↓" if d < 0 else ("↑" if d > 0 else "→")
            delta_html = f'<span class="dv {cls}">{arrow}{abs(d):.0f}%</span>'
        fmt = f"{{:.{nd}f}}"
        body.append(
            f'<tr><td class="nm">{name}</td>'
            f'<td class="pv">{fmt.format(p) if p is not None else "—"}<small>{unit}</small></td>'
            f'<td class="cv">{fmt.format(c)}<small>{unit}</small></td>'
            f'<td class="dl">{delta_html}</td></tr>')

    cols = "".join(f'<th>{_esc(r["label"])}</th>' for r in rows[:-1])
    head = (f'<tr><th>指标</th><th>{_esc(rows[-2]["label"])}</th>'
            f'<th>{_esc(rows[-1]["label"])}</th><th>变化</th></tr>')

    return f"""<h2>跟上一期比<span class="en">趋势变化</span></h2>
<div class="cmp"><table>{head}{''.join(body)}</table></div>
<div class="legend"><span><b style="color:var(--a1)">↓</b> 变好</span>
<span><b style="color:var(--a2)">↑</b> 变差</span>
<span style="opacity:.6">注：活跃类指标越高就越被拽住，所以下降算变好</span></div>"""


def _source_stats():
    """collect() 记录的 per-adapter 读取结果（数据来源总览 用）。"""
    try:
        import importlib
        _disc = importlib.import_module("adapters.discover")
        return [dict(s) for s in
                (getattr(_disc.collect, "source_stats", []) or [])]
    except Exception:
        return []


def _openclaw_roots():
    """collect() 聚合的按状态根一行 OpenClaw 数据根。"""
    try:
        import importlib
        _disc = importlib.import_module("adapters.discover")
        return [dict(g) for g in
                (getattr(_disc.collect, "openclaw_roots", []) or [])]
    except Exception:
        return []


def _unsupported_sources(home=None):
    """已检测到但读不了的工具（presence only）。"""
    try:
        import importlib
        _disc = importlib.import_module("adapters.discover")
        return _disc.unsupported_tools(home)
    except Exception:
        return []


def _webai_block(start, end, enabled=True, home=None):
    """网页版 AI 使用统计（浏览器历史）。enabled=False → 返回禁用占位。"""
    try:
        from adapters import web_ai
    except Exception:
        return None
    if not enabled:
        return web_ai.empty("用户用 --no-browser 关闭")
    try:
        return web_ai.scan(start=start, end=end, home=home)
    except Exception as e:
        blk = web_ai.empty()
        blk["errors"] = ["web_ai 扫描失败: %r" % e]
        return blk


def build(period, anchor, agent, platform, sessions, home,
          gap_min, think_gap_min, paths=None, compare=False,
          browser=True, progress=None, deep_scan=None):
    if progress is True:
        progress = lambda m: print(m, file=sys.stderr)
    elif not callable(progress):
        progress = None
    start, end, label, line = resolve_range(period, anchor)
    # 收集一次 Rec，同时展开事件流（同一份数据）——v2.4.2 起报告默认也带
    # by_platform/by_hour/late_night，让 card_html.py 不需要再跑第二次扫描。
    recs = collect_recs(agent, platform, sessions, home, start, end, paths=paths,
                        progress=progress, deep_scan=deep_scan)
    events = [(r.ts, r.role, r.text) for r in recs]
    platforms = {r.platform for r in recs}
    a = analyze(events, gap_min, think_gap_min)
    try:
        import importlib
        _pl = importlib.import_module("adapters.discover").PLATFORM_LABELS
    except Exception:
        _pl = {}
    note = ("平台：" + "/".join(sorted(_pl.get(p, p) for p in platforms))
            ) if platforms else ""

    # 「数据来源总览」：每次 collect 后的 per-adapter 结果 + presence-only 的
    # 已检测但读不了的工具。挂到 a 上供 HTML/JSON 共用（analyze 为 None 时也挂，
    # 上层空数据分支会走 probe.describe，但 stats 仍在 JSON 侧可见）。
    source_stats = _source_stats()
    unsupported = _unsupported_sources(home)
    oc_roots = _openclaw_roots()
    import time as _time
    _wt = _time.monotonic()
    web_ai = _webai_block(start, end, enabled=browser, home=home)
    if progress and web_ai and web_ai.get("enabled"):
        progress("扫描浏览器历史 … %d 次访问（%.1fs）" % (
            web_ai.get("total_visits") or 0, _time.monotonic() - _wt))

    # 阶段2.4.2：与 health_matters.py --json 同口径——常用语白名单统计与
    # 「已选但未发现」来源披露直接挂在结构化结果上，卡片默认就有完整区块。
    if a is not None:
        _terms, _kwres = _terms_block(events)
        if _terms is not None:
            a["terms"] = _terms
        if _kwres is not None:
            a["keywords"] = _kwres
        a["label"] = label
        a["range"] = [start.isoformat(), end.isoformat()]
        a["platforms"] = sorted(platforms)
        _sel, _missing = _selected_missing_platforms(platform, platforms,
                                                     paths=paths)
        if _sel:
            a["scope"] = {"selected_platforms": _sel,
                          "missing_platforms": _missing}
        if _missing:
            a["missing_sources"] = _missing

        # 与 health_matters.py --json 一致的平台分布/24h/深夜指标，
        # 直接挂进 base（card_html.py 将 analysis.base 作为 human 消费）。
        try:
            bs = breakdown_stats(recs)
            if isinstance(a.get("base"), dict):
                a["base"].update(bs)
            a["breakdown"] = bs
        except Exception:
            pass

        if source_stats:
            a["sources"] = source_stats
        if oc_roots:
            a["openclaw_roots"] = oc_roots
        if unsupported:
            a["unsupported_sources"] = unsupported
        if web_ai:
            a["web_ai"] = web_ai

    cmp_rows = []
    if compare:
        cmp_rows.append({"label": label, "metrics": metrics_of(a)})
        for back in (1, 2):
            pa = shift_period(period, anchor, back)
            p_start, p_end, p_label, _ = resolve_range(period, pa)
            p_ev, _ = collect_events(agent, platform, sessions, home, p_start, p_end,
                                     paths=paths)
            cmp_rows.append({"label": p_label,
                             "metrics": metrics_of(analyze(p_ev, gap_min, think_gap_min))})
        cmp_rows = [r for r in cmp_rows if r["metrics"]]
        if cmp_rows:
            cmp_rows.reverse()   # 旧 → 新，表格按时间正序

    return a, label, line, note, cmp_rows


def _demo_anchor(path):
    """读演示对话的中间日期当锚点，避免“过了几个月再试就没数据”。"""
    try:
        first = last = None
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    t = json.loads(line).get("timestamp")
                except Exception:
                    continue
                if not t:
                    continue
                d = str(t)[:10]
                if not first:
                    first = d
                last = d
        if first and last:
            return first if first == last else first
    except OSError:
        pass
    return None


def main():
    ap = argparse.ArgumentParser(
        description="健康最重要 · 本地自省报告（单文件 HTML）",
        epilog="零参数直接跑即可：python3 report.py")
    ap.add_argument("--period", choices=["day", "week", "month", "year", "all"],
                    default=None,
                    help="统计周期；all = 全部历史。不给时默认 week，"
                         "但零参数运行时按 all 处理")
    ap.add_argument("--date", default=None, help="锚点日期 YYYY-MM-DD，默认今天")
    ap.add_argument("--agent", default="*",
                    help="默认 * 表示全部 agent（不指定就是全要）")
    ap.add_argument("--sessions", default=None)
    ap.add_argument("--platform", default="auto")
    ap.add_argument("--path", default=None,
                    help="通用目录/文件：任何存 JSONL/JSON 对话的路径")
    ap.add_argument("--home", default=None,
                    help="OpenClaw 状态目录；不给就自动探测")
    ap.add_argument("--doctor", action="store_true",
                    help="只做数据探测，列出找到什么、在哪、多少条")
    ap.add_argument("--demo", action="store_true",
                    help="用内置演示对话跑一遍（不读你的真实数据，用来验证装好了）")
    ap.add_argument("--gap-min", type=float, default=DEFAULTS["gap_min"])
    ap.add_argument("--think-gap-min", type=float, default=DEFAULTS["think_gap_min"])
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true",
                    help="只输出结构化指标 JSON（默认不含典型原声文本；--raw 才带）。\n"
                         "冲突详情默认写到单独文件，不进 stdout；要看全部请加 --verbose")
    ap.add_argument("--verbose", action="store_true",
                    help="--json 包含完整 dedup.conflicts 明细（默认只含聚合，详情写到 dedup-<label>.json）")
    ap.add_argument("--json-out", default=None)
    ap.add_argument("--compare", action="store_true",
                    help="与上一、两个周期对比（多周/月趋势）")
    ap.add_argument("--raw", action="store_true",
                    help="典型原声保留原文（默认已脱敏：用户名/数字/open_id/token）")
    ap.add_argument("--no-browser", action="store_true",
                    help="不扫描浏览器历史（默认统计网页版 AI 使用）")
    ap.add_argument("--no-open", action="store_true",
                    help="生成 HTML 后不自动用浏览器打开")
    ap.add_argument("--no-deep-scan", action="store_true",
                    help="不做 OpenClaw 数据根的目录名级深扫（默认开："
                         "有界遍历各盘符根找非默认位置的 agents/sessions，"
                         "不读文件内容；也可用 HEALTH_NO_DEEP_SCAN 关闭）")
    a = ap.parse_args()
    agent_selected = any(arg == "--agent" or arg.startswith("--agent=") for arg in sys.argv[1:])
    if a.platform == "auto" and (agent_selected or a.home) and not a.path:
        a.platform = "openclaw"

    # 零参数 = 「扫描本机所有 AI 工具，出一份完整报告」。
    # 用户显式给了任何选择旗标才算「已决定」，走用户指定的口径；
    # 否则按平台 all + 周期 all 扫全量。旧版的「无参打印数据清点」
    # 已挪到 --doctor。
    _decided = (a.path or a.home or a.platform != "auto"
                or agent_selected or a.demo or a.doctor or a.date
                or a.period is not None or a.sessions)
    if not _decided:
        a.platform = "all"
        a.period = "all"
    elif a.period is None:
        a.period = "week"

    analyze._raw = bool(getattr(a, "raw", False))
    if a.raw:
        sys.stderr.write(
            "⚠️ --raw 已开启：报告/JSON 里的「典型原声」将保留原文，\n"
            "    可能含用户名/手机号/token 等敏感信息，分享前请先自行检查。\n")

    # ---- 显式参数前置校验（P0-4 / P1-1 / P1-2）----
    def _die(msg):
        sys.stderr.write("✗ " + msg + "\n")
        return 2

    if a.date:
        try:
            dt.datetime.strptime(a.date, "%Y-%m-%d")
        except ValueError:
            return _die("--date 需要形如 2026-10-22 的日期，当前是 {!r}".format(a.date))

    # 未知 --platform 要在「写看起来合法的报告/JSON」之前就 fail loudly
    # （P0-5 四入口一致性：report 与 health_matters 同一口径）。
    sel_raw = (a.platform or "auto").strip()
    if sel_raw not in ("auto", "all", ""):
        _given = {x.strip() for x in sel_raw.split(",") if x.strip()}
        _bad = _given - set(KNOWN_PLATFORMS) - {"auto", "all"}
        if _bad:
            return _die("未知 --platform：{}（可选：{}）".format(
                ",".join(sorted(_bad)), ", ".join(KNOWN_PLATFORMS)))

    def _bad_path(p):
        try:
            return not os.path.exists(os.path.expanduser(p))
        except Exception:
            return True

    if a.home:
        if _bad_path(a.home):
            return _die("您指定的 --home 路径不存在：{!r}\n"
                        "  （不给 --home 时会自动探测，给了就只认你给的这个位置）"
                        .format(a.home))
    if a.path:
        # --path 允许多个，用系统路径分隔符隔开
        plist = [p for p in str(a.path).split(os.pathsep) if p]
        bad = [p for p in plist if _bad_path(p)]
        if bad:
            return _die("您指定的 --path 不存在：{}\n"
                        "  （通用路径只认真实存在的目录/文件；不存在的路径不会静默回退）"
                        .format(bad[0]))

    for _out_arg in (a.out, a.json_out):
        if _out_arg:
            _d = os.path.dirname(os.path.abspath(os.path.expanduser(_out_arg)))
            try:
                os.makedirs(_d, exist_ok=True)
            except OSError as e:
                return _die("输出目录 {!r} 创建失败：{}".format(_d, e))

    # --demo：拿内置示例跑，不碰真实数据。
    # 用途：刚 clone 下来、本机还没装任何 AI 工具的人，也能验证代码能跑。
    demo_file = os.path.join(HERE, "examples", "demo-chat.jsonl")
    if not os.path.exists(demo_file):
        # pip 安装后从 <prefix>/share/health-matters-most/examples/ 取
        for _base in {sys.prefix, sys.exec_prefix, sys.base_prefix}:
            _c = os.path.join(_base, "share", "health-matters-most",
                              "examples", "demo-chat.jsonl")
            if os.path.exists(_c):
                demo_file = _c
                break
    if getattr(a, "demo", False):
        if not os.path.exists(demo_file):
            sys.stderr.write("✗ 演示数据缺失：%s\n" % demo_file)
            return 2
        a.path = demo_file
        a.platform = "generic"
        a.home = None          # 不读真实实例
        if not a.date:
            a.date = _demo_anchor(demo_file) or "2026-10-01"
        sys.stderr.write("ℹ 演示模式：用内置 %s 跑，不读你的真实数据。\n\n"
                         % os.path.basename(demo_file))

    # None = 默认开、可被 HEALTH_NO_DEEP_SCAN 否决；--no-deep-scan = 显式关
    _deep = False if getattr(a, "no_deep_scan", False) else None

    # --doctor：只报“本机有什么数据”，不生成报告
    if getattr(a, "doctor", False):
        import probe as _probe
        try:
            rep = _probe.scan(a.home, deep_scan=_deep)
        except _probe.InvalidPathError as e:
            sys.stderr.write("✗ " + str(e) + "\n")
            return 2
        # 统一走 UTF-8 安全输出：cp1252/cp936 下不再 UnicodeEncodeError（P0-2）
        try:
            import iocfg as _ioc
            if getattr(a, "json", False):
                _ioc.safe_print(json.dumps(rep, ensure_ascii=False, indent=2,
                                           default=str))
            else:
                _ioc.safe_print(_probe.describe(rep))
        except Exception:
            print(_probe.describe(rep))
        return 0 if _probe.total_rows(rep) or rep.get("others") else 1

    anchor = (dt.datetime.strptime(a.date, "%Y-%m-%d").date() if a.date
              else dt.datetime.now(CN).date())
    sess = a.sessions or default_sessions(a.agent)

    # --compare 对「全部历史」没有意义（没有「上一期」可比），忽略并告知。
    if a.compare and a.period == "all":
        sys.stderr.write("ℹ --period all 没有上一期可比，已忽略 --compare。\n\n")
        a.compare = False

    _browser = not getattr(a, "no_browser", False) and not getattr(a, "demo", False)

    _progress = None if getattr(a, "json", False) else True
    ana, label, line, note, cmp_rows = build(a.period, anchor, a.agent, a.platform, sess,
                                             a.home, a.gap_min, a.think_gap_min,
                                             paths=getattr(a, 'path', None),
                                             compare=a.compare,
                                             browser=_browser,
                                             progress=_progress,
                                             deep_scan=_deep)

    # 空数据保护 + 自动降级：绝不静默生成空报告，但也绝不轻易说“没数据”。
    # 老版本在这里会「成功」地写出一份 147 字节的空壳，让人以为跑通了，
    # 实际什么都没读到——这是最坏的失败方式。
    #
    # 新行为：本周期空 → 自动换更宽的口径（week→month→year），并明确告知。
    # 用户敲一句 `python3 report.py` 就该拿到东西，而不是先去读文档学参数。
    if not ana or not (ana.get("base") or {}).get("count"):
        # "all" 已经是最大口径，没数据就是真没数据，不用再放宽重扫
        _order = ["day", "week", "month", "year", "all"]
        try:
            start_i = _order.index(a.period)
        except ValueError:
            start_i = 1
        for wider in _order[start_i + 1:]:
            w_ana, w_label, w_line, w_note, w_cmp = build(
                wider, anchor, a.agent, a.platform, sess, a.home,
                a.gap_min, a.think_gap_min,
                paths=getattr(a, 'path', None), compare=a.compare,
                browser=_browser, progress=_progress, deep_scan=_deep)
            if w_ana and (w_ana.get("base") or {}).get("count"):
                sys.stderr.write(
                    "ℹ %s 这个周期内没有对话，已自动改用「%s」。\n"
                    "  （想固定口径可加 --period %s）\n\n" % (label, w_label, wider))
                ana, label, line, note, cmp_rows = w_ana, w_label, w_line, w_note, w_cmp
                break

    if not ana or not (ana.get("base") or {}).get("count"):
        import probe as _probe
        try:
            rep = _probe.scan(a.home, deep_scan=_deep)
        except _probe.InvalidPathError as e:
            sys.stderr.write("✗ " + str(e) + "\n")
            return 2
        sys.stderr.write("\n✗ 任何时间口径下都没读到对话数据，所以不出报告。\n\n")
        sys.stderr.write("这是我看到的：\n")
        sys.stderr.write(_probe.describe(rep) + "\n")
        if _probe.total_rows(rep):
            sys.stderr.write(
                "\n探测到有会话数据但本周期没匹配到——可能是时区/时间字段口径，"
                "先跑 --doctor 看一下数据覆盖的时间范围。\n")
        else:
            sys.stderr.write(
                "\n换个思路：\n"
                "  · 数据在别处       → --home <状态目录> 或 --path <目录>\n"
                "  · 想看全部 agent   → 默认就是全部，不用加参数\n"
                "  · 想先验证安装     → python3 report.py --demo\n"
                "  · 只想探一下数据   → python3 report.py --doctor\n")
        return 2

    # 适配器收集阶段的警告必须让用户看见（不能静默吞异常 / 漏数据）
    try:
        from adapters.discover import collect as _collect
        for _e in getattr(_collect, "errors", []) or []:
            sys.stderr.write("⚠️ 适配器读取失败：" + _e + "\n")
    except Exception:
        pass

    os.makedirs(DEFAULTS["out_dir"], exist_ok=True)
    jout = a.json_out or os.path.join(DEFAULTS["out_dir"], f"selfreport-{label}.json")
    with open(jout, "w", encoding="utf-8") as fh:
        json.dump({"label": label, "analysis": ana}, fh, ensure_ascii=False,
                  indent=2, default=str)

    if a.json:
        # 默认不把典型原声的原文打到 stdout（P0-1）；--raw 才带
        payload = ana
        if not getattr(a, "raw", False):
            import copy as _copy
            payload = _copy.deepcopy(ana)
            for s in (payload.get("signals") or {}).values():
                for h in s.get("hits") or []:
                    h["text"] = _mask(h.get("text"))
            for h in payload.get("blackholes") or []:
                h["text"] = _mask(h.get("text"))

        # 默认 --json 只给聚合层：conflict_clusters + 计数，不把 5k+ 条冲突详情塞 stdout。
        # --verbose 才带完整 conflicts 列表；不带时把冲突详情写到单独的 dedup-<label>.json，
        # 供需要排查的人查看（冲突里含脱敏后的 event_key/session_id/digest，体积大）。
        dedup_full = (payload.get("dedup") or {})
        confs = dedup_full.get("conflicts") or []
        if confs and not getattr(a, "verbose", False):
            # 聚合层：保留 cluster 列表 + 各 reason 计数；丢掉逐条 conflicts
            from collections import Counter
            reason_counts = Counter(str(c.get("reason") or "conflict")
                                    for c in confs)
            dedup_summary = {
                "conflict_total": len(confs),
                "conflict_reasons": dict(reason_counts),
                "conflict_clusters": dedup_full.get("conflict_clusters") or [],
                "errors": dedup_full.get("errors") or [],
            }
            # 详情写旁路文件（与 selfreport-<label>.json 同目录）
            dedup_path = os.path.join(
                DEFAULTS["out_dir"], "dedup-%s.json" % label)
            try:
                with open(dedup_path, "w", encoding="utf-8") as fh:
                    json.dump({"label": label, "dedup": dedup_full}, fh,
                              ensure_ascii=False, indent=2, default=str)
                sys.stderr.write("ℹ %d 条冲突详情已写入 %s（--verbose 可打到 stdout）\n"
                                 % (len(confs), dedup_path))
            except OSError:
                pass
            payload["dedup"] = dedup_summary
        print(json.dumps(payload, ensure_ascii=True, indent=2, default=str))
        return

    print(f"{line} | 你的消息 {ana['user']['count']} 条 | 约 {ana['base']['tokens']} token")

    out = a.out or os.path.join(DEFAULTS["out_dir"], f"selfreport-{label}.html")
    try:
        import importlib
        _disc = importlib.import_module("adapters.discover")
        plat_labels = _disc.PLATFORM_LABELS
    except Exception:
        plat_labels = None
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(render_html(ana, label, line, note, compare=cmp_rows,
                             platform_labels=plat_labels))
    print(f"html: {out}", file=sys.stderr)
    print(f"json: {jout}", file=sys.stderr)

    # 自省报告是给自己看的：写完直接在默认浏览器里打开。
    # --no-open / 非 TTY（管道、cron）时只给路径。
    if not getattr(a, "no_open", False) and sys.stdout.isatty():
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(out))
        except Exception as e:
            sys.stderr.write("⚠️ 自动打开浏览器失败（%r），请手动打开上面的文件。\n" % e)

    print(out)


if __name__ == "__main__":
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    sys.exit(main())
