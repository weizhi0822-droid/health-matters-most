#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · 高频短语统计（支持周期 + 变迁）
从真人 user 输入里做开放中文 n-gram 统计，只输出聚合短语/次数，不输出原文；
并给出「高频短语变迁」：周期内分桶 Top 短语 + 与上一周期的对比。

用法：
  python3 keywords.py --period week [--date 2026-10-08] [--platform all]
"""
import argparse
import datetime as dt
import json
import math
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import health_matters as hm  # noqa


# ---- 真实用户输入高频短语抽取（开放 n-gram，不用预设词表选词） ----
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_WHITESPACE_RE = re.compile(r"\s+")
_MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]\n]{0,120}\]\([^)\n]{0,200}\)")
_XMLish_RE = re.compile(r"<[^>\n]{1,160}>")
_INLINE_CODE_RE = re.compile(r"`[^`\n]{0,240}`")
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)[^\s，。；、）\)\"']+")
_WIN_PATH_RE = re.compile(r"(?i)\b[a-z]:[\\/][^\s，。；、）\)\"']+")
_POSIX_PATH_RE = re.compile(r"(?<![\w.])/(?:[\w.@+\-]+/)+[\w.@+\-]+")
_SEPARATOR_CHARS = " \t\r\n，。！？；：,.!?;:…—~·「」『』“”‘’（）()[]【】<>《》/\\|_-"

_PHRASE_STOP_EXACT = {
    "这个", "那个", "一下", "一个", "一些", "可以", "可能", "现在", "已经",
    "还是", "就是", "不是", "没有", "没什么", "什么", "怎么", "怎样", "为什么",
    "这样", "那样", "然后", "因为", "所以", "如果", "但是", "不过", "我们",
    "你们", "他们", "自己", "知道", "感觉", "时候", "问题", "地方", "东西",
    "大家", "好的", "好吧", "好嘞", "嗯嗯", "是的", "对对", "对的", "不行",
    "不能", "不用", "应该", "需要", "直接", "正在", "注意", "确认", "完毕",
    "完成", "成功", "失败", "错误", "无法", "有点", "这边", "那边", "里面",
    "上面", "下面", "前面", "后面", "之前", "之后", "目前", "刚才", "看看",
    "谢谢", "感谢", "辛苦", "辛苦了", "麻烦", "你好", "您好",
}
_BAD_START_CHARS = set("的了在和就都还又也或且但因如所很最我你他她它这那有没个些把被")
_BAD_END_CHARS = set("的了在和就都还又也或且但因如所很最我你他她它这那有没是了吗呢吧啊呀嘛个些把被")
_FUNCTION_CHARS = set("的一了是都不很在和我你他她它这那有没无个些吗呢吧啊呀嘛么被把让给向对从与及或而且但因为所以如果就才又再先要会能可")
_VERBISH_STARTS = ("帮", "请", "给", "让", "叫", "别")


def _record_text_platform(item):
    if hasattr(item, "role"):
        return (getattr(item, "role", ""), getattr(item, "text", "") or "",
                getattr(item, "platform", None))
    if isinstance(item, (list, tuple)) and len(item) >= 3:
        platform = item[3] if len(item) >= 4 else None
        return item[1], item[2] or "", platform
    return "", "", None


def _system_or_injected(text):
    try:
        from adapters.base import clean_text, is_system
    except Exception:
        return False, str(text or "")
    cleaned = clean_text(text)
    return bool(is_system(text) or is_system(cleaned)), cleaned


def _line_is_noise(line):
    compact = re.sub(r"\s+", "", line)
    if len(compact) < 2 or len(compact) > 240:
        return True
    cjk = sum(1 for c in compact if "\u4e00" <= c <= "\u9fff")
    if cjk < 2:
        return True
    if len(compact) >= 30 and cjk / len(compact) < 0.22:
        return True
    symbols = sum(1 for c in compact if c in "{}[]()=<>/\\_|;:#$%&*+-")
    if len(compact) >= 24 and symbols / len(compact) > 0.18:
        return True
    low = line.lower()
    if re.match(r"^\s*(?:\d{4}[-/]\d{1,2}|\d{1,2}:\d{2}|\[[\d: .-]+\])", line):
        return True
    if any(x in low for x in ("traceback", "stack trace", "npm err", "exception in thread")):
        return True
    return False


def sanitize_user_text(text):
    """把一条 user 记录收成适合做短语统计的中文行；噪音返回空串。"""
    injected, cleaned = _system_or_injected(text)
    if injected or not cleaned or not cleaned.strip():
        return ""
    cleaned = re.sub(r"```[\s\S]*?(?:```|$)", "\n", cleaned)
    cleaned = cleaned.replace("\r", "\n")
    lines = []
    for rawline in cleaned.split("\n"):
        if rawline.startswith(("    ", "\t")):
            continue
        s = rawline.strip()
        if not s or s.startswith(">"):
            continue
        s = re.sub(r"^[-*+]\s+", "", s)
        s = _URL_RE.sub(" ", s)
        s = _MARKDOWN_LINK_RE.sub(" ", s)
        s = _INLINE_CODE_RE.sub(" ", s)
        s = _WIN_PATH_RE.sub(" ", s)
        s = _POSIX_PATH_RE.sub(" ", s)
        s = re.sub(r"\b(?:sk|ghp|gho|ghu|ghs|ghr|glpat|npm|pypi|xox[baprs])[-_][\w\-]+\b", " ", s, flags=re.I)
        try:
            import redact
            s = redact.mask(s)
        except Exception:
            pass
        s = _XMLish_RE.sub(" ", s)
        s = _WHITESPACE_RE.sub(" ", s).strip()
        if _line_is_noise(s):
            continue
        lines.append(s)
    return "\n".join(lines)


def _mostly_function_chars(w):
    return sum(1 for c in w if c in _FUNCTION_CHARS) / max(1, len(w)) >= 0.65


def _valid_phrase(w, count, msgfreq, min_count):
    if len(w) < 2 or len(w) > 8:
        return False
    if count < min_count or msgfreq < 2:
        return False
    if w in _PHRASE_STOP_EXACT or len(set(w)) == 1:
        return False
    if _mostly_function_chars(w):
        return False
    return True


def _edge_penalty(w):
    bad_start = w[0] in _BAD_START_CHARS
    bad_end = w[-1] in _BAD_END_CHARS and not w.startswith(_VERBISH_STARTS)
    if bad_start and bad_end:
        return 0.55
    if bad_start or bad_end:
        return 0.72
    return 1.0


def _common_substring_len(a, b):
    best = 0
    for i in range(len(a)):
        for j in range(len(b)):
            n = 0
            while i + n < len(a) and j + n < len(b) and a[i + n] == b[j + n]:
                n += 1
            best = max(best, n)
    return best


def _phrase_cohesion(w, counts, unigram_total):
    vals = []
    for i in range(1, len(w)):
        left, right = w[:i], w[i:]
        lc, rc = counts.get(left, 0), counts.get(right, 0)
        if not lc or not rc:
            continue
        vals.append(counts.get(w, 0) * max(1, unigram_total) / float(lc * rc))
    return min(vals) if vals else 0.0


def _inside_fixedness(counter):
    inner = [n for ch, n in (counter or {}).items() if ch not in ("^", "$")]
    total = sum(inner)
    if not total:
        return 0.0
    return max(inner) / float(total)


def extract_real_phrases(records, top_n=6, min_count=2, max_n=8):
    """从真人 user 输入里做开放中文 n-gram 高频短语统计。

    输入既可以是 Rec（保留 platform 来源），也可以是兼容旧格式的
    ``(ts, role, text)``。返回结构只含聚合短语/次数与来源覆盖，不含原文。
    """
    counts = Counter()
    msgfreq = Counter()
    left_contexts = {}
    right_contexts = {}
    user_msgs = {}
    analyzed_msgs = {}
    analyzed_total = 0
    user_total = 0
    vocative_counts = Counter()

    for item in records or []:
        role, text, platform = _record_text_platform(item)
        if role != "user":
            continue
        platform = platform or "unknown"
        user_total += 1
        user_msgs[platform] = user_msgs.get(platform, 0) + 1
        cleaned = sanitize_user_text(text)
        if not cleaned:
            continue
        analyzed_total += 1
        analyzed_msgs[platform] = analyzed_msgs.get(platform, 0) + 1
        per_message = Counter()
        message_ngrams = set()
        for match in _CJK_RUN_RE.finditer(cleaned):
            seq = match.group(0)
            if len(seq) < 2:
                continue
            before = cleaned[:match.start()].strip(_SEPARATOR_CHARS)
            after = cleaned[match.end():].strip(_SEPARATOR_CHARS)
            if not before and after and len(seq) <= max_n:
                vocative_counts[seq] += 1
            upper = min(len(seq), max_n)
            for n in range(1, upper + 1):
                for i in range(0, len(seq) - n + 1):
                    ng = seq[i:i + n]
                    if per_message[ng] >= 2:
                        continue
                    per_message[ng] += 1
                    counts[ng] += 1
                    if len(ng) < 2:
                        continue
                    message_ngrams.add(ng)
                    left = seq[i - 1] if i else "^"
                    right = seq[i + n] if i + n < len(seq) else "$"
                    left_contexts.setdefault(ng, Counter())[left] += 1
                    right_contexts.setdefault(ng, Counter())[right] += 1
        for ng in message_ngrams:
            msgfreq[ng] += 1

    unigram_total = sum(n for w, n in counts.items() if len(w) == 1)
    candidates = []
    for w, c in counts.items():
        df = msgfreq.get(w, 0)
        if not _valid_phrase(w, c, df, min_count):
            continue
        if len(w) <= 4 and vocative_counts.get(w, 0) >= max(min_count, math.ceil(c * 0.45)):
            continue
        cohesion = _phrase_cohesion(w, counts, unigram_total)
        quality = 1.0
        if cohesion < 2.0:
            quality *= 0.55
        elif cohesion < 5.0:
            quality *= 0.85
        spread = min(1.0, df / float(max(1, c)))
        quality *= 0.75 + 0.25 * spread
        quality *= _edge_penalty(w)
        fixed_edge = max(_inside_fixedness(left_contexts.get(w)),
                         _inside_fixedness(right_contexts.get(w)))
        if fixed_edge >= 0.85:
            quality *= 0.45
        elif fixed_edge >= 0.65:
            quality *= 0.70
        length_weight = 1.0 + 0.16 * (len(w) - 2)
        score = c * length_weight * quality
        candidates.append({"word": w, "count": int(c), "messages": int(df),
                           "cohesion": round(cohesion, 2), "score": score})

    candidate_counts = {x["word"]: x["count"] for x in candidates}
    cover_count = Counter()
    for yword, ycount in candidate_counts.items():
        for sublen in range(2, len(yword)):
            for i in range(0, len(yword) - sublen + 1):
                sub = yword[i:i + sublen]
                if sub in candidate_counts:
                    cover_count[sub] = max(cover_count[sub], ycount)
    for x in candidates:
        cover = cover_count.get(x["word"], 0)
        if cover >= max(min_count, math.ceil(x["count"] * 0.55)):
            x["score"] *= 0.45

    candidates.sort(key=lambda x: (-x["score"], -x["count"], -len(x["word"]), x["word"]))
    selected = []
    for cand in candidates:
        w = cand["word"]
        if any(w in x["word"] or x["word"] in w or
               _common_substring_len(w, x["word"]) / float(min(len(w), len(x["word"]))) >= 0.65
               for x in selected):
            continue
        selected.append(cand)
        if len(selected) >= top_n:
            break

    source_platforms = sorted(p for p in analyzed_msgs if p != "unknown")
    textless = sorted(p for p in user_msgs
                      if p not in analyzed_msgs and p != "unknown")
    return {
        "method": "real-user-cjk-ngram-v1",
        "terms": [{"word": x["word"], "count": x["count"]} for x in selected],
        "top": [(x["word"], x["count"]) for x in selected],
        "details": [{k: x[k] for k in ("word", "count", "messages", "cohesion")}
                    for x in selected],
        "source_platforms": source_platforms,
        "textless_platforms": textless,
        "platform_user_messages": dict(sorted(user_msgs.items())),
        "platform_analyzed_messages": dict(sorted(analyzed_msgs.items())),
        "user_messages": user_total,
        "analyzed_messages": analyzed_total,
        "filtered_messages": max(0, user_total - analyzed_total),
        "min_count": min_count,
    }


def analyze(events):
    return extract_real_phrases(events, top_n=8)


def quip(a):
    terms = a.get("terms") or []
    if terms:
        w, c = terms[0]["word"], terms[0]["count"]
        return f"这阵子你反复在说「{w}」（{c} 次），它是真的占住了你的注意力。"
    return "这阵子没有反复出现的短语，输入挺分散。"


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
            "top_term": a["terms"][0]["word"] if a.get("terms") else None,
            "top_count": a["terms"][0]["count"] if a.get("terms") else 0,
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
        "method": res.get("method"),
        "terms": res.get("terms") or [],
        "term_total": sum(x.get("count") or 0 for x in res.get("terms") or []),
        "quip": quip(res),
        "change_over_time": cot,
        "prev": {"terms": (prev.get("terms") or [])[:1],
                 "term_total": sum(x.get("count") or 0 for x in prev.get("terms") or [])},
    }

    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"=== {label} 高频短语（{a.period}）===")
    print("Top5:", "、".join(f"{x['word']}x{x['count']}" for x in (res.get("terms") or [])[:5]) or "（无）")
    print("俏皮话:", quip(res))
    print("--- 高频短语变迁 ---")
    for row in cot:
        print(f"  {row['bucket']}: 「{row['top_term'] or '-'}」（{row['top_count']} 次 / {row['count']} 条）")

    def _first_term(x):
        return (x.get("terms") or [{}])[0].get("word") or "-"

    print("--- 与上一周期对比 ---")
    print(f"  Top1: 本轮「{_first_term(res)}」 ← 上轮「{_first_term(prev)}」")


if __name__ == "__main__":
    main()
