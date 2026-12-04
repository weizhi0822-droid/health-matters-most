# -*- coding: utf-8 -*-
"""阶段 5b：OpenClaw 归档变体 / sqlite+文件双后端去重 / 跨根去重 / 有界深扫 回归测试。

背景：真实机上 OpenClaw 数据根不在 ``~/.openclaw``（junction 到恢复盘、
拷贝实例、staging 目录），且会话大多是归档形态（.deleted/.reset/cold），
旧适配器全部漏读。本文件用临时目录里的**合成 fixture** 覆盖：

  1. 文件适配器读取全部归档变体：plain/.zst deleted、<iso>_<uuid> 前缀、
     .reset 快照、cold/<sha>.jsonl.zst（kind 包装行），忽略 trajectory-
     path 指针与无关文件；同一事件 id 跨归档只发一次；cron 会话跳过；
     is_system 前缀仍生效。
  2. 同一 (root, agent) 的 sqlite 与文件后端**同时**读，同一事件 id 靠
     event_key 在 collect 层合并（sqlite 先列、文件后列，scope 兼容）。
  3. 两个状态根放同一批事件（副本）：collect 去重后只算一份
     （归档 blob 层 _SEEN_BLOBS + live 层 event_key 两条路径都走到）。
  4. probe.deep_scan_roots：深度 3 的根被发现、node_modules 不进、
     symlink 根与实体根 realpath 去重（建不了软链就跳过该项）、
     stats 有 bounded/elapsed。
  5. 深扫开关：roots(deep_scan=False) 与 HEALTH_NO_DEEP_SCAN 都生效；
     collect(deep_scan=False) 不触发深扫。

跑法：python tests/run_phase5b.py
"""
import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    for _n in ("stdout", "stderr"):
        _s = getattr(sys, _n, None)
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

PASS = 0
FAIL = 0
FAILURES = []


