# -*- coding: utf-8 -*-
"""网页版 AI 使用统计 —— 读浏览器历史库（只读、即拷即删、绝不存正文）。

这不是消息来源：访问网页版 AI（chatgpt.com / claude.ai / …）不产生
「指令消息」，所以不能进 Rec/消息指标引擎（会把 指令数/敲字/思考时长 算歪）。
产出独立的 ``web_ai`` 数据块：每站点访问次数、活跃天数、24h 分布、估算
分钟数（同样的 15 分钟空窗规则把访问聚成 session，session 时长 = 跨度，
不足 1 分钟按 1 分钟计）、最早/最晚。

数据源：
  * Chromium ``History``（Chrome / Edge / Brave / Chromium，所有 Profile）
      urls.url + visits.visit_time（WebKit µs since 1601-01-01 UTC）
      + visits.visit_duration
  * Firefox ``places.sqlite``（moz_places + moz_historyvisits，µs epoch）

隐私契约：
  * 浏览器锁库 → 先复制 db(+wal+shm) 到临时目录，只读副本，用完即删；
  * 只取 URL 的 **host** 与访问时间——标题、路径、query 从不落盘、
    从不出现在任何输出里。
"""

from __future__ import annotations

import glob
import os
import shutil
import sqlite3
import tempfile
import datetime as dt
from urllib.parse import urlparse

from .base import CN, in_range

# host 后缀 → 显示名。想加新站点就往这里加一行（后缀匹配，
# chatgpt.com 也命中 www.chatgpt.com）。
AI_SITES = {
    "chatgpt.com": "ChatGPT",
    "chat.openai.com": "ChatGPT",
    "claude.ai": "Claude",
    "gemini.google.com": "Gemini",
    "aistudio.google.com": "AI Studio",
    "chat.deepseek.com": "DeepSeek",
    "doubao.com": "豆包",
    "kimi.com": "Kimi",
    "kimi.moonshot.cn": "Kimi",
    "yiyan.baidu.com": "文心一言",
    "tongyi.aliyun.com": "通义",
    "qianwen.com": "通义千问",
    "chatglm.cn": "智谱清言",
    "yuanbao.tencent.com": "元宝",
    "perplexity.ai": "Perplexity",
    "poe.com": "Poe",
    "grok.com": "Grok",
    "copilot.microsoft.com": "Copilot",
    "xinghuo.xfyun.cn": "讯飞星火",
    "metaso.cn": "秘塔",
    "hailuoai.com": "海螺",
    "chat.mistral.ai": "Mistral",
    "muse.ai": "Muse",
}

_SESSION_GAP_MIN = 15
_EPOCH_1601 = 11644473600  # WebKit µs since 1601-01-01 → unix epoch 的差（秒）


def _host_site(url: str):
    """URL → (host, 站点显示名)；不是 AI 站点返回 None。"""
    try:
        host = urlparse(url).hostname or ""
    except Exception:
        return None
    host = host.lower()
    for suffix, name in AI_SITES.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return None


def _browser_roots(home=None):
    """各浏览器的 User Data 根目录候选（存在才返回）。"""
    home = os.path.abspath(os.path.expanduser(home or "~"))
    local = os.environ.get("LOCALAPPDATA") or os.path.join(
        home, "AppData", "Local")
    roaming = os.environ.get("APPDATA") or os.path.join(
        home, "AppData", "Roaming")
    roots = []
    for rel in (
        os.path.join(local, "Google", "Chrome", "User Data"),
        os.path.join(local, "Microsoft", "Edge", "User Data"),
        os.path.join(local, "BraveSoftware", "Brave-Browser", "User Data"),
        os.path.join(local, "Chromium", "User Data"),
        os.path.join(home, ".config", "google-chrome"),
        os.path.join(home, ".config", "chromium"),
        os.path.join(home, ".config", "microsoft-edge"),
        os.path.join(home, ".config", "BraveSoftware", "Brave-Browser"),
        os.path.join(home, "Library", "Application Support",
                     "Google", "Chrome"),
        os.path.join(home, "Library", "Application Support",
                     "Microsoft Edge"),
        os.path.join(home, "Library", "Application Support",
                     "BraveSoftware", "Brave-Browser"),
        os.path.join(home, "Library", "Application Support", "Chromium"),
    ):
        if os.path.isdir(rel) and rel not in roots:
            roots.append(rel)
    # Firefox profiles 的根（不一个套路）
    ff_roots = []
    for rel in (
        os.path.join(roaming, "Mozilla", "Firefox", "Profiles"),
        os.path.join(home, ".mozilla", "firefox"),
        os.path.join(home, "Library", "Application Support",
                     "Firefox", "Profiles"),
    ):
        if os.path.isdir(rel):
            ff_roots.append(rel)
    return roots, ff_roots


def find_history_dbs(home=None):
    """[(browser, profile, path)]：所有 Chromium History 库。"""
    roots, _ff = _browser_roots(home)
    out = []
    seen = set()
    for root in roots:
        for p in glob.glob(os.path.join(root, "*", "History")):
            if not os.path.isfile(p):
                continue
            try:
                rp = os.path.realpath(p)
            except OSError:
                rp = p
            if rp in seen:
                continue
            seen.add(rp)
            profile = os.path.basename(os.path.dirname(p))
            browser = os.path.basename(os.path.dirname(root)) \
                if os.path.basename(root) == "User Data" else \
                os.path.basename(root)
            out.append((browser, profile, p))
    return out


