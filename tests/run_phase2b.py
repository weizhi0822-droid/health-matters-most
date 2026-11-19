# -*- coding: utf-8 -*-
"""阶段 2b 回归：事件键作用域化 + 轨迹稳定身份 + 默认脱敏。

零依赖、纯标准库。直接跑：``python tests/run_phase2b.py``
覆盖（真实适配器与 CLI 出口，不只内部函数）：
  * event_key 作用域：同键同文跨 scope 保留 + scope_mismatch 冲突；
                      同 scope 同键同文可合并（跨后端）
  * trajectory 去 ordinal：原生 id 优先；无 id 时按 (runId,type,正文,ts)
    hash 稳定；插入/重排/跨文件重放不把不同事件误合并
  * health_matters --json 默认 dedup 元数据已脱敏（mask 应用到 event_key /
    source_id / agent_id / session_id / 路径 / 长数字 / open_id / token）；
    --raw 才透传原值
  * 冲突 scope 元数据含 backend / same_source，不含真实 source 路径
  * report HTML：冲突/枚举可见文本全中文，技术原值只进 title=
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


def fixture_dual_backend(base, sqlite_sid, jsonl_sid, mid, body):
    """造 openclaw sqlite + jsonl 双后端，同一 message_id。"""
    ddir = os.path.join(base, "agents", "main", "agent")
    os.makedirs(ddir)
    db = os.path.join(ddir, "openclaw-agent.sqlite")
    con = sqlite3.connect(db)
    con.execute("create table session_transcript_fts"
                "(text, session_id, role, timestamp, message_id)")
    con.execute("create table session_windows(session_id, session_key)")
    con.execute("insert into session_windows values(?,?)",
                (sqlite_sid, 'agent:main:main'))
    con.execute("insert into session_transcript_fts values(?,?,?,?,?)",
                (body, sqlite_sid, "user", "2026-10-20T10:00:00+08:00", mid))
    con.commit(); con.close()
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    with open(os.path.join(sdir, jsonl_sid + ".jsonl"), "w",
              encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "message",
                             "message": {"role": "user", "id": mid,
                                         "content": body},
                             "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
    return base


def write_traj(fp, lines):
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "w", encoding="utf-8") as fh:
        for o in lines:
            fh.write(json.dumps(o) + "\n")


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-2b-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) event_key 作用域化：跨 scope 同键不同事件 → 保留 + conflict
        # ============================================================
        print("\n== event_key scope: cross-scope kept ==")
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            # 同 event_key+同正文 但 session 不同 → 保留
            "a=Rec(t,'user','same','openclaw',source_id='m',source='/s1',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-A')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m',source='/s2',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-B')\n"
            "r=_dedup([a,b]);c=_dedup.conflicts[0] if _dedup.conflicts else {}\n"
            "print(len(r), c.get('reason'))"))
        check("same event_key+text diff session kept + scope_mismatch",
              so.strip().startswith("2 event_key_scope_mismatch"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            # 同 event_key+同正文 但 agent 不同
            "a=Rec(t,'user','same','openclaw',source_id='m',source='/s1',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-A')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m',source='/s2',"
            "      event_key='openclaw:main:m',agent_id='other',session_id='s-A')\n"
            "r=_dedup([a,b]);c=_dedup.conflicts[0] if _dedup.conflicts else {}\n"
            "print(len(r), c.get('reason'))"))
        check("same event_key+text diff agent kept + scope_mismatch",
              so.strip().startswith("2 event_key_scope_mismatch"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # 同 scope 同 event_key+同文 → 仍合并（兼容用例不破坏）
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "a=Rec(t,'user','same','openclaw',source_id='m',source='/live',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-A')\n"
            "b=Rec(t,'user','same','openclaw',source_id='m',source='/db',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-A')\n"
            "print(len(_dedup([a,b])))"))
        check("same scope same event_key+text dedup once",
              so.strip() == "1", "so=%r se=%r" % (so.strip(), se[:200]))

        # 真实双后端 fixture：sqlite session 与 jsonl session 一致 → 合并
        print("\n== real dual-backend merge vs split ==")
        h1 = fixture_dual_backend(os.path.join(tmp, "db1"),
                                  sqlite_sid="sid-aa",
                                  jsonl_sid="sid-aa",
                                  mid="m-1", body="同一句话")
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.openclaw_sqlite import OpenClawSqliteAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "b=OpenClawSqliteAdapter(home=%r,agent='main')\n"
            "r=list(a.iter_records())+list(b.iter_records())\n"
            "print(len(r), len(_dedup(r)))" % (h1, h1)))
        check("real sqlite+jsonl same sid+mid dedup",
              so.strip().startswith("2 1"), "so=%r se=%r" % (so.strip(), se[:200]))

        h2 = fixture_dual_backend(os.path.join(tmp, "db2"),
                                  sqlite_sid="sid-BB",
                                  jsonl_sid="sid-AA",
                                  mid="m-1", body="同一句话")
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.openclaw_sqlite import OpenClawSqliteAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "b=OpenClawSqliteAdapter(home=%r,agent='main')\n"
            "r=list(a.iter_records())+list(b.iter_records())\n"
            "d=_dedup(r)\n"
            "print(len(r), len(d), len(_dedup.conflicts),"
            "      _dedup.conflicts[0]['reason'] if _dedup.conflicts else '-')"
            % (h2, h2)))
        check("real sqlite+jsonl diff sid kept + conflict",
              so.strip().startswith("2 2 1 event_key_scope_mismatch"),
              "so=%r se=%r" % (so.strip(), se[:300]))

        # ============================================================
        # 2) trajectory 稳定身份：原生 id 优先；无 id 时正文+ts hash
        # ============================================================
        print("\n== trajectory stable identity ==")
        tdir = os.path.join(tmp, "trajid")
        fp = os.path.join(tdir, "agents", "main", "sessions",
                          "00000000-0000-0000-0000-0000000000aa.trajectory.jsonl")
        # 带原生 eventId
        write_traj(fp, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1", "eventId": "e-1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
            {"type": "model.completed", "runId": "r1", "eventId": "e-2",
             "data": {"assistantTexts": ["ok"]},
             "ts": "2026-10-20T10:00:10+08:00"},
        ])
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "for r in a.iter_records(): print(r.role, r.source_id)" % tdir))
        check("traj uses native eventId when present",
              "user traj:r1:prompt.submitted:e-1" in so
              and "assistant traj:r1:model.completed:e-2" in so,
              "so=%r se=%r" % (so, se[:200]))

        # 无 id：同文件反复读 → source_id 稳定
        fp2 = os.path.join(tdir, "agents", "main", "sessions",
                           "00000000-0000-0000-0000-0000000000ab.trajectory.jsonl")
        write_traj(fp2, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
            {"type": "model.completed", "runId": "r1",
             "data": {"assistantTexts": ["ok"]},
             "ts": "2026-10-20T10:00:10+08:00"},
        ])
        # 删掉带 id 那份，避免影响
        os.unlink(fp)
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "r1=[(x.role,x.source_id) for x in a.iter_records()]\n"
            "a2=OpenClawAdapter(home=%r,agent='main')\n"
            "r2=[(x.role,x.source_id) for x in a2.iter_records()]\n"
            "print(r1==r2, r1)" % (tdir, tdir)))
        check("no-id traj reread keeps stable source_id",
              so.strip().startswith("True"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # 插入一条 prompt 到前面：AAA 的 source_id 改变（行号移位）。
        # 阶段2c 保守契约：宁多留不误删——同一事件被当成新事件，
        # 但不同事件绝不会被错误合并。
        write_traj(fp2, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "INJ"}, "ts": "2026-10-20T09:59:30+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
            {"type": "model.completed", "runId": "r1",
             "data": {"assistantTexts": ["ok"]},
             "ts": "2026-10-20T10:00:10+08:00"},
        ])
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "for r in a.iter_records():\n"
            "    if r.text.strip()=='AAA':\n"
            "        print('AAA ->', r.source_id)" % tdir))
        # 阶段2c：source_id 含行号；插入后行号 +1（变 2），不再是 h… 开头的
        # 稳定 hash。预期格式 traj:r1:prompt.submitted:<line>#h<sha>
        check("insert before: AAA source_id carries line_no (conservative)",
              "AAA -> traj:r1:prompt.submitted:2#h" in so,
              "so=%r se=%r" % (so, se[:200]))
        # 重排（model.completed 与 prompt 换序）：AAA 行号从 1 变 2，
        # 保守契约下同文件重读依然稳定，但插入/重排会让同一事件得新 id。
        write_traj(fp2, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "model.completed", "runId": "r1",
             "data": {"assistantTexts": ["ok"]},
             "ts": "2026-10-20T10:00:10+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ])
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "for r in a.iter_records():\n"
            "    if r.text.strip()=='AAA': print('reorder:',r.source_id)" % tdir))
        # 预期 traj:r1:prompt.submitted:<line>#h<sha>
        check("reorder keeps AAA source_id structured (line#h…)",
              "traj:r1:prompt.submitted:2#h" in so,
              "so=%r se=%r" % (so, se[:200]))

        # 跨文件 replay：同一事件写进两个 trajectory 文件 → 同一 source_id
        # 但 session 不同（不同文件名）→ _dedup 保留两条（作用域不兼容）
        tdir2 = os.path.join(tmp, "trajreplay")
        fpA = os.path.join(tdir2, "agents", "main", "sessions",
                           "00000000-0000-0000-0000-0000000000aa.trajectory.jsonl")
        fpB = os.path.join(tdir2, "agents", "main", "sessions",
                           "00000000-0000-0000-0000-0000000000bb.trajectory.jsonl")
        common = [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ]
        write_traj(fpA, common)
        write_traj(fpB, common)
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())\n"
            "print(len(recs), len(_dedup(recs)))\n"
            "for r in recs: print(r.session_id, r.source_id)" % tdir2))
        # 两个 trajectory 文件同一 AAA：source_id 相同（都是正文 hash），但
        # session 不同 → dedup 保留 2 条（作用域不兼容，cross-file 不误合并）
        check("cross-file replay: same sid diff session kept",
              so.strip().splitlines()[0].startswith("2 2"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 3) health_matters --json dedup 默认脱敏（mask 应用到所有元数据）
        # ============================================================
        print("\n== health_matters --json dedup masked ==")
        leak_home = os.path.join(tmp, "hmleak")
        sdir = os.path.join(leak_home, "agents", "main", "sessions")
        os.makedirs(sdir)
        SECRET_P = r"C:\Users\SecNameX\q.txt"
        SECRET_OID = "ou_aaaa11112222bbbb"
        SECRET_PHONE = "13812345678"
        with open(os.path.join(sdir,
                               "sid-00000000-0000-0000-0000-0000000000l2.jsonl"),
                  "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-A",
                                             "content": "一 " + SECRET_P},
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-A",
                                             "content": "二 " + SECRET_OID
                                                        + " " + SECRET_PHONE},
                                 "timestamp": "2026-10-20T10:00:01+08:00"}) + "\n")
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "assistant", "id": "m-B",
                                             "content": "ok"},
                                 "timestamp": "2026-10-20T10:00:30+08:00"}) + "\n")
        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json", "--verbose"])
        check("hm --json rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:200]))
        try:
            body = json.loads(so)
            confs = (body.get("dedup") or {}).get("conflicts") or []
        except Exception:
            body, confs = {}, []
        check("hm dedup.conflicts exists", isinstance(confs, list) and confs,
              "dedup=%r" % (body.get("dedup") if isinstance(body, dict) else None))
        # event_key 与 source_id 默认值不应含 ou_/手机号/真实路径
        joined = json.dumps(body, ensure_ascii=False)
        leak = [s for s in (SECRET_P, SECRET_OID, SECRET_PHONE, "SecNameX")
                if s in joined]
        check("hm --json dedup block no leak", not leak,
              "leak=%r confs=%r" % (leak, confs[:1]))

        # --raw 开关：脱敏关闭后，event_key/source_id 透传原值
        rc, so, se = run([PY, "health_matters.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--no-image", "--json", "--raw", "--verbose"])
        try:
            body2 = json.loads(so)
            confs2 = (body2.get("dedup") or {}).get("conflicts") or []
        except Exception:
            body2, confs2 = {}, []
        # raw 模式下 source_id 应透出原值 "m-A"（而不是被 mask 后的串）
        has_raw_sid = any((c.get("source_id") == "m-A") for c in confs2)
        check("hm --json --raw exposes raw source_id",
              rc == 0 and has_raw_sid,
              "rc=%d confs=%r se=%r" % (rc, confs2[:2], se[:200]))

        # ============================================================
        # 4) 冲突 scope 元数据（platform/agent/session/backend/same_source）
        # ============================================================
        print("\n== conflict scope audit metadata ==")
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "a=Rec(t,'user','x','openclaw',source_id='m',"
            "      source=r'C:\\sq\\a.sqlite',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-A')\n"
            "b=Rec(t,'user','x','openclaw',source_id='m',"
            "      source='/live/s1.jsonl',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-B')\n"
            "_dedup([a,b])\n"
            "c=_dedup.conflicts[0]\n"
            "sc=c.get('scope') or {}\n"
            "print(c.get('reason'), sc.get('backend'), sc.get('same_source'),"
            "      bool(c.get('agent_id')), bool(c.get('session_id')))"))
        # backend 为当前记录的 source 类型（jsonl），same_source=False（不同源）
        check("conflict scope has backend+same_source+agent+session",
              "jsonl" in so and "False" in so and "True True" in so,
              "so=%r se=%r" % (so, se[:200]))

        # 不输出真实路径：conflict dict 里不许出现 'C:\\sq\\a.sqlite' 字面量
        rc, so, se = run(py(
            "import datetime as d, json\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "a=Rec(t,'user','x','openclaw',source_id='m',"
            "      source=r'C:\\sq\\a.sqlite',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-A')\n"
            "b=Rec(t,'user','x','openclaw',source_id='m',"
            "      source='/live/s1.jsonl',"
            "      event_key='openclaw:main:m',agent_id='main',session_id='s-B')\n"
            "_dedup([a,b])\n"
            "print(json.dumps(_dedup.conflicts,ensure_ascii=False))"))
        no_path = ("a.sqlite" not in so) and ("s1.jsonl" not in so) \
                  and ("C:\\sq" not in so) and ("/live" not in so)
        check("conflict dict contains no raw source path",
              no_path, "so=%r" % so[:300])

        # ============================================================
        # 5) report HTML 可见文本全中文（技术原值仅 title=）
        # ============================================================
        print("\n== report HTML dedup section chinese-only ==")
        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day",
                          "--out", os.path.join(tmp, "report-427.html")])
        check("report rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:200]))
        # 找到 html 路径，检查 dedup section
        out_html = so.strip().splitlines()[-1]
        with open(out_html, encoding="utf-8") as fh:
            doc = fh.read()
        # 可见区域：不能出现裸 reason token / event_key= / source_id=
        # 但要能出现中文名「同键异文」「同键跨域」
        body_text = re.sub(r"<[^>]+>", "", doc)
        vis_bad = []
        for tok in ("event_key_mismatch", "event_key_scope_mismatch",
                    "source_id_mismatch", "adapter_error",
                    "event_key=", "source_id="):
            if tok in body_text:
                vis_bad.append(tok)
        check("report HTML no bare english keys in visible text",
              not vis_bad, "bad=%r" % vis_bad)
        # 至少一个中文 reason
        check("report HTML shows chinese reason labels",
              ("同键" in body_text) or ("冲突" in body_text),
              "sample=%r" % body_text[:500])

        # ============================================================
        # 6) 端到端：collect → report --json → health_matters --json 全链
        # ============================================================
        print("\n== end-to-end masked exits ==")
        rc, so, se = run([PY, "report.py", "--home", leak_home,
                          "--agent", "*", "--date", "2026-10-20",
                          "--period", "day", "--json", "--verbose"])
        try:
            body = json.loads(so)
            confs = (body.get("dedup") or {}).get("conflicts") or []
        except Exception:
            body, confs = {}, []
        leak2 = [s for s in (SECRET_P, SECRET_OID, SECRET_PHONE, "SecNameX")
                 if s in so]
        check("report --json dedup no leak end-to-end",
              rc == 0 and isinstance(confs, list) and not leak2,
              "rc=%d leak=%r" % (rc, leak2))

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
