"""AgentNotifier 后台监听与推送守护进程。

功能：
1. 增量监听 Codex App (rollout-*.jsonl) 与 Antigravity App (transcript.jsonl) 活跃会话文件，
   首次启动自动 seek 到末尾，不重发历史，大文件（如 >1GB）也能毫秒级启动。
2. 增量监听 Hook 事件文件 (data/hook_events.jsonl)，捕获 AGY Stop 的 fullyIdle / error 状态。
3. 支持四种推送模式：realtime / smart(默认: 聚合进展 + 重要事件立即推送) / digest / final_only。
4. 内置内容哈希去重与本地 JSONL 失败重试队列。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from channels.serverchan import send_sc3  # noqa: E402
from core.parsers import AgentEvent, AgySessionState, CodexSessionState  # noqa: E402
from core.quota import AgyQuotaProvider  # noqa: E402


SETTINGS_PATH = ROOT_DIR / "config" / "settings.json"
LOCAL_SETTINGS_PATH = ROOT_DIR / "config" / "settings.local.json"
HOOK_EVENTS_PATH = ROOT_DIR / "data" / "hook_events.jsonl"
RETRY_QUEUE_PATH = ROOT_DIR / "data" / "retry_queue.jsonl"
PID_PATH = ROOT_DIR / "data" / "notifier.pid"
LOG_PATH = ROOT_DIR / "logs" / "notifier.log"


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except OSError:
            pass
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def rotate_text_file(path: Path, *, max_bytes: int = 2 * 1024 * 1024, keep_lines: int = 1000) -> None:
    """当日志或事件文件超过 max_bytes 时，自动截断保留最新 keep_lines 行，避免长期运行无限膨胀。"""
    try:
        if not path.exists() or path.stat().st_size <= max_bytes:
            return
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        trimmed = lines[-keep_lines:]
        path.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
    except OSError:
        pass


def load_settings() -> dict[str, Any]:
    cfg = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    if LOCAL_SETTINGS_PATH.exists():
        try:
            override = json.loads(LOCAL_SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(override, dict):
                cfg.update(override)
        except Exception:
            pass
    return cfg


def _clean_preview(text: str, max_chars: int = 110) -> str:
    """清理 Markdown 语法和 file:// 链接，让手机通知栏缩略预览更清晰。"""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    s = re.sub(r"[#*_`>]+", "", s)
    s = " ".join(s.split())
    if len(s) > max_chars:
        s = s[: max_chars - 1] + "…"
    return s


def _build_desp(
    body: str,
    ev: AgentEvent,
    *,
    status_label: str = "",
    extra_note: str = "",
    max_chars: int = 3500,
) -> str:
    """正文置顶，模型/状态/用户输入放在尾部，确保 App 列表缩略直接展示输出内容。"""
    footer_items: list[str] = []
    if ev.user_input:
        footer_items.append(f"**我的输入**：{ev.user_input}")
    if ev.model:
        footer_items.append(f"**模型**：`{ev.model}`")
    if status_label:
        footer_items.append(f"**状态**：{status_label}")
    if ev.duration_text:
        footer_items.append(f"**耗时**：{ev.duration_text}")
    if ev.quota_text:
        footer_items.append(f"**额度**：{ev.quota_text}")
    if "fully_idle" in ev.meta:
        idle_str = "Fully Idle" if ev.meta["fully_idle"] else "仍有后台任务运行中"
        footer_items.append(f"**后台**：{idle_str}")
    if ev.meta.get("termination_reason"):
        footer_items.append(f"**原因**：`{ev.meta['termination_reason']}`")
    if extra_note:
        footer_items.append(f"*{extra_note}*")

    footer = "\n\n---\n\n" + "  \n".join(footer_items)
    body_clean = body.strip()
    budget = max(200, max_chars - len(footer))
    if len(body_clean) > budget:
        body_clean = body_clean[: budget - 20] + "\n\n...(正文较长已截断)"
    return body_clean + footer


class Deduplicator:
    """短时间窗口内按 (agent, session_id, 内容哈希) 去重，防止 final_answer 与 task_complete 重复推送。"""

    def __init__(self, ttl_sec: float = 180.0) -> None:
        self.ttl_sec = ttl_sec
        self._seen: dict[str, float] = {}

    def is_duplicate(self, agent: str, session_id: str, text: str) -> bool:
        now = time.time()
        # 定期清理过期项
        if len(self._seen) > 1000:
            self._seen = {k: t for k, t in self._seen.items() if now - t < self.ttl_sec}
        norm = " ".join(text.strip().split())[:600]
        digest = hashlib.sha256(f"{agent}|{session_id}|{norm}".encode("utf-8")).hexdigest()[:24]
        prev = self._seen.get(digest)
        if prev is not None and (now - prev) < self.ttl_sec:
            return True
        self._seen[digest] = now
        return False


