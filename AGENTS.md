# AGENTS.md — 给所有 Agent 的仓库协议（主入口）

> 你是 Claude Code / Gemini CLI / WorkBuddy / Codex / OpenClaw / 任意 AI Agent。
> 用户把这个仓库的链接丢给你，说「帮我跑一下」。本文件告诉你**怎么安全地
> 跑、什么时候必须问用户、怎么把产物交回给用户**。
>
> 一句话原则：**本地只读、默认脱敏、失败给用户一个可执行动作，不静默、不接管。**

---

## 1. 这个项目是干什么的

「健康最重要 · Health Matters Most」统计**人被 AI 消耗**了多少——不是 token、
不是钱，是**时间和注意力**。它从本机 AI 工具（OpenClaw / Claude Code /
Codex / Gemini CLI / Cursor / 任意 JSONL 目录）的**本地会话记录**里，
离线算出一份**单文件 HTML 自省报告**。

- 输入：本机已有 AI 工具的会话日志（JSONL / SQLite）
- 输出：`out/selfreport-<period>.html` + `out/selfreport-<period>.json`
  （可选 `out/health-<label>.png` 卡片）
- 不联网、不上传、不需要服务器、不需要登录。

## 2. 安全边界（必须遵守，不许讨价还价）

| 行为 | 状态 |
|---|---|
| **读用户本机的会话日志** | ✅ 默认允许（这就是本项目的用途） |
| **默认脱敏输出** | ✅ 默认开启，关掉要用 `--raw`，且要警告用户 |
| **写源数据 / 改日志文件 / 改写 `adapters/`** | ❌ 禁止。**不写**任何源数据文件；适配器只读，输出一律写到 `out/`；不改写已有适配器 |
| **上传原文 / 报告到任何远程** | ❌ 禁止。HTML 仅在本地 `file://` 打开 |
| **调外部网络 API** | ❌ 禁止。核心流程零网络（`pip install` 例外，但那只是装包） |
| **跨会话/跨账号合并原文** | ❌ 禁止。`event_key` 只能在已登记 namespace 内合并 |

如果你发现自己在「为了跑通」而需要越界（比如要把日志拷到公共目录、把
报告发到某个服务），**停下来问用户**，不要自己决定。

## 3. 最小执行路径（90% 场景按这个走）

```bash
# ① 体检：看看本机有没有数据、在哪（只读、json 输出）
python report.py --doctor --json

# ② 出报告：自动探测数据，跑出 HTML + JSON
python report.py --period week

# ③ 给用户交差：报告在 out/selfreport-<label>.html
```

产物（命令退出后真实写在磁盘上的文件名）：

| 文件 | 由谁产生 | 说明 |
|---|---|---|
| `out/selfreport-<label>.html` | `report.py` | 单文件自省报告，双击可开 |
| `out/selfreport-<label>.json` | `report.py` | 同一数据的结构化指标 |
| `out/health-<label>.png` | `health_matters.py` | 可选卡片（需要 Pillow） |
| `out/health-<label>.json` | `health_matters.py` | 卡片背后的指标 |
| `out/prompts/<label>-<style>.md` | `promptkit.py` | 可选生图提示词 |

`<label>` 形如 `2026-10-22`（日）/ `2026-W43`（周）/ `2026-10`（月）/ `2026`（年）。

## 4. 什么时候必须问用户（不许自己猜）

只有下面几种情况你才**停下来问用户**，其它都尽量自己跑通：

1. **`--doctor` 报了多份数据根、用户意图不明** —— 比如同时有 `~/recover`
   和 `~/.openclaw`，你不知道他要统计哪一份 → 问「要统计哪一份数据？」
   或者干脆默认全部（`--agent *` 已经默认全要）。
2. **`--doctor` exit=1（没找到数据）** —— 别猜路径。问用户：
   「你的会话日志在哪个目录？把目录路径给我（我用 `--path` 跑）。」
3. **用户想关掉脱敏（`--raw`）** —— 必须先警告：「打开后报告会带原文
   片段，不要外传」，然后再加参数。
4. **需要安装依赖（Pillow）但用户没说要出图** —— 不要自己 `pip install`；
   如果任务只到 HTML/JSON，跳过 Pillow 即可。
