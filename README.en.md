# Health Matters Most

> Everyone else measures how much *you* use AI. **We measure how much AI uses *you*.**

[![Python](https://img.shields.io/badge/python-3.8%2B-blue)]()
[![Version](https://img.shields.io/badge/version-v3.0.2-brightgreen)]()
[![Zero-dependency core](https://img.shields.io/badge/core-stdlib%20only-green)]()
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)
[![Local only](https://img.shields.io/badge/100%25%20local-no%20uploads-orange)]()

**中文:** [README.md](README.md)

<p align="center">
  <img src="docs/report-sample.png" width="760" alt="v3.0.2 self-report share card sample (local data; platform-only ranking)">
</p>

It scans the local session logs of **supported** AI tools on this computer,
and separately measures visits to recognized web-based AI sites in browser
history, producing a **single-file HTML self-report** about how much of *your*
time and attention AI consumed, and how much of it was wasted. See the exact
support matrix below — it does not claim to cover every AI tool.

## Up and running in 30 seconds

```bash
git clone https://github.com/weizhi0822-droid/health-matters-most.git
cd health-matters-most
python report.py        # that's it — scans supported sources, writes out/, opens the report
```

No dependencies, no network, no login — the core is Python standard library only.

Common variants:

```bash
python report.py --period week    # just this week (day / month / year / all too)
python report.py --no-browser     # skip web-AI browser history
python report.py --no-deep-scan   # skip the bounded dir-name walk; default roots only
python report.py --no-open        # write files but don't auto-open the browser
python report.py --demo           # run on bundled demo data, never touches real logs
python report.py --doctor         # just list which AI data sources exist locally
```

Outputs: `out/selfreport-<label>.html` + `out/selfreport-<label>.json`.

## Supported sources

### Full conversation statistics (local clients / CLIs)

These sources expose readable local conversation records, so they contribute
to message counts, typed characters, timelines and per-platform breakdowns:

| Source | Where it reads | Status |
|---|---|---|
| Claude Code | `~/.claude/projects/**/*.jsonl` | ✅ (SDK-driven sessions & temp-dir projects auto-excluded) |
| Codex CLI | rollout files registered in `~/.codex/state_*.sqlite` + `sessions/`, `archived_sessions/` | ✅ (CLI rollouts only; desktop app below) |
| Devin | `%APPDATA%\devin\cli\sessions.db` / `~/.local/share/devin/cli/` | ✅ (main chain, human-typed input only) |
| DeepSeek | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | ✅ |
| WorkBuddy / CodeBuddy | `~/.workbuddy\|codebuddy/projects/*/*.jsonl` | ✅ |
| OpenCode | `~/.local/share/opencode/opencode.db` | ✅ |
| ZCode | `~/.zcode/cli/db/db.sqlite` | ✅ |
| Antigravity | `~/.gemini/antigravity*/brain/` + `conversation_summaries.db` | ✅ |
| Gemini CLI | `~/.gemini/tmp/*/logs.json`, `history/` | ✅ |
| Qoder | `~/.qoder/projects/*/*.jsonl` | ✅ |
| OpenClaw | `~/.openclaw` + drive-wide discovered `agents/*/sessions`, `agent/openclaw-agent.sqlite` (incl. `.deleted/.reset/cold` archives) | ✅ |
| Cline / Roo Code | VS Code `globalStorage` task dirs | ✅ |
| Any JSONL dir | `--path <dir>` | ✅ generic input |

### Web visit time only (web-based AI)

| Source | Where it reads | What it can measure | What it cannot measure |
|---|---|---|---|
| Web-based AI | Chrome / Edge / Brave / Chromium / Firefox history | Site visits, active days, hour-of-day distribution, estimated dwell time | **Conversation counts, message content, tokens or instructions**; these visits are never mixed into client conversation metrics |

Recognized sites (same display-name list as `AI_SITES` in
`adapters/web_ai.py`): ChatGPT, Claude, Gemini, AI Studio, DeepSeek, 豆包,
Kimi, 文心一言, 通义, 通义千问, 智谱清言, 元宝, Perplexity, Poe, Grok,
Copilot, 讯飞星火, 秘塔, 海螺, Mistral, Muse. Add one line to `AI_SITES`
to extend it.

### Not supported yet / not guaranteed complete

| Source | Why | Status |
|---|---|---|
| Codex desktop app | The desktop app uses a separate local state database; the current version could not verify a reliable source for per-message timestamps and text lengths | ❌ not supported yet; Codex support currently means CLI rollout files only — PRs welcome |
| Cursor | `state.vscdb` key structures vary by version, so the existing adapter is best-effort and may miss some or all conversations | ⚠️ not guaranteed complete, therefore excluded from “full conversation statistics” — PRs welcome |
| Windsurf (Cascade) | conversations are stored in protobuf/encrypted storage that this version cannot parse | ❌ detected only — PRs welcome |
| Grok CLI | the index DB lacks per-message timestamps, so the timeline cannot be reconstructed | ❌ detected only — PRs welcome |
| Claude Desktop | conversations live in the cloud; no local transcript is available | ❌ detected only — PRs welcome |
| Mobile apps (iOS / Android) | a desktop machine normally cannot read mobile-app session databases, and this project never fetches cloud-synced content over the network | ❌ not supported yet — PRs welcome |

## What's in the report

- **Time AI held you** (active time, ignoring >15-min gaps)
- **Commands you typed**, characters you typed, AI output volume & reading-time estimate
- **Friction signals**: prompting for status / repeating instructions / correcting errors / frustration (weighted into a "waste equivalent")
- **Per-platform breakdown**: which tool holds you most
- **Web-based AI**: per-site visits, active days, hour-of-day histogram, estimated dwell time
- **Source overview**: per tool — how much was read, date range, or why nothing was found
- Silent black holes, late-night sessions, rules you repeated

## Privacy

- **Fully local**: no network, no uploads, no server, no account.
- **Read-only**: never writes to any source log; artifacts go to `out/` (git-ignored).
- **Redacted by default**: message snippets in the report mask usernames, numbers,
  open_ids and tokens (`--raw` keeps originals — with a warning first).
- **Browser history**: only the URL **host + visit time** is read — never titles,
  paths or query strings; locked DBs are copied to a temp dir and deleted after.
- **OpenClaw root discovery**: a **bounded directory-name walk** per drive root
  (~6 levels, ~10 s, skipping system dirs / symlinks / node_modules) looking for
  `agents/*/sessions` layouts — it **never reads unrelated file contents**;
  `--no-deep-scan` opts out.
- **Visits ≠ messages**: web stats are a separate block and never enter the
  message metrics.

## Advanced

<details>
<summary>Expand: share cards / prompts / local server / trends</summary>

| Command | What it does |
|---|---|
| `python card_html.py --input out/selfreport-<label>.json --html-out out/card.html --png-out out/card.png` | HTML share card (10 themes × 8 layouts) |
| `python health_matters.py --no-image --json` | Raw metrics JSON (no image) |
| `python health_matters.py --period day` | PNG card (needs `pip install Pillow`) |
| `python promptkit.py --rank` | Which image model fits this data best |
| `python promptkit.py --render-mode image` | After confirmation: AI image-prompt pack |
| `python server.py --port 8787` | Local HTTP render service (127.0.0.1) |
| `python trend.py` | Multi-period trends |
| `python keywords.py` | Real-input frequent phrase mining |

**The image rule**: before producing a shareable image, the user must first
confirm the rendering path (HTML template vs AI image generation).
`promptkit.py` defaults to `--render-mode ask` — it asks interactively or
prints a confirmation prompt, and never calls an external image API on its own.
See [SPEC.md](SPEC.md).

</details>

## For AI agents

This repo is designed to be driven by any AI agent: the unified protocol is in
[AGENTS.md](AGENTS.md), the machine-readable entrypoint manifest in
[agent-manifest.json](agent-manifest.json), a one-line protocol for Claude Code
in [CLAUDE.md](CLAUDE.md). In short: **run `python report.py` and hand the user
the path to `out/selfreport-<label>.html`.**

## Contributing

- Adding a platform adapter: write a new file under `adapters/` per
  [docs/adapter-protocol.md](docs/adapter-protocol.md) and register it in
  `adapters/discover.py`.
- Run the tests (all synthetic fixtures — they never touch real data):

  ```bash
  for t in tests/run_*.py; do PYTHONIOENCODING=utf-8 python "$t"; done
  ```

  Windows PowerShell: `Get-ChildItem tests\run_*.py | % { python $_.FullName }`

## License

MIT · base style Simple.css (MIT)
