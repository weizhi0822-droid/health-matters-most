# 健康最重要 · 卡片规格（Card Kit v2.2）

> 本规格在原 `SPEC.md` 基础上升级：**新增出图前与人类二选一确认规则**、**6 区块分享图信息架构**，以及**零生图模型依赖的 HTML 截图成品框架（`card_html.py`）**。

## 1. 出图前确认规则（v2.2 新增，替代旧「AI 自选不问用户」）

本地扫描完指标后、生成任何正式分享图之前，AI **必须先展示核心数据摘要，并请用户二选一确认**：

1. **方式 A — 生图模型直接生图**：运行 `python promptkit.py --render-mode image --style <A-E>`，将 6 区块结构化提示词交给可用生图模型（Ideogram / GPT Image / Gemini 等）。
2. **方式 B — HTML 模板渲染并截图**（零生图模型依赖，数字 100% 精准无乱码）：运行 `python card_html.py --input out/health-<label>.json --theme <theme> --html-out out/card-<label>.html --png-out out/card-<label>.png`，通过本机浏览器输出 1080×1440 高清 PNG（无无头浏览器时交付独立 HTML 直接截图）。

> 注意：仓库内置的 Pillow 渲染仍仅作低保真占位预览；**生图模型海报**与 **`card_html.py` HTML 截图卡片**同为正式可分享成品。

## 2. 统一 6 区块分享图结构（A–E 风格与 HTML 模板 1:1 对齐）

1. **顶部眉标（Header）**：标题「健康最重要」、统计周期与日期、已识别本地 AI Agent 数量、右上角健康评级印章（`grade`）。
2. **核心大数字（Hero Metric）**：超大号展示头条指标（`human.tokens_est` 或 `human.think_minutes`），附趣味换算与陪伴时长/指令条数。
3. **生命体征三栏卡（Vital Signs）**：深夜作战占比（23:00–05:00）、最高频/最晚时段（`human.span_last`）、最长连续连坐（`human.longest_streak_minutes`）。
4. **多 Agent 消耗排行（Agent Breakdown）**：横向进度条展示本机 Top 5 AI Agent（OpenClaw / Claude Code / Antigravity / Codex / Cursor / OpenCode / Cline / Roo Code）各自占比。
5. **24 小时节律热力条（Circadian Strip）**：24 根时间柱状条，23:00–05:00 熬夜时段高亮标红。
6. **底部健康处方与水印（Rx & Footer）**：按原 `SPEC.md` 优先级分档生成一句温柔又带梗的健康提醒（可融入高频口头禅）+ 底栏水印 `github.com/weizhi0822-droid/health-matters-most`。

## 3. 设计铁律（保留并强化）

1. **先确认方式再出图**：由人类决定走生图模型还是 HTML 截图。
2. **数字 100% 为真**：所有数字原样来自本地扫描 JSON，禁止四舍五入失真或编造。
3. **本地算、只传指标**：绝不上传聊天原文；支持 `--anonymize` 隐藏具体 Agent 名称。
