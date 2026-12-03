<div align="center">

<img src="docs/logo.svg" alt="AgentNotifier Logo" width="104" />

# AgentNotifier

**面向 Windows 11 的 Codex App 与 Antigravity App 锁屏触发式手机实时通知守护服务。**  
通过 **Server酱³（手机厂商系统级推送通道）**，在你离开电脑时实时推送 Agent 的阶段进展、任务完成、异常中断与 **5 小时 / 周剩余额度**——手机无需开启代理，也不依赖 AI 客户端常驻后台。

<p>
  <a href="./README.md"><img src="https://img.shields.io/badge/Language-English-64748B?style=for-the-badge" alt="English" /></a>
  <a href="./README_ZH.md"><img src="https://img.shields.io/badge/语言-简体中文-6366F1?style=for-the-badge" alt="简体中文" /></a>
</p>

![版本](https://img.shields.io/badge/Version-v1.1.0-6366F1?style=flat-square)
![平台](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.10%2B%20标准库-3776AB?style=flat-square&logo=python)
![依赖](https://img.shields.io/badge/Dependencies-零第三方依赖-10B981?style=flat-square)
![办公占用](https://img.shields.io/badge/办公期间-0%20进程%20%7C%200%25%20CPU-8B5CF6?style=flat-square)
![推送通道](https://img.shields.io/badge/Push-Server酱³-F59E0B?style=flat-square)
![许可证](https://img.shields.io/badge/License-MIT-64748B?style=flat-square)

<br />

[核心特性](#核心特性) · [推送格式示例](#推送格式示例) · [工作原理](#工作原理) · [快速开始](#快速开始) · [配置说明](#配置说明) · [常见问题](#常见问题) · [隐私与安全](#隐私与安全)

</div>

---

## 核心特性

在 **Codex Desktop** 与 **Google Antigravity** 跑科研实验或长程代码任务时，手机端 AI App 往往断线或依赖代理；而在电脑前正常办公时，手机一直弹通知又非常打扰。**AgentNotifier** 以**纯 Python 标准库、零第三方依赖**优雅解决这一矛盾：

| 特性 | 说明 |
| :--- | :--- |
| **双端无侵入实时监听** | 以二进制字节偏移增量监听 Codex（`~/.codex/sessions/**/*.jsonl`）与 Antigravity（`~/.gemini/antigravity/brain/*/transcript.jsonl`）。自动过滤 Codex 内部审查线程（`guardian_review` / `codex-auto-review`）与可选子代理，不改动 `config.toml`。 |
| **锁屏自动启动 / 解锁自动停止** | 基于 Windows 原生任务计划程序 `SessionStateChangeTrigger`：起身按 `Win + L` 锁屏立即无黑窗启动；回来解锁瞬间自动结束进程——**在电脑前办公时 0 进程、0 MB 内存、0% CPU**。 |
| **Antigravity `Stop` Hook 协同** | 可选接入超轻量非阻塞 Hook（`adapters/agy_hook.py`，耗时 `< 50 ms`），精准捕获 `fullyIdle`（后台任务是否全部空闲）、`terminationReason` 与异常信息。 |
| **正文置顶的高密度手机卡片** | 第一行直接展示 Agent 输出内容，通知栏与列表缩略一眼看到核心进展；尾部逐行展示：**我的输入**、**模型**、**状态**、**本轮耗时**与 **5h / 周剩余额度**。 |
| **等待人工确认强提醒** | 捕获 Codex 权限/输入请求及 Antigravity `ask_question` / 计划确认（`RequestFeedback`），0 秒立即推送 `⚠️ 需要人工确认`。 |
| **实时 5h 与周额度 + 低额预警** | Codex 直接零开销解析 `token_count.rate_limits`；Antigravity 优先零子进程复用本地 HUD 状态（`GravityHUD` / `AntigravityHUD`）同时展示 5h 与周额度，未开悬浮窗时自动回退 `ag-pulse`。剩余 `≤ 10%` 自动追加 `⚠️` 提示。 |
| **防刷屏合并与自动日志轮转** | 实时模式默认对 10 秒内连续短进展做自动合并，避免手机连续震动；日志超过 2 MB 自动轮转保留最新 1000 行；二进制 `seek` 兼容 >1 GB 历史日志，内置内容哈希去重与本地失败重试队列。 |

---

## 推送格式示例

正文第一行直接展示 Agent 输出内容，确保手机通知栏与列表缩略一眼看到核心进展；尾部的「我的输入」「模型」「状态」「额度」各自独立成行：

```text
标题：[AGY] 本轮输出完成 | MyProject

已完成测试集评估与 7 组图复核（10/10 单元通过，0 失败，耗时 29.5s）。下一步将整理最终交付清单。

---

我的输入：跑通 Tutorial 3 并复核输出表格与图件
模型：gemini-4-neon-medium
状态：本轮输出完成
耗时：29s
额度：5h 剩余 46%（21:42 重置）｜周剩余 19%（12-08 14:18 重置）
```

```text
标题：[Codex] 进展 | ResearchRepo

已完成与服务器快照的 23 个同名文件比对：22 个完全一致，仅 src/train.py 新增了可选训练进度回调。

---

我的输入：审计仓库版本并整理发布清单
模型：gpt-6.1-sol
状态：实时进展
额度：⚠️ 5h 剩余 8%（22:29 重置）｜周剩余 86%（12-10 17:29 重置）
```

---

## 工作原理

1. **锁屏事件驱动（办公期间零占用）**  
   通过 Windows 原生任务计划程序的 `SessionStateChangeTrigger` 响应系统锁屏与解锁事件：离开电脑按 `Win + L` 时，自动通过 `pythonw.exe` 无黑窗启动 `notifier_daemon.py`（约 28 MB 内存）；回来解锁桌面瞬间自动执行 `stop_helper.py` 结束进程，**办公期间保持 0 进程、0 MB 内存、0% CPU**。
2. **本地只读增量监听**  
   - **Codex App**：以二进制字节偏移增量监听 `~/.codex/sessions/**/*.jsonl`，提取 `commentary`、`final_answer`、`task_complete` 与 `token_count.rate_limits`，自动跳过内部 `guardian_review` / `codex-auto-review` 线程。
   - **Antigravity App**：增量监听 `~/.gemini/antigravity/brain/*/transcript.jsonl` 中的 `PLANNER_RESPONSE` 与 `USER_INPUT`，并可选配合非阻塞 `Stop` Hook 获取 `fullyIdle`、`terminationReason` 与异常信息。
   - **Antigravity 额度**：推送时按需读取本地 HUD 缓存（`last-state.json`）零子进程获取 5h 与周额度；若未开启悬浮窗，自动回退 `ag-pulse` 获取 5h 额度。
3. **可靠送达与防打扰**  
   消息按正文置顶格式排版，经 3 分钟内容哈希去重后通过 **Server酱³** 推送到手机厂商系统级通道（无需手机代理）；若网络临时波动导致推送失败，自动写入本地重试队列稍后补发。

---

## 快速开始

### 1. 一键交互式安装（推荐）
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```
向导将自动检测 Python、引导录入 Server酱³ `SendKey`、发送连通性测试、选择「锁屏触发」或「后台常驻」模式，并可选一键安装 Antigravity `Stop` Hook。

### 2. 手动配置与环境要求
- **Windows 10 / 11**
- **Python 3.10+**（已加入 `PATH`，含 `pythonw.exe`）
- 手机端已安装 **Server酱³** App 并获取 `SendKey`（格式为 `sctp<uid>t...`）

### 2. 配置 SendKey
将 `config/secrets.example.json` 复制为 `config/secrets.json` 并填入你的 SendKey：

```json
{
  "serverchan3_sendkey": "sctpYOUR_UIDtYOUR_SENDKEY"
}
```

> **提示**：也可以直接设置环境变量 `AGENT_NOTIFIER_SC3_KEY`，无需创建 `config/secrets.json`。

### 3. 发送连通性测试
```powershell
python .\channels\serverchan.py
```
返回 `"code": 0, "message": "SUCCESS"` 且手机收到测试卡片，即说明通道打通。

### 4. 选择运行模式

#### 方式 A：锁屏启动 / 解锁停止（强烈推荐，办公零占用）
```powershell
powershell -ExecutionPolicy Bypass -File .\install_lock_triggers.ps1
```
- 离开电脑顺手按 `Win + L` → 自动无黑窗拉起监听并实时推送；
- 回来解锁电脑 → 自动终止进程，不留任何后台残留。

#### 方式 B：手动无黑窗常驻
```powershell
# 启动 / 查看状态 / 停止
powershell -ExecutionPolicy Bypass -File .\start_daemon.ps1
powershell -ExecutionPolicy Bypass -File .\status_daemon.ps1
powershell -ExecutionPolicy Bypass -File .\stop_daemon.ps1
```

<details>
<summary><b>点击展开：可选的 Antigravity Stop Hook 与开机自启命令</b></summary>

```powershell
# 一键合并写入 Antigravity Stop Hook（安全写入 ~/.gemini/config/hooks.json，不覆盖已有 Hook）
powershell -ExecutionPolicy Bypass -File .\install_agy_hook.ps1

# 取消锁屏 / 解锁触发器
powershell -ExecutionPolicy Bypass -File .\uninstall_lock_triggers.ps1

# 可选：安装 / 移除登录自启快捷方式（常驻模式）
powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1
powershell -ExecutionPolicy Bypass -File .\uninstall_autostart.ps1
```

</details>

---

## 配置说明

默认配置位于 `config/settings.json`，建议将个性化覆盖写在 `config/settings.local.json`（已被 `.gitignore` 忽略，避免污染版本控制）。

<details open>
<summary><b>点击展开 / 收起：完整配置项说明</b></summary>

| 配置项 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `push_mode` | `"realtime"` | `realtime`（每条阶段进展实时推）/ `smart`（进展聚合 + 终态立即推）/ `digest` / `final_only` |
| `realtime_coalesce_sec` | `10.0` | `realtime` 模式下同一会话的短进展防刷屏合并窗口（秒），设为 `0` 可关闭合并 |
| `aggregate_interval_sec` | `300` | `smart` / `digest` 模式下的聚合间隔（秒） |
| `privacy_mode` | `"full"` | `"full"` 原文推送；`"redacted"` 自动隐藏本地路径、服务器路径与代码块 |
| `include_codex_subagents` | `false` | 是否推送 Codex 子代理线程的消息 |
| `poll_interval_sec` | `2.0` | 已跟踪活跃会话的增量轮询间隔（秒） |
| `discovery_interval_sec` | `20.0` | 扫描新会话或刚唤醒旧会话的周期（秒） |
| `active_file_lookback_hours` | `168` | 启动时预跟踪最近 N 小时内活跃的会话 |
| `codex_sessions_dir` | `"~/.codex/sessions"` | Codex 会话日志根目录（支持 `~` 展开） |
| `agy_brain_dir` | `"~/.gemini/antigravity/brain"` | Antigravity 会话日志根目录（支持 `~` 展开） |
| `agy_hud_state_paths` | `["~/AppData/Local/GravityHUD/last-state.json"]` | 可选：本地 Antigravity HUD 状态路径，用于零开销复用 5h 与周额度 |

</details>

<details>
<summary><b>点击展开：项目目录结构</b></summary>

```text
AgentNotifier/
├── adapters/
│   └── agy_hook.py               # Antigravity Stop Hook 超轻量非阻塞适配器
├── channels/
│   └── serverchan.py             # Server酱³ (SC3) 纯标准库推送通道
├── config/
│   ├── agy_hooks.example.json    # AGY Hook 配置模板
│   ├── secrets.example.json      # 密钥模板（真实 secrets.json 已被忽略）
│   └── settings.json             # 默认运行配置
├── core/
│   ├── notifier_daemon.py        # 后台增量监听、去重、聚合与失败重试守护进程
│   ├── parsers.py                # Codex / AGY 会话日志与额度解析器
│   ├── quota.py                  # AGY 5h + 周额度读取器（优先复用本地 HUD 缓存）
│   └── stop_helper.py            # 解锁触发器调用的无黑窗极速停止脚本
├── docs/
│   └── logo.svg
├── install_agy_hook.ps1          # 一键合并写入 Antigravity Stop Hook
├── install_autostart.ps1         # 安装 Windows 登录自启快捷方式
├── install_lock_triggers.ps1     # 安装 Win+L 锁屏启动 / 解锁停止触发器（推荐）
├── start_daemon.ps1              # 通过 WMI + pythonw.exe 独立无黑窗启动
├── status_daemon.ps1             # 查看进程状态与最近日志
├── stop_daemon.ps1               # 停止后台服务
├── uninstall_autostart.ps1
├── uninstall_lock_triggers.ps1
├── LICENSE
├── README.md                     # English README (Main)
└── README_ZH.md                  # 简体中文 README
```

</details>

---

## 常见问题

<details>
<summary><b>在电脑前办公时真的完全不占 CPU 和内存吗？</b></summary>

是的。在「锁屏启动 / 解锁停止」模式下，由 Windows 任务计划程序响应系统级锁屏/解锁事件启停进程——你坐在电脑前时，进程本身完全不存在（0 进程、0 MB 内存、0% CPU）。锁屏运行时也仅占用约 28 MB 内存，每 20 秒轻扫一次新会话。

</details>

<details>
<summary><b>刚新建对话或唤醒几小时前的旧对话，如果 1–2 秒就答完了会漏推吗？</b></summary>

不会。首次启动时跳到文件末尾避免重发历史；运行期间任何新创建或刚被唤醒的会话都会自动回看末尾 `128 KB`，并仅推送时间戳晚于本次服务启动时间的事件，确保快速回复零漏推。

</details>

<details>
<summary><b>Antigravity 的周额度是如何获取的？</b></summary>

Antigravity 本地语言服务器接口只返回 5 小时滚动额度；如果你本机运行了 **GravityHUD** / **AntigravityHUD**，它会定期把官方 5h 与周额度写入 `last-state.json`，`AgentNotifier` 会零子进程开销直接读取复用；若未开启悬浮窗，则自动回退 `ag-pulse` 显示 5h 额度。

</details>

---

## 隐私与安全

- 本项目**不读取、不上传**任何 AI 平台账号凭据或登录 Token。
- `config/secrets.json`、`config/settings.local.json`、`data/`、`logs/` 均已加入 `.gitignore`。
- 处理未发表科研数据或敏感代码时，建议在 `config/settings.local.json` 中开启 `"privacy_mode": "redacted"`。

## License

[MIT](./LICENSE)
