"""CI 冒烟测试用的模拟 Telegram Bot API 服务器（只用标准库）。

bot 设置 TELEGRAM_API_URL=http://<host>:8081/bot 后连到这里，不需要真实 token 和外网：
getMe 返回一个假 bot，getUpdates 等一会儿返回空列表（模拟长轮询），其他方法一律返回成功。
每个请求打印一行方法名，方便在日志里看 bot 调用了什么（不打印 token）。
"""

import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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


class Handler(BaseHTTPRequestHandler):
    def _respond(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        m = _PATH_RE.match(self.path.split("?", 1)[0])
        if not m:
            self._send(404, {"ok": False, "error_code": 404, "description": "Not Found"})
            return
        method = m.group(1)
        print(f"mock-bot-api: {method}", flush=True)
        if method == "getMe":
            result = BOT_USER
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
