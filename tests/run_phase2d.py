# -*- coding: utf-8 -*-
"""阶段 2d 回归：脱敏扩展 + canonical 最小策略 + 冲突 cluster。

零依赖、纯标准库。直接跑：``python tests/run_phase2d.py``

覆盖（真实适配器与 CLI 出口，不只内部函数）：
  * 脱敏扩展矩阵：Authorization/Basic、JWT、AWS key/secret、
    GitHub/GitLab/npm/pypi/Slack/Telegram token、连接串密码、
    secret/password/api_key 字段、IPv6、邮箱变体 —— 全部合成值
  * 五个出口都不漏：默认 stdout、JSON stdout、JSON 文件、HTML、stderr；
    --raw 明确保留
  * canonical namespace 白名单：未登记的 event_key 视同未声明，
    不允许跨源合并
  * 冲突 cluster_key / cluster_count 写入 conflict + 聚合列表；
    report JSON、health_matters JSON、HTML 均可见且仅脱敏值
"""
import datetime as dt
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
    """造一份 openclaw live jsonl 后端，正文里塞各种合成敏感串。"""
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    secrets = {
        "auth_header": "Authorization: Bearer abc123xyz789SECRET",
        "basic": "Basic dGVzdDpzZWNyZXQxMjM=",
        "jwt": ("jwt eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
                "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
                "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PLf7XhY1Zz3k"),
        "aws_key": "aws key AKIAIOSFODNN7EXAMPLE here",
        "aws_secret": "aws_secret_access_key="
                      "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY",
        "gh": "ghp_12" + "34567890abcdefghijABCDEFGHIJ",
        "gl": "glpat-" + "abc123def456ghi789jkl",
        "npm": "npm_ab" + "cdef1234567890abcdef1234567890ab",
        "pypi": "pypi-AgEIcHlwaS5vcmcCJGRiOTdjNTk5LWJhYWUtNDY4NS1iZmNkLTJi"
                "MTJhNTIzMDY3OAACKlszLCJlNjM3ZWI2Yi03OTkxLTRkZmItODZkMS1j"
                "ZjA0NGYxZjY1NWIiXQAAABB7x9Zg9vQG3j6l4m3n2k1",
        "slack": "xoxb-1" + "234-5678-abcdefghij",
        "tg": "1234567890:ABCdefGHIjklMNOpqrSTUvwxYZ123456789",
        "conn": "postgres://admin:SuperSecret123@db.example.com/mydb",
        "conn_at": "mysql://root:P@ssw0rd@localhost:3306/db",
        "pw1": "password=mysecret123",
        "pw2": "password: mysecret123",
        "sec_field": "client_secret=oauth_secret_123",
        "tok_field": "access_token=tok123456789",
        "mail": "email john.doe+alias@example.com admin@test.co.uk",
        "ipv6a": "ipv6 2001:0db8:85a3:0000:0000:8a2e:0370:7334 end",
        "ipv6b": "ipv6 ::1 short",
        "ipv6c": "ipv6 fe80::1 link",
        "oid": "user ou_aaaa11112222bbbb here",
        "phone": "phone 13812345678",
        "path": r"C:\Users\SecNameLeak\f.txt /home/leakuser/x",
    }
    # 一个 user 一条消息塞一种 secret；加一个 assistant 让 analyze 不空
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
    write_jsonl(os.path.join(sdir, "sid-00000000-0000-0000-0000-00000000002d.jsonl"),
                lines)
    return secrets


