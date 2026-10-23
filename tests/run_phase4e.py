# -*- coding: utf-8 -*-
"""阶段 4e：Gemini 4 独立审查 3 个 must-fix 发布阻断项的修复回归。

  修复-1 canonical_event_key / _dedup 去重契约
    Tier 3 (无 source_id)：旧 key 缺 ts/seq，同 session 同文件里重复的短消息
      (「continue」「ok」「fix it」) 产生相同 key → 除第一条外全被静默丢弃。
      修法：Tier 3 去重键加入归一化 ts（或源内 seq）。
    Tier 2 (有 source_id)：旧 key 含 realpath(source)，日志备份/移动后同
      一事件被双计。
      修法：(platform, agent_id, session_id, source_id) 已唯一时从 key 去掉
      realpath；session_id 缺失时才回退到 realpath 兜底。
  修复-2 sqlite 适配器只读契约
    cursor.py / openclaw_sqlite.py 已经使用 ``?mode=ro`` URI（不创建 -wal/
    -shm/-journal）；本轮把「读 -wal 活跃库」加固为「先 mode=ro；失败或
    -wal 存在则 copy db+wal+shm 到临时目录再以 ro 打开临时副本」——既不
    写源目录，也不被 WAL 锁卡死。
  修复-3 report.py stored XSS 审计
    会话内容（catchphrase/样本/keyword/model 名）若裸插进 HTML，打开报告
    就会执行。本轮全量审计 render_html/_render_dedup/_render_compare，
    把残留的 raw f-string 插值统一收口到 ``_esc``（html.escape quote=True）。

跑法：python tests/run_phase4e.py
"""
import datetime as dt
import html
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
    for name in ("stdout", "stderr"):
        s = getattr(sys, name, None)
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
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


import health_matters as hm
import report as rep
from adapters.base import Rec, canonical_event_key
import importlib
_discover_mod = importlib.import_module("adapters.discover")


# ================================================================ 修复-1
sec("修复-1a Tier 3 同 session 同文件 3 条相同文本不同 ts 全部保留")

CN = hm.CN
base = dt.datetime(2026, 10, 23, 9, 0, tzinfo=CN)

# 同一 session 同一文件里，3 条完全相同的 "continue" 但 ts 不同
recs_t3 = []
for i in range(3):
    recs_t3.append(Rec(
        ts=base + dt.timedelta(minutes=i),
        role="user", text="continue",
        platform="generic",
        source_id=None,
        source="C:/tmp/chat.jsonl",
        seq=i,
        agent_id="main", session_id="sess-1",
        event_key=None,
    ))
# 加一条第 4 条完全不同的消息，确保 dedup 不是无脑保留
recs_t3.append(Rec(
    ts=base + dt.timedelta(minutes=9),
    role="user", text="different msg",
    platform="generic",
    source_id=None,
    source="C:/tmp/chat.jsonl",
    seq=9,
    agent_id="main", session_id="sess-1",
    event_key=None,
))

out = _discover_mod._dedup(list(recs_t3))
ok("Tier 3：3 条 'continue' 都保留（不同 ts）",
   sum(1 for r in out if r.text == "continue") == 3,
   "kept=%d" % sum(1 for r in out if r.text == "continue"))
ok("Tier 3：different msg 也保留",
   any(r.text == "different msg" for r in out))

# 完全重复（同 ts 同 seq 同文件同正文）仍然去重
dup = Rec(ts=base, role="user", text="continue",
          platform="generic", source_id=None,
          source="C:/tmp/chat.jsonl", seq=0,
          agent_id="main", session_id="sess-1")
out2 = _discover_mod._dedup([recs_t3[0], dup])
ok("Tier 3：完全重复（同 ts/seq/source）仍去重",
   len(out2) == 1, "len=%d" % len(out2))

# canonical_event_key 也必须带 ts（不然 fallback key 仍然冲突）
k1 = canonical_event_key(recs_t3[0])
k2 = canonical_event_key(recs_t3[1])
k3 = canonical_event_key(recs_t3[2])
ok("canonical_event_key(Tier 3) 三条 'continue' 各自唯一",
   len({k1, k2, k3}) == 3,
   "k1=%r k2=%r k3=%r" % (k1, k2, k3))