def find_firefox_dbs(home=None):
    """[(profile, path)]：所有 Firefox places.sqlite。"""
    _chromium, ff_roots = _browser_roots(home)
    out = []
    seen = set()
    for root in ff_roots:
        for p in glob.glob(os.path.join(root, "*", "places.sqlite")):
            if not os.path.isfile(p):
                continue
            try:
                rp = os.path.realpath(p)
            except OSError:
                rp = p
            if rp in seen:
                continue
            seen.add(rp)
            out.append((os.path.basename(os.path.dirname(p)), p))
    return out


def _copy_to_tmp(path):
    """复制 db(+wal+shm) 到临时目录，返回 (tmpdir, 副本路径)。"""
    tmpdir = tempfile.mkdtemp(prefix="hmm-webai-")
    base = os.path.basename(path)
    dst = os.path.join(tmpdir, base)
    shutil.copyfile(path, dst)
    for ext in ("-wal", "-shm", "-journal"):
        try:
            shutil.copyfile(path + ext, dst + ext)
        except OSError:
            pass
    return tmpdir, dst


def _accumulate(acc, site, t):
    slot = acc.setdefault(site, {"visits": 0, "days": set(), "hours": [0] * 24,
                               "times": []})
    slot["visits"] += 1
    slot["days"].add(t.date())
    slot["hours"][t.hour] += 1
    slot["times"].append(t)


def _scan_chromium(path, acc, start, end):
    tmpdir, dst = _copy_to_tmp(path)
    try:
        con = sqlite3.connect(dst, timeout=5)
        try:
            # 先按 host 过滤 urls（量级小），再只取这些 url 的 visits
            url_sites = {}
            for uid, url in con.execute("SELECT id, url FROM urls"):
                site = _host_site(url)
                if site:
                    url_sites[uid] = site
            if not url_sites:
                return 0
            n = 0
            marks = ",".join("?" * len(url_sites))
            for uid, vt in con.execute(
                    "SELECT url, visit_time FROM visits WHERE url IN (%s)"
                    % marks, tuple(url_sites)):
                if not vt:
                    continue
                t = dt.datetime.fromtimestamp(
                    vt / 1e6 - _EPOCH_1601, CN)
                if not in_range(t, start, end):
                    continue
                _accumulate(acc, url_sites[uid], t)
                n += 1
            return n
        finally:
            con.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _scan_firefox(path, acc, start, end):
    tmpdir, dst = _copy_to_tmp(path)
    try:
        con = sqlite3.connect(dst, timeout=5)
        try:
            url_sites = {}
            for uid, url in con.execute("SELECT id, url FROM moz_places"):
                site = _host_site(url)
                if site:
                    url_sites[uid] = site
            if not url_sites:
                return 0
            n = 0
            marks = ",".join("?" * len(url_sites))
            for uid, vt in con.execute(
                    "SELECT place_id, visit_date FROM moz_historyvisits "
                    "WHERE place_id IN (%s)" % marks, tuple(url_sites)):
                if not vt:
                    continue
                t = dt.datetime.fromtimestamp(vt / 1e6, CN)
                if not in_range(t, start, end):
                    continue
                _accumulate(acc, url_sites[uid], t)
                n += 1
            return n
        finally:
            con.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _finalize(acc):
    """把累积器转成输出结构：session 聚合 + 统计字段。"""
    sites = {}
    total_visits = 0
    total_min = 0.0
    for site, slot in acc.items():
        times = sorted(slot["times"])
        est_min = 0.0
        if times:
            cur = [times[0]]
            for t in times[1:]:
                if (t - cur[-1]).total_seconds() > _SESSION_GAP_MIN * 60:
                    est_min += max(1.0, (cur[-1] - cur[0]).total_seconds() / 60)
                    cur = [t]
                else:
                    cur.append(t)
            est_min += max(1.0, (cur[-1] - cur[0]).total_seconds() / 60)
        first = times[0] if times else None
        last = times[-1] if times else None
        sites[site] = {
            "visits": slot["visits"],
            "active_days": len(slot["days"]),
            "by_hour": slot["hours"],
            "est_minutes": round(est_min, 1),
            "first": first.isoformat() if first else None,
            "last": last.isoformat() if last else None,
        }
        total_visits += slot["visits"]
        total_min += est_min
    return {
        "sites": dict(sorted(sites.items(),
                             key=lambda kv: -kv[1]["visits"])),
        "total_visits": total_visits,
        "total_est_minutes": round(total_min, 1),
    }


def scan(start=None, end=None, home=None):
    """扫描所有浏览器历史，返回 ``web_ai`` 块。

    ``start`` / ``end`` 为 ``datetime.date``（闭区间），None 不限。
    返回 ``{"enabled": True, "sites": {...}, "total_visits": n,
    "total_est_minutes": m, "browsers": [...], "errors": [...]}``。
    浏览器库打不开/锁死时记录到 errors，绝不抛出。
    """
    acc = {}
    errors = []
    browsers = []
    for browser, profile, path in find_history_dbs(home):
        try:
            n = _scan_chromium(path, acc, start, end)
            browsers.append({"browser": browser, "profile": profile,
                             "matched_visits": n})
        except Exception as e:
            errors.append("%s/%s: %r" % (browser, profile, e))
    for profile, path in find_firefox_dbs(home):
        try:
            n = _scan_firefox(path, acc, start, end)
            browsers.append({"browser": "firefox", "profile": profile,
                             "matched_visits": n})
        except Exception as e:
            errors.append("firefox/%s: %r" % (profile, e))
    out = _finalize(acc)
    out["enabled"] = True
    out["browsers"] = browsers
    out["errors"] = errors
    return out


def empty(reason=None):
    return {"enabled": False, "reason": reason, "sites": {},
            "total_visits": 0, "total_est_minutes": 0,
            "browsers": [], "errors": []}
