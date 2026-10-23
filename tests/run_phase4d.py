# -*- coding: utf-8 -*-
"""阶段 4d：NAS 复测发现的 1 个新回归 + 1 个遗留宽词 的回归测试。

  回归-1 短消息保护误杀真实催促：「还没好呢」(4字) 被 4c 引入的
        「2 字词要求消息本体≈关键词±1」规则漏判。
        → 阶段4d 把短消息保护收紧为只对单字词生效：
          `if is_short and len(w) < 2: continue`
  遗留-2 PROCESS_RULES["问题先登记"] 仍有「榜单/登记/看板」三个宽词。
        → 全部换成组合词。

跑法：python tests/run_phase4d.py
"""
import os
import sys
import datetime as dt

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


import report as rep
import health_matters as hm

URGE_WORDS = rep.SIGNALS["催促"]["words"]
REG_WORDS = rep.PROCESS_RULES["问题先登记"]

# ---------------------------------------------------------------- 回归-1
sec("回归-1 短消息保护只挡单字词，真实催促不误杀")

# 必须命中催促信号的 fixture（NAS 验收清单）
urge_hit = [
    "还没好",        # 3字，词本体
    "还没好呢",      # 4字 —— 4c 规则的误杀案例
    "还没好啊",      # 4字
    "还没好呢？",    # 5字含标点
    "还没弄好",      # 4字含「还没」+「好」
    "怎么还没好",    # 5字含「怎么还没」
]
for text in urge_hit:
    ok("催促命中 %r" % text, rep._hit(text, URGE_WORDS))

# 不该命中的短消息（闲聊 / 单字应答）
urge_miss = [
    "嗯",
    "算了",
    "是吧",
    "好的",
    "行",
]
for text in urge_miss:
    ok("催促不命中 %r" % text, not rep._hit(text, URGE_WORDS))

# 单字词保护仍在：短消息里「错」「了」类单字词不撞幻影
ok("短消息 '算了' 不被单字词命中", not rep._hit("算了", ["了", "错"]))
ok("短消息 '是吧' 不被单字词命中", not rep._hit("是吧", ["是", "吧"]))
ok("非短消息单字词仍生效 ('这里弄错了' 命中 '错')",
   rep._hit("这个地方弄错了", ["错"]))

# 催促 lone 通道不受影响（整句等于 lone 表才命中）
ok("lone '？' 仍走 _is_lone", rep._is_lone("？"))
ok("lone '嗯？' 仍走 _is_lone", rep._is_lone("嗯？"))

# ---------------------------------------------------------------- 遗留-2
sec("遗留-2 「问题先登记」宽词清除")

# 宽词已不在词表（源码级防回归）
for w in ("榜单", "登记", "看板"):
    ok("词表不含宽词 %r" % w, w not in REG_WORDS)

# 不该命中的正常表述（4c 之前会误报/本周靠污染源消失才没炸）
reg_miss = [
    "这个看板不错",
    "榜单设计得挺好",
    "记得登记进度",
]
for text in reg_miss:
    ok("登记规则不命中 %r" % text,
       not rep._hit(text, REG_WORDS))

# 必须命中的真实流程指令
reg_hit = [
    "先登记到榜单",
    "记到看板里",
    "登记一下这个",
    "把这个问题登记到 html",
    "输出 html 榜单",
    "放到看板上",
    "记入榜单里",
    "先登记",
]
for text in reg_hit:
    ok("登记规则命中 %r" % text, rep._hit(text, REG_WORDS))

# ---------------------------------------------------------------- 集成
sec("集成：analyze 端到端——「还没好呢」计入催促")

base = dt.datetime(2026, 10, 23, 9, 0, tzinfo=hm.CN)
events = []
for i in range(30):
    t = base + dt.timedelta(minutes=i)
    if i == 0:
        text = "还没好呢"          # 4c 会漏判，4d 必须命中催促
    elif i == 1:
        text = "这个看板不错"       # 宽词清除后不命中任何问题先登记
    else:
        text = "正常消息 %d" % i
    events.append((t, "user", text))
    events.append((t + dt.timedelta(seconds=30), "assistant", "好的"))

ana = rep.analyze(events)
ok("analyze 返回非空", ana is not None)
ok("'还没好呢' 计入催促 (signals.催促.count ≥ 1)",
   ana["signals"]["催促"]["count"] >= 1,
   str(ana["signals"]["催促"]))
ok("'这个看板不错' 不产生流程指令命中",
   all("看板" not in h.get("text", "") for sig in ana["signals"].values()
       for h in sig.get("hits", [])),
   "hits=%r" % ana["signals"])

# ---------------------------------------------------------------- 收尾
print("\n========================================")
print("PASS: %d / FAIL: %d" % (PASS, FAIL))
if FAILURES:
    print("\n失败明细：")
    for name, info in FAILURES:
        print("  - %s :: %s" % (name, info))
sys.exit(0 if FAIL == 0 else 1)
