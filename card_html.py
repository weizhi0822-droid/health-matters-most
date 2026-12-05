#!/usr/bin/env python3
"""
Health Matters Most — HTML Share Card Framework & Auto-Screenshotter (v2.2)

Zero-image-model alternative to promptkit.py + image generation models:
- Natively parses `health_matters.py --json` nested schema (`human.*`, `ai.*`, `platforms`, `grade`)
  as well as flat v2.2 summary JSONs.
- Renders a 1080x1440 (3:4) standalone HTML share card supporting 10 themes:
  warm | morandi | forest | matcha | sunset | peach | lavender | midnight | starlight | cyber
- Auto-captures a crisp 2x PNG via locally installed Playwright or headless Chrome/Chromium/Edge.
"""

from __future__ import annotations

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


# 与 templates/share_card.html 的 ALL_THEMES / ALL_STYLES 对齐：
# 10 个主题 + 8 个版式；"auto" 交给模板按数据气质挑（可复现）。
THEMES = ("auto", "warm", "midnight", "starlight", "morandi", "cyber",
          "forest", "matcha", "sunset", "peach", "lavender")
STYLES = ("auto",) + tuple("ABCDEFGH")

CN = dt.timezone(dt.timedelta(hours=8))

_PERIOD_DISPLAY = {
    "day": ("今日", "我的 AI 使用日报"),
    "week": ("本周", "我的 AI 使用周报"),
    "month": ("本月", "我的 AI 使用月报"),
    "custom": ("本期", "我的 AI 使用报告"),
}


def _date_only(value: Any) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _period_display(raw: Dict[str, Any], label: str) -> Dict[str, str]:
    """按统计窗口判断日报/周报/月报/报告。

    以实际 range 为准（rolling 30 天也是月报），同时兼容显式 period
    和常见标签格式；无法归入 1/7/28–31 天的自定义窗口一律叫「报告」。
    """
    kind = str(raw.get("period") or "").strip().lower()
    if kind not in _PERIOD_DISPLAY:
        kind = ""
    days = None
    rng = raw.get("range")
    if isinstance(rng, list) and len(rng) == 2:
        start, end = _date_only(rng[0]), _date_only(rng[1])
        if start and end:
            days = (end - start).days + 1
    if not kind:
        if days == 1:
            kind = "day"
        elif days == 7 or re.fullmatch(r"\d{4}-W\d{2}", label or ""):
            kind = "week"
        elif (days is not None and 28 <= days <= 31) or re.fullmatch(r"\d{4}-\d{2}", label or ""):
            kind = "month"
        else:
            kind = "custom"
    noun, title = _PERIOD_DISPLAY[kind]
    return {"kind": kind, "noun": noun, "title": title, "days": str(days or "")}


def _parse_card_datetime(value: Any) -> Optional[dt.datetime]:
    """解析报告里的 ISO 时间并统一折算到 GMT+8；无日期时间的输入返回 None。"""
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        txt = str(value or "").strip()
        if not re.search(r"[T ]\d{1,2}:\d{2}", txt):
            return None
        try:
            parsed = dt.datetime.fromisoformat(txt.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CN)
    return parsed.astimezone(CN)


def _human_hhmm(value: Any) -> Optional[str]:
    parsed = _parse_card_datetime(value)
    return parsed.strftime("%H:%M") if parsed else None


def _latest_night_hhmm(human: Dict[str, Any]) -> Optional[str]:
    """分享卡「最晚一次」专用：优先按熬夜钟字段，兼容旧 payload。"""
    return _human_hhmm(
        human.get("night_latest_time") or human.get("latest_night_time") or
        human.get("span_latest_night") or human.get("span_last") or
        human.get("latest_time"))


def _generated_at_text(value: Any) -> str:
    parsed = _parse_card_datetime(value)
    if parsed:
        return parsed.strftime("%Y-%m-%d %H:%M")
    if value:
        return str(value)
    return dt.datetime.now(CN).strftime("%Y-%m-%d %H:%M")

