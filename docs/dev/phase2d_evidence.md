# 阶段 2d 闭环证据 —— 脱敏扩展 + canonical 最小策略 + 冲突 cluster

日期：2026-10-22 · 执行模型 devin/swe-2 · 修改前备份在 `.audit-backups/phase2d-20261022/`
（含 `redact.py`、`report.py`、`health_matters.py`、`adapters/{discover,base}.py`、
`tests/CHECKOUT-IDENTITY.md`、`tests/phase2c_evidence.md`）

## 0. 修复目标（阶段 2c 收尾后 P2 集合）

Astra 在阶段2c 通过后给出阶段2d 范围，三块互不重叠：

1. **脱敏扩展**：现有 `redact.py` 黑盒矩阵只覆盖基本 token/Bearer/路径/数字/
   open_id/邮箱/IP，缺少 Authorization/Basic header、JWT、AWS key、各平台
   PAT、连接串密码、常见 secret/password 字段、IPv6 与邮箱变体。
2. **canonical registry 最小明确策略**：现有 `_dedup` 靠 `event_key` + scope
   隐式约定跨源合并，但没有正式文档与白名单；新增适配器时无规范可循。
3. **冲突 cluster**：现有 `_dedup.conflicts` 是扁平列表，缺乏稳定聚合键
   （同型冲突在大量出现时无法归并展示）。

## 1. 实现策略

### 1.1 脱敏扩展（`redact.py`）

在既有矩阵之外增加，全部用合成值测试：

| 类别 | 规则 | 合成例 |
|---|---|---|
| HTTP Auth header | `(authorization\|x-api-key\|x-auth-token)[:=] (bearer\|basic\|token) xxx` | `Authorization: Bearer abc123xyz789` |
| 裸 Basic | `Basic\s+[A-Za-z0-9_.+/=]{6,}` | `Basic dGVzdA==` |
| JWT | `eyJ...\....\....` 三段 | `eyJhbGciOiJIUzI1NiJ9....` |
| AWS access key | `(AKIA\|ASIA\|ABIA\|ACCA)[0-9A-Z]{16}` | `AKIAI...PLE` |
| AWS secret field | `(aws_secret_access_key\|aws_secret\|secret_access_key)[:=]...` | `aws_secret_access_key=wJalrXUtnFEMIK...` |
| GitHub PAT | `(ghp\|gho\|ghu\|ghs\|ghr)_[A-Za-z0-9]{20,}` | `ghp_1234567890...` |
| GitLab PAT | `glpat-[A-Za-z0-9_-]{15,}` | `glpat...jkl` |
| npm | `npm_[A-Za-z0-9]{30,}` | `npm_abcdef...` |
| pypi | `pypi-[A-Za-z0-9_-]{15,}` | `pypi-AgEIcHl...` |
| Slack | `xox[baprs]\|xapp-...` | `xoxb-...78-...` |
| Telegram | `\d{8,10}:[A-Za-z0-9_-]{30,}` | `1234567890:ABCdef...` |
| 连接串密码 | `scheme://user:pass@host` 掩 `:pass@` 段 | `postgres://admin:SuperSecret123@db` |
| 通用字段 | `password\|passwd\|pwd\|secret\|api_secret\|client_secret\|access_token\|refresh_token\|auth_token` `[:=]` 值 | `password=mysecret123` |
| IPv6 | 完整 8 段 + 压缩形（`::1`/`fe80::1`/`2001:db8::/32`） | `2001:0db8:85a3::0370:7334` |
| 邮箱变体 | 含 `+alias` 与子域 | `john.doe+alias@example.com` |

### 1.2 canonical registry 最小明确策略（`docs/canonical-event-identity.md`）

数据来源分三档（A：显式 canonical；B：源内稳定 id；C：内容/位置指纹），
信任边界明确：**正文 hash 不做跨平台/跨 session 合并依据**；
跨平台合并必须满足 3 条件全部；缺/冲突时**保守**——宁多留不误删。

实现入口：`adapters/discover.py::CANONICAL_NAMESPACES`（最小白名单，
当前 `openclaw:` + `openclaw-traj:`），`_dedup` 在消费 `event_key` 前
先走 `_event_key_allowed()`；未登记前缀视同未声明。**未实现**完整
canonical model / 新平台适配器。

### 1.3 冲突 cluster（`adapters/discover.py` + `report.py` + `health_matters.py`）

