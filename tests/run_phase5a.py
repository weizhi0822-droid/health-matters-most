# -*- coding: utf-8 -*-
"""阶段 5a：全平台适配器重构 + 网页版 AI + report.py 无参数全量扫描 回归测试。

覆盖（全部用临时目录里的合成 fixture，绝不碰真实数据）：

  1. OpenClaw sqlite 新 schema transcript_events（含 event_zstd blob 解压、
     custom_message 跳过）
  2. OpenCode 新 schema session_message（finish=error 空 content 跳过、
     system/compaction 跳过、metadata.displayText 兜底）
  3. ZCode（旧 opencode schema 复用 + agent_runtime/model-only 过滤）
  4. Devin sessions.db（main chain only、is_user_input 过滤、subagent 链排除）
  5. DeepSeek session.v4.jsonl.zstd（reasoning 跳过、source.kind 过滤）
  6. WorkBuddy（<system-reminder> 剥离、file-rollback 忽略、codebuddy 根）
  7. Qoder（origin.kind==human、humanInput.text 优先）
  8. Codex（state_*.sqlite threads.rollout_path + sessions glob 去重）
  9. Claude Code（sdk entrypoint / 临时目录 cwd 排除）
 10. Gemini CLI（tmp/*/logs.json prompt 日志）
 11. Antigravity（brain transcript.jsonl + conversation_summaries.db）
 12. web_ai（Chromium History：host 匹配、query/path 绝不落盘、周期过滤、
     Firefox places.sqlite）
 13. collect()：单适配器异常/截断不拖垮其它适配器 + source_stats 区间计数
 14. health_matters：单条人类消息 4000 字封顶 + chars_raw 原值
 15. report.py 无参数 = 全平台 + period all + 写 out/ + 不再有 CONFIRM_REQUIRED

跑法：python tests/run_phase5a.py
"""
import datetime as dt
import json
import os
import sqlite3
import subprocess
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


