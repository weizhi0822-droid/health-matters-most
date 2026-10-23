# 阶段 2b 闭环证据 —— 事件键作用域化 + 轨迹稳定身份 + 默认脱敏

日期：2026-10-22 · 执行模型 devin/swe-2 · 修改前备份在 `.audit-backups/phase2b-20261022/`
（含 `adapters/*.py`、`health_matters.py`、`report.py`、`redact.py`、旧 `tests/`、
阶段2a 失败证据脚本 `_prefix_check.py`）

## 0. 阶段2a 终审未通过项（修复目标）

1. **event_key 全局合并**：`_dedup` 用裸 `event_key` 当 dict 键，不同
   agent/session/source 的同键同文记录被压成 1 条（缺作用域）。
2. **trajectory 身份用 ordinal**：`source_id = traj:<runId>:<type>:<n>`
   是行号。插入/重排事件后同一事件换号，被识别为新事件——重放下误增；
   也不存在「不同事件被错误合并」的反向保护契约。
3. **health_matters dedup 块未脱敏**：`payload["dedup"]["conflicts"]`
   直接透传 `event_key`/`source_id`，可能含路径片段/open_id/token/手机号。
4. **冲突元数据缺审计字段**：`scope` 只给 `same_source`，没有 backend/
   agent/session；HTML 还把 `event_key=`/`source_id=` 裸 key 打在可见文本。
5. **阶段2a 测试只测内部函数**：未实际走 trajectory adapter / collect /
   report HTML / health_matters JSON 出口。

## 1. 修复前失败实测（真实命令与输出）

```
PS> python .audit-backups\phase2b-20261022\_prefix_check.py
== case1: same event_key+text, different session ->
dedup -> 1 expected 2          ← bug1：跨 session 同 event_key+text 被误合并

== case2: trajectory ordinal instability ==
first  ids: [('user', 'r1:prompt.submitted:0'), ('assistant', 'r1:model.completed:0')]
second ids: [('user', 'r1:prompt.submitted:0', 'INJECTED'),
             ('user', 'r1:prompt.submitted:1', 'AAA'),      ← bug2：同一 'AAA' 事件
             ('assistant', 'r1:model.completed:0', 'ans1')]    ordinal 0→1 被当成新事件

== case3: health_matters dedup conflicts leaks raw event_key/source_id ==
（payload["dedup"]["conflicts"] 元素直挂 c["event_key"]/c["source_id"]，未走 mask）
```

## 2. 修改点

### 2.1 `adapters/discover.py` —— `_dedup` 事件键作用域化

- `seen_events[event_key]` 改为 `[(scope_tuple, text_hash, source)]` 列表；
  `scope_tuple = (platform, agent_id, session_id)`（不含 source，因为双后端
  合并恰恰要跨 source）。
- 新增 `_scope_tuple(r)` / `_scopes_compatible(a,b)`：
  * `platform` 不等 → 不兼容；
  * `agent_id`/`session_id` 双方都给出且不等 → 不兼容；
  * 一方 None 视为「未声明」，不阻止合并（适配器没拿到字段不能反而当不同）。
- 同 `event_key` 但所有已知 scope 都不兼容 → **不合并** + 记
  `event_key_scope_mismatch`；scope 兼容但正文不同 → 记 `event_key_mismatch`。
- `seen_ids[(id_scope, sid)]` 也升级为 `(text_hash, source)`，让
  `source_id_mismatch` 冲突能写出真正的「双方是否同一来源」。
- `conflict` 元素结构扩展：
  `{reason, platform, agent_id, session_id, event_key, source_id,
    scope:{platform, same_source, backend}, kept}`。`scope` 不含真实路径；
  `backend` 从 source 扩展名推断（sqlite/jsonl/file/unknown）。
- `same_source` 改为「冲突双方是否同一存储源」语义（原来只是「本方有
  source」），修复了对 `same_source` 的误用。

### 2.2 `adapters/openclaw.py::_iter_trajectory` —— 去 ordinal

- 新增 `_TRAJ_ID_KEYS` 与 `_traj_stable_id`：优先使用事件自带 id
  （`eventId`/`event_id`/`id`/`messageId`/`message_id`/`requestId`/
  `promptId`/`completionId`/`uuid`，含 `data.*` 嵌套）；无 id 时用
  `sha1(规范化正文 + '|' + ts)` 前 16 位当身份。
- `source_id = traj:<runId>:<type>:<id-or-h<sha1>>`；
  `event_key = openclaw-traj:<agent>:<session>:<stable_id>`。
