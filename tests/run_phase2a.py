# -*- coding: utf-8 -*-
"""阶段 2a 回归：稳定事件键 + 结构化冲突可见性。

零依赖、纯标准库。直接跑：``python tests/run_phase2a.py``
覆盖：
  * trajectory 事件获得稳定 source_id + canonical event_key（带 scope）
  * live/trajectory/zst/sqlite/jsonl 跨后端同事件去重（经 event_key）
  * 同键异文冲突 → _dedup.conflicts 结构化（dict，含 reason/platform/event_key/scope）
  * collect.conflicts 与 collect.errors 同步暴露
  * report --json 默认输出脱敏后的 dedup 元数据，不含原文/真实路径
  * health_matters --json 同样输出 dedup 块
  * 数据为空 / 适配器部分失败时，错误结构不被破坏（errors 仍可读）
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


def fixture_trajectory(base):
    """造一个只有 trajectory 的 openclaw home（无 live jsonl）。"""
    sdir = os.path.join(base, "agents", "main", "sessions")
    os.makedirs(sdir)
    sid = "00000000-0000-0000-0000-0000000000aa"
    fp = os.path.join(sdir, sid + ".trajectory.jsonl")
    with open(fp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "session.started", "runId": "r1",
                             "data": {"trigger": "user"},
                             "ts": "2026-10-20T09:59:00+08:00"}) + "\n")
        fh.write(json.dumps({"type": "prompt.submitted", "runId": "r1",
                             "data": {"prompt": "看下今天的进度"},
                             "ts": "2026-10-20T10:00:00+08:00"}) + "\n")
        fh.write(json.dumps({"type": "model.completed", "runId": "r1",
                             "data": {"assistantTexts": ["进度正常"]},
                             "ts": "2026-10-20T10:00:10+08:00"}) + "\n")
    return base


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-2a-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) trajectory 事件带稳定身份（source_id + scoped event_key）
        # ============================================================
        print("\n== trajectory stable identity ==")
        home = fixture_trajectory(os.path.join(tmp, "traj"))
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "for r in a.iter_records():\n"
            "    print('|'.join([r.role, r.source_id or '-', r.event_key or '-', r.agent_id or '-', r.session_id or '-']))" % home))
        lines = [l for l in so.splitlines() if l.strip()]
        check("trajectory yields records", len(lines) == 2,
              "lines=%r se=%r" % (lines, se[:200]))
        has_sid = all("r1:" in l.split("|")[1] for l in lines)
        has_ek = all(l.split("|")[2].startswith("openclaw-traj:main:") for l in lines)
        has_scope = all(l.split("|")[3] == "main" and l.split("|")[4] for l in lines)
        check("trajectory source_id present", has_sid, "lines=%r" % lines)
        check("trajectory event_key scoped", has_ek, "lines=%r" % lines)
        check("trajectory agent/session scope filled", has_scope,
              "lines=%r" % lines)

        # 同一文件重读两次 → source_id 稳定（同一 id），可跨次去重
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "r1=list(a.iter_records());r2=list(a.iter_records())\n"
            "d=_dedup(r1+r2)\n"
            "print(len(r1),len(d))" % home))
        check("re-read trajectory dedups to same count",
              so.strip().startswith("2 2"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 2) 跨后端同 event_key 去重 + 同键异文 conflict
        # ============================================================
        print("\n== cross-backend dedup/conflict ==")
        # 阶段2b：同 event_key 跨后端合并要求作用域兼容（platform/agent/session）。
        # live+sqlite 都是 openclaw → 同 scope 兼容可合并；generic 平台不同 → 不合并。
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            # live 侧（agent/session 与 sqlite 一致才是同事件）
            "a=Rec(t,'user','same body','openclaw',source_id='m-1',source='/live.jsonl',event_key='openclaw:main:m-1',agent_id='main',session_id='s1')\n"
            # sqlite 侧，同 message_id
            "b=Rec(t,'user','same body','openclaw',source_id='m-1',source='/db.sqlite',event_key='openclaw:main:m-1',agent_id='main',session_id='s1')\n"
            # generic 后端：平台不同，同 event_key+正文也不可合并
            "c=Rec(t,'user','same body','generic',source_id='m-1',source='/g.jsonl',event_key='openclaw:main:m-1',agent_id='main',session_id='s1')\n"
            "print(len(_dedup([a,b,c])))"))
        check("live+sqlite same scope dedup + generic cross-platform kept",
              so.strip() == "2", "so=%r se=%r" % (so.strip(), se[:200]))

        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "a=Rec(t,'user','body A','openclaw',source_id='m-1',source='/live.jsonl',event_key='openclaw:main:m-1')\n"
            "b=Rec(t,'user','body B','openclaw',source_id='m-1',source='/db.sqlite',event_key='openclaw:main:m-1')\n"
            "r=_dedup([a,b])\n"
            "c=_dedup.conflicts[0] if _dedup.conflicts else {}\n"
            "print(len(r), c.get('reason'), c.get('platform'), bool(c.get('event_key')))"))
        check("same event_key diff text -> conflict dict",
              so.strip().startswith("2 event_key_mismatch openclaw True"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 3) collect.conflicts 暴露 + 适配器失败不破坏结构
        # ============================================================
        print("\n== collect.conflicts exposure ==")
        rc, so, se = run(py(
            "import datetime as d\n"
            "from adapters.base import Adapter, Rec\n"
            "import adapters.discover\n"
            "D=sys.modules['adapters.discover']\n"
            "tz=d.timezone(d.timedelta(hours=8))\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=tz)\n"
            "class A(Adapter):\n"
            "    platform='openclaw'\n"
            "    def available(self): return True\n"
            "    def iter_records(self):\n"
            "        yield Rec(t,'user','x','openclaw',source_id='m-1',source='/s1',event_key='openclaw:main:m-1')\n"
            "        yield Rec(t,'user','y','openclaw',source_id='m-1',source='/s2',event_key='openclaw:main:m-1')\n"
            "class Boom(Adapter):\n"
            "    platform='codex'\n"
            "    def available(self): return True\n"
            "    def iter_records(self):\n"
            "        raise RuntimeError('kaput')\n"
            "        yield\n"
            "D.known_adapters=lambda h=None,a='main',paths=None,**_kw:[A(),Boom()]\n"
            "recs=D.collect()\n"
            "print(len(recs), len(D._dedup.conflicts), len(D.collect.errors))\n"
            "print(D._dedup.conflicts[0].get('reason') if D._dedup.conflicts else '-')"))
        check("collect.conflicts populated + adapter error kept",
              "2 1 1" in so and "event_key_mismatch" in so,
              "so=%r se=%r" % (so.strip(), se[:300]))

        # ============================================================
        # 4) report --json 默认带脱敏 dedup 元数据（不泄原文/路径）
        # ============================================================
        print("\n== report --json dedup safe output ==")
        # 造一个 home，两条同 message_id 不同正文
        h2 = os.path.join(tmp, "leak2")
        sdir = os.path.join(h2, "agents", "main", "sessions")
        os.makedirs(sdir)
        SECRET_PATH = r"C:\Users\SecNameX\q.txt"
        with open(os.path.join(sdir, "sid-00000000-0000-0000-0000-0000000000l2.jsonl"),
                  "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-A",
                                             "content": "第一条 " + SECRET_PATH},
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-A",
                                             "content": "同id但不同正文 ou_aaaa11112222bbbb"},
                                 "timestamp": "2026-10-20T10:00:01+08:00"}) + "\n")
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "assistant", "id": "m-B",
                                             "content": "ok"},
                                 "timestamp": "2026-10-20T10:00:30+08:00"}) + "\n")
        rc, so, se = run([PY, "report.py", "--home", h2,
                          "--date", "2026-10-20", "--period", "day",
                          "--json", "--verbose"])
        check("report rc=0", rc == 0, "rc=%d se=%r" % (rc, se[:200]))
        try:
            body = json.loads(so)
            dedup = (body.get("dedup") or {})
            confs = dedup.get("conflicts") or []
        except Exception:
            body, confs = {}, []
        check("report --json dedup.conflicts exists",
              isinstance(confs, list) and len(confs) >= 1,
              "dedup=%r" % (body.get("dedup") if isinstance(body, dict) else None))
        leak_hit = False
        for s in ("SecNameX", SECRET_PATH, "ou_aaaa11112222bbbb"):
            if s and s in so:
                leak_hit = True
        check("report --json no leak in dedup block", not leak_hit,
              "so tail=%r" % so[-400:])

        # health_matters --json 也带 dedup
        rc, so, se = run([PY, "health_matters.py", "--home", h2, "--agent", "*",
                          "--date", "2026-10-20", "--no-image", "--json"])
        try:
            body = json.loads(so)
            has_dedup = "dedup" in body and isinstance(body["dedup"], dict)
        except Exception:
            has_dedup = False
        check("health_matters --json dedup block present",
              rc == 0 and has_dedup, "rc=%d so=%r" % (rc, so[:300]))

        # ============================================================
        # 5) 空数据 + 部分失败：错误结构仍完整
        # ============================================================
        print("\n== empty + partial failure keeps error struct ==")
        empty = os.path.join(tmp, "empty3"); os.makedirs(empty)
        rc, so, se = run([PY, "report.py", "--home", empty,
                          "--date", "2026-10-20", "--period", "day", "--json"])
        check("empty -> exit=2 + no json", rc == 2 and so.strip() == "",
              "rc=%d so=%r" % (rc, so[:200]))
        rc, so, se = run(py(
            "import adapters.discover\n"
            "D=sys.modules['adapters.discover']\n"
            "D.known_adapters=lambda h=None,a='main',paths=None,**_kw:[]\n"
            "recs=D.collect()\n"
            "print(len(recs), D._dedup.conflicts == [], D.collect.errors == [])"))
        check("empty collect returns empty lists not crash",
              so.strip().startswith("0 True True"),
              "so=%r se=%r" % (so.strip(), se[:200]))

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

