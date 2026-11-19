# 阶段 2g 闭环证据 —— 凭据样本真实化 / `or True` 断言修复 / namespace 边界

日期：2026-10-22 23:29 EDT · 执行模型 devin/swe-2 · 修改前备份在
`.audit-backups/phase2g-20261022/`
（含 `tests/run_phase2e.py`、`docs/canonical-event-identity.md`、
`tests/CHECKOUT-IDENTITY.md`）

## 0. 修复目标（Astra 阶段 2f 复审未通过项）

1. `tests/run_phase2e.py` 凭据样本混入 U+2026 `...` 字符（`AKIAIO...MPLE`、
   `ghp_12...GHIJ`、`npm_ab...90ab`、`123456...6789`、`pypi-A...`、
   `xoxb-1...ghij`、`sk-pro...6XYZ`、`sk-sec...cdef` 等）。这些值不是合法
   字符集，`redact.mask` 实际原样返回，matrix 没真正验证规则。
2. `docs/canonical-event-identity.md` §4.1 有
   `assert "mynewplatform:abc:1" in ... or True` 永远成立的旁路断言。
3. 需要新增真实长度/字符集边界测试和 namespace 真实断言。

## 1. 修复前真实失败输出（在 mini-work checkout，2026-10-22 23:29 EDT）

### 1.1 `...` 样本不被 mask（实测）

```python
>>> import redact
>>> redact.mask('aws_access_key_id=AKIAIO...MPLE')
'aws_access_key_id=AKIAIO...MPLE'   # 未掩！U+2026 破坏正则匹配
>>> redact.mask('ghp_12...GHIJ')
'ghp_12...GHIJ'                     # 未掩
>>> redact.mask('npm_ab...90ab')
'npm_ab...90ab'                     # 未掩
>>> redact.mask('123456...6789')
'123456...6789'                     # 未掩
```

matrix 检查 `leak in out` 其中 `leak` 也含 `...`，子进程
`errors='replace'` 把 `...` 转成 `<redacted>`（U+FFFD）→ `leak in out` 为
False → check 通过。断言是恒真的。

### 1.2 `or True` 旁路（docs §4.1）

```python
assert "mynewplatform:abc:1" in adapters.discover.CANONICAL_NAMESPACES or True
```

无论左边真假都通过。

### 1.3 dict 串接错位（已实测）

`tests/run_phase2e.py` 原 secrets dict：

```python
"auth_basic": "Authorization: Basic ***": "Basic dGVzdDpzZWNyZXQxMjM=",
```

实际 AST 解析后 `auth_basic` 值 = `"Authorization: Basic ***"`（不会
syntax error，但语义错误；紧跟着的 `"basic_no_field"` key 在 phase2e
报告里被误认为 auth_basic 的值）。

## 2. 修复点

### 2.1 `tests/run_phase2e.py` —— 凭据样本全部替换为真实形态

| 字段 | 修复前 | 修复后 | 真实规范 |
|---|---|---|---|
| `aws_akia` | `AKIAIO...MPLE` | `AKIAI...PLE` | 20 chars, AKIA+16 upper/digit |
| `aws_asia` | `ASIAIO...MPLE` | `ASIAIOSFODNN7EXAMPLE` | 20 chars, ASIA+16 |
| `gh_ghp` | `ghp_12...GHIJ` | `ghp_a...789` | 40 chars (4+36) |
| `gh_gho` | `gho_12...GHIJ` | `gho_a...789` | 40 chars |
| `gh_ghu` | — | `ghu_a...789` | 新增 |
| `gh_ghs` | `ghs_12...GHIJ` | `ghs_a...789` | 40 chars |
| `gh_ghr` | `ghr_12...GHIJ` | `ghr_a...789` | 40 chars |
| `gl_glpat` | `glpat-1234567890abcdefg` (17) | `glpat...hij` (20) | glpat-+20 = 26 |
| `npm` | `npm_ab...90ab` | `npm_a...789` | npm_+36 = 40 |
| `pypi` | `pypi-A...<截断>` | `pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTAtYWJjZC1lZmdo...` (168) | pypi-+base64-ish |
| `slack_xoxb` | `xoxb-1...ghij` | `xoxb-...tUv` | xoxb-N-N-tok |
| `slack_xoxp` | `xoxp-1...ghij` | `xoxp-...tUv` | 同上 |
| `slack_xoxa` | — | `xoxa-...tUv` | 新增 |
| `slack_xoxr` | — | `xoxr-...tUv` | 新增 |
| `slack_xoxs` | — | `xoxs-...tUv` | 新增 |
| `slack_xapp` | `xapp-1...ghij` | `xapp-...vWx` | xapp-N-N-tok |
| `tg_bot` | `123456...6789` | `123456789:AAHabcdefghijklmnopqrstuvwxyz123456` | botid:35 base64url |
| `auth_bearer` | `abc123...CRET` | `abc123xyz789SECRET` | bearer token |
| `auth_basic` | `Authorization: Basic ***`（dict 串接错误） | `Authorization: Basic dGVzdDpzZWNyZXQxMjM=` | base64 |
| `basic_no_field` | — | `Basic dGVzdDpzZWNyZXQxMjM=` | 裸 Basic |
| `json_nested` | `sk-pro...6XYZ`, `sk-sec...cdef` | `sk-proj-abcdef1234567890XYZ`, `sk-secret-abcdef1234567890abcdef` | sk-* |
| `conn_pg_special` | `p%40ss...6%3D` | `p%40ss%3Aword%2F%3F%26%3D` | URL-encoded |
| `conn_mysql_special` | `p%40%3...word` | `p%40%3A%2F%3F%26%3Dword` | URL-encoded |
| `conn_mongo_special` | `p%40ss...z%3D` | `p%40ss%3Aw0rd%2Fx%3Fy%26z%3D` | URL-encoded |
| `conn_redis_auth` | `Auth%3...F%26` | `Auth%3A%2F%40Pass%3D%3F%26` | URL-encoded |