def _parse_iso_ts(ts_str: str) -> float | None:
    if not ts_str:
        return None
    try:
        s = ts_str.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


class FileTailer:
    """以二进制模式只读取文件新增完整行，避免文本模式 next()+tell() 冲突与偏移错位。"""

    def __init__(self, path: Path, seek_end: bool = True, lookback_bytes: int = 0) -> None:
        self.path = path
        self.offset = 0
        if path.exists():
            try:
                size = path.stat().st_size
                if seek_end:
                    self.offset = size
                elif lookback_bytes > 0 and size > lookback_bytes:
                    # 对刚被唤醒的大型历史会话，只回看末尾 lookback_bytes 字节并对齐到下一行
                    self.offset = size - lookback_bytes
                    with path.open("rb") as fh:
                        fh.seek(self.offset)
                        fh.readline()
                        self.offset = fh.tell()
            except OSError:
                self.offset = 0

    def read_new_lines(self) -> list[str]:
        if not self.path.exists():
            return []
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self.offset:
            self.offset = 0
        if size == self.offset:
            return []
        try:
            with self.path.open("rb") as fh:
                fh.seek(self.offset)
                chunk = fh.read(size - self.offset)
        except OSError as exc:
            log(f"读取增量日志失败 {self.path.name}: {exc}")
            return []

        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            return []
        complete = chunk[: last_nl + 1]
        self.offset += len(complete)
        return complete.decode("utf-8", errors="replace").splitlines()