# 平台 id → 卡片徽章上给人看的名字（与 adapters.discover.PLATFORM_LABELS 同口径，
# 这里独立一份避免 import 链把 sqlite 适配器拉进纯渲染路径）
PLATFORM_BADGE_LABELS = {
    "openclaw": "OpenClaw", "claude-code": "Claude Code", "codex": "Codex CLI",
    "gemini-cli": "Gemini CLI", "cursor": "Cursor", "generic": "自定义目录",
    "antigravity": "Antigravity", "opencode": "OpenCode", "cline": "Cline",
    "roo-code": "Roo Code", "zcode": "ZCode", "devin": "Devin",
    "deepseek": "DeepSeek", "workbuddy": "WorkBuddy",
    "codebuddy": "CodeBuddy", "qoder": "Qoder",
}

_PLATFORM_ALIASES = {
    label.lower(): key for key, label in PLATFORM_BADGE_LABELS.items()
}
_PLATFORM_ALIASES.update({
    key.replace("-", " "): key for key in PLATFORM_BADGE_LABELS
})


def canonical_platform_key(value: Any) -> str:
    """把排行来源归一成已知平台 id；无法确认时返回 unknown。

    卡片排行只应显示平台维度。上游 v3 数据的 ``by_platform`` 键本来就是
    平台 id，但旧版/手工 JSON 可能把会话标题、agent 名、路径或主机名塞进
    name 字段。这里宁可归成「未知平台」，也不原样展示自由文本。
    """
    text = str(value or "").strip()
    if not text:
        return "unknown"
    low = text.lower().strip()
    compact = re.sub(r"[\s_]+", "-", low)
    if low in PLATFORM_BADGE_LABELS:
        return low
    if compact in PLATFORM_BADGE_LABELS:
        return compact
    if low in _PLATFORM_ALIASES:
        return _PLATFORM_ALIASES[low]
    # 允许从「OpenClaw · 会话标题」这类污染字符串里提取确定的平台名；
    # 必须按非字母数字边界匹配，避免把随意文本里的子串误认成平台。
    for key in sorted(PLATFORM_BADGE_LABELS, key=len, reverse=True):
        variants = {key, key.replace("-", " "), PLATFORM_BADGE_LABELS[key].lower()}
        for variant in variants:
            if re.search(r"(?<![a-z0-9])" + re.escape(variant) + r"(?![a-z0-9])", low):
                return key
    return "unknown"


def platform_display_name(value: Any) -> str:
    """排行徽章安全显示名；未知来源不回显原始字符串。"""
    key = canonical_platform_key(value)
    return PLATFORM_BADGE_LABELS.get(key, "未知平台")


def _safe_platform_names(values: Any) -> List[str]:
    """把平台列表转成去重后的安全显示名，顺序保持稳定。"""
    out: List[str] = []
    if not isinstance(values, list):
        return out
    for item in values:
        name = platform_display_name(item)
        if name not in out:
            out.append(name)
    return out