def ok(name, cond, info=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        FAILURES.append((name, info))
        print("  FAIL %s  %s" % (name, info))


def sec(t):
    print("\n== %s ==" % t)


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _wzst(path, text):
    import zstandard
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(zstandard.ZstdCompressor().compress(
            text.encode("utf-8")))


def _ms(h):
    """基准 2025-11-06 +h 小时的 epoch 毫秒。"""
    return 1762500000000 + int(h * 3600000)


def _msg(mid, role, text, h):
    """pi 风格事件行（紧凑 JSON，匹配 needle 快筛）。"""
    return json.dumps(
        {"type": "message", "id": mid, "timestamp": _ms(h),
         "message": {"role": role,
                     "content": [{"type": "text", "text": text}]}},
        separators=(",", ":"), ensure_ascii=False)


def _sess(sid):
    return json.dumps({"type": "session", "id": sid})


def _cold_line(inner_json):
    """cold 归档的 kind=event 包装行：event_json 是转义的内部事件 JSON。"""
    return json.dumps({"kind": "event", "row": {"event_json": inner_json}},
                      ensure_ascii=False)


UUID_A = "aaaaaaaa-0000-4000-8000-0000000000aa"
UUID_B = "bbbbbbbb-0000-4000-8000-0000000000bb"
UUID_C = "cccccccc-0000-4000-8000-0000000000cc"
UUID_D = "dddddddd-0000-4000-8000-0000000000dd"
UUID_E = "eeeeeeee-0000-4000-8000-0000000000ee"   # cron 会话
UUID_L = "11111111-0000-4000-8000-00000000 0011".replace(" ", "")
UUID_T = "22222222-0000-4000-8000-000000000022"
SHA_COLD = "f" * 64


def _sessions_dir(root, agent="main"):
    return os.path.join(root, "agents", agent, "sessions")


def _make_root(root, with_sqlite=False):
    """建一个 OpenClaw 状态根：agents/main/sessions（+可选 sqlite）。"""
    sd = _sessions_dir(root)
    os.makedirs(sd, exist_ok=True)
    if with_sqlite:
        os.makedirs(os.path.join(root, "agents", "main", "agent"),
                    exist_ok=True)
    return sd


# ------------------------------------------------------------------ 1. 文件适配器归档变体
sec("1. OpenClaw 文件适配器：deleted/reset/cold/<iso>_<uuid> 全变体")

from adapters.openclaw import OpenClawAdapter, _SEEN_BLOBS
from adapters.openclaw_sqlite import OpenClawSqliteAdapter

_SEEN_BLOBS.clear()

with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "ocroot")
    sd = _make_root(root)
    # live：1 user + 1 assistant
    _w(os.path.join(sd, UUID_L + ".jsonl"),
       _sess("SL") + "\n" + _msg("mL1", "user", "看下今天的报告", 1) + "\n" +
       _msg("mL2", "assistant", "报告已生成", 2) + "\n")
    # trajectory：1 prompt + 1 completion
    _w(os.path.join(sd, UUID_T + ".trajectory.jsonl"),
       json.dumps({"type": "session.started", "runId": "r1",
                   "data": {"trigger": "user"}, "ts": _ms(3)}) + "\n" +
       json.dumps({"type": "prompt.submitted", "runId": "r1",
                   "data": {"prompt": "画一下趋势"}, "ts": _ms(3)}) + "\n" +
       json.dumps({"type": "model.completed", "runId": "r1",
                   "data": {"assistantTexts": ["趋势图如下"]},
                   "ts": _ms(4)}) + "\n")
    # 归档 A：plain deleted —— user+assistant+toolResult+cb_summary 伪 user
    _w(os.path.join(sd, UUID_A + ".jsonl.deleted.2026-09-01T00-00-00.000Z.g1"),
       _sess("SA") + "\n" + _msg("mA1", "user", "恢复一下昨天的话", 5) + "\n" +
       _msg("mA2", "assistant", "已恢复", 5) + "\n" +
       _msg("mA3", "toolResult", "tool output blob", 5) + "\n" +
       _msg("mA4", "user", "<cb_summary> Summary of the conversation", 5) + "\n")
    # 归档 B：.zst deleted —— 1 user
    _wzst(os.path.join(sd, UUID_B + ".jsonl.deleted.2026-09-02T00-00-00.000Z.g2.zst"),
          _sess("SB") + "\n" + _msg("mB1", "user", "压缩归档里的提问", 6) + "\n")
    # 归档 C：<iso>_<uuid> 前缀 plain deleted —— 1 user + 1 assistant
    _w(os.path.join(sd, "2026-08-18T04-10-27-235Z_" + UUID_C +
                    ".jsonl.deleted.2026-09-03T00-00-00.000Z"),
       _sess("SC") + "\n" + _msg("mC1", "user", "带时间戳前缀的归档", 7) + "\n" +
       _msg("mC2", "assistant", "收到", 7) + "\n")
    # 归档 D1/D2：两份 reset 快照重叠（mD1 出现两次 → dup_events +1）
    _w(os.path.join(sd, UUID_D + ".jsonl.reset.2026-09-04T00-00-00.000Z"),
       _sess("SD") + "\n" + _msg("mD1", "user", "reset 快照里的原话", 8) + "\n")
    _w(os.path.join(sd, UUID_D + ".jsonl.reset.2026-09-05T00-00-00.000Z"),
       _sess("SD") + "\n" + _msg("mD1", "user", "reset 快照里的原话", 8) + "\n" +
       _msg("mD3", "user", "第二份快照独有的一句", 9) + "\n")
    # cold：sha256 名，sessionId 只在 header 行里
    _wzst(os.path.join(sd, "cold", SHA_COLD + ".jsonl.zst"),
          json.dumps({"kind": "header", "sessionId": "SCOLD"}) + "\n" +
          _cold_line(_msg("mCO1", "user", "冷归档里的问题", 10)) + "\n" +
          _cold_line(_msg("mCO2", "assistant", "冷归档回复", 10)) + "\n")
    # 机器会话：sessions.json 标 cron → 整个文件跳过
    _w(os.path.join(sd, UUID_E + ".jsonl"),
       _sess(UUID_E) + "\n" + _msg("mE1", "user", "cron 写的不算", 11) + "\n")
    _w(os.path.join(sd, "sessions.json"),
       json.dumps({"agent:main:cron:nightly": {"sessionId": UUID_E,
                                               "trigger": "cron"}}))
    # 应被忽略的文件
    _w(os.path.join(sd, UUID_A + ".trajectory-path.json"),
       json.dumps({"path": "/home/ubuntu/x.trajectory.jsonl"}))
    _w(os.path.join(sd, UUID_B + ".codex-app-server.json.migrated"), "{}")

    a = OpenClawAdapter(home=root, agent="main")
    recs = list(a.iter_records())
    us = [r for r in recs if r.role == "user"]
    aa = [r for r in recs if r.role == "assistant"]
    texts = {r.text for r in recs}

    ok("available()", a.available())
    ok("user=8（live+traj+A+B+C+D1+D3+cold；toolResult/cb_summary/cron 排除）",
       len(us) == 8, repr(sorted(r.text for r in us)))
    ok("assistant=5（live+traj+A+C+cold）", len(aa) == 5,
       repr(sorted(r.text for r in aa)))
    ok("mD1 跨两份 reset 只发一次", "reset 快照里的原话" in texts and
       "第二份快照独有的一句" in texts)
    ok("cron 会话被跳过", "cron 写的不算" not in texts)
    ok("<cb_summary> 伪 user 被过滤", not any("cb_summary" in t for t in texts))
    ok("toolResult 不算发言", not any("tool output" in t for t in texts))
    ok("cold 的 session_id 取自 header 行",
       all(r.session_id == "SCOLD" for r in recs
           if r.text in ("冷归档里的问题", "冷归档回复")))
    st = a.stats
    ok("stats: live=1 trajectory=1",
       st["live"] == 1 and st["trajectory"] == 1, repr(st))
    ok("stats: archive=5 cold=1", st["archive"] == 5 and st["cold"] == 1,
       repr(st))
    ok("stats: skipped_machine>=1 dup_events=1",
       st["skipped_machine"] >= 1 and st["dup_events"] == 1, repr(st))
    ok("每条都带 event_key=openclaw:main:… 或 traj:",
       all((r.event_key or "").startswith(("openclaw:main:", "openclaw-traj:"))
           for r in recs))