- **契约**：
  * 原生 id → 同事件重读/重放同键，顺序变化不影响；
  * 无 id → 同事件正文+ts 一致即同键；重排、插入、跨文件 replay 都不会
    把不同事件错并；同一事件被 trajectory 重写一遍仍合并；
  * 跨文件 replay（同正文+ts 写进另一 session 的 trajectory）：source_id
    相同，但 session_id 不同 → `_dedup` 作用域不兼容 → 保留两条 + 记
    `event_key_scope_mismatch`（**不同事件不会被错误合并**，也不声称
    跨 session 必然稳定）。

### 2.3 `report.py::_conflicts_safe` —— 扩展脱敏字段

- 新增 `raw_flag` 参数；`agent_id`/`session_id`/`event_key`/`source_id`
  统一走 `_mask()`（`raw=True` 透传）。
- `scope` 增加 `backend`，保持 `platform`/`same_source`。
- `analyze()` 把 `analyze._raw` 传给 `_conflicts_safe`：`--raw` 才透传。

### 2.4 `report.py::_render_dedup` —— 可见文本全中文

- 新增 `_REASON_CN`/`_BACKEND_CN` 映射：
  `event_key_mismatch`→同键异文，`event_key_scope_mismatch`→同键跨域，
  `source_id_mismatch`→同源同号异文，`adapter_error`→适配器读取失败；
  `sqlite`→数据库、`jsonl`/`file`→文件、`unknown`→未标明。
- 列表 `<li>` 的可见文本只用中文 + 已脱敏的 agent/session 摘要；
  `reason`/`backend`/`event_key`/`source_id` 原值仅出现在 `title=` tooltip。

### 2.5 `health_matters.py` —— dedup 块复用 `report._conflicts_safe`

- 不再自写 `_confs`；改为 `from report import _conflicts_safe, _collect_errors`；
  `conflicts` 全部走同一套脱敏管线。
- 新加 `--raw` 显式开关（默认关），stderr 提示脱敏关闭；
  `report` 不可导入时退化为只输出 errors，**绝不**退到直出未脱敏字段。

## 3. 修复后断言（全部真实执行适配器或 CLI 子进程）

`python tests/run_phase2b.py` → **PASS 20 / FAIL 0（exit=0）**，关键断言：

| 用例 | 契约 | 结果 |
|---|---|---|
| 同 event_key+同文 跨 session | 保留 2 + `event_key_scope_mismatch` | PASS |
| 同 event_key+同文 跨 agent | 保留 2 + `event_key_scope_mismatch` | PASS |
| 同 scope 同 event_key+同文 | 合并 1 | PASS |
| 真实 sqlite+jsonl 同 sid+mid | 合并 2→1 | PASS |
| 真实 sqlite+jsonl 异 sid 同 mid | 保留 2 + `event_key_scope_mismatch` | PASS |
| traj 带 `eventId` | `source_id=traj:r1:<type>:<id>` | PASS |
| traj 无 id 重读 | `source_id` 稳定（`traj:r1:<type>:h<sha>`） | PASS |
| traj 前插入一条 | `AAA` 的 `source_id` 不变（`h...`） | PASS |
| traj 重排 | `AAA` 的 `source_id` 不变 | PASS |
| 跨文件 replay（同 AAA 写进 session A+B 两份 traj） | 保留 2（session 不同 scope 不兼容） | PASS |
| hm --json dedup.conflicts 默认 | 无 `ou_`/`SecNameX`/手机号/路径 | PASS |
| hm --json --raw | `source_id` 透出原值 `m-A` | PASS |
| conflict scope 元数据 | `backend=jsonl`，`same_source=False`，`agent_id/session_id` 都在 | PASS |
| conflict dict 不含路径 | `a.sqlite`/`s1.jsonl`/`/live`/`C:\sq` 不出现 | PASS |
| report HTML dedup 区 | 可见文本无 `event_key=`/`source_id=`/`*_mismatch` 裸 token，含「同键」「冲突」中文 | PASS |
| report --json dedup | 默认无 secret 泄漏 | PASS |

## 4. 全量命令真实结果

```
python tests/run_regressions.py   → exit=0  PASS 44 / FAIL 0
python tests/run_phase1c.py       → exit=0  PASS 46 / FAIL 0  (旧45+1新增反例)
python tests/run_phase2a.py       → exit=0  PASS 14 / FAIL 0
python tests/run_phase2b.py       → exit=0  PASS 20 / FAIL 0
python -m compileall -q .         → rc=0（全树无语法错误）
python -m pip install --dry-run . → rc=0   Would install health-matters-most-2.1.1
```

