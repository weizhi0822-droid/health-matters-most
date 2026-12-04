# Troubleshooting — 按错误码 / 失败入口组织

> **所有失败先记住一件事**：`report.py` / `health_matters.py` 的 stderr
> 第一行就是人话（`✗ ...`），不是 traceback。把那行原样给用户，
> 别自己编原因。
>
> 下表的错误码 `HMM-Exxx` 是**本文档的索引编号**，不是程序输出的字面字符串；
> 程序的真实输出是 `✗ <人话>` + `exit=N`。每条都给出「你看到什么 → 实际
> 原因 → 下一步动作」。

## 0. 退出码总览

| 退出码 | 含义 | 谁在用 |
|---|---|---|
| `0` | 成功（或 `--doctor` 探测到了数据） | 所有入口 |
| `1` | `--doctor` 正常运行但没探测到任何数据 | `report.py --doctor` / `probe.py` |
| `2` | 参数错 / 指定路径不存在 / 选定周期内无数据 / 依赖缺失（Pillow / 字体 / demo 文件） / 输出目录创建失败 | `report.py` / `health_matters.py` |

`probe.py` 与 `promptkit.py` 还有少量自己的失败路径，见下面 HMM-E7xx / E8xx。

---

## HMM-E1xx — 参数类（自己传错了）

### E101 · `--date` 不是合法日期
- **看到**：`✗ --date 需要形如 2026-10-22 的日期，当前是 'bogus'` → exit=2
- **实际**：`--date` 只接受 `%Y-%m-%d`；`YYYY/MM/DD`、`2026-10-32`、自然语言都不行。
- **动作**：改成 `--date 2026-10-22` 重新跑。不需要用户介入。

### E102 · `--platform` 不在白名单
- **看到**：`✗ 未知 --platform：xxx（可选：auto, all, openclaw, claude-code, codex, gemini-cli, cursor, generic, antigravity, opencode, cline, roo-code, zcode, devin, deepseek, workbuddy, codebuddy, qoder）` → exit=2
- **实际**：白名单见 `KNOWN_PLATFORMS`；`auto` / `all` / 逗号分隔多值都接受。v3.0 无参数运行时等价于 `all` + `--period all`。
- **动作**：① 把 `xxx` 换成可选值之一重跑；② 或者去掉 `--platform` 让它自动探测。**不要**为了让 `xxx` 「看起来合法」去改 `KNOWN_PLATFORMS`。

### E103 · `--path` 指向不存在的目录/文件
- **看到**：`✗ 您指定的 --path 不存在：'C:\\xx'` → exit=2
- **实际**：通用路径只认真实存在的目录/文件；不存在就**不会**静默回退到自动扫描（阶段1 已经定契约）。
- **动作**：问用户「你的会话日志目录真实路径是什么？」拿到后重跑 `--path <dir>`。

### E104 · `--home` 指向不存在的目录
- **看到**：`✗ 您指定的 --home 路径不存在：'X'` → exit=2
- **实际**：显式 `--home` 与自动探测二选一；给错了不会自动落到默认 `~/.openclaw`。
- **动作**：要么去掉 `--home` 让它自动扫，要么让用户给真实 OpenClaw 状态根。

### E105 · `--theme` / `--period` 不在 choices
- **看到**：`argparse` 报的 `invalid choice: 'xxx'` → exit=2
- **实际**：这是 argparse 层错误，不自定义。`--theme` 合法值在 `THEMES`（warm / midnight / morandi / cyber / forest / sunset），`--period` 只接受 `day / week / month / year`。
- **动作**：换合法值重跑。

---

## HMM-E2xx — 数据类（没找到 / 读不到）

### E201 · `--doctor` exit=1：完全没探测到数据
- **看到**：`python report.py --doctor` 返回 1，stdout 里 `total_rows` 为 0、`openclaw: []`、其它平台也没数据
- **实际**：自动探测没找到任何已知平台的会话目录。
- **动作**：
  1. 问用户「你平时用什么 AI 工具？日志在哪？」；
  2. 拿到目录后用 `python report.py --path <dir>` 指定；
  3. 或先 `python report.py --demo` 验证安装没问题，再回去找数据。
- **不要**：瞎猜路径试（浪费时间），也不要说「这机器上没有数据」（数据可能在别的用户目录下）。

### E202 · 选定周期内没有数据（自动放宽后仍空）
- **看到**：`✗ 选定周期内没有读到对话数据（platform=auto，agent=*）` 或 `✗ 任何时间口径下都没读到对话数据，所以不出报告` → exit=2
- **实际**：`report.py` 会自动把 `day` 放宽到 `week → month → year`，四个周期都空才报这条；`health_matters.py` 不放宽，直接报。
- **动作**：
  1. 先跑 `python report.py --doctor` 看数据覆盖的时间范围；
  2. 换 `--date <YYYY-MM-DD>` 到数据覆盖的日期；
  3. 如果 `doctor` 显示有数据但本周期空 → 时区/字段口径问题，把 `doctor` 输出贴给用户看。

