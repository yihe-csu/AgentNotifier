"""Codex App 与 Antigravity App 本地会话日志增量解析器。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class AgentEvent:
    agent: str                 # "Codex" | "AGY"
    event_type: str            # "task_started" | "progress" | "final_answer" | "task_complete" | "need_approval" | "error"
    session_id: str
    project: str
    text: str
    model: str = ""
    timestamp: str = ""
    user_input: str = ""
    quota_text: str = ""
    duration_text: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


_IGNORED_PROJECT_NAMES = {
    "users",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    "temp",
    "tmp",
    "system32",
    "miniconda3",
    "anaconda3",
    "nodejs",
    "git",
}

_CODEX_SYSTEM_USER_PREFIXES = (
    "<environment_context",
    "<permissions",
    "<user_instructions",
    "<collaboration_mode",
    "<turn_aborted",
    "# AGENTS.md",
    "<INSTRUCTIONS>",
)

_CODEX_APPROVAL_EVENTS = {
    "exec_approval_request",
    "apply_patch_approval_request",
    "request_user_input",
    "permission_request",
}


def parse_iso_timestamp(ts_str: str) -> float | None:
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


def format_duration(start_ts: float | None, end_ts: float | None) -> str:
    if start_ts is None or end_ts is None:
        return ""
    sec = int(round(end_ts - start_ts))
    if sec < 1 or sec > 86400:
        return ""
    if sec < 60:
        return f"{sec}s"
    mins, rem_s = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem_s:02d}s"
    hrs, rem_m = divmod(mins, 60)
    return f"{hrs}h {rem_m:02d}m {rem_s:02d}s"


def _format_reset_ts(ts: Any, *, include_date: bool = False) -> str:
    try:
        dt = datetime.fromtimestamp(float(ts))
        return dt.strftime("%m-%d %H:%M") if include_date else dt.strftime("%H:%M")
    except Exception:
        return ""


def format_codex_rate_limits(rate_limits: Any) -> str:
    """将 Codex token_count.rate_limits 格式化为易读的 5h + 周剩余额度字符串。"""
    if not isinstance(rate_limits, dict):
        return ""
    parts: list[str] = []
    low_warn = False

    primary = rate_limits.get("primary")
    if isinstance(primary, dict) and primary.get("used_percent") is not None:
        rem = max(0, min(100, round(100.0 - float(primary["used_percent"]))))
        if rem <= 10:
            low_warn = True
        reset_s = _format_reset_ts(primary.get("resets_at"), include_date=False)
        suffix = f"（{reset_s} 重置）" if reset_s else ""
        parts.append(f"5h 剩余 {rem}%{suffix}")

    secondary = rate_limits.get("secondary")
    if isinstance(secondary, dict) and secondary.get("used_percent") is not None:
        rem = max(0, min(100, round(100.0 - float(secondary["used_percent"]))))
        if rem <= 10:
            low_warn = True
        reset_s = _format_reset_ts(secondary.get("resets_at"), include_date=True)
        suffix = f"（{reset_s} 重置）" if reset_s else ""
        parts.append(f"周剩余 {rem}%{suffix}")

    if not parts:
        return ""
    prefix = "⚠️ " if low_warn else ""
    return prefix + "｜".join(parts)


def _compact_user_input(text: str, max_chars: int = 160) -> str:
    s = " ".join(text.strip().split())
    if len(s) > max_chars:
        s = s[: max_chars - 1] + "…"
    return s


def _extract_agy_user_input(content: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", content)
    if m:
        return _compact_user_input(m.group(1))
    stripped = content.strip()
    if stripped.startswith("<SYSTEM_MESSAGE>"):
        return ""
    return _compact_user_input(stripped)


def _project_from_cwd(cwd: str | None) -> str:
    if not cwd:
        return "未命名项目"
    clean = cwd.rstrip("\\/")
    name = Path(clean).name
    return name or clean


def _extract_project_from_text(content: str) -> str:
    """从文本中提取非系统目录的 Windows 项目目录名，避免误抓 Users / Windows 等。"""
    for m in re.finditer(r"[A-Za-z]:\\([A-Za-z0-9_\-.]+)", content):
        cand = m.group(1).strip()
        if cand and cand.lower() not in _IGNORED_PROJECT_NAMES:
            return cand
    return ""


def _sanitize_text(text: str, privacy_mode: str = "full") -> str:
    text = text.strip()
    if privacy_mode != "redacted":
        return text
    text = re.sub(r"```[\s\S]*?```", "[代码块已脱敏]", text)
    text = re.sub(r"[A-Za-z]:\\[^\s`\"'()]+", "[本地路径]", text)
    text = re.sub(r"/home/[^\s`\"'()]+", "[服务器路径]", text)
    return text


class CodexSessionState:
    """维护单个 Codex rollout-*.jsonl 文件的上下文元数据。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.session_id = path.stem
        self.cwd = ""
        self.project = "Codex"
        self.model = ""
        self.thread_source = ""
        self.is_subagent = False
        self.is_guardian = False
        self.last_user_input = ""
        self.last_quota_text = ""
        self.turn_start_ts: float | None = None

    def prime_header(self, max_lines: int = 40, tail_bytes: int = 262144) -> None:
        """读文件头部获取会话元信息，并读末尾少量字节获取最新一轮 model、用户输入、耗时起点与额度。"""
        try:
            with self.path.open("r", encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh):
                    if i >= max_lines:
                        break
                    self._update_meta_from_line(line)
        except OSError:
            pass

        try:
            size = self.path.stat().st_size
            with self.path.open("rb") as fh:
                if size > tail_bytes:
                    fh.seek(size - tail_bytes)
                    fh.readline()
                tail_lines = fh.read().decode("utf-8", errors="replace").splitlines()
            for line in tail_lines:
                self._update_meta_from_line(line)
                self._extract_user_input_from_line(line)
                self._extract_quota_from_line(line)
                self._extract_turn_start_from_line(line)
        except OSError:
            pass

    def _extract_turn_start_from_line(self, line: str) -> None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return
        ts = parse_iso_timestamp(str(obj.get("timestamp") or ""))
        if ts is None:
            return
        t = obj.get("type")
        p = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if t == "event_msg" and p.get("type") == "task_started":
            self.turn_start_ts = ts

    def _extract_quota_from_line(self, line: str) -> None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return
        if obj.get("type") == "event_msg":
            p = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
            if p.get("type") == "token_count" and p.get("rate_limits"):
                q = format_codex_rate_limits(p.get("rate_limits"))
                if q:
                    self.last_quota_text = q

    def _extract_user_input_from_line(self, line: str, privacy_mode: str = "full") -> None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return
        t = obj.get("type")
        p = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        ts = parse_iso_timestamp(str(obj.get("timestamp") or ""))
        if t == "event_msg" and p.get("type") == "user_message" and p.get("message"):
            cand = str(p.get("message")).strip()
            if cand and not cand.startswith(_CODEX_SYSTEM_USER_PREFIXES):
                self.last_user_input = _compact_user_input(_sanitize_text(cand, privacy_mode))
                if ts is not None:
                    self.turn_start_ts = ts
        elif t == "response_item" and p.get("type") == "message" and p.get("role") == "user":
            parts = [
                c.get("text", "")
                for c in (p.get("content") or [])
                if isinstance(c, dict) and c.get("type") in ("input_text", "text")
            ]
            cand = "\n".join(parts).strip()
            if cand and not cand.startswith(_CODEX_SYSTEM_USER_PREFIXES):
                self.last_user_input = _compact_user_input(_sanitize_text(cand, privacy_mode))
                if ts is not None:
                    self.turn_start_ts = ts

    def _update_meta_from_line(self, line: str) -> None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return
        t = obj.get("type")
        p = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if t == "session_meta":
            if p.get("id"):
                self.session_id = str(p["id"])
            if p.get("cwd"):
                self.cwd = str(p["cwd"])
                self.project = _project_from_cwd(self.cwd)
            ts = str(p.get("thread_source") or "")
            self.thread_source = ts
            if ts == "guardian_review":
                self.is_guardian = True
            if ts == "subagent" or p.get("parent_thread_id"):
                self.is_subagent = True
        elif t == "turn_context":
            if p.get("cwd"):
                self.cwd = str(p["cwd"])
                self.project = _project_from_cwd(self.cwd)
            if p.get("model"):
                self.model = str(p["model"])
                if "auto-review" in self.model:
                    self.is_guardian = True

    def parse_line(
        self,
        line: str,
        *,
        include_subagents: bool = False,
        privacy_mode: str = "full",
    ) -> AgentEvent | None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return None

        t = obj.get("type")
        p = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        ts_str = str(obj.get("timestamp") or "")
        ev_ts = parse_iso_timestamp(ts_str)

        if t in ("session_meta", "turn_context"):
            self._update_meta_from_line(line)
            return None

        if self.is_guardian or "auto-review" in self.model:
            return None
        if self.is_subagent and not include_subagents:
            return None

        if t == "event_msg":
            pt = p.get("type")
            if pt == "token_count" and p.get("rate_limits"):
                q = format_codex_rate_limits(p.get("rate_limits"))
                if q:
                    self.last_quota_text = q
                return None
            if pt == "user_message" and p.get("message"):
                cand = str(p.get("message")).strip()
                if cand and not cand.startswith(_CODEX_SYSTEM_USER_PREFIXES):
                    self.last_user_input = _compact_user_input(_sanitize_text(cand, privacy_mode))
                    if ev_ts is not None:
                        self.turn_start_ts = ev_ts
                return None
            if pt == "task_started":
                if ev_ts is not None:
                    self.turn_start_ts = ev_ts
                return AgentEvent(
                    agent="Codex",
                    event_type="task_started",
                    session_id=self.session_id,
                    project=self.project,
                    text="新任务回合已启动",
                    model=self.model,
                    timestamp=ts_str,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                )
            if pt in _CODEX_APPROVAL_EVENTS:
                reason = _sanitize_text(
                    str(p.get("reason") or p.get("command") or p.get("message") or "Codex 正在等待你的授权或输入确认。"),
                    privacy_mode,
                )
                return AgentEvent(
                    agent="Codex",
                    event_type="need_approval",
                    session_id=self.session_id,
                    project=self.project,
                    text=reason,
                    model=self.model,
                    timestamp=ts_str,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                    duration_text=format_duration(self.turn_start_ts, ev_ts),
                )
            if pt == "task_complete":
                last_msg = _sanitize_text(str(p.get("last_agent_message") or ""), privacy_mode)
                return AgentEvent(
                    agent="Codex",
                    event_type="task_complete",
                    session_id=self.session_id,
                    project=self.project,
                    text=last_msg or "本轮执行已结束",
                    model=self.model,
                    timestamp=ts_str,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                    duration_text=format_duration(self.turn_start_ts, ev_ts),
                )

        if t == "response_item" and p.get("type") == "function_call" and p.get("name") == "request_user_input":
            return AgentEvent(
                agent="Codex",
                event_type="need_approval",
                session_id=self.session_id,
                project=self.project,
                text="Codex 发起了一项交互提问，正在等待你的回复或选择。",
                model=self.model,
                timestamp=ts_str,
                user_input=self.last_user_input,
                quota_text=self.last_quota_text,
                duration_text=format_duration(self.turn_start_ts, ev_ts),
            )

        if t == "response_item" and p.get("type") == "message" and p.get("role") == "user":
            parts = [
                c.get("text", "")
                for c in (p.get("content") or [])
                if isinstance(c, dict) and c.get("type") in ("input_text", "text")
            ]
            cand = "\n".join(parts).strip()
            if cand and not cand.startswith(_CODEX_SYSTEM_USER_PREFIXES):
                self.last_user_input = _compact_user_input(_sanitize_text(cand, privacy_mode))
                if ev_ts is not None:
                    self.turn_start_ts = ev_ts
            return None

        if t == "response_item" and p.get("type") == "message" and p.get("role") == "assistant":
            phase = p.get("phase")
            parts = [
                c.get("text", "")
                for c in (p.get("content") or [])
                if isinstance(c, dict) and c.get("type") == "output_text"
            ]
            txt = _sanitize_text("\n".join(parts), privacy_mode)
            if not txt:
                return None
            dur = format_duration(self.turn_start_ts, ev_ts)
            if phase == "commentary":
                return AgentEvent(
                    agent="Codex",
                    event_type="progress",
                    session_id=self.session_id,
                    project=self.project,
                    text=txt,
                    model=self.model,
                    timestamp=ts_str,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                    duration_text=dur,
                )
            if phase == "final_answer":
                return AgentEvent(
                    agent="Codex",
                    event_type="final_answer",
                    session_id=self.session_id,
                    project=self.project,
                    text=txt,
                    model=self.model,
                    timestamp=ts_str,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                    duration_text=dur,
                )

        return None


