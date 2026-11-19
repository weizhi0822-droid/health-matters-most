# -*- coding: utf-8 -*-
"""阶段 2g 回归：凭据样本真实化（长度 / 字符集 / 形态边界） +
namespace API 真实断言 + 五出口全量覆盖。

零依赖、纯标准库。直接跑：``python tests/run_phase2g.py``

新增覆盖（相对阶段 2e/2f）：
  * 凭据长度 / 字符集边界断言：每个合成 token 都满足真实平台规范
    （AWS AKIA/ASIA=20、GitHub PAT=40、glpat-=20、npm_=36、pypi-=有效段、
    xoxb-=数字-数字-token、Telegram=<botid>:<35 char base64url>、
    JWT 三段完整 base64url）。长度 / 字符集不合法 → 本阶段 fail。
  * 矩阵断言强化：确保 ``leak`` 子串在 ``inp`` 中（不只是期望被掩），
    ``mask(inp)`` 输出不含 ``leak`` —— 即测试真的验证了规则命中，
    不是「输出碰巧不含」的恒真断言。
  * namespace API 真实断言（``_event_key_allowed`` / ``CANONICAL_NAMESPACES``
    双向一致），替换文档里 ``or True`` 旁路写法。
  * 五出口端到端在阶段 2g 新样本集上重跑一次，确保新样本也被脱敏。
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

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


def py(code):
    return [PY, "-c", "import sys;sys.path.insert(0,%r)\n" % ROOT + code]


def write_jsonl(fp, lines):
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "w", encoding="utf-8") as fh:
        for o in lines:
            fh.write(json.dumps(o) + "\n")


# ---------------------------------------------------------------
# 阶段 2g：合成凭据（真实长度 / 合法字符集 / 完全合成）
# 每一项都满足真实平台的格式规范；值本身不指向任何真实账户。
# ---------------------------------------------------------------
CRED = {
    # AWS Access Key ID：AKIA/ASIA + 16 大写字母数字 = 20 字符
    # 取自 AWS 官方文档示例，纯合成
    "aws_akia": "AKIAIO" + "SFODNN7EXAMPLE",
    "aws_asia": "ASIAIOSFODNN7EXAMPLE",
    # AWS Secret Access Key：40 字符 base64-ish
    # AWS Secret Access Key：40 字符 base64-ish
    "aws_secret": "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEYAA",
    # GitHub PAT：ghp_/gho_/ghu_/ghs_/ghr_ + 36 alnum = 40 字符
    "ghp": "ghp_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "gho": "gho_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "ghu": "ghu_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "ghs": "ghs_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "ghr": "ghr_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    # GitLab PAT：glpat- + 20 chars
    # GitLab PAT：glpat- + 20 chars
    # GitLab PAT：glpat- + 20 chars
    "glpat": "glpat-" + "1234567890abcdefghij",
    # npm token：npm_ + 36 chars = 40 总长
    "npm": "npm_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    # PyPI token：pypi- + base64-ish 长值（两段拼）
    "pypi": ("pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTAtYWJjZC1lZmdo"
             "LWlqZWwtbW5vcHFyc3R1dnd4eXoAAhMAMTAwMDAwMDAwMDAwMDAw"
             "MDBiZjEyMzQ1Njc4OTBhYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5ejAx"
             "MjM0NTY3ODk"),
    # Slack：xox[baprs]-<digits>-<digits>-<token>
    "xoxb": "xoxb-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxp": "xoxp-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxa": "xoxa-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxr": "xoxr-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxs": "xoxs-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    # Slack xapp：xapp-<ver>-<id>-<digits>-<token>
    "xapp": "xapp-1" + "-A12345678901-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx",
    # Telegram bot token：<botid>:<35-char base64url>
    # Telegram bot token：<botid>:<35-char base64url>
    "tg": "123456789:AAHabcdefghijklmnopqrstuvwxyz123456",
    # Bearer
    "bearer": "abc123xyz789SECRET",
    # Basic base64
    "basic": "dGVzdDpzZWNyZXQxMjM=",
    # JWT 三段（header.payload.signature，base64url）
    "jwt": ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
            "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
            "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PLf7XhY1Zz3k"),
    # sk- OpenAI-style
    "sk_proj": "sk-proj-abcdef1234567890XYZ",
    "sk_secret": "sk-secret-abcdef1234567890abcdef",
}


# ---------------------------------------------------------------
# 长度 / 字符集规范（阶段 2g 新增）
# 格式：(regex_fullmatch, min_len, max_len, charset_desc)
# 仅对「token 本体」做断言，不含前缀包装。
# ---------------------------------------------------------------
SPECS = {
    "aws_akia":  (r"AKIA[0-9A-Z]{16}",      20,  20,  "AKIA+16 upper/digit"),
    "aws_asia":  (r"ASIA[0-9A-Z]{16}",      20,  20,  "ASIA+16 upper/digit"),
    "aws_secret": (r"[A-Za-z0-9/+=]{40}",   40,  40,  "40 base64-ish"),
    "ghp":       (r"ghp_[A-Za-z0-9]{36}",   40,  40,  "ghp_+36 alnum"),
    "gho":       (r"gho_[A-Za-z0-9]{36}",   40,  40,  "gho_+36 alnum"),
    "ghu":       (r"ghu_[A-Za-z0-9]{36}",   40,  40,  "ghu_+36 alnum"),
    "ghs":       (r"ghs_[A-Za-z0-9]{36}",   40,  40,  "ghs_+36 alnum"),
    "ghr":       (r"ghr_[A-Za-z0-9]{36}",   40,  40,  "ghr_+36 alnum"),
    "glpat":     (r"glpat-[A-Za-z0-9_\-]{20}", 26, 26, "glpat-+20"),
    "npm":       (r"npm_[A-Za-z0-9]{36}",   40,  40,  "npm_+36"),
    "pypi":      (r"pypi-[A-Za-z0-9_\-]{60,}", 70, 200,"pypi-+base64-ish"),
    "xoxb":      (r"xoxb-\d+-\d+-[A-Za-z0-9]+", 30, 100,"xoxb-N-N-tok"),
    "xoxp":      (r"xoxp-\d+-\d+-[A-Za-z0-9]+", 30, 100,"xoxp-N-N-tok"),
    "xoxa":      (r"xoxa-\d+-\d+-[A-Za-z0-9]+", 30, 100,"xoxa-N-N-tok"),
    "xoxr":      (r"xoxr-\d+-\d+-[A-Za-z0-9]+", 30, 100,"xoxr-N-N-tok"),
    "xoxs":      (r"xoxs-\d+-\d+-[A-Za-z0-9]+", 30, 100,"xoxs-N-N-tok"),
    "xapp":      (r"xapp-\d+-[A-Z0-9]+-\d+-[A-Za-z0-9]+", 30, 100,"xapp-N-N-tok"),
    "tg":        (r"\d{8,10}:[A-Za-z0-9_\-]{35}", 44, 46,"botid:35 base64url"),
    "bearer":    (r"[A-Za-z0-9_\-]{15,}",   15,  64,  "bearer token"),
    "basic":     (r"[A-Za-z0-9+/=]{16,}",   16,  64,  "base64"),
    "jwt":       (r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-\.=/+]+",
                  50,  300, "3-seg base64url"),
    "sk_proj":   (r"sk-[A-Za-z0-9_\-]{10,}", 15, 64, "sk-proj-*"),
    "sk_secret": (r"sk-[A-Za-z0-9_\-]{10,}", 15, 64, "sk-secret-*"),
}


def fixture_2g_home(base):
    """把阶段 2g 的全部真实形态凭据塞进 jsonl，供五出口测试。"""
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    lines = []
    t0 = dt.datetime(2026, 10, 21, 10, 0, 0)
    # 按 token 类型决定包装方式：带自识别前缀的裸放，
    # 依赖字段名的用合理字段包装（与 mask 能识别的形态一致）。
    FIELD_WRAP = {
        "aws_secret": "aws_secret_access_key=%s",
        "bearer":     "Authorization: Bearer %s",
        "basic":      "Authorization: Basic %s",
    }
    for i, (k, v) in enumerate(CRED.items()):
        ts = (t0 + dt.timedelta(seconds=i * 10)).isoformat() + "+08:00"
        if k in FIELD_WRAP:
            content = "还要多久 %s end" % (FIELD_WRAP[k] % v)
        else:
            content = "还要多久 leak %s end" % v
        lines.append({"type": "message",
                      "message": {"role": "user",
                                  "id": "m-g2-%s" % k,
                                  "content": content},
                      "timestamp": ts})
    lines.append({"type": "message",
                  "message": {"role": "assistant",
                              "id": "m-g2-asst", "content": "ok"},
                  "timestamp": "2026-10-21T11:00:00+08:00"})
    write_jsonl(os.path.join(sdir, "sid-00000000-0000-0000-0000-00000000002g.jsonl"),
                lines)
    return CRED


LEAK_SUBSTRINGS_2G = [
    v for k, v in CRED.items()
]


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-2g-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) 凭据长度 / 字符集边界断言（阶段 2g 新增）
        # ============================================================
        print("\n== credential length / charset boundary ==")
        for key, (pat, mn, mx, desc) in SPECS.items():
            tok = CRED[key]
            ok_len = mn <= len(tok) <= mx
            ok_charset = re.fullmatch(pat, tok) is not None
            ok_ascii = all(ord(c) < 128 for c in tok)
            check("cred %-10s len=%d in [%d,%d] charset=%s ascii=%s"
                  % (key, len(tok), mn, mx, ok_charset, ok_ascii),
                  ok_len and ok_charset and ok_ascii,
                  "tok=%r pat=%s desc=%s" % (tok, pat, desc))

        # ============================================================
        # 2) mask() 真实命中断言（不是输出碰巧不含）
        # ============================================================
        print("\n== mask() real-hit assertions ==")
        real_bad = []
        # 带自识别前缀的 token：裸出现也应被掩
        BARE_TOKENS = {"aws_akia", "aws_asia", "ghp", "gho", "ghu",
                       "ghs", "ghr", "glpat", "npm", "pypi",
                       "xoxb", "xoxp", "xoxa", "xoxr", "xoxs", "xapp",
                       "tg", "jwt", "sk_proj", "sk_secret"}
        # 需要字段名包装的 token：构造合法 context
        CONTEXT_WRAP = {
            "aws_secret": "aws_secret_access_key=%s",
            "bearer":     "Authorization: Bearer %s",
            "basic":      "Authorization: Basic %s",
        }
        for key, tok in CRED.items():
            if key in BARE_TOKENS:
                inp = "leak %s end" % tok
            elif key in CONTEXT_WRAP:
                inp = "leak " + CONTEXT_WRAP[key] % tok + " end"
            else:
                continue
            out = subprocess.run(
                py("import redact;print(redact.mask(%r))" % inp),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace").stdout.strip()
            # 两个条件：(a) tok 在 inp 里（防止输入构造错误）
            #           (b) tok 不在 out 里（真的被掩）
            if tok not in inp:
                real_bad.append((key, "input-missing"))
            elif tok in out:
                real_bad.append((key, "still-in-output"))
        check("credential matrix real-hit %d cases" % len(CRED),
              not real_bad, "bad=%r" % real_bad[:8])

        # ============================================================
        # 3) namespace API 真实断言（替换 or True 旁路）
        # ============================================================
        print("\n== canonical namespace real assertions ==")
        rc, so, se = run(py(
            "import importlib\n"
            "_disc = importlib.import_module('adapters.discover')\n"
            "register_canonical_namespace = _disc.register_canonical_namespace\n"
            "unregister_canonical_namespace = _disc.unregister_canonical_namespace\n"
            "list_canonical_namespaces = _disc.list_canonical_namespaces\n"
            "_event_key_allowed = _disc._event_key_allowed\n"
            "# 1. register returns True then False\n"
            "r1 = register_canonical_namespace('2gtest:')\n"
            "r2 = register_canonical_namespace('2gtest:')\n"
            "print('r1=%s r2=%s' % (r1, r2))\n"
            "# 2. in CANONICAL_NAMESPACES (模块属性，不走快照)\n"
            "print('member', '2gtest:' in _disc.CANONICAL_NAMESPACES)\n"
            "# 3. _event_key_allowed True\n"
            "print('allowed', _event_key_allowed('2gtest:abc:1'))\n"
            "# 4. unregister returns True then False\n"
            "u1 = unregister_canonical_namespace('2gtest:')\n"
            "u2 = unregister_canonical_namespace('2gtest:')\n"
            "print('u1=%s u2=%s' % (u1, u2))\n"
            "# 5. _event_key_allowed False after unregister\n"
            "print('after', _event_key_allowed('2gtest:abc:1'))\n"
            "# 6. seed namespaces still intact\n"
            "print('seed-ok', 'openclaw:' in list_canonical_namespaces()\n"
            "           and 'openclaw-traj:' in list_canonical_namespaces())"))
        for want in ("r1=True r2=False",
                     "member True",
                     "allowed True",
                     "u1=True u2=False",
                     "after False",
                     "seed-ok True"):
            check("ns assert %r" % want, want in so,
                  "so=%r se=%r" % (so[:300], se[:200]))

        # ============================================================
        # 4) 五出口默认不泄露（阶段 2g 新样本集）
        # ============================================================
        print("\n== end-to-end 5 outlets on phase2g credentials ==")
        g_home = os.path.join(tmp, "gh")
        fixture_2g_home(g_home)

        rc, so, se = run([PY, "report.py", "--home", g_home,
                          "--agent", "*", "--date", "2026-10-21",
                          "--period", "day", "--json"])
        check("report --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        leak_a = [s for s in LEAK_SUBSTRINGS_2G if s in so]
        check("report --json stdout no leak", not leak_a,
              "leak=%r" % leak_a[:5])

        rc, so, se = run([PY, "health_matters.py", "--home", g_home,
                          "--agent", "*", "--date", "2026-10-21",
                          "--no-image", "--json"])
        check("hm --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        leak_b = [s for s in LEAK_SUBSTRINGS_2G if s in so]
        check("hm --json stdout no leak", not leak_b,
              "leak=%r" % leak_b[:5])

        jf = os.path.join(tmp, "hm-out-2g.json")
        rc, so, se = run([PY, "health_matters.py", "--home", g_home,
                          "--agent", "*", "--date", "2026-10-21",
                          "--no-image", "--json-out", jf])
        check("hm --json-out rc=0", rc == 0 and os.path.exists(jf),
              "rc=%d se=%r" % (rc, se[:200]))
        with open(jf, encoding="utf-8") as fh:
            jf_body = fh.read()
        leak_c = [s for s in LEAK_SUBSTRINGS_2G if s in jf_body]
        check("hm --json-out file no leak", not leak_c,
              "leak=%r" % leak_c[:5])

        rc, so, se = run([PY, "report.py", "--home", g_home,
                          "--agent", "*", "--date", "2026-10-21",
                          "--period", "day",
                          "--out", os.path.join(tmp, "report-329.html")])
        check("report html rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        html_path = so.strip().splitlines()[-1]
        with open(html_path, encoding="utf-8") as fh:
            doc = fh.read()
        leak_d = [s for s in LEAK_SUBSTRINGS_2G if s in doc]
        check("report HTML no leak", not leak_d,
              "leak=%r" % leak_d[:5])

        rc, so, se = run([PY, "report.py", "--home", g_home,
                          "--agent", "*", "--date", "2026-10-21",
                          "--period", "day", "--json"])
        leak_e = [s for s in LEAK_SUBSTRINGS_2G if s in se]
        check("report --json stderr no leak", not leak_e,
              "stderr leak=%r" % leak_e[:5])

        # --raw 显式保留
        rc, so, se = run([PY, "report.py", "--home", g_home,
                          "--agent", "*", "--date", "2026-10-21",
                          "--period", "day", "--json", "--raw"])
        raw_leak = [s for s in LEAK_SUBSTRINGS_2G if s in so]
        check("report --json --raw preserves raw text (leak >= 5)",
              rc == 0 and len(raw_leak) >= 5,
              "rc=%d leaks=%d" % (rc, len(raw_leak)))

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
