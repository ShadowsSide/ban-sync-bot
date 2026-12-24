# ban-sync-bot

频道里有人被封禁 / 解封时，在对应的群里也封禁（删除消息）/ 解封。通用约定见上一级的 `tg-bot/CLAUDE.md`；这里只写本仓库特有的。

## 结构

- `ban_sync_bot/bot.py`：`on_chat_member` 处理频道的 `chat_member` 更新；`GroupResolver` 找对应的群（`CHANNEL_GROUP_MAP` 优先，其次频道绑定的讨论群，查到才缓存）。
- `ban_sync_bot/config.py`：解析 `CHANNEL_GROUP_MAP`，写错时启动报错（`SystemExit`）。
- `ban_sync_bot/healthcheck.py`、`version.py`：和 anti-tracking-bot 同一套写法，环境变量前缀 `BAN_SYNC_BOT_`。
- 不存数据，没有挂载卷；容器根文件系统只读。
- `serverless/`：Telegram Serverless 版（JavaScript，试验），功能相同、代码独立，说明见 `serverless/README.md`；测试在该目录里跑 `npm test`，CI 暂时不跑。改同步逻辑时两边都要改。

## 要点

- `run_polling(allowed_updates=[Update.CHAT_MEMBER])`：Telegram 只发订阅了的更新，去掉它 bot 就什么都收不到（`tests/test_bot.py` 有检查）。
- 环境变量名 `TELEGRAM_BOT_TOKEN`、`CHANNEL_GROUP_MAP` 沿用最早的部署，服务器上已有的 `.env` 不用改。
- 封禁 / 解封和查讨论群都经过 `call_with_retry`：限流按 Telegram 给的秒数等、网络错误间隔翻倍，最多 5 次、总等待 ≤ 60 秒；没权限等错误不重试。Telegram 不重发已经收到的更新，这里失败就漏了。
- `PollingWatch`（在心跳任务里）：库遇到 InvalidToken 会终止轮询任务但进程照常运行、心跳照常更新。按任务名 `POLLING_TASK_NAME` 找到轮询任务，它异常结束就 `stop_running()`，`main` 把 InvalidToken 变成非 0 退出。升级 python-telegram-bot 时任务名变了会被 `test_polling_watch_notices_when_the_real_updater_stops_polling` 发现。
- 日志输出经过 `RedactingFormatter`，token（和它冒号后的密钥部分）一律换成 `***`，包括堆栈：python-telegram-bot 的 DEBUG 日志会打印带 token 的 Bot API 地址。CI 冒烟测试用 `LOG_LEVEL=DEBUG` 跑，再检查 token 不出现在日志里。httpx 的日志级别仍设为 WARNING（每个请求一行，没必要）。用户名用 `%r` 记录，防止换行伪造日志行。

## 测试

`.venv/bin/pytest -q && .venv/bin/ruff check .`。`tests/test_bot.py` 用真实的 telegram 对象构造 `chat_member` 更新，配一个记录请求的假 bot，不需要 token 和网络；容器级别的启动、一次完整的封禁同步（模拟服务器发一条频道封禁，检查 `banChatMember` 的参数）、健康检查、停止在 CI 的冒烟测试里（`ci/mock_bot_api.py`）。

本机直接运行 bot 时，`load_dotenv()` 会从代码目录往上找到仓库根目录的真实 `.env`：已经设置的环境变量不会被覆盖，但没设置的（如 `LOG_LEVEL`）会从那里读。用模拟服务器试运行时把要用的变量都显式设置上（至少 `LOG_LEVEL=INFO`、`TELEGRAM_BOT_TOKEN`、`TELEGRAM_API_URL`）。
