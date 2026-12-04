# 健康最重要 · Health Matters Most

> 别人统计 AI 用了多少，**我统计你被 AI 用了多少。**

[![Python](https://img.shields.io/badge/python-3.8%2B-blue)]()
[![Version](https://img.shields.io/badge/version-v3.0.1-brightgreen)]()
[![核心零依赖](https://img.shields.io/badge/%E6%A0%B8%E5%BF%83%E9%9B%B6%E4%BE%9D%E8%B5%96-stdlib-green)]()
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)
[![Local only](https://img.shields.io/badge/%E5%85%A8%E7%A8%8B%E6%9C%AC%E5%9C%B0-%E9%9B%B6%E4%B8%8A%E4%BC%A0-orange)]()

**English:** [README.en.md](README.en.md)

<p align="center">
  <img src="docs/report-sample.png" width="760" alt="v3.0.1 自省报告分享卡示例（本地数据，排行仅显示平台名）">
</p>

它扫描这台电脑上**所有** AI 工具的本地会话记录——Claude Code、Codex、
Devin、DeepSeek、WorkBuddy、OpenCode、Antigravity、Gemini CLI、Qoder、
ZCode、Cline、Roo Code、OpenClaw、Cursor，以及浏览器里的网页版 AI——
离线算出一份**单文件 HTML 自省报告**：你为 AI 花了多少时间和注意力，
其中多少是白花的。

## 30 秒上手

```bash
git clone https://github.com/weizhi0822-droid/health-matters-most.git
cd health-matters-most
python report.py        # 就这一行。扫完全机、写 out/、自动打开报告
```

不需要装依赖、不需要联网、不需要登录——核心只用 Python 标准库。

常用变体：

```bash
python report.py --period week    # 只要本周（month / day / year / all 同理）
python report.py --no-browser     # 不统计网页版 AI
python report.py --no-deep-scan   # 不做盘根目录名遍历，只扫默认/指定数据根
python report.py --no-open        # 写文件但不自动打开浏览器
python report.py --demo           # 用内置演示数据跑，不碰你的真实记录
python report.py --doctor         # 只列出本机有哪些 AI 数据源
```

产物：`out/selfreport-<label>.html` + `out/selfreport-<label>.json`。

## 支持的来源

| 来源 | 数据位置 | 状态 |
|---|---|---|
| Claude Code | `~/.claude/projects/**/*.jsonl` | ✅（自动排除 sdk 程序调用与临时目录会话） |
| Codex CLI | `~/.codex/state_*.sqlite` + `sessions/`、`archived_sessions/` | ✅ |
| Devin | `%APPDATA%\devin\cli\sessions.db` / `~/.local/share/devin/cli/` | ✅（只算主链上真人输入） |
| DeepSeek | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | ✅ |
| WorkBuddy / CodeBuddy | `~/.workbuddy|codebuddy/projects/*/*.jsonl` | ✅ |
| OpenCode | `~/.local/share/opencode/opencode.db` | ✅ |
| ZCode | `~/.zcode/cli/db/db.sqlite` | ✅ |
| Antigravity | `~/.gemini/antigravity*/brain/` + `conversation_summaries.db` | ✅ |
| Gemini CLI | `~/.gemini/tmp/*/logs.json`、`history/` | ✅ |
| Qoder | `~/.qoder/projects/*/*.jsonl` | ✅ |
| OpenClaw | `~/.openclaw` 及各盘发现的 `agents/*/sessions`、`agent/openclaw-agent.sqlite`（含 `.deleted/.reset/cold` 归档） | ✅ |
| Cline / Roo Code | VS Code `globalStorage` 任务目录 | ✅ |
| Cursor | `~/.cursor` (state.vscdb) | 🧪 实验 |
| 任意 JSONL 目录 | `--path <目录>` | ✅ |
| **网页版 AI** | Chrome / Edge / Brave / Chromium / Firefox 历史库 | ✅ 默认开，`--no-browser` 关闭 |
| Windsurf (Cascade) | `~/.codeium/windsurf` | ⚠️ 只检测（protobuf/加密，暂无法解析） |
| Grok CLI | `~/.grok/sessions/` | ⚠️ 只检测（索引库无逐条时间戳） |
| Claude Desktop | 云端 | ⚠️ 只检测（本地无正文） |

网页版 AI 覆盖站点：ChatGPT、Claude、Gemini、AI Studio、DeepSeek、豆包、
Kimi、文心一言、通义、智谱清言、元宝、Perplexity、Poe、Grok、Copilot、
讯飞星火、秘塔、海螺、Mistral——在 `adapters/web_ai.py` 的 `AI_SITES`
里加一行即可扩展。

## 报告里有什么

- **被 AI 拽住的时长**（活跃时长，去掉超过 15 分钟的空窗）
- 你按下的**指令数**、敲的**字数**、AI 回你的字数与阅读时长估算
- **损耗信号**：催促 / 重复追问 / 纠错 / 情绪（加权算「损耗当量」）
- **平台分布**：哪个工具拽住你最多
- **网页版 AI**：每站点访问次数、活跃天数、24 小时分布、停留估算
- **数据来源总览**：每个工具读到多少、什么时间范围、为什么没数据
- 沉默黑洞、深夜时段、你说过不止一次的规则

## 隐私

- **全程本地**：不联网、不上传、不需要服务器或账号。
- **只读**：绝不写任何源日志文件；产物只进 `out/`（已被 gitignore）。
- **默认脱敏**：报告里的消息片段自动隐去用户名/数字/open_id/token
  （`--raw` 才保留原文，且会先警告）。
- **浏览器历史**：只取 URL 的 **host + 访问时间**——标题、路径、query
  从不读取；浏览器锁库时先复制副本到临时目录，用完即删。
- **OpenClaw 根的探测**：只做**有界目录名遍历**（各盘根起约 6 层、
  ~10 秒、跳过系统目录/软链/node_modules），只找 `agents/*/sessions`
  形状的目录——**从不读取无关文件内容**；`--no-deep-scan` 可关闭。
- **网页版访问 ≠ 指令**：访问统计单独成块，不混进消息指标。

## 进阶玩法

<details>
<summary>展开：分享卡 / 提示词 / 本地服务 / 趋势</summary>

| 命令 | 干嘛 |
|---|---|
| `python card_html.py --input out/selfreport-<label>.json --html-out out/card.html --png-out out/card.png` | 渲染 HTML 分享卡（10 主题 × 8 版式） |
| `python health_matters.py --no-image --json` | 底层指标 JSON（不出图，仍会写 `out/health-<label>.json`） |
| `python health_matters.py --period day` | PNG 卡片（需 `pip install .[image]`，即 Pillow；可选依赖也列在 `requirements.txt`） |
| `python promptkit.py --rank` | 看哪个生图模型适合画这份数据 |
| `python promptkit.py --render-mode image` | 已确认后：出 AI 生图提示词包 |
| `python server.py --port 8787` | 本地常驻 HTTP（127.0.0.1）渲染服务 |
| `python trend.py` | 多周期趋势 |
| `python keywords.py` | 常用语白名单统计 |

**出图铁律**：出正式分享图之前必须先与人确认方式（HTML 模板渲染 or
AI 生图）。`promptkit.py` 默认 `--render-mode ask`：交互询问/打印确认
提示后退出，绝不擅自选路、绝不自动调外部生图 API。设计细节见
[SPEC.md](SPEC.md)。

</details>

## 给 AI Agent

本仓库可被任何 AI Agent 直接驱动：统一入口协议在 [AGENTS.md](AGENTS.md)，
机器可读的入口清单在 [agent-manifest.json](agent-manifest.json)，
给 Claude Code 的一行协议在 [CLAUDE.md](CLAUDE.md)。
一句话：**`python report.py` 跑完，把 `out/selfreport-<label>.html`
的路径交给用户。**

## 贡献

- 新增一个平台适配器：照 [docs/adapter-protocol.md](docs/adapter-protocol.md)
  写一个新文件放进 `adapters/`，并在 `adapters/discover.py` 登记。
- 跑测试（全部为合成 fixture，不碰真实数据）：

  ```bash
  for t in tests/run_*.py; do PYTHONIOENCODING=utf-8 python "$t"; done
  ```

  Windows PowerShell：`Get-ChildItem tests\run_*.py | % { python $_.FullName }`

## License

MIT · 样式基座 Simple.css (MIT)
