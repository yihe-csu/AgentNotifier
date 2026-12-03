"""Antigravity 生命周期 Hook 适配器（超轻量、非阻塞）。

从 stdin 读取 AGY Hook 事件 JSON，快速追加写入 <AgentNotifier>/data/hook_events.jsonl，
然后立即输出 {} 并退出，确保不阻塞 Agent 执行循环。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path


EVENTS_FILE = Path(__file__).resolve().parents[1] / "data" / "hook_events.jsonl"


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}

    record = {
        "received_at": datetime.now(timezone.utc).isoformat(),
        "source": "agy_hook",
        "payload": payload,
    }
    try:
        EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with EVENTS_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass

    # AGY Hook 协议要求 stdout 输出合法 JSON 对象
    sys.stdout.write("{}\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
