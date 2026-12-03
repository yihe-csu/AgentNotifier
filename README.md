<div align="center">

<img src="docs/logo.svg" alt="AgentNotifier Logo" width="104" />

# AgentNotifier

**A zero-dependency, lock-triggered Windows mobile push daemon for Codex App & Antigravity App.**  
Real-time milestone updates, completion alerts, user prompt context, and live `5h` / `Weekly` quota tracking delivered straight to your phone via **ServerChan³** (OS-level push — no phone VPN or always-on AI app required).

<p>
  <a href="./README.md"><img src="https://img.shields.io/badge/Language-English-6366F1?style=for-the-badge" alt="English" /></a>
  <a href="./README_ZH.md"><img src="https://img.shields.io/badge/语言-简体中文-0EA5E9?style=for-the-badge" alt="简体中文" /></a>
</p>

![Version](https://img.shields.io/badge/Version-v1.1.0-6366F1?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.10%2B%20Stdlib-3776AB?style=flat-square&logo=python)
![Dependencies](https://img.shields.io/badge/Dependencies-Zero-10B981?style=flat-square)
![Desk Overhead](https://img.shields.io/badge/At%20Desk-0%20Process%20%7C%200%25%20CPU-8B5CF6?style=flat-square)
![Push Channel](https://img.shields.io/badge/Push-ServerChan%C2%B3-F59E0B?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-64748B?style=flat-square)

<br />

[Core Capabilities](#core-capabilities) · [Notification Format](#notification-format) · [How It Works](#how-it-works) · [Quick Start](#quick-start) · [Configuration](#configuration) · [FAQ](#faq--troubleshooting) · [Privacy](#privacy--security)

</div>

---

## Core Capabilities

When running long-horizon coding or research tasks in **Codex Desktop** and **Google Antigravity**, mobile AI apps frequently disconnect or require a proxy — while sitting at your desk, constant phone pings are just noise. **AgentNotifier** solves both problems cleanly with **zero third-party Python dependencies**:

| Capability | What It Does |
| :--- | :--- |
| **Dual-Agent Non-Intrusive Watching** | Incrementally tails Codex (`~/.codex/sessions/**/*.jsonl`) and Antigravity (`~/.gemini/antigravity/brain/*/transcript.jsonl`) in binary byte-offset mode. Automatically filters Codex internal `guardian_review` / `codex-auto-review` threads and optional subagents without touching `config.toml`. |
| **Lock-Triggered Zero Desk Footprint** | Uses native Windows Task Scheduler `SessionStateChangeTrigger`: press `Win + L` when stepping away → daemon starts silently (`pythonw.exe`); unlock when you return → daemon terminates immediately (**0 processes, 0 MB RAM, 0% CPU at desk**). |
| **Antigravity `Stop` Hook Integration** | Optional ultra-lightweight Hook adapter (`adapters/agy_hook.py`) captures `fullyIdle`, `terminationReason`, and `error` in `< 50 ms` without blocking the agent loop. |
| **Content-First Mobile Card Layout** | Places the agent's actual message on line 1 so lock-screen and list-view snippets show real progress immediately; moves **Prompt**, **Model**, **Status**, **Turn Duration**, and **`5h` / `Weekly` Quota** neatly to the footer. |
| **Approval & Prompt Alerts** | Immediately pushes a high-priority `⚠️ 需要人工确认` alert whenever Codex or Antigravity pauses for user approval, `ask_question`, or plan confirmation (`RequestFeedback`). |
| **Live `5h` & `Weekly` Quota Tracking** | Extracts Codex `5h` + `Weekly` limits at zero cost from `token_count.rate_limits`; reads Antigravity `5h` + `Weekly` quota from local HUD cache (`GravityHUD` / `AntigravityHUD`) with automatic fallback to `ag-pulse`. Adds `⚠️` when remaining quota drops to `≤ 10%`. |
| **Anti-Spam Coalescing & Log Rotation** | Coalesces rapid progress bursts within `10s` (configurable) to avoid phone vibration spam, auto-rotates logs >2 MB to keep the latest 1,000 lines, handles `> 1 GB` session logs in milliseconds via binary `seek`, and persists failed pushes to a retry queue. |

---

## Notification Format

Agent output is always placed on the **very first line** so lock-screen and app list snippets show real progress immediately; metadata sits cleanly in the footer, each on its own line:

```text
Title: [AGY] 本轮输出完成 | MyProject

All 10/10 benchmark cells passed on remote kernel (0 failures, 29.5s). All 7 figure QA checks verified. Ready for final review.

---

我的输入：Run benchmark notebook and verify plots
模型：gemini-4-neon-medium
状态：本轮输出完成
耗时：29s
额度：5h 剩余 46%（21:42 重置）｜周剩余 19%（12-08 14:18 重置）
```

```text
Title: [Codex] 进展 | ResearchRepo

Compared 23 files with server snapshot: 22 match identically; only src/train.py adds an optional progress callback.

---

我的输入：Audit repo versions and prepare release
模型：gpt-6.1-sol
状态：实时进展
额度：⚠️ 5h 剩余 8%（22:29 重置）｜周剩余 86%（12-10 17:29 重置）
```

---

## How It Works

1. **Event-Driven Lifecycle (Zero Desk Footprint)**  
   Windows Task Scheduler listens natively to workstation lock/unlock events (`SessionStateChangeTrigger`). Pressing `Win + L` launches `notifier_daemon.py` silently via `pythonw.exe` (~28 MB RAM); unlocking immediately runs `stop_helper.py` to terminate the process, leaving **0 processes and 0% CPU** while you work at your desk.
2. **Read-Only Local Monitoring**  
   - **Codex App**: Incrementally tails `~/.codex/sessions/**/*.jsonl` using binary byte offsets (`commentary`, `final_answer`, `task_complete`, and `token_count.rate_limits`), skipping internal `guardian_review` / `codex-auto-review` threads.
   - **Antigravity App**: Incrementally tails `~/.gemini/antigravity/brain/*/transcript.jsonl` (`PLANNER_RESPONSE` + `USER_INPUT`), optionally paired with the non-blocking `Stop` Hook (`fullyIdle`, `terminationReason`, `error`).
   - **Antigravity Quota**: Reads `5h` + `Weekly` quota on demand from local HUD cache (`last-state.json`) with zero subprocess cost, falling back to `ag-pulse` for `5h` quota if no HUD is running.
3. **Delivery & Reliability**  
   Messages are formatted content-first, deduplicated by content hash within a 3-minute window, and pushed via **ServerChan³** OS-level channels (no phone VPN required). Failed pushes are persisted to a local retry queue and retried automatically.

---

## Quick Start

### 1. One-Command Interactive Setup (Recommended)
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```
The wizard checks Python, saves your ServerChan³ `SendKey`, sends a test notification, lets you pick **Lock-Triggered** (recommended) or **Always-On** mode, and optionally installs the Antigravity `Stop` Hook.

### 2. Manual Setup & Prerequisites
- **Windows 10 / 11**
- **Python 3.10+** in `PATH` (including `pythonw.exe` for windowless execution)
- **ServerChan³** mobile app installed with your `SendKey` (`sctp<uid>t...`)

### 2. Configure Your SendKey
Copy `config/secrets.example.json` to `config/secrets.json` and paste your key:

```json
{
  "serverchan3_sendkey": "sctpYOUR_UIDtYOUR_SENDKEY"
}
```

> **Tip:** You can also set the environment variable `AGENT_NOTIFIER_SC3_KEY` instead of creating `config/secrets.json`.

### 3. Send a Connectivity Test
```powershell
python .\channels\serverchan.py
```
If the output returns `"code": 0, "message": "SUCCESS"` and your phone receives the test card, the channel is ready.

### 4. Choose Your Run Mode

#### Option A: Lock-Triggered Mode (Recommended — 0% CPU at Desk)
```powershell
powershell -ExecutionPolicy Bypass -File .\install_lock_triggers.ps1
```
- Lock your PC (`Win + L`) when stepping away → starts silently and pushes live updates;
- Unlock your PC when returning → stops automatically with zero residual processes.

#### Option B: Always-On Background Daemon
```powershell
# Start / Status / Stop
powershell -ExecutionPolicy Bypass -File .\start_daemon.ps1
powershell -ExecutionPolicy Bypass -File .\status_daemon.ps1
powershell -ExecutionPolicy Bypass -File .\stop_daemon.ps1
```

<details>
<summary><b>Click to expand: Optional Antigravity Stop Hook & Auto-Start Commands</b></summary>

```powershell
# Install Antigravity Stop Hook (safely merges into ~/.gemini/config/hooks.json)
powershell -ExecutionPolicy Bypass -File .\install_agy_hook.ps1

# Remove Lock/Unlock triggers
powershell -ExecutionPolicy Bypass -File .\uninstall_lock_triggers.ps1

# Install / Remove Windows Login Auto-Start (if you prefer always-on over lock-triggered)
powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1
powershell -ExecutionPolicy Bypass -File .\uninstall_autostart.ps1
```

</details>

---

## Configuration

Defaults live in `config/settings.json`. To keep personal overrides out of Git, put them in `config/settings.local.json` (already in `.gitignore`).

<details open>
<summary><b>Click to toggle: Full Settings Reference</b></summary>

| Key | Default | Description |
| :--- | :--- | :--- |
| `push_mode` | `"realtime"` | `realtime` (every progress milestone), `smart` (aggregated progress + instant completion/error), `digest`, or `final_only` |
| `realtime_coalesce_sec` | `10.0` | Coalescing window (seconds) in `realtime` mode to merge rapid consecutive progress updates (`0` disables coalescing) |
| `aggregate_interval_sec` | `300` | Aggregation window in seconds for `smart` / `digest` modes |
| `privacy_mode` | `"full"` | `"full"` sends original text; `"redacted"` strips code blocks, Windows paths, and `/home/...` server paths |
| `include_codex_subagents` | `false` | Whether to also push messages from Codex subagent threads |
| `poll_interval_sec` | `2.0` | Incremental byte-offset poll interval (seconds) for active sessions |
| `discovery_interval_sec` | `20.0` | Directory scan interval (seconds) for newly created or re-awakened sessions |
| `active_file_lookback_hours` | `168` | Pre-track sessions modified within the last N hours on startup |
| `codex_sessions_dir` | `"~/.codex/sessions"` | Codex session log directory (supports `~` expansion) |
| `agy_brain_dir` | `"~/.gemini/antigravity/brain"` | Antigravity brain directory (supports `~` expansion) |
| `agy_hud_state_paths` | `["~/AppData/Local/GravityHUD/last-state.json"]` | Optional local HUD state paths for zero-overhead `5h` + `Weekly` AGY quota |

</details>

<details>
<summary><b>Click to expand: Project Directory Tree</b></summary>

```text
AgentNotifier/
├── adapters/
│   └── agy_hook.py               # Non-blocking Antigravity Stop Hook adapter
├── channels/
│   └── serverchan.py             # ServerChan³ (SC3) stdlib HTTP client
├── config/
│   ├── agy_hooks.example.json    # Sample AGY hooks.json snippet
│   ├── secrets.example.json      # SendKey template (real secrets.json is gitignored)
│   └── settings.json             # Default configuration
├── core/
│   ├── notifier_daemon.py        # Binary tailing daemon, dedup, aggregation & retry queue
│   ├── parsers.py                # Codex / AGY transcript & rate_limits parsers
│   ├── quota.py                  # AGY 5h + Weekly quota provider (HUD cache + ag-pulse fallback)
│   └── stop_helper.py            # Windowless fast-stop helper for Unlock trigger
├── docs/
│   └── logo.svg
├── install_agy_hook.ps1          # Merge Stop Hook into ~/.gemini/config/hooks.json
├── install_autostart.ps1         # Optional Windows Startup shortcut installer
├── install_lock_triggers.ps1     # Install Win+L Lock-Start / Unlock-Stop tasks (recommended)
├── start_daemon.ps1              # Launch detached windowless daemon via WMI + pythonw.exe
├── status_daemon.ps1             # Inspect live status & recent log tail
├── stop_daemon.ps1               # Stop running daemon
├── uninstall_autostart.ps1
├── uninstall_lock_triggers.ps1
├── LICENSE
├── README.md
└── README_ZH.md
```

</details>

---

## FAQ & Troubleshooting

<details>
<summary><b>Why does AgentNotifier use almost 0% CPU when I'm working at my desk?</b></summary>

In **Lock-Triggered Mode**, Windows Task Scheduler starts `pythonw.exe` only when you lock the workstation (`Win + L`) and kills it via `stop_helper.py` the instant you unlock. While you are at your desk, the process does not exist at all. Even while running during lock screen, it uses ~28 MB RAM and scans for new sessions only every 20 seconds.

</details>

<details>
<summary><b>Will I miss a fast reply if I resume an old session or start a brand-new chat?</b></summary>

No. On initial daemon startup, it seeks to EOF so historical messages are never replayed. Any session newly created or re-awakened *after* startup automatically looks back `128 KB` and filters by `timestamp >= daemon_start_ts`, ensuring even 1-second replies are never missed.

</details>

<details>
<summary><b>How does Antigravity Weekly quota work?</b></summary>

Antigravity's local language server (`GetUserStatus`) exposes the `5h` rolling window. If you also run a local HUD such as **GravityHUD** / **AntigravityHUD** that caches `last-state.json`, `AgentNotifier` reads both `5h` and `Weekly` quotas directly from that file with zero subprocess overhead. Otherwise, it gracefully falls back to `ag-pulse` for `5h` quota.

</details>

---

## Privacy & Security

- **Never reads or transmits** any AI account credentials, session cookies, or auth tokens.
- `config/secrets.json`, `config/settings.local.json`, `data/`, and `logs/` are strictly excluded via `.gitignore`.
- Set `"privacy_mode": "redacted"` in `config/settings.local.json` when working on unpublished research or proprietary codebases.

## License

[MIT](./LICENSE)
