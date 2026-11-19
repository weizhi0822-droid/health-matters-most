# 健康最重要 · Health Matters Most

> 别人统计 AI 用了多少，**我统计你被 AI 用了多少。**

<p align="center">
  <em>一张卡片，告诉你今天为 AI 想了多久、被拽了多久、说了哪些口头禅。</em>
</p>

<p align="center">
  <b>v2.1.1</b>：你被 AI 用了多久，<b>其中多少是浪费的</b>。
</p>

<p align="center">
  <img src="docs/card-sample.png" width="420" alt="示例卡片（程序化渲染·低保真占位）">
  <br><sub>↑ 程序化渲染：数字绝对准，但<b>颜值低，仅作占位</b>。正式出图见下方「出图前置」。</sub>
</p>

---

## 🤖 出图：先与人确认方式

> **出正式图前必须先与用户确认用哪种方式**——不再默认自动调生图模型。

本项目自带两种正式产出方式（另有一种仅占位）：

| 方式 | 命令 | 说明 |
|---|---|---|
| **程序化渲染**（PIL） | `health_matters.py` | 占位 / 预览，数字准但颜值低 |
| **HTML 模板渲染** | `card_html.py` 或 `promptkit.py --render-mode html` | 无需生图模型，100% 精准排版零乱码 |
| **AI 生图提示词** | `promptkit.py --render-mode image` | 出 6 区块提示词包，交给生图模型绘制 |

### 选法：`--render-mode ask`（默认）先问，`image`/`html` 视为已确认

```bash
python3 promptkit.py --period week                 # 默认 ask：TTY 交互问 / 非交互打印确认提示
python3 promptkit.py --render-mode image --model auto   # 已确认要 AI 生图
python3 promptkit.py --render-mode html                 # 已确认要 HTML 渲染
python3 promptkit.py --rank                             # 看生图模型排名（谁适合画这张卡）
```

生图模型排名（2026-10）：**Ideogram > GPT Image > Gemini/Nano Banana > 即梦 / Recraft**。

#### HTML 分享卡调用（card_html.py，v2.4.2 起默认出全区块）

```bash
# 默认调用：常用语 / 缺失来源 / 署名全部自动从 report --json 内嵌字段渲染，无需再传旗标
python3 card_html.py --input out/selfreport-<label>.json \
  --theme auto --style auto \
  --html-out out/card-<label>.html --png-out out/card-<label>.png

# 可选旗标（兼容旧流程，仅当要用外部文件覆盖内嵌字段时才传）：
#   --keywords out/keywords-<label>.json     外部 keywords.py --json 输出覆盖常用语
#   --missing-sources "gemini-cli"            手工指定缺失来源（一般已被内嵌字段覆盖）
#   --ink-art out/<textless>.png              textless 装饰图内嵌页眉（AI 生图产物）
```

- 卡片自上而下固定阅读顺序：**周期/范围 + 缺失来源 → 估算与单位 → Token/活跃/消息 → 深夜占比/高峰/最长连坐 → 平台 → 24h → 常用语 → 建议**。缺字段一律标「未统计」，不编造。
- 「本周常用语」与「已选但缺失的来源」现在**默认由 `report.py --json` / `health_matters.py --json` 内嵌**（`terms` / `keywords` / `missing_sources` / `scope` 字段），`card_html.py` 直接消费，不再需要手工补旗标。
- 「本周常用语」只来自 `keywords.py` 预设白名单在同一 scope 事件上的统计；自动过滤单字假阳性（如「上」）与长短词重叠双计，不引用任何原文，配「按预设词表匹配」说明。
- `--ink-art` 只放**无文字**装饰图作页眉背景，绝不替代任何数据文字/图表；缺省不渲染。
- 项目署名 `Health Matters Most · github.com/weizhi0822-droid/health-matters-most` 独立于「数据来源」标注，常驻页脚。

### 三条铁律

1. **出图先问人** —— 正式交付的图（HTML 渲染或 AI 生图）必须先经用户确认；`promptkit.py` 默认 `ask` 模式，显式 `--render-mode image|html` 才视为已选。
2. **数字不许改** —— 无论谁渲染，指标**原样呈现**。
3. **别拿占位图当成品** —— 程序化渲染只是预览，正式交付要用 HTML 渲染或生图模型。

> 如果 AI 手上没有可用的生图模型（没 API、没额度），就**如实说一句**，
> 然后把程序化渲染的图 + 提示词包一起给用户，让用户自己拿去画。
> 不要假装出了正式图。