### E203 · 探测到有数据但选定周期不匹配
- **看到**：`✗ 任何时间口径下都没读到对话数据` + `探测到有会话数据但本周期没匹配到——可能是时区/时间字段口径` → exit=2
- **实际**：能找到行，但记录的时间戳不在选定周期内（GMT+8 口径）。
- **动作**：把 `--date` 改到 `doctor` 输出里 `last` 字段的日期附近重跑。

### E204 · 适配器 `available()=True` 但 `iter_records` 抛异常
- **看到**：stderr 里 `⚠️ 适配器读取失败：<platform>: <异常>`
- **实际**：`collect` 把每个适配器异常单独记到 `collect.errors`；不静默吞，但**其它适配器仍继续**——所以只是警告，不是 fatal。
- **动作**：① 把警告原文给用户；② 看是哪个 platform；③ 该平台的原始数据可能损坏/加密（如 Cursor 的 state.vscdb 正在占用），可建议用户先关掉那个工具再跑。

---

## HMM-E3xx — 依赖类

### E301 · Pillow 缺失（要出 PNG 卡片才需要）
- **看到**：`✗ 需要 Pillow 才能出图（可选依赖）：pip install Pillow` → `SystemExit(2)`
- **实际**：只有 `health_matters.py` 默认出图、`server.py /render` 需要 Pillow；
  `report.py` / `probe.py` / `promptkit.py` / `--no-image` 都不需要。
- **动作**：
  - 如果用户只要 HTML/JSON → 不用装 Pillow，换 `report.py` 或 `--no-image`；
  - 如果要 PNG → `pip install Pillow` 或 `pip install .[image]`；
  - **不要**在没问的情况下 `pip install` —— 只在用户要出图时再装。

### E302 · 字体文件缺失
- **看到**：`health_matters.py` 里 `✗ <font path>` 或 `exit != 0`
- **实际**：`--font` / `--font-lat` 指向的字体文件不存在。
- **动作**：去掉 `--font` 让它用默认字体；或让用户提供合法的 `.ttf` 路径。

### E303 · `zstandard` 缺失 + 历史数据在 `.zst` 归档
- **看到**：`--doctor` 没报 `.zst` 里的行数；`collect` 没读到老会话
- **实际**：不是错误——`_has_zstd` 找不到 `zstd` 命令或 `zstandard` Python 包时**静默跳过 `.zst`**，只影响更早历史。
- **动作**：如果用户要历史数据 → `pip install zstandard` 或 `pip install .[zst]`；不需要就不管。

### E304 · `report.py --demo` 演示文件缺失
- **看到**：`✗ 演示数据缺失：examples/demo-chat.jsonl` → exit=2
- **实际**：`examples/` 不在 checkout（或被打包裁掉了）。
- **动作**：这不是用户问题——属于仓库打包问题。报告用户「缺 examples/demo-chat.jsonl」，跳过 demo，直接跑真实数据。

---

## HMM-E4xx — 输出/文件系统类

### E401 · `--out` / `--json-out` 父目录创建失败
- **看到**：`✗ 输出目录 'X' 创建失败：<OSError>` → exit=2
- **实际**：脚本会**自动 mkdir 父目录**；但写到无权限/只读路径会失败。
- **动作**：让用户挑个可写目录（或干脆去掉 `--out`，走默认 `out/`）。

### E402 · `out/` 无权限
- **看到**：`OSError: [Errno 13] Permission denied`（traceback，不在 E2xx 体系）
- **实际**：没走自定义 `_die` —— 属于真正的系统级 OSError。
- **动作**：让用户换个目录跑，或修目录权限。

---

## HMM-E5xx — 编码/终端类

### E501 · Windows cp1252 / cp936 下 UnicodeEncodeError
- **看到**：`UnicodeEncodeError: 'cp936' codec can't encode ...`
- **实际**：阶段 1 已经用 `iocfg.setup_stdio` 全局包 UTF-8；如果还看到，说明走的是没经过 `iocfg` 的入口（不太可能，但保底记录一下）。
- **动作**：`set PYTHONIOENCODING=utf-8` 再跑；如果还崩，把入口名（`report.py` / `probe.py` / `health_matters.py`）和最小复现命令贴给用户，这是 bug。

### E502 · stdout 乱码（cmd/powershell）
- **看到**：`?` / `??` 替代中文
- **实际**：Windows 控制台默认 cp936 + GBK 字体也能显示，多半是 PowerShell ISE 或 ssh/管道里丢了编码。
- **动作**：`chcp 65001` 后再跑；或直接用 `--json` 输出再 `Set-Content -Encoding UTF8`。

---

## HMM-E6xx — dedup / 合并冲突类（看到的警告，不是失败）

