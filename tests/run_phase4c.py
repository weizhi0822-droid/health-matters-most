# -*- coding: utf-8 -*-
"""阶段 4c：NAS 真实数据实测发现的 4 个 bug + 2 个体验优化 的回归测试。

NAS 用 27497 行/1962 文件的真实 openclaw 数据实测后发现：

  P0-1 运行时注入的伪 user 消息未过滤（`A background task completed.` 等）
       → 60 条"指令"里 3 条是幻影，16 条损耗里 5 条是幻影（31%）
  P0-2 HTML 数字自相矛盾：16 条 / 20.7%（lose_total 与 lose_pct 分子口径不一致）
  P1   关键词误报："我说过"/"重复"/"html" 单词太宽
  P2   多信号重复计数：1 条消息命中 3 个信号被计 3 次
  优化1 health_matters --json 与 report --json 语义不一致（前者全量 dump）
  优化2 Windows console GBK 乱码（iocfg.setup_stdio 未在所有入口生效）

跑法：python tests/run_phase4c.py
"""
import json
import os
import re
import subprocess
import sys
import datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    import iocfg
    iocfg.setup_stdio()
except Exception:
    # 兑底：stdout/stderr 转 UTF-8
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


# ---------------------------------------------------------------- P0-1
sec("P0-1 伪 user 消息前缀过滤")

from adapters.base import is_system, SYSTEM_PREFIXES, RUNTIME_INJECTED_PREFIXES
import health_matters as hm

# 两个文件共享同一常量（防再分叉）
ok("SYSTEM_PREFIXES 与 RUNTIME_INJECTED_PREFIXES 同源",
   SYSTEM_PREFIXES is RUNTIME_INJECTED_PREFIXES,
   "两份常量已分叉")
ok("health_matters._SYSTEM_PREFIXES 引用 adapters.base.RUNTIME_INJECTED_PREFIXES",
   hm._SYSTEM_PREFIXES is RUNTIME_INJECTED_PREFIXES,
   "health_matters 仍维护独立前缀表")

# 新前缀存在
need = ("A background task completed.", "A background task failed.")
for p in need:
    ok("前缀表包含 %r" % p, p in SYSTEM_PREFIXES)

# 行为级：is_system 能识别 NAS 实测出来的伪 user 消息
samples = [
    "A background task completed. The task finished running.",
    "A background task failed. Please retry.",
    "a background task completed. something",   # 小写也要识别
    "  A background task completed. trailing",
    "prefix [Subagent Context] inline",
    "[OpenClaw exec completion] foo",
]
for s in samples:
    ok("is_system 识别 %r" % s[:50], is_system(s))
    ok("health_matters._is_system 识别 %r" % s[:50], hm._is_system(s))

# 真人消息不被误伤
real = [
    "帮我看下昨天的报告",
    "今天进度怎么样",
    "我记得你是不是跟我说过这个事",   # 正常回忆提问，不该被过滤
    "we should ship it",
]
for s in real:
    ok("is_system 不误伤 %r" % s[:30], not is_system(s))
    ok("hm._is_system 不误伤 %r" % s[:30], not hm._is_system(s))


# ---------------------------------------------------------------- P0-2
sec("P0-2 HTML 数字口径一致")

import report as rep

# 构造一个 fixture：60 条 user 消息，其中 16 条命中损耗信号
# （NAS 报告的实证数字），断言 lose_total/lose_pct/lose_msgs 三者口径一致。
base = dt.datetime(2026, 10, 20, 9, 0, tzinfo=hm.CN)
events = []
for i in range(60):
    t = base + dt.timedelta(minutes=i)
    if i < 11:    # 真实损耗 11 条（NAS 校准后）
        text = "我已经说过多少次了要先看日志"   # 命中 重复追问
    elif i < 16:  # 催促 5 条
        text = "进度怎么样到底好了没"
    else:
        text = "做点事情吧 %d" % i
    events.append((t, "user", text))
    events.append((t + dt.timedelta(seconds=30), "assistant", "好的"))

ana = rep.analyze(events)
ok("analyze 返回非空", ana is not None)
ok("user.count = 60", ana["user"]["count"] == 60, str(ana["user"]["count"]))
ok("lose_total = 16（16 次命中）", ana["lose_total"] == 16,
   "lose_total=%s" % ana["lose_total"])
ok("lose_msgs ≤ lose_total（多信号消息被去重）",
   ana["lose_msgs"] <= ana["lose_total"],
   "lose_msgs=%s lose_total=%s" % (ana["lose_msgs"], ana["lose_total"]))