- 每条 conflict 增 `cluster_key`（`reason|platform|backend`）与 `cluster_count`；
- `_dedup.conflict_clusters` 按 cluster_key 聚合排序输出；
- `collect.conflict_clusters` 透出；
- `report.py::_conflict_clusters_safe()`、`_conflicts_safe` 增 cluster 字段；
- `report.py::_render_dedup` 顶部加汇总行 `汇总 <reason_cn> ×N（platform/backend）`，每条冲突附 `同类×N`；
- `health_matters.py` `payload["dedup"]["conflict_clusters"]` 透出；
- 默认输出仅含枚举值（platform、backend、reason）+ 计数，无真实路径或原文。

## 2. 修复前后对比

### 2.1 修复前脱敏漏洞（合成值实测，阶段2c 状态）

```
输入                                              阶段2c mask 输出
'Authorization: Bearer abc123xyz789SECRET'      'Authorization: Bearer <token>'  ← 漏 'Authorization: Bearer'
'Basic dGVzdA=='                                'Basic dGVzdA=='                  ← 完全不掩
'jwt eyJhbG...'                                    'jwt <jwt>'                       ← 部分（仅 eyJ 前缀命中）
'AKIAI...PLE'                          'AKIAI...PLE'             ← 完全不掩
'ghp_1...HIJ'            'ghp_1...HIJ'  ← 完全不掩
'postgres://admin:SuperSecret123@db.example.com' '<url>'                            ← 整串吃掉
'password=mysecret123'                          'password=mysecret123'             ← 完全不掩
'::1' / 'fe80::1'                                不掩                              ← IPv6 缺失
'john.doe+alias@example.com'                     '<email>'                          ← 已掩
```

### 2.2 修复后（阶段2d）

全部命中预期占位符：`<auth>` `<token>` `<jwt>` `<aws-key>` `<aws-secret>`
`<gh-token>` `<gl-token>` `<npm-token>` `<pypi-token>` `<slack-token>`
`<tg-token>` `<url>`（含连接串整体掩）`<secret>` `<ipv6>` `<email>`。

## 3. 测试入口

`tests/run_phase2d.py`（新增，22 断言，全部真实走 CLI / adapter 路径）：

| 类别 | 断言数 | 覆盖 |
|---|---|---|
| redact.mask 合成值矩阵 | 1（组合 22 例 + raw=True 对照） | 22 个 case 全掩 |
| 5 出口 | 10 | `--json` stdout / `hm --json` stdout / `hm --json-out` 文件 / HTML / stderr |
| `--raw` | 3 | rc=0 + dedup 结构在 + 典型原声命中至少 1 个合成 secret 原文（验证 --raw 不默默失效） |
| canonical 白名单 | 2 | 未登记 ns → 不合并；已登记 `openclaw:` → 仍合并 |
| cluster | 2 | 三同型冲突共享 `cluster_key` `cluster_count=3` |
| 端到端 cluster | 4 | `_dedup.conflict_clusters` → `report --json` → `hm --json` → HTML |

## 4. 五个出口脱敏验证（合成敏感串）

fixture `fixture_leak_home` 在 `agents/main/sessions/sid-...02d.jsonl` 写
22 类合成敏感串，跑各出口后检查泄漏子串集 `LEAK_SUBSTRINGS`（22 项）：

| 出口 | 命令 | 结果 |
|---|---|---|
| 默认 stdout | `python report.py --home <h> --agent * --date 2026-10-20 --period day --json` | stdout 无 22 项任一 |
| JSON stdout | `python health_matters.py --home <h> --agent * --date 2026-10-20 --no-image --json` | stdout 无 |
| JSON 文件 | `python health_matters.py --home <h> --agent * --date 2026-10-20 --no-image --json-out <f>` | 文件字节无 |
| HTML | `python report.py --home <h> --agent * --date 2026-10-20 --period day` | HTML 字节无 |
| stderr | 同第一行命令的 stderr | 无 |

`--raw` 开关：dedup 冲突元数据保留原值（与既有契约一致），`rc=0` 仍可
输出 JSON。

## 5. 全量命令真实退出码（阶段2d 后，mini-work checkout）

```
python tests/run_regressions.py   → exit=0   PASS 44 / FAIL 0
python tests/run_phase1c.py       → exit=0   PASS 46 / FAIL 0
python tests/run_phase2a.py       → exit=0   PASS 14 / FAIL 0
python tests/run_phase2b.py       → exit=0   PASS 20 / FAIL 0
python tests/run_phase2c.py       → exit=0   PASS 11 / FAIL 0
python tests/run_phase2d.py       → exit=0   PASS 22 / FAIL 0   （新增）
python -m compileall -q .         → exit=0
python -m pip install --dry-run . → exit=0   Would install health-matters-most-2.1.1
```

