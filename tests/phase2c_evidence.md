# 阶段 2c 闭环证据 —— trajectory 无原生 ID 保守身份契约

日期：2026-10-22 · 执行模型 devin/swe-2 · 修改前备份在 `.audit-backups/phase2c-20261022/`
（含 `adapters/{openclaw,base,discover}.py`、`tests/run_phase2b.py`、
`tests/CHECKOUT-IDENTITY.md`、`tests/phase2b_evidence.md`）

## 0. 修复目标（阶段2b 遗留 P1）

Astra 在正确工作树实测发现：同一 trajectory 文件中两条**不同的**
`prompt.submitted` 事件，在无原生 id 且 `runId`/`type`/`data.prompt`/`ts`
全相同的情况下，`_iter_trajectory` 生成相同 `source_id`（`traj:r1:prompt.submitted:h<sha>`），
`collect`/`_dedup` 错并成 1 条且**无 conflict**——属于「不同事件被错误合并」，
计数漏一、且无任何痕迹。

根因：阶段2b 把「规范化正文 + ts」当成事件唯一身份。该指纹只能区分「正文
或时间不同的两条记录」，不能区分「正文和时间都相同的两条不同记录」。

## 1. 修复前真实失败实测（mini-work checkout，Python 实跑）

```
PS> python -c "... 构造 aa.trajectory.jsonl 内含两行
                runId=r1,type=prompt.submitted,data.prompt=AAA,
                ts=2026-10-20T10:00:00+08:00 全无 id ..."
iter_records count: 2
  user 'AAA' sid= traj:r1:prompt.submitted:h2530ea7840610f19
                 ek= openclaw-traj:main:aa:traj:r1:prompt.submitted:h2530ea7840610f19
  user 'AAA' sid= traj:r1:prompt.submitted:h2530ea7840610f19
                 ek= openclaw-traj:main:aa:traj:r1:prompt.submitted:h2530ea7840610f19
dedup count: 1        ← 两条不同事件被错并成 1
conflicts: 0          ← 且无冲突记录，静默丢失
```

## 2. 新契约（阶段2c 定稿）

> **无原生 ID 的 trajectory 事件，正文+timestamp 不得作为唯一身份。**
> 若源内没有稳定序号/事件偏移/记录位置等可区分字段，每条记录必须获得
> **不相同的保守身份**，或显式标记 `identity_uncertain` 并禁止自动去重；
> 不得声称跨重放可稳定合并。

实现选型：用**同一源文件内的行号**作为鉴别器——满足「源内可区分字段」
条件，且在同一文件反复读取时稳定。明确告知：跨文件 replay 不合并；
插入/重排会让行号变，宁多留不误删。

## 3. 修改点

### 3.1 `adapters/base.py::Rec`
- 新增字段 `identity_uncertain: bool = False`：供适配器标记「该身份仅
  同一源文件重读稳定，跨文件 replay 不许自动合并」。`_dedup` 当前仅靠
  `source_id` 已能保证此类记录互不合并（行号各不同），但标志位供上层
  审计与未来的 canonical registry 区分「原生可回放身份」与「仅源内
  稳定身份」。

### 3.2 `adapters/openclaw.py::_traj_stable_id` —— 返回 `(id, uncertain)` 元组
- 原生 id 命中 `_TRAJ_ID_KEYS` → `traj:<runId>:<type>:<id>`，`uncertain=False`。
- 无 id → `traj:<runId>:<type>:<line_no>#h<sha1(正文|ts)[:12]>`，
  `uncertain=True`。其中 `line_no` 是该 JSONL 行在**当前源文件**里的
  0-based 行号（`enumerate(read_lines(path))`），`h<sha>` 保留正文指纹
  便于人工核对，但**不参与唯一性**。

### 3.3 `adapters/openclaw.py::_iter_trajectory`
- 改为 `for line_no, ln in enumerate(read_lines(path))`，把 `line_no`
  传给 `_traj_stable_id`，并把返回的 `uncertain` 透传 `Rec.identity_uncertain`。
- docstring 更新为阶段2c 契约说明。

### 3.4 `tests/run_phase2b.py` —— 两条旧断言按新契约改写
- `insert before keeps AAA source_id stable` → `insert before: AAA source_id
  carries line_no (conservative)`：插入后 AAA 行号 1→2，新 `source_id`
  形如 `traj:r1:prompt.submitted:2#h...`，旧断言 `traj:...:h...` 不再成立。
