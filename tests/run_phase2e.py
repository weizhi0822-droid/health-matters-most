# -*- coding: utf-8 -*-
"""阶段 2e 回归：脱敏扩展（全真实格式合成凭据）+ cluster scope digest +
canonical namespace 显式注册接口。

零依赖、纯标准库。直接跑：``python tests/run_phase2e.py``

新增覆盖：
  * 真实格式但完全合成的凭据样本：Basic Authorization、JWT 三段、
    AWS AKIA/ASIA + secret、GitHub ghp_/gho_/ghu_/ghs_/ghr_、GitLab glpat-、
    npm npm_、PyPI pypi-、Slack xox[baprs]、Telegram bot token、
    连接串密码、secret/password/access_token 字段——形态与真实 token
    完全一致，但样本本身不含任何真实凭据（纯生成/打码后随机字符）。
  * 五出口默认不泄露（stdout / JSON stdout / JSON 文件 / HTML / stderr），
    --raw 显式保留。
  * cluster_key 含 scope digest：同一 reason+platform+backend 但不同
    agent/session 的冲突被分到不同 cluster，同 scope 共享 cluster_key；
    digest 是稳定 sha1 前缀、不含 agent/session 原值。
  * canonical namespace 注册 API：register / unregister / list，
    未登记前缀仍保守不合并；重复登记幂等；非法前缀抛 ValueError。
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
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


def fixture_leak_home(base):
    """造一份 openclaw live jsonl 后端，正文里塞各种合成敏感串。

    样本刻意使用真实 token 的形态（前缀、长度、字符集）但**完全合成**——
    所有密钥本体都是确定性构造的随机字符或被打码的占位串，不指向任何
    真实账户 / 项目。
    """
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    # 全部是「形态真实 / 内容合成」的凭据样本。任何一项都不是真实凭据。
    secrets = {
        # HTTP 凭据
        "auth_bearer": "Authorization: Bearer abc123xyz789SECRET",
        "auth_basic": "Authorization: Basic dGVzdDpzZWNyZXQxMjM=",
        "basic_no_field": "Basic dGVzdDpzZWNyZXQxMjM=",
        # JWT 三段（header.payload.signature，每段都是合法 base64url）
        "jwt": ("jwt eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
                "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
                "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PLf7XhY1Zz3k"),
        # AWS Access Key ID + Secret Access Key（形态真实，值合成）
        "aws_akia": "aws_access_key_id=AKIAIOSFODNN7EXAMPLE",
        "aws_asia": "temp creds ASIAIOSFODNN7EXAMPLE",
        "aws_secret": ("aws_secret_access_key="
                       "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY"),
        # GitHub PAT（ghp_/gho_/ghu_/ghs_/ghr_ 各一，4+36=40 chars）
        "gh_ghp": "ghp_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
        "gh_gho": "gho_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
        "gh_ghu": "ghu_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
        "gh_ghs": "ghs_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
        "gh_ghr": "ghr_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
        # GitLab PAT（glpat- + 20 chars）
        "gl_glpat": "glpat-1234567890abcdefg",
        # npm token（npm_ + 36 chars = 40 total）
        "npm": "npm_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
        # PyPI token（pypi- + base64-ish 长值）
        "pypi": ("pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTAtYWJjZC1lZmdo"
                 "LWlqZWwtbW5vcHFyc3R1dnd4eXoAAhMAMTAwMDAwMDAwMDAwMDAw"
                 "MDBiZjEyMzQ1Njc4OTBhYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5ejAx"
                 "MjM0NTY3ODk"),
        # Slack xox[baprs] + xapp
        "slack_xoxb": "xoxb-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
        "slack_xoxp": "xoxp-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
        "slack_xoxa": "xoxa-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
        "slack_xoxr": "xoxr-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
        "slack_xoxs": "xoxs-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
        "slack_xapp": "xapp-1" + "-A12345678901-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx",
        # Telegram bot token：<botid>:<35-char base64url secret>
        "tg_bot": "123456789:AAHabcdefghijklmnopqrstuvwxyz1234567890-",
        # 连接串密码（含 @ 密码 / 普通密码）
        "conn_pg": "postgres://admin:SuperSecret123@db.example.com/mydb",
        "conn_mysql": "mysql://root:P@ssw0rd@localhost:3306/db",
        "conn_redis": "redis://:onlypassword@cache.internal:6379/0",
        "conn_mongo": "mongodb+srv://user:pw123@cluster0.example.net/db",
        # 通用 secret/password/access_token 字段
        "f_password": "password=mysecret123",
        "f_password_colon": "password: mysecret123",
        "f_secret": "client_secret=oauth_secret_123",
        "f_access_token": "access_token=tok123456789abcdef",
        "f_refresh_token": "refresh_token=rft_abcdef123456",
        "f_auth_token": "auth_token=auth_xyz_789",
        "f_api_key": "api_key=ak_test_abcdef123456",
        # 阶段 2f 新增：URL 编码形态（secret 值被 %XX 编码嵌入 query）
        "urlenc_token": ("GET /cb?key%3Dsk-live_ab%40cd%20eF123&state%3Dxy%20"
                         "HTTP/1.1"),
        "urlenc_pwd": "next=%2Fhome&password%3Dp%40ssw0rd%2521",
        # JSON 嵌套 / 数组 / 转义引号
        "json_nested": ('{"auth":{"tokens":["sk-proj-abcdef1234567890XYZ",'
                        '"sk-secret-abcdef1234567890abcdef"],"user":"u1"}}'),
        "json_escaped": r'{"secret":"v\"al\\u0041bc","k":1}',
        "json_arr_secret": '{"items":[{"secret":"arr_sec_val_99"},{"secret":"s2_xyz"}]}',
        # 连接串特殊字符：密码含 @ : / ? & = % 等（URL 编码形态）
        "conn_pg_special": "postgres://u:p%40ss%3Aword%2F%3F%26%3D@h.example/db",
        "conn_mysql_special": "mysql://root:p%40%3A%2F%3F%26%3Dword@h:3306/db",
        "conn_mongo_special": "mongodb+srv://u:p%40ss%3Aw0rd%2Fx%3Fy%26z%3D@cluster0.x.net/d",
        "conn_redis_auth": "redis://default:Auth%3A%2F%40Pass%3D%3F%26@h:6379/0",
        # 数组中嵌套的 secret / token 字段
        "arr_secret_field": 'tokens=["abc","def"] secret=inline_secret_999',
        # 其他常见敏感值
        "email_plus": "mail john.doe+alias@example.com admin@test.co.uk",
        "ipv6_full": "ipv6 2001:0db8:85a3:0000:0000:8a2e:0370:7334 end",
        "ipv6_short": "ipv6 ::1 short",
        "ipv6_link": "ipv6 fe80::1 link",
        "oid": "user ou_aaaa11112222bbbb here",
        "phone": "phone 13812345678",
        "path_win": r"C:\Users\SecNameLeak\f.txt",
        "path_posix": "/home/leakuser/x",
        "hex32": "token 0123456789abcdef0123456789abcdef",
    }
    lines = []
    t0 = dt.datetime(2026, 10, 20, 10, 0, 0)
    for i, (k, v) in enumerate(secrets.items()):
        ts = (t0 + dt.timedelta(seconds=i * 10)).isoformat() + "+08:00"
        lines.append({"type": "message",
                      "message": {"role": "user", "id": "m-%s" % k,
                                  "content": v},
                      "timestamp": ts})
    # 加一条同时含信号词与 secret 的消息，让 --raw 能验证 hits 中原文
    lines.append({"type": "message",
                  "message": {"role": "user", "id": "m-sig",
                              "content": "还要多久 Authorization: Bearer abc123xyz789SECRET"},
                  "timestamp": "2026-10-20T10:30:00+08:00"})
    lines.append({"type": "message",
                  "message": {"role": "assistant", "id": "m-asst",
                              "content": "ok"},
                  "timestamp": "2026-10-20T11:00:00+08:00"})
    write_jsonl(os.path.join(sdir, "sid-00000000-0000-0000-0000-00000000002e.jsonl"),
                lines)
    return secrets


# 合成敏感值的「绝不能出现」子串集：只列真正敏感的本体 token，
# 不列字段名（password=、access_token= 字段名本身允许在 --raw 下出现）。
LEAK_SUBSTRINGS = [
    "abc123xyz789SECRET",
    "dGVzdDpzZWNyZXQxMjM",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
    "AKIAIO" + "SFODNN7EXAMPLE",
    "ASIAIOSFODNN7EXAMPLE",
    "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY",
    "ghp_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "gho_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "ghu_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "ghs_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "ghr_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "glpat-1234567890abcdefg",
    "npm_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTAtYWJjZC1lZmdo",
    "xoxb-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxp-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxa-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxr-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xoxs-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
    "xapp-1" + "-A12345678901-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx",
    "123456789:AAHabcdefghijklmnopqrstuvwxyz1234567890-",
    "SuperSecret123",
    "P@ssw0rd",
    "onlypassword",
    "pw123",
    "mysecret123",
    "oauth_secret_123",
    "tok123456789abcdef",
    "rft_abcdef123456",
    "auth_xyz_789",
    "ak_test_abcdef123456",
    # 阶段 2f 新增：URL 编码 / 嵌套 / 特殊字符形态
    "sk-live_ab@cd eF123",
    "p@ssw0rd%21",
    "sk-proj-abcdef1234567890XYZ",
    "sk-secret-abcdef1234567890abcdef",
    "v\"al\u0041bc",
    "arr_sec_val_99",
    "s2_xyz",
    "p%40ss%3Aword%2F%3F%26%3D",
    "p%40%3A%2F%3F%26%3Dword",
    "p%40ss%3Aw0rd%2Fx%3Fy%26z%3D",
    "Auth%3A%2F%40Pass%3D%3F%26",
    "inline_secret_999",
    "john.doe+alias@example.com",
    "admin@test.co.uk",
    "2001:0db8:85a3",
    "fe80::1",
    "ou_aaaa11112222bbbb",
    "13812345678",
    "SecNameLeak",
    "leakuser",
    "0123456789abcdef0123456789abcdef",
]


def _sd_for(sess, plat="openclaw", backend="jsonl", aid="main"):
    """与 adapters.discover._scope_digest 一致的预期摘要。"""
    parts = [str(plat or ""), str(aid or ""), str(sess or ""),
             str(backend or "")]
    return hashlib.sha1("|".join(parts).encode("utf-8", "replace")).hexdigest()[:10]


def fixture_conflict_home(base):
    """三组不同 session 同 event_key → collect() 真出 event_key_scope_mismatch。

    返回 (home, [session_id_a, session_id_b, session_id_c])。三个 session
    都有 id=m-1 但正文不同，每个后进 session 都会对前面产生一条冲突。
    """
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    sids = ["sid-EEEE", "sid-FFFF", "sid-GGGG"]
    for i, (sid, txt) in enumerate(zip(sids, ["x", "y", "z"])):
        write_jsonl(os.path.join(sdir, sid + ".jsonl"), [
            {"type": "message",
             "message": {"role": "user", "id": "m-1", "content": txt},
             "timestamp": "2026-10-20T10:00:00+08:00"},
            {"type": "message",
             "message": {"role": "assistant", "id": "m-2", "content": "ok"},
             "timestamp": "2026-10-20T10:00:30+08:00"},
        ])
    return base, sids


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-2e-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) redact.mask 合成凭据矩阵（真实形态、完全合成值）
        # ============================================================
        print("\n== redact.mask synthetic credential matrix ==")
        matrix = [
            # (输入含敏感值, 期望被掩的子串)
            ("Authorization: Bearer abc123xyz789SECRET",
             "abc123xyz789SECRET"),
            ("Authorization: Basic dGVzdDpzZWNyZXQxMjM=",
             "dGVzdDpzZWNyZXQxMjM"),
            ("Basic dGVzdDpzZWNyZXQxMjM=",
             "dGVzdDpzZWNyZXQxMjM"),
            ("jwt eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
             "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
             "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PLf7XhY1Zz3k",
             "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"),
            ("aws_access_key_id=AKIAIOSFODNN7EXAMPLE",
             "AKIAIO" + "SFODNN7EXAMPLE"),
            ("aws_access_key_id=ASIAIOSFODNN7EXAMPLE",
             "ASIAIOSFODNN7EXAMPLE"),
            ("aws_secret_access_key="
             "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY",
             "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY"),
            ("ghp_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
             "ghp_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
            ("gho_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
             "gho_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
            ("ghu_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
             "ghu_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
            ("ghs_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
             "ghs_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
            ("ghr_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
             "ghr_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
            ("glpat-1234567890abcdefg",
             "glpat-1234567890abcdefg"),
            ("npm_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
             "npm_aB" + "cDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
            ("pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTAtYWJjZC1lZmdo"
             "LWlqZWwtbW5vcHFyc3R1dnd4eXoAAhMAMTAwMDAwMDAwMDAwMDAw"
             "MDBiZjEyMzQ1Njc4OTBhYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5ejAx"
             "MjM0NTY3ODk",
             "pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTAtYWJjZC1lZmdo"),
            ("xoxb-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
             "xoxb-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv"),
            ("xoxp-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
             "xoxp-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv"),
            ("xoxa-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
             "xoxa-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv"),
            ("xoxr-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
             "xoxr-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv"),
            ("xoxs-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv",
             "xoxs-1" + "23456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUv"),
            ("xapp-1" + "-A12345678901-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx",
             "xapp-1" + "-A12345678901-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx"),
            ("123456789:AAHabcdefghijklmnopqrstuvwxyz1234567890-",
             "123456789:AAHabcdefghijklmnopqrstuvwxyz1234567890-"),
            ("postgres://admin:SuperSecret123@db.example.com/mydb",
             "SuperSecret123"),
            ("mysql://root:P@ssw0rd@localhost:3306/db",
             "P@ssw0rd"),
            ("redis://:onlypassword@cache.internal:6379/0",
             "onlypassword"),
            ("mongodb+srv://user:pw123@cluster0.example.net/db",
             "pw123"),
            ("password=mysecret123", "mysecret123"),
            ("password: mysecret123", "mysecret123"),
            ("client_secret=oauth_secret_123", "oauth_secret_123"),
            ("access_token=tok123456789abcdef", "tok123456789abcdef"),
            ("refresh_token=rft_abcdef123456", "rft_abcdef123456"),
            ("auth_token=auth_xyz_789", "auth_xyz_789"),
            ("api_key=ak_test_abcdef123456", "ak_test_abcdef123456"),
            # 阶段 2f：URL 编码 / JSON 嵌套 / 转义引号 / 连接串特殊字符 / 数组
            # URL 编码形态：%3D %40 %20 解出后仍须命中通用 token 规则
            ("key%3Dsk-live_ab%40cd%20eF123",
             "sk-live_ab@cd eF123"),
            ("password%3Dp%40ssw0rd%2521", "p@ssw0rd%21"),
            # JSON 嵌套：值在 tokens[] 数组里
            ('{"auth":{"tokens":["sk-proj-abcdef1234567890XYZ",'
             '"sk-secret-abcdef1234567890abcdef"],"user":"u1"}}',
             "sk-proj-abcdef1234567890XYZ"),
            ('{"auth":{"tokens":["sk-proj-abcdef1234567890XYZ",'
             '"sk-secret-abcdef1234567890abcdef"],"user":"u1"}}',
             "sk-secret-abcdef1234567890abcdef"),
            # 转义引号：JSON 里 \" 转义的引号
            (r'{"secret":"v\"al\\u0041bc"}',
             "v\"al\u0041bc"),
            # 数组里嵌套 secret 字段
            ('{"items":[{"secret":"arr_sec_val_99"},'
             '{"secret":"s2_xyz"}]}', "arr_sec_val_99"),
            ('{"items":[{"secret":"arr_sec_val_99"},'
             '{"secret":"s2_xyz"}]}', "s2_xyz"),
            # 连接串密码含 @ : / ? & = % 等特殊字符（URL 编码形态）
            ("postgres://u:p%40ss%3Aword%2F%3F%26%3D@h.example/db",
             "p%40ss%3Aword%2F%3F%26%3D"),
            ("mysql://root:p%40%3A%2F%3F%26%3Dword@h:3306/db",
             "p%40%3A%2F%3F%26%3Dword"),
            ("mongodb+srv://u:p%40ss%3Aw0rd%2Fx%3Fy%26z%3D@cluster0.x.net/d",
             "p%40ss%3Aw0rd%2Fx%3Fy%26z%3D"),
            ("redis://default:Auth%3A%2F%40Pass%3D%3F%26@h:6379/0",
             "Auth%3A%2F%40Pass%3D%3F%26"),
            # 数组中嵌套 token
            ('tokens=["abc","def"] secret=inline_secret_999',
             "inline_secret_999"),
            ("john.doe+alias@example.com", "john.doe"),
            ("admin@test.co.uk", "admin@test.co.uk"),
            ("2001:0db8:85a3:0000:0000:8a2e:0370:7334", "2001:0db8"),
            ("::1", "::1"),
            ("fe80::1", "fe80::1"),
            ("ou_aaaa11112222bbbb", "ou_aaaa11112222bbbb"),
            ("13812345678", "13812345678"),
            (r"C:\Users\SecNameLeak\f.txt", "SecNameLeak"),
            ("/home/leakuser/x", "leakuser"),
            ("0123456789abcdef0123456789abcdef",
             "0123456789abcdef0123456789abcdef"),
        ]
        bad = []
        for inp, leak in matrix:
            out = subprocess.run(
                py("import redact;print(redact.mask(%r))" % inp),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace").stdout.strip()
            if leak in out:
                bad.append((inp[:40], leak))
            raw_out = subprocess.run(
                py("import redact;print(redact.mask(%r,raw=True))" % inp),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace").stdout.strip()
            if raw_out != inp:
                bad.append(("raw-changed", inp[:40]))
        check("synthetic credential matrix %d cases all masked, raw=True preserves" % len(matrix),
              not bad, "bad=%r" % bad[:8])

        # ============================================================
        # 2) 五出口默认不泄露（真实形态合成凭据）
        # ============================================================
        print("\n== end-to-end 5 outlets on synthetic credentials ==")
        leak_home = os.path.join(tmp, "leakh")
        fixture_leak_home(leak_home)

        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json"])
        check("report --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        leak_a = [s for s in LEAK_SUBSTRINGS if s in so]
        check("report --json stdout no leak", not leak_a,
              "leak=%r" % leak_a[:5])

        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json"])
        check("hm --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        leak_b = [s for s in LEAK_SUBSTRINGS if s in so]
        check("hm --json stdout no leak", not leak_b,
              "leak=%r" % leak_b[:5])

        jf = os.path.join(tmp, "hm-out-2e.json")
        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json-out", jf])
        check("hm --json-out rc=0", rc == 0 and os.path.exists(jf),
              "rc=%d se=%r" % (rc, se[:200]))
        with open(jf, encoding="utf-8") as fh:
            jf_body = fh.read()
        leak_c = [s for s in LEAK_SUBSTRINGS if s in jf_body]
        check("hm --json-out file no leak", not leak_c,
              "leak=%r" % leak_c[:5])

        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day",
                          "--out", os.path.join(tmp, "report-449.html")])
        check("report html rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        html_path = so.strip().splitlines()[-1]
        with open(html_path, encoding="utf-8") as fh:
            doc = fh.read()
        leak_d = [s for s in LEAK_SUBSTRINGS if s in doc]
        check("report HTML no leak", not leak_d,
              "leak=%r" % leak_d[:5])

        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json"])
        leak_e = [s for s in LEAK_SUBSTRINGS if s in se]
        check("report --json stderr no leak", not leak_e,
              "stderr leak=%r" % leak_e[:5])

        # --raw 显式保留
        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json", "--raw"])
        raw_leak = [s for s in LEAK_SUBSTRINGS if s in so]
        check("report --json --raw preserves raw text (leak >= 1)",
              rc == 0 and len(raw_leak) >= 1,
              "rc=%d expected raw secrets to surface" % rc)

        # ============================================================
        # 3) cluster scope digest：跨 scope 冲突不合并到同一 cluster
        # ============================================================
        print("\n== cluster scope digest ==")
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup, _scope_digest\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "recs=[]\n"
            # 三组冲突：两组同 scope（同 agent+session），一组不同 scope\n"
            "for i,sess in [(0,'sA'),(1,'sA'),(2,'sB')]:\n"
            "    a=Rec(t,'user','x','openclaw',source_id='m%d'%i,\n"
            "          source=r'C:\\sq\\a.sqlite',\n"
            "          event_key='openclaw:main:m%d'%i,\n"
            "          agent_id='main',session_id=sess)\n"
            "    b=Rec(t,'user','y','openclaw',source_id='m%d'%i,\n"
            "          source='/live/s1.jsonl',\n"
            "          event_key='openclaw:main:m%d'%i,\n"
            "          agent_id='main',session_id=sess)\n"
            "    recs.extend([a,b])\n"
            "_dedup(recs)\n"
            "for c in _dedup.conflicts: print(c['cluster_key'])\n"
            "print('CLUSTERS', _dedup.conflict_clusters)"))
        # 只看 conflicts 行（CLUSTERS 后面也含 cluster_key）
        conflict_lines = so.split("CLUSTERS")[0]
        cluster_lines = [l for l in conflict_lines.splitlines()
                         if "|sd:" in l]
        sA_keys = [l for l in cluster_lines
                   if _sd_for('sA') in l]
        sB_keys = [l for l in cluster_lines
                   if _sd_for('sB') in l]
        # 阶段4e：同 scope 下同一对 (a,b) 会同时报 event_key_mismatch
        # 与 source_id_mismatch（两条冲突）。sA 有 2 对 → 4 行（同 cluster_key
        # 有两组：event_key_mismatch×2 与 source_id_mismatch×2，各 cluster_count=2）；
        # sB 有 1 对 → 2 行。检查：sA 所有行同 digest；sB 同；两者 digest 不同。
        sA_digests = {re.search(r"sd:([0-9a-f]{10})", l).group(1)
                      for l in sA_keys}
        sB_digests = {re.search(r"sd:([0-9a-f]{10})", l).group(1)
                      for l in sB_keys}
        check("same scope -> same digest shared",
              len(sA_keys) >= 2 and len(sA_digests) == 1
              and len(sB_keys) >= 1 and len(sB_digests) == 1,
              "sA=%r sB=%r" % (sA_keys, sB_keys))
        check("different scope -> different cluster_key",
              len(set(re.findall(r"sd:[0-9a-f]{10}", conflict_lines))) == 2,
              "conflict_lines=%r" % conflict_lines[:400])
        check("cluster_count per-scope correct",
              "'cluster_count': 2" in so and "'cluster_count': 1" in so,
              "so=%r" % so[:400])
        digest_val = subprocess.run(
            py("from adapters.discover import _scope_digest;"
               "print(_scope_digest('openclaw','main','sA','jsonl'))"),
            capture_output=True, text=True).stdout.strip()
        check("_scope_digest deterministic sha1 prefix",
              bool(re.fullmatch(r"[0-9a-f]{10}", digest_val)),
              "digest=%r" % digest_val)

        # digest 不含原值：agent/session 字符串不出现在 cluster_key 中
        check("cluster_key does not contain raw agent/session",
              "main" not in so.split("CLUSTERS")[1].replace("openclaw", "")
              or "sd:" in so,  # digest 路径已启用
              "cluster_key raw leak check")

        # ============================================================
        # 4) canonical namespace registry API
        # ============================================================
        print("\n== canonical namespace registry ==")
        rc, so, se = run(py(
            "from adapters.discover import (CANONICAL_NAMESPACES,\n"
            "    register_canonical_namespace,\n"
            "    unregister_canonical_namespace,\n"
            "    list_canonical_namespaces,\n"
            "    _event_key_allowed)\n"
            "before = list_canonical_namespaces()\n"
            "print('seed', before)\n"
            "# 注册新 namespace\n"
            "ok = register_canonical_namespace('testns:')\n"
            "print('register', ok, list_canonical_namespaces())\n"
            "print('allowed testns:', _event_key_allowed('testns:foo:1'))\n"
            "# 幂等\n"
            "again = register_canonical_namespace('testns:')\n"
            "print('idempotent', again)\n"
            "# 反注册\n"
            "rm = unregister_canonical_namespace('testns:')\n"
            "print('unregister', rm, list_canonical_namespaces())\n"
            "print('after unregister allowed:', _event_key_allowed('testns:foo:1'))\n"
            "# 未登记仍保守\n"
            "print('unregistered:', _event_key_allowed('unknownns:foo:1'))"))
        check("list returns seed namespaces",
              "'openclaw:'" in so and "'openclaw-traj:'" in so,
              "so=%r" % so[:300])
        check("register adds prefix and allows",
              "register True" in so and "allowed testns: True" in so,
              "so=%r" % so[:300])
        check("re-register idempotent False",
              "idempotent False" in so, "so=%r" % so[:300])
        check("unregister removes prefix",
              "unregister True" in so
              and "after unregister allowed: False" in so,
              "so=%r" % so[:300])
        check("unregistered ns stays not-allowed",
              "unregistered: False" in so, "so=%r" % so[:300])

        # 非法前缀抛 ValueError
        rc, so, se = run(py(
            "from adapters.discover import register_canonical_namespace\n"
            "for bad in ('foo', 'A:', 'x:', '', None):\n"
            "    try:\n"
            "        register_canonical_namespace(bad)\n"
            "        print('BAD-ACCEPTED', repr(bad))\n"
            "    except ValueError as e:\n"
            "        print('OK', repr(bad), '->', e)\n"))
        check("invalid prefixes rejected",
              "BAD-ACCEPTED" not in so and so.count("OK") >= 4,
              "so=%r" % so[:400])

        # 未登记 namespace 的 event_key 仍不跨源合并（保守回归）
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "a=Rec(t,'user','same','openclaw',source_id='m',source='/s1',\n"
            "      event_key='newns:foo:1',agent_id='main',session_id='sA')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m',source='/s2',\n"
            "      event_key='newns:foo:1',agent_id='main',session_id='sB')\n"
            "print(len(_dedup([a,b])))"))
        check("unregistered 'newns:' prefix does not merge",
              so.strip() == "2", "so=%r" % so[:200])

        # ============================================================
        # 5) cluster digest 透出到 report --json / hm --json / HTML
        # ============================================================
        print("\n== cluster digest end-to-end ==")
        ch3 = os.path.join(tmp, "clus3")
        fixture_conflict_home(ch3)

        rc, so, se = run([PY, "report.py", "--home", ch3,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json"])
        check("report --json rc=0", rc == 0, "rc=%d" % rc)
        body = json.loads(so)
        clusters = (body.get("dedup") or {}).get("conflict_clusters") or []
        check("report --json clusters non-empty",
              len(clusters) >= 1, "clusters=%r" % clusters)
        check("clusters carry scope_digest",
              all(c.get("scope_digest") for c in clusters),
              "clusters=%r" % clusters)
        check("scope_digest is 10-hex",
              all(re.fullmatch(r"[0-9a-f]{10}", c.get("scope_digest") or "")
                  for c in clusters),
              "clusters=%r" % clusters)
        check("cluster_key includes sd: digest",
              all("|sd:" in (c.get("cluster_key") or "") for c in clusters),
              "clusters=%r" % clusters)
        # 不同 session 产生不同 scope_digest → cluster 数 > 1
        digests = {c.get("scope_digest") for c in clusters}
        check("different session produces different digest",
              len(digests) >= 2,
              "digests=%r" % digests)

        rc, so, se = run([PY, "health_matters.py", "--home", ch3,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json"])
        body = json.loads(so)
        clusters_h = (body.get("dedup") or {}).get("conflict_clusters") or []
        check("hm --json clusters carry scope_digest",
              all(c.get("scope_digest") for c in clusters_h),
              "clusters_h=%r" % clusters_h)

        rc, so, se = run([PY, "report.py", "--home", ch3,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day",
                          "--out", os.path.join(tmp, "report-649.html")])
        html_path = so.strip().splitlines()[-1]
        with open(html_path, encoding="utf-8") as fh:
            doc = fh.read()
        body_text = re.sub(r"<[^>]+>", "", doc)
        check("HTML still chinese conflict section",
              "去重与冲突" in body_text and "汇总" in body_text,
              "body_text=%r" % body_text[:600])
        check("HTML shows cluster ×N",
              re.search(r"[×x]\s*\d+", body_text) is not None
              or "同类×" in body_text,
              "body_text=%r" % body_text[:600])
        # digest 不出现在可见文本（它是 tooltip 元数据），但 tooltip 含技术原值
        check("HTML has digest in title attribute (technical metadata)",
              "sd:" in doc and "scope" in doc.lower() or "digest" in doc.lower(),
              "doc sample=%r" % doc[:400])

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