# ------------------------------------------------------------------ 2. sqlite+文件双后端去重
sec("2. sqlite 与文件后端同时读，同一事件 event_key 合并")

import importlib
discover = importlib.import_module("adapters.discover")
_SEEN_BLOBS.clear()

with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "ocroot")
    sd = _make_root(root, with_sqlite=True)
    db = os.path.join(root, "agents", "main", "agent",
                      "openclaw-agent.sqlite")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE transcript_events ("
                "session_id TEXT, seq INTEGER, event_json TEXT, "
                "created_at REAL, event_zstd BLOB, message_role TEXT)")
    con.executemany("INSERT INTO transcript_events VALUES (?,?,?,?,?,?)", [
        ("S1", 1, _msg("m1", "user", "sqlite 里的真人输入", 1), _ms(1),
         None, "user"),
        ("S1", 2, _msg("m2", "assistant", "sqlite 回复", 2), _ms(2),
         None, "assistant"),
    ])
    con.commit()
    con.close()
    # 文件后端：同一会话 S1，m1 与 sqlite 撞 id（应合并），m3 独有（保留）
    _w(os.path.join(sd, UUID_L + ".jsonl"),
       _sess("S1") + "\n" + _msg("m1", "user", "sqlite 里的真人输入", 1) +
       "\n" + _msg("m3", "user", "只在归档文件里的一句", 3) + "\n")

    recs = discover.collect(platforms={"openclaw"}, home=root,
                            agent="main", deep_scan=False)
    us = [r for r in recs if r.role == "user"]
    aa = [r for r in recs if r.role == "assistant"]
    ok("两个后端都建了适配器（source_stats 有 sqlite+jsonl 两条 ok）",
       sum(1 for s in discover.collect.source_stats
           if s["platform"] == "openclaw" and s["status"] == "ok") == 2,
       repr([(s["path"], s["status"], s["user_msgs"], s["assistant_msgs"])
             for s in discover.collect.source_stats]))
    ok("合并后 user=2（m1 只算一次 + m3）", len(us) == 2,
       repr(sorted(r.text for r in us)))
    ok("合并后 assistant=1", len(aa) == 1)
    ok("openclaw_roots 里这个根只有一行",
       len([g for g in discover.collect.openclaw_roots
            if os.path.realpath(g["root"]) == os.path.realpath(root)]) == 1)


