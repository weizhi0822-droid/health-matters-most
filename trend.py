#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · 趋势曲线
周期内「每日活跃时长 / 每日指令数」柱状图，单独出一张图。
- 周期内 ≤31 天：按天出柱；更长（年报）自动按月聚合，避免柱子糊成一团。

用法：python3 trend.py --period week [--date 2026-10-08] [--metric active|messages]
输出：out/trend-<label>.png
"""
import argparse
import datetime as dt
import os
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import health_matters as hm  # noqa

MAX_BARS = 31


def daily_series(events, start, end):
    days = []
    d = start
    while d <= end:
        ev = [(t, r, c) for t, r, c in events if t.date() == d]
        s = hm.compute_window(ev, hm.DEFAULTS["gap_min"], hm.DEFAULTS["think_gap_min"])
        days.append((d, s))
        d += dt.timedelta(days=1)
    return days


def bars_from_days(days, metric, max_bars=MAX_BARS):
    """返回 [(label, value, is_late)]；超过 max_bars 时按月聚合。"""
    def val(s):
        if not s:
            return 0
        return round(s["active_min"]) if metric == "active" else s["count"]

    if len(days) <= max_bars:
        return [(d0.strftime("%m-%d"), val(s), bool(s and s["late_days"])) for d0, s in days]

    agg = OrderedDict()
    for d0, s in days:
        a = agg.setdefault((d0.year, d0.month), {"v": 0.0, "c": 0, "late": False})
        if s:
            a["v"] += s["active_min"]
            a["c"] += s["count"]
            a["late"] = a["late"] or bool(s["late_days"])
    out = []
    for (y, m), a in agg.items():
        v = round(a["v"]) if metric == "active" else a["c"]
        out.append((f"{m}月", v, a["late"]))
    return out


def render(bars, title, line, unit, note, out_path, cjk_path, lat_path):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        sys.stderr.write(
            "✗ 需要 Pillow 才能出图（可选依赖）：pip install Pillow\n"
            "  · 只想要数据 → python3 report.py --period <period> --json\n"
            "  · 零依赖入口 → python3 report.py --demo\n")
        raise SystemExit(2)

    W, H = 1080, 720
    BG = (250, 246, 238); INK = (43, 43, 50); SUB = (128, 128, 140)
    TEAL = (47, 179, 154); CORAL = (255, 122, 89); GRID = (228, 222, 212)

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

    def text(x, y, t, size, fill):
        for ch in t:
            f = ffor(ch, size)
            d.text((x, y), ch, font=f, fill=fill)
            x += d.textlength(ch, font=f)

    def tw(t, size):
        return sum(d.textlength(ch, font=ffor(ch, size)) for ch in t)

    def ctext(cx, y, t, size, fill):
        text(cx - tw(t, size) / 2, y, t, size, fill)

    M = 80
    d.rectangle([0, 0, W, 14], fill=TEAL)
    text(M, 64, title, 56, INK)
    text(M, 150, line, 32, SUB)

    top, bottom = 270, 610
    left, right = 120, W - 80
    n = len(bars)
    vmax = max((b[1] for b in bars), default=0) or 1
    d.line([left, bottom, right, bottom], fill=GRID, width=2)
    slot = (right - left) / n
    bw = min(slot * 0.62, 70)
    show_val = n <= 14
    vfont = 30 if n <= 10 else 25
    step = 1 if n <= 13 else max(1, round(n / 10))

    for i, (lab, v, late) in enumerate(bars):
        cx = left + slot * (i + 0.5)
        bh = (bottom - top) * (v / vmax)
        x0, x1 = cx - bw / 2, cx + bw / 2
        if bh >= 2:
            d.rounded_rectangle([x0, bottom - bh, x1, bottom - 2], radius=8,
                                fill=(CORAL if late else TEAL))
            if show_val and v:
                ctext(cx, bottom - bh - vfont - 4, str(v), vfont, INK)
        else:
            d.rectangle([x0, bottom - 3, x1, bottom - 1], fill=GRID)
        if i % step == 0:
            ctext(cx, bottom + 16, lab, 24, SUB)

    text(M, 250, f"单位：{unit}", 28, SUB)
    text(M, H - 76, note, 26, SUB)
    text(M, H - 44, "健康最重要 · 由各框架会话记录生成 · 开源", 22, SUB)

    img.save(out_path)
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", choices=["day", "week", "month", "year"], default="week")
    ap.add_argument("--date", default=None)
    ap.add_argument("--agent", default=hm.DEFAULTS["agent"])
    ap.add_argument("--sessions", default=None)
    ap.add_argument("--platform", default="openclaw")
    ap.add_argument("--home", default=None)
    ap.add_argument("--metric", choices=["active", "messages"], default="active")
    ap.add_argument("--font", default=hm.default_font())
    ap.add_argument("--font-lat", default=hm.default_font_lat())
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    anchor = (dt.datetime.strptime(a.date, "%Y-%m-%d").date() if a.date
              else dt.datetime.now(hm.CN).date())
    start, end, label, line = hm.resolve_range(a.period, anchor)
    sess = a.sessions or hm.default_sessions(a.agent)
    events, platforms = hm.collect_events(a.agent, a.platform, sess, a.home, start, end,
                                     paths=getattr(a, 'path', None))
    bars = bars_from_days(daily_series(events, start, end), a.metric)

    by = "月" if len(bars) > MAX_BARS or (end - start).days > MAX_BARS else "天"
    title = ("每日活跃时长" if a.metric == "active" else "每日指令数")
    if (end - start).days + 1 > MAX_BARS:
        title = ("每月活跃时长" if a.metric == "active" else "每月指令数")
    unit = "分钟" if a.metric == "active" else "条"
    note = ("柱：每日" if title.startswith("每日") else "柱：每月") + \
           ("活跃时长" if a.metric == "active" else "指令数") + \
           f"｜橙=该期熬夜｜周期 {label}｜" + "平台：" + "/".join(sorted(platforms) or ["无数据"])

    os.makedirs(hm.DEFAULTS["out_dir"], exist_ok=True)
    out = a.out or os.path.join(hm.DEFAULTS["out_dir"], f"trend-{label}.png")
    render(bars, title, line, unit, note, out, a.font, a.font_lat)
    print(out)


if __name__ == "__main__":
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    main()
