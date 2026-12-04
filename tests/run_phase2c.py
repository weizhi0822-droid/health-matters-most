# -*- coding: utf-8 -*-
"""阶段 2c 回归：trajectory 无原生 ID 时的保守身份契约。

零依赖、纯标准库。直接跑：``python tests/run_phase2c.py``

阶段2b 末遗留 P1：两个不同的 ``prompt.submitted`` 事件正文、timestamp、
runId、type 全同且无原生 id 时，``_iter_trajectory`` 用 sha1(正文|ts) 生成
相同 ``source_id``，``_dedup`` 错误合并为 1 条且不留 conflict。

阶段2c 新契约：
  * 原生 id → ``traj:<runId>:<type>:<id>``，重读/重放同键；
  * 无 id → ``traj:<runId>:<type>:<line>#h<sha1(正文|ts)>``，
    ``line`` 为**同一源文件内**的行号（0-based），同一文件重读稳定；
    同文同 ts 的两个不同事件行号不同 → 各留各的，绝不误合并；
    跨文件 replay 由 ``session_id`` scope 判异 → 保留两条 + scope 冲突；
    ``identity_uncertain=True`` 标记，禁止依赖「跨源正文同即合并」。
  * 插入/重排会让行号变，可能把同一事件当新事件——**宁多留不误删**。

测试必须真实走 ``OpenClawAdapter.iter_records`` → ``collect`` → ``_dedup``
全链，不只测内部函数。
"""
import datetime as dt
import json
import os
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