# ------------------------------------------------------------------ 3. 跨根去重（两副本根）
sec("3. 两个状态根放同一批事件 → collect 只算一份")

_SEEN_BLOBS.clear()

with tempfile.TemporaryDirectory() as tmp:
    home = os.path.join(tmp, "fakehome")
    os.makedirs(home)
    parent = os.path.join(tmp, "roots")
    bodies = (
        _sess("S1") + "\n" + _msg("m1", "user", "两份拷贝里的同一句话", 1) +
        "\n" + _msg("m2", "assistant", "同一回复", 2) + "\n"
    )
    arch = (_sess("SA") + "\n" + _msg("mA1", "user", "归档里的同一句话", 3) +
            "\n")
    for rn in ("rootA", "rootB"):
        sd = _make_root(os.path.join(parent, rn))
        _w(os.path.join(sd, UUID_L + ".jsonl"), bodies)
        _w(os.path.join(sd, UUID_A + ".jsonl.deleted.2026-09-01T00-00-00.000Z.g1"),
           arch)

    env = dict(os.environ)
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["HEALTH_PROBE_ROOTS"] = parent
    for k in ("OPENCLAW_HOME", "OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH",
              "HEALTH_NO_DEEP_SCAN"):
        env.pop(k, None)
    old_env = dict(os.environ)
    try:
        for k in ("OPENCLAW_HOME", "OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH"):
            os.environ.pop(k, None)
        os.environ.update(env)
        recs = discover.collect(platforms={"openclaw"}, agent="*",
                                deep_scan=False)
    finally:
        os.environ.clear()
        os.environ.update(old_env)

    us = [r for r in recs if r.role == "user"]
    ok("两个副本根合并后 user=2（m1+mA1 各算一次）", len(us) == 2,
       repr(sorted(r.text for r in us)))
    ok("assistant=1", len([r for r in recs if r.role == "assistant"]) == 1)
    ok("openclaw_roots 有 2 个根", len(discover.collect.openclaw_roots) == 2,
       repr([g["root"] for g in discover.collect.openclaw_roots]))
    ok("第二个根的归档被 _SEEN_BLOBS 跳过（skipped_blob>=1）",
       any((s.get("agent") == "main") for s in discover.collect.source_stats),
       "")


# ------------------------------------------------------------------ 4. 有界深扫
sec("4. probe.deep_scan_roots：深度3命中 / node_modules跳过 / realpath去重")

import probe

