#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
健康最重要 · HTML 转长图（分享用）
=================================

把自省报告（单文件 HTML）截成一张长图，方便发小红书 / 即刻 / 微信。

设计成「找不到浏览器也能用」：
  1. 先找本机 chromium / chrome / Edge / Edge 浏览器
  2. 本地没有、但有 Docker，就借用任意带 chromium 的容器
  3. 都没有就明确报错，告诉你装什么，绝不让脚本静默失败

用法：
  python3 shoot.py out/selfreport-2026-10.html            # 出同名 .png
  python3 shoot.py out/selfreport-2026-10.html -o a.png   # 指定输出
  python3 shoot.py out/selfreport-2026-10.html --width 1080

为什么不用 wkhtmltoimage：它对现代 CSS（color-mix、flex、grid）支持差，
出来的图会错版。Chromium 才能真正还原报告的样子。
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

# 本机可能的浏览器可执行文件（Linux / macOS / Windows）
_BROWSERS = (
    "chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
    "microsoft-edge", "microsoft-edge-stable", "chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)

# 兜底：借用带 chromium 的容器
_DOCKER_CANDIDATES = ("chromium-domestic", "chromium-nas", "xhs-research-browser")


def _find_browser():
    for b in _BROWSERS:
        p = shutil.which(b) or (b if os.path.exists(b) else None)
        if p:
            return p
    return None


def _docker_with_chromium():
    """返回一个能跑 chromium 的容器名，找不到返回 None。"""
    if not shutil.which("docker"):
        return None
    for name in _DOCKER_CANDIDATES:
        try:
            r = subprocess.run(
                ["docker", "exec", name, "sh", "-c", "command -v chromium || command -v chromium-browser"],
                capture_output=True, text=True, timeout=15)
            if r.returncode == 0 and r.stdout.strip():
                return name, r.stdout.strip().splitlines()[0]
        except (subprocess.SubprocessError, OSError):
            continue
    return None


def _crop_bottom(src, dst, bg_tol=245, pad=40):
    """把截图底部的大片空白切掉（浏览器不会告诉我们实际内容高度）。"""
    try:
        from PIL import Image
    except ImportError:
        shutil.move(src, dst)
        return
    im = Image.open(src).convert("RGB")
    w, h = im.size
    px = im.load()
    step = max(1, w // 200)          # 抽样列，快
    bottom = h - 1
    for y in range(h - 1, -1, -1):
        for x in range(0, w, step):
            r, g, b = px[x, y]
            if not (r > bg_tol and g > bg_tol and b > bg_tol):
                bottom = y
                break
        if bottom != h - 1:
            break
    bottom = min(h, bottom + pad)
    if bottom < h:
        im.crop((0, 0, w, bottom)).save(dst)
    else:
        im.save(dst)


def _die(msg):
    """统一可读错误 + 稳定退出码 2（与其他入口的「用户可见错误」口径一致）。"""
    sys.stderr.write("✗ " + msg + "\n")
    raise SystemExit(2)


def shoot(html_path, out_path, width=1080, height=8000, scale=2):
    html_path = os.path.abspath(html_path)
    if not os.path.exists(html_path):
        _die(f"找不到文件：{html_path}")

    out_path = os.path.abspath(out_path or
                               os.path.splitext(html_path)[0] + ".png")
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)

    args = ["--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--no-sandbox", "--disable-dev-shm-usage",
            "--default-background-color=ffffffff",
            f"--force-device-scale-factor={scale}",
            f"--window-size={width},{height}",
            "--virtual-time-budget=4000"]

    browser = _find_browser()
    tmp_png = None

    if browser:
        tmp_png = out_path + ".raw.png"
        cmd = [browser] + args + [f"--screenshot={tmp_png}", f"file://{html_path}"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(tmp_png):
            _die(f"浏览器截图失败：\n{r.stderr[-800:]}")
    else:
        found = _docker_with_chromium()
        if not found:
            _die("没找到可用的 chromium。\n"
                 "   请任选一种：\n"
                 "   1) 装 chromium： apt install chromium   （或 brew install --cask chromium）\n"
                 "   2) 或准备一个带 chromium 的 Docker 容器\n"
                 "   报告 HTML 本身不依赖浏览器，双击就能看；长图只是分享用的可选步骤。")
        name, binpath = found
        tmp_png = out_path + ".raw.png"
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["docker", "cp", html_path, f"{name}:/tmp/_hm_report.html"],
                           check=True, capture_output=True)
            cmd = ["docker", "exec", name, binpath] + args + \
                  ["--screenshot=/tmp/_hm_report.png", "file:///tmp/_hm_report.html"]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                _die(f"容器内截图失败：\n{r.stderr[-800:]}")
            subprocess.run(["docker", "cp", f"{name}:/tmp/_hm_report.png", tmp_png],
                           check=True, capture_output=True)

    _crop_bottom(tmp_png, out_path)
    if os.path.exists(tmp_png):
        os.remove(tmp_png)

    try:
        from PIL import Image
        w, h = Image.open(out_path).size
        print(f"png: {out_path}  ({w}×{h})")
    except ImportError:
        print(f"png: {out_path}")
    return out_path


def main():
    ap = argparse.ArgumentParser(description="健康最重要 · 报告转长图")
    ap.add_argument("html", help="自省报告 HTML 路径")
    ap.add_argument("-o", "--out", default=None, help="输出 PNG 路径")
    ap.add_argument("--width", type=int, default=1080, help="逻辑宽度（默认 1080）")
    ap.add_argument("--height", type=int, default=8000, help="初始画布高度，会自动裁底")
    ap.add_argument("--scale", type=float, default=2,
                    help="像素密度倍率（默认 2，出 2 倍图更清晰）")
    a = ap.parse_args()
    sys.stderr.write(
        "⚠️  即将截图为分享物。报告默认已脱敏（用户名/手机号/open_id/token 会被掩掉），\n"
        "    但请仍人工看一眼截图再发出去。要看原文才用 report.py --raw。\n")
    shoot(a.html, a.out, a.width, a.height, a.scale)


if __name__ == "__main__":
    main()