---

## 为什么做这个

AI 用量统计已经泛滥了——全是"这个月我烧了多少 token""花了多少钱"。
但那只是**机器**的消耗。

真正停不下来的是**人**：24 小时不喊累的是 AI，被拽着一小时、两小时，回过神来半天没了的是**你**。

这个项目**反着来**：从 AI 工具的会话记录里，算出**人的消耗**。

> token 上，人永远比不过 AI；
> 但**时间**和**注意力**才是你真正付出的东西——那才是该被统计的。

## 它算什么

- **思考时长**：AI 答完 → 你下一条之间的读+想时间（只算连续对话，跳过长时间离开）
- **活跃时长 / 最长连坐**：被拽住的净时长（按 15 分钟间隔切「连续工作块」，离开的空窗不计）、一口气坐了多久
- **指令数 / 敲字 / token 估算**：你按了多少次回车、敲了多少字
- **熬夜指数**：几点还在敲
- **口头禅 / 驱动词 Top5**："我服了""辛苦了""继续""不要偷懒"，今天你反复说了哪些词
- **周期**：日报 / 周报 / 月报 / 年报（同一个引擎，换个窗口）

## 快速开始

### 最短路径：把链接给你的 Agent

如果你正在用 Claude Code / Gemini CLI / Codex / OpenClaw / 任何 AI Agent：
**把这个仓库的链接丢给它，它就该自己跑起来。**

```bash
# Agent 拿到仓库后会自己跑这三条（你不用手敲）
python report.py --doctor --json    # ① 体检：本机有什么数据（只读）
python report.py --platform openclaw --agent main --period week --json      # ② 出报告：HTML + JSON 落 out/
```

**Agent 快速决策表（按 `doctor` 退出码走）：**

| `doctor` 返回码 | 含义 | 下一步 |
|---|---|---|
| `0` | 探测到会话数据 | 直接跑 `python report.py --platform openclaw --agent main --period week --json` 生成周报 |
| `1` | 没探测到任何数据 | 问用户会话日志目录，然后用 `python report.py --path <目录>` 重跑 |
| `2` | 参数/环境错误 | 停下，按 [`docs/troubleshooting.md`](docs/troubleshooting.md) 的错误码处理；**不要继续生成报告** |

Agent 协议在 [`AGENTS.md`](AGENTS.md) / [`README.agent.md`](README.agent.md) /
[`agent-manifest.json`](agent-manifest.json)；新增平台看
[`docs/adapter-protocol.md`](docs/adapter-protocol.md)；按错误码排障看
[`docs/troubleshooting.md`](docs/troubleshooting.md)。

### 首次运行：先清点本机有哪些数据

不带任何参数直接跑 `report.py` / `health_matters.py` 时，**不会扫描会话、不会出图**——
它会先做一遍**轻量路径清点**（只看目录/库文件存在性，不读正文、不做 SQL 统计、
不 fallback 全平台），列出本机检测到的数据源（OpenClaw 的 agent id、其他平台），
以及「选哪些来源、看哪个周期、出 HTML 还是 AI 生图」的推荐命令，然后退出：

```bash
python3 report.py             # 只清点，不扫描
# → 打印本机检测到的数据源 + 推荐命令，退出码 0
python3 report.py --platform openclaw --agent main --period week   # 显式选择后才真扫
```

### 再验证装好了（不碰你的数据）

```bash
git clone <repo> && cd health-matters-most
python3 report.py --demo      # 用内置演示对话跑一遍，出报告
```

**核心入口零依赖**：`report.py` / `probe.py` / `promptkit.py` / 全部适配器
只要 Python 3.8+ 就能跑。`pip install .` 装核心不带任何第三方包；
看到 `out/selfreport-*.html` 就说明装好了。

> **什么时候要装 Pillow？**
> 只在需要程序化渲染 PNG 卡片时用（`health_matters.py` 默认出图、`server.py /render`）：
> `pip install Pillow` 或 `pip install .[image]`。
> 缺了 Pillow 时脚本会明确报错「需要 Pillow：pip install Pillow」，不会堆 traceback。
> `--no-image` / `report.py` / `probe.py` 都不需要它。
> `requirements.txt` 不强制安装 Pillow，与 `pyproject.toml` 的 `[image]` extra 口径一致。
> 完整可选依赖见 `agent-manifest.json` 的 `optional_dependencies`。

