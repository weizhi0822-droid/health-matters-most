#!/usr/bin/env python3
"""
Health Matters Most — Prompt Kit (v2.2)

Upgrades:
  1. 6-Block Share Card Architecture across all 5 styles (A-E) and 14 image models:
     Header + Hero Metric + Vital Signs + Multi-Agent Breakdown + 24h Rhythm + Rx Footer.
  2. Pre-generation human confirmation support (`--render-mode ask|image|html`) so AI
     or users explicitly choose between AI image generation and zero-model HTML screenshot
     (`card_html.py`) before generating.
  3. 100% backwards-compatible CLI flags and `hm.build_model(...)` integration.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import health_matters as hm  # type: ignore
except ImportError:
    hm = None


STYLES: Dict[str, Dict[str, str]] = {
    "A": {
        "name": "极简数字卡",
        "en": "minimalist number card, off-white background, a thin teal accent bar on top, large clean sans-serif title, one oversized hero number, rounded white cards, crisp 6-block Swiss grid layout, modern flat design",
        "cn": "极简数字卡，米白背景，顶部一条青绿色细色条，大号无衬线标题，一个超大主数字，圆角白卡，清晰 6 区块瑞士网格排版，现代扁平风",
    },
    "B": {
        "name": "体检报告（梗）",
        "en": "vintage medical checkup report, aged paper texture, structured 6-section clinical chart and table rows, a red doctor stamp, retro editorial typography",
        "cn": "复古体检报告，做旧纸张质感，结构化 6 区块体检单与表格行，红色医生盖章，复古刊物排版",
    },
    "C": {
        "name": "深夜电台",
        "en": "dark midnight background with neon blue-purple glow, moody late-night vibe, glowing 24-hour circadian bar strip, soft light, quiet melancholic editorial poster",
        "cn": "深色背景 + 霓虹蓝紫光晕，深夜氛围，带发光 24 小时节律条，柔光，安静略带 emo 的数据海报",
    },
    "D": {
        "name": "手账贴纸",
        "en": "warm beige paper, handwritten style, washi tape, sticky notes for vital signs and agent bars, cute stickers scattered around, cozy structured journal layout",
        "cn": "米黄纸纹背景，手写体，用便签纸和贴纸分区呈现生命体征与多 Agent 占比条，胶带元素点缀，温暖可爱",
    },
    "E": {
        "name": "数据海报",
        "en": "bold constructivist data poster, big flat color blocks, heavy black numerals as the visual subject, structured multi-agent bar chart and 24-hour rhythm strip",
        "cn": "大色块构成主义数据海报，粗黑体数字当视觉主体，搭配多 Agent 占比条与 24 小时节律条，潮流适合转发",
    },
}

# (chinese_text_accuracy, layout_control, general_availability)
MODEL_SCORE: Dict[str, Tuple[int, int, int]] = {
    "ideogram": (5, 5, 5),
    "gpt-image": (5, 4, 4),
    "gemini": (4, 4, 5),
    "seedream": (4, 4, 4),
    "recraft": (4, 5, 3),
    "qwen-image": (4, 3, 4),
    "kling": (3, 4, 4),
    "wanx": (3, 3, 4),
    "hunyuan": (3, 3, 4),
    "wenxin": (3, 3, 4),
    "dalle3": (2, 3, 4),
    "flux": (2, 4, 5),
    "midjourney": (1, 5, 4),
    "sdxl": (1, 3, 5),
}

MODELS: Dict[str, Dict[str, str]] = {
    "ideogram": {"family": "text", "label": "Ideogram", "size": "1080x1440"},
    "gpt-image": {"family": "nl-en", "label": "GPT Image", "size": "1024x1536"},
    "gemini": {"family": "nl-en", "label": "Gemini / Nano Banana", "size": "1080x1440"},
    "recraft": {"family": "text", "label": "Recraft", "size": "1080x1440"},
    "dalle3": {"family": "nl-en", "label": "DALL-E 3", "size": "1024x1536"},
    "seedream": {"family": "nl-cn", "label": "即梦 Seedream", "size": "1080x1440"},
    "kling": {"family": "nl-cn", "label": "可灵 Kling", "size": "1080x1440"},
    "wanx": {"family": "nl-cn", "label": "通义万相 Wanx", "size": "1080x1440"},
    "hunyuan": {"family": "nl-cn", "label": "腾讯混元", "size": "1080x1440"},
    "wenxin": {"family": "nl-cn", "label": "文心一格", "size": "1080x1440"},
    "qwen-image": {"family": "nl-cn", "label": "Qwen Image", "size": "1080x1440"},
    "flux": {"family": "sd", "label": "FLUX", "size": "1080x1440"},
    "sdxl": {"family": "sd", "label": "SDXL", "size": "1080x1440"},
    "midjourney": {"family": "mj", "label": "Midjourney v6.1", "size": "3:4"},
}


def score_of(mk: str) -> int:
    cn, lay, avail = MODEL_SCORE.get(mk, (1, 1, 1))
    return cn * 3 + lay * 2 + avail * 1


def rank_models() -> List[Tuple[str, int, Tuple[int, int, int]]]:
    ranked = [(mk, score_of(mk), MODEL_SCORE[mk]) for mk in MODELS]
    ranked.sort(key=lambda x: (-x[1], x[0]))
    return ranked


def auto_models(limit: int = 3) -> List[str]:
    return [mk for mk, _, _ in rank_models()[:limit]]


def _exact(m: Dict[str, Any]) -> Dict[str, str]:
    """Map health_matters.build_model() output into 6-block exact-text fields."""
    items_raw = m.get("items") or []
    items_fmt = ";\n    ".join(f"{l} {v} {u}".strip() for l, v, u in items_raw)

    # Multi-agent breakdown (optional list/dict from upgraded health_matters.py)
    agents = m.get("agents") or m.get("platforms_breakdown") or []
    if isinstance(agents, dict):
        total = sum(agents.values()) or 1
        agents_fmt = " | ".join(
            f"{k}: {v:,} ({round(v / total * 100, 1)}%)"
            for k, v in sorted(agents.items(), key=lambda kv: -kv[1])[:5]
        )
    elif isinstance(agents, list) and agents:
        parts = []
        for a in agents[:5]:
            if isinstance(a, dict):
                parts.append(f"{a.get('name', 'Agent')}: {a.get('human_tokens', a.get('messages', 0))} ({a.get('share_pct', 0)}%)")
            else:
                parts.append(str(a))
        agents_fmt = " | ".join(parts)
    else:
        plats = m.get("platforms") or []
        agents_fmt = ", ".join(plats) if plats else "本地 AI Agent"

    rhythm_note = m.get("rhythm_summary") or (
        f"深夜作战占比 {m['late_night_pct']}% · 高峰时段 {m.get('peak_hour', '--:--')}"
        if "late_night_pct" in m
        else "24 小时交互节律柱状条（23:00–05:00 深夜时段高亮警示）"
    )

    return {
        "title": str(m.get("title", "健康最重要")),
        "sub": str(m.get("subtitle", "")),
        "hero_k": str(m.get("hero_label", "人类消耗")),
        "hero_v": str(m.get("hero_value", "0")),
        "hero_u": str(m.get("hero_unit", "")),
        "hero_sub": str(m.get("hero_sub", "")),
        "grade": f"{m.get('grade_label', '健康评级')}：{m.get('grade', '')}",
        "items": items_fmt,
        "agents": agents_fmt,
        "rhythm": rhythm_note,
        "note": str(m.get("note", "")),
    }


def _b_text(ex: Dict[str, str], st: Dict[str, str], cfg: Dict[str, str]) -> str:
    return (
        f"Vertical 3:4 ({cfg['size']}) infographic poster, {st['en']}.\n"
        f"Strictly render ALL Chinese/English text and numbers VERBATIM without altering any digit.\n"
        f"Use a clean 6-block vertical layout:\n"
        f"1) Header: title \"{ex['title']}\", subtitle \"{ex['sub']}\", top-right stamp badge \"{ex['grade']}\".\n"
        f"2) Hero card: label \"{ex['hero_k']}\", giant bold numeral \"{ex['hero_v']} {ex['hero_u']}\", caption \"{ex['hero_sub']}\".\n"
        f"3) Vital signs 3-column cards:\n    {ex['items']}\n"
        f"4) Multi-agent breakdown horizontal bars: {ex['agents']}.\n"
        f"5) 24-hour circadian mini bar strip highlighting 23:00-05:00 in coral red: {ex['rhythm']}.\n"
        f"6) Footer prescription banner: \"{ex['note']}\" and subtle repo watermark \"github.com/weizhi0822-droid/health-matters-most\"."
    )


def _b_nl_en(ex: Dict[str, str], st: Dict[str, str], cfg: Dict[str, str]) -> str:
    return (
        f"Create a crisp 3:4 ({cfg['size']}) social share card in the style of: {st['en']}.\n"
        f"CRITICAL RULE: Keep every single number and Chinese phrase 100% exact. Do not invent or round metrics.\n"
        f"Structure the poster into 6 balanced blocks from top to bottom:\n"
        f"- Block 1 (Header): \"{ex['title']}\" | \"{ex['sub']}\" | Badge: \"{ex['grade']}\"\n"
        f"- Block 2 (Hero Metric): \"{ex['hero_k']}\" -> oversized \"{ex['hero_v']} {ex['hero_u']}\" ({ex['hero_sub']})\n"
        f"- Block 3 (Vital Signs row): {ex['items']}\n"
        f"- Block 4 (Multi-Agent horizontal bar chart): {ex['agents']}\n"
        f"- Block 5 (24h Circadian Strip, night 23:00-05:00 highlighted): {ex['rhythm']}\n"
        f"- Block 6 (Health Prescription & Footer): \"{ex['note']}\" · github.com/weizhi0822-droid/health-matters-most"
    )


def _b_nl_cn(ex: Dict[str, str], st: Dict[str, str], cfg: Dict[str, str]) -> str:
    return (
        f"请绘制一张竖版 3:4（{cfg['size']}）的高清信息图分享卡片，视觉风格：{st['cn']}。\n"
        f"严格要求：所有中文文字与数字必须 100% 原样渲染，严禁改动任何数字或编造指标，留白充足、字体清晰无乱码。\n"
        f"画面按自上而下 6 个区块清晰排布：\n"
        f"1. 顶部眉标：主标题「{ex['title']}」，副标题「{ex['sub']}」，右上角评级徽章「{ex['grade']}」。\n"
        f"2. 核心大数字卡：标签「{ex['hero_k']}」，超大号数字「{ex['hero_v']} {ex['hero_u']}」，副说明「{ex['hero_sub']}」。\n"
        f"3. 生命体征三栏卡片：\n    {ex['items']}\n"
        f"4. 多 Agent 消耗占比横向进度条：{ex['agents']}。\n"
        f"5. 24 小时交互节律极简柱状条（23:00–05:00 深夜时段标红警示）：{ex['rhythm']}。\n"
        f"6. 底部健康处方栏：「{ex['note']}」，底栏极小字水印「github.com/weizhi0822-droid/health-matters-most」。"
    )


def _b_mj(ex: Dict[str, str], st: Dict[str, str], _cfg: Dict[str, str]) -> str:
    return (
        f"{st['en']}, structured 6-section vertical infographic poster, clean Swiss grid, "
        f"title \"{ex['title']}\", giant numeral \"{ex['hero_v']} {ex['hero_u']}\", "
        f"badge \"{ex['grade']}\", multi-agent bar chart, 24-hour rhythm strip, "
        f"high legibility, zero clutter --ar 3:4 --v 6.1 --style raw"
    )


def _b_sd(ex: Dict[str, str], st: Dict[str, str], cfg: Dict[str, str]) -> str:
    pos = (
        f"masterpiece, high-res 3:4 infographic card ({cfg['size']}), {st['en']}, "
        f"6-block clean layout, title '{ex['title']}', big bold number '{ex['hero_v']} {ex['hero_u']}', "
        f"horizontal progress bars, 24h bar strip, crisp typography"
    )
    neg = "blurry text, garbled letters, watermark, cluttered layout, low contrast, deformed numerals"
    return f"Positive ({cfg['size']}, CFG 5-7, Steps 30+):\n{pos}\n\nNegative:\n{neg}"


_BUILDERS = {
    "text": _b_text,
    "nl-en": _b_nl_en,
    "nl-cn": _b_nl_cn,
    "mj": _b_mj,
    "sd": _b_sd,
}


def build(
    m: Dict[str, Any],
    style_key: str,
    model_keys: List[str],
    out_dir: str,
    label: str,
    metrics_json_hint: Optional[str] = None,
) -> Tuple[Optional[str], Optional[List[str]]]:
    if m.get("empty"):
        return None, None

    st = STYLES[style_key]
    ex = _exact(m)
    os.makedirs(out_dir, exist_ok=True)

    txt_paths: List[str] = []
    md_lines = [
        f"# Health Matters Most · 6 区块生图提示词包 ({label} / 风格 {style_key}: {st['name']})",
        "",
        "> **铁律**：所有统计数字必须原样渲染，不得由生图模型改写。",
        "> **没有生图模型？** 可直接改用零依赖 HTML 截图框架（数字 100% 精准零乱码）：",
        f"> `python card_html.py --input {metrics_json_hint or f'out/health-{label}.json'} --theme warm --html-out out/card-{label}.html --png-out out/card-{label}.png`",
        "",
    ]

    for mk in model_keys:
        cfg = MODELS[mk]
        prompt = _BUILDERS[cfg["family"]](ex, st, cfg)
        txt_path = os.path.join(out_dir, f"{label}-{style_key}-{mk}.txt")
        Path(txt_path).write_text(prompt + "\n", encoding="utf-8")
        txt_paths.append(txt_path)

        md_lines.extend([
            f"## {cfg['label']} (`{mk}` · 综合评分 {score_of(mk)})",
            "",
            "```text",
            prompt,
            "```",
            "",
        ])

    md_path = os.path.join(out_dir, f"{label}-{style_key}.md")
    Path(md_path).write_text("\n".join(md_lines), encoding="utf-8")
    return md_path, txt_paths


def print_rank() -> None:
    print("生图模型综合能力排行 (中文文字*3 + 版面控制*2 + 可用性*1):")
    for idx, (mk, sc, (cn, lay, av)) in enumerate(rank_models(), start=1):
        print(f"  {idx:>2}. {MODELS[mk]['label']:<22} ({mk:<11}) 总分={sc:>2}  [中文={cn}, 版面={lay}, 可用={av}]")


def prompt_render_mode_confirmation() -> str:
    """Interactive confirmation when human runs promptkit.py directly in a TTY."""
    print("\n=== 生成分享图前请确认出图方式 ===")
    print("  [A] AI 直接生图（输出 6 区块生图提示词包，交给生图模型绘制）")
    print("  [B] HTML 模板渲染并截图（无需生图模型，100% 精准排版零乱码）")
    choice = input("请选择 [A/B]（默认 B）: ").strip().lower()
    return "image" if choice in {"a", "image"} else "html"


def main() -> int:
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    default_agent = hm.DEFAULTS["agent"] if hm and hasattr(hm, "DEFAULTS") else "main"
    default_out = os.path.join(hm.DEFAULTS["out_dir"], "prompts") if hm and hasattr(hm, "DEFAULTS") else "out/prompts"

    p = argparse.ArgumentParser(description="Generate 6-block image prompts or route to HTML share card.")
    p.add_argument("--period", default="day", choices=["day", "week", "month", "year"])
    p.add_argument("--date", default=None)
    p.add_argument("--agent", default=default_agent)
    p.add_argument("--sessions", default=None)
    p.add_argument("--style", default="A", help="A/B/C/D/E or all")
    p.add_argument("--model", default="auto", help="auto / all / comma-separated model keys")
    p.add_argument("--platform", default="auto", help="auto / all / openclaw / comma-separated")
    p.add_argument("--home", default=None)
    p.add_argument("--path", default=None)
    p.add_argument("--rank", action="store_true", help="Only print model ranking.")
    p.add_argument("--out-dir", default=None)
    p.add_argument(
        "--render-mode",
        choices=["ask", "image", "html"],
        default="ask",
        help="ask: 出图前先与人确认方式（默认）；image: 直接出生图提示词；"
             "html: 打印 card_html.py 指引。",
    )
    p.add_argument("--theme", default="warm",
                   choices=["warm", "midnight", "starlight", "morandi", "cyber",
                            "forest", "matcha", "sunset", "peach", "lavender"])
    a = p.parse_args()
    agent_selected = any(arg == "--agent" or arg.startswith("--agent=") for arg in sys.argv[1:])
    if a.platform == "auto" and (agent_selected or a.home) and not a.path:
        a.platform = "openclaw"

    if a.rank:
        print_rank()
        return 0

    # --render-mode 显式传 image/html 视为「已与人确认」；默认 ask 时：
    # TTY 里交互问，非交互（脚本/管道）打印确认提示并退出，绝不擅自选。
    mode = a.render_mode
    if mode == "ask":
        if sys.stdin.isatty():
            mode = prompt_render_mode_confirmation()
        else:
            print(
                "[CONFIRM_REQUIRED] 生成分享图前请先与用户确认出图方式：\n"
                "  1) 方式 A — AI 直接生图（传入 --render-mode image）\n"
                "  2) 方式 B — HTML 模板渲染并截图（传入 --render-mode html）"
            )
            return 0

    if mode == "html":
        print("请先生成一份报告 JSON，再渲染卡片：")
        print(f"python card_html.py --input REPORT.json --theme {a.theme} "
              f"--html-out out/card-{a.period}.html --png-out out/card-{a.period}.png")
        return 0

    if not (a.home or a.path or a.platform != "auto" or a.agent != default_agent):
        import probe
        print(probe.describe_inventory(probe.inventory(a.home), default_period=a.period))
        return 0

    if hm is None:
        print("错误：未找到同目录下的 health_matters.py，请在仓库根目录运行。", file=sys.stderr)
        return 2

    style_keys = list(STYLES.keys()) if a.style == "all" else [a.style.upper()]
    for sk in style_keys:
        if sk not in STYLES:
            print(f"错误：未知风格 {sk}，可选 {list(STYLES.keys())} 或 all。", file=sys.stderr)
            return 2

    if a.model == "auto":
        model_keys = auto_models(3)
    elif a.model == "all":
        model_keys = [mk for mk, _, _ in rank_models()]
    else:
        model_keys = [x.strip() for x in a.model.split(",") if x.strip() in MODELS]
        if not model_keys:
            print(f"错误：无效模型列表 {a.model}。", file=sys.stderr)
            return 2

    out_dir = a.out_dir or default_out

    # 与 report.py / health_matters.py 同一数据通路：
    # collect_events → compute_window → build_model。
    import datetime as _dt
    anchor = _dt.datetime.strptime(a.date, "%Y-%m-%d").date() if a.date else _dt.datetime.now(hm.CN).date()
    start, end, label, line = hm.resolve_range(a.period, anchor)
    sess = a.sessions or (hm.default_sessions(a.agent) if hasattr(hm, "default_sessions") else None)
    events, plats = hm.collect_events(
        a.agent, a.platform, sess, a.home, start, end,
        paths=a.path.split(os.pathsep) if a.path else None,
    )
    events.sort(key=lambda e: e[0])
    s = hm.compute_window(events) if events else None
    m = hm.build_model(a.period, s, start, end, line, plats)
    m["label"] = m.get("label") or label

    for sk in style_keys:
        md_path, _ = build(m, sk, model_keys, out_dir, label)
        if md_path is None:
            print(f"[{sk}] 无数据，跳过")
            print("排查提示：请运行 python report.py --doctor --json，或检查 --home / --path / --period。", file=sys.stderr)
        else:
            print(f"[{sk}] 已生成 6 区块生图提示词包: {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())