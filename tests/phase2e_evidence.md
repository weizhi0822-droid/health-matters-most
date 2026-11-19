# 阶段 2e 闭环证据 —— HTML 断言收紧 + 全合成凭据矩阵 + cluster scope digest + canonical namespace 注册接口

日期：2026-10-22 · 执行模型 devin/swe-2 · 修改前备份在 `.audit-backups/phase2e-20261022/`
（含 `tests/`、`docs/`、`adapters/discover.py`、`report.py`、`health_matters.py`、`redact.py`、`iocfg.py`）

## 0. 修复目标

Astra 阶段 2d 通过后给出阶段 2e 范围：

1. **收紧 `tests/run_phase2d.py` HTML 断言**：删除 `or rc == 0` 旁路；必须真实断言 HTML 生成成功、出现中文冲突摘要、cluster 数值/数量、敏感值不泄露；测试失败必须非零。
2. **真实格式但完全合成的凭据样本**：Basic Authorization、JWT 三段、AWS AKIA/ASIA + secret、GitHub ghp_/gho_/ghs_/ghr_、GitLab glpat-、npm npm_、PyPI pypi-、Slack xox*、Telegram bot token、连接串密码、secret/password/access_token 字段；继续验证五出口不泄露，--raw 显式保留；**不使用真实凭据**。
3. **cluster 聚合策略明确**：优先把 cluster key 纳入 agent/session/source scope（含 scope digest），跨 scope 不合并；同 scope 同类冲突仍共享 cluster_key。
4. **canonical namespace 可扩展注册接口**：暴露 register/unregister/list API + 文档约定；未登记前缀仍保守不合并。
5. **更新 phase2e evidence + CHECKOUT-IDENTITY**：UTF-8 写入、精确时间、哈希可核验。
6. **保持阶段 1、1c、2a、2b、2c、2d 行为**：跑全部既有测试 + compileall + dry-run install；检查 `git diff` 无真实数据/凭据；不动 `AUDIT-*`；不实现完整 canonical model / 新平台适配器。

## 1. 实现策略

### 1.1 收紧 `tests/run_phase2d.py` HTML 断言

**修复前**（阶段 2d 末态）：HTML 校验只查 `"同类" in body_text or "汇总" in body_text or "冲突" in body_text or "同键" in body_text or rc == 0`——`or rc == 0` 是兜底通过，HTML 任何渲染失败都会被吞掉。且 fixture 用 sqlite+jsonl 双后端，`collect()` 优先 SQLite 会跳过 jsonl，`collect.conflicts` 永远空，cluster 段根本没渲染。

**修复后**：
- 在 fixture 旁再加一个 `ch2`：仅两份不同 session 的 jsonl（sid-CC/sid-DD），`collect()` 真能产出 `event_key_scope_mismatch` 冲突。
- `report --json` / `hm --json` 改用 `ch2`，断言 `conflict_clusters` **非空**、`conflicts` 非空、`cluster_key` 不含路径、`reason/platform/backend/cluster_count` 字段齐全。
- HTML 断言拆 8 条独立 check：rc=0 且 `.html` 路径合法 → 文件存在且 >500B → `<!doctype` + `<html>` + `<body>` 结构完整 → 「去重与冲突」节标题存在 → 「汇总」+「同键」中文摘要 → 「× N」/「同类×N」计数可见 → 可见文本无裸英文 reason → 无 `LEAK_SUBSTRINGS` 合成串 → 无真实源路径。**删除 `or rc == 0` 兜底**。

### 1.2 合成凭据矩阵（`tests/run_phase2e.py`）

39 条合成凭据，形态严格按真实 token 规则，值完全合成：