### 正式跑：一条命令，不用查文档

```bash
python3 report.py --period week    # 本周自省报告
python3 report.py --period month   # 本月
python3 report.py --doctor         # 只想先看看本机有什么数据（含行数）
```

实际产物（命令跑完真实写到磁盘的文件名）：

| 文件 | 由谁产生 |
|---|---|
| `out/selfreport-<label>.html` | `report.py`（单文件自省报告，双击可开） |
| `out/selfreport-<label>.json` | `report.py`（同一数据的结构化指标） |
| `out/health-<label>.png` | `health_matters.py`（需 Pillow） |
| `out/health-<label>.json` | `health_matters.py` |
| `out/prompts/<label>-<style>.md` + `*.txt` | `promptkit.py`（可选） |

`<label>` 形如 `2026-10-22`（日）/ `2026-W43`（周）/ `2026-10`（月）/ `2026`（年）。

**不需要告诉它你的数据在哪，但它不会全盘扫你硬盘。** 默认只查已知位置：
环境变量（`OPENCLAW_HOME` / `OPENCLAW_STATE_DIR` / `OPENCLAW_CONFIG_PATH`）→
常见位置（`~/.openclaw`、`~`）→ 你显式给的 `--home` / `HEALTH_PROBE_ROOTS`
里命名的根才会做**有界反查**（找 `agents/*/agent/openclaw-agent.sqlite` 或
`agents/*/sessions/`，深度/条目有上限、跳过软链）；不再默认扫盘符根/系统目录。

自动兼容两种存储后端：**SQLite**（`session_transcript_fts` 表）和 **JSONL 文件**。
`agents/` 与 `.openclaw/agents/` 两种布局**同时存在时会真正合并**（按 realpath+agent
去重，冲突会在 stderr 给出警告），不会只读一边。同一个库经 junction/软链被找到
多次，按真实路径去重，不重复计数。同一事件被多个适配器读到时按稳定来源 id
（message_id 等）或完整正文 hash 去重。

### 它会自己处理这些情况

| 情况 | 行为 |
|---|---|
| 本周没数据 | 自动放宽为月 → 年，并**明确告诉你**换口径了 |
| 完全没数据 | 报错并列出「我找过哪些地方」，**绝不生成空报告** |
| 你指定了 `--home` / `--path` | 只认你给的路径；不存在就 exit=2 + 明说「路径不存在」，不会静默回退到别处；显式 `--path` 时不混入 `HEALTH_CHAT_PATHS`、默认 home 自动扫描或其它平台 |
| 你指定了 `--home` + 默认 `--agent *` | 自动枚举该根下所有真实 agent，不会把 `*` 当字面路径拼进去 |
| `--platform` 传了不认识的名字 | exit=2 + 列出可选值，不会写一份「看起来合法」的空 JSON |
| Windows 控制台 cp1252/GBK | 自动切 UTF-8，`--doctor` 不再 UnicodeEncodeError 崩溃 |

### 退出码（机器可读）

| 码 | 含义 |
|---|---|
| 0 | 成功（或 `--doctor` 探测到了数据） |
| 1 | `--doctor` 运行正常但没找到数据 |
| 2 | 参数错 / 指定路径不存在 / 选定周期内无数据 / 依赖缺失（Pillow） |

**任何 exit=2 都会同时打一行人话错误**（「您指定的路径不存在：X」/「未知 --platform：bogus（可选：...）」/「需要 Pillow：pip install Pillow」），不会裸 traceback。

> 为什么强调这点：早期版本在读到 0 条时会**安静地输出一份空报告**，看起来
> 「跑成功了」，实际什么都没有。这才是最坏的失败方式——用户不知道是自己
> 用错参数，还是工具坏了。现在宁可大声报错，也不给空壳。

### 其他产出

```bash
python3 health_matters.py                        # 今天 · 日报卡片
python3 health_matters.py --period week           # 本周
python3 health_matters.py --date 2026-10-08       # 指定锚点日期（周/月/年会取所在周期）
python3 health_matters.py --no-image              # 只出 JSON，不出图
python3 health_matters.py --json                  # JSON 打 stdout **同时** 写 out/health-<label>.json（不是纯 stdout）
python3 health_matters.py --theme midnight        # 配色: warm/midnight/starlight/morandi/cyber/forest/matcha/sunset/peach/lavender
python3 health_matters.py --platform all          # 跨框架聚合
python3 trend.py --period month                   # 每日/每月趋势柱状图
python3 keywords.py --period week                 # 口头禅 Top5 + 变迁

python3 report.py --period month --compare        # 与上两个周期环比
python3 report.py --period month --json           # 只要结构化指标（轻量：dedup 冲突详情默认写到 out/dedup-<label>.json，--verbose 才打进 stdout）
```