- `reorder keeps AAA source_id stable` → `reorder keeps AAA source_id
  structured (line#h...)`：重排后行号变，断言改为「新格式且非空」而非
  「与旧值相同」。

### 3.5 `tests/run_phase2c.py`（新增，11 断言，全走真实 adapter→collect→_dedup）

| 用例 | 契约 | 结果 |
|---|---|---|
| P1：同 runId/type/正文/ts 两条无 id prompt.submitted | iter→2, dedup→2, conflicts→0；均 `identity_uncertain=True` | PASS |
| P1 同上走 `collect()` 入口 | len(collect)=2, errors=0, conflicts=0 | PASS |
| 原生 `eventId` 重放合并 | 同 eventId 同正文 → 合并 1；不标 uncertain | PASS |
| 跨文件 replay（同事件写进 sess-a / sess-b） | iter→2, dedup→2（session 不同 event_key 不同，无合并） | PASS |
| 同 eventId 不同正文 | dedup→2 + conflict `event_key_mismatch` | PASS |
| 同文件重读无 id | `source_id` 稳定（行号决定） | PASS |
| 文件前插入一条 | AAA 行号移位 → 新 source_id（保守多保留） | PASS |
| live jsonl message_id 路径 | 同 id 同文 → 合并 1；不标 uncertain | PASS |

## 4. 旧 fallback 撤销说明

阶段2b 的「`sha1(规范化正文|ts)` 当 source_id」**已撤销**：该指纹在新
契约里仅作为 `#h<sha>` 后缀保留用于人工核对，不再单独决定身份。决定
唯一性的是 `<line_no>`；原始 `sha1(...)` 仍出现在字符串中仅为可读性。

## 5. 全量命令真实结果（阶段2c 后，mini-work checkout）

```
python tests/run_regressions.py   → exit=0   PASS 44 / FAIL 0
python tests/run_phase1c.py       → exit=0   PASS 46 / FAIL 0
python tests/run_phase2a.py       → exit=0   PASS 14 / FAIL 0
python tests/run_phase2b.py       → exit=0   PASS 20 / FAIL 0（两条断言按新契约改写）
python tests/run_phase2c.py       → exit=0   PASS 11 / FAIL 0（新增）
python -m compileall -q .         → exit=0
python -m pip install --dry-run . → exit=0   Would install health-matters-most-2.1.1
```

`git diff` 摘要：
- `adapters/base.py`：`Rec` 增 `identity_uncertain` 字段
- `adapters/openclaw.py`：`_traj_stable_id` 返回 `(id, uncertain)`，无 id
  身份改为 `<line>#h<sha>`；`_iter_trajectory` 枚举行号
- `tests/run_phase2b.py`：两条 trajectory 断言按新契约改写
- `tests/run_phase2c.py`：新增（11 断言）

未触碰 `AUDIT-*`；未实现 canonical registry / 新平台适配器。
diff 中无真实路径/凭据/用户名泄漏。

## 6. 剩余 P0/P1/P2

- **P0**：无新增。既有 P0（双后端同 message_id 合并、机器触发剔除等）
  由阶段1c/1d/2a/2b 已闭合，2c 不回归。
- **P1**：**已闭合**——同文同 ts 的两个不同 trajectory 事件不再被错并。
- **P2 / 边界**（如实记录）：
  * 行号鉴别器的边界：同一份 trajectory 文件被「重写」（如清空后重放）
    会让同一事件换行号 → 被当成新事件 → **多保留**。这是契约允许的
    保守方向，但下游若需要「跨文件版本去重」需另行提供事件原生 id
    或 canonical registry。
  * `identity_uncertain` 目前只是数据标记，`_dedup` 未额外消费它——
    因为带此标记的记录已经靠 `<line_no>` 天然互不合并；如果未来有适配器
    给无 id 事件填**不带位置**的 source_id，需要 _dedup 检查该标志并
    拒绝按正文合并（已写入契约注释，未实现额外路径）。
  * `model.completed` 同 runId 同 `assistantTexts` 同 ts 的两条记录
    也适用本契约（行号区分）——phase2c 用例主要测 `prompt.submitted`，
    但代码路径两者一致。
