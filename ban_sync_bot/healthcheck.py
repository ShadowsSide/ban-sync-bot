"""Docker 健康检查：`python -m ban_sync_bot.healthcheck`。

bot 是长轮询，没有 HTTP 端口；运行时每 HEARTBEAT_INTERVAL 秒更新一次心跳文件（bot.py 的心跳任务）。
心跳超过 BAN_SYNC_BOT_HEARTBEAT_MAX_AGE 秒（默认 120）没更新、或文件不存在，就返回 1（unhealthy）。
健康 = 事件循环没卡死；连不上 Telegram 只记在日志里，不算不健康。只用标准库，不导入 bot 代码。
"""

import os
import time

DEFAULT_HEARTBEAT_FILE = "/tmp/ban-sync-bot-heartbeat"
DEFAULT_MAX_AGE_SECONDS = 120.0
HEARTBEAT_INTERVAL = 30


def heartbeat_path() -> str:
    return os.environ.get("BAN_SYNC_BOT_HEARTBEAT_FILE") or DEFAULT_HEARTBEAT_FILE


def write_heartbeat() -> None:
    path = heartbeat_path()
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{time.time():.0f}\n")


def check(now: float | None = None) -> tuple[bool, str]:
    path = heartbeat_path()
    try:
        max_age = float(os.environ.get("BAN_SYNC_BOT_HEARTBEAT_MAX_AGE") or DEFAULT_MAX_AGE_SECONDS)
    except ValueError:
        max_age = DEFAULT_MAX_AGE_SECONDS
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return False, f"no heartbeat file at {path} (bot not running yet?)"
    age = (time.time() if now is None else now) - mtime
    if age > max_age:
        return False, f"heartbeat is {age:.0f}s old (limit {max_age:.0f}s): event loop stuck?"
    return True, f"heartbeat {age:.0f}s ago"


def main() -> int:
    ok, message = check()
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