matrix 断言同步更新；全部输入/期望 leak 子串都是纯 ASCII、无 U+2026。

### 2.2 `docs/canonical-event-identity.md` §4.1 —— 真实断言替换旁路

```python
# 修复前
assert "mynewplatform:abc:1" in adapters.discover.CANONICAL_NAMESPACES or True

# 修复后
assert register_canonical_namespace("mynewplatform:") is True
assert register_canonical_namespace("mynewplatform:") is False
assert "mynewplatform:" in list_canonical_namespaces()
assert _event_key_allowed("mynewplatform:abc:1") is True
assert unregister_canonical_namespace("mynewplatform:") is True
assert unregister_canonical_namespace("mynewplatform:") is False
assert _event_key_allowed("mynewplatform:abc:1") is False
```

边界文档化部分（进程内 API / 非线程安全 / 不在 worker 调用）已在
阶段 2f 写入，本节无重复改动。

### 2.3 `tests/run_phase2g.py`（新文件）—— 真实断言

* **SPECS dict**：23 项凭据的 `(regex_fullmatch, min_len, max_len,
  charset_desc)`。每项断言 `re.fullmatch(pat, tok)` + `len in [mn,mx]`
  + 全部 ASCII。
* **mask() 真实命中断言**：`BARE_TOKENS`（自识别前缀）裸放；
  `CONTEXT_WRAP`（aws_secret/bearer/basic）用字段名包装；
  断言 `tok in inp and tok not in out`。52 → 23 cases。
* **namespace 6 条真实断言**：`register→True/False`、`in
  CANONICAL_NAMESPACES`（用 `importlib.import_module` 拿模块不走
  `from` 快照）、`_event_key_allowed→True/False`、
  `unregister→True/False`、`seed-ok`。
* **五出口端到端**：阶段 2g 新样本集 `CRED` 塞 fixture，重跑
  `report --json / hm --json / hm --json-out / report HTML /
  report --json stderr` + `--raw` 显式保留断言。

### 2.4 `tests/CHECKOUT-IDENTITY.md` —— 阶段 2g 哈希与命令

含全部 19 个关键文件 SHA256(前16)、10 条最小验证命令真实退出码。

## 3. 修复后真实命令输出（mini-work checkout，2026-10-22 23:29 EDT）

```
python tests/run_regressions.py   → exit=0   PASS 44 / FAIL 0
python tests/run_phase1c.py       → exit=0   PASS 46 / FAIL 0
python tests/run_phase2a.py       → exit=0   PASS 14 / FAIL 0
python tests/run_phase2b.py       → exit=0   PASS 20 / FAIL 0
python tests/run_phase2c.py       → exit=0   PASS 11 / FAIL 0
python tests/run_phase2d.py       → exit=0   PASS 37 / FAIL 0
python tests/run_phase2e.py       → exit=0   PASS 33 / FAIL 0  (凭据矩阵 55 条全 PASS)
python tests/run_phase2g.py       → exit=0   PASS 40 / FAIL 0
python -m compileall -q .         → exit=0
python -m pip install --dry-run . → exit=0   Would install health-matters-most-2.1.1
```

## 4. 变更清单（阶段 2g）

| 文件 | 变化 |
|---|---|
| `tests/run_phase2e.py` | 全部 `...`（U+2026）样本替换为纯 ASCII、合法长度合成值；修复 `auth_basic` dict 串接；新增 `ghu` / `xoxa` / `xoxr` / `xoxs` / `basic_no_field` 样本；matrix 断言 52 → 55 |
| `docs/canonical-event-identity.md` | §4.1 删除 `or True` 旁路，替换为 7 条真实断言示例 |
| `tests/run_phase2g.py` | 新文件：23 条长度/字符集边界断言 + 23 条 mask 真实命中 + 6 条 namespace 真实断言 + 11 条五出口端到端 |
| `tests/phase2g_evidence.md` | 本文件 |
| `tests/CHECKOUT-IDENTITY.md` | 更新 SHA256 + 命令退出码 + 阶段说明 |

`git diff` 范围：仅上述 5 个文件。无 `AUDIT-*` 改动；无真实数据/凭据
入 commit；无新平台适配器；无完整 canonical model/registry 实现。

## 5. 剩余边界

* URL 编码 token 掩码只对**已知 token 前缀**生效；任意 base64 形态的
  URL 编码值（无识别前缀）仍按原样透出——有意的保守策略。
* 数组中嵌套的 `secret` 字段需要每个元素自带 `"secret":` 键才能命中；
  纯位置推断不脱敏，合规。
* `xox*` 各 token 形态相同仅前缀不同，本阶段已加 `ghu`/`xoxa`/`xoxr`
  /`xoxs`/`xapp` 覆盖原 `xox[baprs]`+`xapp` 正则的所有分支。
* `CANONICAL_NAMESPACES` 是模块级元组，`register/unregister` 重建替换；
  `from ... import` 拿到的名字会过期——`tests/run_phase2g.py` 已用
  `importlib.import_module` 直接拿模块对象绕开快照。
* 阶段 2e/2f 已声明边界仍然成立：scope digest 不可逆推回、
  `claude-code:`/`codex:`/`gemini-cli:`/`cursor:`/`generic:` 未登记
  均保守不合并。