`git diff` 摘要：
- `adapters/discover.py`：`_dedup` 事件键作用域化 + conflict 元数据扩展
- `adapters/openclaw.py`：`_iter_trajectory` 去 ordinal，改用事件 id 或
  正文+ts hash
- `report.py`：`_conflicts_safe` 加 `agent/session/backend` 字段 + `--raw`
  穿透；`_render_dedup` 中文可见文本
- `health_matters.py`：dedup 块改走 `_conflicts_safe`；新增 `--raw` 开关
- `tests/run_phase1c.py`：双后端用同 session_id（真实情形）+ 新增跨
  session 反例
- `tests/run_phase2a.py`：跨平台 event_key 用例更新为新契约（generic
  平台不同不合并）
- `tests/run_phase2b.py`：新增（20 断言）

未触碰 `AUDIT-*`；未实现 canonical registry / 新平台适配器。
diff 中无真实路径/凭据/用户名泄漏（仅 `--raw` 提示文案中的字面量）。

## 5. 事件键新契约（阶段2b 定稿）

- `event_key` 仅在 `(platform, agent_id, session_id)` **兼容**的作用域内合并；
- 跨 scope 同 `event_key`+同文 → **保留两条** + `event_key_scope_mismatch`；
- `platform` 必须相等才能合并（generic 拿到 `openclaw:...` 键也不合并）；
- `agent_id`/`session_id` 一方未声明不阻止合并，双方都给出且不等才阻止；
- 跨后端同 message_id（sqlite+jsonl 同 OpenClaw 会话）：生产环境下两者
  `session_id` 一致 → 兼容 → 合并；fixture 用不同 session_id 时**正确**
  判定为不同事件 → 保留 + 冲突。

## 6. Trajectory 无稳定 ID 的行为契约

- 有原生 id（`eventId`/`id`/`messageId`/`requestId`/...）→ `source_id`
  用 `<runId>:<type>:<id>`，跨重放/插入/重排稳定；
- 无 id → `source_id = <runId>:<type>:h<sha1(规范化正文|ts)[:16]>`：
  * 同一文件反复读 → 同键；
  * 插入/重排/重复 run 同 type → 正文+ts 一致即同键，否则各留各的；
  * 跨文件 replay（另一 session 的 trajectory 也包含同一事件）→ source_id
    相同但 session_id 不同 → 去重层判 scope 不兼容 → **保留两条 + 冲突**；
    不声称跨文件必然稳定，只保证不同事件不被错误合并。

## 7. 五个出口验证

| 出口 | 验证 |
|---|---|
| `adapters._dedup` | 跨 scope 同 event_key 保留 + scope 冲突；同 scope 同键同文合并 |
| `adapters.openclaw._iter_trajectory` | 原生 id 优先；无 id 时 (runId,type,body,ts) hash；跨文件 replay 不误合并 |
| `collect` | `collect.conflicts` 含 `agent_id/session_id/backend/same_source`；`collect.errors` 仍然可读 |
| `report --json / --raw / HTML` | 默认 `event_key`/`source_id`/`agent_id`/`session_id` 走 mask；HTML dedup 区可见文本全中文，技术原值仅 title= |
| `health_matters --json / --raw` | `dedup.conflicts` 复用 `_conflicts_safe`；`--raw` 才透传 |

## 8. 剩余问题（如实记录）

- `session_id` 在 sqlite 后端取自 `session_transcript_fts.session_id`，在
  jsonl 后端是文件名去扩展名——生产环境两者一致。fixture 中双后端被
  构造为不同 session_id 时不再合并（这是契约的正确边界，不是缺陷）。
- `event_key` 没有进入 canonical registry 之前，**跨平台**（如 `generic`
  拿到 `openclaw:...` 键）永不合并；该边界保守。
- `conflict` 元素的 `agent_id`/`session_id`/`event_key`/`source_id` 经
  `redact.mask` 处理，但 mask 是启发式（URL/路径/open_id/手机号/token）；
  极端自定义字段可能漏——`--raw` 显式开关下用户自负。
- 冲突对 `same_source` 的判定基于「当前记录 vs 前一同 event_key 记录」；
  同一事件被 >2 个源写入时 `same_source` 反映的是当前对比的那一对，
  不会聚合整个 cluster。