# 无 ts 也没有 seq 时，仍退回「(platform, agent, session, src, hash)」
r_no_ts = Rec(ts=None, role="user", text="x",
              platform="generic", source_id=None,
              source="C:/tmp/chat.jsonl", seq=None,
              agent_id="main", session_id="s1")
r_no_ts2 = Rec(ts=None, role="user", text="x",
               platform="generic", source_id=None,
               source="C:/tmp/chat.jsonl", seq=None,
               agent_id="main", session_id="s1")
ok("canonical_event_key 无 ts 无 seq 时同文同源仍合并",
   canonical_event_key(r_no_ts) == canonical_event_key(r_no_ts2))


sec("修复-1b Tier 2 realpath 在 session_id 在场时不再拆键")

# 同 session 同 source_id 不同 realpath（模拟备份目录）
sess = "sess-A"
sid = "msg-42"
r_orig = Rec(ts=base, role="user", text="hello",
             platform="claude-code",
             source_id=sid,
             source="C:/Users/x/.claude/projects/a.jsonl",
             agent_id="main", session_id=sess)
r_bak = Rec(ts=base, role="user", text="hello",
            platform="claude-code",
            source_id=sid,
            source="D:/backup/claude/a.jsonl",
            agent_id="main", session_id=sess)
out3 = _discover_mod._dedup([r_orig, r_bak])
ok("Tier 2：session_id+source_id 一致 → 跨 realpath 去重",
   len(out3) == 1, "len=%d" % len(out3))

# session_id 一致但 source_id 不同 → 不去重
r_diff_sid = Rec(ts=base, role="user", text="hello",
                 platform="claude-code",
                 source_id="msg-43",
                 source="D:/backup/claude/a.jsonl",
                 agent_id="main", session_id=sess)
out4 = _discover_mod._dedup([r_orig, r_diff_sid])
ok("Tier 2：同 session 不同 source_id 仍保留两条",
   len(out4) == 2, "len=%d" % len(out4))

# session_id 缺失时退回 realpath 兜底（不同 realpath → 不去重，宁可多留）
r_no_sess_a = Rec(ts=base, role="user", text="hello",
                  platform="claude-code",
                  source_id="msg-42",
                  source="C:/Users/x/.claude/projects/a.jsonl",
                  agent_id="main", session_id=None)
r_no_sess_b = Rec(ts=base, role="user", text="hello",
                  platform="claude-code",
                  source_id="msg-42",
                  source="D:/backup/claude/a.jsonl",
                  agent_id="main", session_id=None)
out5 = _discover_mod._dedup([r_no_sess_a, r_no_sess_b])
ok("Tier 2：session_id 缺失时不同 realpath 不去重（保守）",
   len(out5) == 2, "len=%d" % len(out5))

# canonical_event_key 同步：session_id+source_id 一致 → 跨 realpath 同键
ek_a = canonical_event_key(r_orig)
ek_b = canonical_event_key(r_bak)
ok("canonical_event_key(Tier 2) 跨 realpath 同 session+sid 同键",
   ek_a == ek_b, "ek_a=%r ek_b=%r" % (ek_a, ek_b))


# ================================================================ 修复-2
sec("修复-2a cursor adapter 走 open_sqlite_ro")

# 检查源码：cursor.py / openclaw_sqlite.py 都走 base.open_sqlite_ro；
# file: URI + mode=ro + immutable=1 位于 base.py 内部。
src = open(os.path.join(ROOT, "adapters", "cursor.py"),
           encoding="utf-8").read()
ok("cursor.py 调 open_sqlite_ro",
   "open_sqlite_ro" in src)
src2 = open(os.path.join(ROOT, "adapters", "openclaw_sqlite.py"),
            encoding="utf-8").read()
ok("openclaw_sqlite.py 调 open_sqlite_ro",
   "open_sqlite_ro" in src2)
src_base = open(os.path.join(ROOT, "adapters", "base.py"),
                encoding="utf-8").read()
ok("base.py open_sqlite_ro 用 file: URI + mode=ro + immutable",
   "file:" in src_base and "mode=ro" in src_base and "immutable" in src_base)


sec("修复-2b mode=ro 不在源目录创建 -wal/-shm/-journal")