### 非要手动指路的话

```bash
python3 report.py --home /path/to/state    # OpenClaw 状态目录
python3 report.py --path ~/mydata          # 任何存 JSONL/JSON 对话的目录
python3 report.py --platform openclaw      # 只读某个框架
python3 report.py --agent main             # 默认是所有 agent，可只选一个
```

产出：`out/health-<label>.png`（可分享的卡片）+ `out/health-<label>.json`（指标）+ 一行摘要。
`<label>` 形如 `2026-10-15`（日）/ `2026-W42`（周）/ `2026-10`（月）/ `2026`（年）。

> 头条「活跃时长」按**连续工作块**口径（相邻消息间隔 > 15 分钟切块），只累计块内跨度——即「真正被拽住」的时间，空窗不计。零星单发消息（四周都是空窗）贡献几乎为 0。

## 自省报告（v2 · 给别人看的是卡片，给自己看的是报告）

卡片是**发给别人看的**，报告是**给自己看的**。`report.py` 把会话记录摊开成一份
**单文件、零依赖、纯本地**的 HTML：双击就能开，**不联网、不上传、不需要服务器、没有任何按钮、没有追踪**。

它只回答三个问题：

1. 这周/这月，我跟 AI 干了什么？
2. 我的时间花在哪了？
3. 其中**多少是白花的**？

报告里有什么：

- **时间去处**：活跃时长 / 最长连坐 / 思考与阅读时长 / 按天分布热力
- **沟通损耗画像**：催促、重复追问、纠错、情绪、返工——每一项都给出**触发词命中**与占比
  （这些不是"情绪分析"，是**沟通损耗的显性痕迹**：进度不可见时才催、指令没固化才重复、AI 记忆出错才纠错）
- **典型原声**：只展示本地命中的短片段作为证据，帮助自己认出模式
- **一句话结论**：这个周期里最该改的一件事

