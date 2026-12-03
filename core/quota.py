"""Antigravity 额度获取器（优先零开销复用本地 HUD 状态，回退 ag-pulse）。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AGPULSE_SCRIPT = (
    Path.home()
    / ".gemini"
    / "config"
    / "plugins"
    / "ag-pulse"
    / "skills"
    / "ag-pulse"
    / "scripts"
    / "agpulse.mjs"
)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _format_iso_local(iso_str: str, *, include_date: bool = False) -> str:
    if not iso_str:
        return ""
    try:
        s = iso_str.strip()
        if s.startswith("1970-01-01"):
            return ""
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.year <= 1971:
            return ""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local_dt = dt.astimezone()
        if include_date:
            return local_dt.strftime("%m-%d %H:%M")
        now_local = datetime.now().astimezone()
        if local_dt.date() == now_local.date():
            return local_dt.strftime("%H:%M")
        return local_dt.strftime("%m-%d %H:%M")
    except Exception:
        return ""


def _norm_model_name(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _is_claude_or_gpt(model_name: str) -> bool:
    low = model_name.lower()
    return any(k in low for k in ("claude", "sonnet", "opus", "gpt"))


class AgyQuotaProvider:
    """读取 AGY 5h + 周额度：优先读本地 HUD last-state.json（零子进程开销），过旧时 5h 回退 ag-pulse。"""

    def __init__(self, ttl_sec: float = 60.0, hud_state_paths: list[str] | None = None) -> None:
        self.ttl_sec = ttl_sec
        self._last_agpulse_ts = 0.0
        self._cached_agpulse: dict[str, Any] | None = None
        self._hud_candidates = self._build_hud_candidates(hud_state_paths)

    @staticmethod
    def _build_hud_candidates(configured: list[str] | None) -> list[Path]:
        root = Path(__file__).resolve().parents[1]
        raw: list[Path] = []
        env_path = os.environ.get("GRAVITYHUD_STATE_PATH", "").strip()
        if env_path:
            raw.append(Path(env_path).expanduser())
        for item in configured or []:
            if item:
                raw.append(Path(item).expanduser())
        # 便携式兄弟目录探测（例如 <Tools>/AntigravityHUD 与 <Tools>/AgentNotifier 同级）
        raw.extend([
            root.parent / "AntigravityHUD" / "last-state.json",
            root.parent / "GravityHUD" / "last-state.json",
        ])
        # 去重保持顺序
        seen: set[str] = set()
        result: list[Path] = []
        for p in raw:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                result.append(p)
        return result

    def _read_freshest_hud_state(self) -> tuple[dict[str, Any] | None, float]:
        best_path: Path | None = None
        best_mtime = 0.0
        for p in self._hud_candidates:
            try:
                if p.exists():
                    mt = p.stat().st_mtime
                    if mt > best_mtime:
                        best_mtime = mt
                        best_path = p
            except OSError:
                continue
        if not best_path:
            return None, 0.0
        try:
            data = json.loads(best_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data, best_mtime
        except Exception:
            pass
        return None, 0.0

    def _match_hud_group(self, state: dict[str, Any], model_name: str) -> dict[str, Any] | None:
        groups = state.get("usageGroups")
        if not isinstance(groups, list) or not groups:
            return None
        want_claude = _is_claude_or_gpt(model_name)
        for g in groups:
            if not isinstance(g, dict):
                continue
            gname = str(g.get("name") or "").lower()
            if want_claude and ("claude" in gname or "gpt" in gname):
                return g
            if not want_claude and "gemini" in gname:
                return g
        active = str(state.get("activeGroupName") or "")
        for g in groups:
            if isinstance(g, dict) and str(g.get("name") or "") == active:
                return g
        return groups[0] if isinstance(groups[0], dict) else None

    def _refresh_agpulse_if_needed(self) -> dict[str, Any] | None:
        now = time.time()
        if self._cached_agpulse is not None and (now - self._last_agpulse_ts) < self.ttl_sec:
            return self._cached_agpulse
        if not AGPULSE_SCRIPT.exists():
            return self._cached_agpulse

        node_cmd = shutil.which("node")
        if not node_cmd:
            return self._cached_agpulse
        try:
            proc = subprocess.run(
                [node_cmd, str(AGPULSE_SCRIPT), "status", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4.0,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                if isinstance(data, dict) and isinstance(data.get("quota"), dict) and data["quota"].get("ok"):
                    self._cached_agpulse = data
                    self._last_agpulse_ts = now
        except Exception:
            pass
        return self._cached_agpulse

    def _five_hour_from_agpulse(self, model_name: str) -> tuple[int | None, str]:
        data = self._refresh_agpulse_if_needed()
        if not data:
            return None, ""
        groups = (data.get("quota") or {}).get("groups") or []
        if not isinstance(groups, list) or not groups:
            return None, ""

        target_group: dict[str, Any] | None = None
        norm_target = _norm_model_name(model_name)
        if norm_target:
            for g in groups:
                gname = _norm_model_name(str(g.get("name") or ""))
                if gname and (gname in norm_target or norm_target in gname):
                    target_group = g
                    break
                for m in g.get("models") or []:
                    mlabel = _norm_model_name(str(m.get("label") or ""))
                    if mlabel and (mlabel in norm_target or norm_target in mlabel):
                        target_group = g
                        break
                if target_group:
                    break
        if target_group is None:
            cur = str(data.get("currentGroup") or "")
            for g in groups:
                if str(g.get("name") or "") == cur:
                    target_group = g
                    break
        if target_group is None:
            target_group = groups[0]

        rem = target_group.get("remaining")
        reset_time = str(target_group.get("resetTime") or "")
        if rem is None:
            return None, ""
        return max(0, min(100, round(float(rem) * 100.0))), reset_time

    def get_quota_text(self, model_name: str = "") -> str:
        now = time.time()
        hud_state, hud_mtime = self._read_freshest_hud_state()
        hud_age = (now - hud_mtime) if hud_mtime > 0 else 1e9

        fh_pct: int | None = None
        fh_reset_iso = ""
        wk_pct: int | None = None
        wk_reset_iso = ""

        if hud_state:
            grp = self._match_hud_group(hud_state, model_name)
            if grp:
                fh = grp.get("fiveHour")
                if hud_age <= 300.0 and isinstance(fh, dict) and fh.get("pct") is not None:
                    fh_pct = max(0, min(100, round(float(fh["pct"]))))
                    fh_reset_iso = str(fh.get("resetTime") or "")
                wk = grp.get("weekly")
                if hud_age <= 86400.0 and isinstance(wk, dict) and wk.get("pct") is not None:
                    wk_pct = max(0, min(100, round(float(wk["pct"]))))
                    wk_reset_iso = str(wk.get("resetTime") or "")

        if fh_pct is None:
            fh_pct, fh_reset_iso = self._five_hour_from_agpulse(model_name)

        parts: list[str] = []
        low_warn = False

        if fh_pct is not None:
            if fh_pct <= 10:
                low_warn = True
            rs = _format_iso_local(fh_reset_iso, include_date=False)
            suffix = f"（{rs} 重置）" if rs else ""
            parts.append(f"5h 剩余 {fh_pct}%{suffix}")

        if wk_pct is not None:
            if wk_pct <= 10:
                low_warn = True
            rs = _format_iso_local(wk_reset_iso, include_date=True)
            suffix = f"（{rs} 重置）" if rs else ""
            parts.append(f"周剩余 {wk_pct}%{suffix}")

        if not parts:
            return ""
        prefix = "⚠️ " if low_warn else ""
        return prefix + "｜".join(parts)