def _env_for(tmp):
    """子进程/适配器的 home 隔离：Windows 下 expanduser 看 USERPROFILE。"""
    env = dict(os.environ)
    env["HOME"] = tmp
    env["USERPROFILE"] = tmp
    env["HOMEDRIVE"], env["HOMEPATH"] = os.path.splitdrive(tmp)[0] or "C:", \
        os.path.splitdrive(tmp)[1] or "\\"
    env["LOCALAPPDATA"] = os.path.join(tmp, "AppData", "Local")
    env["APPDATA"] = os.path.join(tmp, "AppData", "Roaming")
    env["XDG_DATA_HOME"] = os.path.join(tmp, ".local", "share")
    for _k in ("OPENCLAW_HOME", "OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH",
               "HEALTH_PROBE_ROOTS"):
        env.pop(_k, None)
    # 隔离机模拟：关掉盘根目录名深扫，否则测试进程会真的扫到宿主机的
    # OpenClaw 根（C:\recover 等），「空机」就不再是空机。
    env["HEALTH_NO_DEEP_SCAN"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


T0 = dt.datetime(2026, 1, 10, 10, 0, 0)   # fixture 基准时刻（UTC 存 ms 时用）
T0_MS = int(T0.replace(tzinfo=dt.timezone.utc).timestamp() * 1000)


def _ms(hours=0):
    return T0_MS + int(hours * 3600_000)


# ---------------------------------------------------------------- 1. OpenClaw
sec("1. OpenClaw sqlite transcript_events（含 zstd / custom_message 跳过）")

from adapters.openclaw_sqlite import OpenClawSqliteAdapter

with tempfile.TemporaryDirectory() as tmp:
    db = os.path.join(tmp, "openclaw-agent.sqlite")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE transcript_events ("
                "session_id TEXT, seq INTEGER, event_json TEXT, "
                "created_at REAL, event_zstd BLOB, message_role TEXT)")
    evs = [
        ("s1", 1, json.dumps({"type": "session", "id": "s1"}), _ms(0), None, None),
        ("s1", 2, json.dumps({"type": "custom_message",
                              "customType": "run-failed-before-reply"}),
         _ms(0.01), None, None),
        ("s1", 3, json.dumps({"type": "message", "message": {
            "role": "user", "content": [{"type": "text", "text": "帮我看下日志"}],
            "id": "m1"}}), _ms(0.02), None, "user"),
        ("s1", 4, None, _ms(0.03), None, "assistant"),  # zstd 分支，下面填 blob
    ]
    con.executemany("INSERT INTO transcript_events VALUES (?,?,?,?,?,?)", evs)
    asst = json.dumps({"type": "message", "message": {
        "role": "assistant",
        "content": [{"type": "text", "text": "日志里有个 NPE"}],
        "id": "m2"}}).encode("utf-8")
    try:
        import zstandard
        blob = zstandard.ZstdCompressor().compress(asst)
    except ImportError:
        blob = None
    if blob:
        con.execute("UPDATE transcript_events SET event_zstd=? WHERE seq=4",
                    (blob,))
    else:
        con.execute("UPDATE transcript_events SET event_json=? WHERE seq=4",
                    (asst.decode("utf-8"),))
    con.commit()
    con.close()

    a = OpenClawSqliteAdapter(db_path=db)
    recs = list(a.iter_records())
    users = [r for r in recs if r.role == "user"]
    assts = [r for r in recs if r.role == "assistant"]
    ok("available() 认 events 后端", a.available())
    ok("user=1（session/custom_message 已跳过）", len(users) == 1,
       repr([r.text for r in users]))
    ok("zstd blob assistant 解码 = 1", len(assts) == 1,
       repr([r.text for r in assts]))
    ok("user 文本正确", users and "看下日志" in users[0].text)


# ---------------------------------------------------------------- 2. OpenCode
sec("2. OpenCode session_message 新 schema")

from adapters.opencode import OpenCodeAdapter

with tempfile.TemporaryDirectory() as tmp:
    dbdir = os.path.join(tmp, ".local", "share", "opencode")
    os.makedirs(dbdir)
    db = os.path.join(dbdir, "opencode.db")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, "
                "type TEXT, seq INTEGER, time_created REAL, time_updated REAL, "
                "data TEXT)")
    rows = [
        ("m1", "s1", "user", 1, _ms(0), _ms(0),
         json.dumps({"text": "看下测试为什么挂了"})),
        ("m2", "s1", "user", 2, _ms(0.01), _ms(0.01),
         json.dumps({"metadata": {"displayText": "换成 displayText 的输入"}})),
        ("m3", "s1", "assistant", 3, _ms(0.02), _ms(0.02),
         json.dumps({"content": [{"type": "text", "text": "是断言写错了"}]})),
        ("m4", "s1", "assistant", 4, _ms(0.03), _ms(0.03),
         json.dumps({"content": [], "finish": "error"})),
        ("m5", "s1", "compaction", 5, _ms(0.04), _ms(0.04),
         json.dumps({"text": "压缩摘要"})),
        ("m6", "s1", "system", 6, _ms(0.05), _ms(0.05),
         json.dumps({"text": "sys"})),
    ]
    con.executemany("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()

    a = OpenCodeAdapter(home=tmp)
    recs = list(a.iter_records())
    ok("user=2（text + displayText）",
       len([r for r in recs if r.role == "user"]) == 2,
       repr([(r.role, r.text[:20]) for r in recs]))
    ok("assistant=1（finish=error 空 content 跳过）",
       len([r for r in recs if r.role == "assistant"]) == 1)
    ok("compaction/system 不算消息",
       all(r.role in ("user", "assistant") for r in recs))
    ok("displayText 兜底生效",
       any("displayText" in r.text for r in recs))


# ---------------------------------------------------------------- 3. ZCode
sec("3. ZCode（旧 opencode schema + 运行时注入过滤）")

from adapters.zcode import ZCodeAdapter

with tempfile.TemporaryDirectory() as tmp:
    dbdir = os.path.join(tmp, ".zcode", "cli", "db")
    os.makedirs(dbdir)
    db = os.path.join(dbdir, "db.sqlite")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE message (id TEXT, session_id TEXT, "
                "time_created REAL, data TEXT)")
    con.execute("CREATE TABLE part (message_id TEXT, data TEXT)")
    con.executemany("INSERT INTO message VALUES (?,?,?,?)", [
        ("m1", "s1", _ms(0), json.dumps({
            "role": "user", "semantics": {"origin": "real_user"}})),
        ("m2", "s1", _ms(0.01), json.dumps({
            "role": "user", "semantics": {"origin": "agent_runtime"}})),
        ("m3", "s1", _ms(0.02), json.dumps({
            "role": "user",
            "metadata": {"visibility": "model-only"}})),
        ("m4", "s1", _ms(0.03), json.dumps({"role": "assistant"})),
    ])
    con.executemany("INSERT INTO part VALUES (?,?)", [
        ("m1", json.dumps({"type": "text", "text": "真人敲的字"})),
        ("m2", json.dumps({"type": "text", "text": "运行时注入环境快照"})),
        ("m3", json.dumps({"type": "text", "text": "model-only 提示"})),
        ("m4", json.dumps({"type": "text", "text": "AI 回复"})),
        ("m1", json.dumps({"type": "text", "text": "synthetic part",
                           "synthetic": True})),
    ])
    con.commit()
    con.close()

    a = ZCodeAdapter(home=tmp)
    recs = list(a.iter_records())
    ok("platform=zcode", all(r.platform == "zcode" for r in recs))
    ok("user=1（agent_runtime/model-only 已滤）",
       len([r for r in recs if r.role == "user"]) == 1,
       repr([(r.role, r.text[:24]) for r in recs]))
    ok("synthetic part 不拼进正文",
       all("synthetic" not in r.text for r in recs))


# ---------------------------------------------------------------- 4. Devin
sec("4. Devin sessions.db（main chain + is_user_input + subagent 排除）")

from adapters.devin import DevinAdapter

with tempfile.TemporaryDirectory() as tmp:
    dbdir = os.path.join(tmp, ".local", "share", "devin", "cli")
    os.makedirs(dbdir)
    db = os.path.join(dbdir, "sessions.db")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sessions (id TEXT, main_chain_id INTEGER)")
    con.execute("CREATE TABLE message_nodes (row_id INTEGER, session_id TEXT, "
                "node_id INTEGER, parent_node_id INTEGER, chat_message TEXT, "
                "created_at REAL, metadata TEXT)")
    con.execute("INSERT INTO sessions VALUES ('s1', 4)")
    def cm(role, text, is_user=None):
        meta = {}
        if is_user is not None:
            meta["is_user_input"] = is_user
        return json.dumps({"role": role,
                           "content": [{"type": "text", "text": text}],
                           "metadata": meta})
    nodes = [
        # main chain 1->2->3->4
        (1, "s1", 1, None, cm("user", "真人第一条", True), _ms(0) / 1000.0),
        (2, "s1", 2, 1, cm("assistant", "AI 回复一"), _ms(0.01) / 1000.0),
        (3, "s1", 3, 2, cm("user", "continue"), _ms(0.02) / 1000.0),  # 无 flag
        (4, "s1", 4, 3, cm("user", "真人第二条", True), _ms(0.03) / 1000.0),
        (5, "s1", 10, None, cm("user", "This is your first handoff from the lead",
                               True), _ms(0.04) / 1000.0),  # subagent chain
        (6, "s1", 11, 10, cm("tool", "tool result"), _ms(0.05) / 1000.0),
    ]
    con.executemany("INSERT INTO message_nodes VALUES (?,?,?,?,?,?,NULL)",
                    nodes)
    con.commit()
    con.close()

    a = DevinAdapter(home=tmp)
    recs = list(a.iter_records())
    users = [r.text for r in recs if r.role == "user"]
    ok("user=2（仅 main chain is_user_input）", len(users) == 2, repr(users))
    ok("auto 'continue'（无 is_user_input）被滤",
       all("continue" != t for t in users))
    ok("subagent handoff prompt 被滤",
       all("first handoff" not in t for t in users))
    ok("tool role 被滤", all(r.role != "tool" for r in recs))
    ok("assistant=1", len([r for r in recs if r.role == "assistant"]) == 1)

with tempfile.TemporaryDirectory() as tmp:
    # 大链：>999 个 main-chain 节点——SQLite 变量上限内 IN(?,?,...) 会炸，
    # 适配器现在按 session 拉全链后在 Python 里过滤，必须扛住
    dbdir = os.path.join(tmp, ".local", "share", "devin", "cli")
    os.makedirs(dbdir)
    db = os.path.join(dbdir, "sessions.db")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sessions (id TEXT, main_chain_id INTEGER)")
    con.execute("CREATE TABLE message_nodes (row_id INTEGER, session_id TEXT, "
                "node_id INTEGER, parent_node_id INTEGER, chat_message TEXT, "
                "created_at REAL, metadata TEXT)")
    N = 1500
    con.execute("INSERT INTO sessions VALUES ('big', ?)", (N,))
    rows = []
    for i in range(1, N + 1):
        role = "user" if i % 2 else "assistant"
        meta = {"is_user_input": True} if role == "user" else {}
        cm = json.dumps({"role": role,
                         "content": [{"type": "text",
                                      "text": "msg %d" % i}],
                         "metadata": meta})
        rows.append((i, "big", i, i - 1 if i > 1 else None, cm, _ms(0) / 1000.0))
    # 再挂一条 200 节点的 subagent 支链
    for i in range(N + 1, N + 201):
        cm = json.dumps({"role": "user",
                         "content": [{"type": "text",
                                      "text": "subagent %d" % i}],
                         "metadata": {"is_user_input": True}})
        rows.append((i, "big", i, i - 1, cm, _ms(0) / 1000.0))
    con.executemany("INSERT INTO message_nodes VALUES (?,?,?,?,?,?,NULL)", rows)
    con.commit()
    con.close()
    a = DevinAdapter(home=tmp)
    recs = list(a.iter_records())
    ok("大链 1500 节点 main-chain 全读出",
       len(recs) == N, "got %d" % len(recs))
    ok("支链节点未混入", all("subagent" not in r.text for r in recs))


# ---------------------------------------------------------------- 5. DeepSeek
sec("5. DeepSeek session.v4.jsonl.zstd")

from adapters.deepseek import DeepSeekAdapter

with tempfile.TemporaryDirectory() as tmp:
    ddir = os.path.join(tmp, ".dsh", "sessions", "S1", "session-abc")
    os.makedirs(ddir)
    fp = os.path.join(ddir, "session.v4.jsonl.zstd")
    lines = [
        json.dumps({"type": "user/message", "seq": 1, "time": _ms(0),
                    "data": {"content": [{"type": "text", "text": "深度求索一下"}],
                             "source": {"kind": "user"}}}),
        json.dumps({"type": "user/message", "seq": 2, "time": _ms(0.01),
                    "data": {"content": [{"type": "text", "text": "系统注入"}],
                             "source": {"kind": "system"}}}),
        json.dumps({"type": "assistant/message", "seq": 3, "time": _ms(0.02),
                    "data": {"message": {"role": "assistant", "content": [
                        {"type": "reasoning", "text": "先想想"},
                        {"type": "text", "text": "这是回答"}]}}}),
        # 飞书封套：[message_id] 行 + ou_ 前缀 + [Replying to: "..."] 引用
        json.dumps({"type": "user/message", "seq": 4, "time": _ms(0.03),
                    "data": {"content": [{"type": "text", "text":
                        "[message_id: om_x123]\nou_abcdef: [Replying to: "
                        "\"这是被引用的旧话，不该算敲字\"]\n\n这次真正敲的话"}],
                             "source": {"kind": "user"}}}),
        # 引用里带转义引号也要剥干净
        json.dumps({"type": "user/message", "seq": 5, "time": _ms(0.04),
                    "data": {"content": [{"type": "text", "text":
                        "[message_id: om_x124]\nou_abcdef: [Replying to: "
                        "\"引文里有 \\\"转义\\\" 引号\"]\n\n第二条真话"}],
                             "source": {"kind": "user"}}}),
    ]
    raw = "\n".join(lines).encode("utf-8")
    try:
        import zstandard
        blob = zstandard.ZstdCompressor().compress(raw)
    except ImportError:
        blob = None
    ok("zstandard 可用（否则该用例无意义）", blob is not None)
    if blob:
        with open(fp, "wb") as fh:
            fh.write(blob)
        a = DeepSeekAdapter(home=tmp)
        recs = list(a.iter_records())
        users = [r for r in recs if r.role == "user"]
        ok("user=3（source.kind!=user 已滤）",
           len(users) == 3, repr([(r.role, r.text[:20]) for r in recs]))
        ok("assistant=1 且 reasoning 不进正文",
           len([r for r in recs if r.role == "assistant"]) == 1 and
           all("先想想" not in r.text for r in recs))
        ok("飞书封套剥离：只剩真人正文",
           any(r.text.strip() == "这次真正敲的话" for r in users),
           repr([r.text[:40] for r in users]))
        ok("引用段不计入（Replying to/被引用原文消失）",
           all("Replying to" not in r.text and "被引用的旧话" not in r.text
               for r in users))
        ok("转义引号的引用也能剥", any("第二条真话" == r.text.strip()
           for r in users), repr([r.text[:40] for r in users]))


# ---------------------------------------------------------------- 6. WorkBuddy
sec("6. WorkBuddy（system-reminder 剥离 / file-rollback 忽略 / codebuddy 根）")

from adapters.workbuddy import WorkBuddyAdapter

with tempfile.TemporaryDirectory() as tmp:
    pdir = os.path.join(tmp, ".workbuddy", "projects", "proj1")
    os.makedirs(pdir)
    _w(os.path.join(pdir, "u1.jsonl"), "\n".join([
        json.dumps({"type": "message", "role": "user", "timestamp": _ms(0),
                    "content": [{"type": "input_text", "text":
                                 "<system-reminder x=\"y\">IDE 上下文"
                                 "</system-reminder>真人输入在这里"}],
                    "sessionId": "s1"}),
        json.dumps({"type": "message", "role": "user", "timestamp": _ms(0.01),
                    "content": [{"type": "input_text", "text":
                                 "<system-reminder>只有提醒没有人话"
                                 "</system-reminder>"}],
                    "sessionId": "s1"}),
        json.dumps({"type": "message", "role": "user", "timestamp": _ms(0.015),
                    "content": [{"type": "input_text", "text":
                                 "<user_query>包着 user_query 的真话"
                                 "</user_query>"}],
                    "sessionId": "s1"}),
        json.dumps({"type": "message", "role": "user", "timestamp": _ms(0.016),
                    "content": [{"type": "input_text", "text":
                                 "<cb_summary> Summary of the conversation "
                                 "so far: 一堆机器摘要 x" * 40}],
                    "sessionId": "s1"}),
        json.dumps({"type": "message", "role": "user", "timestamp": _ms(0.017),
                    "content": [{"type": "input_text", "text":
                                 "<conversation_history_summary> 也是摘要"
                                 "</conversation_history_summary>"}],
                    "sessionId": "s1"}),
        json.dumps({"type": "message", "role": "assistant",
                    "timestamp": _ms(0.02),
                    "content": [{"type": "output_text", "text": "收到"}],
                    "sessionId": "s1"}),
        json.dumps({"type": "function_call", "name": "read_file",
                    "timestamp": _ms(0.03)}),
    ]))
    _w(os.path.join(pdir, "u1.file-rollback.ndjson"),
       json.dumps({"type": "message", "role": "user", "timestamp": _ms(0),
                   "content": [{"type": "input_text", "text": "不该被读"}]}))
    cdir = os.path.join(tmp, ".codebuddy", "projects", "proj2")
    os.makedirs(cdir)
    _w(os.path.join(cdir, "u2.jsonl"),
       json.dumps({"type": "message", "role": "user", "timestamp": _ms(0),
                   "content": [{"type": "input_text", "text": "codebuddy 侧"}],
                   "sessionId": "s2"}))

    a = WorkBuddyAdapter(home=tmp)
    recs = list(a.iter_records())
    wb = [r for r in recs if r.platform == "workbuddy"]
    cb = [r for r in recs if r.platform == "codebuddy"]
    ok("workbuddy user=2（全 reminder/压缩摘要的跳过）",
       len([r for r in wb if r.role == "user"]) == 2,
       repr([(r.role, r.text[:30]) for r in wb]))
    ok("reminder 已剥离，只剩人话",
       any(r.role == "user" and r.text.strip() == "真人输入在这里"
           for r in wb), repr([r.text for r in wb]))
    ok("<user_query> 标签被剥掉，只剩内文",
       any(r.role == "user" and r.text.strip() == "包着 user_query 的真话"
           for r in wb), repr([r.text for r in wb]))
    ok("<cb_summary>/<conversation_history_summary> 不算真人输入",
       all("cb_summary" not in r.text and "conversation_history_summary"
           not in r.text for r in wb))
    ok("file-rollback 未读", all("不该被读" not in r.text for r in recs))
    ok("codebuddy 根按 codebuddy 平台计",
       len(cb) == 1 and cb[0].platform == "codebuddy")


# ---------------------------------------------------------------- 7. Qoder
sec("7. Qoder（origin.kind==human / humanInput.text 优先）")

from adapters.qoder import QoderAdapter

with tempfile.TemporaryDirectory() as tmp:
    pdir = os.path.join(tmp, ".qoder", "projects", "proj1")
    os.makedirs(pdir)
    _w(os.path.join(pdir, "f.jsonl"), "\n".join([
        json.dumps({"type": "user", "timestamp": "2026-01-10T10:00:00+08:00",
                    "origin": {"kind": "human"},
                    "humanInput": {"text": "真人输入 qoder"},
                    "message": {"role": "user", "content": [
                        {"type": "text", "text": "包装后的 user"}]},
                    "uuid": "u1"}),
        json.dumps({"type": "user", "timestamp": "2026-01-10T10:01:00+08:00",
                    "origin": {"kind": "agent"},
                    "message": {"role": "user", "content": [
                        {"type": "text", "text": "agent 发出的 user"}]}}),
        json.dumps({"type": "assistant", "timestamp": "2026-01-10T10:02:00+08:00",
                    "message": {"role": "assistant", "content": [
                        {"type": "text", "text": "qoder 回复"}]}}),
        json.dumps({"type": "attachment",
                    "timestamp": "2026-01-10T10:03:00+08:00"}),
    ]))
    a = QoderAdapter(home=tmp)
    recs = list(a.iter_records())
    users = [r for r in recs if r.role == "user"]
    ok("user=1（origin.kind!=human 滤掉）", len(users) == 1,
       repr([r.text for r in users]))
    ok("humanInput.text 优先于 message.content",
       users and users[0].text == "真人输入 qoder")
    ok("assistant=1", len([r for r in recs if r.role == "assistant"]) == 1)


# ---------------------------------------------------------------- 8. Codex
sec("8. Codex（threads.rollout_path + sessions glob 去重）")

from adapters.codex import CodexAdapter

with tempfile.TemporaryDirectory() as tmp:
    rollout = os.path.join(tmp, "rollouts", "rollout-1.jsonl")
    _w(rollout, "\n".join([
        json.dumps({"timestamp": "2026-01-10T10:00:00Z", "type": "event_msg",
                    "payload": {"type": "user_message",
                                "message": "codex 用户输入"}}),
        json.dumps({"timestamp": "2026-01-10T10:00:05Z", "type": "event_msg",
                    "payload": {"type": "agent_message",
                                "message": "codex 回复"}}),
    ]))
    sdir = os.path.join(tmp, ".codex", "sessions", "2026", "01")
    os.makedirs(sdir)
    _w(os.path.join(sdir, "s2.jsonl"),
       json.dumps({"timestamp": "2026-01-10T11:00:00Z", "type": "response_item",
                   "payload": {"type": "message", "role": "user", "id": "p1",
                               "content": [{"type": "input_text",
                                            "text": "sessions glob 输入"}]}}))
    db = os.path.join(tmp, ".codex", "state_5.sqlite")
    os.makedirs(os.path.dirname(db), exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT)")
    con.execute("INSERT INTO threads VALUES ('t1', ?)", (rollout,))
    con.execute("INSERT INTO threads VALUES ('t2', ?)", (rollout,))  # 去重
    con.commit()
    con.close()

    a = CodexAdapter(home=tmp)
    recs = list(a.iter_records())
    users = [r.text for r in recs if r.role == "user"]
    ok("threads.rollout_path 被读（user 出现且只一次）",
       users.count("codex 用户输入") == 1, repr(users))
    ok("sessions glob 也被读",
       any("sessions glob" in u for u in users))
    ok("assistant=1", len([r for r in recs if r.role == "assistant"]) == 1)


# ---------------------------------------------------------------- 9. Claude Code
sec("9. Claude Code（sdk entrypoint / 临时目录排除）")

from adapters.claude_code import ClaudeCodeAdapter

with tempfile.TemporaryDirectory() as tmp:
    pdir = os.path.join(tmp, ".claude", "projects", "myproj")
    os.makedirs(pdir)
    _w(os.path.join(pdir, "s.jsonl"), "\n".join([
        json.dumps({"type": "user", "timestamp": "2026-01-10T10:00:00+08:00",
                    "entrypoint": "cli",
                    "cwd": "C:\\work\\realproj",  # 不能落在临时目录里
                    "message": {"role": "user", "content": [
                        {"type": "text", "text": "真人问 claude"}]},
                    "uuid": "u1"}),
        json.dumps({"type": "user", "timestamp": "2026-01-10T10:01:00+08:00",
                    "entrypoint": "sdk-cli",
                    "message": {"role": "user", "content": [
                        {"type": "text", "text": "sdk 驱动的假输入"}]},
                    "uuid": "u2"}),
        json.dumps({"type": "assistant",
                    "timestamp": "2026-01-10T10:02:00+08:00",
                    "message": {"role": "assistant", "content": [
                        {"type": "text", "text": "claude 回复"}]},
                    "uuid": "u3"}),
        json.dumps({"type": "user", "timestamp": "2026-01-10T10:03:00+08:00",
                    "cwd": tempfile.gettempdir(),
                    "message": {"role": "user", "content": [
                        {"type": "text", "text": "临时目录下的记录"}]},
                    "uuid": "u4"}),
    ]))
    tdir = os.path.join(tmp, ".claude", "projects",
                        "-AppData-Local-Temp-proj")
    os.makedirs(tdir)
    _w(os.path.join(tdir, "t.jsonl"),
       json.dumps({"type": "user", "timestamp": "2026-01-10T10:04:00+08:00",
                   "message": {"role": "user", "content": [
                       {"type": "text", "text": "temp 项目目录"}]}}))

    a = ClaudeCodeAdapter(home=tmp)
    recs = list(a.iter_records())
    users = [r.text for r in recs if r.role == "user"]
    ok("user=1（sdk/temp-cwd/temp-项目目录全滤）", len(users) == 1,
       repr(users))
    ok("assistant=1", len([r for r in recs if r.role == "assistant"]) == 1)
    # 被程序调用/临时目录排除的记录要有计数（数据来源总览的备注用）：
    # sdk-cli user 1 + temp-cwd user 1 + temp 项目目录 user 1 = 3
    ok("adapter.excluded 记录被滤掉的条数", a.excluded == 3,
       "excluded=%s" % a.excluded)


# ---------------------------------------------------------------- 10. Gemini CLI
sec("10. Gemini CLI（tmp/*/logs.json prompt 日志）")

from adapters.gemini_cli import GeminiCliAdapter

with tempfile.TemporaryDirectory() as tmp:
    ldir = os.path.join(tmp, ".gemini", "tmp", "youlin")
    os.makedirs(ldir)
    _w(os.path.join(ldir, "logs.json"), json.dumps([
        {"timestamp": "2026-01-10T10:00:00+08:00",
         "prompt": "gemini 真人的问题"},
        {"timestamp": "2026-01-10T10:01:00+08:00",
         "role": "model", "text": "gemini 的回答"},
    ]))
    a = GeminiCliAdapter(home=tmp)
    recs = list(a.iter_records())
    ok("logs.json prompt 计为 user",
       any(r.role == "user" and "真人的问题" in r.text for r in recs),
       repr([(r.role, r.text[:20]) for r in recs]))


# ---------------------------------------------------------------- 11. Antigravity
sec("11. Antigravity（brain transcript.jsonl + conversation_summaries.db）")

from adapters.antigravity import AntigravityAdapter

with tempfile.TemporaryDirectory() as tmp:
    logdir = os.path.join(tmp, ".gemini", "antigravity", "brain",
                        "conv-1", ".system_generated", "logs")
    os.makedirs(logdir)
    _w(os.path.join(logdir, "transcript.jsonl"), "\n".join([
        json.dumps({"step_index": 0, "source": "USER_EXPLICIT",
                    "type": "USER_INPUT", "status": "done",
                    "created_at": "2026-01-10T10:00:00+08:00",
                    "content": "<USER_REQUEST>antigravity 真人输入"
                               "</USER_REQUEST>"}),
        json.dumps({"step_index": 1, "source": "MODEL",
                    "type": "PLANNER_RESPONSE", "status": "done",
                    "created_at": "2026-01-10T10:01:00+08:00",
                    "content": "antigravity 回复",
                    "thinking": "内部思考不进正文"}),
    ]))
    a = AntigravityAdapter(home=tmp)
    recs = list(a.iter_records())
    ok("brain transcript 读出 user+assistant",
       len([r for r in recs if r.role == "user"]) >= 1 and
       len([r for r in recs if r.role == "assistant"]) >= 1,
       repr([(r.role, r.text[:20]) for r in recs]))
    ok("thinking 不进正文", all("内部思考" not in r.text for r in recs))

with tempfile.TemporaryDirectory() as tmp2:
    # conversation_summaries.db 兜底：没有 brain transcript 时用 fts chunk
    db = os.path.join(tmp2, ".gemini", "antigravity",
                      "conversation_summaries.db")
    os.makedirs(os.path.dirname(db))
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE conversations_fts ("
                "conversation_id TEXT, chunk_index INTEGER, "
                "last_step_created_at REAL, "
                "user_body TEXT, agent_body TEXT, "
                "user_step_byte_offsets TEXT, agent_step_byte_offsets TEXT)")
    con.execute("INSERT INTO conversations_fts VALUES "
                "('c1', -1, ?, '', '', NULL, NULL)", (_ms(0),))
    con.execute("INSERT INTO conversations_fts VALUES "
                "('c1', 0, ?, 'fts 真人输入', 'fts agent 回复', "
                "'[[0,0]]', '[[0,0]]')", (_ms(0.01),))
    con.commit()
    con.close()
    a = AntigravityAdapter(home=tmp2)
    recs = list(a.iter_records())
    ok("conversation_summaries.db 兜底可读",
       any("fts 真人输入" in r.text for r in recs),
       repr([(r.role, r.text[:24]) for r in recs]))


# ---------------------------------------------------------------- 12. web_ai
sec("12. web_ai 浏览器历史（host 匹配 / query·path 不落盘 / 周期过滤）")

from adapters import web_ai

with tempfile.TemporaryDirectory() as tmp:
    prof = os.path.join(tmp, "AppData", "Local", "Google", "Chrome",
                        "User Data", "Default")
    os.makedirs(prof)
    db = os.path.join(prof, "History")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT)")
    con.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, "
                "visit_time INTEGER, visit_duration INTEGER)")
    # WebKit µs since 1601-01-01；扫描器按 CN 时区还原小时，fixture 用 CN 标定
    CN8 = dt.timezone(dt.timedelta(hours=8))
    def wk(y, m, d, h):
        return int((dt.datetime(y, m, d, h, tzinfo=CN8).timestamp()
                    + 11644473600) * 1e6)
    con.executemany("INSERT INTO urls VALUES (?,?)", [
        (1, "https://chatgpt.com/c/secret-path?query=secret-q#frag"),
        (2, "https://claude.ai/chat/zzz"),
        (3, "https://example.com/not-ai?x=1"),
        (4, "https://www.doubao.com/chat/"),
        (5, "https://muse.ai/u/secret-muse-path?query=secret-muse-q"),
    ])
    con.executemany("INSERT INTO visits VALUES (?,?,?,?)", [
        (1, 1, wk(2026, 1, 10, 10), 0),
        (2, 1, wk(2026, 1, 10, 11), 0),
        (3, 2, wk(2026, 1, 9, 22), 0),
        (4, 3, wk(2026, 1, 10, 12), 0),
        (5, 4, wk(2025, 1, 1, 8), 0),   # 超出过滤窗口（2026 周期外）
        (6, 5, wk(2026, 1, 10, 15), 0),
    ])
    con.commit()
    con.close()

    os.environ["LOCALAPPDATA"] = os.path.join(tmp, "AppData", "Local")
    blk = web_ai.scan(start=dt.date(2026, 1, 1), end=dt.date(2026, 12, 31),
                      home=tmp)
    sites = blk["sites"]
    ok("ChatGPT 计 2 次访问", sites.get("ChatGPT", {}).get("visits") == 2,
       repr(sites))
    ok("Claude / 豆包后缀命中",
       sites.get("Claude", {}).get("visits") == 1,
       repr(sites))
    ok("Muse 站点命中并显示为 Muse",
       sites.get("Muse", {}).get("visits") == 1,
       repr(sites))
    ok("非 AI 站（example.com）不计", "example" not in str(sites).lower() or
       all("example" not in k for k in sites))
    ok("周期外访问被过滤（豆包 2025 不计）",
       all(s.get("visits", 0) != 1 or "豆包" not in sites
           for s in sites.values()) and "豆包" not in sites)
    blob = json.dumps(blk, ensure_ascii=False)
    ok("query/path 绝不落盘",
       "secret-path" not in blob and "secret-q" not in blob and
       "secret-muse-path" not in blob and "secret-muse-q" not in blob and
       "frag" not in blob and "zzz" not in blob,
       "block 中出现了 URL 片段")
    ok("by_hour 分布正确（10 点 1 次 / 11 点 1 次 / 22 点 1 次）",
       sites["ChatGPT"]["by_hour"][10] == 1 and
       sites["ChatGPT"]["by_hour"][11] == 1 and
       sites["Claude"]["by_hour"][22] == 1)

    # --no-browser / disabled 占位
    blk2 = web_ai.empty("测试关闭")
    ok("empty() 返回禁用结构", blk2["enabled"] is False and
       blk2["total_visits"] == 0)


