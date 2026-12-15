"""Telegram bot 入口：频道里有人被封禁或解封时，在对应的群里做同样的操作。

对应的群：先看 CHANNEL_GROUP_MAP 里的静态映射，没有就查频道设置里绑定的讨论群（结果缓存在内存里，
换绑讨论群后重启生效）。机器人要在频道里当管理员才收得到成员变化，在群里要有“封禁成员”和“删除消息”权限。
"""

import asyncio
import contextlib
import datetime
import logging
import os
import warnings
from collections.abc import Awaitable, Callable

from dotenv import load_dotenv
from telegram import Bot, ChatMember, Update
from telegram.constants import ChatType
from telegram.error import BadRequest, InvalidToken, NetworkError, RetryAfter, TelegramError
from telegram.ext import Application, ChatMemberHandler, ContextTypes
from telegram.warnings import PTBDeprecationWarning

from .config import ConfigError, parse_group_map
from .healthcheck import HEARTBEAT_INTERVAL, write_heartbeat
from .version import version_string

log = logging.getLogger(__name__)

# 限流、超时、断网时重试：Telegram 不会重发已经收到的更新，这次不成功就永远漏掉了。
# 封禁 / 解封重复执行没有副作用（超时的请求可能其实已经成功），所以重试是安全的。
# 更新按顺序处理，重试期间后面的更新排队等着；总等待时间有上限，免得一直卡住。
RETRY_ATTEMPTS = 5
RETRY_MAX_WAIT = 60.0  # 秒，所有重试加起来最多等这么久
RETRY_FIRST_DELAY = 1.0  # 秒，网络错误每次翻倍：1、2、4、8
_sleep = asyncio.sleep  # 测试里替换掉，不真的等


def is_network_error(error: BaseException | None) -> bool:
    """连不上 Telegram、超时：等一会儿重试就好，不是代码的问题（轮询由库自动重试，同步请求由 call_with_retry 重试）。
    BadRequest 在库里也是 NetworkError 的子类，但它是 Telegram 拒绝了请求，要照常当错误报。"""
    return isinstance(error, NetworkError) and not isinstance(error, BadRequest)


def retry_after_seconds(error: RetryAfter) -> float:
    """限流要等的秒数。库正把 retry_after 从 int 换成 timedelta，读 int 会发弃用警告：两种都接受。"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", PTBDeprecationWarning)
        value = error.retry_after
    return value.total_seconds() if isinstance(value, datetime.timedelta) else float(value)


async def call_with_retry[T](what: str, call: Callable[[], Awaitable[T]]) -> T:
    """执行 call()；遇到限流（按 Telegram 给的时间）或网络错误（间隔翻倍）就重试，
    次数或总等待时间用完后把最后一次的错误抛出去。其他错误（没权限、找不到群等）不重试。"""
    waited, delay = 0.0, RETRY_FIRST_DELAY
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            return await call()
        except TelegramError as e:
            if isinstance(e, RetryAfter):
                wait = retry_after_seconds(e)
            elif is_network_error(e):
                wait, delay = delay, delay * 2
            else:
                raise
            if attempt == RETRY_ATTEMPTS or waited + wait > RETRY_MAX_WAIT:
                raise
            log.warning("%s failed (%s), retrying in %.0fs (attempt %d of %d)", what, e, wait, attempt, RETRY_ATTEMPTS)
            await _sleep(wait)
            waited += wait
    raise AssertionError("unreachable")


class GroupResolver:
    """频道 → 要同步的群。静态映射优先，其次是频道绑定的讨论群（查到就缓存，查不到下次再查）。"""

    def __init__(self, static: dict[int, int]):
        self.static = static
        self.cache: dict[int, int] = {}

    async def target(self, channel_id: int, bot: Bot) -> int | None:
        if channel_id in self.static:
            return self.static[channel_id]
        if channel_id in self.cache:
            return self.cache[channel_id]
        try:
            chat = await call_with_retry(f"Looking up channel {channel_id}", lambda: bot.get_chat(channel_id))
        except TelegramError as e:
            log.error("Cannot look up channel %s: %s", channel_id, e)
            return None
        if not chat.linked_chat_id:
            log.warning("Channel %s has no linked discussion group and is not in CHANNEL_GROUP_MAP", channel_id)
            return None
        self.cache[channel_id] = chat.linked_chat_id
        log.info("Channel %s is linked to group %s", channel_id, chat.linked_chat_id)
        return chat.linked_chat_id


async def on_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    change = update.chat_member
    if not change or change.chat.type != ChatType.CHANNEL:
        return
    was_banned = change.old_chat_member.status == ChatMember.BANNED
    banned = change.new_chat_member.status == ChatMember.BANNED
    if was_banned == banned:  # 加入、退出、设为管理员等：不管
        return

    channel_id = change.chat.id
    user = change.new_chat_member.user
    action = "ban" if banned else "unban"
    # %r：名字由用户自己取，可能带换行，原样写进日志能伪造出一行假记录
    log.info("Channel %s: %s user %s (%r)", channel_id, action, user.id, user.full_name)
    group_id = await context.application.bot_data["groups"].target(channel_id, context.bot)
    if not group_id:
        log.warning("Cannot sync %s of user %s: no group for channel %s", action, user.id, channel_id)
        return
    if banned:
        # 一并删掉他在群里的消息
        def call():
            return context.bot.ban_chat_member(group_id, user.id, revoke_messages=True)
    else:
        # 只解除封禁，不会把群里的普通成员踢出去
        def call():
            return context.bot.unban_chat_member(group_id, user.id, only_if_banned=True)

    try:
        await call_with_retry(f"Syncing {action} of user {user.id} to group {group_id}", call)
    except TelegramError as e:
        log.error("Failed to sync %s of user %s to group %s: %s", action, user.id, group_id, e)
        return
    log.info("Synced %s of user %s to group %s", action, user.id, group_id)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_network_error(context.error):
        # 只记一行：网络偶尔断开时每次重试都打印整段堆栈会刷屏
        log.warning("Network error talking to Telegram, will retry: %s", context.error)
        return
    log.error("Unhandled error", exc_info=context.error)


# python-telegram-bot 给轮询任务起的名字（telegram/ext/_updater.py）；tests/test_bot.py 用真的 Updater 检查它没变
POLLING_TASK_NAME = "Updater:start_polling:polling_task"


class PollingWatch:
    """盯住库的轮询任务。token 被吊销或重置时库会终止轮询，但进程和事件循环照常运行，
    心跳也照常更新：看起来健康，其实再也收不到任何更新。轮询任务异常结束就要让进程退出。"""

    def __init__(self) -> None:
        self.task: asyncio.Task | None = None

    def failure(self) -> BaseException | None:
        """轮询任务因异常结束时返回那个异常；还在运行、还没启动或正常停止时返回 None。"""
        if self.task is None:  # 心跳任务比轮询任务先启动：先找到它，记下来
            self.task = next((t for t in asyncio.all_tasks() if t.get_name() == POLLING_TASK_NAME), None)
            return None
        if self.task.done() and not self.task.cancelled():
            return self.task.exception()
        return None


async def _heartbeat_forever(app: Application) -> None:
    """定期更新心跳文件，供 Docker 健康检查判断事件循环是否还在运转；同时检查轮询有没有停掉。"""
    watch = PollingWatch()
    while True:
        if error := watch.failure():
            log.error("Polling for updates stopped (%s): shutting down so the bot gets restarted", error)
            app.stop_running()
            return  # 不再更新心跳
        try:
            write_heartbeat()
        except OSError as e:
            log.warning("Cannot write heartbeat: %s", e)
        await _sleep(HEARTBEAT_INTERVAL)


def build_application(token: str, group_map: dict[int, int], api_url: str | None = None) -> Application:
    """api_url：可选的 Bot API 地址（如自建的 Bot API 服务器、CI 里的模拟服务器），形如 http://host:8081/bot。"""

    async def post_init(app: Application) -> None:
        app.bot_data["heartbeat_task"] = asyncio.create_task(_heartbeat_forever(app))
        # CI 冒烟测试按这一行判断已启动
        log.info("ban-sync-bot %s started as @%s", version_string(), app.bot.username)

    async def post_shutdown(app: Application) -> None:
        task = app.bot_data.get("heartbeat_task")
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    builder = Application.builder().token(token).post_init(post_init).post_shutdown(post_shutdown)
    if api_url:
        builder = builder.base_url(api_url)
    app = builder.build()
    app.bot_data["groups"] = GroupResolver(group_map)
    app.add_handler(ChatMemberHandler(on_chat_member, ChatMemberHandler.CHAT_MEMBER))
    app.add_error_handler(on_error)
    return app


