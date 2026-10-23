#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · 生图提示词包生成器（promptkit）

把「真实指标 + SPEC 风格」→ 各主流生图模型的「可粘贴提示词」。

⚠️ 出图前置：先与使用者确认用哪个生图模型；本工具已按常见模型分别适配。

用法：
  python3 promptkit.py --period week --style A --model all
  python3 promptkit.py --period day --style C --model midjourney,ideogram
输出：out/prompts/<label>-<style>.md  +  每个模型一个 .txt
"""
import argparse, os, sys, datetime as dt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import health_matters as hm  # noqa

# ---- SPEC 的五套风格 ----
STYLES = {
    "A": {"name": "极简数字卡",
          "en": "minimalist number card, off-white background, a thin teal accent bar on top, "
                "large clean sans-serif title, one oversized hero number, rounded white cards, modern flat design",
          "cn": "极简数字卡，米白背景，顶部一条青绿色细色条，大号无衬线标题，一个超大主数字，圆角白卡，现代扁平风"},
    "B": {"name": "体检报告（梗）",
          "en": "vintage medical checkup report, aged paper texture, table rows, a red doctor stamp, retro typography",
          "cn": "复古体检报告，做旧纸张质感，表格行，红色医生盖章，复古排版"},
    "C": {"name": "深夜电台",
          "en": "dark background with neon blue-purple glow, moody late-night vibe, soft light, quiet melancholic",
          "cn": "深色背景 + 霓虹蓝紫光晕，深夜氛围，柔光，安静略带 emo"},
    "D": {"name": "手账贴纸",
          "en": "warm beige paper, handwritten style, washi tape, sticky notes, cute stickers scattered around",
          "cn": "米黄纸纹背景，手写体，胶带/便签/贴纸元素随机散布，温暖可爱"},
    "E": {"name": "数据海报",
          "en": "bold constructivist data poster, big flat color blocks, heavy black numerals as the visual subject",
          "cn": "大色块构成主义数据海报，粗黑体数字当视觉主体，潮流适合转发"},
}

# ---- 主流生图模型适配表：(key, 显示名, 类别, 尺寸/备注) ----
# 类别：mj=Midjourney参数式；sd=正/负提示词；nl-en=英文自然语言；text=擅长文字渲染；nl-cn=中文自然语言
MODELS = [
    ("midjourney", "Midjourney", "mj",    "--ar 3:4 --v 6.1 --style raw"),
    ("sdxl",       "Stable Diffusion XL", "sd", "1080x1440"),
    ("flux",       "FLUX.1", "sd",        "1080x1440"),
    ("dalle3",     "DALL·E 3", "nl-en",   "1024x1536"),
    ("gpt-image",  "GPT Image（ChatGPT）", "nl-en", "1024x1536"),
    ("gemini",     "Gemini / Nano Banana", "nl-en", "1080x1440"),
    ("ideogram",   "Ideogram", "text",    "1080x1440"),
    ("recraft",    "Recraft", "text",     "1080x1440"),
    ("seedream",   "即梦 Seedream", "nl-cn", "1080x1440"),
    ("kling",      "可灵 Kling", "nl-cn",  "1080x1440"),
    ("wanx",       "通义万相", "nl-cn",     "1080x1440"),
    ("hunyuan",    "腾讯混元生图", "nl-cn", "1080x1440"),
    ("wenxin",     "文心一格", "nl-cn",     "1080x1440"),
    ("qwen-image", "通义千问生图", "nl-cn",   "1080x1440"),
]
MODEL_BY_KEY = {k: (k, n, c, s) for k, n, c, s in MODELS}

# ---- 模型能力评分：让 AI 自己选，不用回头问人 ----
# 这张卡片的硬需求是「中文 + 精确数字」，所以文字渲染能力权重最高。
# 分数不是厂商排名，是「能不能把数字画对」的工程判断。
MODEL_SCORE = {
    # key:            (中文文字准确度, 版面控制, 通用可用性)
    "ideogram":      (5, 5, 5),   # 文字渲染最强，中文也稳
    "gpt-image":     (5, 4, 4),   # 对话式理解好，数字基本能守住
    "gemini":        (4, 4, 5),   # Nano Banana 文字进步很大
    "recraft":       (4, 4, 4),   # 设计感强，文字可控
    "seedream":      (4, 4, 4),   # 中文原生，国内可用
    "qwen-image":    (4, 3, 4),
    "hunyuan":       (3, 3, 4),
    "wanx":          (3, 3, 4),
    "wenxin":        (3, 3, 3),
    "kling":         (3, 3, 3),
    "dalle3":        (3, 3, 3),
    "flux":          (2, 4, 4),   # 画面好，中文弱
    "sdxl":          (2, 4, 4),   # 同上，需 negative prompt
    "midjourney":    (1, 5, 4),   # 画面最强，但中文/数字几乎不靠谱
}


def rank_models():
    """按「能不能把中文数字画对」排序，返回 [(score, key, name)]。"""
    out = []
    for k, n, c, _s in MODELS:
        cn, layout, avail = MODEL_SCORE.get(k, (2, 3, 3))
        # 中文准确度权重最高：这张卡画错数字就废了
        out.append((cn * 3 + layout * 2 + avail * 1, k, n))
    out.sort(reverse=True)
    return out


def auto_models(limit=3):
    """给 AI 用的默认选择：不指定就用评分最高的前三。"""
    return [k for _sc, k, _n in rank_models()[:limit]]


def _exact(m):
    """把卡片模型里的「精确文字/数字」抽出来，供各模板原样嵌入。"""
    items_cn = "；".join(f"{l} {v} {u}" for l, v, u in m["items"])
    items_cn = items_cn.replace("；", "；\n    ")
    return {
        "title": m["title"],
        "sub": m["subtitle"],
        "hero_k": m["hero_label"],
        "hero_v": m["hero_value"],
        "hero_u": m["hero_unit"],
        "hero_sub": m["hero_sub"],
        "grade": f'{m["grade_label"]}：{m["grade"]}',
        "items": items_cn,
        "note": m["note"],
    }


def _b_mj(m, st, name, size):
    e = _exact(m)
    return (f"# {name}\n参数：{size}\n\n"
            f"{st['en']}, vertical 3:4 social media card, "
            f"big Chinese headline text \"健康最重要\", subtitle \"{e['sub']}\", "
            f"hero label \"{e['hero_k']}\" with an oversized number {e['hero_v']} {e['hero_u']}, "
            f"small stat boxes 【{e['items']}】, grade \"{e['grade']}\", caption \"{e['note']}\". "
            f"{size.split('  ')[0] if False else ''}"
            f"--ar 3:4 --v 6.1 --style raw\n\n"
            "# ⚠️ MJ 对中文与精确数字渲染较弱：建议只让它出「版面/氛围」，"
            "再用图像编辑把精确数字叠上去；或数字密集时改用 Ideogram / Recraft。")


def _b_sd(m, st, name, size):
    e = _exact(m)
    pos = (f"{st['en']}, vertical 3:4 social card, clean modern graphic design, "
           f"big Chinese title text \"健康最重要\", oversized hero number {e['hero_v']} {e['hero_u']}, "
           f"stat boxes 【{e['items']}】, caption text, off-white paper, teal accent, rounded cards, "
           f"crisp legible Chinese typography, poster, high detail")
    neg = ("低质量, blurry, distorted text, garbled characters, wrong numbers, extra text, "
           "watermark, signature, jpeg artifacts, cluttered, deformed, bad anatomy")
    return (f"# {name}\n尺寸：{size}\n\n"
            f"PROMPT:\n{pos}\n\nNEGATIVE PROMPT:\n{neg}\n\n"
            "# 建议：CFG 5–7 / Steps 30+；数字若渲染不准，后期用图层叠加。")


def _b_nl_en(m, st, name, size):
    e = _exact(m)
    return (f"# {name}（{size}，自然语言/对话式提示）\n\n"
            f"Generate a vertical 3:4 social-media data card. Style: {st['en']}.\n"
            f"Render the following text EXACTLY as written (Chinese must be correct):\n"
            f"- Big title: 健康最重要\n"
            f"- Subtitle: {e['sub']}\n"
            f"- Hero: label \"{e['hero_k']}\" with an oversized number {e['hero_v']} {e['hero_u']}\n"
            f"- Stat boxes:\n    {e['items']}\n"
            f"- Grade badge: {e['grade']}\n"
            f"- Caption: \"{e['note']}\"\n\n"
            f"Clean modern flat layout, generous whitespace. "
            f"Every digit must match the values above exactly — do not change any number.")


def _b_text(m, st, name, size):
    e = _exact(m)
    return (f"# {name}（擅长文字渲染，{size}）\n\n"
            f"Vertical 3:4 social card. {st['en']}.\n"
            f"Render these texts EXACTLY, no changes, crisp legible Chinese typography:\n"
            f"  Title:   健康最重要\n"
            f"  Subtitle:{e['sub']}\n"
            f"  Hero:    {e['hero_k']} = {e['hero_v']} {e['hero_u']}\n"
            f"  Stats:   【{e['items']}】\n"
            f"  Grade:   {e['grade']}\n"
            f"  Caption: {e['note']}\n\n"
            f"All digits pixel-accurate and identical to the values above. Clean layout, strong hierarchy.")


def _b_nl_cn(m, st, name, size):
    e = _exact(m)
    return (f"# {name}（竖版 3:4，自然语言提示）\n\n"
            f"生成一张竖版（3:4）数据分享卡片，风格：{st['cn']}。\n"
            f"文字内容必须原样呈现、不得改写任何数字：\n"
            f"  大标题：健康最重要\n"
            f"  副标题：{e['sub']}\n"
            f"  主数字：{e['hero_v']} {e['hero_u']}（标签：{e['hero_k']}）\n"
            f"  小指标：\n    {e['items']}\n"
            f"  评级：{e['grade']}\n"
            f"  底部文案：{e['note']}\n\n"
            f"排版干净现代，中文字体清晰规范，数字与上述完全一致。")


_BUILDERS = {"mj": _b_mj, "sd": _b_sd, "nl-en": _b_nl_en, "text": _b_text, "nl-cn": _b_nl_cn}


def prompts_for(m, style_key, model_key):
    st = STYLES[style_key]
    k, name, cat, size = MODEL_BY_KEY[model_key]
    return _BUILDERS[cat](m, st, name, size)


def build(period, date, agent, sessions, style_key, model_keys, out_dir,
          platform="auto", home=None, paths=None):
    """与 report.py 同一套数据通路：collect_events → adapters.collect。

    此前 promptkit 自己走 load_records(sess)（只读 OpenClaw 单一 sessions 目录），
    结果在「数据在 SQLite 后端 / 非默认 home / 其他框架」的机器上永远拿到空，
    但同周期的 report.py 却能出报告——口径不一致是 bug。这里统一改走
    collect_events，与其他入口保持一致。
    """
    anchor = (dt.datetime.strptime(date, "%Y-%m-%d").date() if date
              else dt.datetime.now(hm.CN).date())
    start, end, label, line = hm.resolve_range(period, anchor)
    sess = sessions or hm.default_sessions(agent)
    events, platforms = hm.collect_events(agent, platform, sess, home, start, end,
                                          paths=paths)
    s = hm.compute_window(events, hm.DEFAULTS["gap_min"], hm.DEFAULTS["think_gap_min"])
    m = hm.build_model(period, s, start, end, line, platforms)
    if m.get("empty"):
        return None, None

    os.makedirs(out_dir, exist_ok=True)
    sections = [f"# 生图提示词包 · {STYLES[style_key]['name']}（{label}）",
                "", f"> 引擎：health_matters.py --period {period}｜风格 {style_key}｜"
                    f"⚠️ 数字务必原样呈现", ""]
    written = []
    for mk in model_keys:
        txt = prompts_for(m, style_key, mk)
        fn = os.path.join(out_dir, f"{label}-{style_key}-{mk}.txt")
        with open(fn, "w", encoding="utf-8") as fh:
            fh.write(txt + "\n")
        written.append(fn)
        sections += [f"## {MODEL_BY_KEY[mk][1]}", "", "```", txt, "```", ""]

    md_path = os.path.join(out_dir, f"{label}-{style_key}.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(sections))
    return md_path, written


def main():
    ap = argparse.ArgumentParser(description="健康最重要 · 生图提示词包生成器")
    ap.add_argument("--period", choices=["day", "week", "month", "year"], default="day")
    ap.add_argument("--date", default=None, help="锚点日期 YYYY-MM-DD")
    ap.add_argument("--agent", default=hm.DEFAULTS["agent"])
    ap.add_argument("--sessions", default=None)
    ap.add_argument("--style", default="A", choices=list(STYLES.keys()) + ["all"])
    ap.add_argument("--model", default="auto",
                    help="auto（AI 自己选评分最高的三个）| all | 逗号分隔："
                         + ",".join(MODEL_BY_KEY))
    ap.add_argument("--platform", default="auto",
                    help="auto（自动发现）| all | openclaw | 逗号分隔")
    ap.add_argument("--home", default=None,
                    help="各框架记录目录的上级 home，默认 $OPENCLAW_HOME 或 ~")
    ap.add_argument("--path", default=None,
                    help="通用目录/文件：任何存 JSONL/JSON 对话的路径")
    ap.add_argument("--rank", action="store_true",
                    help="只打印模型排名，不出提示词")
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args()

    if a.rank:
        print(f"{'分数':>4}  {'模型':<22} 说明")
        print("-" * 60)
        for sc, k, n in rank_models():
            cn, layout, avail = MODEL_SCORE.get(k, (2, 3, 3))
            print(f"{sc:>4}  {k:<22} {n}（中文{cn}/版面{layout}/可用{avail}）")
        print("\n评分只看一件事：能不能把中文和精确数字画对。")
        print("大厂排名、画面美感、出图速度都不在评分内。")
        return

    out_dir = a.out_dir or os.path.join(hm.DEFAULTS["out_dir"], "prompts")
    styles = list(STYLES.keys()) if a.style == "all" else [a.style]
    if a.model in ("auto", ""):
        model_keys = auto_models()
        print("🤖 自动选择：" + "、".join(MODEL_BY_KEY[k][1] for k in model_keys)
              + "（可用 --rank 看完整排名）", file=sys.stderr)
    elif a.model == "all":
        model_keys = [k for k, _, _, _ in MODELS]
    else:
        model_keys = [x.strip() for x in a.model.split(",") if x.strip() in MODEL_BY_KEY]
        bad = [x.strip() for x in a.model.split(",") if x.strip() not in MODEL_BY_KEY]
        if bad:
            print("未知模型：", bad, "可用：", list(MODEL_BY_KEY), file=sys.stderr)

    for sk in styles:
        md, _ = build(a.period, a.date, a.agent, a.sessions, sk, model_keys, out_dir,
                      platform=a.platform, home=a.home, paths=a.path)
        if md:
            print(md)
        else:
            print(f"[{sk}] 无数据，跳过")
            sys.stderr.write(
                "ℹ 提示：与 report.py 同一套数据通路。\n"
                "  · 想先看看本机有什么数据 → python3 report.py --doctor\n"
                "  · 想换数据位置          → --home / --path\n"
                "  · 想换周期              → --period day|week|month|year\n")


if __name__ == "__main__":
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    main()