LEAK_SUBSTRINGS = [
    "abc123xyz789SECRET", "dGVzdDpzZWNyZXQxMjM",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
    "AKIAIO" + "SFODNN7EXAMPLE",
    "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY",
    "ghp_12" + "34567890abcdefghijABCDEFGHIJ",
    "glpat-" + "abc123def456ghi789jkl",
    "npm_ab" + "cdef1234567890abcdef1234567890ab",
    "pypi-AgEIcHlwaS5vcmc",
    "xoxb-1" + "234-5678-abcdefghij",
    "ABCdefGHIjklMNOpqrSTUvwxYZ123456789",
    "SuperSecret123", "P@ssw0rd", "mysecret123",
    "oauth_secret_123", "tok123456789",
    "john.doe+alias@example.com", "admin@test.co.uk",
    "2001:0db8:85a3", "fe80::1",
    "ou_aaaa11112222bbbb", "13812345678",
    "SecNameLeak", "leakuser",
]


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-2d-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) redact.mask 单元覆盖矩阵（合成值）
        # ============================================================
        print("\n== redact.mask matrix ==")
        rc, so, se = run(py(
            "import redact\n"
            "cases = [\n"
            " ('Authorization: Bearer abc123xyz789SECRET','abc123xyz789SECRET'),\n"
            " ('Basic dGVzdDpzZWNyZXQxMjM=','dGVzdDpzZWNyZXQxMjM'),\n"
            " ('jwt eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PLf7XhY1Zz3k','eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9'),\n"
            " ('AKIAIO" + "SFODNN7EXAMPLE','AKIAIO" + "SFODNN7EXAMPLE'),\n"
            " ('aws_secret_access_key=wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY','wJalrXUtnFEMIK'),\n"
            " ('ghp_12" + "34567890abcdefghijABCDEFGHIJ','ghp_12" + "34567890abcdefghijABCDEFGHIJ'),\n"
            " ('glpat-" + "abc123def456ghi789jkl','glpat-" + "abc123def456ghi789jkl'),\n"
            " ('npm_ab" + "cdef1234567890abcdef1234567890ab','npm_abcdef1234567890'),\n"
            " ('pypi-AgEIcHlwaS5vcmcCJGRiOTdjNTk5LWJhYWUtNDY4NS1iZmNkLTJiMTJhNTIzMDY3OAACKlszLCJlNjM3ZWI2Yi03OTkxLTRkZmItODZkMS1jZjA0NGYxZjY1NWIiXQAAABB7x9Zg9vQG3j6l4m3n2k1','pypi-AgEIcHlwaS5vcmc'),\n"
            " ('xoxb-1" + "234-5678-abcdefghij','xoxb-1234'),\n"
            " ('1234567890:ABCdefGHIjklMNOpqrSTUvwxYZ123456789','ABCdefGHIjkl'),\n"
            " ('postgres://admin:SuperSecret123@db.example.com/mydb','SuperSecret'),\n"
            " ('mysql://root:P@ssw0rd@localhost:3306/db','P@ssw0rd'),\n"
            " ('password=mysecret123','mysecret123'),\n"
            " ('password: mysecret123','mysecret123'),\n"
            " ('client_secret=oauth_secret_123','oauth_secret_123'),\n"
            " ('access_token=tok123456789','tok123456789'),\n"
            " ('john.doe+alias@example.com','john.doe'),\n"
            " ('admin@test.co.uk','admin@test.co.uk'),\n"
            " ('2001:0db8:85a3:0000:0000:8a2e:0370:7334','2001:0db8'),\n"
            " ('::1','::1'),\n"
            " ('fe80::1','fe80::1'),\n"
            "]\n"
            "bad=[]\n"
            "for inp,leak in cases:\n"
            "    out=redact.mask(inp)\n"
            "    if leak in out: bad.append((inp[:40],leak))\n"
            "    # raw=True 应保留原文\n"
            "    if redact.mask(inp,raw=True)!=inp: bad.append(('raw',inp[:40]))\n"
            "print('LEAKS' if bad else 'CLEAN', len(bad))\n"
            "for b in bad[:5]: print(b)\n"))
        check("redact matrix 22 synthetic cases masked (raw=True preserves)",
              so.strip().startswith("CLEAN"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 2) 端到端：report --json 五出口脱敏
        # ============================================================
        print("\n== end-to-end 5 outlets ==")
        leak_home = os.path.join(tmp, "leakh")
        secrets = fixture_leak_home(leak_home)

        # 出口 A：report.py --json stdout
        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json"])
        check("report --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        leak_a = [s for s in LEAK_SUBSTRINGS if s in so]
        check("report --json stdout no leak", not leak_a,
              "leak=%r" % leak_a[:5])

        # 出口 B：health_matters.py --json stdout
        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json"])
        check("hm --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        leak_b = [s for s in LEAK_SUBSTRINGS if s in so]
        check("hm --json stdout no leak", not leak_b,
              "leak=%r" % leak_b[:5])

        # 出口 C：health_matters --json-out 文件
        jf = os.path.join(tmp, "hm-out.json")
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

        # 出口 D：report.py HTML 文件
        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day",
                          "--out", os.path.join(tmp, "report-239.html")])
        check("report html rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:300]))
        html_path = so.strip().splitlines()[-1]
        with open(html_path, encoding="utf-8") as fh:
            doc = fh.read()
        leak_d = [s for s in LEAK_SUBSTRINGS if s in doc]
        check("report HTML no leak", not leak_d,
              "leak=%r" % leak_d[:5])
        # 可见文本不该残留裸英文字段名
        body_text = re.sub(r"<[^>]+>", "", doc)
        bare_tok = [t for t in ("event_key_mismatch", "source_id_mismatch",
                                "cluster_key=", "abc123xyz789SECRET",
                                "AKIAIOSFODNN7", "mysecret123")
                    if t in body_text]
        check("report HTML visible text no bare field tokens",
              not bare_tok, "tok=%r" % bare_tok)

        # 出口 E：stderr 不漏（--raw 提示属于 stderr，但不应带 secret）
        # report --json 的 stderr 里只有 INFO/WARN，不应有 secret
        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json"])
        leak_e = [s for s in LEAK_SUBSTRINGS if s in se]
        check("report --json stderr no leak", not leak_e,
              "stderr leak=%r" % leak_e[:5])

        # ============================================================
        # 3) --raw 明确保留
        # ============================================================
        print("\n== --raw preserves ==")
        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json", "--raw"])
        # --raw 下 JSON 里的 dedup 元数据可保留原值，但「典型原声」仍受
        # analyze 流程控制——此处只验证 --raw 不会触发额外泄漏到 dedup
        # 之外的字段，且 rc=0 仍正常输出
        check("hm --json --raw rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:200]))
        try:
            body = json.loads(so)
            confs = (body.get("dedup") or {}).get("conflicts") or []
        except Exception:
            body, confs = {}, []
        # --raw 下 conflict 元数据可保留原始 event_key/source_id
        check("hm --json --raw dedup block exists",
              isinstance(body.get("dedup"), dict),
              "dedup=%r" % body.get("dedup"))
        # --raw 下典型原声（report --json 的 signals.hits/blackholes.text）
        # 保留原值 —— 验证 --raw 开关不默默失效。至少一个 secret 明文出现。
        rc2, so2, se2 = run([PY, "report.py", "--home", leak_home,
                             "--agent", "*", "--date", "2026-10-20",
                             "--period", "day", "--json", "--raw"])
        raw_leak = [s for s in LEAK_SUBSTRINGS if s in so2]
        check("report --json --raw preserves raw text (leak >= 1)",
              rc2 == 0 and len(raw_leak) >= 1,
              "rc=%d expected some raw secrets to surface in --raw"
              % rc2)

        # ============================================================
        # 4) canonical namespace 白名单（最小明确策略）
        # ============================================================
        print("\n== canonical namespace whitelist ==")
        # 未登记 namespace 的 event_key 视同未声明：不允许跨源合并
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            # 未登记前缀 event_key + 同正文 + 不同 source —— 不该合并\n"
            "a=Rec(t,'user','same','openclaw',source_id='m',source='/s1',\n"
            "      event_key='unknownns:foo:1',agent_id='main',session_id='sA')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m',source='/s2',\n"
            "      event_key='unknownns:foo:1',agent_id='main',session_id='sB')\n"
            "r=_dedup([a,b]);print(len(r), len(_dedup.conflicts))"))
        # 同 source_id+同 platform+同 source_path → seen_ids 合并成 1；
        # 但两个不同 source 路径下即便 ek 同前缀也不算 canonical，
        # 应当保留两条（因为 scope_tuple 的 source 不同走 source_id 分支）
        # 实际：sid 都 'm'，scope_id 不同（/s1 vs /s2）→ seen_ids 不同 key，
        # 所以保留 2 条；ek 被白名单拒收 → 不走 ek 合并分支
        check("unregistered event_key ns -> not merged across sources",
              so.strip().startswith("2"), "so=%r se=%r" % (so.strip(), se[:200]))

        # 已登记 namespace 仍可合并（回归保护）
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "a=Rec(t,'user','same','openclaw',source_id='m',source='/live',\n"
            "      event_key='openclaw:main:m',agent_id='main',session_id='sA')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m',source='/db',\n"
            "      event_key='openclaw:main:m',agent_id='main',session_id='sA')\n"
            "print(len(_dedup([a,b])))"))
        check("registered openclaw: namespace still merges",
              so.strip() == "1", "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 5) 冲突 cluster：_dedup.conflict_clusters 聚合 + 透出
        # ============================================================
        print("\n== conflict cluster aggregation ==")
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "recs=[]\n"
            # 同 reason+platform+backend 三组冲突 → 同 cluster, count=3\n"
            "for i in range(3):\n"
            "    a=Rec(t,'user','x','openclaw',source_id='m%d'%i,\n"
            "          source=r'C:\\sq\\a.sqlite',\n"
            "          event_key='openclaw:main:m%d'%i,\n"
            "          agent_id='main',session_id='sA')\n"
            "    b=Rec(t,'user','x','openclaw',source_id='m%d'%i,\n"
            "          source='/live/s1.jsonl',\n"
            "          event_key='openclaw:main:m%d'%i,\n"
            "          agent_id='main',session_id='sB')\n"
            "    recs.extend([a,b])\n"
            "_dedup(recs)\n"
            "for c in _dedup.conflicts: print(c['cluster_key'], c['cluster_count'])\n"
            "print('CLUSTERS', _dedup.conflict_clusters)"))
        # 三组冲突都是 (scope_mismatch|openclaw|jsonl) 或 (…|sqlite)
        # 当前冲突记录里 backend 取「当前记录」的 backend；两个 scope 中一个
        # sqlite 一个 jsonl，触发的 _conflict 用当前 scope（后者 jsonl），
        # 因此 cluster_key 应统一为 event_key_scope_mismatch|openclaw|jsonl
        # 且 cluster_count=3。
        check("three same-kind conflicts share cluster_key count=3",
              "event_key_scope_mismatch|openclaw|jsonl" in so
              and " 3" in so.replace("\r", ""),
              "so=%r se=%r" % (so, se[:200]))
        check("_dedup.conflict_clusters aggregated",
              "'cluster_count': 3" in so or "\"cluster_count\": 3" in so,
              "so=%r" % so[:400])

        # 端到端：造一个真实双后端冲突 + 一对跨会话同 event_key 冲突。
        # sqlite+jsonl 走 direct _dedup（SQLite 优先会跳 jsonl，所以 direct call）；
        # 另加两份独立 jsonl 会话使 collect() 能产生真实 conflict（跨会话同
        # event_key → event_key_scope_mismatch）。
        print("\n== conflict cluster end-to-end ==")
        ch = os.path.join(tmp, "clus")
        ddir = os.path.join(ch, "agents", "main", "agent")
        os.makedirs(ddir)
        db = os.path.join(ddir, "openclaw-agent.sqlite")
        con = sqlite3.connect(db)
        con.execute("create table session_transcript_fts"
                    "(text, session_id, role, timestamp, message_id)")
        con.execute("create table session_windows(session_id, session_key)")
        con.execute("insert into session_windows values(?,?)",
                    ("sid-AA", "agent:main:main"))
        con.execute("insert into session_transcript_fts values(?,?,?,?,?)",
                    ("x", "sid-AA", "user", "2026-10-20T10:00:00+08:00", "m-1"))
        con.commit(); con.close()
        sdir = os.path.join(ch, "agents", "main", "sessions")
        os.makedirs(sdir)
        write_jsonl(os.path.join(sdir, "sid-BB.jsonl"), [
            {"type": "message",
             "message": {"role": "user", "id": "m-1", "content": "x"},
             "timestamp": "2026-10-20T10:00:00+08:00"},
            {"type": "message",
             "message": {"role": "assistant", "id": "m-2", "content": "ok"},
             "timestamp": "2026-10-20T10:00:30+08:00"},
        ])
        # 另起一份 home，仅两个不同 session 的 jsonl —— 用于走 collect() 的
        # 冲突路径（同 event_key + 不同 session_id → event_key_scope_mismatch）。
        ch2 = os.path.join(tmp, "clus2")
        sdir2 = os.path.join(ch2, "agents", "main", "sessions")
        os.makedirs(sdir2)
        for sid2, txt in (("sid-CC", "x"), ("sid-DD", "y")):
            write_jsonl(os.path.join(sdir2, sid2 + ".jsonl"), [
                {"type": "message",
                 "message": {"role": "user", "id": "m-1", "content": txt},
                 "timestamp": "2026-10-20T10:00:00+08:00"},
                {"type": "message",
                 "message": {"role": "assistant", "id": "m-2", "content": "ok"},
                 "timestamp": "2026-10-20T10:00:30+08:00"},
            ])
        # sqlite 后端优先级更高，但 jsonl sid-BB 与 sqlite sid-AA session 不同
        # → event_key 同 (openclaw:main:m-1) 但 scope 不兼容 → 冲突
        # 注：discover 的 sqlite 优先策略会跳过 jsonl，需要单独构造 adapters
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.openclaw_sqlite import OpenClawSqliteAdapter\n"
            "from adapters.discover import _dedup, collect\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "b=OpenClawSqliteAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())+list(b.iter_records())\n"
            "_dedup(recs)\n"
            "import json\n"
            "print(json.dumps({'clusters':_dedup.conflict_clusters,\n"
            "                  'conflicts':len(_dedup.conflicts)},\n"
            "                 ensure_ascii=False))" % (ch, ch)))
        check("dual backend cluster json emitted",
              "cluster_key" in so and "cluster_count" in so,
              "so=%r se=%r" % (so[:400], se[:200]))

        # 透出到 report --json（用 ch2 才能走 collect() 真冲突路径；
        # ch 的双后端会被 SQLite 优先策略跳掉，只走 direct _dedup 已验证）
        rc, so, se = run([PY, "report.py", "--home", ch2,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json", "--verbose"])
        check("report --json (conflict home) rc=0", rc == 0,
              "rc=%d se=%r" % (rc, se[:300]))
        try:
            body = json.loads(so)
            dedup_j = body.get("dedup") or {}
            clusters_j = dedup_j.get("conflict_clusters") or []
            confs_j = dedup_j.get("conflicts") or []
        except Exception:
            body, dedup_j, clusters_j, confs_j = {}, {}, [], []
        check("report --json conflict_clusters non-empty",
              isinstance(clusters_j, list) and len(clusters_j) >= 1,
              "dedup=%r" % dedup_j)
        check("report --json conflicts non-empty",
              isinstance(confs_j, list) and len(confs_j) >= 1,
              "dedup=%r" % dedup_j)
        if clusters_j:
            check("cluster fields masked (no real path in key)",
                  not any(c.get("cluster_key", "").find("\\") >= 0
                          or c.get("cluster_key", "").find("/") >= 0
                          for c in clusters_j),
                  "clusters=%r" % clusters_j)
            check("cluster has reason+platform+backend+count",
                  all(c.get("reason") and c.get("platform")
                      and c.get("backend") and isinstance(c.get("cluster_count"), int)
                      for c in clusters_j),
                  "clusters=%r" % clusters_j)
            check("conflict entries share cluster_key",
                  all(c.get("cluster_key") for c in confs_j),
                  "first conflict=%r" % (confs_j[:1]))

        # 透出到 hm --json（ch2 同样路径）
        rc, so, se = run([PY, "health_matters.py", "--home", ch2,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json", "--verbose"])
        check("hm --json (conflict home) rc=0", rc == 0,
              "rc=%d se=%r" % (rc, se[:300]))
        try:
            body = json.loads(so)
            clusters_h = (body.get("dedup") or {}).get("conflict_clusters") or []
            confs_h = (body.get("dedup") or {}).get("conflicts") or []
        except Exception:
            clusters_h, confs_h = [], []
        check("hm --json conflict_clusters non-empty",
              isinstance(clusters_h, list) and len(clusters_h) >= 1,
              "hm dedup=%r" % ((body or {}).get("dedup")))
        check("hm --json conflicts non-empty",
              isinstance(confs_h, list) and len(confs_h) >= 1,
              "hm dedup=%r" % ((body or {}).get("dedup")))

        # 透出到 HTML（用 ch2，因为只有它走 collect() 才会出 conflict）
        rc, so, se = run([PY, "report.py", "--home", ch2,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day",
                          "--out", os.path.join(tmp, "report-492.html")])
        check("report html for cluster rc=0 + path emitted",
              rc == 0 and so.strip().endswith(".html"),
              "rc=%d so=%r se=%r" % (rc, so[:200], se[:200]))
        html_path = so.strip().splitlines()[-1]
        check("html file exists + readable",
              os.path.isfile(html_path) and os.path.getsize(html_path) > 500,
              "path=%r exists=%r" % (html_path, os.path.isfile(html_path)))
        with open(html_path, encoding="utf-8") as fh:
            doc = fh.read()
        # 必须是合法 HTML 文档（doctype + html 结构），不是空壳
        check("html doc structure valid",
              doc.lstrip().lower().startswith("<!doctype")
              and "<html" in doc and "</html>" in doc
              and "<body" in doc,
              "doc head=%r" % doc[:200])
        body_text = re.sub(r"<[^>]+>", "", doc)
        # 中文冲突段必须出现：节标题 + 「汇总」cluster 行 + 「同键跨域」reason 中文
        check("HTML shows chinese conflict section heading",
              "去重与冲突" in body_text,
              "missing section heading, sample=%r" % body_text[:600])
        check("HTML shows chinese conflict summary line",
              "汇总" in body_text and "同键" in body_text,
              "missing summary/chinese reason, sample=%r" % body_text[:800])
        # cluster 数值可见：「× N」或「同类×N」形式
        check("HTML shows cluster count visible",
              re.search(r"[×x]\s*\d+", body_text) is not None
              or "同类×" in body_text,
              "no cluster count visible, sample=%r" % body_text[:800])
        # 冲突 reason 中文文案映射必须命中（不裸露出 event_key_mismatch 等英文）
        check("HTML uses chinese reason labels only",
              not any(t in body_text for t in
                      ("event_key_scope_mismatch", "event_key_mismatch",
                       "source_id_mismatch", "cluster_key=",
                       "cluster_count=")),
              "bare english field leaked in visible text")
        # 敏感值与路径不得出现在可见文本
        leak_html = [s for s in LEAK_SUBSTRINGS if s in doc]
        check("HTML no synthetic leak substrings",
              not leak_html, "leak=%r" % leak_html[:5])
        # v3.0：数据来源总览的 OpenClaw 数据根小表**有意**展示根路径（让用户
        # 看见每份数据来自哪里），不再算泄漏；但会话文件名等正文级来源
        # 信息仍不许出现在 HTML。
        path_leak = [p for p in ("sid-CC.jsonl", "sid-DD.jsonl")
                     if p and p in doc]
        check("HTML no real source paths",
              not path_leak, "path leak=%r" % path_leak[:3])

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
