"""无黑窗极速停止脚本（供 Windows 解锁事件触发器通过 pythonw.exe 直接调用）。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


PID_PATH = Path(__file__).resolve().parents[1] / "data" / "notifier.pid"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def main() -> int:
    if not PID_PATH.exists():
        return 0
    try:
        pid_text = PID_PATH.read_text(encoding="utf-8").strip()
        if pid_text.isdigit():
            pid = int(pid_text)
            if pid != os.getpid():
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    creationflags=CREATE_NO_WINDOW,
                )
    except Exception:
        pass
    try:
        PID_PATH.unlink(missing_ok=True)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
