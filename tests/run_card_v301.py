# -*- coding: utf-8 -*-
"""v3.0.1 分享卡回归：周期标题/文案、黑胶版式避让、RX 时间口径。"""
import datetime as dt
import json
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

    sec("platform ranking names are safe real platform names")
    polluted = fixture("2026-W49", ["2026-11-30", "2026-12-06"])
    polluted["human"]["by_platform"] = {
        "openclaw": {"tokens": 100, "messages": 8},
        "OpenClaw · 家庭病历讨论标题": {"tokens": 50, "messages": 4},
        "claude code": {"tokens": 30, "messages": 3},
        r"C:\Users\AliceChen\.openclaw\agents\main\sessions\private-title": {"tokens": 20, "messages": 2},
        "DESKTOP-HOST123": {"tokens": 10, "messages": 1},
    }
    p = card_html.normalize_report_payload(polluted)
    names = [a["name"] for a in p["agents"]]
    by_name = {a["name"]: a for a in p["agents"]}
    ok("ranking uses display platform names, not AI Agent #N",
       "OpenClaw" in names and "Claude Code" in names and
       not any(x.startswith("AI Agent #") for x in names),
       repr(names))
    ok("polluted duplicate platform keys merge before ranking",
       by_name.get("OpenClaw", {}).get("human_tokens") == 170,
       repr(p["agents"]))
    dumped = json.dumps(p, ensure_ascii=False)
    ok("ranking path/session/user/host text never reaches card payload",
       all(x not in dumped for x in (
           "AliceChen", "private-title", "家庭病历", "DESKTOP-HOST123")),
       repr(p["agents"]))
    ok("unknown ranking source is labelled without echoing free text",
       by_name.get("未知平台", {}).get("human_tokens") == 10,
       repr(p["agents"]))

    legacy = card_html.normalize_report_payload({
        "label": "2026-W49",
        "range": ["2026-11-30", "2026-12-06"],
        "human": {"messages": 1, "chars": 1, "tokens": 1},
        "agents": [
            {"name": "OpenClaw · 会话标题", "human_tokens": 5, "share_pct": 50},
            {"name": r"\\NAS01\share\claude-code\session", "human_tokens": 5, "share_pct": 50},
        ],
    })
    legacy_names = [a["name"] for a in legacy["agents"]]
    ok("legacy agent list is canonicalized before display",
       legacy_names == ["OpenClaw", "Claude Code"], repr(legacy_names))

    sec("web AI dwell time is disclosed separately, never mixed into metrics")
    nested_web = {
        "label": "2026-W49",
        "range": ["2026-11-30", "2026-12-06"],
        "analysis": {
            "base": {
                "messages": 10,
                "chars": 500,
                "tokens": 150,
                "active_min": 30,
                "by_platform": {"openclaw": {"tokens": 150, "messages": 10}},
            },
            "asst": {"count": 8, "chars": 900},
            "web_ai": {
                "enabled": True,
                "total_visits": 397,
                "total_est_minutes": 251.2,
                "sites": {"Claude": {"visits": 200}},
            },
        },
    }
    webp = card_html.normalize_report_payload(nested_web)
    ok("nested report web_ai becomes separate meta.web_ai_hours",
       webp["meta"].get("web_ai_hours") == 4.2,
       repr(webp["meta"]))
    ok("web_ai does not inflate messages/tokens/active hours/ranking",
       webp["summary"]["human_messages"] == 10 and
       webp["summary"]["human_tokens"] == 150 and
       webp["summary"]["active_hours"] == 0.5 and
       len(webp["agents"]) == 1 and webp["agents"][0]["name"] == "OpenClaw",
       repr({"summary": webp["summary"], "agents": webp["agents"]}))

    no_web = card_html.normalize_report_payload(fixture(
        "2026-W49", ["2026-11-30", "2026-12-06"]))
    ok("no web_ai data leaves meta.web_ai_hours empty",
       no_web["meta"].get("web_ai_hours") is None,
       repr(no_web["meta"]))
    zero_web = fixture("2026-W49", ["2026-11-30", "2026-12-06"])
    zero_web["web_ai"] = {"enabled": True, "total_visits": 0,
                          "total_est_minutes": 0, "sites": {}}
    zero_p = card_html.normalize_report_payload(zero_web)
    ok("zero-visit web_ai block is not disclosed as a data line",
       zero_p["meta"].get("web_ai_hours") is None,
       repr(zero_p["meta"]))

    template_for_web = open(os.path.join(ROOT, "templates", "share_card.html"), encoding="utf-8").read()
    ok("template renders web AI dwell as its own source line",
       "scope-webai" in template_for_web and
       "网页 AI 停留约 ${hoursText} 小时（站点访问估算）" in template_for_web,
       "scope-webai renderer missing")

    sec("v3.0.1 layouts/themes actually enabled")
    template = open(os.path.join(ROOT, "templates", "share_card.html"), encoding="utf-8").read()
    for theme in ("midnight", "starlight", "cyber"):
        ok("theme %s enabled in template JS" % theme,
           '"%s"' % theme in re.search(r"const ALL_THEMES = \[[\s\S]*?\];", template).group(0) and
           'id="th-%s"' % theme in template,
           theme)
    ok("style E button visible and no forced A fallback",
       'id="st-E" hidden' not in template and 'if (s === "E") s = "A"' not in template,
       "E hidden/fallback still present")
    ok("style C has real midnight-radio visual treatment",
       '.poster[data-style="C"] .hero' in template and 'STYLE C: Midnight Radio' in template,
       "style C CSS missing")
    ok("random surprise stays on light themes by default",
       "const LIGHT_THEMES" in template and "pick(LIGHT_THEMES)" in template,
       "LIGHT_THEMES/pick missing")
    ok("long rolling range compacted for stamp/barcode",
       "function compactPeriodLabel" in template and "compactPeriodLabel(REPORT_DATA.period_label" in template,
       "compact helper missing")
    ok("style B stamp replaces the hidden status pill instead of overlapping it",
       '.poster[data-style="B"] .status-badge { opacity: 0; }' in template and
       '.poster[data-style="B"] .scope-line { padding-right: 176px; }' in template and
       template.index('class="doctor-stamp"') < template.index('class="header"'),
       "B stamp/pill overlap guard missing")
    ok("scope platforms wrap as whole spans, not mid-name",
       "scope-platform" in template and "white-space: nowrap" in template,
       "scope-platform wrapping rules missing")
    ok("scope disclosure uses the full header width for long real-platform lists",
       ".scope-line { display: flex; flex: 0 0 100%; order: 3;" in template and
       template.index('class="scope-line"') > template.index('class="status-badge"'),
       "scope line is still squeezed into the title column")
    ok("card copy uses platform and honest reading-burden wording",
       "个本地 AI Agent" not in template and "多 Agent 人类 Token" not in template and
       "人机杠杆率" not in template and "AI 替你跑的活" not in template and
       "阅读/思考比" in template and "AI 回复阅读负担" in template,
       "stale Agent/leverage wording remains")

    sec("vinyl layout reserves decoration space")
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