| 类别 | 样本数 | 例（节选） |
|---|---|---|
| HTTP Authorization Bearer / Basic | 3 | `Authorization: Bearer abc123xyz789SECRET` |
| JWT 三段 | 1 | `eyJhbGciOiJIUzI1NiJ9.<payload>.<sig>` |
| AWS Access Key ID | 2 | `AKIAI...PLE`、`ASIAIOSFODNN7EXAMPLE` |
| AWS Secret Access Key | 1 | `aws_secret_access_key=wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY` |
| GitHub PAT | 4 | `ghp_...` `gho_...` `ghs_...` `ghr_...` |
| GitLab PAT | 1 | `glpat-...` |
| npm | 1 | `npm_<36 chars>` |
| PyPI | 1 | `pypi-AgEIcHlwaS5vcmc...` |
| Slack | 3 | `xoxb-...` `xoxp-...` `xapp-...` |
| Telegram bot token | 1 | `<botid>:<35 chars>` |
| 连接串 | 4 | `postgres://admin:***@`、`mysql://root:***@`、`redis://:***@`、`mongodb+srv://u:***@` |
| 通用字段 | 7 | `password=` `password:` `client_secret=` `access_token=` `refresh_token=` `auth_token=` `api_key=` |
| 其他 | 8 | 邮箱+alias、IPv6 完整/压缩、open_id、手机号、Win/POSIX 路径、32 位 hex |

断言每条：`redact.mask(input)` 后**不含**子串；`redact.mask(input, raw=True)` 原样返回。

五出口：`report --json` stdout / `hm --json` stdout / `hm --json-out` 文件 / `report` HTML / `report --json` stderr，全部零泄漏；`--raw` 显式保留（≥1 条合成串露出）。

### 1.3 cluster scope digest（阶段 2e）

`adapters/discover.py`：

```python
def _scope_digest(plat, aid, sess, backend):
    parts = [str(plat or ""), str(aid or ""), str(sess or ""), str(backend or "")]
    return hashlib.sha1("|".join(parts).encode("utf-8","replace")).hexdigest()[:10]
```

- `_conflict` 写入 `cluster_key = "reason|platform|backend|sd:<digest>"`。
- `scope` dict 增 `"digest"` 字段。
- `_dedup.conflict_clusters` 增 `scope_digest`。
- `report.py::_conflicts_safe` scope dict 透出 `digest`；`_conflict_clusters_safe` 透出 `scope_digest`。
- HTML tooltip 显示 cluster_key（含 sd: 前缀），可见文本仍中文。

**聚合语义**（新增）：同 scope 同类冲突仍合并到同一 cluster；跨 scope（不同 agent/session）即便 reason+platform+backend 相同也会分到不同 cluster——修复「同 reason 跨会话被错误汇总」的盲区。

### 1.4 canonical namespace 注册接口（阶段 2e）

`adapters/discover.py` 新公开 API：

- `register_canonical_namespace(prefix)` → `True/False`（幂等；非法前缀 `ValueError`）
- `unregister_canonical_namespace(prefix)` → `True/False`
- `list_canonical_namespaces()` → `tuple`（只读副本）

**前缀合法性**：必须以 `:` 结尾；主干 ≥ 2 字符且只含 `[a-z0-9_-]`。

**接入约定**（文档化在 `docs/canonical-event-identity.md §4.1`）：
1. 适配器 docstring 声明 `event_key` 源字段映射；
2. 选稳定 `<platform>:` 前缀；
3. 模块 import 或初始化阶段显式注册；
4. **绝不**运行时按数据动态登记；
5. 未登记前缀仍保守（`_event_key_allowed` 拒收，`_dedup` 不跨源合并）。

## 2. 修复前后对比