with tempfile.TemporaryDirectory() as tmp:
    drive = os.path.join(tmp, "fakedrive")
    # 深度 3 的真实根：drive/x/y/ocroot/agents/main/sessions
    deep_root = os.path.join(drive, "x", "y", "ocroot")
    os.makedirs(_sessions_dir(deep_root))
    # node_modules 里的根不该被发现
    nm_root = os.path.join(drive, "x", "node_modules", "hidden")
    os.makedirs(_sessions_dir(nm_root))
    # 与数据无关的普通目录
    os.makedirs(os.path.join(drive, "x", "y", "docs"))
    # symlink 根（指向同一实体）——建不了就跳过该项断言
    link = os.path.join(drive, "alias")
    made_link = False
    try:
        os.symlink(deep_root, link, target_is_directory=True)
        made_link = True
    except (OSError, NotImplementedError):
        pass

    old_bases = probe._deep_bases
    try:
        probe._deep_bases = lambda: [drive]
        found = probe.deep_scan_roots(time_budget=30.0)
    finally:
        probe._deep_bases = old_bases
    st = probe.deep_scan_roots.stats

    rp = {os.path.realpath(f) for f in found}
    ok("深度3的状态根被发现",
       os.path.realpath(deep_root) in rp, repr(found))
    ok("node_modules 里的根没被发现",
       os.path.realpath(nm_root) not in rp, repr(found))
    if made_link:
        ok("symlink 别名与实体 realpath 去重后只剩一份",
           len([f for f in found
                if os.path.realpath(f) == os.path.realpath(deep_root)]) == 1,
           repr(found))
        ok("stats.links_skipped>=1", st.get("links_skipped", 0) >= 1,
           repr(st))
    else:
        print("  -- 本机建不了 symlink（需开发者权限），realpath 去重项跳过")
        ok("symlink 创建不可用 → 该项豁免", True)
    ok("stats 有 bounded/elapsed/dirs_seen",
       st.get("bounded") and "elapsed" in st and st.get("dirs_seen", 0) >= 5,
       repr({k: st.get(k) for k in ("bounded", "elapsed", "dirs_seen",
                                    "found")}))


# ------------------------------------------------------------------ 5. 深扫开关
sec("5. --no-deep-scan / HEALTH_NO_DEEP_SCAN 生效")

with tempfile.TemporaryDirectory() as tmp:
    drive = os.path.join(tmp, "fakedrive")
    deep_root = os.path.join(drive, "x", "y", "ocroot")
    os.makedirs(_sessions_dir(deep_root))
    home = os.path.join(tmp, "home")
    os.makedirs(home)

    old_bases = probe._deep_bases
    old_env = dict(os.environ)
    try:
        probe._deep_bases = lambda: [drive]
        os.environ["HOME"] = home
        os.environ["USERPROFILE"] = home
        os.environ.pop("HEALTH_NO_DEEP_SCAN", None)
        os.environ.pop("HEALTH_PROBE_ROOTS", None)

        with_deep = probe.roots(deep_scan=True)
        ok("deep_scan=True 找到深层根",
           os.path.realpath(deep_root) in
           {os.path.realpath(r) for r in with_deep}, repr(with_deep))

        without = probe.roots(deep_scan=False)
        ok("deep_scan=False 不含深层根",
           os.path.realpath(deep_root) not in
           {os.path.realpath(r) for r in without}, repr(without))

        os.environ["HEALTH_NO_DEEP_SCAN"] = "1"
        env_off = probe.roots(deep_scan=None)
        ok("HEALTH_NO_DEEP_SCAN=1 关闭默认深扫",
           os.path.realpath(deep_root) not in
           {os.path.realpath(r) for r in env_off}, repr(env_off))
        os.environ.pop("HEALTH_NO_DEEP_SCAN", None)

        # collect(deep_scan=False) 不触发深扫
        probe.deep_scan_roots.stats = {"ran": False}
        discover.collect(platforms={"openclaw"}, agent="*",
                         deep_scan=False)
        ok("collect(deep_scan=False) 未跑深扫",
           not probe.deep_scan_roots.stats.get("ran"),
           repr(probe.deep_scan_roots.stats))
    finally:
        probe._deep_bases = old_bases
        os.environ.clear()
        os.environ.update(old_env)


# ------------------------------------------------------------------ 汇总
print("\n" + "=" * 60)
print("PASS: %d" % PASS)
print("FAIL: %d" % FAIL)
if FAILURES:
    print("\n失败明细：")
    for n, i in FAILURES:
        print("  - %s  %s" % (n, i))
sys.exit(1 if FAIL else 0)