class NotifierDaemon:
    def __init__(self, settings: dict[str, Any], dry_run: bool = False) -> None:
        self.settings = settings
        self.dry_run = dry_run
        self.dedup = Deduplicator(ttl_sec=180.0)
        self.codex_tailers: dict[Path, tuple[FileTailer, CodexSessionState]] = {}
        self.agy_tailers: dict[Path, tuple[FileTailer, AgySessionState]] = {}
        self.hook_tailer = FileTailer(HOOK_EVENTS_PATH, seek_end=True)

        # 聚合缓冲区：key = (agent, session_id)
        self.progress_buffer: dict[tuple[str, str], list[AgentEvent]] = defaultdict(list)
        self.buffer_first_ts: dict[tuple[str, str], float] = {}
        self.last_scan_ts = 0.0
        self.last_retry_ts = 0.0
        self.last_rotate_ts = 0.0
        self.daemon_start_ts = time.time()
        self._initial_scan_done = False
        self.agy_quota = AgyQuotaProvider(
            ttl_sec=60.0,
            hud_state_paths=settings.get("agy_hud_state_paths"),
        )
        self.latest_codex_quota = ""
        self.verified_projects: dict[str, str] = {}

    def _discover_active_files(self) -> None:
        now = time.time()
        disc_sec = float(self.settings.get("discovery_interval_sec", 20.0))
        if self._initial_scan_done and (now - self.last_scan_ts < disc_sec):
            return
        self.last_scan_ts = now
        is_initial = not self._initial_scan_done
        cutoff = now - float(self.settings.get("active_file_lookback_hours", 168)) * 3600.0

        # 1. Codex 活跃会话
        codex_root = Path(self.settings.get("codex_sessions_dir", "~/.codex/sessions")).expanduser()
        if codex_root.exists():
            try:
                for p in codex_root.rglob("*.jsonl"):
                    if p in self.codex_tailers:
                        continue
                    try:
                        if p.stat().st_mtime < cutoff:
                            continue
                    except OSError:
                        continue
                    state = CodexSessionState(p)
                    state.prime_header()
                    if state.last_quota_text and not self.latest_codex_quota:
                        self.latest_codex_quota = state.last_quota_text
                    # 首次启动跳到末尾；运行期间新发现/刚唤醒的文件回看末尾 128KB，避免漏掉快速完成的回复
                    tailer = FileTailer(p, seek_end=is_initial, lookback_bytes=0 if is_initial else 131072)
                    self.codex_tailers[p] = (tailer, state)
                    if not state.is_guardian:
                        log(f"跟踪 Codex 会话: {p.name} (project={state.project}, subagent={state.is_subagent}, initial={is_initial})")
            except OSError:
                pass

        # 2. AGY 活跃 transcript.jsonl
        agy_root = Path(self.settings.get("agy_brain_dir", "~/.gemini/antigravity/brain")).expanduser()
        if agy_root.exists():
            try:
                for p in agy_root.glob("*/.system_generated/logs/transcript.jsonl"):
                    if p in self.agy_tailers:
                        continue
                    try:
                        if p.stat().st_mtime < cutoff:
                            continue
                    except OSError:
                        continue
                    state = AgySessionState(p)
                    state.prime_header()
                    tailer = FileTailer(p, seek_end=is_initial, lookback_bytes=0 if is_initial else 131072)
                    self.agy_tailers[p] = (tailer, state)
                    log(f"跟踪 AGY 会话: {state.session_id[:8]} (project={state.project}, initial={is_initial})")
            except OSError:
                pass

        self._initial_scan_done = True

    def _enqueue_retry(self, payload: dict[str, Any]) -> None:
        RETRY_QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with RETRY_QUEUE_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def _process_retry_queue(self) -> None:
        now = time.time()
        if now - self.last_retry_ts < 30.0 or not RETRY_QUEUE_PATH.exists():
            return
        self.last_retry_ts = now
        try:
            lines = RETRY_QUEUE_PATH.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        if not lines:
            return
        remaining: list[str] = []
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            attempts = int(item.get("attempts", 0))
            if attempts >= 5:
                log(f"放弃重试超限消息: {item.get('title')}")
                continue
            res = send_sc3(
                title=item["title"],
                desp=item["desp"],
                short=item.get("short", ""),
                tags=item.get("tags", ""),
            )
            if res.get("code") == 0:
                log(f"重试推送成功: {item['title']}")
            else:
                item["attempts"] = attempts + 1
                remaining.append(json.dumps(item, ensure_ascii=False))
        RETRY_QUEUE_PATH.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")

    def _dispatch_push(self, title: str, desp: str, short: str, tags: str) -> None:
        max_chars = int(self.settings.get("max_desp_chars", 3500))
        if len(desp) > max_chars:
            desp = desp[: max_chars - 24] + "\n\n...(正文较长已截断)"
        if self.dry_run:
            log(f"[DRY-RUN] title={title} | tags={tags} | short={short[:60]}\n{desp[:300]}")
            return
        res = send_sc3(title=title, desp=desp, short=short, tags=tags)
        if res.get("code") == 0:
            log(f"推送成功: {title} (pushid={res.get('data', {}).get('pushid')})")
        else:
            log(f"推送失败，加入重试队列: {title} -> {res}")
            self._enqueue_retry({
                "title": title,
                "desp": desp,
                "short": short,
                "tags": tags,
                "attempts": 1,
            })

    def _enrich_quota(self, ev: AgentEvent) -> None:
        if ev.agent == "Codex":
            if ev.quota_text:
                self.latest_codex_quota = ev.quota_text
            elif self.latest_codex_quota:
                ev.quota_text = self.latest_codex_quota
        elif ev.agent == "AGY" and not ev.quota_text:
            ev.quota_text = self.agy_quota.get_quota_text(ev.model)

    def _flush_progress_for(self, key: tuple[str, str], reason: str = "聚合进展") -> None:
        events = self.progress_buffer.pop(key, [])
        self.buffer_first_ts.pop(key, None)
        if not events:
            return
        latest = events[-1]
        self._enrich_quota(latest)
        max_chars = int(self.settings.get("max_desp_chars", 3500))
        chunks: list[str] = []
        for idx, ev in enumerate(events[-6:], start=1):
            snippet = ev.text.strip()
            if len(snippet) > 600:
                snippet = snippet[:600] + "..."
            chunks.append(f"{idx}. {snippet}" if len(events) > 1 else snippet)
        body = "\n\n".join(chunks)
        desp = _build_desp(
            body,
            latest,
            status_label=f"{reason}（{len(events)}条）",
            max_chars=max_chars,
        )
        self._dispatch_push(
            title=f"[{latest.agent}] 阶段进展 | {latest.project}",
            desp=desp,
            short=_clean_preview(latest.text),
            tags=f"{latest.agent}|进展|{latest.project}",
        )

    def _handle_event(self, ev: AgentEvent) -> None:
        # 过滤早于本次守护进程启动之前的历史事件（防止动态回看末尾 128KB 时误推旧记录）
        ev_ts = _parse_iso_ts(ev.timestamp)
        if ev_ts is not None and ev_ts < (self.daemon_start_ts - 5.0):
            return

        mode = self.settings.get("push_mode", "smart")
        min_chars = int(self.settings.get("min_progress_chars", 15))
        max_chars = int(self.settings.get("max_desp_chars", 3500))

        if ev.event_type == "task_started" and not self.settings.get("push_task_started", False):
            return

        if ev.event_type == "progress" and len(ev.text.strip()) < min_chars:
            return

        if self.dedup.is_duplicate(ev.agent, ev.session_id, ev.text):
            return

        key = (ev.agent, ev.session_id)

        # 关键终态/异常/人工确认事件：0 秒立即推送（正文置顶，模型/耗时/额度/输入放尾部）
        if ev.event_type in ("task_complete", "final_answer", "error", "need_approval"):
            self._enrich_quota(ev)
            buffered = self.progress_buffer.pop(key, [])
            self.buffer_first_ts.pop(key, None)
            label_map = {
                "task_complete": "任务完成",
                "final_answer": "本轮输出完成",
                "error": "执行异常",
                "need_approval": "需要人工确认",
            }
            label = label_map.get(ev.event_type, ev.event_type)
            title_prefix = "⚠️ " if ev.event_type in ("error", "need_approval") else ""
            extra = f"本轮此前共有 {len(buffered)} 条阶段进展已合并。" if buffered else ""
            desp = _build_desp(
                ev.text,
                ev,
                status_label=label,
                extra_note=extra,
                max_chars=max_chars,
            )
            self._dispatch_push(
                title=f"[{ev.agent}] {title_prefix}{label} | {ev.project}",
                desp=desp,
                short=_clean_preview(ev.text),
                tags=f"{ev.agent}|{label}|{ev.project}",
            )
            return

        # 过程进展处理
        if ev.event_type == "progress":
            if mode == "final_only":
                return
            coalesce_sec = float(self.settings.get("realtime_coalesce_sec", 10.0))
            if mode == "realtime" and coalesce_sec <= 0:
                self._enrich_quota(ev)
                desp = _build_desp(
                    ev.text,
                    ev,
                    status_label="实时进展",
                    max_chars=max_chars,
                )
                self._dispatch_push(
                    title=f"[{ev.agent}] 进展 | {ev.project}",
                    desp=desp,
                    short=_clean_preview(ev.text),
                    tags=f"{ev.agent}|进展|{ev.project}",
                )
            else:
                # realtime(带防刷屏短合并) / smart / digest：进入缓冲，由主循环按各自间隔刷出
                if key not in self.buffer_first_ts:
                    self.buffer_first_ts[key] = time.time()
                self.progress_buffer[key].append(ev)

    def _poll_hooks(self) -> None:
        for line in self.hook_tailer.read_new_lines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("source") != "agy_hook":
                continue
            p = rec.get("payload") or {}
            if p.get("hookEventName") != "Stop":
                continue
            conv_id = str(p.get("conversationId") or "unknown")
            ws_paths = p.get("workspacePaths") if isinstance(p.get("workspacePaths"), list) else []
            cwd = str(p.get("cwd") or (ws_paths[0] if ws_paths else "") or "")
            project = Path(cwd.rstrip("\\/")).name if cwd else f"AGY-{conv_id[:8]}"
            if project and not project.startswith("AGY-"):
                self.verified_projects[conv_id] = project
                for _, st in self.agy_tailers.values():
                    if st.session_id == conv_id:
                        st.set_verified_project(project)
            reason = str(p.get("terminationReason") or "")
            err = str(p.get("error") or "")
            fully_idle = bool(p.get("fullyIdle", True))

            if reason == "USER_CANCELED":
                continue
            ev_type = "error" if (reason == "ERROR" or err) else "task_complete"
            summary = f"异常信息：{err}" if err else (
                "本轮执行已停止，所有后台任务已结束。" if fully_idle
                else "本轮执行已暂停，但仍有后台任务在运行。"
            )
            last_input = " ".join(str(p.get("lastUserInput") or "").strip().split())[:160]
            self._handle_event(
                AgentEvent(
                    agent="AGY",
                    event_type=ev_type,
                    session_id=conv_id,
                    project=project,
                    text=summary,
                    model=str(p.get("modelName") or ""),
                    user_input=last_input,
                    meta={"fully_idle": fully_idle, "termination_reason": reason},
                )
            )

    def _maybe_rotate_logs(self) -> None:
        now = time.time()
        if now - self.last_rotate_ts < 3600.0:
            return
        self.last_rotate_ts = now
        rotate_text_file(LOG_PATH, max_bytes=2 * 1024 * 1024, keep_lines=1000)
        rotate_text_file(HOOK_EVENTS_PATH, max_bytes=2 * 1024 * 1024, keep_lines=1000)

    def run_forever(self) -> None:
        self._maybe_rotate_logs()
        mode = str(self.settings.get("push_mode", "realtime"))
        coalesce_sec = float(self.settings.get("realtime_coalesce_sec", 10.0))
        agg_sec = float(self.settings.get("aggregate_interval_sec", 300))
        flush_sec = coalesce_sec if mode == "realtime" else agg_sec
        flush_label = "实时进展" if mode == "realtime" else "定时汇总"
        log(
            f"AgentNotifier 启动 | mode={mode} | flush={flush_sec}s | "
            f"discovery={self.settings.get('discovery_interval_sec', 20.0)}s | dry_run={self.dry_run}"
        )
        include_sub = bool(self.settings.get("include_codex_subagents", False))
        privacy = str(self.settings.get("privacy_mode", "full"))
        poll_sec = float(self.settings.get("poll_interval_sec", 2.0))

        while True:
            self._maybe_rotate_logs()
            self._discover_active_files()
            self._poll_hooks()

            for tailer, state in list(self.codex_tailers.values()):
                if state.is_guardian or (state.is_subagent and not include_sub):
                    continue
                for line in tailer.read_new_lines():
                    ev = state.parse_line(line, include_subagents=include_sub, privacy_mode=privacy)
                    if ev:
                        self._handle_event(ev)

            for tailer, state in list(self.agy_tailers.values()):
                if state.session_id in self.verified_projects and not state.project_verified:
                    state.set_verified_project(self.verified_projects[state.session_id])
                for line in tailer.read_new_lines():
                    ev = state.parse_line(line, privacy_mode=privacy)
                    if ev:
                        self._handle_event(ev)

            now = time.time()
            for key, first_ts in list(self.buffer_first_ts.items()):
                if now - first_ts >= flush_sec:
                    self._flush_progress_for(key, reason=flush_label)

            self._process_retry_queue()
            time.sleep(poll_sec)


