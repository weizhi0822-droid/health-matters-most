# 适配器协议（Adapter Protocol）— 新平台接入规范

> 本文档回答一个问题：**「我要支持一个新的 AI 工具 / 新的会话日志格式，
> 该怎么写一个适配器，才能既被 collect/dedup 正确对待，又不破坏隐私与去重契约？」**
>
> 阶段 3a 只写协议，不引入新平台适配器；协议本身是阶段 2 已有约定的显式化。

## 1. 最小接入契约

每个适配器是 `adapters/<name>.py` 一个文件，实现两个方法：

```python
from .base import Adapter, Rec

class MyPlatformAdapter(Adapter):
    platform = "my-platform"           # 与 discover.CANDIDATES 里登记的 key 一致

    def available(self) -> bool:
        """本机上是否有这个平台的数据。只做只读探测：os.path.isdir / os.path.exists。"""

    def iter_records(self):
        """yield Rec(...) 生成器。逐条产出 (ts, role, text, platform, ...identity)。"""
```

注册：

1. 把 `MyPlatformAdapter` import 进 `adapters/discover.py`；
2. 在 `CANDIDATES` 里登记候选路径（相对用户 home），或在 `_other_adapters`
   / `_auto_adapters` 里把它实例化；
3. `ALL_PLATFORMS` 加入 `"my-platform"` —— `report.py --platform` 才能识别；
4. 若新平台有跨后端去重需求，选 canonical namespace 前缀并按 §5 注册。

## 2. `Rec` 字段映射（写适配器必须决定的事）

`Rec` 是统一内部记录（见 `adapters/base.py`）。适配器在 `iter_records`
里每 `yield` 一条，就要决定**每个字段**填什么、**能不能填**。

| 字段 | 必填 | 取什么值 | 不填的后果 |
|---|---|---|---|
| `ts` | ✅ | `datetime`（带 tz；用 `parse_ts` 解析源时间戳） | 这条记录会被跳过 |
| `role` | ✅ | `"user"` 或 `"assistant"` | 不被计入人的消耗 |
| `text` | ✅ | 消息正文（已剥渠道前缀；见 `clean_text`） | 无 |
| `platform` | ✅ | 适配器的 `platform` 属性值 | dedup 跨平台误合并 |
| `source_id` | 强烈建议 | 源端原生 id（`message_id` / `eventId` / 行号） | 退到 C 档内容指纹 |
| `source` | ✅ | 真实源路径 / 库路径 | dedup scope 判不准 |
| `agent_id` | ✅（如果源里有） | agent 名 / 用户身份 | 跨 agent 误合并风险 |
| `session_id` | ✅（如果源里有） | 会话 id / 文件名 stem | 跨 session 误合并风险 |
| `event_key` | 仅当有跨后端链接 | canonical key（见 §5） | 不跨源合并（保守） |
| `identity_uncertain` | 可选 | 源里没有稳定 id 时置 `True` | 默认 False，正常 |
| `seq` | 可选 | 源内序号（行号 / rowid） | 不参与主键 |

**禁止**：

- 不要把同一个 `source_id` 复用到不同消息上——dedup 会按它合并；
- 不要把多个源拼成一个 `source` 字符串（dedup 拿 realpath 做作用域）；
- 不要在 `text` 里带 `[message_id:]`、`ou_:` 这种渠道前缀（先 `clean_text`）；
- 不要编造 `event_key`——没有可信 canonical id 就让它 `None`，宁多留不误删。

## 3. 隐私契约（适配器不许绕开）

适配器层**不做脱敏**——`text` 里填的是**原文**（顶多 `clean_text` 剥前缀）。
脱敏在上层五出口统一走 `redact.mask`（report.py / health_matters.py /
stdout / json-out / HTML），适配器只管**不丢字段**、**不提前截断**。

| 行为 | 适配器里 | 上层输出 |
|---|---|---|
| 原文正文 | ✅ 填 Rec.text | ❌ 默认 `redact.mask` 后才进 HTML/JSON/stdout |
| 用户名 / open_id | ✅ 保留在 text | ❌ mask 后 |
| API key / Bearer | ✅ 保留 | ❌ mask 后 |
| URL query / 手机号 | ✅ 保留 | ❌ mask 后 |
| 路径 / IP | ✅ 保留 | ❌ mask 后 |
| `--raw` 显式开关 | ❌ 适配器**不感知** | ✅ 用户加 `--raw` 才绕开 mask |

**适配器不许自己做的事**：

- 在 `iter_records` 里直接 `print` 原文——会污染 stdout；
- 把敏感字段写进 `event_key`（`event_key` 只放**身份**，不放内容）；
- 在没有 `identity_uncertain` 标记的情况下臆造身份。

## 4. `event_key` / canonical namespace 白名单

跨后端 / 跨适配器的「同一事件合并」只允许走**显式 canonical identity**。
设计契约（详见 `docs/dev/canonical-event-identity.md`）：

- **白名单**在 `adapters/discover.py::CANONICAL_NAMESPACES`，进程内元组。
- 已注册种子：`openclaw:` / `openclaw-traj:`。
- **运行时 API**（`register_canonical_namespace` / `unregister_canonical_namespace`
  / `list_canonical_namespaces` / `_event_key_allowed`）只对**当前 Python 进程**
  生效——不是文件、不是数据库、不是跨进程。

### 4.1 新平台注册步骤

1. 选前缀 `<platform>:`（如 `slack:` / `wecom:`），主干 ≥ 2 字符、
   `[a-z0-9_-]` 组成，与现有种子不冲突；
2. 在适配器 docstring 里写明 `event_key` 的字段映射：源端哪个字段 →
   canonical id、是否 1:1；
3. 在适配器模块 `import` 顶层调 `register_canonical_namespace("<plat>:")`，
   或由集成方在应用初始化阶段显式登记；
