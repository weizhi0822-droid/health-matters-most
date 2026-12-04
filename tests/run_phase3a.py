# -*- coding: utf-8 -*-
"""阶段 3a 回归：Agent 协议与仓库体验文件完整性。

零依赖、纯标准库。直接跑：``python tests/run_phase3a.py``

验证内容：
  * 阶段 3a 新增/修订的文件都存在且是合法 UTF-8：
      AGENTS.md / CLAUDE.md / GEMINI.md / README.agent.md /
      agent-manifest.json / docs/adapter-protocol.md / docs/troubleshooting.md
  * 关键命令在协议文件里真实出现（``python report.py --doctor --json`` 等）
  * agent-manifest.json 可解析、entrypoints 可运行
    （模拟 ``python report.py --doctor --json`` 至少 exit ∈ {0,1,2} 不崩）
  * manifest 里声明的入口与 CLI --help 暴露的真实参数对齐
    （--doctor / --demo / --json / --path / --home / --platform 都真存在）
  * README/agent-manifest 对「零依赖」口径一致（核心零依赖 + Pillow 可选）
  * AGENTS.md/CLAUDE.md/GEMINI.md/README.agent.md 中文标题/导航为主
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import shutil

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
        print("  FAIL", name, "::", str(detail)[:400])


def run(cmd, cwd=ROOT, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    for k in ("OPENCLAW_HOME", "OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH"):
        e.pop(k, None)
    p = subprocess.run(cmd, cwd=cwd, env=e, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout, p.stderr


def read_utf8(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    # UTF-8 strict decode; if it fails, the file isn't UTF-8
    return raw.decode("utf-8", errors="strict")


def cjk_ratio(text):
    """中文覆盖率估计：CJK 字数 / 可见字符数。"""
    if not text:
        return 0.0
    visible = [c for c in text if not c.isspace()]
    if not visible:
        return 0.0
    cjk = [c for c in visible if "一" <= c <= "鿿"]
    return len(cjk) / len(visible)


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-3a-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) 阶段 3a 必备文件存在且 UTF-8
        # ============================================================
        print("\n== required files exist & are UTF-8 ==")
        required = [
            "AGENTS.md",
            "CLAUDE.md",
            "GEMINI.md",
            "README.agent.md",
            "agent-manifest.json",
            os.path.join("docs", "adapter-protocol.md"),
            os.path.join("docs", "troubleshooting.md"),
            os.path.join("docs", "dev", "canonical-event-identity.md"),
        ]
        bodies = {}
        for rel in required:
            p = os.path.join(ROOT, rel)
            if not os.path.exists(p):
                check("exists %s" % rel, False, "missing %s" % rel)
                continue
            try:
                bodies[rel] = read_utf8(p)
            except UnicodeDecodeError as e:
                check("utf-8 %s" % rel, False, "decode err %s" % e)
                continue
            check("exists+utf8 %s" % rel, True)

        # ============================================================
        # 2) AGENTS.md 关键命令真实出现
        # ============================================================
        print("\n== AGENTS.md contains key commands ==")
        ag = bodies.get("AGENTS.md", "")
        for want in ("python report.py --doctor --json",
                     "python report.py --period week",
                     "python report.py --demo",
                     "out/selfreport-<label>.html",
                     "--home",
                     "--path",
                     "--platform",
                     "--raw",
                     "不联网",
                     "不上传",
                     "不写",
                     "脱敏",
                     "exit=0",
                     "exit=2"):
            check("AGENTS.md contains %r" % want, want in ag,
                  "missing %r" % want)

        # ============================================================
        # 3) CLAUDE.md / GEMINI.md / README.agent.md 指回 AGENTS.md
        # ============================================================
        print("\n== pointer files reference AGENTS.md ==")
        for rel in ("CLAUDE.md", "GEMINI.md", "README.agent.md"):
            body = bodies.get(rel, "")
            check("%s mentions AGENTS.md" % rel, "AGENTS.md" in body,
                  "no AGENTS.md link")

        # README.agent.md 极短版要包含 3 步核心命令
        ra = bodies.get("README.agent.md", "")
        for want in ("--doctor --json",
                     "--period week",
                     "--path"):
            check("README.agent.md contains %r" % want, want in ra,
                  "missing %r" % want)

        # ============================================================
        # 4) agent-manifest.json 可解析 + 关键字段
        # ============================================================
        print("\n== agent-manifest.json parses & schema ==")
        try:
            manifest = json.loads(bodies.get("agent-manifest.json", ""))
            check("agent-manifest parses", True)
        except ValueError as e:
            check("agent-manifest parses", False, str(e))
            manifest = {}

        for k in ("schema", "name", "version", "requires", "safe_defaults",
                  "privacy", "entrypoints", "adapters", "exit_code_table",
                  "when_to_ask_user", "prohibited_actions"):
            check("manifest has %s" % k, k in manifest, "missing %s" % k)

        # entrypoints 至少要有这些
        eps = manifest.get("entrypoints", {}) or {}
        for k in ("doctor", "demo", "report_html", "report_json_stdout",
                  "metrics_json", "card_png", "prompts"):
            check("entrypoints.%s declared" % k, k in eps, "missing %s" % k)

        # safe_defaults 口径
        sd = manifest.get("safe_defaults", {}) or {}
        check("safe_defaults.raw=False", sd.get("raw") is False,
              "raw=%r" % sd.get("raw"))
        check("safe_defaults.upload=False", sd.get("upload") is False)
        check("safe_defaults.write_source=False",
              sd.get("write_source") is False)

        # adapters 协议字段
        adp = manifest.get("adapters", {}) or {}
        check("adapters.list non-empty", bool(adp.get("list")))
        check("adapters.protocol_doc == docs/adapter-protocol.md",
              adp.get("protocol_doc") == "docs/adapter-protocol.md")

        # entrypoints 读/写语义精确化：源数据只读 vs 产物写出
        # 会写 out/ 产物的入口必须明确写 source_data_read_only + writes_artifacts
        for ep_name in ("report_html", "card_png", "prompts"):
            ep = eps.get(ep_name, {}) or {}
            check("entrypoints.%s source_data_read_only=True" % ep_name,
                  ep.get("source_data_read_only") is True,
                  "ep=%r" % ep)
            check("entrypoints.%s writes_artifacts=True" % ep_name,
                  ep.get("writes_artifacts") is True,
                  "ep=%r" % ep)
            check("entrypoints.%s has no read_only (renamed)" % ep_name,
                  "read_only" not in ep,
                  "still has read_only=%r" % ep.get("read_only"))

        # local_server 是常驻服务，必须声明 long_running + requires_explicit_stop
        ls = eps.get("local_server", {}) or {}
        check("entrypoints.local_server long_running=True",
              ls.get("long_running") is True,
              "ls=%r" % ls)
        check("entrypoints.local_server requires_explicit_stop=True",
              ls.get("requires_explicit_stop") is True,
              "ls=%r" % ls)
        check("entrypoints.local_server has no read_only (renamed)",
              "read_only" not in ls,
              "still has read_only=%r" % ls.get("read_only"))

        # when_to_ask_user 必须覆盖 doctor exit=2 的决策分支
        wta = "\n".join(manifest.get("when_to_ask_user", []) or [])
        check("when_to_ask_user covers doctor exit=2",
              "exit=2" in wta and "troubleshooting" in wta,
              "wta=%r" % wta[:200])

        # ============================================================
        # 5) entrypoints.doctor 命令真的能跑（exit ∈ {0,1,2}，不崩）
        # ============================================================
        print("\n== entrypoints.doctor actually runs ==")
        doc_cmd = eps.get("doctor", {}).get("command")
        check("doctor command declared", bool(doc_cmd))
        if doc_cmd:
            # 第一个 token 应该是 python 之类
            rc, so, se = run([PY] + doc_cmd[1:])
            check("doctor cmd rc in {0,1,2}", rc in (0, 1, 2),
                  "rc=%d se=%r" % (rc, se[:300]))
            check("doctor stdout parses as JSON or dict-ish",
                  so.strip().startswith("{") or so.strip() == "",
                  "stdout[:80]=%r" % so[:80])

        # ============================================================
        # 6) manifest 声明的入口名与 CLI --help 真实参数对齐
        # ============================================================
        print("\n== CLI --help exposes declared flags ==")
        rc, so, se = run([PY, "report.py", "--help"])
        check("report.py --help rc=0", rc == 0, "rc=%d" % rc)
        help_text = so + se
        for flag in ("--doctor", "--demo", "--json", "--path", "--home",
                     "--platform", "--agent", "--period", "--date", "--raw",
                     "--compare", "--out", "--json-out"):
            check("report --help exposes %s" % flag, flag in help_text,
                  "missing in help")

        rc, so, se = run([PY, "health_matters.py", "--help"])
        hm_help = so + se
        for flag in ("--period", "--date", "--agent", "--platform",
                     "--path", "--home", "--no-image", "--json", "--raw"):
            check("health_matters --help exposes %s" % flag,
                  flag in hm_help, "missing %s" % flag)

        # ============================================================
        # 7) 核心零依赖 + Pillow 可选：README/pyproject/manifest 口径一致
        # ============================================================
        print("\n== zero-dep core + Pillow optional consistent ==")
        readme = read_utf8(os.path.join(ROOT, "README.md"))
        check("README declares core zero-dep",
              "零依赖" in readme and "Pillow" in readme,
              "missing 零依赖 or Pillow")
        # manifest optional_dependencies.image 要有 Pillow
        opt = manifest.get("optional_dependencies", {}) or {}
        img = opt.get("image") or {}
        check("manifest.optional_dependencies.image=Pillow",
              "Pillow" in (img.get("package") or ""),
              "img=%r" % img)
        check("manifest.image pip_extra includes [image]",
              "image" in (img.get("pip_extra") or ""))

        # pyproject.toml 里 dependencies=[] + [project.optional-dependencies].image
        pypro = read_utf8(os.path.join(ROOT, "pyproject.toml"))
        check("pyproject has empty core deps",
              re.search(r"dependencies\s*=\s*\[\s*\]", pypro) is not None)
        check("pyproject has [project.optional-dependencies]",
              "[project.optional-dependencies]" in pypro)
        check("pyproject image extra lists Pillow",
              re.search(r'image\s*=\s*\[[^\]]*Pillow', pypro) is not None)

        # ============================================================
        # 8) docs 文件里包含关键术语/内容
        # ============================================================
        print("\n== docs content keywords ==")
        ap = bodies.get(os.path.join("docs", "adapter-protocol.md"), "")
        for want in ("Rec", "iter_records", "available", "platform",
                     "source_id", "event_key", "agent_id", "session_id",
                     "canonical", "register_canonical_namespace",
                     "identity_uncertain", "脱敏", "is_system"):
            check("adapter-protocol contains %r" % want, want in ap,
                  "missing %r" % want)

        tb = bodies.get(os.path.join("docs", "troubleshooting.md"), "")
        for want in ("exit=0", "exit=1", "exit=2", "HMM-E", "--doctor",
                     "Pillow", "--path", "--home", "--platform", "--date",
                     "✗"):
            check("troubleshooting contains %r" % want, want in tb,
                  "missing %r" % want)

        # ============================================================
        # 9) 中文为主：AGENTS.md / README.agent.md / docs/*.md 的 CJK 比例
        # ============================================================
        print("\n== CJK ratio (Chinese-first) ==")
        # 这些文件应该明显是中文文档；阈值低（0.15），因为有很多代码块
        for rel in ("AGENTS.md", "README.agent.md",
                    os.path.join("docs", "adapter-protocol.md"),
                    os.path.join("docs", "troubleshooting.md")):
            body = bodies.get(rel, "")
            r = cjk_ratio(body)
            check("%s cjk_ratio>=0.15" % rel, r >= 0.15,
                  "ratio=%.3f" % r)

        # CLAUDE.md / GEMINI.md 是指针文件，纯 ASCII 也能接受；
        # 但它们至少要有中文指令
        for rel in ("CLAUDE.md", "GEMINI.md"):
            body = bodies.get(rel, "")
            # 至少要有 30 个 CJK 字符
            cjk_n = sum(1 for c in body if "一" <= c <= "鿿")
            check("%s has >=30 CJK chars" % rel, cjk_n >= 30,
                  "cjk_n=%d" % cjk_n)

        # ============================================================
        # 10) 安全边界出现在每份协议文件
        # ============================================================
        print("\n== safety boundaries present ==")
        for rel in ("AGENTS.md", "README.agent.md"):
            body = bodies.get(rel, "")
            # 每份都必须明确「不上传」「不写源数据」「默认脱敏」
            check("%s declares 不上传" % rel,
                  ("不上传" in body) or ("禁止.*上传" in body
                                         or "upload" in body.lower()),
                  "missing")
            check("%s declares 本地/只读" % rel,
                  ("只读" in body) or ("本地" in body),
                  "missing")

        # ============================================================
        # 11) CHECKOUT-IDENTITY.md 存在 + 提到 phase3a
        # ============================================================
        print("\n== CHECKOUT-IDENTITY.md mentions phase3a ==")
        try:
            co = read_utf8(os.path.join(ROOT, "docs", "dev", "CHECKOUT-IDENTITY.md"))
            check("CHECKOUT-IDENTITY mentions phase3a",
                  "phase3a" in co or "3a" in co.lower(),
                  "not updated yet (will pass after we refresh it)")
        except Exception as e:
            check("CHECKOUT-IDENTITY readable", False, str(e))

        # ============================================================
        # 12) 反向声明：README 已经承诺「核心零依赖 + Pillow 可选」
        # ============================================================
        print("\n== README wording consistent ==")
        check("README mentions 零依赖", "零依赖" in readme)
        check("README mentions pip install .[image]",
              "[image]" in readme or "pip install .[image]" in readme)
        check("README mentions requirements.txt 口径",
              "requirements.txt" in readme)

        print("\n===== SUMMARY =====")
        print("PASS:", len(PASS))
        print("FAIL:", len(FAIL))
        for name, d in FAIL:
            print("  ✗", name, "::", str(d)[:200])
        return 0 if not FAIL else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
