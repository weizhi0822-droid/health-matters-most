# README.agent.md — 给 Agent 的极短版

只读 [`AGENTS.md`](AGENTS.md) 是完整协议。下面 3 条命令覆盖 95% 请求。

```bash
# ⓪ 首次运行/无参数：轻量清点本机有哪些数据源（不读正文、不出图）
python report.py

# ① 体检：本机有什么数据（只读，输出 JSON，exit=0 找到 / exit=1 没找到）
python report.py --doctor --json

# ② 出报告：显式选择来源+周期，HTML + JSON 落到 out/
python report.py --platform openclaw --agent main --period week --json

# ③ 唯一需要问用户的事：上面第①步 exit=1 时，
#    问「你的会话日志在哪个目录？」拿到答案后
python report.py --path <用户给的目录>
```

**四条铁律**（违反就会被拒）：

1. **本地只读**：不改源日志、不写进 `adapters/`、不联网、不上传。
2. **默认脱敏**：不要加 `--raw`，除非用户明确说要看原文并知情风险。
3. **失败给动作**：出错时把 stderr 第一行（`✗ ...`）原样给用户，
   附一个他能执行的下一步。不要静默、不要替他决定。
4. **出图先问人**：正式分享图（HTML 渲染或 AI 生图）必须先与用户确认；
   `promptkit.py` 默认 `--render-mode ask`，显式 `--render-mode image|html`
   才视为已选。未经确认不得自动调生图模型。

产物：`out/selfreport-<label>.html`（可双击开）+ `out/selfreport-<label>.json`。

需要更多控制（`--home` / `--platform` / `--agent` / `--date` / `--compare`）时
看 [`AGENTS.md`](AGENTS.md) §5。新增平台/改协议看 `docs/adapter-protocol.md`。