4. `_dedup` 会先用 `_event_key_allowed` 校验：不在白名单的 `event_key`
   视同未声明，落到 B/C 档走 `source_id` 或内容指纹。

### 4.2 前缀合法性（register 会校验）

- 必须以 `:` 结尾；
- 主干 ≥ 2 字符且只含 `[a-z0-9_-]`；
- 重复登记返回 `False`（幂等），不合法抛 `ValueError`。

### 4.3 范围（scope）兼容

`event_key` 相等**不**等于必然合并。`_dedup` 还会检查
`(platform, agent_id, session_id)` 兼容：

- `platform` 不同 → 不合并；
- `agent_id` / `session_id` 双方都给出且不等 → 不合并；
- 一方未声明（`None`）→ 不阻止；
- 双方都 `None` 时，`event_key` 自身要含足够 scope（如 openclaw 的
  `openclaw:<agent>:<mid>` 已含 agent）。

不满足 → 记 `event_key_scope_mismatch` 冲突，两条都保留，不静默丢。

## 5. 去重契约（`_dedup` 实际会怎么对待你的记录）

按可信度分三档（详见 `docs/dev/canonical-event-identity.md`）：

| 档 | 触发条件 | dedup 行为 |
|---|---|---|
| **A** | `Rec.event_key` 已登记 namespace + scope 兼容 | 同 key 同正文 → 合并；同 key 异正文 → 保留 + `*_mismatch` |
| **B** | 有 `source_id`，无 `event_key` | `(platform, realpath(source), source_id)` 作用域内 dedup；同 id 异正文 → 保留 + `source_id_mismatch` |
| **C** | 无 `source_id` 无 `event_key` | `(platform, agent_id, session_id, source)` + 全文规范化 hash 去重；`identity_uncertain=True` 时**禁止**跨源合并 |

**含义**：

- 适配器给了 `source_id` 就要保证它真稳定（同一事件重读同 id）；
- 没把握就 `identity_uncertain=True`；
- 想跨平台合并 → 走 §5 注册，**不要**靠「正文相同」蒙混。

## 6. 系统/机器触发的 run 必须剔除

适配器有义务**不让机器触发的 run 进入 iter_records**：

- `is_system(text)`（`adapters/base.py`）识别 `[OpenClaw` /
  `[Subagent` / `[Runtime` / `[Inter-session` / `[cron` / `[heartbeat` /
  `<<<BEGIN_OPENCLAW_INTERNAL_CONTEXT>>>` 等运行时注入；
- `sessions.json` 里 `trigger ∈ {cron, heartbeat, schedule, timer, webhook}`
  或 sessionKey 含 `:cron:` / `:heartbeat:` / `:schedule:` / `:timer:` 的会话
  要整段跳过；
- 这些消息算进去会把「人被 AI 拽住多久」算歪 70%+。

## 7. 新适配器提交 checklist

- [ ] `platform` 字段值已加进 `ALL_PLATFORMS` 与 `CANDIDATES`
- [ ] `available()` 只读、无副作用
- [ ] `iter_records` 已剥渠道前缀（`clean_text`）
- [ ] 系统/机器触发 run 已剔除（`is_system` + trigger 表）
- [ ] `source_id` 真实稳定（同事件重读同 id）
- [ ] `agent_id` / `session_id` 已从源里取出（不要 `None` 就不管）
- [ ] `event_key` 字段映射写在 docstring；prefix 已注册（或显式走 C 档）
- [ ] `identity_uncertain=True` 用在无稳定 id 的记录
- [ ] 不在 `iter_records` / `available` 里 print 原文
- [ ] 加进 `agent-manifest.json` 的 `adapters.list`（对外可见性）

## 8. 常见反模式（不许做）

- ❌ 在 `iter_records` 里调 `redact.mask` ——脱敏在上层，适配器只产原文；
- ❌ 让 `event_key` 不带平台前缀——`_event_key_allowed` 会拒收；
- ❌ 用 `text[:64]` 或 `text+ts` 当 dedup 键——`text[:64]` 已被禁止、
  ts 被两个后端写得不同；
- ❌ 把 `identity_uncertain=True` 的记录拿去做跨源合并；
- ❌ 在适配器里 catch 所有异常再 `return` ——异常会被 `collect.errors`
  吞掉看不到。让它抛出来，上层会记录。

## 9. 参考实现

- `adapters/openclaw.py`：三种源（live jsonl / trajectory / .zst 归档）
  同一会话取一个源；`_iter_trajectory` 展示「无原生 id → `identity_uncertain`」
  的保守身份构造；
- `adapters/openclaw_sqlite.py`：跨库 dedup 用 `event_key` +
  `_event_key_allowed`；
- `adapters/generic_jsonl.py`：兜底 `--path` 目录，宽容解析多种 JSONL 形态；
- `adapters/claude_code.py` / `codex.py` / `gemini_cli.py` / `cursor.py`：
  各平台源字段 → `Rec` 的真实映射样例；
- `adapters/devin.py`（sqlite 主链过滤：只算人类输入，排除 subagent/tool）/
  `deepseek.py`（zstd JSONL + `source.kind=user`）/ `workbuddy.py`
  （system-reminder/compaction 剥离，`codebuddy` 共用）/ `qoder.py`
  （`origin.kind=="human"` 白名单）/ `zcode.py`（opencode 旧 schema 子类）/
  `antigravity.py`（brain transcript + FTS 兜底，粗粒度时间戳）/
  `opencode.py`（新旧 schema 共存）：v3.0 新增/重写适配器的规范实现；
- `adapters/web_ai.py`：非消息型来源（浏览器历史访问统计，独立 `web_ai`
  块，不进消息指标）的扩展点。