# 口径一致性：lose_total/60 = lose_pct
expected_pct = round(16 / 60 * 100, 1)
ok("lose_pct = lose_total/N = %s%%" % expected_pct,
   abs(ana["lose_pct"] - expected_pct) < 0.05,
   "lose_pct=%s" % ana["lose_pct"])
ok("lose_weighted_pct 独立字段存在", "lose_weighted_pct" in ana)
# lose_min 用加权当量（不再是 lose_pct 直接乘）
ok("lose_min 用加权当量口径",
   abs(ana["lose_min"] - round(min(ana["base"]["active_min"], ana["read_min"])
                                  * ana["lose_weighted_pct"] / 100)) < 1)

# HTML 一致性：渲染出来的句子两个数字要能复算
html = rep.render_html(ana, "2026-10-20", "测试", "")
# 抓 hero 块里的 "占 N%"
m = re.search(r"带有「损耗信号」的消息 · 占 ([\d.]+)%", html)
ok("HTML 含「损耗信号」占比", m is not None)
if m:
    ok("HTML 占比与 lose_pct 一致",
       abs(float(m.group(1)) - ana["lose_pct"]) < 0.05,
       "html=%s json=%s" % (m.group(1), ana["lose_pct"]))
# 结论行应包含 "N 次命中" 和 "M 条消息"两个数字
m2 = re.search(r"<b>(\d+) 次命中（([\d.]+)%），涉及 (\d+) 条消息</b>", html)
ok("结论行含「N 次命中 / M 条消息」双口径", m2 is not None,
   "html 片段缺失")
if m2:
    ok("结论命中数=lose_total", int(m2.group(1)) == ana["lose_total"])
    ok("结论涉及消息=lose_msgs", int(m2.group(3)) == ana["lose_msgs"])


# ---------------------------------------------------------------- P1
sec("P1 关键词误报回归")

# NAS 实测两个误报案例：不能命中
false_positives = [
    ("我记得你是不是跟我说过这个事", "正常回忆提问"),
    ("这里别重复造轮子", "技术讨论"),
    ("帮我看下这个 html 怎么渲染", "技术讨论 html"),
]
for text, desc in false_positives:
    # 重复追问信号
    hit_rep = rep._hit(text, rep.SIGNALS["重复追问"]["words"])
    ok("重复追问 不命中 %r (%s)" % (text[:20], desc), not hit_rep)

# 「html」规则收紧：「写个 html 报告」不命中，「登记到 html 榜单」命中
ok("PROCESS_RULES.问题先登记 不命中纯 'html 报告'",
   not rep._hit("写个 html 报告", rep.PROCESS_RULES["问题先登记"]))
ok("PROCESS_RULES.问题先登记 命中 '登记到 html'",
   rep._hit("把这个问题登记到 html", rep.PROCESS_RULES["问题先登记"]))
ok("PROCESS_RULES.问题先登记 命中 'html 榜单'",
   rep._hit("输出 html 榜单", rep.PROCESS_RULES["问题先登记"]))

# 关键词收紧后的正常命中（防止过矫枉过正）
ok("'我说过多少次' 命中 重复追问",
   rep._hit("我说过多少次了", rep.SIGNALS["重复追问"]["words"]))
ok("'我跟你说过' 命中 重复追问",
   rep._hit("我跟你说过别这样", rep.SIGNALS["重复追问"]["words"]))

# 短消息保护：<6 字且关键词太短不计
ok("'又错' 2字消息命中（消息本体就是词）",
   rep._hit("又错", rep.SIGNALS["重复追问"]["words"]))
ok("'算了' 2字消息不被 '了/错' 类命中",
   not rep._hit("算了", ["了", "错"]))


# ---------------------------------------------------------------- P2
sec("P2 多信号去重")

# 构造：1 条消息命中 3 个信号 → lose_total=3，lose_msgs=1
events2 = []
for i in range(20):
    t = base + dt.timedelta(minutes=i)
    if i == 0:
        text = "我说过多少次了，错了又错，服了"   # 重复追问 + 纠错 + 情绪
    else:
        text = "正常消息 %d" % i
    events2.append((t, "user", text))
    events2.append((t + dt.timedelta(seconds=30), "assistant", "ok"))

ana2 = rep.analyze(events2)
ok("1 条消息命中多信号时 lose_total > lose_msgs",
   ana2["lose_total"] > ana2["lose_msgs"],
   "lose_total=%s lose_msgs=%s" % (ana2["lose_total"], ana2["lose_msgs"]))
ok("lose_msgs = 1", ana2["lose_msgs"] == 1, str(ana2["lose_msgs"]))
ok("lose_total ≥ 2（命中至少 2 个信号）",
   ana2["lose_total"] >= 2, str(ana2["lose_total"]))