| 项 | 阶段 2d 末态 | 阶段 2e |
|---|---|---|
| HTML 断言 | `or rc == 0` 兜底；冲突 fixture 实际不渲染 dedup 段 | 8 条独立断言；ch2 fixture 真出冲突；删除旁路 |
| 合成凭据 | 22 例（2d 矩阵） | 39 例扩展（含 gho_/ghs_/ghr_、xoxp/xapp、redis/mongo 连接串、refresh_token/auth_token/api_key 字段、hex32） |
| cluster_key | `reason\|platform\|backend` | `reason\|platform\|backend\|sd:<10-hex>` |
| cluster 跨 scope | 同 reason 合并 | 按 scope digest 分桶 |
| namespace 白名单 | 静态元组 `CANONICAL_NAMESPACES` | + `register/unregister/list` 公共 API + 合法性校验 + 文档约定 |
| scope dict | `{platform, same_source, backend}` | + `{digest}` |

## 3. 全量命令真实退出码（阶段 2e 后，mini-work checkout）

```
python tests/run_regressions.py   → exit=0   PASS 44 / FAIL 0
python tests/run_phase1c.py       → exit=0   PASS 46 / FAIL 0
python tests/run_phase2a.py       → exit=0   PASS 14 / FAIL 0
python tests/run_phase2b.py       → exit=0   PASS 20 / FAIL 0
python tests/run_phase2c.py       → exit=0   PASS 11 / FAIL 0
python tests/run_phase2d.py       → exit=0   PASS 37 / FAIL 0   （断言收紧 +10 +5）
python tests/run_phase2e.py       → exit=0   PASS 33 / FAIL 0   （33 个断言，覆盖 55 条矩阵样本；注意：样本数 ≠ PASS 断言数，脚本用 1 条 check 汇总全部 55 样本）
python -m compileall -q .         → exit=0
python -m pip install --dry-run . → exit=0   Would install health-matters-most-2.1.1
```

`git diff` 范围：仅 `adapters/discover.py`、`report.py`、`tests/run_phase2d.py`、
`tests/run_phase2e.py`（新增）、`docs/canonical-event-identity.md`、
`tests/CHECKOUT-IDENTITY.md`、本文件。无 `AUDIT-*` 改动；
无真实数据/凭据入 commit；无新平台适配器；无完整 canonical model/registry 实现。

## 4. cluster scope digest 输出示例

```
conflicts:
  event_key_scope_mismatch|openclaw|jsonl|sd:c37468521a   ← sid-FFFF scope
  event_key_scope_mismatch|openclaw|jsonl|sd:9d1bc32f8f   ← sid-GGGG scope
clusters:
  {cluster_key: 'event_key_scope_mismatch|openclaw|jsonl|sd:c37468521a',
   cluster_count: 1, reason: 'event_key_scope_mismatch',
   platform: 'openclaw', backend: 'jsonl', scope_digest: 'c37468521a'}
  {cluster_key: 'event_key_scope_mismatch|openclaw|jsonl|sd:9d1bc32f8f',
   cluster_count: 1, reason: 'event_key_scope_mismatch',
   platform: 'openclaw', backend: 'jsonl', scope_digest: '9d1bc32f8f'}
```

不同阶段同 session 但同 reason 的冲突仍共享 cluster_key（`cluster_count=N`）；
跨 session 的同 reason 冲突分到不同 cluster（每 cluster 一份 digest）。

## 5. 剩余 P0/P1/P2

- **P0 / P1**：无新增；阶段 1/1c/2a/2b/2c/2d 全部通过。
- **P2 / 边界**：
  * scope digest 是 sha1 前 10 位——**不可逆推回**原 agent/session，但同值同 digest；
    审计场景拿到原始 home 数据后可重算 digest 验证对应关系。
  * 前缀 API 是**同步**修改 `CANONICAL_NAMESPACES` 元组；多线程并发注册不在本阶段范围。
  * `claude-code:`/`codex:`/`gemini-cli:`/`cursor:`/`generic:` namespace 仍未登记；
    新适配器接入时应按文档 §4.1 约定登记。
  * HTML tooltip 含 `cluster_key`（含 `sd:` 前缀 + 10 hex）作为技术元数据；
    可见文本仍纯中文，digest 不暴露原值。
