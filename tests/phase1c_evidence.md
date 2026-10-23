# 阶段 1c 闭环证据

日期：2026-10-22 · 执行模型 devin/swe-2 · 修改前备份在 `.audit-backups/phase1c-20261022/`

## 1. 脱敏假通过 → 真断言

**上一轮问题**：脱敏用例里 `api_key=***` 的输入根本不包含真实密钥值，属于假通过；
`%TEMP%`、`C:\Temp`（无用户名段）、`/var/tmp` 未覆盖。

**修复前实测**（`redact.mask` 直跑）：
- `env %TEMP%\sub\f.txt` → 原样返回（泄漏）
- `C:\Temp\foo.txt` → 原样返回（泄漏）
- `/var/tmp/x.txt` → 原样返回（泄漏）

**修改点**：`redact.py` 新增 `_RE_WIN_ENV_TMP`（%TEMP%/%TMP%/%LOCALAPPDATA%）、
`_RE_WIN_TMP`（`[a-z]:\(windows\)?temp\...`，无用户名也掩）、`_RE_POSIX_TMP` 扩展为
`/(tmp|var/tmp)/`。

**修复后证据**：
```
python tests/run_phase1c.py   → PASS 40 / FAIL 0（exit=0）
```
其中 17 条直接 mask 断言，输入为合成敏感值（sk-live-*、api_key=ABC...24位、
Bearer、32+ 位 hex、ou_ id、7/8/20 位数字、URL query、%TEMP%、C:\Temp、
AppData\Local\Temp、/tmp、/var/tmp、UNC、/home）——每条断言敏感值不出现在输出。

**五出口**：构造 fixture（含全部敏感值的合成 user 消息，正文含"还要多久"保证进
典型原声），跑真实命令 `report.py --home <fixture> --date 2026-10-20 --json-out <f> --out <f>`：
- 出口1 stdout：PASS（无泄漏）
- 出口2 stderr：PASS
- 出口3 写出 JSON 文件全文扫描：PASS
- 出口4 写出 HTML 文件全文扫描：PASS
- 出口5 `report.py --json` stdout：PASS
- `health_matters.py --json --no-image` stdout：PASS

## 2. 去重契约定稿 + 反例

**上一轮问题**：裸 `source_id` 作全局键——不同源撞同 id 值会误删不相关消息；
hash 混入 (role, ts)，同正文不同时间戳会被当两条重复计数；
同 id 不同正文是否丢失没有契约与测试。

**修改点**：`adapters/discover.py::_dedup` 重写：
- id 键 = `(platform, realpath(source), source_id)`，作用域化
- 同作用域同 id 但正文不同 → **两条都保留**，记入 `_dedup.conflicts`
- hash 只认完整规范化正文（sha1，压缩全部空白），**不含 role/ts**

**修复后断言**（均真实执行 `adapters.discover._dedup`，非字符串比对）：

| 用例 | 期望 | 结果 |
|---|---|---|
| 前64相同全文不同 | 2 条保留 | PASS |
| 同作用域同id同文 | 1 | PASS |
| 同作用域同id不同文 | 2 条保留 + conflicts=1 | PASS |
| 跨适配器同事件 | 1 | PASS |
| 不同作用域同id不同文 | 2 | PASS |
| 无id同全文不同ts | 1（契约：ts 不是身份） | PASS |
| 无id规范化相同（多空格/换行） | 1 | PASS |

## 3. 四入口真实一致性

**构造**：`main` agent → `agents/main/agent/openclaw-agent.sqlite`（session_transcript_fts，
2 行：1 user + 1 assistant）；`work` agent → `.openclaw/agents/work/sessions/*.jsonl`
（2 行）。两 agent 不同布局、不同后端。

**真实命令证据**：
```
probe.py --home <fx> --json        → agents={main,work}, kinds={sqlite,jsonl}, rows=4
adapters.collect({'openclaw'},*)  → len(recs)=4
report.py --home <fx> --agent * --json   → user.count=2
health_matters.py --home <fx> --agent * --no-image --json → human.count=2
report.py --agent work → user.count=1（agent 过滤生效）
```
来源集合 / agent 集合 / 记录数 / 最终统计四入口一致。

**--path 隔离**：`HEALTH_CHAT_PATHS=<fixture-home>` + cwd 默认 home 污染下
`report.py --path <generic-dir> --json` → count=1（只统计 generic 的 1 条 user），
不混入 home。

## 4. 全量回归 + 打包

```
python tests/run_regressions.py  → PASS 44 / FAIL 0（exit=0）
python tests/run_phase1c.py      → PASS 40 / FAIL 0（exit=0）
python -m compileall（全源码）    → RC=0
python -m pip install --dry-run . → Would install health-matters-most-2.1.1, RC=0
```

## 5. 边界

- 未修改 AUDIT-REPORT / AUDIT-BRIEF / AUDIT-EVIDENCE-*
- 未实现阶段 2 canonical model / registry
- 无真实用户数据：fixture 全部合成
- 只读/不上传边界保持：改动仅在 `redact.py`（脱敏规则）与
  `adapters/discover.py`（去重），均不引入写/网行为
- `collect.errors` 之外新增 `_dedup.conflicts` 仅记录、未接入 stderr 输出
  （供阶段 2 上报通道使用，当前无静默丢数据）
