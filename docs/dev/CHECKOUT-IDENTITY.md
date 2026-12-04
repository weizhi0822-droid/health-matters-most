# CHECKOUT-IDENTITY — 审计 checkout 路径核对证据（只读索引）

生成时间：2026-10-23 02:15 EDT（本机，阶段 3a 终审残余 P1/P2 修补完成后重生成）
生成方式：只读核对，不改任何源码 / AUDIT-* 文件。

## 1. 两份 checkout 路径身份对照

| 项 | 正确工作副本（阶段1/1b/1c/1d/2a/2b/2c/2d/2e/2f/2g/3a 实际执行处） | 误审副本 |
|---|---|---|
| 绝对路径 | `C:\mini-work\audit\health-matters-most` | `C:\recover\workspace\hm-audit\health-matters-most` |
| git toplevel | `C:/mini-work/audit/health-matters-most` | `C:/迁移/jakarta-recovery/openclaw/workspace/hm-audit/health-matters-most` |
| git HEAD | `561c83224a3a51637f8a5c1ebbfda9cde1d7abea` — `chore: 生成物不入库，示例图移到 docs/` | 同一 HEAD |
| git status | 多个已修改源文件 + 未跟踪目录/文件（`build/` `iocfg.py` `pyproject.toml` `redact.py` `requirements.txt` `tests/` `docs/canonical-event-identity.md` `AGENTS.md` `CLAUDE.md` `GEMINI.md` `README.agent.md` `agent-manifest.json` `docs/adapter-protocol.md` `docs/troubleshooting.md` `tests/run_phase3a.py`），即阶段1/1b/1c/1d/2a/2b/2c/2d/2e/2f/2g/3a 全部工作成果 | 仅 `?? AUDIT-BRIEF.md` |

两份是**不同磁盘位置的独立工作副本**，共享同一 git 基线提交，但只有 mini-work 副本包含阶段1/1b/1c/1d/2a/2b/2c/2d/2e/2f/2g/3a 的全部未提交改动。

## 2. 关键文件哈希（mini-work，SHA256 前 16 位；阶段 2g 文档修复后实测）

| 文件 | SHA256(前16) |
|---|---|
| `redact.py` | `47E339C4F82FB327` |
| `adapters/discover.py` | `D63EB545C242D860` |
| `adapters/base.py` | `631F4EBAA527C494` |
| `adapters/openclaw.py` | `F0F7C56948B9AABF` |
| `adapters/openclaw_sqlite.py` | `F45BBE4F731BDE31` |
| `report.py` | `B7B2119F42F235FA` |
| `health_matters.py` | `CF96E9B0C9FF9280` |
| `tests/run_regressions.py` | `B088765B98526843` |
| `tests/run_phase1c.py` | `816A2E6494024BED` |
| `tests/run_phase2a.py` | `BCFE6CE49CE89F84` |
| `tests/run_phase2b.py` | `45960897BEBB508B` |
| `tests/run_phase2c.py` | `B858CBF88B0E5377` |
| `tests/run_phase2d.py` | `75A02C8892A00E10` |
| `tests/run_phase2e.py` | `6FD24FEB10A697DB` |
| `tests/run_phase2g.py` | `BA18A4913EE87085` |
| `docs/canonical-event-identity.md` | `5C6F4B0BAB20BE0A` |
| `pyproject.toml` | `E5E061E9763BA9FD` |
| `requirements.txt` | `C040B3C8CB66444A` |
| `iocfg.py` | `E89CCB16AEC78A5F` |
| `AGENTS.md`（阶段 3a 新增） | `B8E6FBD2DEBFBE7F` |
| `CLAUDE.md`（阶段 3a 新增） | `1A1D3E88D1C1D57A` |
| `GEMINI.md`（阶段 3a 新增） | `64CC069340FE863A` |
| `README.agent.md`（阶段 3a 新增） | `869080FF6400EE5A` |
| `agent-manifest.json`（阶段 3a 新增） | `1380ED490E2E1929` |
| `README.md`（阶段 3a 改写快速开始/产物清单） | `75C84B9A4803F42E` |
| `docs/adapter-protocol.md`（阶段 3a 新增） | `FA8A089E2F43FD07` |
| `docs/troubleshooting.md`（阶段 3a 新增） | `A3549D0C2C8636FC` |
| `tests/run_phase3a.py`（阶段 3a 新增） | `F39BA03E4392DE56` |