def run_test_replay(settings: dict[str, Any], actually_send: bool = False) -> None:
    """从最近一次真实 AGY transcript 抽取阶段进展，验证解析与推送效果。"""
    agy_root = Path(settings.get("agy_brain_dir", "~/.gemini/antigravity/brain")).expanduser()
    transcripts = sorted(
        agy_root.glob("*/.system_generated/logs/transcript.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    sample_events: list[AgentEvent] = []
    for tpath in transcripts[:5]:
        state = AgySessionState(tpath)
        state.prime_header()
        found: list[AgentEvent] = []
        with tpath.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ev = state.parse_line(line, privacy_mode=settings.get("privacy_mode", "full"))
                if ev and ev.event_type == "progress":
                    found.append(ev)
        if found:
            sample_events = found[-2:]
            break

    print(f"抽样到 {len(sample_events)} 条真实 AGY 阶段进展消息：")
    for i, ev in enumerate(sample_events, 1):
        print(f"  [{i}] project={ev.project} model={ev.model} text={ev.text[:120]!r}")

    if actually_send and sample_events:
        daemon = NotifierDaemon(settings, dry_run=False)
        for ev in sample_events:
            daemon.progress_buffer[(ev.agent, ev.session_id)].append(ev)
        daemon._flush_progress_for((sample_events[0].agent, sample_events[0].session_id), reason="真实日志回放测试")


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentNotifier 后台监听与手机推送服务")
    parser.add_argument("--dry-run", action="store_true", help="仅打印推送内容，不调用 Server酱³")
    parser.add_argument("--test-replay", action="store_true", help="回放本机最近真实过程消息进行解析验证")
    parser.add_argument("--send", action="store_true", help="配合 --test-replay 实际发送一条回放通知到手机")
    args = parser.parse_args()

    settings = load_settings()
    if args.test_replay:
        run_test_replay(settings, actually_send=args.send)
        return 0

    # 单实例保护：避免重复触发导致双倍推送
    if PID_PATH.exists():
        try:
            old_pid = int(PID_PATH.read_text(encoding="utf-8").strip())
            if _pid_is_alive(old_pid):
                log(f"检测到已有运行实例 (PID={old_pid})，本次跳过启动。")
                return 0
        except Exception:
            pass

    daemon = NotifierDaemon(settings, dry_run=args.dry_run)
    PID_PATH.parent.mkdir(parents=True, exist_ok=True)
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
    try:
        daemon.run_forever()
    except KeyboardInterrupt:
        log("收到停止信号，AgentNotifier 已退出。")
    finally:
        try:
            if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_PATH.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
