# ROADMAP · 健康最重要

> 定位：从各种 AI 工具的会话记录里，提炼「**人类侧**的消耗」。
> 一句话钩子：**别人统计 AI 用了多少，我统计你被 AI 用了多少。**

## 核心理念

- 统计对象是**人**，不是 AI。
- token 上人比不过 AI，但**时间/注意力**才是人的真实付出 → 主打"思考时长"。
- 数据在本地算，**只出指标、不出原文**。
- 文案**按数据分档**，不许瞎安慰（聊两句别夸"辛苦"）。

## 版本路线

### v0.1 最小可用（骨架）
- [x] OpenClaw 适配器（读 `agents/*/sessions/*.jsonl`）
- [x] 人类指标：指令数 / 敲字 / token 估算 / 起止 / 在线时长 / 最长连坐 / 思考时长
- [x] 过滤系统消息（心跳轮询、内部上下文）——**血的教训**
- [x] 程序化出图（PIL，中英混排字体）
- [x] 提示词套件 SPEC.md（5 套风格 + 分档文案）
- [x] CLI 收口（一条命令出 JSON + 图）— `python3 health_matters.py [--period ...]`
- [x] 生图提示词包 `promptkit.py`（13 个主流生图模型分别适配：MJ / SDXL / FLUX / DALL·E / GPT Image / Gemini / Ideogram / Recraft / 即梦 / 可灵 / 万相 / 混元 / 文心）

### v0.2 更多"人味"维度
- [x] 口头禅 / 情绪词 Top5
- [x] 驱动词 Top5（"继续/替我/不要偷懒"...：数你今天催了 AI 多少次）
- [ ] 短词词边界（修 `上` 误匹配 `上午/上线`）
- [ ] 熬夜指数、作息画像
- [ ] **今日宠幸了几位模型**（从 model_change 统计，趣味向）

### v0.3 周期化（同一引擎，不同聚合窗口）★ 用户点名要
- [x] **日报**（已有）
- [x] **周报**：本周被拽住 X 小时 / 最晚睡的是哪天
- [x] **月报**：趋势曲线（`trend.py`）＋口头禅变迁（`keywords.py` 支持周期 + 分桶变迁）
- [x] **年报**：*"今年 AI 帮我干了 N 件事，我帮它想了 X 天"* —— 蹭年底流量
- [x] 设计：`--period day|week|month|year`，聚合逻辑复用，只换窗口 + 文案分档
- [x] 头条口径定为「活跃时长（去空窗）」：按 15min 间隔切连续工作块，只累计块内跨度（年卡不再虚高到 1200h+）

### v0.4 跨框架聚合（本机全扫描）★ 用户点名（杀手锏）
- [x] **扫描器 `adapters/`**：自动发现本机各 AI 框架的记录目录（OpenClaw / Claude Code / Codex / Gemini CLI / Cursor）
  - OpenClaw（已支持）
  - Claude Code（`~/.claude/projects/*.jsonl`）
  - Codex（`~/.codex/sessions`）
  - Cursor（`state.vscdb`，实验/可能读不全）
- [x] 统一内部结构：`Rec(ts, role, text, platform)`
- [ ] **权限 / 授权（必须说清）**：告知读取哪些路径、为何需要、只读、可排除；**绝不外传原文**
- [x] 跨平台合并 `--platform all|逗号分隔`；卡片底部打「使用平台（N）」徽标
- [x] 平台徽章（右上角圆标）
- [x] 趋势曲线 `trend.py`（日/周/月/年，长周期自动按月聚合）

### v0.5 托管 + 榜单（网络效应）
- [x] **本地骨架 `server.py`**（零依赖）：渲染接口（收指标 JSON → 出 PNG）、提示词接口（/prompts）、榜单接口
- [x] 限流 stub（按 IP 每日计数，内存态）；**显式 consent 才上榜，只收匿名指标**
- [x] 榜单：最晚睡奖 / 最长连坐奖 / 话最多奖
- [ ] 公网托管：GitHub OAuth 登录 + 持久化存储 + 每日限 1 张
- [ ] 榜单页/榜单卡渲染（现为 JSON）

