# -*- coding: utf-8 -*-
"""v3.0.2 分享卡回归：熬夜钟「最晚一次」与真实输入常用语。"""
import datetime as dt
import json
import os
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
import health_matters as hm
import keywords
from adapters.base import Rec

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


def rec(day, hour, minute, text="继续", platform="openclaw", role="user"):
    return Rec(dt.datetime(2026, 11, day, hour, minute, tzinfo=hm.CN),
               role, text, platform)


def main():
    sec("night-clock latest semantics")
    older_midnight = dt.datetime(2026, 11, 10, 0, 37, tzinfo=hm.CN)
    newer_evening = dt.datetime(2026, 12, 4, 22, 25, tzinfo=hm.CN)
    latest = hm.latest_on_night_clock([older_midnight, newer_evening])
    ok("00:37 on an earlier date beats 22:25 on the final date",
       latest == older_midnight and hm.night_clock_minutes(latest) >= 24 * 60,
       repr((latest, hm.night_clock_minutes(latest))))

    late_evening = dt.datetime(2026, 11, 10, 23, 50, tzinfo=hm.CN)
    after_midnight = dt.datetime(2026, 12, 4, 1, 37, tzinfo=hm.CN)
    latest2 = hm.latest_on_night_clock([late_evening, after_midnight])
    ok("01:37 is later than 23:50 on the night clock",
       latest2 == after_midnight,
       repr((latest2, hm.night_clock_minutes(latest2))))

    utc_midnight = dt.datetime(2026, 11, 10, 16, 37, tzinfo=dt.timezone.utc)
    expected_cn_midnight = dt.datetime(2026, 11, 11, 0, 37, tzinfo=hm.CN)
    latest3 = hm.latest_on_night_clock([utc_midnight, newer_evening])
    ok("UTC input is converted to the GMT+8 reporting clock before comparison",
       latest3 == expected_cn_midnight,
       repr((latest3, expected_cn_midnight)))

    sec("breakdown and hourly chart use the same records/timezone")
    recs = [
        rec(10, 0, 37, "继续跑测试"),
        rec(12, 22, 25, "收尾"),
        rec(12, 12, 5, "中午看一下"),
    ]
    bs = hm.breakdown_stats(recs)
    ok("00 bucket is visibly non-zero in by_hour",
       bs["by_hour"][0] == 1,
       repr(bs["by_hour"]))
    ok("night_latest_time picks the same 00:37 user activity",
       bs["night_latest_time"].hour == 0 and bs["night_latest_time"].minute == 37,
       repr(bs["night_latest_time"]))
    ev = [(r.ts, r.role, r.text) for r in recs]
    cw = hm.compute_window(ev)
    ok("compute_window exposes the same night-clock field",
       cw["night_latest_time"].hour == 0 and cw["night_latest_time"].minute == 37,
       repr(cw["night_latest_time"]))

    sec("card RX stays consistent with the 24h chart")
    by_hour = [0] * 24
    by_hour[0] = 3
    payload = {
        "label": "2026-11",
        "range": ["2026-11-01", "2026-11-30"],
        "human": {
            "messages": 10,
            "chars": 500,
            "tokens": 150,
            "active_min": 30,
            "longest_min": 125,
            "late_night_msgs": 3,
            "by_hour": by_hour,
            "latest_time": "2026-11-30T22:25:00+08:00",
            "night_latest_time": "2026-11-10T00:37:00+08:00",
            "think_min": 20,
        },
    }
    card = card_html.normalize_report_payload(payload)
    ok("RX uses 00:37, not the chronologically last 22:25",
       "最晚一次 00:37 还在喂 Prompt" in card["health"]["advice"],
       card["health"]["advice"])
    ok("RX time belongs to the same non-empty 00 hour bucket shown by the chart",
       card["hourly_distribution"][0] > 0 and "00:37" in card["health"]["advice"],
       repr((card["hourly_distribution"][:3], card["health"]["advice"])))

    legacy = dict(payload)
    legacy["human"] = dict(payload["human"])
    legacy["human"].pop("night_latest_time")
    legacy_card = card_html.normalize_report_payload(legacy)
    ok("legacy payloads without the new field still fall back to latest_time",
       "最晚一次 22:25 还在喂 Prompt" in legacy_card["health"]["advice"],
       legacy_card["health"]["advice"])
    ok("fun fact marks inferred think time and analogy honestly",
       "思考/操作约" in card["health"]["fun_fact"] and "（估）" in card["health"]["fun_fact"] and
       "输入量约等于" in card["health"]["fun_fact"],
       card["health"]["fun_fact"])

    no_hourly = json.loads(json.dumps(payload))
    no_hourly["human"]["by_hour"] = [0] * 24
    no_hourly_card = card_html.normalize_report_payload(no_hourly)
    ok("peak-hour slot is never fabricated from latest-time fallback",
       no_hourly_card["summary"]["peak_hour"] is None,
       repr(no_hourly_card["summary"]["peak_hour"]))

    sec("real user-input phrase extraction")
    events = [
        rec(1, 10, 0, "继续跑测试，先把红绿确认掉"),
        rec(2, 10, 0, "继续跑测试，别停"),
        rec(3, 10, 0, "继续，先把回归跑完"),
        rec(4, 10, 0, "回执写清楚根因"),
        rec(5, 10, 0, "回执写清楚测试退出码"),
        rec(6, 10, 0, " assistant 里的词不该算", role="assistant"),
        rec(7, 10, 0, "[OpenClaw exec completion] 回执写清楚"),
        rec(8, 10, 0, "```\n回执写清楚\n```"),
        rec(9, 10, 0, "回执写清楚 https://example.com/private C:\\Users\\alice\\secret"),
    ]
    mined = keywords.extract_real_phrases(events)
    words = [x["word"] for x in mined["terms"]]
    ok("open n-gram mining finds phrases absent from the old preset whitelist",
       "回执写清楚" in words,
       repr(mined["terms"]))
    ok("assistant/system/code-fence text does not contribute to frequency",
       all(x["word"] != "回执写清楚" or x["count"] == 3 for x in mined["terms"]),
       repr(mined["terms"]))
    ok("source platform coverage is reported without raw text",
       mined["source_platforms"] == ["openclaw"] and
       mined["analyzed_messages"] == 6,
       repr({k: mined[k] for k in ("source_platforms", "analyzed_messages", "filtered_messages")}))

    longpaste = "粘贴上下文" + "很长的材料" * 80
    noisy = [
        rec(1, 9, 0, longpaste),
        rec(2, 9, 0, longpaste),
        rec(3, 9, 0, "正常短句正常短句"),
        rec(4, 9, 0, "正常短句正常短句"),
    ]
    noisy_mined = keywords.extract_real_phrases(noisy)
    noisy_words = [x["word"] for x in noisy_mined["terms"]]
    ok("pasted long text is excluded while genuine repeated short input remains",
       not any("很长的材料" in w or "粘贴上下文" in w for w in noisy_words) and
       any("正常短句" in w for w in noisy_words),
       repr(noisy_mined["terms"]))

    vocative = [
        rec(1, 9, 0, "阿猫，帮我验收"),
        rec(2, 9, 0, "阿猫，继续验收"),
    ]
    vocative_words = [x["word"] for x in keywords.extract_real_phrases(vocative)["terms"]]
    ok("leading forms of address are not promoted as content phrases",
       "阿猫" not in vocative_words,
       repr(vocative_words))

    sec("card terms metadata")
    card_raw = {
        "label": "2026-11",
        "range": ["2026-11-01", "2026-11-30"],
        "human": {"messages": 4, "chars": 80, "tokens": 20,
                  "terms": mined["terms"]},
        "keywords": mined,
    }
    normalized = card_html.normalize_report_payload(card_raw)
    ok("card keeps mined terms and platform coverage metadata",
       normalized["terms"] and
       normalized["meta"]["terms_method"] == "real-user-cjk-ngram-v1" and
       normalized["meta"]["terms_source_platforms"] == ["OpenClaw"],
       repr({"terms": normalized["terms"], "meta": normalized["meta"]}))
    ok("RX catchphrase chip is derived from mined input, not template filler",
       normalized["health"].get("catchphrase") == normalized["terms"][0]["word"],
       repr(normalized["health"].get("catchphrase")))

    template = open(os.path.join(ROOT, "templates", "share_card.html"), encoding="utf-8").read()
    ok("template no longer says terms are matched from a preset list",
       "按预设词表匹配" not in template and "真实输入提取" in template and "高频输入" in template,
       "preset wording still present")
    ok("template truthfully labels partial text coverage",
       "仅统计了" in template and "无可用原文" in template,
       "partial-coverage wording missing")

    print("\n===== SUMMARY =====")
    print("PASS:", PASS)
    print("FAIL:", FAIL)
    for name, info in FAILURES:
        print("  ✗", name, "::", info[:240])
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
