"""Codex App 与 Antigravity App 本地会话日志增量解析器。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class AgentEvent:
    agent: str                 # "Codex" | "AGY"
    event_type: str            # "task_started" | "progress" | "final_answer" | "task_complete" | "error"
    session_id: str
    project: str
    text: str
    model: str = ""
    timestamp: str = ""
    user_input: str = ""
    quota_text: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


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


_CODEX_SYSTEM_USER_PREFIXES = (
    "<environment_context",
    "<permissions",
    "<user_instructions",
    "<collaboration_mode",
    "<turn_aborted",
    "# AGENTS.md",
    "<INSTRUCTIONS>",
)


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


def _sanitize_text(text: str, privacy_mode: str = "full") -> str:
    text = text.strip()
    if privacy_mode != "redacted":
        return text
    # 脱敏模式：隐去盘符路径、Linux /home 路径与长代码块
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

    def prime_header(self, max_lines: int = 40, tail_bytes: int = 262144) -> None:
        """读文件头部获取会话元信息，并读末尾少量字节获取最新一轮 model 与用户输入。"""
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
        except OSError:
            pass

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
        if t == "event_msg" and p.get("type") == "user_message" and p.get("message"):
            cand = str(p.get("message")).strip()
            if cand and not cand.startswith(_CODEX_SYSTEM_USER_PREFIXES):
                self.last_user_input = _compact_user_input(_sanitize_text(cand, privacy_mode))
        elif t == "response_item" and p.get("type") == "message" and p.get("role") == "user":
            parts = [
                c.get("text", "")
                for c in (p.get("content") or [])
                if isinstance(c, dict) and c.get("type") in ("input_text", "text")
            ]
            cand = "\n".join(parts).strip()
            if cand and not cand.startswith(_CODEX_SYSTEM_USER_PREFIXES):
                self.last_user_input = _compact_user_input(_sanitize_text(cand, privacy_mode))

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
        ts = str(obj.get("timestamp") or "")

        if t in ("session_meta", "turn_context"):
            self._update_meta_from_line(line)
            return None

        # 过滤 Codex 内部安全审查模型与可选子代理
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
                return None
            if pt == "task_started":
                return AgentEvent(
                    agent="Codex",
                    event_type="task_started",
                    session_id=self.session_id,
                    project=self.project,
                    text="新任务回合已启动",
                    model=self.model,
                    timestamp=ts,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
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
                    timestamp=ts,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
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
            if phase == "commentary":
                return AgentEvent(
                    agent="Codex",
                    event_type="progress",
                    session_id=self.session_id,
                    project=self.project,
                    text=txt,
                    model=self.model,
                    timestamp=ts,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                )
            if phase == "final_answer":
                return AgentEvent(
                    agent="Codex",
                    event_type="final_answer",
                    session_id=self.session_id,
                    project=self.project,
                    text=txt,
                    model=self.model,
                    timestamp=ts,
                    user_input=self.last_user_input,
                    quota_text=self.last_quota_text,
                )

        return None


class AgySessionState:
    """维护单个 Antigravity transcript.jsonl 文件的上下文元数据。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        # brain/<conversation_id>/.system_generated/logs/transcript.jsonl
        try:
            self.session_id = path.parents[2].name
        except IndexError:
            self.session_id = path.parent.name
        self.project = f"AGY-{self.session_id[:8]}"
        self.model = ""
        self.last_user_input = ""

    def prime_header(self, max_lines: int = 20, tail_bytes: int = 262144) -> None:
        """读头部提取项目名，再读末尾 256KB 获取最新一轮 model 与用户输入（不把首轮提问当成最新输入）。"""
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
            if update_user_input:
                extracted = _extract_agy_user_input(content)
                if extracted:
                    self.last_user_input = extracted
            # 尝试从用户输入里提取常见项目名或目录名（如 E:\xxx 或 F:\xxx）
            m = re.search(r"[A-Za-z]:\\([A-Za-z0-9_\-.]+)", content)
            if m and self.project.startswith("AGY-"):
                self.project = m.group(1)

    def parse_line(self, line: str, *, privacy_mode: str = "full") -> AgentEvent | None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return None

        self._inspect_context(line)
        t = obj.get("type")
        ts = str(obj.get("created_at") or "")

        if t == "USER_INPUT":
            return AgentEvent(
                agent="AGY",
                event_type="task_started",
                session_id=self.session_id,
                project=self.project,
                text="收到新指令，开始执行",
                model=self.model,
                timestamp=ts,
                user_input=_sanitize_text(self.last_user_input, privacy_mode),
            )

        if t == "PLANNER_RESPONSE":
            content = obj.get("content")
            if not content:
                return None
            txt = _sanitize_text(str(content), privacy_mode)
            if not txt:
                return None
            has_tools = bool(obj.get("tool_calls"))
            return AgentEvent(
                agent="AGY",
                event_type="progress" if has_tools else "final_answer",
                session_id=self.session_id,
                project=self.project,
                text=txt,
                model=str(obj.get("model") or self.model),
                timestamp=ts,
                user_input=_sanitize_text(self.last_user_input, privacy_mode),
            )

        return None