### v2.0 自省层：本地 HTML 报告（「多少是浪费的」）★ 用户点名

> 卡片向外（分享），报告向内（自省）。v1 回答「你被 AI 用了多久」，v2 回答「其中多少是白花的」。

- [x] `report.py`：单文件 HTML 自省报告，零依赖、纯本地、无按钮、无追踪
- [x] 沟通损耗信号词典（催促 / 重复追问 / 纠错 / 情绪 / 返工），命中即给证据片段
- [x] 时间去处可视化（活跃时长 / 连坐 / 思考与阅读 / 按天分布）
- [x] 样式基座 Simple.css (MIT)，构建时内联 → 离线可开
- [x] 与卡片共用 `health_matters.py` 指标引擎，不出现两套口径
- [x] 「浪费占比」算法公开说明（权重与局限写进报告「损耗是怎么算的」一节）
- [x] 报告可导出为长图（`shoot.py`，2 倍图，自动裁底）
- [x] 多周对比（`--compare`，与上两个周期比趋势）

### v3.0 全机扫描 + 一键报告 ★ 用户点名（`python report.py` 无参数）

> 一句话 `python report.py` 扫描本机**所有** AI 工具 + 全部历史 → 一份完整
> HTML 自省报告，自动打开。不再先做清点确认、不再 `[CONFIRM_REQUIRED]`。

- [x] **无参数 = 全量**：`--platform all` + `--period all` + 网页版 AI →
  `out/selfreport-all.{html,json}` + `webbrowser.open`（`--no-open`/非 TTY 跳过）
- [x] 轻量清点保留为 `--doctor`；显式 `--platform/--period` 继续按指定口径跑
- [x] **新适配器**：Devin（sessions.db 主链，只算人类输入）/ DeepSeek（zstd JSONL）/
  WorkBuddy+CodeBuddy（system-reminder/compaction 剥离）/ Qoder（origin.kind=human）/
  ZCode（opencode 旧 schema 复用）
- [x] **修复 schema drift**：OpenClaw `transcript_events`+zstd、OpenCode
  `session_message` 新 schema、Gemini CLI `logs.json`、Antigravity
  brain `transcript*.jsonl`+`conversations_fts`、Codex `threads.rollout_path`、
  Claude Code sdk/temp-dir 排除
- [x] **`collect()` 隔离**：每适配器独立 1M/16M 限额，截断不停其他；in-range
  计数；`source_stats` 逐源状态（ok/empty/absent/error/excluded）
- [x] **数据来源总览**：每工具读了多少、时间范围、未装/无数据/无法读取原因、
  已检测但不支持（Windsurf protobuf、Grok CLI 无时间戳、Claude Desktop 云端）
- [x] **网页版 AI**：浏览器历史只读 host+visit_time（复制-读-删），站点表可扩展；
  访问≠指令，独立块不进消息指标；`--no-browser` 关闭
- [x] 粘贴 blob 上限：单条人类消息计 4000 字符上限（`chars_raw` 保留原值）
- [x] 报告新节：数据来源总览 / 网页版 AI / 平台拆分 / 抄字口径说明；
  stderr 逐源进度

## 设计约束（铁律）

0. **AI 自己选生图模型**：不问用户，按 `promptkit.py --rank` 的能力评分自己挑，
   评分只看「能不能把中文和精确数字画对」。程序化渲染只是占位，不是成品。
1. 数字要真：无论谁渲染，指标**原样呈现**，禁改。
2. 文案贴脸：按强度分档，轻有轻的话、重有重的话。
3. 只传指标：本地算，不上传原文。
4. 千图千面：多风格模板，鼓励用户自己的 AI 发挥。
5. **通适**：不绑任何一家工具。任何 JSONL/JSON 对话记录都能读（`--platform generic --path ...`）。

## 门面（为了 star）

- README 顶部放**样例卡**（产物即广告）
- 一支 slogan；一段 30 秒快速开始
- 发到：Hacker News / r/LocalLLaMA / V2EX / 即刻 / X / 小红书 / 少数派
