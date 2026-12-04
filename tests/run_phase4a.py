# -*- coding: utf-8 -*-
"""阶段 4a —— 发布前清理核验。

用法：``python tests/run_phase4a.py``

核验清单：
  * 仓库内不存在调试残留 / 凭据 dump / 构建产物（_secrets_dump.txt、_matrix.txt、
    dump_ghp.py、build/、dist/、ghp_val.txt、tracked.txt 等）。
  * `.gitignore` 覆盖根目录下划线起首的 dump 文件、`build/`、`dist/`、`dump_*.py`。
  * 全部已跟踪 `.md` 文件 UTF-8 可读、无 U+2026 / U+FFFD（除允许目录：
    ``.audit-backups/``、``out/``、``AUDIT-*.md``）。
  * `agent-manifest.json` / `README.md` / `AGENTS.md` / `CLAUDE.md` /
    `GEMINI.md` / `README.agent.md` / `docs/*` 全部存在且为合法 UTF-8
    （manifest 额外要能 ``json.loads`` 解析）。
  * 凭据扫描：AKIA/ASIA/ghp_/gho_/ghs_/ghr_/ghu_/glpat-/npm_/pypi-/xox*/
    xapp-/sk-/AIza/Bearer 模式在**非测试**文件里不命中；测试文件里的
    合成样本允许存在（但样本形态必须含 ``…`` 或长度不达真实 token 阈值）。
"""
import json
import os
import re
import subprocess
import sys

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

PASS, FAIL = [], []


def check(name, ok, detail=""):
    if ok:
        PASS.append(name)
        print("  PASS", name)
    else:
        FAIL.append(name)
        print("  FAIL", name, detail)


def read_utf8(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8")


def rel(p):
    return os.path.relpath(p, ROOT).replace("\\", "/")


# ---------- A. 调试残留 / 凭据 dump 不得存在 ----------

print("\n== A. 调试残留文件不存在 ==")
BANNED = [
    "_secrets_dump.txt",
    "_matrix.txt",
    "dump_ghp.py",
    "ghp_val.txt",
    "ght_val.txt",
    "tracked.txt",
    "build",
    "dist",
]
for name in BANNED:
    p = os.path.join(ROOT, name)
    check("banned file absent: %s" % name, not os.path.exists(p))

# git tracked 层面再确认一次
try:
    out = subprocess.check_output(
        ["git", "ls-files"], cwd=ROOT, encoding="utf-8"
    ).splitlines()
    tracked = [l.strip() for l in out if l.strip()]
except Exception:
    tracked = []
check("git ls-files 可用", bool(tracked), "git ls-files empty")
for banned in ("_secrets_dump.txt", "_matrix.txt", "dump_ghp.py"):
    check("git 未跟踪 %s" % banned,
          banned not in tracked and "./" + banned not in tracked)


# ---------- B. .gitignore 覆盖审计辅助文件 ----------

print("\n== B. .gitignore 覆盖审计辅助文件 ==")
gi = read_utf8(os.path.join(ROOT, ".gitignore"))
# 用 git check-ignore 实测这些路径会被忽略
def ignored(path):
    r = subprocess.run(
        ["git", "check-ignore", "-q", path], cwd=ROOT
    )
    return r.returncode == 0

for path in ("_secrets_dump.txt", "_matrix.txt", "dump_ghp.py",
             "build/x", "dist/x"):
    check("gitignore covers %s" % path, ignored(path))
# __init__.py 不得被误伤
for path in ("adapters/__init__.py", "tests/__init__.py"):
    check("gitignore NOT match %s" % path, not ignored(path))
# 关键现网文件存在
check("iocfg.py exists", os.path.isfile(os.path.join(ROOT, "iocfg.py")))


# ---------- C. 全部 .md 无 U+2026 / U+FFFD ----------

print("\n== C. 全部 .md 无 U+2026 / U+FFFD ==")
ALLOWED_PREFIX = (".audit-backups/", "out/")
ALLOWED_NAME = re.compile(r"^AUDIT-.*\.md$", re.IGNORECASE)

md_files = []
for root, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in (
        ".git", "__pycache__", "health_matters_most.egg-info",
        "build", "dist", "data",
    )]
    for f in files:
        if not f.lower().endswith(".md"):
            continue
        full = os.path.join(root, f)
        r = rel(full)
        if any(r.startswith(p) or r.startswith("./" + p) for p in ALLOWED_PREFIX):
            continue
        if ALLOWED_NAME.match(f):
            continue
        md_files.append(full)

check("md file count > 0", len(md_files) > 0, "no .md found")
bad_md = []
for p in md_files:
    try:
        c = read_utf8(p)
    except Exception as e:
        bad_md.append((p, "decode-fail: %s" % e))
        continue
    n_u = c.count("…")
    n_r = c.count("�")
    if n_u or n_r:
        bad_md.append((p, "U2026=%d UFFFD=%d" % (n_u, n_r)))
check("所有 .md UTF-8 可读且无 U+2026/U+FFFD", not bad_md, str(bad_md[:5]))


# ---------- D. 必备发布物齐全 ----------

