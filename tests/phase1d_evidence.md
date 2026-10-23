# 阶段 1d 闭环证据 —— 去重契约修正

日期：2026-10-22 · 执行模型 devin/swe-2 · 修改前备份在 `.audit-backups/phase1d-20261022/`
（含修改前 `adapters/discover.py` HEAD 基线 `discover.py.orig`、1d 中途版
`discover.py.pre1d-new`、旧 `run_phase1c.py` / `run_regressions.py` / `phase1c_evidence.md`）

## 0. 上一轮误契约为何被撤销

阶段 1c 定稿的去重契约有两条规则在终审中被判定会**误删合法数据**：

1. **「跨适配器同事件按规范化正文 hash 合并」**——两个不同来源、不同
   session、不同 agent 的消息只要正文相同就会被压成 1 条。真实数据里
   「收到」「好的」「多久能好」这类短句跨会话重复出现是常态，全局正文
   hash 会把它们误删。
2. **「无 source_id 时只认完整规范化内容 hash」**——同上，是无作用域的
   全局正文去重；且把 ts 排除在身份外的副作用是「同一正文隔两小时再发
   一遍」被当成同一事件，催促/重复追问信号被抹掉。

撤销方式：不是打补丁，而是重写 `_dedup` 身份契约（见下），并同步重写
`run_phase1c.py` 的去重测试段——旧断言「无 id 同全文不同 ts → 1 条」
「跨适配器同文 → 1 条」已从通过条件中移除。

## 1. 修复前失败实测（旧契约下的真实反例）

在旧代码（phase1c 版 `_dedup`）上直接执行，以下全部返回 **1**（误删）：

```
# 不同 session、不同 source、正文相同的两条 → 旧契约返回 1（应为 2）
a=Rec(t,'user','same text','openclaw',source='/f1')
b=Rec(t,'user','same text','openclaw',source='/f2')
len(_dedup([a,b]))            → 1   ✗

# 跨适配器、不同 source_id、正文相同 → 旧契约返回 1（应为 2）
a=Rec(t,'user','same event','openclaw',source_id='m-1',source='/db1')
b=Rec(t,'user','same event','generic', source_id='m-9',source='/f2')
len(_dedup([a,b]))            → 1   ✗

# 无 id、无任何来源信息、正文相同、相隔两小时 → 旧契约返回 1（应为 2）
a=Rec(10:00,'user','same text','g'); b=Rec(12:00,'user','same text','g')
len(_dedup([a,b]))            → 1   ✗
```

修复后同三条输入在新实现上返回 **2 / 2 / 2**（见 §3 测试断言）。

## 2. 修改点

### 2.1 `adapters/base.py` —— Rec 增加三个字段

- `agent_id`：记录所属 agent（适配器填入）；
- `session_id`：记录所属会话（openclaw 文件后端=会话文件名去扩展名；
  sqlite 后端=`session_id` 列；generic=文件名去扩展名）；
- `event_key`：**显式 canonical 事件键**。只有适配器能证明「这是同一事件
  的另一种存储」（openclaw 的 sqlite 与 jsonl 共享同一 `message_id`
  命名空间）才填 `openclaw:<agent>:<message_id>`；填了它才允许跨作用域
  合并，不填绝不靠正文相同跨会话合并。

### 2.2 `adapters/discover.py::_dedup` —— 三段身份，优先级递减

1. **有 `source_id`**：去重键 `(platform, realpath(source), source_id)`；
   同键同文 → 去重；同键不同文 → **两条都保留** + `_dedup.conflicts`。
   若同时带 `event_key`，先查事件键表，跨作用域同键同文也合并（
   跨后端同一事件只计一次）；同键不同文同样保留 + conflict。
2. **无 `source_id` 有 `event_key`**：同键同文合并，不同文保留+conflict。
3. **无 `source_id` 无 `event_key`**：只在 `(platform, agent_id,
   session_id, realpath(source))` 窄作用域内按完整规范化正文 sha1 去重；
   且 **source 与 session_id 全缺时不做任何内容去重**（无法判定同源，
   宁多留不误删）。`text[:64]` 截断依旧禁止。

另修复一个伴随 bug：`source=None` 时 `os.path.realpath("")` 会落到 cwd，
造成假同源——现在空 source 直接归一成 `""`，不参与作用域命中。

### 2.3 适配器填值

- `openclaw.py`：live/zst 记录带 `agent_id`、`session_id`(文件名)、
  `event_key="openclaw:<agent>:<message_id>"`（有 id 时）；trajectory
  记录带 `agent_id`/`session_id`/`source` 但无 id（不参与跨源合并）。
- `openclaw_sqlite.py`：`event_key` 同规则 + `session_id`=session_id 列。
- `generic_jsonl.py`：`session_id`=文件名去扩展名；无 `event_key`
  （generic 无法证明与别家共享 id 命名空间）。

## 3. 修复后断言（全部真实执行 `adapters.discover._dedup` 或真实 fixture 子进程）

`python tests/run_phase1c.py` → **PASS 45 / FAIL 0（exit=0）**，其中去重段：

| 用例 | 契约 | 结果 |
|---|---|---|
| 前64相同全文不同 | 必须保留 2 条 | PASS |
| 同作用域同 id 同文 | 去重 → 1 | PASS |
| 同作用域同 id 不同文 | 保留 2 + conflicts=1 | PASS |
| 不同作用域同 id 不同文 | 保留 2 | PASS |
| 跨后端同 event_key 同文 | 去重 → 1 | PASS |
| 同 event_key 不同文 | 保留 2 + conflict | PASS |
| 跨适配器同文无 event_key | **保留 2**（新契约） | PASS |
| 无 id 无 scope 同文不同 ts | **保留 2**（撤销旧契约） | PASS |
| 无 id 同 session/source 规范化相同 | 去重 → 1 | PASS |
| 无 id 不同 session 同文 | 保留 2 | PASS |
| 无 id 不同 agent 同文 | 保留 2 | PASS |
| sqlite+jsonl 同一 message_id（真实双后端 fixture） | 事件键合并 2→1 | PASS |

`python tests/run_regressions.py` → **PASS 44 / FAIL 0（exit=0）**；原
「same event different adapters dedup」用例已改为「同 event_key 合并 +
无链接保留」反例对。

## 4. 全量命令真实结果

```
python tests/run_phase1c.py      → exit=0  PASS 45 / FAIL 0
python tests/run_regressions.py  → exit=0  PASS 44 / FAIL 0
python -m compileall -q .        → rc=0（全树无语法错误）
python -m pip install --dry-run . → rc=0   Would install health-matters-most-2.1.1
```

`git diff` 范围：`adapters/base.py`（Rec 三字段）、`adapters/discover.py`
（_dedup/_content_scope/_id_scope 修正）、`adapters/openclaw.py`、
`adapters/openclaw_sqlite.py`、`adapters/generic_jsonl.py`（填新字段）、
`tests/run_phase1c.py`、`tests/run_regressions.py`（契约重写）。
未触碰 AUDIT-REPORT / AUDIT-BRIEF / AUDIT-EVIDENCE-*；未实现阶段2
canonical model/registry。

## 5. 剩余问题（如实记录）

- trajectory 后端记录无 message_id，同一事件若 live 与 trajectory 同时
  被读（正常不会：同 sid 只取一个源）只能靠窄作用域正文去重兜底。
- `_dedup.conflicts` 仍只记录未上报（留待阶段 2 通道）。
- generic 与其他平台正文相同的记录一律保留——跨平台同一事件在没有
  canonical registry 前无法安全合并，这是契约的保守边界而非缺陷。