def write_traj(fp, lines):
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "w", encoding="utf-8") as fh:
        for o in lines:
            fh.write(json.dumps(o) + "\n")


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-2c-")
    try:
        print("tmp:", tmp)

        # ============================================================
        # 1) 核心 bug：同正文同 ts 两个不同 prompt.submitted → 都保留
        #    （原阶段2b P1：错误合并为 1 且无 conflict）
        # ============================================================
        print("\n== P1: same body+ts two distinct events kept ==")
        home1 = os.path.join(tmp, "p1")
        fp = os.path.join(home1, "agents", "main", "sessions",
                          "sid-00000000-0000-0000-0000-0000000000p1.trajectory.jsonl")
        write_traj(fp, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ])
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())\n"
            "d=_dedup(recs)\n"
            "print(len(recs), len(d), len(_dedup.conflicts))\n"
            "for r in recs:\n"
            "    print(r.role, r.source_id, 'uncertain=', r.identity_uncertain)"
            % home1))
        # iter_records=2, dedup=2 (not 1), conflicts=0 (not a mismatch —
        # these are genuinely different events)
        lines = so.strip().splitlines()
        check("P1: same body+ts two events both kept via real adapter+dedup",
              lines and lines[0].startswith("2 2 0"),
              "so=%r se=%r" % (so.strip(), se[:200]))
        # both records carry identity_uncertain
        check("P1: both records flagged identity_uncertain",
              sum("uncertain= True" in l or "uncertain=True" in l
                  for l in lines) == 2,
              "so=%r" % so)

        # 同 input 再走真实 collect 入口（不只内部 _dedup）
        rc, so, se = run(py(
            "from adapters.discover import collect\n"
            "c=collect(home=%r,agent='main')\n"
            "print(len(c), len(collect.errors), len(collect.conflicts))"
            % home1))
        check("P1: real collect() keeps both events",
              so.strip().startswith("2 0 0"),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 2) 原生 eventId 跨后端仍合并（有 id 的不受影响）
        # ============================================================
        print("\n== native eventId still dedups across replay ==")
        home2 = os.path.join(tmp, "p2")
        fp2 = os.path.join(home2, "agents", "main", "sessions",
                           "sid-00000000-0000-0000-0000-0000000000p2.trajectory.jsonl")
        write_traj(fp2, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1", "eventId": "e-1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
            # same eventId replayed in same trajectory (e.g. rewritten log)
            {"type": "prompt.submitted", "runId": "r1", "eventId": "e-1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ])
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())\n"
            "d=_dedup(recs)\n"
            "print(len(recs), len(d))\n"
            "for r in recs: print(r.source_id, r.identity_uncertain)" % home2))
        check("same eventId replay in same file merged to 1",
              so.strip().splitlines()[0].startswith("2 1"),
              "so=%r se=%r" % (so.strip(), se[:200]))
        check("native-id records not flagged uncertain",
              "False" in so and "True" not in so.replace("False", ""),
              "so=%r" % so)

        # ============================================================
        # 3) 跨文件 replay：同一事件写进两个 session 的 trajectory，
        #    行号即便相同但 session_id 不同 → 保留两条 + scope 冲突
        # ============================================================
        print("\n== cross-file replay kept separate ==")
        home3 = os.path.join(tmp, "p3")
        common = [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ]
        write_traj(os.path.join(home3, "agents", "main", "sessions",
                                "sess-a.trajectory.jsonl"), common)
        write_traj(os.path.join(home3, "agents", "main", "sessions",
                                "sess-b.trajectory.jsonl"), common)
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())\n"
            "d=_dedup(recs)\n"
            "print(len(recs), len(d), len(_dedup.conflicts))\n"
            "for r in recs: print(r.session_id, r.source_id)" % home3))
        # 两条都保留：session_id 不同 → event_key 不同，_dedup 根本不比；
        # 即便 event_key 同字符串，scope_tuple 的 session_id 不同也会判
        # scope_mismatch。关键是「不合并」——冲突可有可无。
        lines3 = so.strip().splitlines()
        check("cross-file replay same content kept both (no merge)",
              lines3 and lines3[0].startswith("2 2")
              and "sess-a" in so and "sess-b" in so,
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 4) 同键异文仍记 source_id_mismatch（原生 id 相同但正文不同）
        # ============================================================
        print("\n== same id diff text kept + conflict ==")
        home4 = os.path.join(tmp, "p4")
        fp4 = os.path.join(home4, "agents", "main", "sessions",
                           "sid-00000000-0000-0000-0000-0000000000p4.trajectory.jsonl")
        write_traj(fp4, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1", "eventId": "e-x",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1", "eventId": "e-x",
             "data": {"prompt": "DIFFERENT"}, "ts": "2026-10-20T10:00:00+08:00"},
        ])
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())\n"
            "d=_dedup(recs)\n"
            "print(len(recs), len(d), len(_dedup.conflicts))\n"
            "for c in _dedup.conflicts: print(c.get('reason'))" % home4))
        check("same eventId diff body kept both + conflict",
              so.strip().splitlines()[0].startswith("2 2")
              and ("mismatch" in so),
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 5) 同文件重读：无 id 事件 source_id 稳定（行号稳定）
        # ============================================================
        print("\n== same file reread: line_no stable ==")
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "r1=[(x.role,x.source_id) for x in a.iter_records()]\n"
            "a2=OpenClawAdapter(home=%r,agent='main')\n"
            "r2=[(x.role,x.source_id) for x in a2.iter_records()]\n"
            "print(r1==r2)" % (home1, home1)))
        check("no-id traj reread same file: source_id stable",
              so.strip() == "True",
              "so=%r se=%r" % (so.strip(), se[:200]))

        # ============================================================
        # 6) 保守性：文件插入一行后，同一事件的行号变 → 会被当成新事件
        #    （多保留，绝不误删）——验证这是「不合并」而非「合并错」
        # ============================================================
        print("\n== insertion shifts line_no -> counted as new (conservative) ==")
        home5 = os.path.join(tmp, "p5")
        fpA = os.path.join(home5, "agents", "main", "sessions",
                           "sid-00000000-0000-0000-0000-0000000000p5.trajectory.jsonl")
        write_traj(fpA, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ])
        rc, so1, _ = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "print([r.source_id for r in a.iter_records()])" % home5))
        # now inject a different event before AAA
        write_traj(fpA, [
            {"type": "session.started", "runId": "r1",
             "data": {"trigger": "user"}, "ts": "2026-10-20T09:59:00+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "INJ"}, "ts": "2026-10-20T09:59:30+08:00"},
            {"type": "prompt.submitted", "runId": "r1",
             "data": {"prompt": "AAA"}, "ts": "2026-10-20T10:00:00+08:00"},
        ])
        rc, so2, _ = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "print([r.source_id for r in a.iter_records()])" % home5))
        # AAA's source_id changed (line 1 -> 2). Conservative: it appears as a
        # new event rather than being silently merged with the old line-1 one.
        aaa_before = [s for s in so1.strip().split("'")
                      if "prompt.submitted" in s and "AAA" not in s]
        aaa_after = [s for s in so2.strip().split("'")
                     if "prompt.submitted" in s]
        check("insertion before AAA shifts line_no -> new source_id",
              aaa_after and aaa_before and aaa_after[-1] != aaa_before[-1],
              "before=%r after=%r" % (so1.strip(), so2.strip()))

        # ============================================================
        # 7) 既有身份不破坏：live jsonl message_id 仍走原路径
        # ============================================================
        print("\n== live jsonl message_id path unaffected ==")
        home6 = os.path.join(tmp, "p6")
        sdir = os.path.join(home6, "agents", "main", "sessions")
        os.makedirs(sdir)
        with open(os.path.join(sdir, "sid-live1.jsonl"), "w",
                  encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-1",
                                             "content": "hello"},
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
            fh.write(json.dumps({"type": "message",
                                 "message": {"role": "user", "id": "m-1",
                                             "content": "hello"},
                                 "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
        rc, so, se = run(py(
            "from adapters.openclaw import OpenClawAdapter\n"
            "from adapters.discover import _dedup\n"
            "a=OpenClawAdapter(home=%r,agent='main')\n"
            "recs=list(a.iter_records())\n"
            "print(len(recs), len(_dedup(recs)))\n"
            "for r in recs: print(r.source_id, r.identity_uncertain)" % home6))
        # v3.0 起适配器层就按 (message id, 正文) 合并真重复（归档快照重叠），
        # 所以 raw 可能是 1；契约不变的是去重后只剩 1。
        check("live jsonl same message_id still dedups to 1",
              so.strip().splitlines()[0].endswith(" 1"),
              "so=%r se=%r" % (so.strip(), se[:200]))
        check("live jsonl records not flagged uncertain",
              "False" in so and "True" not in so.replace("False", ""),
              "so=%r" % so)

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