5. **所有适配器都失败** —— 看 `collect.errors`，把失败原因原文给用户，
   不要替用户决定换数据源。
6. **出正式图之前** —— 必须先与用户确认出图方式（HTML 模板渲染 vs AI 生图提示词）。
   `promptkit.py` 默认 `--render-mode ask`：TTY 里交互询问，非交互打印
   `[CONFIRM_REQUIRED]` 提示后退出（退出码 0），**不得擅自选**。显式
   `--render-mode image` 或 `--render-mode html` 才视为「已与人确认」。
   不得未经确认自动调用外部生图 API。

**其它都不问**：找不到就自动探测、本周期空就自动放宽到月/年、没数据就如实
报错给候选路径。

## 4.1 默认入口行为（首次运行 / 无参数）

不带任何参数直接跑 `report.py` 时（v3.0 起）：

- **扫描本机所有 AI 工具**（`--platform all`）+ **全部历史**（`--period all`）
  + 网页版 AI（浏览器历史），生成 `out/selfreport-all.html` + `.json`，
  并自动用默认浏览器打开（`--no-open` 或 stdout 非 TTY 时只给路径）。
- 这是本项目的核心用途：用户敲一句 `python report.py` 就该拿到完整报告，
  **不需要先做清点确认**。不再打印 `[CONFIRM_REQUIRED]`。
- 显式给了任何选择旗标（`--platform/--agent/--home/--path/--date/--period/
  --sessions/--demo/--doctor`）才按用户指定的口径走；`--json/--out/--compare/
  --no-browser/--no-open/--raw` 只改输出不改数据范围。
- 轻量清点（只看路径存在性、不读正文）走 `--doctor`：
  `python report.py --doctor --json`。
- `health_matters.py` 无参数行为不变（它有自己的入口协议）。

## 5. 参数什么时候用（只用这几个就够）

| 参数 | 何时加 |
|---|---|
| `--home <dir>` | 用户明确告诉你 OpenClaw 状态根在哪（不是默认 `~/.openclaw`） |
| `--path <dir>` | 用户的日志是一个**任意目录**（非 OpenClaw 布局），比如他自己整理的一堆 `.jsonl` |
| `--platform <name>` | 只想要某一个工具的数据；可选 `openclaw / claude-code / codex / gemini-cli / cursor / generic / antigravity / opencode / cline / roo-code / zcode / devin / deepseek / workbuddy / codebuddy / qoder`，或 `all` 全选 |
| `--agent <name>` | 只想统计某个 agent（默认 `*` = 全部） |
| `--period <day\|week\|month\|year\|all>` | 想要的周期；默认 `week`（无参数运行时按 `all`） |
| `--no-browser` | 不统计网页版 AI（默认会读浏览器历史里的 AI 站点访问） |
| `--no-deep-scan` | 关闭盘根**目录名遍历**找 OpenClaw 根（有界、只读目录名、不读无关文件；默认开） |
| `--no-open` | 写完 HTML 不自动用浏览器打开 |
| `--date YYYY-MM-DD` | 锚点日期；默认今天 |
| `--json` | 只想要 stdout JSON，不出 HTML |
| `--raw` | **显式关闭脱敏**（慎用，见 §4.3） |
| `--compare` | 想要环比（vs 上一个/两个周期） |

**不要给用户的**：`--gap-min` / `--think-gap-min` 这类调优参数除非你
读过 `health_matters.py` 知道口径；不要乱传。

## 6. 错误码速查（按真实 exit code 组织）

| 退出码 | 含义 | 你该怎么做 |
|---|---|---|
| **0** (`exit=0`) | 成功（或 `--doctor` 探测到了数据） | 给用户报告路径 |
| **1** (`exit=1`) | `--doctor` 没探测到任何数据 | 按 §4.2 问用户路径，**不要**继续跑 report |
| **2** (`exit=2`) | 参数错 / 路径不存在 / 选定周期内无数据 / 依赖缺失 | 读 stderr 第一行（`✗ ...`），把那句话照转给用户 |

**stderr 第一行一定是人话**（「您指定的 --home 路径不存在」「未知 --platform」
「需要 Pillow：pip install Pillow」），不会是裸 traceback。你直接把那行
贴给用户就行，**不要自己编一个原因**。

