"""CI 冒烟测试用的模拟 Telegram Bot API 服务器（只用标准库）。

bot 设置 TELEGRAM_API_URL=http://<host>:8081/bot 后连到这里，不需要真实 token 和外网：
getMe 返回一个假 bot；getUpdates 第一次返回一条“频道里封禁了一个用户”的 chat_member 更新，
之后等一会儿返回空列表（模拟长轮询）；其他方法一律返回成功。
每个请求打印一行方法名（不打印 token）；封禁 / 解封还打印参数，冒烟测试据此检查同步到了哪个群。
"""

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl

PORT = int(os.environ.get("MOCK_BOT_API_PORT", "8081"))
POLL_DELAY = 1.0
_PATH_RE = re.compile(r"^/bot[^/]+/(\w+)$")

BOT_USER = {
    "id": 1000000001,
    "is_bot": True,
    "first_name": "CI",
    "username": "ci_ban_sync_bot",
    "can_join_groups": True,
    "can_read_all_group_messages": False,
    "supports_inline_queries": False,
}


# 冒烟测试的 CHANNEL_GROUP_MAP 把这个频道映射到群 -1001000000002（ci.yml），不用 getChat 查讨论群
CHANNEL_ID = -1001000000001
BANNED_USER = 4242


def _member(status: str) -> dict:
    user = {"id": BANNED_USER, "is_bot": False, "first_name": "CI spammer"}
    return {"user": user, "status": status, **({"until_date": 0} if status == "kicked" else {})}


BAN_UPDATE = {
    "update_id": 1,
    "chat_member": {
        "chat": {"id": CHANNEL_ID, "type": "channel", "title": "CI channel"},
        "from": {"id": 7, "is_bot": False, "first_name": "CI admin"},
        "date": 0,
        "old_chat_member": _member("member"),
        "new_chat_member": _member("kicked"),
    },
}
_ban_sent = threading.Event()  # 只发一次：bot 确认（offset）之后不再重复


def _params(body: bytes, content_type: str) -> dict:
    if content_type.startswith("application/json"):
        return json.loads(body or b"{}")
    return dict(parse_qsl(body.decode()))


class Handler(BaseHTTPRequestHandler):
    def _respond(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        m = _PATH_RE.match(self.path.split("?", 1)[0])
        if not m:
            self._send(404, {"ok": False, "error_code": 404, "description": "Not Found"})
            return
        method = m.group(1)
        if method in ("banChatMember", "unbanChatMember"):
            params = _params(body, self.headers.get("Content-Type", ""))
            print(f"mock-bot-api: {method} " + " ".join(f"{k}={params[k]}" for k in sorted(params)), flush=True)
        else:
            print(f"mock-bot-api: {method}", flush=True)
        if method == "getMe":
            result = BOT_USER
        elif method == "getUpdates" and not _ban_sent.is_set():
            _ban_sent.set()
            result = [BAN_UPDATE]
        elif method == "getUpdates":
            time.sleep(POLL_DELAY)
            result = []
        else:
            result = True
        self._send(200, {"ok": True, "result": result})

    do_GET = _respond
    do_POST = _respond

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:  # 默认的访问日志会带上含 token 的路径
        pass


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"mock-bot-api: listening on :{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