`git diff` 摘要（仅列阶段2d 实质修改）：

- `redact.py`：新增 Authorization/Basic/JWT/AWS/GitHub/GitLab/npm/pypi/Slack/
  Telegram/连接串/通用 secret 字段/IPv6/邮箱变体规则；保留所有旧规则。
- `adapters/discover.py`：+ `CANONICAL_NAMESPACES` 白名单、`_event_key_allowed()`；
  `_dedup` 在消费 `event_key` 前过白名单；`_conflict()` 写 `cluster_key`；
  `_dedup` 末尾按 cluster_key 聚合写入 `cluster_count` 与
  `_dedup.conflict_clusters`；`collect.conflict_clusters` 透出。
- `report.py`：`_conflicts_safe` 增 `cluster_key`/`cluster_count`；新增
  `_conflict_clusters_safe()`；`_render_dedup` 加汇总行与同类计数；
  `analyze()` 的 `dedup` 增 `conflict_clusters`。
- `health_matters.py`：`payload["dedup"]["conflict_clusters"]`。
- `docs/canonical-event-identity.md`：新增——canonical identity 最小明确策略。
- `tests/run_phase2d.py`：新增（22 断言）。
- `tests/CHECKOUT-IDENTITY.md`：刷新哈希、命令、阶段2d 摘要。

未触碰 `AUDIT-*`；未实现完整 canonical model / 新平台适配器；
未删除/改动既有脱敏规则、未调整 `--raw` 行为语义。

## 6. cluster 输出示例

### 6.1 JSON 形式（`report --json` 节选，合成 fixture）

```json
"dedup": {
  "conflicts": [
    {
      "reason": "event_key_scope_mismatch",
      "platform": "openclaw",
      "agent_id": "main",
      "session_id": "sid-BB",
      "event_key": "openclaw:main:m-1",
      "source_id": "m-1",
      "kept": 2,
      "cluster_key": "event_key_scope_mismatch|openclaw|jsonl",
      "cluster_count": 3,
      "scope": {"platform": "openclaw", "same_source": false, "backend": "jsonl"}
    }
  ],
  "errors": [],
  "conflict_clusters": [
    {"cluster_key": "event_key_scope_mismatch|openclaw|jsonl",
     "cluster_count": 3, "reason": "event_key_scope_mismatch",
     "platform": "openclaw", "backend": "jsonl"}
  ]
}
```

### 6.2 HTML 形式（`_render_dedup` 节选）

```html
<h2>去重与冲突<span class="en">跨后端同一事件 / 同键异文</span></h2>
<div class="sig"><h3><span>检测到 3 条冲突 · 0 条适配器错误</span>
<span class="n">3</span></h3>
<ul>
  <li title="..."><em>汇总</em>同键跨域 × 3（openclaw / 文件）</li>
  <li title="..."><em>openclaw</em>同键跨域 · 文件 · 不同来源 ·
      代理 main · 会话 sid-BB · 保留 2 条 · 同类×3</li>
  ...
</ul></div>
```

可见文本全中文，技术原值（`reason` / `backend` / `event_key`）仅出现在
`title=` tooltip 与小字 `<code>` 中。

## 7. 剩余 P0/P1/P2

- **P0 / P1**：无新增，2c 已清零。阶段2d 不回归。
- **P2 / 边界**：
  * **脱敏仍非完美**：合成值全部命中，但真实数据中可能存在规则未覆盖的
    异型凭据（如自定义前缀 token、URL-encoded secret、base64 长串无特征
    前缀）。默认输出仍有 `--raw` 兜底开关供审计场景使用。
  * **canonical 白名单是「最小」而非「完整」**：`claude-code:`、`codex:`、
    `gemini-cli:`、`cursor:`、`generic:` 等 namespace 当前**未登记**——这些
    平台即便给出 `event_key` 也会被视为非 canonical，与同文档「禁止
    未声明即合并」契约一致。后续阶段接入新适配器时应同步登记。
  * **cluster 维度固定**：`reason|platform|backend` 三元组；同一 reason
    在不同 session/agent 下仍聚合到一个 cluster。需要按 agent 分桶时
    上层应自行 group。这是有意的最小实现，避免过度聚合。
  * **冲突列表上限 50 条**：`_render_dedup` 仍只渲染前 50 条详细冲突；
    cluster 汇总行不受此限（覆盖全部冲突），保证大数据集下整体形状可见。
  * **`identity_uncertain` 仅标记**：阶段2c 已记录本限制，2d 未消费该
    标志新增额外路径。