def normalize_report_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize either health_matters.py --json (nested `human.*`) or flat report JSON.

    字段契约：只展示有真实来源的指标。平台排行优先用 ``human.by_platform``
    （{平台:{messages,tokens}}，v2.4 起由 health_matters 输出）；小时分布优先
    ``human.by_hour`` / ``hourly_distribution``；深夜/思考/AI 侧时长没有真实
    字段时保留 None，由前端标注「未统计」，绝不编造。
    """
    if "summary" in raw and "health" in raw and "agents" in raw:
        return raw

    analysis = raw.get("analysis")
    if isinstance(analysis, dict) and isinstance(analysis.get("base"), dict):
        base = analysis["base"]
        # report.py --json 输出：analysis.base + analysis.user/asst
        merged = dict(base)
        if isinstance(analysis.get("asst"), dict):
            merged.setdefault("ai_msgs", analysis["asst"].get("count"))
            merged.setdefault("ai_chars", analysis["asst"].get("chars"))
        # v2.4.2：report.py --json 默认就带 terms/keywords/missing_sources，
        # 提升为顶层键，卡片不需再手工补 --keywords/--missing-sources。
        raw = {**raw, "human": merged}
        for _k in ("terms", "keywords", "missing_sources", "range", "scope"):
            if _k not in raw and analysis.get(_k) is not None:
                raw[_k] = analysis[_k]
        _sc = analysis.get("scope")
        if "missing_sources" not in raw and isinstance(_sc, dict) \
                and isinstance(_sc.get("missing_platforms"), list):
            raw["missing_sources"] = _sc["missing_platforms"]
    elif isinstance(raw.get("base"), dict):
        # v2.4.2：report.py --json 平推形式（stdout）——顶层直接是
        # {base,user,asst,dedup,terms,keywords,platforms,scope,missing_sources,breakdown}，
        # 同样把 base 提升为 human，供下游同一个 normalize 路径消费。
        base = raw["base"]
        merged = dict(base)
        if isinstance(raw.get("asst"), dict):
            merged.setdefault("ai_msgs", raw["asst"].get("count"))
            merged.setdefault("ai_chars", raw["asst"].get("chars"))
        if isinstance(raw.get("user"), dict):
            # report.py 的 user 是 {count,chars,avg}，与 base 重名字段时 base 优先
            merged.setdefault("messages", raw["user"].get("count"))
            merged.setdefault("chars", raw["user"].get("chars", merged.get("chars")))
        raw = {**raw, "human": merged}
    human = raw.get("human") if isinstance(raw.get("human"), dict) else {}
    period_label = raw.get("label") or raw.get("date") or raw.get("period_label") or raw.get("period") or "本期"
    period_display = _period_display(raw, str(period_label))
    generated_at = _generated_at_text(raw.get("generated_at"))

    human_msgs = int(human.get("messages") or human.get("count") or raw.get("user_messages") or raw.get("human_messages") or 0)
    human_chars = int(human.get("chars") or raw.get("user_chars") or raw.get("human_chars") or 0)
    human_tokens = int(
        human.get("tokens_est")
        or human.get("tokens")
        or raw.get("human_tokens")
        or raw.get("user_tokens_est")
        or (round(human_chars * 1.2) if human_chars else human_msgs * 45)
    )

    if "active_min" in human:
        active_hours = round(float(human["active_min"]) / 60.0, 1)
    elif "active_minutes" in human:
        active_hours = round(float(human["active_minutes"]) / 60.0, 1)
    elif "think_minutes" in human:
        active_hours = round(float(human["think_minutes"]) / 60.0, 1)
    else:
        active_hours = round(float(raw.get("active_hours") or raw.get("total_hours") or 0.0), 1)

    longest_streak = int(
        human.get("longest_streak_minutes")
        or human.get("longest_min")
        or raw.get("longest_streak_min")
        or raw.get("longest_streak_minutes")
        or 0
    )
    waste_pct = raw.get("waste_pct")

    # 深夜指标：优先真实计数字段，其次显式百分比，最后由 by_hour 推算。
    late_night_msgs_raw = human.get("late_night_msgs", raw.get("late_night_messages"))
    by_hour_raw = human.get("by_hour") or raw.get("hourly_distribution") or raw.get("by_hour")
    if isinstance(by_hour_raw, dict):
        by_hour_raw = [int(by_hour_raw.get(str(h), by_hour_raw.get(h, 0))) for h in range(24)]
    if late_night_msgs_raw is None and isinstance(by_hour_raw, list) and len(by_hour_raw) == 24 and any(by_hour_raw):
        late_night_msgs_raw = sum(by_hour_raw[h] for h in list(range(0, 5)) + [23])
    late_night_flag = bool(human.get("late_night"))
    if late_night_msgs_raw is not None and human_msgs:
        late_night_msgs = int(late_night_msgs_raw)
        late_night_pct = round(late_night_msgs / human_msgs * 100.0, 1)
    elif raw.get("late_night_pct") is not None or raw.get("late_night_ratio") is not None:
        late_night_pct = float(raw.get("late_night_pct") or raw.get("late_night_ratio") or 0.0)
        late_night_msgs = int(raw.get("late_night_messages") or max(0, round(human_msgs * late_night_pct / 100.0)))
    elif late_night_flag:
        late_night_pct = 20.0
        late_night_msgs = max(1, round(human_msgs * 0.2))
    else:
        late_night_pct = 0.0
        late_night_msgs = 0

    # 最高频时段：只取真实 by_hour 峰值；没有分布就保持 None（前端显示未统计），
    # 不能把“最晚一次”偷换成“最高频时段”。
    peak_hour = raw.get("peak_hour")
    if peak_hour is None and isinstance(by_hour_raw, list) and len(by_hour_raw) == 24 and any(by_hour_raw):
        h = max(range(24), key=lambda i: by_hour_raw[i])
        peak_hour = f"{h:02d}:00–{(h + 1) % 24:02d}:00"

    # 人/机时长：思考分钟真实字段 human.think_min；AI 侧没有可靠分钟口径，
    # 用 ai_chars / 500 字每分钟估算阅读负担并明确标注 est。
    think_min_raw = human.get("think_min", human.get("think_minutes"))
    ai_chars = int(human.get("ai_chars") or (analysis or {}).get("asst", {}).get("chars") or 0) if (human or analysis) else 0
    ai_process_min = round(ai_chars / 500.0, 1) if ai_chars else None

    # Platforms: supports dict {name:{tokens,messages}} (v2.4 真实字段) OR legacy list/dict
    agents: List[Dict[str, Any]] = []
    raw_platforms = human.get("by_platform") or raw.get("by_platform") or raw.get("platforms") or raw.get("agents") or []
    if isinstance(raw_platforms, dict):
        # 先按 canonical 平台 id 合并，再计算占比。这样即便旧输入把
        # 「OpenClaw · 会话标题」和 openclaw 写成两行，也不会泄露自由文本
        # 或把同一平台拆成两条排行。
        merged_platforms: Dict[str, Dict[str, int]] = {}
        for pname, pval in raw_platforms.items():
            if isinstance(pval, dict):
                tok = int(pval.get("tokens") or pval.get("human_tokens") or pval.get("tokens_est") or pval.get("chars") or pval.get("messages") or 0)
                msgs = int(pval.get("messages") or pval.get("user_messages") or 0)
            else:
                tok = int(pval or 0)
                msgs = tok
            if tok <= 0:
                continue
            key = canonical_platform_key(pname)
            slot = merged_platforms.setdefault(key, {"tokens": 0, "messages": 0})
            slot["tokens"] += tok
            slot["messages"] += msgs
        total_p = sum(v["tokens"] for v in merged_platforms.values()) or 1
        for key, vals in merged_platforms.items():
            agents.append({
                "name": PLATFORM_BADGE_LABELS.get(key, "未知平台"),
                "human_tokens": vals["tokens"],
                "messages": vals["messages"],
                "share_pct": round((vals["tokens"] / total_p) * 100.0, 1),
            })
        agents.sort(key=lambda x: x["human_tokens"], reverse=True)
    elif isinstance(raw_platforms, list):
        if raw_platforms and all(isinstance(x, str) for x in raw_platforms):
            # 只有平台名列表、没有分项统计 → 不均分假数字，留空让前端显示「未统计」
            agents = []
        else:
            agents = []
            for item in raw_platforms:
                if not isinstance(item, dict):
                    continue
                clean = dict(item)
                clean["name"] = platform_display_name(
                    item.get("platform") or item.get("id") or item.get("name"))
                agents.append(clean)

    hourly = by_hour_raw if isinstance(by_hour_raw, list) and len(by_hour_raw) == 24 else None

    # Health rating aligned with SPEC.md priority rules
    score = 100
    if late_night_flag or late_night_pct >= 20:
        score -= 30
    elif late_night_pct >= 10:
        score -= 15
    if longest_streak >= 120:
        score -= 25
    elif longest_streak >= 60:
        score -= 15
    if isinstance(waste_pct, (int, float)) and waste_pct >= 25:
        score -= 15
    score = max(20, min(100, score))

    grade_override = raw.get("grade")
    if score >= 85:
        level, tone = str(grade_override or "作息健康"), "healthy"
        advice = f"{period_display['noun']}节奏很稳，AI 谢谢你，记得每小时起身活动 5 分钟。"
    elif score >= 65:
        level, tone = str(grade_override or "轻度透支"), "caution"
        advice = (
            f"一口气坐了 {longest_streak} 分钟，起来走两步吧。AI 算力可以无限续杯，但颈椎不行。"
            if longest_streak >= 60
            else "AI 算力可以无限续杯，但注意力不行。今晚 23:00 前把收尾留给明天的自己。"
        )
    else:
        level, tone = str(grade_override or "急需补觉"), "alert"
        span_last_txt = _latest_night_hhmm(human)
        if span_last_txt and period_display["kind"] == "day":
            advice = f"都 {span_last_txt} 了还在喂 Prompt，早点睡，身体是自己的！"
        elif span_last_txt:
            advice = f"最晚一次 {span_last_txt} 还在喂 Prompt，早点睡，身体是自己的！"
        else:
            advice = "深夜高强度对话已触发红灯！模型不睡觉不代表你不用睡，立刻合上电脑休息。"

    catchphrase = raw.get("top_catchphrase") or (raw.get("catchphrases", [None])[0] if isinstance(raw.get("catchphrases"), list) else None)

    # 网页版 AI 是独立的浏览器访问口径：只把估算停留小时交给模板单独披露，
    # 不并入 Token、指令数、活跃时长或平台排行。
    web_ai_raw = raw.get("web_ai")
    if not web_ai_raw and isinstance(analysis, dict):
        web_ai_raw = analysis.get("web_ai")
    web_ai_hours = None
    if isinstance(web_ai_raw, dict) and web_ai_raw.get("enabled"):
        try:
            web_visits = float(web_ai_raw.get("total_visits") or 0)
            web_minutes = float(web_ai_raw.get("total_est_minutes") or 0)
        except (TypeError, ValueError):
            web_visits = web_minutes = 0.0
        if web_visits > 0 and web_minutes > 0:
            web_ai_hours = max(0.1, round(web_minutes / 60.0, 1))

    think_min = think_min_raw
    books_equiv = round(human_tokens / 80000.0, 1)
    fun_parts = []
    if think_min is not None:
        fun_parts.append(f"你为 AI 思考/操作约 {round(float(think_min), 1)} 分钟（估）")
    fun_parts.append(
        f"输入量约等于 {books_equiv} 本 8 万字中篇小说的篇幅"
        if books_equiv >= 1.0
        else f"输入量约等于 {max(1, round(human_tokens / 500.0))} 页 A4 笔记"
    )
    if isinstance(waste_pct, (int, float)):
        fun_parts.append(f"浪费比例 {waste_pct:.1f}%")

    terms_meta_raw = raw.get("keywords") if isinstance(raw.get("keywords"), dict) else {}
    terms_source_names = _safe_platform_names(terms_meta_raw.get("source_platforms"))
    terms_textless_names = _safe_platform_names(terms_meta_raw.get("textless_platforms"))
    normalized_terms = _normalize_terms(human if isinstance(human.get("terms"), list) else raw)
    catchphrase_text = str(catchphrase).strip() if catchphrase else ""
    if not catchphrase_text and normalized_terms:
        catchphrase_text = str(normalized_terms[0]["word"])

    return {
        "generated_at": generated_at,
        "period_label": period_label,
        "summary": {
            "human_tokens": human_tokens,
            "human_messages": human_msgs,
            "human_chars": human_chars,
            "active_hours": active_hours,
            "late_night_messages": late_night_msgs,
            "late_night_ratio": round(late_night_pct, 1),
            "peak_hour": peak_hour,
            "longest_streak_minutes": longest_streak,
            "active_agents_count": len(agents) if agents else len(raw.get("platforms") or []),
            "human_think_min": round(float(think_min_raw), 1) if think_min_raw is not None else None,
            "ai_process_min": ai_process_min,
        },
        "health": {
            "score": score,
            "level": level,
            "badge_tone": tone,
            "catchphrase": catchphrase_text or None,
            "advice": advice,
            "fun_fact": " · ".join(fun_parts),
        },
        "hourly_distribution": hourly,
        "agents": agents,
        # 本周常用语：开放 n-gram 从同一 scope 的真人 user 输入里统计。
        # 上游已给过聚合好的 human.terms 就直接用；否则退回 raw.terms/keywords/
        # weekly_terms 三种形态做归一。前端只渲染 word/count，不放任何原文。
        "terms": normalized_terms,
        # 元数据：实际贡献数据的平台（footer 覆盖标注用）+ 统计窗口 + 缺失来源披露。
        # platforms 字段优先取上游真实分项，没有才退回显式给的 platforms 列表。
        "meta": {
            "platforms": ([a["name"] for a in agents] if agents
                         else (_safe_platform_names(raw.get("platforms")) or None)),
            "period": raw.get("period") or raw.get("label") or None,
            "period_kind": period_display["kind"],
            "period_noun": period_display["noun"],
            "report_title": period_display["title"],
            "range": raw.get("range") if isinstance(raw.get("range"), list) else None,
            "missing_sources": raw.get("missing_sources") if isinstance(raw.get("missing_sources"), list) else [],
            "web_ai_hours": web_ai_hours,
            "terms_method": terms_meta_raw.get("method"),
            "terms_source_platforms": terms_source_names,
            "terms_textless_platforms": terms_textless_names,
            "scope": raw.get("scope") or raw.get("label") or raw.get("period") or None,
        },
    }


def _normalize_terms(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把常用语输出统一成 [{word,count}]，按次数排序、去重。

    仅接受聚合词频结构（word+count/top/terms），拒绝把原文/样本灌进卡片。
    """
    src = raw.get("terms") or raw.get("keywords") or raw.get("weekly_terms")
    merged: Dict[str, int] = {}
    if isinstance(src, list):
        for it in src:
            if isinstance(it, dict) and it.get("word"):
                w = str(it["word"])
                merged[w] = merged.get(w, 0) + int(it.get("count") or it.get("n") or 0)
            elif isinstance(it, (list, tuple)) and len(it) >= 2 and it[0]:
                w = str(it[0])
                merged[w] = merged.get(w, 0) + int(it[1] or 0)
    elif isinstance(src, dict):
        for key in ("top", "terms"):
            for it in (src.get(key) or []):
                if isinstance(it, (list, tuple)) and len(it) >= 2 and it[0]:
                    w = str(it[0])
                    merged[w] = merged.get(w, 0) + int(it[1] or 0)
                elif isinstance(it, dict) and it.get("word"):
                    w = str(it["word"])
                    merged[w] = merged.get(w, 0) + int(it.get("count") or 0)
    return [{"word": w, "count": c} for w, c in sorted(merged.items(), key=lambda kv: (-kv[1], kv[0])) if c > 0][:6]