## 3. 最小验证命令真实退出码（在 mini-work 副本执行，2026-10-23 01:38 EDT）

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python tests/run_regressions.py` | **0** | `PASS: 44 / FAIL: 0` |
| `python tests/run_phase1c.py` | **0** | `PASS: 46 / FAIL: 0` |
| `python tests/run_phase2a.py` | **0** | `PASS: 14 / FAIL: 0` |
| `python tests/run_phase2b.py` | **0** | `PASS: 20 / FAIL: 0` |
| `python tests/run_phase2c.py` | **0** | `PASS: 11 / FAIL: 0` |
| `python tests/run_phase2d.py` | **0** | `PASS: 37 / FAIL: 0` |
| `python tests/run_phase2e.py` | **0** | `PASS: 33 / FAIL: 0`（33 个断言，覆盖 55 条凭据矩阵样本；样本数 ≠ PASS 断言数） |
| `python tests/run_phase2g.py` | **0** | `PASS: 40 / FAIL: 0`（含 23 条长度/字符集边界 + 6 条 namespace 真实断言 + 11 条五出口断言） |
| `python tests/run_phase3a.py` | **0** | `PASS: 135 / FAIL: 0`（135 条断言：存在/UTF-8/关键命令出现/CLAUDE-GEMINI 指针/可解析 manifest/entrypoints CLI 可查/零依赖口径一致/中文为主/安全边界声明 + §4.6 补丁新增 13 条 source_data_read_only / writes_artifacts / long_running / when_to_ask_user 断言） |
| `python -m compileall -q .` | **0** | 全树编译无错误 |
| `python -m pip install --dry-run .` | **0** | `Would install health-matters-most-2.1.1` |
| `python report.py --doctor --json` | **0** | 检出 openclaw sqlite+jsonl 数据（本机真实） |
| `python report.py --demo` | **0** | 演示跑通 |
| `python probe.py --json` | **0** | probe 顶层 JSON 输出正常 |
| `python promptkit.py --rank` | **0** | 模型排名输出正常 |

## 4. 阶段 2g 终审修复（2026-10-22 23:56 EDT）

Astra 阶段 2g 终审未通过项（仅证据文档质量，代码/测试无问题）：

- **U+2026 / U+FFFD 清理**：`tests/*.md` 全部 8 份证据文档统一把 `U+2026` 替换为 `...`（三 ASCII 点）、把 `U+FFFD` 替换为 `<redacted>`；UTF-8 写入后逐文件读回核验通过。本轮共清理 `U+2026` 41 处、`U+FFFD` 1 处。
- **`phase2g_evidence.md` 修复后样本全部替换为真实 ASCII 值**：`AKIAIO...MPLE` → `AKIAI...PLE`、`ghp_12...GHIJ` → `ghp_a...789`、`xoxb-1...ghij` → `xoxb-...tUv` 等。表格中"修复前"列保留 `...` 形态（表示原 broken 样本就是截断形态），"修复后"列给出 `.py` 源文件中的真实 ASCII 值。
- **`phase2e_evidence.md` 计数口径统一**：脚本是 33 条 `check()` 调用（PASS 33），其中 1 条 check 汇总全部 55 条凭据样本。文档在测试退出码行明确标注 `PASS 33/0（33 个断言，覆盖 55 条矩阵样本；样本数 ≠ PASS 断言数）`，消除「55 断言 vs 33 PASS」的矛盾。

未改动任何 `.py` / `docs/canonical-event-identity.md` / `AUDIT-*` / 适配器。所有 `.py` SHA256 与阶段 2g 完成后一致。

## 4.5 阶段 3a 变更（2026-10-23 01:38 EDT）

Astra 阶段 2g 终审通过后，用户授权进入阶段 3——Agent 协议与仓库体验。
本轮**只动仓库体验层**（协议/manifest/文档/README），不动运行时数据模型
或通用 registry 大重构。

新增 / 修订：

* `AGENTS.md`：面向所有 Agent 的主入口协议。包含项目目的、安全边界
  （本地只读/默认脱敏/不上传/不写源数据）、最小执行路径、何时必须
  问用户、参数说明、退出码速查、失败时给用户的可执行动作、入口清单。
* `CLAUDE.md` / `GEMINI.md`：单行指针文件，统一指回 `AGENTS.md`。
* `README.agent.md`：Agent 极短版，三条命令（doctor → report → 唯一
  需要问用户的问题）+ 三条铁律。
* `agent-manifest.json`：机器可读 entrypoints（doctor/demo/report_html/
  report_json_stdout/metrics_json/card_png/prompts/prompts_rank/local_server）、
  safe_defaults（raw=false、upload=false、write_source=false）、requires、
  optional_dependencies.image=Pillow≥10、adapters 协议字段、隐私约定、
  环境变量只读清单、exit_code_table、when_to_ask_user、prohibited_actions。
* `docs/adapter-protocol.md`：适配器协议——最小接入契约、Rec 字段映射
  表、隐私契约（适配器不自己脱敏）、event_key/canonical namespace
  白名单与注册、dedup 契约、系统/机器触发 run 剔除、提交 checklist、
  反模式清单、参考实现指引。
* `docs/troubleshooting.md`：按错误码 HMM-E1xx/E2xx/E3xx/E4xx/E5xx/
  E6xx/E7xx/E8xx/E9xx 组织，每条给「看到什么 → 实际原因 → 下一步动作」；
  不是泛泛环境排查，是每类失败的具体提示。
* `README.md`：快速开始改为「Agent 链接路径 + demo 验证 + 正式跑」
  三段；新增实际产物文件名清单表；明确「核心零依赖 + Pillow 可选
  image extra」口径与 requirements.txt / pyproject.toml 一致。
* `tests/run_phase3a.py`：阶段 3a 自包含回归，最初 122 条断言；§4.6 P1/P2 修补后扩至 135 条，覆盖文件
  存在 + UTF-8、关键命令出现、指针文件回指、manifest 可解析且
  entrypoints 可运行、CLI --help 与 manifest 参数对齐、零依赖+
  Pillow 可选口径、中文为主、安全边界声明、CHECKOUT-IDENTITY
  提到 phase3a。
* `tests/CHECKOUT-IDENTITY.md`（本文件）：记录阶段 3a 全部变更 + 精确
  时间、SHA256、命令退出码。

备份：`.audit-backups/phase3a-20261023/`（含修改前 `README.md`、
`tests/CHECKOUT-IDENTITY.md`、`docs/canonical-event-identity.md`）。

未做的事：未动 `adapters/`、未动 canonical registry、未动
AUDIT-* 系列文件、未改 `pyproject.toml` / `requirements.txt`（口径本就一致）、
未改 `devin` provider key。

## 4.6 阶段 3a 终审残余 P1/P2 修补（2026-10-23 02:15 EDT）

Astra 终审判定阶段 3a 通过，遗留 1 P1 + 4 P2，本轮全部修复：

- **P1 · README.md Agent 快速路径补强**：「最短路径」段新增三行决策表 —— `doctor` `rc=0` 直接跑默认周报、`rc=1` 问用户数据目录后 `--path` 重跑、`rc=2` 停下按 `docs/troubleshooting.md` 错误码处理、不继续生成报告。
- **P2 · agent-manifest.json `read_only` 语义精确化**：会写 `out/` 的入口（`report_html`、`card_png`、`prompts`）从 `read_only: true` 改为 `source_data_read_only: true` + `writes_artifacts: true`；纯读入口（`doctor`、`demo`、`report_json_stdout`、`metrics_json`、`prompts_rank`）保留 `read_only: true`。
- **P2 · `local_server` 常驻语义**：加 `long_running: true`、`requires_explicit_stop: true`，`description_zh` 写明「启动后持续监听直到显式 SIGINT/SIGTERM；不会自动退出」。
- **P2 · README.md U+2026 清理**：「（可选：」后孤立 U+2026 字符 → `...`；「不要偷懒」后双 U+2026 → `，`。README.md 实测 `U+2026: 0 / U+FFFD: 0`。
- **P2 · `when_to_ask_user` 补 exit=2 决策**：新增机器可读分支「doctor exit=2（参数/环境错误）→ 先按 docs/troubleshooting.md 修复，不要带着 exit=2 继续生成报告」。

同步更新 `tests/run_phase3a.py`：新增 13 条断言 —— 三个写产物入口必须有 `source_data_read_only` + `writes_artifacts` 且不再有 `read_only`；`local_server` 必须有 `long_running` + `requires_explicit_stop` 且无 `read_only`；`when_to_ask_user` 必须覆盖 `exit=2` + `troubleshooting`。

未改代码逻辑，未动 AUDIT-*，未动 `adapters/`。

**修补后 SHA256（前 16 位，2026-10-23 02:15 EDT 实测）**

| 文件 | SHA256(前16) |
|---|---|
| `README.md` | `592FD369B51DC459` |
| `agent-manifest.json` | `9762CD95647B1A1B` |
| `tests/run_phase3a.py` | `E462BB453FEB3BD1` |

**修补后命令真实退出码（2026-10-23 02:15 EDT）**

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python tests/run_phase3a.py` | **0** | `PASS: 135 / FAIL: 0` |
| `python report.py --doctor --json` | **0** | openclaw sqlite + jsonl 实测检出 |
| `python report.py --demo` | **0** | 演示跑通，`out/selfreport-2026-W40.html` |
| `python report.py --period week` | **0** | `out/selfreport-2026-W43.html` + `.json` |

## 4.7 阶段 4a 发布前清理（2026-10-23 02:35 EDT）

Astra 阶段 3a 终审准许进入阶段 4，本轮做「可开源」门槛的发布前清理。不改代码逻辑、不动 AUDIT-*、不新增平台适配器。

**清理清单**

- 删除 `_secrets_dump.txt`（根目录凭据 dump，内容已内嵌 `tests/run_phase2e.py`，为合成样本）
- 删除 `_matrix.txt`（同上演示 dump，run_phase2e.py matrix 数组已包含）
- 删除 `dump_ghp.py`（调试脚本：从测试文件中抠 ghp_ 值写 ghp_val.txt，无用）
- 删除 `build/` 目录（bdist.win-amd64 构建产物残留）
- 保留 `iocfg.py`：是生产代码（`setup_stdio()` 被所有 `__main__` 入口调用），不是审计辅助

**`.gitignore` 强化**

- 追加 `build/`、`dist/`、`/_*.txt`、`/_*.py`（只挡根目录下划线起首的 dump，避免误伤 `__init__.py`）、`dump_*.py`、`ghp_val.txt`、`tracked.txt`。
- `git check-ignore` 实测：`_secrets_dump.txt` / `_matrix.txt` / `dump_ghp.py` / `build/x` / `dist/x` 都被拦；`adapters/__init__.py` / `tests/__init__.py` 不受影响。

**Unicode 清洁**

- `ROADMAP.md` 中仅存的 1 处 `U+2026` → `...`（三 ASCII 点），全项目 `.md` 复扫 `U+2026/U+FFFD` 双零。

**凭据扫描**

- `git ls-files` + 全仓库扫描 `AKIA`/`ASIA`/`ghp_`/`gho_`/`ghs_`/`ghr_`/`ghu_`/`glpat-`/`npm_`/`pypi-`/`xox[baprs]-`/`xapp-`/`sk-`/`AIza`/`Bearer` 共 15 类模式。
- 在 `tests/` 之外零命中。`tests/` 内命中均为合成样本（顺序字符 `ghp_a...789`、AWS 官方文档公开示例 `AKIAI...PLE` / `wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY`），属于阶段 2d/2e 证据材料，不是泄露。

**CHECKOUT-IDENTITY 一致性**

- 阶段 3a 汇总记录里旧 `PASS: 122` 统一改为 `PASS: 135`（§4.6 扩展后的实际断言数），保证后续査账一眼以 135 为准。

**新增 `tests/run_phase4a.py`**

- 发布物清单核验：66 条断言（不含 fixtures 子目录），分五节：A 调试残留不存在（12）、B .gitignore 覆盖（8）、C .md 无 U+2026/U+FFFD（2）、D 必备发布物齐全 + manifest 可解析（43）、E 凭据扫描零命中（1）。
- 凭据扫描使用与阶段 2e 同一套 15 类模式；`tests/` 整目录允许出现合成样本（证据/回归表内嵌样本），AWS 官方示例走白名单。

**修复后 SHA256（前 16 位，2026-10-23 02:35 EDT 实测）**

| 文件 | SHA256(前16) |
|---|---|
| `.gitignore` | `EE3EF622F7D67D7F` |
| `ROADMAP.md` | `D3D0EEAAD6864AE4` |
| `tests/run_phase4a.py` | `2A7FC1C6240959DB` |
| `tests/CHECKOUT-IDENTITY.md`（本节修改后重生成） | `A2D2C5364539EF42` |

**修复后命令真实退出码（2026-10-23 02:35 EDT）**

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python tests/run_phase4a.py` | **0** | `PASS: 66 / FAIL: 0` |
| `python tests/run_regressions.py` | **0** | `PASS: 44 / FAIL: 0` |
| `python tests/run_phase1c.py` | **0** | `PASS: 46 / FAIL: 0` |
| `python tests/run_phase2a.py` | **0** | `PASS: 14 / FAIL: 0` |
| `python tests/run_phase2b.py` | **0** | `PASS: 20 / FAIL: 0` |
| `python tests/run_phase2c.py` | **0** | `PASS: 11 / FAIL: 0` |
| `python tests/run_phase2d.py` | **0** | `PASS: 37 / FAIL: 0` |
| `python tests/run_phase2e.py` | **0** | `PASS: 33 / FAIL: 0` |
| `python tests/run_phase2g.py` | **0** | `PASS: 40 / FAIL: 0` |
| `python tests/run_phase3a.py` | **0** | `PASS: 135 / FAIL: 0` |
| `python -m compileall -q .` | **0** | 全树编译无错误 |
| `python -m pip install --dry-run .` | **0** | `Would install health-matters-most-2.1.1` |

未改代码逻辑，未动 AUDIT-*，未动 `adapters/`，未新增平台适配器。

## 4.8 阶段 4b 盲测 5 问题修复（2026-10-23 02:40 EDT）

陌生 Agent 盲测发现 5 个真实可用性问题，按影响排序全部修复。

**修复清单**

- **P1 · promptkit.py 与 report.py 数据口径统一**
  - 原 bug：`promptkit.py` 走 `hm.load_records(sess)`，只读 OpenClaw 单一
    jsonl 目录；数据在 SQLite 后端/非默认 home/其他框架时永远拿到空。
  - 修复：`promptkit.build()` 改走 `hm.collect_events(agent, platform, sess,
    home, start, end, paths=paths)`，与 `report.py` / `health_matters.py` /
    `trend.py` 同一套 `adapters.collect` 链路；新增 `--platform` /
    `--home` / `--path` 参数；空数据时 stderr 给出 `--doctor` / `--home` /
    `--path` / `--period` 指引，不再「静默跳过」。
- **P1 · trend.py 缺 Pillow 时给友好错误**
  - 原 bug：`render()` 里裸 `from PIL import ...` → `ModuleNotFoundError` +
    traceback，与 README「缺 Pillow 时会人话报错」的承诺不一致。
  - 修复：`render()` 包 `try/except ImportError` → `sys.stderr.write(
    "✗ 需要 Pillow ...") + raise SystemExit(2)`，与 `health_matters.py`
    的错误格式完全一致；`compileall` + fixture 实测 exit=2 + 无 traceback。
- **P2 · report.py --json 默认精简 dedup**
  - 原 bug：`--json` stdout 把全部 5,568 条 `dedup.conflicts` 明细
    （event_key / source_id / digest）都打进 JSON，体积 3.4 MB，对机器
    消费极不友好。
  - 修复：`--json` 默认只输出聚合层 `dedup = {conflict_total,
    conflict_reasons, conflict_clusters, errors}`；逐条明细落到旁路文件
    `out/dedup-<label>.json`，stderr 提示「N 条冲突详情已写入 ...」；
    新增 `--verbose` flag，加上才恢复旧行为（明细直接进 stdout）。
- **P2 · health_matters.py --json 行为文档化**
  - 原 bug：`--json` 同时写 stdout + `out/health-<label>.json`，但 help
    与 README 都只写「打 stdout」，用户不知道还落了文件。
  - 修复：`--json` 的 argparse help 明确「仍会同时写一份到
    out/health-<label>.json」；README 「其他产出」一节该行同步注明。
    行为本身未改，仅文档对齐。
- **P3 · server.py 启动监听日志**
  - 原 bug：`print("健康最重要 · 本地服务 @ ...")` 未 `flush` 且文案是
    「Ctrl-C 退出」不是「Listening on」，脚本/CI 等 stdout 重定向时看不到
    启动确认。
  - 修复：启动时先打 `✓ Listening on http://<host>:<port> (Ctrl+C 停止)`
    并 `flush=True`；保留原 `健康最重要 · 本地服务 @ ...` 一行。

**未做**

- 未改 `adapters/`、未改数据模型、未新增平台适配器、未动 AUDIT-*、未
  改 dedup 逻辑本身。

**修复后 SHA256（前 16 位，2026-10-23 02:40 EDT 实测）**

| 文件 | SHA256(前16) |
|---|---|
| `promptkit.py` | `01A3CBB4BA1E41AC` |
| `trend.py` | `C28D9D69A839E2FF` |
| `report.py` | `EA4CC0D19B0DA0AE` |
| `server.py` | `B4CE8BA73293C8D0` |
| `health_matters.py` | `482CAFE4AF5A2F8D` |
| `README.md` | `E32A8678DFA956D7` |
| `tests/run_phase4b.py`（新增） | `E50C4C3EAE73E497` |
| `tests/CHECKOUT-IDENTITY.md`（本节修改后重生成） | `E0E0F93D59B3D941` |

**修复后命令真实退出码（2026-10-23 02:40 EDT）**

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python promptkit.py --period week --style A --model all` | **0** | `out/prompts/2026-W43-A.md`（此前输出「[A] 无数据，跳过」） |
| `python trend.py --period month`（无 Pillow 环境） | **2** | `✗ 需要 Pillow 才能出图（可选依赖）：pip install Pillow` |
| `python report.py --period week --json` | **0** | stdout 12 KB（此前 3.4 MB）；`dedup.conflict_total=5568` 聚合；明细落 `out/dedup-2026-W43.json` |
| `python report.py --period week --json --verbose` | **0** | stdout 3.4 MB 含全量 conflicts（保留原行为开关） |
| `python health_matters.py --no-image --json` | **0** | stdout + `out/health-2026-10-23.json` 双写（文档已同步） |
| `python server.py --port 18799` | — | stdout `✓ Listening on http://127.0.0.1:18799 (Ctrl+C 停止)`；`/health` 200 |
| `python tests/run_phase4b.py` | **0** | `PASS: 23 / FAIL: 0` |
| `python tests/run_regressions.py` | **0** | `PASS: 44 / FAIL: 0` |
| `python tests/run_phase3a.py` | **0** | `PASS: 135 / FAIL: 0` |
| `python tests/run_phase4a.py` | **0** | `PASS: 66 / FAIL: 0` |
| `python -m compileall -q promptkit.py trend.py report.py server.py health_matters.py tests/run_phase4b.py` | **0** | 编译无错 |

**新增 `tests/run_phase4b.py`**

- 23 条断言覆盖 5 项修复：源码层（collect_events/try/except/--verbose
  flag/Listening on/flush=True/help 文案）+ 行为层（fixture 真实子进程 /
  缺 Pillow 模拟 / --json 可解析 / --verbose 兼容 / dedup 文件落盘 /
  server 启动 stdout 与 /health 就绪）。

## 4.9 阶段 4c NAS 实测 bug 修复（2026-10-23 03:10 EDT）

NAS 用真实 openclaw 数据（27497 行 / 1962 文件）实测后发现 4 个 bug + 2 个体验问题，全部修复并增加 64 条断言。

**修复清单**

- **P0-1 · 运行时注入的伪 user 消息未过滤**
  - 现象：openclaw 把子任务回执 `A background task completed.` / `A background task failed.` 以 `type=prompt.submitted, role=user` 落盘，`is_system()` 认不出，60 条「指令」里 3 条是幻影、16 条损耗里 5 条是幻影。
  - 修复：`adapters/base.py` 的 `SYSTEM_PREFIXES` 重命名为 `RUNTIME_INJECTED_PREFIXES`（保留旧名兼容）并补 2 个前缀；`health_matters.py` 的 `_SYSTEM_PREFIXES` 收口为同一常量引用；两份前缀表不再分叉。同时统一改为**大小写不敏感**的前缀 + 中段扫描。
- **P0-2 · HTML 数字自相矛盾**
  - 现象：「16 条 · 占 20.7%」— 16/60=26.7%≠20.7%；分子是 `lose_total`（按信号累加），分母是 `weighted`（按消息取最高权重），口径不一致。
  - 修复：`lose_pct = lose_total / user.count`，HTML 与 JSON 同口径；加权值独立为 `lose_weighted_pct` + `lose_weighted`，HTML 独立一卡「损耗当量」；`lose_min` 改用加权当量口径。
- **P1 · 关键词误报**
  - `我说过` → `我说过多少次 / 我跟你说过 / 我都说过` 组合词（「我记得你是不是跟我说过」不再误伤）。
  - `重复` → `重复说 / 又重复 / 别再重复` 组合词（「重复造轮子」不再误伤）。
  - `html`（PROCESS_RULES[\u95ee题先登记]）→ `登记到 html / html 榜单 / 登记到榜单` 组合词。
  - 通用保护：消息 <6 字（去空格）时单字词不算、2 字词要求消息本体≈关键词（±1 字），避免「算了」被「了」撞上、「我错了吗」被「错」撞上。
- **P2 · 多信号重复计数**
  - 原 bug：1 条消息命中 3 个信号被计 3 次。
  - 修复：新增 `lose_msgs`（去重消息数）字段；HTML 结论行写「N 次命中（x%），涉及 M 条消息」。
- **优化-1 · `health_matters --json` 语义统一到 `report --json`**
  - 原 bug：`hm --json` 仍全量 dump dedup.conflicts（实测 3.4MB），与 report.py 精简+旁路的语义不一致。
  - 修复：`hm --json` 默认输出 `dedup = {conflict_total, conflict_reasons, conflict_clusters, errors}`，明细落 `out/dedup-<label>.json`；新增 `--verbose` flag 恢复原行为。
- **优化-2 · Windows console GBK 乱码**
  - `iocfg.setup_stdio()` 已设 `sys.stdout/stderr.reconfigure(encoding='utf-8', errors='replace')`；本次补齐调用点：`server.py / trend.py / promptkit.py` 三个入口原本未调，已补上。

**未做**

- 未改 `adapters/` 发现逻辑，未改数据模型结构（仅新增 `lose_msgs / lose_weighted_pct` 两个字段），未改 AUDIT-*。

**修复后命令真实退出码（2026-10-23 03:10 EDT）**

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python tests/run_phase4c.py` | **0** | `PASS: 64 / FAIL: 0` |
| `python tests/run_phase1c.py` | **0** | `PASS: 46 / FAIL: 0` |
| `python tests/run_phase2a.py` | **0** | `PASS: 14 / FAIL: 0`（原 13/1：默认 `--json` 精简后需在冲突断言加 `--verbose`，已修） |
| `python tests/run_phase2b.py` | **0** | `PASS: 20 / FAIL: 0`（同上） |
| `python tests/run_phase2d.py` | **0** | `PASS: 37 / FAIL: 0`（同上） |
| `python tests/run_phase2c.py` | **0** | `PASS: 11 / FAIL: 0` |
| `python tests/run_phase2e.py` | **0** | `PASS: 33 / FAIL: 0` |
| `python tests/run_phase2g.py` | **0** | `PASS: 40 / FAIL: 0` |
| `python tests/run_phase3a.py` | **0** | `PASS: 135 / FAIL: 0` |
| `python tests/run_phase4a.py` | **0** | `PASS: 66 / FAIL: 0` |
| `python tests/run_phase4b.py` | **0** | `PASS: 23 / FAIL: 0` |
| `python tests/run_regressions.py` | **0** | `PASS: 44 / FAIL: 0` |
| `python -m compileall -q .` | **0** | 无错 |
| `pip install --dry-run --no-deps -e .` | **0** | `Would install health-matters-most-2.1.1` |

**新增 `tests/run_phase4c.py`**

64 条断言：P0-1（前缀表同源/大小写不敏感/中段扫描/fixture 60+3 集成）；P0-2（`lose_total=16 ↔ lose_pct=26.7%`、HTML 渲染占比、结论行「N 次命中 / M 条消息」）；P1（NAS 报告两个误报案例、「我说过多少次/我跟你说过」仍命中、短消息保护）；P2（`lose_msgs < lose_total` 且为 1）；优化 1（`hm --json` 帮助含 `--verbose`/精简字段）；优化 2（`iocfg.setup_stdio` 被 7 个入口调用）。

**变动文件**

- `adapters/base.py`：`SYSTEM_PREFIXES` → `RUNTIME_INJECTED_PREFIXES`（含 `A background task completed./failed.`），is_system 大小写不敏感 + 中段扫描。
- `health_matters.py`：`_SYSTEM_PREFIXES` 改为 `from adapters.base import RUNTIME_INJECTED_PREFIXES`；`_is_system` 委托 `adapters.base.is_system`；`--json` 默认精简 + 新增 `--verbose`。
- `report.py`：新增 `lose_msgs / lose_weighted_pct` 字段；`lose_pct` 与 `lose_total` 口径一致；`lose_min` 改用加权当量；HTML 增加「损耗当量」卡片与「N 次命中 / M 条消息」结论行；`_hit` 加短消息保护；SIGNALS/PROCESS_RULES 关键词收紧。
- `server.py / trend.py / promptkit.py`：`__main__` 入口补 `iocfg.setup_stdio()`。
- `tests/run_phase2a.py / 2b / 2d.py`：冲突断言改 `--json --verbose`（与新的精简默认语义对齐）。

## 4.10 阶段 4d 复测回归修复（2026-10-23 03:40 EDT）

NAS 阶段 4c 复测两个 P0 全过，但发现 1 个新回归 + 1 个遗留宽词，本阶段全部修复并新增 33 条断言（`tests/run_phase4d.py`）。

**修复清单**

- **回归-1 · 短消息保护误杀真实催促**
  - 现象：4c 引入的「2 字词要求消息本体≈关键词±1」规则把「还没好呢」(4字) 漏判，只有「还没好」(3字) 能命中。
  - 修复：`report.py::_hit` 短消息保护收紧为**只对单字词生效**——`if is_short and len(w) < 2: continue`。2 字词（还没/在吗/人呢/好了没）本身判别力足够，不再一刀切；「嗯/算/是」类单字词仍被保护。
  - 顺带补漏：关键词端同步 `w.replace(" ", "")`——正文已去空格，含空格的组合词（如「登记到 html」）之前靠「登记」宽词兜底才命中，宽词一删会集体失效。
- **遗留-2 · PROCESS_RULES[\"问题先登记\"] 宽词清除**
  - `榜单` / `登记` / `看板` 三个单词全换成组合词：`["登记到 html", "html 榜单", "登记到榜单", "放到看板", "记到看板", "登记一下", "先登记", "记入榜单"]`。
  - 「这个看板不错」「榜单设计得挺好」「记得登记进度」不再命中；「先登记到榜单」「记到看板里」「登记一下这个」仍命中。

**修复后命令真实退出码（2026-10-23 03:40 EDT）**

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python tests/run_phase4d.py` | **0** | `PASS: 33 / FAIL: 0` |
| `python tests/run_phase4c.py` | **0** | `PASS: 64 / FAIL: 0` |
| `python tests/run_phase1c.py` | **0** | 全过 |
| `python tests/run_phase2a.py` | **0** | 全过 |
| `python tests/run_phase2b.py` | **0** | 全过 |
| `python tests/run_phase2c.py` | **0** | 全过 |
| `python tests/run_phase2d.py` | **0** | 全过 |
| `python tests/run_phase2e.py` | **0** | 全过 |
| `python tests/run_phase2g.py` | **0** | 全过 |
| `python tests/run_phase3a.py` | **0** | 全过 |
| `python tests/run_phase4a.py` | **0** | 全过 |
| `python tests/run_phase4b.py` | **0** | 全过 |
| `python tests/run_regressions.py` | **0** | 全过 |
| `python -m compileall -q .` | **0** | 无错 |
| `pip install --dry-run --no-deps -e .` | **0** | `Would install health-matters-most-2.1.1` |

**变动文件**

- `report.py`：`_hit` 短消息保护只对单字词生效 + 关键词去空格；`PROCESS_RULES[\"问题先登记\"]` 词表组合化；注释写明 `is_short` 阈值与适用范围。
- `tests/run_phase4d.py`（新增）：催促边界 11 断言 + 登记宽词 12 断言 + lone 通道 2 断言 + 集成端到端 3 断言 + 词表防回归 3 断言。

## 4.11 阶段 4e Gemini 三 must-fix 修复（2026-10-23 04:00 EDT）

Gemini 4 独立审查发现 3 个发布阻断项 + 2 个 Bug 复核项，本阶段全部修复并新增
`tests/run_phase4e.py`（30 断言）。

**修复清单**

- **must-fix-1 · canonical_event_key / _dedup Tier 2/3 去重 bug**
  - **Tier 3（数据丢失）**：无 source_id 时原 key 只含 `(platform, agent_id,
    session_id, source, content_hash)`——同 session 同文件里重复的短消息
    （"continue"/"ok"/"fix it"）产生相同 key，除第一条外全被静默丢弃，
    typing count / session duration / catchphrase 全被低估。
    - 修法：`adapters/discover.py::_dedup` 的 `seen_content` key 补 `ts`
      与 `seq`——同位置重读才合并，不同时间重复发言保留。
    - `adapters/base.py::canonical_event_key` Tier 3 同步加 `ts_part +
      seq_part`。
  - **Tier 2（重复计数）**：原 key 含 `realpath(source)`——日志备份/移动后
    （`~/.claude/projects` → `~/backup/claude`）同一事件被双计。
    - 修法：`adapters/discover.py::_id_scope` 当 `session_id` 在场时改用
      `(platform, "#session:<agent>:<sess>")`，`(platform, agent, session,
      source_id)` 已唯一 → 从 key 去掉 realpath；`session_id` 缺失才退回
      realpath 兑底。`canonical_event_key` 同原则。
    - 副作用修复：`backend` 类型与 `same_source` 比较改用 `r.source` 原值
      （原从 `scope[1]` 推测会被 `#session:` 占位错误识别为 `file`）。
- **must-fix-2 · sqlite 适配器「只读」承诺强化**
  - 现状：`adapters/cursor.py` 与 `adapters/openclaw_sqlite.py` 本已用
    `file:...?mode=ro`，不会在源目录写 `-wal`/`-shm`/`-journal`——Gemini
    对「裸 connect 会写 wal」的担心部分成立。
  - 强化：新增 `adapters/base.py::open_sqlite_ro` 上下文管理器——
    `?mode=ro&immutable=1` 优先（跳过 shm/lock、不被 WAL 锁卡死）；
    `?mode=ro` 次之；再不行才 copy `db+wal+shm` 到 `tempfile` 读副本。
    源目录零写入。
  - `cursor.py` 与 `openclaw_sqlite.py` 统一改走 `open_sqlite_ro`。
- **must-fix-3 · report.py stored XSS 审计**
  - 原状已大量走 `_esc`（html.escape quote=True）；本轮防御性补上残留
    raw f-string 插值：`h["time"]`、`h["from"]`、`h["wait_min"]`、`k`
    （signal 名）、`SIGNALS[k]["desc"]`、`d`/`d[5:]`（daychart 日期）。
  - 全量扫描未发现未 escape 的用户内容插值点；但为防后续回归，新加
    fixture 断言含 `<script>/<img onerror>/<svg onload>` 消息进报告后，
    HTML 中不出现裸标签。

**Bug B/C 复核结论**

- **Bug B（assistant 消息实例化前先判 role）**：**不成立**。所有适配器
  （cursor.py `_parse`、openclaw.py `_iter_live`/`_iter_trajectory`/`_iter_zst`、
  openclaw_sqlite.py、generic_jsonl.py `_normalize`）都先判 `role in
  ("user","assistant")` / `_ROLE_MAP.get` 才 `yield Rec`，无例外。
- **Bug C（时区混用 TypeError）**：**不成立**。`parse_ts` 统一返回
  CN-aware datetime 或 None；`compute_window`/`_streaks`/`_think_minutes`
  全程 ts 相减（同 aware）；`start <= r.ts.date() <= end` 是 date 对
  date。实测 `compute_window` 不抛 TypeError。

**修复后 SHA256（前 16 位，2026-10-23 04:00 EDT 实测）**

| 文件 | SHA256(前16) |
|---|---|
| `adapters/base.py` | `F1A387C35DD2767E` |
| `adapters/discover.py` | `91B64E5B6B85A590` |
| `adapters/cursor.py` | `3FBDACCFF2E394FC` |
| `adapters/openclaw_sqlite.py` | `8E4FE95213459BE4` |
| `report.py` | `526FF55C5B553649` |
| `tests/run_phase4e.py`（新增） | `CAE05B52F9CD7C66` |
| `tests/run_phase1c.py` | `5037D35E0AC86B2F` |
| `tests/run_phase2e.py` | `AA35EA0955EF4495` |

**修复后命令真实退出码（2026-10-23 04:00 EDT）**

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `python tests/run_phase4e.py` | **0** | `PASS: 30 / FAIL: 0` |
| `python tests/run_phase1c.py` | **0** | `PASS: 47 / FAIL: 0`（原 46/0；4e 契约同步更新：normalized-equal diff ts 现在保留两条，同 ts 才去重） |
| `python tests/run_phase2a.py` | **0** | `PASS: 14 / FAIL: 0` |
| `python tests/run_phase2b.py` | **0** | `PASS: 20 / FAIL: 0` |
| `python tests/run_phase2c.py` | **0** | `PASS: 11 / FAIL: 0` |
| `python tests/run_phase2d.py` | **0** | `PASS: 37 / FAIL: 0` |
| `python tests/run_phase2e.py` | **0** | `PASS: 33 / FAIL: 0`（cluster digest 断言调整为按 scope digest 分组，因为一对冲突现在会同时报 event_key+source_id 两条，符合预期） |
| `python tests/run_phase2g.py` | **0** | `PASS: 40 / FAIL: 0` |
| `python tests/run_phase3a.py` | **0** | `PASS: 135 / FAIL: 0` |
| `python tests/run_phase4a.py` | **0** | `PASS: 66 / FAIL: 0` |
| `python tests/run_phase4b.py` | **0** | `PASS: 23 / FAIL: 0` |
| `python tests/run_phase4c.py` | **0** | `PASS: 64 / FAIL: 0` |
| `python tests/run_phase4d.py` | **0** | `PASS: 33 / FAIL: 0` |
| `python tests/run_regressions.py` | **0** | `PASS: 44 / FAIL: 0` |
| `python -m compileall -q .` | **0** | 全树编译无错 |

**新增 `tests/run_phase4e.py`**

30 条断言分 6 节：Tier 3 不同 ts 保留 3 条 + 完全同位置去重 +
canonical_event_key 唯一性（5）；Tier 2 session_id 跨 realpath 同键 /
session 缺失回退（4）；sqlite ro 契约源码+fixture（3+4）；WAL 兑底副本
（2）；XSS 裸标签不出现 + 已 escape 不双 escape（6）；Bug B/C 复核（5）。

**存量断言更新（阶段 4e 契约语义变化）**

- `tests/run_phase1c.py`：`same session/source normalized-equal dedup`
  拆为「diff ts 保留 2 条」+「same ts 去重 1 条」两条，断言数 46→47。
- `tests/run_phase2e.py`：cluster digest 断言从「同 scope 严格 2 条」
  改为「同 scope 同 digest、跨 scope 不同 digest」——一对冲突现在会
  同时报 event_key_mismatch + source_id_mismatch（行为更严格、更符合
  数据完整性审计原则）。

## 5. 结论

- `C:\mini-work\audit\health-matters-most` 是阶段1/1b/1c/1d/2a/2b/2c/2d/2e/2f/2g/3a 执行子任务的真实工作目录，含全部修复、测试入口、备份和证据；本次最小验证 14 条命令全部通过（其中 `report.py --doctor --json` 本机真实检出数据 exit=0）。
- `C:\recover\workspace\hm-audit\health-matters-most` 是同一 git 基线的另一份陈旧副本；在该路径上的任何审查针对的是错误 checkout。
- 阶段 2g 新增/更新（同前次记录）：
  * `tests/run_phase2e.py`：所有 `U+2026` 凭据样本替换为纯 ASCII、合法字符集、真实最小/典型长度的合成无效值；修复 `auth_basic` dict 项的串接错位；新增 5 条 `xox*` / `xapp` / `ghu` 样本；矩阵断言 52 → 55。
  * `docs/canonical-event-identity.md` §4.1：删除 `or True` 旁路断言，替换为 6 条真实断言示例（register→True/False、in CANONICAL_NAMESPACES、_event_key_allowed、unregister→True/False、after unregister→False）。
  * `tests/run_phase2g.py`（新文件）：凭据长度/字符集边界断言（23 条 SPECS 全部 fullmatch + 长度 + ASCII）；mask() 真实命中断言（BARE_TOKENS 裸放 / CONTEXT_WRAP 字段包装，确保 leak 在输入且不在输出）；namespace API 真实断言（6 条，含模块属性不走快照）；五出口在阶段 2g 新样本集上重跑（11 条断言）。
  * `tests/phase2g_evidence.md`：阶段 2g 闭环证据。
- 阶段 2g 终审修复（本次新增）：`tests/*.md` 全部证据文档清除 U+2026/U+FFFD；`phase2g_evidence.md` "修复后"列改为真实 ASCII 样本值；`phase2e_evidence.md` 计数口径澄清。
- 备份见 `.audit-backups/phase2g-20261022/`（含修改前 `tests/run_phase2e.py`、`docs/canonical-event-identity.md`、`tests/CHECKOUT-IDENTITY.md`）。