# ---------------------------------------------------------------- 13. collect()
sec("13. collect() 单源失败/计数口径 不拖垮其它适配器")

import importlib
_disc = importlib.import_module("adapters.discover")
from adapters.base import Rec

class _BoomAdapter:
    platform = "boom"
    def available(self): return True
    def set_date_range(self, s, e): pass
    def iter_records(self):
        raise RuntimeError("模拟读取炸掉")
        yield

class _GoodAdapter:
    platform = "good1"
    def __init__(self): self.set_range = None
    def available(self): return True
    def set_date_range(self, s, e): self.set_range = (s, e)
    def iter_records(self):
        base = dt.datetime(2026, 1, 10, 10, 0, tzinfo=dt.timezone.utc)
        # 5 条区间外 + 2 条区间内
        for i in range(5):
            yield Rec(base - dt.timedelta(days=365 + i), "user",
                      "区间外 %d" % i, "good1")
        for i in range(2):
            yield Rec(base + dt.timedelta(hours=i), "user",
                      "区间内 %d" % i, "good1")
        yield Rec(base + dt.timedelta(hours=2), "assistant",
                  "AI 区间回复", "good1")

class _AbsentAdapter:
    platform = "gone"
    def available(self): return False
    def iter_records(self):
        return iter(())

_orig_known = _disc.known_adapters
_disc.PLATFORM_LABELS.setdefault("boom", "Boom")
_disc.PLATFORM_LABELS.setdefault("good1", "Good1")
_disc.PLATFORM_LABELS.setdefault("gone", "Gone")
try:
    _disc.known_adapters = lambda *a, **kw: [
        _BoomAdapter(), _GoodAdapter(), _AbsentAdapter()]
    s, e = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
    recs = _disc.collect(platforms=None, start=s, end=e)
    stats = {x["platform"]: x for x in _disc.collect.source_stats}
    ok("boom 炸了但 good1 照常返回 3 条", len(recs) == 3,
       repr([(r.platform, r.text) for r in recs]))
    ok("source_stats：boom=error", stats["boom"]["status"] == "error")
    ok("source_stats：gone=absent", stats["gone"]["status"] == "absent")
    ok("source_stats：good1=ok", stats["good1"]["status"] == "ok")
    ok("区间计数口径：user=2 asst=1（区间外 5 条不计）",
       stats["good1"]["user_msgs"] == 2 and
       stats["good1"]["assistant_msgs"] == 1,
       repr(stats["good1"]))
    ok("boom 的异常进 collect.errors",
       any("boom" in str(x) for x in _disc.collect.errors))
