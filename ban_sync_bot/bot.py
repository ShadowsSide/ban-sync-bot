"""Telegram bot 入口：频道里有人被封禁或解封时，在对应的群里做同样的操作。

对应的群：先看 CHANNEL_GROUP_MAP 里的静态映射，没有就查频道设置里绑定的讨论群（结果缓存在内存里，
换绑讨论群后重启生效）。机器人要在频道里当管理员才收得到成员变化，在群里要有“封禁成员”和“删除消息”权限。
"""

import asyncio
import contextlib
import logging
import os

from dotenv import load_dotenv
from telegram import Bot, ChatMember, Update
from telegram.constants import ChatType
from telegram.error import BadRequest, NetworkError, TelegramError
from telegram.ext import Application, ChatMemberHandler, ContextTypes

from .config import ConfigError, parse_group_map
from .healthcheck import HEARTBEAT_INTERVAL, write_heartbeat
from .version import version_string

log = logging.getLogger(__name__)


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
            chat = await bot.get_chat(channel_id)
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
    log.info("Channel %s: %s user %s (%s)", channel_id, action, user.id, user.full_name)
    group_id = await context.application.bot_data["groups"].target(channel_id, context.bot)
    if not group_id:
        log.warning("Cannot sync %s of user %s: no group for channel %s", action, user.id, channel_id)
        return
    try:
        if banned:
            # 一并删掉他在群里的消息
            await context.bot.ban_chat_member(group_id, user.id, revoke_messages=True)
        else:
            # 只解除封禁，不会把群里的普通成员踢出去
            await context.bot.unban_chat_member(group_id, user.id, only_if_banned=True)
    except TelegramError as e:
        log.error("Failed to sync %s of user %s to group %s: %s", action, user.id, group_id, e)
        return
    log.info("Synced %s of user %s to group %s", action, user.id, group_id)


def is_network_error(error: BaseException | None) -> bool:
    """连不上 Telegram、超时：python-telegram-bot 会自动重试，不是代码的问题。
    BadRequest 在库里也是 NetworkError 的子类，但它是 Telegram 拒绝了请求，要照常当错误报。"""
    return isinstance(error, NetworkError) and not isinstance(error, BadRequest)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_network_error(context.error):
        # 只记一行：网络偶尔断开时每次重试都打印整段堆栈会刷屏
        log.warning("Network error talking to Telegram, will retry: %s", context.error)
        return
    log.error("Unhandled error", exc_info=context.error)


async def _heartbeat_forever() -> None:
    """定期更新心跳文件，供 Docker 健康检查判断事件循环是否还在运转。"""
    while True:
        try:
            write_heartbeat()
        except OSError as e:
            log.warning("Cannot write heartbeat: %s", e)
        await asyncio.sleep(HEARTBEAT_INTERVAL)


def build_application(token: str, group_map: dict[int, int], api_url: str | None = None) -> Application:
    """api_url：可选的 Bot API 地址（如自建的 Bot API 服务器、CI 里的模拟服务器），形如 http://host:8081/bot。"""

    async def post_init(app: Application) -> None:
        app.bot_data["heartbeat_task"] = asyncio.create_task(_heartbeat_forever())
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


def main() -> None:
    load_dotenv()
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    )
    # httpx 的 INFO 日志会打印带 bot token 的请求地址
    logging.getLogger("httpx").setLevel(logging.WARNING)

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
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
    build_application(token, group_map, api_url).run_polling(allowed_updates=[Update.CHAT_MEMBER])


if __name__ == "__main__":
    main()
