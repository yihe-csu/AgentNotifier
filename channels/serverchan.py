"""Server酱³ (SC3) 推送通道封装（纯标准库，零外部依赖）。"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


SC3_KEY_PATTERN = re.compile(r"^sctp(\d+)t")


def load_sendkey(secrets_path: Path | None = None) -> str:
    """优先从环境变量 AGENT_NOTIFIER_SC3_KEY 读取，否则从 config/secrets.json 加载。"""
    env_key = os.environ.get("AGENT_NOTIFIER_SC3_KEY", "").strip()
    if env_key:
        return env_key

    path = secrets_path or Path(__file__).resolve().parents[1] / "config" / "secrets.json"
    if not path.exists():
        raise FileNotFoundError(
            f"未找到密钥文件 {path}。请复制 config/secrets.example.json 为 config/secrets.json 并填入你的 SendKey，"
            "或设置环境变量 AGENT_NOTIFIER_SC3_KEY。"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    key = (data.get("serverchan3_sendkey") or "").strip()
    if not key or "YOUR_SENDKEY" in key:
        raise ValueError(f"请在 {path} 中配置有效的 Server酱³ SendKey（格式：sctp<uid>t...）。")
    return key


def build_sc3_url(sendkey: str) -> str:
    match = SC3_KEY_PATTERN.match(sendkey)
    if not match:
        raise ValueError("Invalid ServerChan3 SendKey format (expected prefix 'sctp<uid>t').")
    uid = match.group(1)
    return f"https://{uid}.push.ft07.com/send/{sendkey}.send"


def send_sc3(
    title: str,
    desp: str = "",
    *,
    short: str = "",
    tags: str = "",
    sendkey: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """使用 Python 标准库 urllib 发送 Server酱³ 推送。"""
    key = sendkey or load_sendkey()
    url = build_sc3_url(key)

    payload: dict[str, Any] = {
        "title": title[:64],
        "desp": desp,
    }
    if short:
        payload["short"] = short[:128]
    if tags:
        payload["tags"] = tags

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json;charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return {"code": exc.code, "error": f"HTTPError: {exc.reason}", "body": raw}
    except Exception as exc:  # noqa: BLE001
        return {"code": -1, "error": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":
    result = send_sc3(
        title="AgentNotifier 连通性测试",
        desp=(
            "推送通道测试成功！如果你在锁屏且未开启代理的情况下收到本消息，说明 Server酱³ 通道已打通。\n\n"
            "---\n\n"
            "**来源**：AgentNotifier 本地测试  \n"
            "**通道**：Server酱³（系统级推送）"
        ),
        short="AgentNotifier 手机推送连通性测试",
        tags="AgentNotifier|测试",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
