# -*- coding: utf-8 -*-
"""阶段 4b —— 盲测发现的 5 个真实可用性问题回归。

零依赖、纯标准库。直接跑：``python tests/run_phase4b.py``

核验清单（与阶段 4b 修复一一对应）：

  P1  promptkit 与 report 数据口径一致
      - promptkit.py 不再走 load_records（旧路径只读单一 jsonl 目录）
      - promptkit.py 走 collect_events（与 report.py / health_matters.py 同源）
      - promptkit.py 接受 --platform / --home / --path 参数
      - 在有数据的临时环境上，promptkit 与 report 同期产生同量级输出

  P1  trend.py 缺 Pillow 时给友好错误
      - trend.py 的 PIL 导入处包 try/except ImportError
      - 缺 Pillow 时输出「需要 Pillow」+ exit=2，不抛 ModuleNotFoundError traceback
      - 与 health_matters.py 的错误格式一致

  P2  report.py --json 默认精简
      - --json stdout 不包含逐条 dedup.conflicts 明细
      - dedup 字段含 conflict_total / conflict_reasons / conflict_clusters（聚合）
      - 详细 conflicts 落到 out/dedup-<label>.json 旁路文件
      - --verbose 才把完整 conflicts 打到 stdout

  P2  health_matters.py --json 行为文档一致
      - --json 的 help 文案明确「仍会写 out/health-<label>.json」
      - README.md 中 --json 行明确「同时写 out/health-<label>.json」
      - 跑 --json 确实生成 out/health-<label>.json（行为已存在，验证文档对齐）

  P3  server.py 启动明确
      - server.py 启动时输出含「Listening on」字样
      - 输出含 flush=True（防止 stdout 重定向时缓冲不可见）
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.executable

PASS, FAIL = [], []


def check(name, ok, detail=""):
    if ok:
        PASS.append(name)
        print("  PASS", name)
    else:
        FAIL.append((name, detail))
        print("  FAIL", name, "::", str(detail)[:300])


def read_utf8(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8")


def run(cmd, cwd=ROOT, env=None, timeout=60):
    e = dict(os.environ)
    if env:
        e.update(env)
    for k in ("OPENCLAW_HOME", "OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH"):
        e.pop(k, None)
    proc = subprocess.run(cmd, cwd=cwd, env=e, capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=timeout)
    return proc.returncode, proc.stdout, proc.stderr


def fixture_openclaw_home(base):
    """造一个 OpenClaw 状态根（jsonl 后端，agent=main，2026-10-20 数据）。"""
    d = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(d, exist_ok=True)
    fn = os.path.join(d, "sid-00000000-0000-0000-0000-000000000001.jsonl")
    with open(fn, "w", encoding="utf-8") as fh:
        for i, (role, txt) in enumerate([
            ("user", "hello how are you"),
            ("assistant", "fine thanks"),
            ("user", "tell me more"),
            ("assistant", "sure here is more"),
        ]):
            fh.write(json.dumps({
                "type": "message",
                "message": {"role": role, "content": txt},
                "timestamp": "2026-10-20T10:0%d:00+08:00" % i}) + "\n")
    return base


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-4b-")
    try:
        print("tmp:", tmp)

        # ============ P1-A. promptkit 与 report 数据口径一致 ============
        print("\n== P1-A. promptkit.py 数据通路对齐 report.py ==")

        pk_src = read_utf8(os.path.join(ROOT, "promptkit.py"))

        # 不再走 load_records（旧路径只读单一 jsonl 目录）
        check("promptkit 不再调用 load_records 作为唯一数据源",
              "load_records(sess)" not in pk_src or
              "hm.load_records(sess)" not in pk_src,
              "still calls hm.load_records(sess)")

        # 必须走 collect_events（与 report.py 同源）
        check("promptkit 使用 collect_events 与 report 同数据通路",
              "collect_events" in pk_src,
              "collect_events missing")

        # 接收 --platform / --home / --path（与 report.py 对齐）
        for flag in ("--platform", "--home", "--path"):
            check("promptkit 支持 %s" % flag,
                  '"%s"' % flag in pk_src or "'%s'" % flag in pk_src,
                  "%s not in argparse" % flag)

        # 在有数据的临时环境下 promptkit 能真的出产物（不是空跑）
        home1 = fixture_openclaw_home(os.path.join(tmp, "oc1"))
        out_dir = os.path.join(tmp, "pk_out")
        # --render-mode image = 显式确认「AI 生图」方式（默认 ask 会打确认提示退出）
        rc, so, se = run([PY, "promptkit.py", "--period", "day",
                          "--date", "2026-10-20",
                          "--home", home1, "--agent", "main",
                          "--style", "A", "--model", "ideogram",
                          "--render-mode", "image",
                          "--out-dir", out_dir])
        md_file = os.path.join(out_dir, "2026-10-20-A.md")
        check("promptkit --home <fixture> 出 md",
              rc == 0 and os.path.exists(md_file),
              "rc=%d so=%r se=%r" % (rc, so[:200], se[:200]))

        # report.py 同 fixture 同周期也出数据（两者数据口径一致）
        rc2, so2, se2 = run([PY, "report.py", "--period", "day",
                             "--date", "2026-10-20",
                             "--home", home1, "--json"])
        same_world = (rc2 == 0 and '"count": 2' in so2)
        check("report.py 同 fixture 同周期 count=2",
              same_world,
              "rc=%d so=%r se=%r" % (rc2, so2[:200], se2[:200]))

        # ============ P1-B. trend.py 缺 Pillow 友好错误 ============
        print("\n== P1-B. trend.py 缺 Pillow 时给友好错误 ==")

        tr_src = read_utf8(os.path.join(ROOT, "trend.py"))

        # 源码层：PIL 导入必须包 try/except
        check("trend.py PIL 导入处包 try/except ImportError",
              re.search(r"try:\s*\n\s*from PIL import", tr_src) is not None,
              "no try/except around 'from PIL import'")

        # 行为层：模拟缺 Pillow 的 fake package → 应人话报错 + exit=2
        fake_pil_dir = os.path.join(tmp, "no-pil")
        os.makedirs(fake_pil_dir)
        with open(os.path.join(fake_pil_dir, "PIL.py"), "w") as fh:
            fh.write("raise ImportError('no real PIL')\n")
        env = {"PYTHONPATH": fake_pil_dir}
        home2 = fixture_openclaw_home(os.path.join(tmp, "oc2"))
        rc, so, se = run([PY, "trend.py", "--period", "day",
                          "--date", "2026-10-20",
                          "--home", home2,
                          "--out", os.path.join(tmp, "t.png")],
                         env=env)
        check("trend.py 缺 Pillow exit=2 + 人话错误 + 无 traceback",
              rc == 2 and "Pillow" in se and "Traceback" not in se
              and "ModuleNotFoundError" not in se,
              "rc=%d se=%r" % (rc, se[:400]))

        # 与 health_matters.py 的错误格式一致
        hm_src = read_utf8(os.path.join(ROOT, "health_matters.py"))
        trend_has_pillow_msg = "需要 Pillow" in tr_src
        hm_has_pillow_msg = "需要 Pillow" in hm_src
        check("trend 与 health_matters 的 Pillow 错误文案一致",
              trend_has_pillow_msg and hm_has_pillow_msg,
              "trend_has=%r hm_has=%r" % (trend_has_pillow_msg, hm_has_pillow_msg))

        # ============ P2-A. report.py --json 默认精简 ============
        print("\n== P2-A. report.py --json 默认精简 dedup ==")

        rp_src = read_utf8(os.path.join(ROOT, "report.py"))

        # --verbose flag 存在
        check("report.py 提供 --verbose flag",
              '"--verbose"' in rp_src or "'--verbose'" in rp_src,
              "--verbose missing")

        # 在 fixture 上跑 --json（fixture 数据少，主要验证结构而非体积）
        out_dir_r = os.path.join(ROOT, "out")
        os.makedirs(out_dir_r, exist_ok=True)
        # 清掉 fixture 可能产生的 dedup 文件
        for f in os.listdir(out_dir_r):
            if f.startswith("dedup-2026-10-20"):
                try:
                    os.remove(os.path.join(out_dir_r, f))
                except OSError:
                    pass

        rc, so, se = run([PY, "report.py", "--period", "day",
                          "--date", "2026-10-20",
                          "--home", home1, "--json"])
        check("--json exit=0 + stdout 是合法 JSON",
              rc == 0 and so.strip().startswith("{"),
              "rc=%d so=%r" % (rc, so[:200]))

        try:
            payload = json.loads(so)
        except Exception as e:
            payload = None
            check("--json stdout 可解析", False, str(e))

        if payload:
            dedup = payload.get("dedup") or {}
            # 默认应含聚合字段（conflict_total/conflict_reasons/clusters/errors）
            has_agg = ("conflict_total" in dedup or
                       "conflict_reasons" in dedup or
                       "conflict_clusters" in dedup)
            check("--json dedup 默认含聚合字段",
                  has_agg or not dedup,
                  "dedup keys=%r" % list(dedup.keys()))
            # 默认不应带逐条 conflicts（那是 --verbose 的事）
            # 注意：fixture 只有 2 条消息没冲突，所以 conflicts=[] 也合法；
            # 关键是「当 conflicts 存在时默认去聚合」。这里强制看代码层：
            # 源码必须有「非 verbose 时把 conflicts 替换为聚合」的分支。
            check("report.py --json 非 verbose 时剥离逐条 conflicts",
                  "not getattr(a, \"verbose\", False)" in rp_src or
                  "not getattr(a, 'verbose', False)" in rp_src,
                  "no verbose gate in --json path")

        # --verbose 时 stdout 可以含 conflicts（在冲突多的真实数据上验证体积差异，
        # 但这里 fixture 冲突为 0，只验证 --verbose flag 可用不报错）
        rc_v, so_v, se_v = run([PY, "report.py", "--period", "day",
                                "--date", "2026-10-20",
                                "--home", home1, "--json", "--verbose"])
        check("--json --verbose 不报错",
              rc_v == 0 and so_v.strip().startswith("{"),
              "rc=%d se=%r" % (rc_v, se_v[:200]))

        # ============ P2-B. health_matters.py --json 行为文档一致 ============
        print("\n== P2-B. health_matters --json 文档与行为一致 ==")

        hm_src2 = read_utf8(os.path.join(ROOT, "health_matters.py"))
        # help 文案明确 --json 仍会写盘
        hm_help_txt = hm_src2.split('"--json"')[1][:400] if '"--json"' in hm_src2 else ""
        check("health_matters --json help 明确会写 out/health-<label>.json",
              "out/health" in hm_help_txt or "写" in hm_help_txt,
              "help=%r" % hm_help_txt[:200])

        # README 明确文档化
        readme = read_utf8(os.path.join(ROOT, "README.md"))
        check("README 明确 --json 同时写 out/health-<label>.json",
              "--json" in readme and "out/health" in readme,
              "README lacks --json writes-file note")

        # 行为验证：跑 --json 确实写文件
        out_dir_h = os.path.join(ROOT, "out")
        for f in os.listdir(out_dir_h):
            if f.startswith("health-2026-10-20"):
                try:
                    os.remove(os.path.join(out_dir_h, f))
                except OSError:
                    pass
        rc3, so3, se3 = run([PY, "health_matters.py",
                             "--date", "2026-10-20",
                             "--home", home1, "--agent", "main",
                             "--no-image", "--json"])
        expected = os.path.join(out_dir_h, "health-2026-10-20.json")
        check("--json 同时写 out/health-2026-10-20.json",
              rc3 == 0 and os.path.exists(expected),
              "rc=%d file_exists=%r" % (rc3, os.path.exists(expected)))

        # ============ P3. server.py 启动明确 ============
        print("\n== P3. server.py 启动打印 Listening on ==")

        sv_src = read_utf8(os.path.join(ROOT, "server.py"))
        check("server.py 启动打印 'Listening on'",
              "Listening on" in sv_src,
              "no 'Listening on' in source")

        check("server.py print 使用 flush=True",
              "flush=True" in sv_src,
              "no flush=True")

        # 行为层：真实启动一次，读 stdout 应有 Listening on
        port = 18799
        srv_out = os.path.join(tmp, "srv.out")
        srv_err = os.path.join(tmp, "srv.err")
        with open(srv_out, "wb") as fo, open(srv_err, "wb") as fe:
            proc = subprocess.Popen(
                [PY, "server.py", "--port", str(port)],
                cwd=ROOT, stdout=fo, stderr=fe)
            try:
                # 等服务起来
                deadline = time.time() + 5
                up = False
                while time.time() < deadline:
                    try:
                        import urllib.request as _ur
                        with _ur.urlopen("http://127.0.0.1:%d/health" % port,
                                         timeout=1) as r:
                            if r.status == 200:
                                up = True
                                break
                    except Exception:
                        time.sleep(0.2)
                check("server /health 就绪", up, "server did not come up")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
        srv_stdout = read_utf8(srv_out) if os.path.exists(srv_out) else ""
        check("server stdout 含 'Listening on'",
              "Listening on" in srv_stdout,
              "stdout=%r" % srv_stdout[:300])
        check("server stdout 含端口 %d" % port,
              str(port) in srv_stdout,
              "stdout=%r" % srv_stdout[:300])

        # ============ SUMMARY ============
        print("\n========================================")
        print("PASS: %d / FAIL: %d" % (len(PASS), len(FAIL)))
        for name, d in FAIL:
            print("  ✗", name, "::", str(d)[:200])
        return 0 if not FAIL else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
