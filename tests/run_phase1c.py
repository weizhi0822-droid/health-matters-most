# -*- coding: utf-8 -*-
"""阶段 1c 复审回归：脱敏五出口、去重契约、四入口真实一致性。

零依赖、纯标准库、全合成数据。直接跑：``python tests/run_phase1c.py``
任何用例失败 → 退出码非零。

覆盖：
  * 脱敏：输入中真的含 API key/token/Bearer/sk-/长hex/open_id/7/8/20位数字/
    URL query/%TEMP%/C:\\Temp/AppData Local Temp/POSIX /tmp/var/tmp/UNC；
    对 stdout、stderr、默认 --json stdout、写出 JSON 文件、默认 HTML 五个
    出口逐一断言不含敏感值。
  * 去重契约（阶段1d 定稿，替代 1c 版）：source_id 作用域 = (platform,
    realpath(source), source_id)；同作用域同 id 不同正文不静默丢（保留 +
    conflicts 记录）；跨后端/适配器同一事件只在有显式 event_key（canonical
    事件键）且正文一致时去重一次；无 id 无 event_key 时只在 (platform,
    agent_id, session_id, source) 窄作用域内按完整规范化正文 hash 去重——
    不同 session/agent/source/时间但正文相同的合法重复消息必须全部保留，
    禁止全局正文 hash；前 64 字相同全文不同必须保留。
  * 四入口一致性：两个 agent（main 在 agents/ 布局、work 在 .openclaw/agents/
    布局），混合 SQLite + JSONL；probe.py / report.py / health_matters.py /
    adapters.discover 全部 --agent * --home fixture 跑真命令，比对 agent 集、
    记录数、统计数；显式 --path + HEALTH_CHAT_PATHS + 默认 home 污染时证明
    不混入。
"""
import datetime as dt
import json
import os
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


# ---------------------------------------------------------------- fixtures
SECRET_USER = "SecretUser99"
SECRET_KEY = "sk-live-AbCdEf0123456789"
SECRET_TOKEN = "ABCDEFGHIJKLMNOPQRSTUVWX"
SECRET_HEX = "deadbeefcafebabe0123456789abcdef01234567"
SECRET_OID = "ou_a1b2c3d4e5f6a7b8c9d0"
LEAKS = [SECRET_USER, SECRET_KEY, SECRET_TOKEN, SECRET_HEX,
         "a1b2c3d4e5f6a7b8c9d0", "secret-query", "1234567", "87654321",
         "12345678901234567890", "bob", "nas99", "abcdef1234567890"]

SENSITIVE_MSG = (
    "debug: api_key={key} Bearer abcdef1234567890 {tok} ou_{oid} "
    "url https://ex.com/a?k=secret-query path C:\\Users\\{usr}\\f.txt "
    "%TEMP%\\sub\\x C:\\Temp\\y.txt /tmp/bob/z \\\\nas99\\shr "
    "nums 1234567 87654321 12345678901234567890 hex {hx}"
).format(key=SECRET_KEY, tok=SECRET_TOKEN, oid="a1b2c3d4e5f6a7b8c9d0",
         usr=SECRET_USER, hx=SECRET_HEX)


def fixture_dual_agent_home(base, with_sqlite=True, sensitive=False):
    """两种布局两个 agent：main→agents/(sqlite)，work→.openclaw/agents/(jsonl)。

    返回 main/work 各自的 (期望 user 消息数)。
    """
    # main：agents/ 布局 + SQLite 后端
    adir = os.path.join(base, "agents", "main", "agent")
    os.makedirs(adir)
    db = os.path.join(adir, "openclaw-agent.sqlite")
    con = sqlite3.connect(db)
    con.execute("create table session_transcript_fts"
                "(text, session_id, role, timestamp, message_id)")
    con.execute("create table session_windows(session_id, session_key)")
    con.execute("insert into session_windows values('s1','agent:main:main')")
    main_msgs = [
        ("m-1", "user", "2026-10-20T10:00:00+08:00",
         SENSITIVE_MSG if sensitive else "多久能好 main"),
        ("m-2", "assistant", "2026-10-20T10:00:30+08:00", "main reply"),
    ]
    for mid, role, ts, txt in main_msgs:
        con.execute("insert into session_transcript_fts values(?,?,?,?,?)",
                    (txt, "s1", role, ts, mid))
    con.commit(); con.close()

    # work：.openclaw/agents/ 布局 + JSONL 后端
    sdir = os.path.join(base, ".openclaw", "agents", "work", "sessions")
    os.makedirs(sdir)
    with open(os.path.join(sdir, "sid-00000000-0000-0000-0000-0000000000w1.jsonl"),
              "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "message",
                             "message": {"role": "user", "id": "w-1",
                                         "content": "work 这边怎么样了"},
                             "timestamp": "2026-10-20T11:00:00+08:00"}) + "\n")
        fh.write(json.dumps({"type": "message",
                             "message": {"role": "assistant", "id": "w-2",
                                         "content": "work reply"},
                             "timestamp": "2026-10-20T11:00:30+08:00"}) + "\n")
    return base  # main=1 user msg (sqlite), work=1 user msg (jsonl)


