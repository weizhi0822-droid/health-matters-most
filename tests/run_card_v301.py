# -*- coding: utf-8 -*-
"""v3.0.1 分享卡回归：周期标题/文案、黑胶版式避让、RX 时间口径。"""
import datetime as dt
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

import card_html

PASS = 0
FAIL = 0
FAILURES = []


def ok(name, cond, info=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        FAILURES.append((name, info))
        print("  FAIL %s  %s" % (name, info))


def sec(title):
    print("\n== %s ==" % title)


def fixture(label, rng, latest="2026-12-04 22:25:27+08:00"):
    return {
        "label": label,
        "range": rng,
        "human": {
            "messages": 10,
            "chars": 500,
            "tokens": 150,
            "active_min": 30,
            "longest_min": 125,
            "late_night_msgs": 3,
            "latest_time": latest,
            "think_min": 20,
        },
    }


def main():
    sec("period-aware title/copy")
    cases = [
        ("2026-12-04", ["2026-12-04", "2026-12-04"], "day", "我的 AI 使用日报", "今日"),
        ("2026-W49", ["2026-11-30", "2026-12-06"], "week", "我的 AI 使用周报", "本周"),
        ("2026-11-05~2026-12-04", ["2026-11-05", "2026-12-04"], "month", "我的 AI 使用月报", "本月"),
        ("2026", ["2026-01-01", "2026-12-31"], "custom", "我的 AI 使用报告", "本期"),
    ]
    for label, rng, kind, title, noun in cases:
        p = card_html.normalize_report_payload(fixture(label, rng))
        ok("period %s -> %s/%s" % (label, kind, title),
           p["meta"]["period_kind"] == kind and
           p["meta"]["report_title"] == title and
           p["meta"]["period_noun"] == noun,
           repr(p["meta"]))

    sec("RX human-readable time")
    day = card_html.normalize_report_payload(fixture(
        "2026-12-04", ["2026-12-04", "2026-12-04"]))
    ok("day RX uses HH:MM only",
       "都 22:25 了还在喂 Prompt" in day["health"]["advice"] and
       not re.search(r"\d{4}-\d{2}-\d{2}|[+]08:00", day["health"]["advice"]),
       day["health"]["advice"])

    month = card_html.normalize_report_payload(fixture(
        "2026-11-05~2026-12-04", ["2026-11-05", "2026-12-04"]))
    ok("multi-day RX says latest time without ISO",
       "最晚一次 22:25 还在喂 Prompt" in month["health"]["advice"] and
       not re.search(r"\d{4}-\d{2}-\d{2}|[+]08:00", month["health"]["advice"]),
       month["health"]["advice"])

    ok("UTC timestamps convert to GMT+8 clock time",
       card_html._human_hhmm("2026-12-04T14:25:27+00:00") == "22:25",
       card_html._human_hhmm("2026-12-04T14:25:27+00:00"))

    gen = card_html.normalize_report_payload(fixture(
        "2026-11-05~2026-12-04", ["2026-11-05", "2026-12-04"]))["generated_at"]
    now_cn = dt.datetime.now(card_html.CN)
    parsed_gen = dt.datetime.strptime(gen, "%Y-%m-%d %H:%M").replace(tzinfo=card_html.CN)
    ok("fallback generated_at uses GMT+8 report timezone",
       abs((now_cn - parsed_gen).total_seconds()) < 120,
       "generated=%r now_cn=%r" % (gen, now_cn))

    sec("vinyl layout reserves decoration space")
    template = open(os.path.join(ROOT, "templates", "share_card.html"), encoding="utf-8").read()
    width_m = re.search(r"\.vinyl-disc\s*\{[\s\S]*?width:\s*(\d+)px", template)
    right_m = re.search(r"\.vinyl-disc\s*\{[\s\S]*?right:\s*(-?\d+)px", template)
    pad_m = re.search(r'\.poster\[data-style="G"\]\s+\.header\s*\{\s*padding-right:\s*(\d+)px', template)
    ok("vinyl CSS measurements present", bool(width_m and right_m and pad_m),
       "width=%r right=%r pad=%r" % (width_m, right_m, pad_m))
    if width_m and right_m and pad_m:
        width, right, padding = int(width_m.group(1)), int(right_m.group(1)), int(pad_m.group(1))
        visible_intrusion = width + right
        ok("vinyl decoration cannot intersect header text",
           padding + 20 >= visible_intrusion,
           "padding=%s intrusion=%s" % (padding, visible_intrusion))

    print("\n===== SUMMARY =====")
    print("PASS:", PASS)
    print("FAIL:", FAIL)
    for name, info in FAILURES:
        print("  ✗", name, "::", info[:240])
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
