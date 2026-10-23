# Canonical Event Identity（最小明确策略）

阶段 2d 落地。解决「同一事件跨平台/跨后端如何合并」的根本问题：
目前 ``collect`` → ``_dedup`` 依赖 ``event_key`` / ``source_id`` /
窄作用域内容 hash 三档去重，缺一份正式的「canonical identity registry」
能回答「这条记录到底属于哪一次用户输入」。

本文档定义**最小明确策略**——不做完整 canonical model，只定义
数据来源、信任边界和失败时的保守策略。完整注册表留给后续阶段。

## 1. 数据来源与信任边界

事件身份按可信度分三档，**优先级从高到低**：

| 档 | 来源 | 含义 | 信任边界 |
|---|---|---|---|
| **A** | 适配器显式声明的 canonical identity | 适配器读过源端原生 id（``message_id``、``eventId``、``session.transcript`` 主键）并给出``event_key`` | 同一 platform 内部可信；跨 platform 必须额外声明 namespace 一致 |
| **B** | 适配器内部作用域内的稳定 id | ``source_id`` + ``(platform, source, agent, session)`` 作用域 | 仅同一 ``platform + source`` 内可信；跨 scope 不合并 |
| **C** | 内容/位置指纹 | ``(platform, agent, session, source, 规范化正文 hash)``；trajectory 无 id 时退到 ``line_no + 正文指纹`` 标 ``identity_uncertain=True`` | **不可跨源合并**。同文件重读稳定，跨文件 replay 视为不同事件 |

**禁止**：靠「正文相同」当跨平台 / 跨 session 合并依据。同一句话在
不同上下文里可能是不同事件；不同事件在不同上下文里也可能正文雷同。
正文 hash 只在已收窄到 (platform+agent+session+source) 的作用域内兜底。

## 2. 跨平台合并的最小条件

适配器声明满足以下**全部**条件后，才允许跨平台合并：

1. 显式给出 ``Rec.event_key``，且 ``event_key`` 以 **canonical namespace** 开头
   （当前已注册 namespace：``openclaw:`` / ``openclaw-traj:``；
   新增 namespace 必须在 ``adapters/discover.py::CANONICAL_NAMESPACES``
   白名单登记）。
2. ``event_key`` 字段映射在适配器 docstring 里有明确说明：
   哪几个源字段映射到 canonical id、映射是否 1:1。
3. ``(platform, agent_id, session_id)`` 作用域兼容：
   - ``platform`` 相等，
   - ``agent_id`` / ``session_id`` 双方都给出且相等，或一方未声明。
   - 双方都未声明 ``agent_id``/``session_id`` 时，``event_key`` 自身要包含
     足够 scope（例如 openclaw 的 ``openclaw:<agent>:<mid>`` 已含 agent）。

任一条件不满足 → **保守策略**：不合并、两条都保留、并按情况记
``event_key_scope_mismatch`` 冲突。宁多留不误删。

## 3. 冲突 / 不确定时的处理

| 场景 | 行为 |
|---|---|
| 同 canonical id 同文 → 合并 | 一条记录，``kept=1`` |
| 同 canonical id 异文 | 两条都保留 + conflict ``*_mismatch`` |
| 同 canonical id 但 scope 不兼容 | 两条都保留 + conflict ``event_key_scope_mismatch`` |
| 无 canonical id | 落到 B/C 档；C 档标 ``identity_uncertain=True`` 且**禁止**跨源合并 |
| 适配器未声明字段映射 | 该适配器的 ``event_key`` 不视为 canonical，降级按 ``source_id`` 走 |
| 数据缺关键字段（agent/session） | ``_scopes_compatible`` 一方 None 不阻止合并，**双方都 None** 时仅靠 event_key 自身含 scope 才能合并 |

## 4. 已注册 canonical namespace（最小白名单）

``adapters/discover.py::CANONICAL_NAMESPACES``：

| namespace | 来源 | 含义 |
|---|---|---|
| ``openclaw:<agent>:<mid>`` | ``adapters/openclaw.py`` + ``adapters/openclaw_sqlite.py`` | OpenClaw ``message.id`` / sqlite ``message_id``，跨 jsonl/sqlite 后端共享 |
| ``openclaw-traj:<agent>:<session>:<stable_id>`` | ``adapters/openclaw.py::_iter_trajectory`` | OpenClaw trajectory 事件 id；``stable_id`` 为原生 id 或 ``<line>#h<sha>`` |

**禁止**未在 ``CANONICAL_NAMESPACES`` 白名单的 ``event_key`` 前缀——
``_dedup`` 会拒收并把记录视为无 canonical id（保守）。

### 4.1 扩展注册接口（阶段 2e 起）

新平台适配器接入时，通过三个公开 API 管理白名单（**不是**运行时
数据驱动，仅在适配器 / 集成方初始化阶段调用）：

