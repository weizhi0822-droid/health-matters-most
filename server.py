#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · 本地渲染/榜单服务（v0.5 骨架，零依赖 · Python 标准库）

⚠️ 出图前置：这里返回的 PNG 是**程序化低保真占位**。正式图请把 /prompts 的提示词
   交给使用者指定的生图模型。

端点
  GET  /                        简易说明页
  GET  /health                  健康检查
  POST /render                  收指标 JSON（health_matters.py --json 的输出）→ 返回 PNG
  POST /prompts?style=A&model=all   收指标 JSON → 返回各生图模型的可粘贴提示词（text/plain）
  POST /leaderboard             提交匿名指标（需 consent=true）→ 上榜
  GET  /leaderboard             榜单（最晚睡 / 最长连坐 / 话最多）

启动
  python3 server.py --port 8787            # 默认只绑 127.0.0.1
  python3 server.py --port 8787 --host 0.0.0.0
"""
import argparse
import base64
import datetime as dt
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import health_matters as hm  # noqa
import promptkit  # noqa

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
LEADERBOARD = os.path.join(DATA_DIR, "leaderboard.json")

# 限流 stub：内存态，按 IP 按天计数（重启即清；生产应换持久化 + 更细粒度）
_LIMIT = {"/render": 60, "/prompts": 60, "/leaderboard": 20}
_counter = {}
_lock = threading.Lock()


def _rate_ok(ip, path):
    day = dt.datetime.now(hm.CN).strftime("%Y-%m-%d")
    key = (ip, day, path)
    with _lock:
        n = _counter.get(key, 0)
        if n >= _LIMIT.get(path, 60):
            return False
        _counter[key] = n + 1
    return True


def _revive(h):
    """把 JSON 里的 ISO 时间字符串还原成 datetime/date。"""
    if not h:
        return None
    s = dict(h)
    for k in ("first", "last", "longest_from", "longest_to", "latest_time"):
        if isinstance(s.get(k), str):
            try:
                s[k] = dt.datetime.fromisoformat(s[k])
            except ValueError:
                s[k] = None
    if isinstance(s.get("latest_day"), str):
        try:
            s["latest_day"] = dt.date.fromisoformat(s["latest_day"])
        except ValueError:
            s["latest_day"] = None
    return s


def _model_from_payload(payload):
    period = payload.get("period", "day")
    rng = payload.get("range") or []
    start = dt.date.fromisoformat(rng[0]) if len(rng) == 2 else dt.datetime.now(hm.CN).date()
    end = dt.date.fromisoformat(rng[1]) if len(rng) == 2 else start
    _, _, _, line = hm.resolve_range(period, start)
    s = _revive(payload.get("human"))
    platforms = set(payload.get("platforms") or [])
    return hm.build_model(period, s, start, end, line, platforms), period


def render_png(payload, style="A"):
    model, _ = _model_from_payload(payload)
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        hm.render_card(model, tmp, hm.default_font(), hm.default_font_lat())
        with open(tmp, "rb") as f:
            return f.read()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def prompt_text(payload, style="A", model_keys=None):
    model, _ = _model_from_payload(payload)
    if model.get("empty"):
        return "（无数据，无法生成提示词）"
    if not model_keys:
        model_keys = [k for k, _, _, _ in promptkit.MODELS]
    out = [f"# 生图提示词包 · 风格 {style}", ""]
    for mk in model_keys:
        if mk not in promptkit.MODEL_BY_KEY:
            continue
        out += [promptkit.prompts_for(model, style, mk), ""]
    return "\n".join(out)


def _load_lb():
    try:
        with open(LEADERBOARD, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save_lb(rows):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LEADERBOARD, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def _awards(rows):
    """三榜：最晚睡 / 最长连坐 / 话最多。只比较同类周期（默认 day）。"""
    day_rows = [r for r in rows if r.get("period") in (None, "day")] or rows
    def best(keyfn):
        cand = [r for r in day_rows if r.get(keyfn) is not None]
        return max(cand, key=lambda r: r.get(keyfn)) if cand else None
    def pack(r, val):
        return None if not r else {"nick": r.get("nick") or "匿名", "value": val}
    latest = best("latest_min")
    longest = best("longest_min")
    chatty = best("count")
    return {
        "最晚睡奖": pack(latest, latest and latest.get("latest_time")),
        "最长连坐奖": pack(longest, longest and longest.get("longest_min")),
        "话最多奖": pack(chatty, chatty and chatty.get("count")),
        "count": len(rows),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "HMM/0.5"

    def log_message(self, *a):  # 静音
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return None

    def _ip(self):
        return self.client_address[0]

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self._send(200, INDEX_HTML, "text/html; charset=utf-8")
        if u.path == "/health":
            return self._send(200, json.dumps({"ok": True, "ts": dt.datetime.now(hm.CN).isoformat()}))
        if u.path == "/leaderboard":
            return self._send(200, json.dumps(_awards(_load_lb()), ensure_ascii=False))
        return self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/render":
            if not _rate_ok(self._ip(), "/render"):
                return self._send(429, json.dumps({"error": "rate limited"}))
            p = self._json_body()
            if p is None:
                return self._send(400, json.dumps({"error": "bad json"}))
            try:
                png = render_png(p, q.get("style", ["A"])[0])
            except Exception as e:  # noqa
                return self._send(500, json.dumps({"error": str(e)}))
            return self._send(200, png, "image/png")

        if u.path == "/prompts":
            if not _rate_ok(self._ip(), "/prompts"):
                return self._send(429, json.dumps({"error": "rate limited"}))
            p = self._json_body()
            if p is None:
                return self._send(400, json.dumps({"error": "bad json"}))
            style = q.get("style", ["A"])[0]
            mk = q.get("model", ["all"])[0]
            keys = None if mk == "all" else [x.strip() for x in mk.split(",")]
            return self._send(200, prompt_text(p, style, keys), "text/plain; charset=utf-8")

        if u.path == "/leaderboard":
            if not _rate_ok(self._ip(), "/leaderboard"):
                return self._send(429, json.dumps({"error": "rate limited"}))
            p = self._json_body()
            if p is None:
                return self._send(400, json.dumps({"error": "bad json"}))
            if not p.get("consent"):
                return self._send(403, json.dumps({"error": "需要显式同意（consent=true）"}))
            h = p.get("human") or {}
            lt = h.get("latest_time")
            latest_min = None
            if lt:
                try:
                    d = dt.datetime.fromisoformat(lt)
                    latest_min = (d.hour * 60 + d.minute) if d.hour >= 12 else (d.hour * 60 + d.minute + 1440)
                except ValueError:
                    latest_min = None
            row = {
                "nick": (p.get("nick") or "匿名")[:24],
                "period": p.get("period"),
                "label": p.get("label"),
                "count": h.get("count"),
                "chars": h.get("chars"),
                "active_min": round(h["active_min"]) if h.get("active_min") is not None else None,
                "longest_min": round(h["longest_min"]) if h.get("longest_min") is not None else None,
                "latest_time": lt,
                "latest_min": latest_min,
                "platforms": p.get("platforms") or [],
                "ts": dt.datetime.now(hm.CN).isoformat(),
            }
            rows = _load_lb()
            rows.append(row)
            _save_lb(rows)
            return self._send(200, json.dumps({"ok": True, "count": len(rows)}, ensure_ascii=False))

        return self._send(404, json.dumps({"error": "not found"}))


INDEX_HTML = """<!doctype html><meta charset=utf-8><title>健康最重要 · 本地服务</title>
<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#2b2b32}
code{background:#f1efe9;padding:2px 6px;border-radius:6px}h1{color:#2fb39a}</style>
<h1>健康最重要 · 本地服务 v0.5</h1>
<p>⚠️ <b>出图前置</b>：<code>/render</code> 返回的是程序化低保真占位，正式图请用 <code>/prompts</code> 交给你的生图模型。</p>
<h3>用法</h3>
<pre><code># 出占位图
curl -sS -X POST 'http://127.0.0.1:8787/render?style=A' \\
  -H 'Content-Type: application/json' -d @metrics.json -o out.png

# 出提示词包（给生图模型）
curl -sS -X POST 'http://127.0.0.1:8787/prompts?style=A&model=all' \\
  -H 'Content-Type: application/json' -d @metrics.json

# 上榜（需显式同意）
curl -sS -X POST 'http://127.0.0.1:8787/leaderboard' \\
  -H 'Content-Type: application/json' \\
  -d '{"consent":true,"nick":"我","period":"day","label":"2026-10-14","human":{...}}'

# 看榜
curl -sS 'http://127.0.0.1:8787/leaderboard'
</code></pre>
<p>指标 JSON 直接取：<code>python3 health_matters.py --period day --json</code></p>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    # 明确打印一行「监听中」给调用方（脚本/Agent/CI）看见——原本靠
    # print() 但未 flush 且文案含「Ctrl-C 退出」易被误认为未就绪。
    # flush=True 避免 stdout 被重定向/管道时全缓存不可见。
    print(f"✓ Listening on http://{a.host}:{a.port} (Ctrl+C 停止)", flush=True)
    print(f"健康最重要 · 本地服务 @ http://{a.host}:{a.port}  (Ctrl-C 退出)",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    main()