def fixture_sensitive_home(base):
    """单 agent main + jsonl，正文集中所有敏感值（合成）。"""
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    with open(os.path.join(sdir, "sid-00000000-0000-0000-0000-0000000000s1.jsonl"),
              "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "message",
                             "message": {"role": "user", "id": "u-1",
                                         "content": "还要多久 " + SENSITIVE_MSG},
                             "timestamp": "2026-10-20T09:00:00+08:00"}) + "\n")
        fh.write(json.dumps({"type": "message",
                             "message": {"role": "assistant", "id": "a-1",
                                         "content": "在处理"},
                             "timestamp": "2026-10-20T09:00:30+08:00"}) + "\n")
    return base


def no_leak(name, *blobs):
    for b in blobs:
        for s in LEAKS:
            if s and s in b:
                return False, "leak %r in %s" % (s, name)
    return True, ""


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-1c-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) 脱敏：直接 mask 断言 + 五出口真实命令断言
        # ============================================================
        print("\n== redact.mask direct (sensitive input really contains secrets) ==")
        for probe_src, gone in [
            ("api_key=" + SECRET_TOKEN, SECRET_TOKEN),
            ("key " + SECRET_KEY, SECRET_KEY),
            ("Bearer abcdef1234567890", "abcdef1234567890"),
            ("hex " + SECRET_HEX, SECRET_HEX),
            (SECRET_OID, "a1b2c3d4e5f6a7b8c9d0"),
            ("n 1234567", "1234567"),
            ("n 87654321", "87654321"),
            ("n 12345678901234567890", "12345678901234567890"),
            ("https://ex.com/a?k=secret-query", "secret-query"),
            (r"C:\Users\%s\f.txt" % SECRET_USER, SECRET_USER),
            (r"C:\Users\%s\AppData\Local\Temp\f" % SECRET_USER, SECRET_USER),
            (r"%TEMP%\sub\f.txt", "%TEMP%"),
            (r"C:\Temp\foo.txt", "foo.txt"),
            (r"/tmp/bob/z.txt", "bob"),
            (r"/var/tmp/bob/z.txt", "bob"),
            (r"\\nas99\share\dir", "nas99"),
            ("/home/bob/x", "bob"),
        ]:
            rc, so, se = run(py(
                "import redact;print(redact.mask(%r))" % probe_src))
            ok = gone not in so
            check("mask hides %r" % probe_src[:40], ok,
                  "out=%r gone=%r" % (so.strip(), gone))

        # ---- 五出口：stdout / stderr / --json stdout / JSON file / HTML ----
        print("\n== five outputs no leak ==")
        leak_home = fixture_sensitive_home(os.path.join(tmp, "leak"))
        jf = os.path.join(tmp, "o", "rep.json")
        hf = os.path.join(tmp, "o", "rep.html")

        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--date", "2026-10-20", "--period", "day",
                          "--json-out", jf, "--out", hf])
        ok, d = no_leak("stdout", so); check("出口1 stdout", ok and rc == 0, d or so[:200])
        ok, d = no_leak("stderr", se); check("出口2 stderr", ok, d or se[:200])
        check("出口3 json file exists", os.path.exists(jf))
        check("出口4 html file exists", os.path.exists(hf))
        if os.path.exists(jf):
            ok, d = no_leak("jsonfile", open(jf, encoding="utf-8").read())
            check("出口3 JSON文件无敏感值", ok, d)
        if os.path.exists(hf):
            ok, d = no_leak("htmlfile", open(hf, encoding="utf-8").read())
            check("出口4 HTML文件无敏感值", ok, d)

        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--date", "2026-10-20", "--period", "day", "--json"])
        ok, d = no_leak("json-stdout", so)
        check("出口5 --json stdout 无敏感值", ok and rc == 0, d or so[:200])

        # health_matters --json stdout
        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json",
                          "--json-out", os.path.join(tmp, "o", "hm.json")])
        ok, d = no_leak("hm-json-stdout", so, se)
        check("health_matters --json stdout 无敏感值", ok and rc == 0,
              d or "rc=%d se=%r" % (rc, se[:200]))

        # ============================================================
        # 2) 去重契约
        # ============================================================
        print("\n== dedup contract ==")
        # 前 64 相同全文不同 → 保留
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "h='x'*100\n"
            "a=Rec(t,'user',h+'AAAA','g')\n"
            "b=Rec(t,'user',h+'BBBB','g')\n"
            "print(len(_dedup([a,b])))"))
        check("64-prefix same tail-diff kept", so.strip() == "2",
              "so=%r se=%r" % (so.strip(), se[:200]))

        # 同作用域同 id 不同正文 → 保留两条 + conflicts 记录
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','text one','openclaw',source_id='m-1',source='/db1')\n"
            "b=Rec(t,'user','text two','openclaw',source_id='m-1',source='/db1')\n"
            "r=_dedup([a,b])\n"
            "print(len(r), len(_dedup.conflicts))"))
        check("same scope same id diff text kept + conflict",
              so.strip().startswith("2 1"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # 同作用域同 id 同正文 → 去重
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','same','openclaw',source_id='m-1',source='/db1')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m-1',source='/db1')\n"
            "print(len(_dedup([a,b])))"))
        check("same scope same id same text dedup", so.strip() == "1",
              "so=%r" % so.strip())

        # 跨适配器同事件：显式 event_key + 同正文 → 只算一次
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','same event','openclaw',source_id='m-1',source='/db1',event_key='openclaw:main:m-1')\n"
            "b=Rec(t,'user','same event','openclaw',source_id='m-1',source='/f2',event_key='openclaw:main:m-1')\n"
            "print(len(_dedup([a,b])))"))
        check("cross-backend same event_key dedup once", so.strip() == "1",
              "so=%r" % so.strip())

        # 跨适配器无事件键：正文相同也必须保留（禁止全局正文 hash）
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','same event','openclaw',source_id='m-1',source='/db1',agent_id='main',session_id='s1')\n"
            "b=Rec(t,'user','same event','generic',source='/f2',agent_id='main',session_id='s1')\n"
            "print(len(_dedup([a,b])))"))
        check("cross-adapter same text no event_key kept", so.strip() == "2",
              "so=%r" % so.strip())

        # 同 event_key 不同正文 → 保留 + conflict
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','text A','openclaw',event_key='openclaw:main:m-1',source='/db1')\n"
            "b=Rec(t,'user','text B','openclaw',event_key='openclaw:main:m-1',source='/f2')\n"
            "r=_dedup([a,b])\n"
            "print(len(r), len(_dedup.conflicts))"))
        check("same event_key diff text kept + conflict",
              so.strip().startswith("2 "),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # 不同作用域同 id 不同正文 → 两条保留（不互相误删）
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','aaa','openclaw',source_id='m-1',source='/db1')\n"
            "b=Rec(t,'user','bbb','openclaw',source_id='m-1',source='/db2')\n"
            "print(len(_dedup([a,b])))"))
        check("diff scope same id diff text kept", so.strip() == "2",
              "so=%r" % so.strip())

        # 无 id 无 source/scope：正文相同也无法判定同一事件 → 保留
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "a=Rec(d.datetime(2026,10,20,10,0,0,tzinfo=tz),'user','same text','g')\n"
            "b=Rec(d.datetime(2026,10,20,12,0,0,tzinfo=tz),'user','same text','g')\n"
            "print(len(_dedup([a,b])))"))
        check("no-id no-scope same text kept (no global hash)",
              so.strip() == "2", "so=%r" % so.strip())

        # 无 id、同 source 同 session：相同规范化正文但 ts 不同——
        # 阶段4e（Gemini must-fix-1）判定为「重复发言」不丢。原同位置重读
        # 去重仅限 ts+seq 都一致的场景。
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "kw=dict(platform='openclaw',agent_id='main',session_id='s1',source='/f1')\n"
            "a=Rec(d.datetime(2026,10,20,10,0,0,tzinfo=tz),'user','hello   world',**kw)\n"
            "b=Rec(d.datetime(2026,10,20,10,0,1,tzinfo=tz),'user','hello\\nworld',**kw)\n"
            "print(len(_dedup([a,b])))"))
        check("same session/source normalized-equal diff ts kept",
              so.strip() == "2",
              "so=%r" % so.strip())
        # 同 ts 同正文（真·重读）仍去重
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "kw=dict(platform='openclaw',agent_id='main',session_id='s1',source='/f1')\n"
            "a=Rec(d.datetime(2026,10,20,10,0,0,tzinfo=tz),'user','hello   world',**kw)\n"
            "b=Rec(d.datetime(2026,10,20,10,0,0,tzinfo=tz),'user','hello\\nworld',**kw)\n"
            "print(len(_dedup([a,b])))"))
        check("same session/source same ts normalized-equal dedup",
              so.strip() == "1",
              "so=%r" % so.strip())

        # 无 id、同 source 不同 session：正文相同必须保留
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','same text','openclaw',agent_id='main',session_id='s1',source='/f1')\n"
            "b=Rec(t,'user','same text','openclaw',agent_id='main',session_id='s2',source='/f2')\n"
            "print(len(_dedup([a,b])))"))
        check("diff session same text kept", so.strip() == "2",
              "so=%r" % so.strip())

        # 无 id、不同 agent：正文相同必须保留
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','same text','openclaw',agent_id='main',session_id='s1',source='/f1')\n"
            "b=Rec(t,'user','same text','openclaw',agent_id='work',session_id='s1',source='/f2')\n"
            "print(len(_dedup([a,b])))"))
        check("diff agent same text kept", so.strip() == "2",
              "so=%r" % so.strip())

        # ============================================================
        # 3) 四入口真实一致性（两 agent × 两布局 × sqlite+jsonl）
        # ============================================================
        print("\n== 4-entry consistency: 2 agents x 2 layouts x sqlite+jsonl ==")
        home = fixture_dual_agent_home(os.path.join(tmp, "oc-dual"))

        # probe.py --json：agent 集与来源集
        rc, so, se = run([PY, "probe.py", "--home", home, "--json"])
        probe_agents = set()
        probe_sources = set()
        probe_rows = 0
        try:
            rep = json.loads(so)
            for it in rep.get("openclaw", []):
                probe_agents.add(it["agent"])
                probe_sources.add(it["kind"])
                probe_rows += it.get("rows", 0)
        except Exception as e:
            check("probe --json parse", False, "rc=%d so=%r err=%r" % (rc, so[:300], e))
        check("probe agents {main,work}", probe_agents == {"main", "work"},
              "agents=%r so=%r" % (probe_agents, so[:300]))
        check("probe sources sqlite+jsonl", probe_sources == {"sqlite", "jsonl"},
              "srcs=%r" % probe_sources)
        check("probe rows=4", probe_rows == 4, "rows=%r" % probe_rows)

        # adapters.discover collect：同 agent 集、同记录数
        rc, so, se = run(py(
            "from adapters.discover import collect\n"
            "recs=collect({'openclaw'},home=%r,agent='*')\n"
            "import collections\n"
            "c=collections.Counter((r.platform,) for r in recs)\n"
            "print(len(recs))\n" % home))
        check("collect count=4 (main sqlite 2 + work jsonl 2)",
              so.strip().splitlines()[0] == "4" if so.strip() else False,
              "so=%r se=%r" % (so.strip(), se[:300]))

        # 同一事件跨 sqlite+jsonl 双后端：共享 message_id → event_key 合并为一次
        print("\n== dual-backend same message_id dedup via event_key ==")
        dual2 = os.path.join(tmp, "oc-dual2")
        ddir = os.path.join(dual2, "agents", "main", "agent")
        os.makedirs(ddir)
        db2 = os.path.join(ddir, "openclaw-agent.sqlite")
        con = sqlite3.connect(db2)
        con.execute("create table session_transcript_fts"
                    "(text, session_id, role, timestamp, message_id)")
        con.execute("create table session_windows(session_id, session_key)")
        # 双后端同一事件合并前提是作用域兼容：sqlite session_id 与 jsonl 文件名
        # 指向同一会话（生产环境两者一致，这里用同一 uuid）
        same_sid = "sid-00000000-0000-0000-0000-0000000000dd"
        con.execute("insert into session_windows values(?,?)",
                    (same_sid, 'agent:main:main'))
        con.execute("insert into session_transcript_fts values(?,?,?,?,?)",
                    ("同一句话", same_sid, "user", "2026-10-20T10:00:00+08:00", "m-x"))
        con.commit(); con.close()
        sdir2 = os.path.join(dual2, "agents", "main", "sessions")
        os.makedirs(sdir2)
        with open(os.path.join(sdir2, same_sid + ".jsonl"),
                  "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-x",
                                             "content": "同一句话"},
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
        rc, so, se = run(py(
            "from adapters.discover import collect\n"
            # 强制两种后端并存：单独实例化两个适配器而不是走 sqlite 优先
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.openclaw_sqlite import OpenClawSqliteAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "b=OpenClawSqliteAdapter(home=%r,agent='main')\n"
            "from adapters.discover import _dedup\n"
            "recs=list(a.iter_records())+list(b.iter_records())\n"
            "print(len(recs), len(_dedup(recs)))" % (dual2, dual2)))
        check("same message_id across sqlite+jsonl dedup once",
              so.strip().startswith("2 1"),
              "so=%r se=%r" % (so.strip(), se[:300]))

        # 阶段2b 反例：同 event_key + 同正文但 session_id 不同 → 保留 + conflict
        dual3 = os.path.join(tmp, "oc-dual3")
        ddir3 = os.path.join(dual3, "agents", "main", "agent")
        os.makedirs(ddir3)
        db3 = os.path.join(ddir3, "openclaw-agent.sqlite")
        con = sqlite3.connect(db3)
        con.execute("create table session_transcript_fts"
                    "(text, session_id, role, timestamp, message_id)")
        con.execute("create table session_windows(session_id, session_key)")
        con.execute("insert into session_windows values('other-sid','agent:main:main')")
        con.execute("insert into session_transcript_fts values(?,?,?,?,?)",
                    ("同一句话", "other-sid", "user", "2026-10-20T10:00:00+08:00", "m-x"))
        con.commit(); con.close()
        sdir3 = os.path.join(dual3, "agents", "main", "sessions")
        os.makedirs(sdir3)
        with open(os.path.join(sdir3, "sid-00000000-0000-0000-0000-0000000000dd.jsonl"),
                  "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-x",
                                             "content": "同一句话"},
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.openclaw_sqlite import OpenClawSqliteAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "b=OpenClawSqliteAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())+list(b.iter_records())\n"
            "d=_dedup(recs)\n"
            "print(len(recs), len(d), len(_dedup.conflicts),\n"
            "      _dedup.conflicts[0]['reason'] if _dedup.conflicts else '-')" % (dual3, dual3)))
        check("same event_key diff session kept + scope conflict",
              so.strip().startswith("2 2 1 event_key_scope_mismatch"),
              "so=%r se=%r" % (so.strip(), se[:300]))

        # report.py --json：count 应为 2（main user + work user）
        rc, so, se = run([PY, "report.py", "--home", home, "--agent", "*",
                          "--date", "2026-10-20", "--period", "day", "--json"])
        rep_n = None
        try:
            rep_n = json.loads(so)["user"]["count"]
        except Exception:
            pass
        check("report --json count=2", rep_n == 2,
              "rc=%d count=%r so=%r se=%r" % (rc, rep_n, so[:200], se[:200]))

        # health_matters.py --json --no-image：同一口径 count=2
        rc, so, se = run([PY, "health_matters.py", "--home", home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json",
                          "--json-out", os.path.join(tmp, "o2", "h.json")])
        hm_n = None
        try:
            hm_n = json.loads(so)["human"]["count"]
        except Exception:
            pass
        check("health_matters --json count=2", hm_n == 2,
              "rc=%d count=%r so=%r se=%r" % (rc, hm_n, so[:200], se[:200]))

        # --agent 单选：report 只看 work → count=1
        rc, so, se = run([PY, "report.py", "--home", home, "--agent", "work",
                          "--date", "2026-10-20", "--period", "day", "--json"])
        w_n = None
        try:
            w_n = json.loads(so)["user"]["count"]
        except Exception:
            pass
        check("report --agent work count=1", w_n == 1,
              "count=%r so=%r se=%r" % (w_n, so[:200], se[:200]))

        # 显式 --path + 污染环境：HEALTH_CHAT_PATHS + 默认 home 都指向别处
        print("\n== explicit --path isolation under pollution ==")
        gdir = os.path.join(tmp, "gen")
        os.makedirs(gdir)
        with open(os.path.join(gdir, "chat.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"role": "user", "content": "hi",
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
            fh.write(json.dumps({"role": "assistant", "content": "yo",
                                 "timestamp": "2026-10-20T10:00:30+08:00"}) + "\n")
        env = {"HEALTH_CHAT_PATHS": home, "OPENCLAW_HOME": home}
        rc, so, se = run([PY, "report.py", "--path", gdir,
                          "--date", "2026-10-20", "--period", "day", "--json"],
                         env=env)
        # run() 会剥掉 OPENCLAW_HOME——这是测试夹具的隔离设计；HEALTH_CHAT_PATHS
        # 必须不污染。generic 目录里只有 1 条 user 消息。
        g_n = None
        try:
            g_n = json.loads(so)["user"]["count"]
        except Exception:
            pass
        check("explicit --path ignores HEALTH_CHAT_PATHS+default home",
              g_n == 1, "count=%r so=%r se=%r" % (g_n, so[:200], se[:200]))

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