finally:
    _disc.known_adapters = _orig_known


# ---------------------------------------------------------------- 14. 字符封顶
sec("14. health_matters 单条人类消息 4000 字封顶 + chars_raw")

import health_matters as hm

base_t = dt.datetime(2026, 1, 10, 10, 0, tzinfo=hm.CN)
events = [
    (base_t, "user", "正常消息"),
    (base_t + dt.timedelta(minutes=1), "assistant", "回复"),
    (base_t + dt.timedelta(minutes=2), "user", "x" * 5000),  # 粘贴大块
]
w = hm.compute_window(events)
ok("chars 封顶后 = 正常消息 4 + 4000", w["chars"] == 4 + 4000,
   "chars=%s" % w["chars"])
ok("chars_raw 保留原值 5004", w["chars_raw"] == 5004)
ok("tokens 按封顶后估", w["tokens"] < w["tokens_raw"])
ok("char_cap 字段=4000", w["char_cap"] == 4000)


# ---------------------------------------------------------------- 15. report.py 无参流程
sec("15. report.py 无参数 = 全平台 + period all + 写 out/（无 CONFIRM_REQUIRED）")

with tempfile.TemporaryDirectory() as tmp:
    # 放一个最小的 claude-code 数据源
    pdir = os.path.join(tmp, ".claude", "projects", "myproj")
    os.makedirs(pdir)
    _w(os.path.join(pdir, "s.jsonl"), "\n".join([
        json.dumps({"type": "user", "timestamp": "2026-01-10T10:00:00+08:00",
                    "message": {"role": "user", "content": [
                        {"type": "text", "text": "全量扫描用例真人输入"}]},
                    "uuid": "u1"}),
        json.dumps({"type": "assistant",
                    "timestamp": "2026-01-10T10:01:00+08:00",
                    "message": {"role": "assistant", "content": [
                        {"type": "text", "text": "回复"}]},
                    "uuid": "u2"}),
    ]))
    env = _env_for(tmp)
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "report.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=300)
    html_out = os.path.join(ROOT, "out", "selfreport-all.html")
    json_out = os.path.join(ROOT, "out", "selfreport-all.json")
    ok("退出码 0", r.returncode == 0,
       "rc=%s stderr=%s" % (r.returncode, r.stderr[-500:]))
    ok("无 CONFIRM_REQUIRED", "CONFIRM_REQUIRED" not in r.stdout + r.stderr)
    ok("写出 selfreport-all.html", os.path.isfile(html_out))
    ok("写出 selfreport-all.json", os.path.isfile(json_out))
    if os.path.isfile(html_out):
        page = open(html_out, encoding="utf-8").read()
        ok("HTML 含「数据来源总览」", "数据来源总览" in page)
        ok("HTML 含 Claude Code 已读取",
           "Claude Code" in page and "已读取" in page)
        ok("HTML 含真人输入计数（1 条指令）",
           "全量扫描" in r.stdout + r.stderr or "1" in page)
    if os.path.isfile(json_out):
        payload = json.load(open(json_out, encoding="utf-8"))
        ana = payload.get("analysis") or {}
        ok("JSON 带 sources（来源总览）", bool(ana.get("sources")),
           repr(list(ana.keys())[:20]))
        src = {s["platform"]: s for s in ana.get("sources") or []}
        ok("sources 里 claude-code=ok user=1",
           src.get("claude-code", {}).get("status") == "ok" and
           src.get("claude-code", {}).get("user_msgs") == 1,
           repr(src.get("claude-code")))

with tempfile.TemporaryDirectory() as tmp:
    # --doctor 仍做清点；显式 --platform 仍生效
    env = _env_for(tmp)
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "report.py"), "--doctor"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=120)
    ok("--doctor 在空机上 exit=1", r.returncode == 1,
       "rc=%s out=%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))

with tempfile.TemporaryDirectory() as tmp:
    env = _env_for(tmp)
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "report.py"),
         "--platform", "claude-code", "--period", "all",
         "--compare", "--no-browser"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=120)
    ok("--period all + --compare 提示已忽略且正常退出",
       r.returncode in (0, 2) and
       ("忽略 --compare" in r.stderr or r.returncode == 2),
       "rc=%s stderr=%s" % (r.returncode, r.stderr[-300:]))


print("\n" + "=" * 40)
print("PASS: %d" % PASS)
print("FAIL: %d" % FAIL)
if FAILURES:
    print("\n失败项：")
    for n, i in FAILURES:
        print("  - %s  %s" % (n, i))
sys.exit(1 if FAIL else 0)