### E601 · `⚠️ 适配器读取失败`
- 见 E204。只是警告，不算 fatal；告诉用户哪一行失败 + 适配器名。

### E602 · dedup 冲突 `source_id_mismatch` / `event_key_mismatch` / `event_key_scope_mismatch`
- **看到**：`report --json` 的 `analysis.dedup.conflicts[]` 非空
- **实际**：同一 id / canonical key 但正文不同（编辑历史），或同 key 但 scope 不兼容（跨 agent/session）。**两条都保留**，不是 bug。
- **动作**：不需要修。只有当某个平台**持续**产生大量 scope_mismatch 才提示用户那个平台的 id 命名空间可能撞了；把 `cluster_key` 贴出来对照 `docs/adapter-protocol.md` §5 检查。

### E603 · `identity_uncertain=True` 的记录被重复计数
- **看到**：metrics 偏高，`conflicts` 里有 `traj:<runId>:...:<line>#h<sha>` 形态的 id
- **实际**：trajectory 无原生 id 时按行号给稳定 id，但跨文件 replay 不合并——是契约内的保守行为，不是 bug。
- **动作**：不修。若用户觉得偏高，检查是否同一数据被 jsonl + sqlite 双后端都收了一遍（dedup 应该已合并；没合并才是 bug）。

---

## HMM-E7xx — probe.py 专用

### E701 · `InvalidPathError`（显式 `--home` 在 probe 层失败）
- **看到**：`✗ probe: 显式 --home/--path 指向不存在的路径：'X'` → exit=2
- **实际**：同 E104/E103，但在 `probe.scan(explicit=...)` 的 strict 层抛出来。
- **动作**：同 E104 —— 给用户要么改路径要么去掉 `--home`。

### E702 · `probe.scan` 自身异常
- **看到**：traceback 而不是 `✗`
- **实际**：bug（正常路径不该抛 traceback，应该走 InvalidPathError / 返回空 dict）。
- **动作**：把 traceback + 命令贴给用户，报告 bug；不要让用户改代码。

---

## HMM-E8xx — promptkit.py / health_matters.py 特有

### E801 · `promptkit --model` 不在表
- **看到**：`无效模型: xxx（可选: midjourney, dalle3, sdxl, flux, gpt_image, nano_banana, ideogram, recraft, seedream, kling, wanxiang, hunyuan, wenxin）`
- **实际**：模型 key 与 `MODEL_BY_KEY` 不匹配。
- **动作**：`--model auto` 让它自动选；或 `--model all` 全都要。

### E802 · `health_matters.py` 无 Pillow 但跑了 `--no-image`
- **看到**：`--no-image` 也要 Pillow？没有，**不需要**。
- **实际**：`--no-image` 分支根本不 import PIL；如果还崩，看 traceback 是不是别的地方 import 了 PIL。
- **动作**：traceback 贴出来报 bug。

---

## HMM-E9xx — 「不要做的事」对应的失败

### E901 · Agent 把 `--raw` 当成「默认脱敏开关」来用
- **看到**：报告里出现了用户名 / open_id / API key 明文
- **实际**：上层忘关 `--raw`；或适配器绕过了 mask 流程。
- **动作**：立刻停手，让用户确认是不是想 `--raw`。默认应该永远是 mask 的。

### E902 · Agent 试图改 `adapters/` 修「读不到」
- **看到**：`git diff` 里有 adapters/*.py 的改动，且没有对应 PR/任务
- **实际**：Agent 越权。适配器协议见 `docs/adapter-protocol.md`，新增/修改要走正式流程。
- **动作**：`git checkout -- adapters/`；把读不到的原因按上面表格处理（多半是 E2xx 数据类，不是代码类）。

### E903 · `report.py` 写出一份「看起来合法的空 JSON」
- **看到**：exit=0 但 JSON 里 `count: 0` / `signals: {}`
- **实际**：阶段 1 修过这个 bug——现在**不应该再出现**。如果出现说明代码被回退/修改。
- **动作**：报告 bug；检查 `git diff report.py` 是否被改。

---

## 附录 · 一页速查

| 症状 | 索引 |
|---|---|
| `--date` 报格式错 | E101 |
| `--platform` 报未知 | E102 |
| `--path` 不存在 | E103 |
| `--home` 不存在 | E104 |
| `--doctor` exit=1 | E201 |
| 选定周期无数据 | E202 / E203 |
| 适配器警告 | E204 / E601 |
| Pillow 缺 | E301 |
| 字体缺 | E302 |
| .zst 读不到 | E303 |
| demo 缺 | E304 |
| 输出目录写不进 | E401 / E402 |
| cp936/cp1252 崩 | E501 |
| dedup conflicts 非空 | E602 |
| trajectory 重复计数 | E603 |
| probe InvalidPath | E701 |
| promptkit 模型名 | E801 |