class RedactingFormatter(logging.Formatter):
    """把 token 从日志里换成 ***，包括堆栈。python-telegram-bot 的 DEBUG 日志会打印带 token 的 Bot API 地址，
    以后的库版本或别的地方也可能带出来：在最后输出的文本上统一替换，不靠逐个调日志级别。"""

    def __init__(self, fmt: str, secrets: list[str]):
        super().__init__(fmt)
        # 先换长的：token 是 "<bot id>:<密钥>"，单独出现的密钥部分也要换掉
        self.secrets = sorted((s for s in secrets if s), key=len, reverse=True)

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text


def configure_logging(level: str, token: str) -> None:
    secrets = [token, token.partition(":")[2]] if token else []
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s", secrets))
    logging.basicConfig(level=level.upper(), handlers=[handler])  # 根 logger 已经有输出（如 pytest）时不动它
    # httpx 的 INFO 日志每个请求一行，地址里带 token（会被遮掉，但没必要刷屏）
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    load_dotenv()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"), token)

    if not token or token == "your_bot_token_here":
        raise SystemExit("请在环境变量或 .env 中设置 TELEGRAM_BOT_TOKEN")
    try:
        group_map = parse_group_map(os.environ.get("CHANNEL_GROUP_MAP"))
    except ConfigError as e:
        raise SystemExit(str(e)) from None
    if group_map:
        log.info("Static channel → group map: %s", group_map)
    api_url = os.environ.get("TELEGRAM_API_URL", "").strip() or None
    log.info("ban-sync-bot %s starting", version_string())
    # 只订阅成员变化：没订阅的 Telegram 不会发 chat_member 更新
    try:
        build_application(token, group_map, api_url).run_polling(allowed_updates=[Update.CHAT_MEMBER])
    except InvalidToken as e:
        # 启动时 token 不对，或运行中被吊销 / 重置（PollingWatch 发现后停止）：
        # 以非 0 退出，compose 会重启，日志里能反复看到
        raise SystemExit(f"Telegram rejected TELEGRAM_BOT_TOKEN ({e}): was the token revoked or regenerated?") from None


if __name__ == "__main__":
    main()
