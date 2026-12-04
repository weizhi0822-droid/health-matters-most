# 🧪 测试版说明（v0.2-test）

> 用于建仓库/发布前的自测。跑完这份清单即可。

## 0. 环境

- Python 3.9+，依赖：`pillow`
  ```bash
  pip install pillow
  ```
- 字体（Debian/Ubuntu）：`fonts-droid-fallback`（中文）+ `fonts-dejavu-core`（数字）
  - 默认路径：`/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf`、`.../dejavu/DejaVuSans-Bold.ttf`
  - 其它系统用 `--font` / `--font-lat` 指定。

## 1. 出图（程序化渲染 · 低保真占位）

```bash
python3 health_matters.py                     # 今天 · 日报
python3 health_matters.py --period week        # 本周
python3 health_matters.py --period month       # 本月
python3 health_matters.py --period year        # 今年
python3 health_matters.py --date 2026-10-08    # 指定锚点日期
python3 health_matters.py --no-image           # 只出 JSON
```
✅ 预期：`out/health-<label>.png` + `out/health-<label>.json`；stderr 有一行「低保真占位」提醒。

## 2. 生图提示词包（正式出图用）

```bash
python3 promptkit.py --period week --style A --model all
python3 promptkit.py --period day  --style C --model midjourney,ideogram
```
✅ 预期：`out/prompts/<label>-<style>.md` + 每个模型一个 `.txt`。

## 3. 口头禅统计

```bash
python3 keywords.py --date 2026-10-14
```

## 4. 跨框架聚合 + 趋势

```bash
python3 health_matters.py --platform all           # 跨框架合并（本机所有适配器）
python3 health_matters.py --platform claude-code,codex
python3 trend.py --period month                    # 每日/每月趋势柱状图
python3 keywords.py --period week                  # 口头禅 Top5 + 变迁
```
✅ 预期：无 Claude Code/Codex 等框架的机器上，`--platform all` 自动退化为仅 OpenClaw；卡片右上角打「使用平台」徽标。

## 5. 本地服务（v0.5 骨架）

```bash
python3 server.py --port 8787 &
python3 health_matters.py --period day --json > /tmp/m.json   # 先生成指标 JSON
curl -sS -X POST localhost:8787/render?style=A -H 'Content-Type: application/json' -d @/tmp/m.json -o /tmp/card.png
curl -sS -X POST localhost:8787/leaderboard -H 'Content-Type: application/json' \
  -d '{"consent":true,"nick":"我","period":"day","human":{"count":3,"longest_min":9,"latest_time":"2026-10-14T18:20:00+08:00"}}'
curl -sS localhost:8787/leaderboard
```
✅ 预期：`/render` 回 PNG；未带 `consent:true` 回 403；超限回 429。

## 检查清单

- [ ] 四个 `--period` 都能出图、不报错
- [ ] 卡片下方四个小方框的数字**不溢出**（尤其 5–6 位数）
- [ ] 头条「活跃时长」≤ 在线跨度，且不留单调递增异常值（年卡不再上万小时）
- [ ] `--json` / `--no-image` 正常
- [ ] `promptkit` 覆盖 13 个模型，各模型语法正确（MJ 有参数、SD 有负向、中文模型是中文）
- [ ] `--platform all` 在无其它框架时不报错；有框架时能混入记录
- [ ] `trend.py` 长周期（年）自动按月聚合，柱/标签不重叠
- [ ] `server.py`：`/render` 出图、`/prompts` 出词、`/leaderboard` 三奖正确、未同意 403、超限 429
- [ ] 生成的图**能被识别为「占位」**——README/SPEC/代码三处都写了「先确认生图模型」

## 已知限制 / 待办

- 程序化渲染**颜值低**，仅占位；正式图请走生图模型（见 README「出图前置」）。
- 周期头条「活跃时长」按**连续工作块**口径（间隔 >15min 切块），零星单发消息贡献≈0，数值会偏保守（有意为之：不把空窗算成"被拽住"）。
- 跨框架适配器：OpenClaw ✅ / Claude Code ✅实验 / Codex ✅实验 / Gemini CLI ✅实验；**Cursor 未支持**（聊天在 sqlite）。字段随各家版本可能变，按实际记录微调。
- 关键词短词词边界（`上` 误匹配 `上午`）待修。

## 回归用例：系统注入文本必须被过滤（2026-10-21）

**症状**：月报里出现大量「催促 / 重复追问 / 纠错」信号，证据片段全是
`[Subagent Context] You are running as a subagent (depth 1/1)...`，
损耗占比虚高到 15.8%。

**根因**：`_is_system()`（`health_matters.py`）与 `is_system()`（`adapters/base.py`）
只过滤 `[OpenClaw` / `<<<BEGIN_OPENCLAW_INTERNAL_CONTEXT>>>` / `heartbeat poll`，
漏掉了子 Agent 派发时注入的 `[Subagent Context]` / `[Subagent Task]` 等文本。
这些消息在 jsonl 里 `role=user`，但它们不是人敲的字。

**影响量级**：单月 session 里这类行有 3258 条；修复后本月用户消息 95→89，
敲字 50551→42398，损耗信号 15→1 条，损耗占比 15.8%→1.1%。

**修复**：两处统一引入 `_SYSTEM_PREFIXES` / `SYSTEM_PREFIXES` 元组。

**回归断言**：构造一条 `role=user` 且 text 以 `[Subagent Context]` 开头的记录，
跑 `load_records()` 后该条必须不存在；`report.py --period month` 的
`signals` 里不得出现该文本。