# ---------------------------------------------------------------- 优化1
sec("优化-1 health_matters --json 语义统一")

# --json 帮助里说明默认精简
help_out = subprocess.run(
    [sys.executable, os.path.join(ROOT, "health_matters.py"), "--help"],
    capture_output=True, text=True, encoding="utf-8", errors="replace")
ok("health_matters --help 提到 --verbose",
   "--verbose" in (help_out.stdout or ""))
ok("health_matters --help 提到 --json 默认精简",
   "精简" in (help_out.stdout or "") or "dedup-" in (help_out.stdout or ""))

# --json 帮助里不再说"额外"（统一到 report.py 语义）
hm_src = open(os.path.join(ROOT, "health_matters.py"), encoding="utf-8").read()
ok("health_matters.py 有 --verbose flag",
   'ap.add_argument("--verbose"' in hm_src)


# ---------------------------------------------------------------- 优化2
sec("优化-2 Windows console GBK 乱码")

# iocfg.setup_stdio 设置 UTF-8 + errors=replace
iocfg_src = open(os.path.join(ROOT, "iocfg.py"), encoding="utf-8").read()
ok("iocfg.setup_stdio reconfigure utf-8",
   'reconfigure(encoding="utf-8"' in iocfg_src or "reconfigure(encoding='utf-8'" in iocfg_src)
ok("iocfg.setup_stdio errors=replace",
   'errors="replace"' in iocfg_src or "errors='replace'" in iocfg_src)
ok("iocfg.setup_stdio 同时改 stdout+stderr",
   '"stdout", "stderr"' in iocfg_src or "'stdout', 'stderr'" in iocfg_src)

# 每个入口都调 setup_stdio
for entry in ("health_matters.py", "report.py", "probe.py", "server.py",
              "trend.py", "promptkit.py", "shoot.py"):
    src = open(os.path.join(ROOT, entry), encoding="utf-8").read()
    ok("%s 调 iocfg.setup_stdio" % entry, "iocfg.setup_stdio()" in src)


# ---------------------------------------------------------------- 集成
sec("集成：fixture 含伪 user 消息时过滤")

# 端到端：构造一个 JSONL fixture，让 collect_events 跑一遍
import tempfile
tmp = tempfile.mkdtemp(prefix="phase4c_")
sess_dir = os.path.join(tmp, "agents", "main", "sessions")
os.makedirs(sess_dir)
fixture = os.path.join(sess_dir, "test.jsonl")

# 60 条真 user + 3 条伪 user（type=prompt.submitted / role=user 落盘）
recs = []
for i in range(60):
    t = (base + dt.timedelta(minutes=i)).isoformat()
    if i < 11:
        # 唯一文本避免跨适配器 dedup 把同文本消息合并
        txt = "我已经说过多少次了 第%d遍" % i
    elif i < 16:
        txt = "进度怎么样到底好了没 %d" % i
    else:
        txt = "正常指令 %d" % i
    recs.append({"type": "message", "timestamp": t,
                 "message": {"role": "user", "content": [{"type": "text", "text": txt}]}})
    recs.append({"type": "message", "timestamp": t,
                 "message": {"role": "assistant", "content": [{"type": "text", "text": "好的"}]}})

# 3 条伪 user（NAS 报告里的幻影源）
for i, ph in enumerate([
    "A background task completed. run-xxx",
    "A background task failed. run-yyy",
    "A background task completed. run-zzz",
]):
    t = (base + dt.timedelta(minutes=100 + i)).isoformat()
    recs.append({"type": "prompt.submitted", "timestamp": t,
                 "message": {"role": "user",
                             "content": [{"type": "text", "text": ph}]}})

with open(fixture, "w", encoding="utf-8") as fh:
    for r in recs:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")

# 直接调适配器验证
from adapters.discover import collect as adapter_collect
recs_out = adapter_collect({"openclaw"}, tmp, "main")
user_texts = [r.text for r in recs_out if r.role == "user"]
ok("适配器读出 user 消息数 = 60（3 条伪 user 被过滤）",
   len(user_texts) == 60, str(len(user_texts)))
ok("伪 user 消息 'A background task' 不在 user 集合",
   not any("background task" in t.lower() for t in user_texts))


# ---------------------------------------------------------------- 收尾
print("\n========================================")
print("PASS: %d / FAIL: %d" % (PASS, FAIL))
if FAILURES:
    print("\n失败明细：")
    for name, info in FAILURES:
        print("  - %s :: %s" % (name, info))
sys.exit(0 if FAIL == 0 else 1)