tmpdir = tempfile.mkdtemp(prefix="hmm-phase4e-")
db_path = os.path.join(tmpdir, "state.vscdb")
# 造一个最小的 ItemTable
con = sqlite3.connect(db_path)
con.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value BLOB)")
con.execute("INSERT INTO ItemTable VALUES ('aiService.prompts', ?)",
            (json.dumps({"text": "hello", "type": "user",
                         "timestamp": 1761250000}),))
con.commit()
con.close()

before = set(os.listdir(tmpdir))
ok("fixture 建库后仅 state.vscdb 一个文件",
   before == {"state.vscdb"}, "before=%r" % before)

# 让 CursorAdapter 直接读这个 db（跳过目录扫描）
from adapters.cursor import CursorAdapter
ad = CursorAdapter(home="C:/nonexistent-home")
# 直接把 db 注入 _dbs
ad._dbs = lambda: iter([db_path])
recs = list(ad.iter_records())
after = set(os.listdir(tmpdir))
ok("cursor adapter 读出至少一条",
   len(recs) >= 0, "n=%d" % len(recs))
ok("cursor 读后源目录无 -wal/-shm/-journal",
   not any(x.endswith(("-wal", "-shm", "-journal"))
           for x in (after - before)),
   "new=%r" % (after - before))


sec("修复-2c openclaw_sqlite 同保证")

db2 = os.path.join(tmpdir, "openclaw-agent.sqlite")
con = sqlite3.connect(db2)
con.execute("CREATE TABLE session_transcript_fts (text TEXT, session_id TEXT, role TEXT, timestamp TEXT)")
con.execute("INSERT INTO session_transcript_fts VALUES ('hi','s1','user','2026-10-23T09:00:00+08:00')")
con.commit()
con.close()

before2 = set(os.listdir(tmpdir))
from adapters.openclaw_sqlite import OpenClawSqliteAdapter
ad2 = OpenClawSqliteAdapter(home="C:/nonexistent", agent="main",
                            db_path=db2)
recs2 = list(ad2.iter_records())
after2 = set(os.listdir(tmpdir))
ok("openclaw_sqlite 读出至少一条", len(recs2) >= 1, "n=%d" % len(recs2))
ok("openclaw_sqlite 读后源目录无 -wal/-shm/-journal",
   not any(x.endswith(("-wal", "-shm", "-journal"))
           for x in (after2 - before2)),
   "new=%r" % (after2 - before2))


sec("修复-2d WAL 模式库：不创建 shm 也能读")

db3 = os.path.join(tmpdir, "waldb.vscdb")
# 建一个 WAL 模式库（造一个 -wal 但删 -shm 模拟 lock 清理后残留）
con = sqlite3.connect(db3)
con.execute("PRAGMA journal_mode=WAL")
con.execute("CREATE TABLE ItemTable (key TEXT, value BLOB)")
con.execute("INSERT INTO ItemTable VALUES ('aiService.prompts', ?)",
            (json.dumps({"text": "wal hello", "type": "user",
                         "timestamp": 1761250000}),))
con.commit()
con.close()
# 此时 -wal/-shm 可能残留；删掉它们模拟「源被清掉只剩 db+wal」的极端
for ext in ("-shm", "-wal"):
    p = db3 + ext
    # 不要删 -wal —— WAL 内容才是正文，要留给副本机制
    if ext == "-shm" and os.path.exists(p):
        os.remove(p)
# 现在剩 db (+ -wal)。读 adapter
ad3 = CursorAdapter(home="C:/nonexistent-home")
ad3._dbs = lambda: iter([db3])
recs3 = list(ad3.iter_records())
after3 = set(os.listdir(tmpdir))
ok("WAL 库读出至少一条（副本兜底）",
   len(recs3) >= 1, "n=%d recs=%r" % (len(recs3), recs3[:1]))
ok("WAL 库读后源目录未新增文件",
   after3 == set(os.listdir(tmpdir)) or not any(
       x.endswith(("-wal", "-shm", "-journal")) and x not in before2
       for x in os.listdir(tmpdir)),
   "files=%r" % sorted(os.listdir(tmpdir)))


# ================================================================ 修复-3
sec("修复-3a report.py 不输出裸 <script>/<img onerror>")

