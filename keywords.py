#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · 关键词 / 口头禅统计（支持周期 + 变迁）
不碰具体内容，只统计"你今天/本周/本月反复说了哪些词"，再生成一句俏皮话，
并给出「口头禅变迁」：周期内分桶 Top 词 + 与上一周期的对比。

用法：
  python3 keywords.py --period week [--date 2026-10-08] [--platform all]
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import health_matters as hm  # noqa

# 情绪/口头禅
MOOD = ["服了", "我服了", "醉了", "麻了", "离谱", "绝了", "卧槽", "我靠", "笑死", "哈哈",
        "崩溃", "裂开", "好家伙", "天呐", "哎呀", "我去", "无奈", "尴尬", "凉了", "惨",
        "真不错", "不错", "牛逼", "加油", "谢谢", "感谢", "辛苦了", "辛苦", "难为", "心疼",
        "累了", "疲惫"]
# 驱动/指令词（让 AI 持续干活）
DRIVE = ["继续", "接着", "接着干", "继续跑", "别停", "不要偷懒", "保持", "加把劲",
         "帮我", "麻烦", "你去", "替我", "安排", "搞定", "收拾", "再来", "接着弄",
         "改一下", "看一下", "弄一下", "搞定它", "都可以", "上"]


# 单字白名单词会严重误报（如 "上" 命中一切含 "上" 的句子）。
# 统计时跳过长度为 1 的词，避免把无意义单字当成高频用语。
_MIN_TERM_LEN = 2


def count_terms(texts, terms):
    """在同一 scope 的用户消息文本上统计预设白名单词命中次数。

    - 只用预设 ``terms`` 白名单，不做开放词频、不引用原文。
    - 过滤单字词（``_MIN_TERM_LEN``），消除单字假阳性。
    - 同一行内长短词重叠时，长词优先（如 "辛苦了" 命中后不再重复计 "辛苦"）。
    """
    terms = [t for t in terms if t and len(t) >= _MIN_TERM_LEN]
    hits = {}
    for line in texts:
        if not line:
            continue
        # 每行独立计数；长词优先匹配，避免子串重叠双计。
        for t in sorted(terms, key=len, reverse=True):
            n = line.count(t)
            if not n:
                continue
            hits[t] = hits.get(t, 0) + n
            line = line.replace(t, "\x00")  # 已匹配片段置空，短词不再重复命中
    return hits


def topn(hits, n=5):
    return sorted(hits.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def analyze(events):
    texts = [c for _, r, c in events if r == "user"]
    mood = count_terms(texts, MOOD)
    drive = count_terms(texts, DRIVE)
    return {
        "mood_top": topn(mood, 5),
        "drive_top": topn(drive, 5),
        "mood_total": sum(mood.values()),
        "drive_total": sum(drive.values()),
    }


def quip(a):
    if a["mood_top"]:
        w, c = a["mood_top"][0]
        return f"今天你说了 {c} 次「{w}」，情绪挺丰富的。"
    if a["drive_top"]:
        w, c = a["drive_top"][0]
        return f"今天你驱动 AI 干活 {c} 次（「{w}」），老板味儿很足。"
    return "今天话不多，是个安静的乖孩子。"


def _buckets(start, end, period):
    """把周期切成子桶：周→按天；月→按周；年→按月。返回 [(label, bstart, bend)]。"""
    out = []
    if period == "day":
        return [(start.strftime("%m-%d"), start, end)]
    if period == "week":
        d = start
        while d <= end:
            out.append((d.strftime("%m-%d"), d, d))
            d += dt.timedelta(days=1)
    elif period == "month":
        d = start
        while d <= end:
            wend = min(d + dt.timedelta(days=6), end)
            out.append((d.strftime("%m-%d") + "周", d, wend))
            d = wend + dt.timedelta(days=1)
    else:  # year
        y = start.year
        for m in range(1, 13):
            bs = dt.date(y, m, 1)
            be = (bs + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
            if be < start or bs > end:
                continue
            out.append((f"{m}月", max(bs, start), min(be, end)))
    return out


def change_over_time(events, start, end, period):
    rows = []
    for label, bs, be in _buckets(start, end, period):
        ev = [(t, r, c) for t, r, c in events if bs <= t.date() <= be]
        a = analyze(ev)
        rows.append({
            "bucket": label,
            "mood_top": a["mood_top"][0][0] if a["mood_top"] else None,
            "drive_top": a["drive_top"][0][0] if a["drive_top"] else None,
            "count": len([1 for _, r, _ in ev if r == "user"]),
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", choices=["day", "week", "month", "year"], default="day")
    ap.add_argument("--date", default=None)
    ap.add_argument("--agent", default=hm.DEFAULTS["agent"])
    ap.add_argument("--sessions", default=None)
    ap.add_argument("--platform", default="openclaw")
    ap.add_argument("--home", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    anchor = (dt.datetime.strptime(a.date, "%Y-%m-%d").date() if a.date
              else dt.datetime.now(hm.CN).date())
    start, end, label, _ = hm.resolve_range(a.period, anchor)
    sess = a.sessions or hm.default_sessions(a.agent)
    events, platforms = hm.collect_events(a.agent, a.platform, sess, a.home, start, end,
                                     paths=getattr(a, 'path', None))
    res = analyze(events)

    # 上一等长周期对比
    length = (end - start).days + 1
    p_start, p_end = start - dt.timedelta(days=length), start - dt.timedelta(days=1)
    prev_events, _ = hm.collect_events(a.agent, a.platform, sess, a.home, p_start, p_end,
                                     paths=getattr(a, 'path', None))
    prev = analyze(prev_events)

    cot = change_over_time(events, start, end, a.period)

    payload = {
        "period": a.period, "label": label,
        "range": [start.isoformat(), end.isoformat()],
        "platforms": sorted(platforms),
        "mood_top": res["mood_top"], "drive_top": res["drive_top"],
        "mood_total": res["mood_total"], "drive_total": res["drive_total"],
        "quip": quip(res),
        "change_over_time": cot,
        "prev": {"mood_top": prev["mood_top"][:1], "drive_top": prev["drive_top"][:1],
                 "mood_total": prev["mood_total"], "drive_total": prev["drive_total"]},
    }

    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"=== {label} 口头禅/关键词（{a.period}）===")
    print("情绪 Top5:", "、".join(f"{w}x{n}" for w, n in res["mood_top"]) or "（无）")
    print("驱动 Top5:", "、".join(f"{w}x{n}" for w, n in res["drive_top"]) or "（无）")
    print("合计: 情绪词", res["mood_total"], "次 · 驱动词", res["drive_total"], "次")
    print("俏皮话:", quip(res))
    print("--- 口头禅变迁 ---")
    for row in cot:
        print(f"  {row['bucket']}: 情绪「{row['mood_top'] or '-'}」 驱动「{row['drive_top'] or '-'}」（{row['count']} 条）")
    def _t(x):
        return x[0][0] if x else "-"
    print("--- 与上一周期对比 ---")
    print(f"  情绪 Top1: 本轮「{_t(res['mood_top'])}」 ← 上轮「{_t([prev['mood_top'][0]] if prev['mood_top'] else [])}」")
    print(f"  驱动 Top1: 本轮「{_t(res['drive_top'])}」 ← 上轮「{_t([prev['drive_top'][0]] if prev['drive_top'] else [])}」")


if __name__ == "__main__":
    main()
