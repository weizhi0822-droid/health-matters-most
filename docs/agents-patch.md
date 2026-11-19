# `AGENTS.md` & `README.md` 升级补丁（v2.2）

> 用于直接合入 `weizhi0822-droid/health-matters-most` 现有协议：
>
> 1. 在 `AGENTS.md` 第 4 节「什么时候必须问用户」中增加**出图前强制确认**；
>
> 2. 将 `README.md` 中的旧铁律「AI 自选不问用户」更新为「先与人类确认出图方式再动手」；
>
> 3. 说明新接入的多 Agent 适配器与 `card_html.py` HTML 截图路径。

## 一、合入 `AGENTS.md` 第 4 节（新增第 6 条，强制执行）

在 `AGENTS.md` 第 4 节「什么时候必须问用户——不许自己猜」末尾追加：

```
6. **准备生成分享图之前（禁止跳过，禁止 AI 擅自决定）**：
   跑完 `report.py` / `health_matters.py --no-image` 并向用户汇报核心数据摘要后，**必须先请用户确认出图方式**，再执行生图或截图：
   - **方式 A — 生图模型直接生图**：调用 `python promptkit.py` 生成 6 区块结构化提示词，由当前环境可用的生图模型直接绘制视觉海报（若当前环境没有生图模型，先告知用户并建议改走方式 B）。
   - **方式 B — HTML 模板渲染并截图**（零生图模型依赖、数字 100% 精准零乱码）：运行 `python card_html.py --input out/health-<label>.json --theme <theme> --html-out out/card-<label>.html --png-out out/card-<label>.png`，自动调用本机浏览器导出 1080×1440 高清 PNG（无无头浏览器时交付独立 HTML 供浏览器直接截图）。
   - **同步确认两项偏好（可选）**：
     1. 主题风格：`warm`（默认暖纸） / `midnight`（深夜极客） / `morandi`（莫兰迪） / `cyber`（赛博警示） / `forest`（护眼森绿） / `sunset`（落日余晖）。
     2. 是否隐藏具体平台名（默认展示；若需脱敏加 `--anonymize`）。

```

## 二、合入 `README.md` 出图铁律（替换旧「AI 自选不问用户」）

将原 `README.md` 中的出图三条铁律更新为：

1. **先确认出图方式再动手**：在生成分享图前，AI 必须先展示扫描到的平台与核心指标，并由人类明确二选一：**AI 直接生图**（走 `promptkit.py`）还是 **HTML 模板渲染并截图**（走 `card_html.py`，无需生图模型）。

2. **数字不许改**：无论哪种出图方式，所有统计数字必须 100% 来源于本地扫描 JSON，禁止四舍五入失真或编造。

3. **别拿 Pillow 占位图当成品**：`health_matters.py` 生成的 Pillow 卡片仅作快速预览；正式分享请走「生图模型」或「`card_html.py` HTML 截图成品框架」。

## 三、合入 `adapters/discover.py` 与 `health_matters.py`（注册新适配器）

### 1. 在 `adapters/discover.py` 中导入并注册：

```
from .antigravity import AntigravityAdapter
from .opencode import OpenCodeAdapter
from .cline_roo import ClineAdapter, RooCodeAdapter

```

将 `"antigravity"`, `"opencode"`, `"cline"`, `"roo-code"` 加入 `ALL_PLATFORMS`，并在 `CANDIDATES` / `known_adapters()` 中按 `home` 与 `paths` 实例化它们（均已实现 `available()` 与 `iter_records()`，并遵循 `base.py` 的 `Rec` / `open_sqlite_ro` 只读规范）。

### 2. 在 `health_matters.py` 中：

将 `KNOWN_PLATFORMS` 扩充为：
`("auto", "all", "openclaw", "claude-code", "codex", "antigravity", "gemini-cli", "cursor", "opencode", "cline", "roo-code", "generic")`

> 建议：在 `--platform auto` 模式下，优先采集本机所有 `available() == True` 的平台数据并按平台分栏统计，而不仅仅只停留在 OpenClaw。

## 四、合入 `SPEC.md` & `promptkit.py`（升级 6 区块分享图结构）

建议将所有 5 套风格模板（A–E）统一升级为以下 **6 区块信息架构**（与 `templates/share_card.html` 保持 1:1 字段对齐）：

1. **顶部眉标（Header）**：项目名 `HEALTH MATTERS MOST` + 统计周期 + 已识别 Agent 数量 + 右上角健康评级印章（`作息健康 / 轻度透支 / 急需补觉`）与健康分。

2. **核心大数字（Hero Metric）**：累计消耗「人类 Token」超大数字 + 趣味换算（如相当于手写 N 本中篇小说 / N 页思考笔记 + 浪费比例）+ 右侧辅助统计（人类陪伴时长、指令条数）。

3. **生命体征三栏卡（Vital Signs）**：深夜作战占比（23:00–05:00）、最高频交互时段、最长连续作战时长（连坐预警）。

4. **多 Agent 消耗排行（Agent Breakdown）**：横向条形图展示 Top 5 本地 Agent 各自的消耗占比，直观体现“是谁最消耗你的注意力”。

5. **24 小时节律热力条（Circadian Rhythm）**：24 根时间柱状条，23:00–05:00 用警示色高亮，一眼看出熬夜峰值。

6. **健康处方与底栏（Rx & Footer）**：结合高频口头禅生成的一句话健康处方 + 开源仓库水印 `github.com/weizhi0822-droid/health-matters-most`。