完整按错误码组织的排障表见 [`docs/troubleshooting.md`](docs/troubleshooting.md)。

## 7. 失败时的报告姿势（必须给用户一个可执行动作）

永远不要说「跑失败了」。要给用户**一个他/你能直接做的下一步**：

- ❌ 坏：「数据读不了」
- ✅ 好：「`--doctor` 没找到任何会话数据。如果你的日志不在默认位置，
  把目录路径给我，我用 `python report.py --path <你的目录>` 重跑。」

- ❌ 坏：「缺依赖」
- ✅ 好：「生成 PNG 卡片需要 Pillow：`pip install Pillow`，再跑
  `python health_matters.py --platform openclaw --agent main --period week --no-image`。」

- ❌ 坏：「平台不认识」
- ✅ 好：「`--platform` 只支持 `openclaw, claude-code, codex, gemini-cli,
  cursor, generic`。你写的 `xxx` 不在列表里。」

## 8. 仓库里能直接用的入口（机器可查）

完整机器可读清单见 [`agent-manifest.json`](agent-manifest.json)。
人读速查：

| 入口 | 用法 |
|---|---|
| `python report.py`（无参数） | **核心命令**：扫描所有来源 + 全部历史 → HTML + JSON 落到 `out/` 并自动打开 |
| `python report.py --doctor --json` | 体检：列出找到的数据根 / agent / 行数（只读） |
| `python report.py --demo` | 用内置演示数据跑一遍，验证装好了（不碰真实数据） |
| `python report.py [--period X]` | 正式跑：HTML + JSON 落到 `out/` |
| `python health_matters.py --no-image` | 只要 JSON 指标，不要 PNG |
| `python card_html.py --input out/selfreport-<label>.json` | 渲染分享卡（常用语/缺失来源/署名默认全出） |
| `python promptkit.py --rank` | 看哪个生图模型适合画这份数据（可选） |
| `python promptkit.py --render-mode image` | 已确认：出 AI 生图提示词包（textless 装饰图 opt-in） |
| `python promptkit.py --render-mode html` | 已确认：走 HTML 模板渲染 |
| `python probe.py --json` | 底层探测（等价 doctor，机器更友好） |

## 9. 不要再做的事

- ❌ 不要试图改 `adapters/` 去「支持用户的私有格式」——适配器协议见
  `docs/adapter-protocol.md`，需要新适配器时先回报用户。
- ❌ 不要把 `sk-` / token / API key 写进任何代码、注释、测试或 commit。
  测试用合成 token（见 `tests/run_phase2g.py` 的 SPECS）。
- ❌ 不要把 `out/` 提交进 git（`.gitignore` 已排除）。
- ❌ 不要在本仓库跑 `pip install .` 以外的「自动部署」——没有部署这回事，
  它是纯本地脚本。

## 10. 相关文档导航

| 想看什么 | 去哪 |
|---|---|
| 适配器开发协议（新增平台） | `docs/adapter-protocol.md` |
| 按错误码排障 | `docs/troubleshooting.md` |
| canonical event identity | `docs/dev/canonical-event-identity.md` |
| 产品/算法细节 | `SPEC.md` |
| 路线图 | `ROADMAP.md` |
| 测试证据索引 | `docs/dev/CHECKOUT-IDENTITY.md` |

## 11. Development（改代码时）

- 测试一律用合成 fixture（`tests/` 内的 runner 自建临时目录），**永远不碰
  真实用户数据**。跑全部 runner：

  ```bash
  # bash / git-bash
  for t in tests/run_*.py; do PYTHONIOENCODING=utf-8 python "$t" || echo "FAIL $t"; done
  ```

  Windows 控制台非 UTF-8 时务必带 `PYTHONIOENCODING=utf-8`，否则中文断言
  会乱码。

- 新增/修改适配器前先读 `docs/adapter-protocol.md`；数据结构定义
  （`source_stats`、excluded 计数等）以 `adapters/discover.py` 为准。

---

**最后一条**：如果你跑完了所有步骤还是出不了报告，把**真实命令、真实
退出码、stderr 第一行**原样回给用户。不要编。