class AgySessionState:
    """维护单个 Antigravity transcript.jsonl 文件的上下文元数据。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self.session_id = path.parents[2].name
        except IndexError:
            self.session_id = path.parent.name
        self.project = f"AGY-{self.session_id[:8]}"
        self.project_verified = False
        self.model = ""
        self.last_user_input = ""
        self.turn_start_ts: float | None = None

    def set_verified_project(self, project: str) -> None:
        if project and project.lower() not in _IGNORED_PROJECT_NAMES:
            self.project = project
            self.project_verified = True

    def prime_header(self, max_lines: int = 20, tail_bytes: int = 262144) -> None:
        """读头部提取项目名，再读末尾 256KB 获取最新一轮 model、用户输入与耗时起点。"""
        try:
            with self.path.open("r", encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh):
                    if i >= max_lines:
                        break
                    self._inspect_context(line, update_user_input=False)
        except OSError:
            pass

        try:
            size = self.path.stat().st_size
            with self.path.open("rb") as fh:
                if size > tail_bytes:
                    fh.seek(size - tail_bytes)
                    fh.readline()
                tail_lines = fh.read().decode("utf-8", errors="replace").splitlines()
            for line in tail_lines:
                self._inspect_context(line, update_user_input=True)
        except OSError:
            pass

    def _inspect_context(self, line: str, *, update_user_input: bool = True) -> None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return
        if obj.get("model"):
            self.model = str(obj["model"])
        if obj.get("type") == "USER_INPUT" and obj.get("content"):
            content = str(obj["content"])
            extracted = _extract_agy_user_input(content)
            if update_user_input and extracted:
                self.last_user_input = extracted
                ts = parse_iso_timestamp(str(obj.get("created_at") or ""))
                if ts is not None:
                    self.turn_start_ts = ts
            if not self.project_verified and self.project.startswith("AGY-"):
                cand = _extract_project_from_text(content)
                if cand:
                    self.project = cand

    def parse_line(self, line: str, *, privacy_mode: str = "full") -> AgentEvent | None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return None

        self._inspect_context(line)
        t = obj.get("type")
        ts_str = str(obj.get("created_at") or "")
        ev_ts = parse_iso_timestamp(ts_str)
        status = str(obj.get("status") or "").upper()

        if t == "USER_INPUT":
            return AgentEvent(
                agent="AGY",
                event_type="task_started",
                session_id=self.session_id,
                project=self.project,
                text="收到新指令，开始执行",
                model=self.model,
                timestamp=ts_str,
                user_input=_sanitize_text(self.last_user_input, privacy_mode),
            )

        if t == "PLANNER_RESPONSE":
            tool_calls = obj.get("tool_calls") or []
            model_name = str(obj.get("model") or self.model)
            dur = format_duration(self.turn_start_ts, ev_ts)
            user_in = _sanitize_text(self.last_user_input, privacy_mode)

            # 检测是否向用户发起了交互式提问或可执行计划确认
            needs_confirm = status in ("WAITING", "WAITING_FOR_USER")
            confirm_reason = ""
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                tname = str(tc.get("name") or "")
                args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                if tname == "ask_question":
                    needs_confirm = True
                    qs = args.get("questions")
                    if isinstance(qs, list) and qs and isinstance(qs[0], dict) and qs[0].get("question"):
                        confirm_reason = f"等待你回答问题：{qs[0]['question']}"
                    else:
                        confirm_reason = "Agent 发起了多选/确认提问，正在等待你的回复。"
                    break
                am = args.get("ArtifactMetadata")
                if isinstance(am, dict) and am.get("RequestFeedback") is True:
                    needs_confirm = True
                    confirm_reason = "Agent 生成了待确认的执行计划，正在等待你点击 Proceed 确认。"
                    break

            content = obj.get("content")
            txt = _sanitize_text(str(content), privacy_mode) if content else ""

            if needs_confirm:
                body = txt or confirm_reason or "Antigravity 正在等待你的人工确认。"
                return AgentEvent(
                    agent="AGY",
                    event_type="need_approval",
                    session_id=self.session_id,
                    project=self.project,
                    text=body,
                    model=model_name,
                    timestamp=ts_str,
                    user_input=user_in,
                    duration_text=dur,
                )

            if not txt:
                return None
            has_tools = bool(tool_calls)
            return AgentEvent(
                agent="AGY",
                event_type="progress" if has_tools else "final_answer",
                session_id=self.session_id,
                project=self.project,
                text=txt,
                model=model_name,
                timestamp=ts_str,
                user_input=user_in,
                duration_text=dur,
            )

        return None