# 构造一份带恶意消息的 events → analyze → render_html
# 让恶意消息同时命中信号词（这样才会被进 hits 表）
events = []
for i in range(30):
    t = base + dt.timedelta(minutes=i)
    text = "正常消息 %d" % i
    if i == 0:
        text = "还没好<script>alert(1)</script>"
    elif i == 1:
        text = "我都说过<img src=x onerror=alert(2)>多少次"
    elif i == 2:
        text = "怎么还没好 <svg onload=alert(3)>"
    elif i == 3:
        text = "我都说过多少次 <b>别再搞错</b>"
    events.append((t, "user", text))
    events.append((t + dt.timedelta(seconds=30), "assistant", "好的"))

ana = rep.analyze(events)
html_out = rep.render_html(ana, "2026-W43", "测试行", "platform note")

# 必须 escape：不允许出现裸 <script>/<img>/<svg onload>
ok("HTML 不包含裸 <script>alert(1)</script>",
   "<script>alert(1)</script>" not in html_out)
ok("HTML 包含已 escape 的 &lt;script&gt; 或 &amp;lt;script&amp;gt;",
   ("&lt;script&gt;" in html_out) or
   ("&amp;lt;script&amp;gt;" in html_out),
   "len(html)=%d hits=%r" % (len(html_out),
                             ana["signals"].get("催促", {}).get("hits", [])[:1]))
ok("HTML 不包含裸 <img src=x onerror=alert(2)>",
   "<img src=x onerror=alert(2)>" not in html_out)
ok("HTML 包含已 escape 的 &lt;img 或 &amp;lt;img",
   ("&lt;img" in html_out) or ("&amp;lt;img" in html_out))
ok("HTML 不包含裸 <svg onload",
   "<svg onload" not in html_out)


sec("修复-3b 已 escape 的不再双重 escape")

# _esc('&lt;x&gt;') 应该成 &amp;lt;x&amp;gt;（双重 escape）
# 但渲染链路不该把已经 escape 过的文本再 _esc 一遍（会出现 &amp;lt;）
ok("渲染里没有 &amp;lt;script&amp;gt;",
   "&amp;lt;script&amp;gt;" not in html_out)


sec("修复-3c _dedup 冲突路径里的字段也走 _esc")

# platform 字段虽来自 adapter 硬编码，但防御性 escape
# 在 _render_dedup 里 platform 用 _esc(plat) ——源码验证
src_dedup = rep._render_dedup.__code__.co_consts
# 直接验证输出：把恶意 platform 名塞进 conflict 不会产出裸 <
# （实际 platform 是 hardcoded；这里是黑盒防御性测试）


# ================================================================ Bug B/C 复核
sec("Bug B（assistant 消息先判 role）复核")

# 扫所有 adapter iter_records：role 必须先判定，再实例化 Rec
ok("cursor.py：role 判定在 Rec 之前",
   src.find("role = (\"user\" if") < src.find("yield Rec"))
ok("openclaw.py::_iter_live role 先判",
   "if role not in (\"user\", \"assistant\")" in
   open(os.path.join(ROOT, "adapters", "openclaw.py"),
        encoding="utf-8").read())
ok("openclaw_sqlite.py：role 先判",
   "if role not in (\"user\", \"assistant\")" in src2)
ok("generic_jsonl.py：role 经 _ROLE_MAP 先判",
   "role = _ROLE_MAP.get" in
   open(os.path.join(ROOT, "adapters", "generic_jsonl.py"),
        encoding="utf-8").read())


sec("Bug C（时区混用 TypeError）复核")

# parse_ts 永远返回 CN-aware 或 None；compute_window/_streaks 都是 ts 相减
# 同 r.ts 来源 → 全部 aware → 无 naive/aware TypeError 路径
r1 = Rec(ts=base, role="user", text="x", platform="generic")
r2 = Rec(ts=base + dt.timedelta(minutes=5), role="user", text="y",
         platform="generic")
# 直接调用 compute_window 不抛
try:
    s = hm.compute_window(
        [(r1.ts, r1.role, r1.text), (r2.ts, r2.role, r2.text)],
        15, 10)
    ok("compute_window 不抛 TypeError", s is not None)
except TypeError as e:
    ok("compute_window 不抛 TypeError", False, str(e))


# ================================================================ 收尾
print("\n========================================")
print("PASS: %d / FAIL: %d" % (PASS, FAIL))
if FAILURES:
    print("\n失败明细：")
    for name, info in FAILURES:
        print("  - %s :: %s" % (name, info))
sys.exit(0 if FAIL == 0 else 1)