样式基座是 [Simple.css](https://simplecss.org/)（MIT），构建时内联进单文件，所以报告**离线可开、可发给自己、可存进笔记**。

> 报告和卡片是同一套指标引擎（`health_matters.py`），不会有两套口径。

## 出图两种方式

1. **程序化渲染**（脚本自带）：数字**绝对准确**，但**颜值低，只作占位/预览**，不直接交付。
2. **交给生图模型**（正式交付）：脚本产出指标 + [`SPEC.md`](SPEC.md) 提示词套件。

> 🤖 **AI 自己选模型**：跑 `python3 promptkit.py --rank` 看排名，默认 `--model auto`
> 会自动选评分最高的三个（看中文与数字渲染能力，不看厂商名气）。
> 用户点名要某个模型时才用它。
>
> 铁律：无论谁渲染，指标数字**原样呈现，禁止改写**。

## 生图提示词包（promptkit）

把「真实指标 + 风格」自动转成**各主流生图模型可直接粘贴的提示词**，一条命令全给：

```bash
python3 promptkit.py --period week --style A --model all
python3 promptkit.py --period day  --style C --model midjourney,ideogram
```

输出 `out/prompts/<label>-<style>.md`（汇总）+ 每个模型一个 `.txt`（直接复制去用）。

已按各自语法分别适配：

| 类别 | 模型 |
|------|------|
| 参数式 | Midjourney |
| 正/负提示词 | Stable Diffusion XL、FLUX.1 |
| 英文自然语言 | DALL·E 3、GPT Image（ChatGPT）、Gemini / Nano Banana |
| 擅长文字渲染 | Ideogram、Recraft |
| 中文自然语言 | 即梦 Seedream、可灵 Kling、通义万相、腾讯混元、文心一格 |

风格：`A` 极简数字卡 / `B` 体检报告 / `C` 深夜电台 / `D` 手账贴纸 / `E` 数据海报 / `F`–`H`（详见 [`SPEC.md`](SPEC.md) 与 `templates/share_card.html`）。

**整体配色主题（`--theme`）**：同一套数据换皮肤——`warm`暖米 / `midnight`午夜 / `starlight`星光 / `morandi`莫兰迪 / `cyber`赛博 / `forest`森系 / `matcha`抹茶 / `sunset`落日 / `peach`蜜桃 / `lavender`薰衣草。HTML 分享卡 10 主题 × 8 版式（A–H）；`auto` 或未指定时按数据气质确定性选择（可用 `--seed` 固定复现）。程序化卡片和生图提示包都可以按这套配色走。

> ⚠️ **数字准确性**：大多数生图模型渲染不出精确数字。**需要精准数字时优先选文字型模型（Ideogram / Recraft / GPT Image / 即梦 / FLUX）**；MJ/SD 更适合只出「版面/氛围」，数字后期叠加。

## 本地服务（v0.5 骨架 · 零依赖）

一个本地 HTTP 服务，把「指标 JSON」变图、变提示词、变榜单。标准库实现，不装任何依赖：

```bash
python3 server.py --port 8787        # 默认只绑 127.0.0.1
```

| 端点 | 方法 | 作用 |
|------|------|------|
| `/render?style=A` | POST | 收指标 JSON → 回 PNG（**程序化占位**） |
| `/prompts?style=A&model=all` | POST | 收指标 JSON → 回各生图模型的可粘贴提示词 |
| `/leaderboard` | POST | 提交**匿名**指标上榜（需 `consent=true`） |
| `/leaderboard` | GET | 榜单：最晚睡奖 / 最长连坐奖 / 话最多奖 |
| `/health` | GET | 健康检查 |

请求体直接取 `python3 health_matters.py --period day --json`。

- **限流 stub**：`/render`·`/prompts` 60 次/天/IP、`/leaderboard` 20 次/天/IP（内存态，重启即清）。
- **上榜才匿名**：需显式 `consent=true`，只存指标数字（nick + 数字），**不存任何原文**。
- ⚠️ 骨架用途，无鉴权；要公网部署请自行加 GitHub OAuth + 持久化（见 ROADMAP v0.5）。

## 支持的工具（适配器）

| 工具 | 状态 |
|------|------|
| OpenClaw（`~/.openclaw/agents/*/sessions/*.jsonl`） | ✅ 已支持 |
| Claude Code（`~/.claude/projects/**/*.jsonl`） | ✅ 实验 |
| Codex CLI（`~/.codex/sessions/**/*.jsonl`） | ✅ 实验 |
| Gemini CLI（`~/.gemini/**/*.json`） | ✅ 实验 |
| Cursor（`~/.cursor`·`~/.config/Cursor` 的 state.vscdb） | ✅ 实验（可能读不全） |
| ChatGPT / 豆包 导出 | 🔜 |

- 用 `python3 health_matters.py --platform all` 把本机所有框架的记录**跨平台合并**统计；`--platform claude-code,codex` 可只选部分。
- 卡片右上角会挂**平台徽标**（OpenClaw / Claude Code / Codex / Gemini / Cursor），一眼看出今天跨界了几个工具。
- 适配器只**探测目录是否存在**、**只读**，不落任何原文。

想支持新工具？写个 adapter（实现 `available()` + `iter_records()`），把记录映射成 `Rec(ts, role, text, platform)` 即可（欢迎 PR）。

## 隐私

- **数据在本地算**。HTML / JSON 产物里会有「典型原声」证据片段（命中的前 ~90 字）
  ——默认已脱敏：URL（整串含 query） → `<url>`、Windows/POSIX/macOS/UNC 路径里的用户名
  → `<user>`/`/home/<user>`/`<unc>`、`ou_/oc_` open_id → `<id>`、≥7 位数字串
  （手机号/订单号）→ `<num>`、Bearer/API key/sk-/token → `<token>`、
  邮箱 → `<email>`、IP → `<ip>`。stdout、JSON、HTML、stderr 默认都不会泄露。
  **要看原文**才加 `--raw`（会打一行警告提醒）。
- `--json` 默认不输出未脱敏原文；原文只在加 `--raw` 时才进 JSON。
- `shoot.py` / 分享长图里含的也是同一份 HTML——**默认脱敏过再截图**，
  但分享前请仍自己看一眼。
- TODO（阶段 2）：完整 raw/safe 产物分级、`.gitignore` 模板增强、
  可选把「典型原声」改成 hash 指纹 + 本地检索。

## 路线图

见 [`ROADMAP.md`](ROADMAP.md)。

## License

MIT