def default_template_path() -> Path:
    """定位 share_card.html 模板：先查脚本同目录（源码运行），再查 pip 安装的
    <sys.prefix>/share/health-matters-most/templates/（venv/系统安装后从仓库外运行）。"""
    here = Path(__file__).resolve().parent / "templates" / "share_card.html"
    if here.is_file():
        return here
    for base in {sys.prefix, sys.exec_prefix, sys.base_prefix}:
        cand = Path(base) / "share" / "health-matters-most" / "templates" / "share_card.html"
        if cand.is_file():
            return cand
    # 兼容：模块旁 site-packages 里若有人工拷贝的 templates 目录也认
    alt = Path(__file__).resolve().parent / "share" / "health-matters-most" / "templates" / "share_card.html"
    return here if not alt.is_file() else alt


def find_browser_binary() -> Optional[str]:
    candidates = [
        "chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "msedge",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for cand in candidates:
        if os.path.isabs(cand):
            if os.path.isfile(cand):
                return cand
        else:
            found = shutil.which(cand)
            if found:
                return found
    return None


def inject_template(template_html: str, payload: Dict[str, Any], theme: str,
                    anonymize: bool, capture_mode: bool, style: str = "auto",
                    fortune=None, seed=None, ink_art: str = "") -> str:
    report_json = json.dumps(payload, ensure_ascii=True, indent=2).replace("<", "\\u003c")
    options_json = json.dumps(
        {"theme": theme, "style": style, "anonymize": anonymize,
         "capture_mode": capture_mode, "real_data": True,
         "fortune": fortune, "seed": seed, "ink_art": ink_art or None},
        ensure_ascii=False,
    )
    html, report_count = re.subn(
        r"(?:let|const|var)\s+REPORT_DATA = /\*__REPORT_DATA__\*/[\s\S]*?;\s*\n\s*const OPTIONS",
        lambda _: f"const REPORT_DATA = /*__REPORT_DATA__*/ {report_json};\n\n    const OPTIONS",
        template_html,
        count=1,
    )
    html, options_count = re.subn(
        r"const OPTIONS = /\*__RENDER_OPTIONS__\*/[\s\S]*?;",
        f"const OPTIONS = /*__RENDER_OPTIONS__*/ {options_json};",
        html,
        count=1,
    )
    if report_count != 1 or options_count != 1:
        raise ValueError("Could not inject report data into the template")
    return html


def screenshot_html(html_path: Path, png_path: Path) -> bool:
    file_url = html_path.resolve().as_uri()
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1440}, device_scale_factor=2)
            page.goto(file_url, wait_until="networkidle")
            page.screenshot(path=str(png_path), full_page=False)
            browser.close()
        return png_path.is_file() and png_path.stat().st_size > 0
    except Exception:
        pass

    browser_bin = find_browser_binary()
    if browser_bin:
        cmd = [
            browser_bin, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--hide-scrollbars", "--force-device-scale-factor=2", "--window-size=1080,1440",
            f"--screenshot={png_path.resolve()}", file_url,
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            if png_path.is_file() and png_path.stat().st_size > 0:
                return True
        except Exception:
            cmd[1] = "--headless"
            try:
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                if png_path.is_file() and png_path.stat().st_size > 0:
                    return True
            except Exception:
                pass
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Render 1080x1440 HTML share card and auto-capture PNG.")
    parser.add_argument("--input", required=True, help="Path to health_matters.py --json or selfreport JSON.")
    parser.add_argument(
        "--template",
        default=str(default_template_path()),
        help="Path to templates/share_card.html.",
    )
    parser.add_argument("--theme", choices=THEMES, default="auto",
                        help="主题（默认 auto=模板按数据气质选，可复现）")
    parser.add_argument("--style", choices=STYLES, default="auto",
                        help="版式 A–H（默认 auto=模板按数据气质选，可复现）")
    parser.add_argument("--fortune", type=int, default=None,
                        help="彩蛋签编号 0–5；不传=模板按数据选，可复现")
    parser.add_argument("--seed", type=int, default=None,
                        help="复现种子；给了就用它固定 auto/random 选择结果")
    parser.add_argument("--anonymize", action="store_true")
    parser.add_argument("--keywords", default="",
                        help="可选常用语 JSON 输出路径；把真实输入提取的常用语并入卡片"
                             "（v3.0.2 起 report --json 已内嵌 terms，一般无需再传）")
    parser.add_argument("--missing-sources", default="",
                        help="逗号分隔的已选但未发现数据的平台名，用于页头披露"
                             "（v2.4.2 起 report --json 已内嵌 missing_sources，一般无需再传）")
    parser.add_argument("--ink-art", default="",
                        help="可选 textless 装饰图路径（AI 生图产物）；base64 内嵌作页眉背景，不替代数据")
    parser.add_argument("--html-out", default="out/card-share.html")
    parser.add_argument("--png-out", default="")
    args = parser.parse_args()

    raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.missing_sources:
        raw["missing_sources"] = [s.strip() for s in args.missing_sources.split(",") if s.strip()]
    if args.keywords:
        try:
            raw["keywords"] = json.loads(Path(args.keywords).read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[WARN] --keywords 读取失败，忽略常用语区块: {e}")
    payload = normalize_report_payload(raw)
    template_html = Path(args.template).read_text(encoding="utf-8")

    ink_url = ""
    if args.ink_art:
        ink_path = Path(args.ink_art)
        if ink_path.is_file():
            import base64, mimetypes
            mime = mimetypes.guess_type(str(ink_path))[0] or "image/png"
            ink_url = f"data:{mime};base64," + base64.b64encode(ink_path.read_bytes()).decode("ascii")
        else:
            print(f"[WARN] --ink-art 文件不存在，忽略装饰图: {ink_path}")

    html_out = Path(args.html_out)
    html_out.parent.mkdir(parents=True, exist_ok=True)
    html_out.write_text(inject_template(
        template_html, payload, args.theme, args.anonymize, False,
        style=args.style, fortune=args.fortune, seed=args.seed, ink_art=ink_url),
        encoding="utf-8")
    print(f"[OK] 已生成 HTML 分享图: {html_out}")

    if args.png_out:
        png_out = Path(args.png_out)
        png_out.parent.mkdir(parents=True, exist_ok=True)
        tmp_html = png_out.with_suffix(".capture.tmp.html")
        tmp_html.write_text(inject_template(
            template_html, payload, args.theme, args.anonymize, True,
            style=args.style, fortune=args.fortune, seed=args.seed, ink_art=ink_url),
            encoding="utf-8")
        try:
            ok = screenshot_html(tmp_html, png_out)
        finally:
            if tmp_html.exists():
                tmp_html.unlink()
        if ok:
            print(f"[OK] 已通过本机无头浏览器截图导出 PNG: {png_out}")
        else:
            print(
                f"[WARN] 本机未检测到 Playwright 或 Chrome/Chromium/Edge 无头模式，无法自动截图。\n"
                f"       请直接用浏览器打开 {html_out} 即可查看并截图保存 1080x1440 分享图。"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