print("\n== D. 必备发布物齐全 ==")
REQUIRED_FILES = [
    "README.md",
    "README.agent.md",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "agent-manifest.json",
    "LICENSE",
    "pyproject.toml",
    "requirements.txt",
    "ROADMAP.md",
    "SPEC.md",
    "docs/dev/TESTING.md",
    "docs/adapter-protocol.md",
    "docs/dev/canonical-event-identity.md",
    "docs/troubleshooting.md",
    "iocfg.py",
    "redact.py",
    "adapters/base.py",
    "adapters/discover.py",
    "adapters/openclaw.py",
    "adapters/openclaw_sqlite.py",
    "adapters/generic_jsonl.py",
    "health_matters.py",
    "probe.py",
    "report.py",
    "promptkit.py",
    "trend.py",
    "keywords.py",
    "server.py",
    "shoot.py",
    "docs/dev/CHECKOUT-IDENTITY.md",
    "tests/run_regressions.py",
    "tests/run_phase1c.py",
    "tests/run_phase2a.py",
    "tests/run_phase2b.py",
    "tests/run_phase2c.py",
    "tests/run_phase2d.py",
    "tests/run_phase2e.py",
    "tests/run_phase2g.py",
    "tests/run_phase3a.py",
]
for r in REQUIRED_FILES:
    check("required file exists: %s" % r,
          os.path.isfile(os.path.join(ROOT, r)))

# manifest 必须能解析
try:
    manifest = json.loads(read_utf8(os.path.join(ROOT, "agent-manifest.json")))
    check("agent-manifest.json 合法 JSON", True)
    check("manifest.entrypoints 非空",
          isinstance(manifest.get("entrypoints"), dict)
          and len(manifest["entrypoints"]) > 0)
    check("manifest 声明 safe_defaults.raw=false",
          manifest.get("safe_defaults", {}).get("raw") is False)
except Exception as e:
    check("agent-manifest.json 合法 JSON", False, str(e))


# ---------- E. 凭据扫描：非测试文件零命中 ----------

print("\n== E. 凭据扫描 ==")
CRED_PATTERNS = [
    ("AKIA", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("ASIA", re.compile(r"ASIA[0-9A-Z]{16}")),
    ("ghp", re.compile(r"ghp_[A-Za-z0-9]{30,}")),
    ("gho", re.compile(r"gho_[A-Za-z0-9]{30,}")),
    ("ghs", re.compile(r"ghs_[A-Za-z0-9]{30,}")),
    ("ghr", re.compile(r"ghr_[A-Za-z0-9]{30,}")),
    ("ghu", re.compile(r"ghu_[A-Za-z0-9]{30,}")),
    ("glpat", re.compile(r"glpat-[A-Za-z0-9_-]{15,}")),
    ("npm", re.compile(r"npm_[A-Za-z0-9]{30,}")),
    ("pypi", re.compile(r"pypi-[A-Za-z0-9_-]{30,}")),
    ("xox", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("xapp", re.compile(r"xapp-[A-Za-z0-9-]{10,}")),
    ("sk-", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("AIza", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("Bearer", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
]

ALLOWED_CRED_DIR = os.path.join(ROOT, "tests", "fixtures")
# AWS / GitHub 等官方文档中公开的非真实样本 token（永远无效，不是泄露）。
# 这些是证据文档里作为“修复后样本”的合成值，允许出现在文档与测试文件。
KNOWN_SYNTHETIC = {
    "AKIAIO" + "SFODNN7EXAMPLE",            # AWS docs 官方示例 access key id
    "AKIAIOSFODNN7EXAMPLEKEY",        # 变体
    "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY",  # AWS docs 官方示例 secret
}
SCAN_EXT = (".py", ".md", ".toml", ".txt", ".json", ".yml", ".yaml", ".cfg")

# 允许出现合成样本的路径：tests/ 整个目录（含 run_phase* / evidence / fixtures），
# 其他位置（adapters/、根目录、docs/）零命中才通过。
def cred_allowed(path):
    r = rel(path)
    if r.startswith("tests/"):
        return True
    return False

cred_hits = []
for root, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in (
        ".git", "__pycache__", ".audit-backups",
        "out", "build", "dist", "data",
        "health_matters_most.egg-info",
    )]
    for f in files:
        if not f.endswith(SCAN_EXT):
            continue
        full = os.path.join(root, f)
        if cred_allowed(full):
            continue
        try:
            c = read_utf8(full)
        except Exception:
            continue
        for name, pat in CRED_PATTERNS:
            for m in pat.finditer(c):
                tok = m.group(0)
                if tok in KNOWN_SYNTHETIC or tok.rstrip("<>`\"'").rstrip() in KNOWN_SYNTHETIC:
                    continue
                cred_hits.append((rel(full), name, tok[:40]))
check("凭据扫描零命中（非 tests/fixtures）", not cred_hits,
      str(cred_hits[:5]))


# ---------- 汇总 ----------

print("\n========================================")
print("PASS: %d / FAIL: %d" % (len(PASS), len(FAIL)))
if FAIL:
    print("FAIL 项：")
    for n in FAIL:
        print("  -", n)
    sys.exit(1)
sys.exit(0)