```python
from adapters.discover import (
    CANONICAL_NAMESPACES,
    register_canonical_namespace,    # 登记前缀（幂等）
    unregister_canonical_namespace,  # 移除前缀
    list_canonical_namespaces,       # 查询当前元组（只读副本）
    _event_key_allowed,
)

# 登记新前缀：返回 True 表示本次新增；再次登记返回 False（幂等）
assert register_canonical_namespace("mynewplatform:") is True
assert register_canonical_namespace("mynewplatform:") is False

# 登记后：白名单 + _event_key_allowed 都接受新前缀
assert "mynewplatform:" in list_canonical_namespaces()
assert _event_key_allowed("mynewplatform:abc:1") is True

# 反注册：返回 True 表示本次移除；再次移除返回 False
assert unregister_canonical_namespace("mynewplatform:") is True
assert unregister_canonical_namespace("mynewplatform:") is False

# 反注册后：_event_key_allowed 拒收该前缀
assert _event_key_allowed("mynewplatform:abc:1") is False
```

#### 边界与限制（阶段 2f 明确）

* **进程内 API**：三个函数只改当前 Python 进程的 `CANONICAL_NAMESPACES`
  元组；**不进文件、不进数据库、不跨进程共享**。同一 host 上另一
  Python 进程调用 `list_canonical_namespaces()` 看到的是自己的种子
  集，与调用方进程互不可见。
* **非线程安全**：`register`/`unregister` 是「先查 tuple 再重建替换」的
  两步骤，中间没有锁；多个线程并发登记可能丢更新或拿到过期视图。
  接入方应在**单线程初始化阶段**集中登记，登记后视为只读。
* **不在 worker / 请求路径调用**：任何按消息、按 session、按请求动态登记
  都是 misuse——白名单是设计时契约，不是运行时状态。
* **接入新平台时的三个选择**（按偏好顺序）：
  1. 在适配器模块 `import` 顶层调 `register_canonical_namespace("<plat>:")`，
     与 `openclaw:` / `openclaw-traj:` 共存；
  2. 集成方在应用初始化阶段显式登记，不依赖适配器 import side-effect；
  3. 声明式 manifest（设计目标，未实现）：适配器提供
     ``CANONICAL_NAMESPACES = ("<plat>:",)`` 类变量，集成方扫描装配。
     目前不要试图用环境变量 / 配置文件动态注入。
* **绝不**声称或依赖「跨进程注册」「集群级注册」「跨 host 同步」——
  这些都是后续引入正式 canonical model 时才会考虑的能力。

**接入约定**（同前）：

1. 适配器 docstring 明确 ``event_key`` 源字段映射与是否 1:1；
2. 选稳定前缀 ``<platform>:``，避免与 ``openclaw:`` / ``openclaw-traj:`` 冲突；
3. 在适配器模块 ``import`` 时调用 ``register_canonical_namespace(prefix)``，
   或集成方在初始化阶段显式注册；
4. **绝不**在运行时按输入数据动态登记——白名单是设计时契约；
5. 未登记前缀视同未声明：不报错、不合并、不警告，按 C 档内容指纹走。

**前缀合法性**（``register_canonical_namespace`` 会校验）：

* 必须以 ``:`` 结尾；
* 主干（``:`` 之前部分）必须 ≥ 2 字符，只含 ``[a-z0-9_-]``；
* 重复登记返回 ``False``（幂等），不合法前缀抛 ``ValueError``。

**保守语义不变**：不在白名单的 ``event_key`` 依然被 ``_event_key_allowed``
拒收，``_dedup`` 按 ``source_id`` / 内容指纹走，绝不跨源合并。

## 5. 与 trajectory 保守身份（阶段 2c）的衔接

``identity_uncertain=True`` 的记录按 C 档处理：
``source_id`` 形如 ``traj:<runId>:<type>:<line>#h<sha>``，行号是同一
文件重读的鉴别器，**不**声称跨文件稳定。这类记录不会被``event_key``
合并（不同 session 时 scope 不兼容），也不会被 C 档内容 hash 合并
（``source_id`` 已存在就跳过 hash 兜底）。文件被插入/重排后同一事件
获得新行号 → 保守按「新事件」保留，与本文档「宁多留不误删」一致。

## 6. 拒绝项

- **不**实现完整 canonical model / 跨平台统一身份注册表——后续阶段再做。
- **不**新增平台适配器；现有平台的 canonical 字段映射已在适配器里
  隐式完成，本文档把约定显式化。
- **不**靠正文相似度 / 时间窗口 / LLM 判断「是否同一事件」——这些
  都是不可证明的启发式，会在审计场景引入静默漏报。

## 7. 实现入口（阶段 2d 实际改动）

- ``adapters/discover.py::CANONICAL_NAMESPACES``：白名单元组 + ``_event_key_allowed()``
  校验；``_dedup`` 在消费 ``event_key`` 前先走白名单，未登记的 ``event_key``
  视同无 canonical id。
- ``adapters/discover.py::_dedup.conflict_clusters``：冲突按
  ``(reason, platform, backend)`` 聚合出 ``cluster_key``，写进每条
  conflict；``_dedup.conflict_clusters`` 输出脱敏聚合列表。
- ``report.py::_conflicts_safe`` / ``_conflict_clusters_safe`` /
  ``_render_dedup``：JSON / HTML 均可见 cluster 字段。
- ``health_matters.py``：``payload["dedup"]["conflict_clusters"]`` 透出。
- 测试：``tests/run_phase2d.py``。
