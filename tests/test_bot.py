import asyncio
import datetime
import logging
import warnings
from types import SimpleNamespace

import pytest
from telegram import Chat, ChatMemberBanned, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, Update
from telegram import User as TgUser
from telegram.error import BadRequest, Forbidden, InvalidToken, NetworkError, RetryAfter, TimedOut
from telegram.ext import Updater

from ban_sync_bot import bot as botmod
from ban_sync_bot.bot import GroupResolver, PollingWatch, build_application, on_chat_member, on_error

CHANNEL, LINKED, MAPPED, USER = -1001, -1002, -1003, 42
NOW = datetime.datetime.now(datetime.UTC)


class FakeBot:
    """记录请求；get_chat 返回绑定了 LINKED 的频道（linked=None 时没有绑定）。
    fail：封禁 / 解封报没权限；errors：前几次请求（任何方法）依次抛出的错误。"""

    def __init__(self, linked=LINKED, fail=False, errors=()):
        self.calls, self.linked, self.fail, self.errors = [], linked, fail, list(errors)

    def _maybe_fail(self):
        if self.errors:
            raise self.errors.pop(0)

    async def get_chat(self, chat_id):
        self.calls.append(("get_chat", chat_id))
        self._maybe_fail()
        return SimpleNamespace(id=chat_id, type=Chat.CHANNEL, linked_chat_id=self.linked)  # 只用到 linked_chat_id

    async def ban_chat_member(self, chat_id, user_id, revoke_messages=None):
        self.calls.append(("ban", chat_id, user_id, revoke_messages))
        self._maybe_fail()
        if self.fail:
            raise BadRequest("Not enough rights to restrict/unrestrict chat member")

    async def unban_chat_member(self, chat_id, user_id, only_if_banned=None):
        self.calls.append(("unban", chat_id, user_id, only_if_banned))
        self._maybe_fail()
        if self.fail:
            raise BadRequest("Not enough rights to restrict/unrestrict chat member")


@pytest.fixture(autouse=True)
def no_real_sleep(monkeypatch):
    """重试不真的等：记下每次要等的秒数。"""
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)
        await asyncio.sleep(0)  # 照样让出控制权，其他任务才有机会运行

    monkeypatch.setattr(botmod, "_sleep", fake_sleep)
    return waits


def member(status, name="Spammer"):
    user = TgUser(id=USER, first_name=name, is_bot=False)
    if status == "kicked":
        return ChatMemberBanned(user=user, until_date=NOW)
    if status == "left":
        return ChatMemberLeft(user=user)
    return ChatMemberMember(user=user)


def change(old, new, chat_id=CHANNEL, chat_type=Chat.CHANNEL, name="Spammer"):
    admin = TgUser(id=7, first_name="Admin", is_bot=False)
    return Update(update_id=1, chat_member=ChatMemberUpdated(
        chat=Chat(id=chat_id, type=chat_type), from_user=admin, date=NOW,
        old_chat_member=member(old, name), new_chat_member=member(new, name)))


def run(update, bot, group_map=None):
    resolver = GroupResolver(group_map or {})
    context = SimpleNamespace(bot=bot, application=SimpleNamespace(bot_data={"groups": resolver}))
    asyncio.run(on_chat_member(update, context))
    return [c for c in bot.calls if c[0] != "get_chat"]


def test_ban_is_synced_with_messages_deleted():
    assert run(change("member", "kicked"), FakeBot()) == [("ban", LINKED, USER, True)]


def test_unban_is_synced_only_if_banned():
    # 解封只解除封禁，不会把群里的普通成员踢出去
    assert run(change("kicked", "left"), FakeBot()) == [("unban", LINKED, USER, True)]


@pytest.mark.parametrize("old,new", [("left", "member"), ("member", "left"), ("kicked", "kicked")])
def test_other_changes_are_ignored(old, new):
    bot = FakeBot()
    assert run(change(old, new), bot) == []
    assert bot.calls == []  # 不用查频道


def test_changes_outside_channels_are_ignored():
    bot = FakeBot()
    assert run(change("member", "kicked", chat_id=LINKED, chat_type=Chat.SUPERGROUP), bot) == []
    assert bot.calls == []


def test_static_map_wins_over_linked_group():
    bot = FakeBot()
    assert run(change("member", "kicked"), bot, {CHANNEL: MAPPED}) == [("ban", MAPPED, USER, True)]
    assert ("get_chat", CHANNEL) not in bot.calls


def test_no_linked_group_means_nothing_to_do():
    assert run(change("member", "kicked"), FakeBot(linked=None)) == []


def test_failure_is_logged_not_raised(caplog):
    assert run(change("member", "kicked"), FakeBot(fail=True)) == [("ban", LINKED, USER, True)]
    assert "Failed to sync ban" in caplog.text


def test_flood_control_waits_as_told_then_retries(no_real_sleep):
    # 批量封禁时 Telegram 会限流：按它给的秒数等，再试一次
    bot = FakeBot(errors=[RetryAfter(3)])
    assert run(change("member", "kicked"), bot, {CHANNEL: MAPPED}) == [("ban", MAPPED, USER, True)] * 2
    assert no_real_sleep == [3]


@pytest.mark.parametrize("error", [TimedOut(), NetworkError("httpx.ConnectError: ")])
def test_network_errors_are_retried_with_growing_delay(error, no_real_sleep, caplog):
    caplog.set_level(logging.INFO)
    bot = FakeBot(errors=[error, error, error])
    assert run(change("kicked", "left"), bot, {CHANNEL: MAPPED}) == [("unban", MAPPED, USER, True)] * 4
    assert no_real_sleep == [1, 2, 4]
    assert "Synced unban" in caplog.text


def test_retries_give_up_after_the_attempt_limit(no_real_sleep, caplog):
    bot = FakeBot(errors=[TimedOut()] * botmod.RETRY_ATTEMPTS)
    assert len(run(change("member", "kicked"), bot, {CHANNEL: MAPPED})) == botmod.RETRY_ATTEMPTS
    assert len(no_real_sleep) == botmod.RETRY_ATTEMPTS - 1
    assert "Failed to sync ban" in caplog.text


def test_retries_give_up_when_the_wait_would_be_too_long(no_real_sleep, caplog):
    # 限流要等的时间超过上限：不等，直接报失败，免得后面的更新一直排队
    bot = FakeBot(errors=[RetryAfter(int(botmod.RETRY_MAX_WAIT) + 1)])
    assert run(change("member", "kicked"), bot, {CHANNEL: MAPPED}) == [("ban", MAPPED, USER, True)]
    assert no_real_sleep == []
    assert "Failed to sync ban" in caplog.text


def test_refused_requests_are_not_retried(no_real_sleep):
    # 没权限之类的错误重试也没用
    assert run(change("member", "kicked"), FakeBot(fail=True)) == [("ban", LINKED, USER, True)]
    assert no_real_sleep == []


def test_channel_lookup_is_retried(no_real_sleep):
    bot = FakeBot(errors=[TimedOut()])
    assert run(change("member", "kicked"), bot) == [("ban", LINKED, USER, True)]
    assert bot.calls[:2] == [("get_chat", CHANNEL), ("get_chat", CHANNEL)]


def test_retry_after_seconds_accepts_int_and_timedelta(monkeypatch):
    # 构造 RetryAfter 时库自己就会发弃用警告（不归我们管），所以先构造好再检查
    as_int = RetryAfter(7)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # 我们读 retry_after 时的弃用警告不能漏出来
        assert botmod.retry_after_seconds(as_int) == 7
        monkeypatch.setenv("PTB_TIMEDELTA", "true")
        assert botmod.retry_after_seconds(as_int) == 7


def test_linked_group_is_cached():
    async def twice():
        bot, resolver = FakeBot(), GroupResolver({})
        assert await resolver.target(CHANNEL, bot) == LINKED
        assert await resolver.target(CHANNEL, bot) == LINKED
        return bot.calls

    assert asyncio.run(twice()) == [("get_chat", CHANNEL)]


def test_missing_linked_group_is_not_cached():
    # 查不到不缓存：在频道设置里绑定讨论群之后，下一次封禁就能同步，不用重启
    async def twice():
        bot, resolver = FakeBot(linked=None), GroupResolver({})
        assert await resolver.target(CHANNEL, bot) is None
        bot.linked = LINKED
        return await resolver.target(CHANNEL, bot)

    assert asyncio.run(twice()) == LINKED


def test_custom_api_url():
    app = build_application("123456:FAKE", {}, "http://telegram:8081/bot")
    assert app.bot.base_url == "http://telegram:8081/bot123456:FAKE"
    assert build_application("123456:FAKE", {}).bot.base_url.startswith("https://api.telegram.org/bot")


def test_main_subscribes_to_chat_member_updates(monkeypatch):
    # Telegram 只发订阅了的更新：不订阅 chat_member 就什么都收不到
    seen = {}

    def fake_build(token, group_map, api_url=None):
        seen.update(token=token, group_map=group_map)
        return SimpleNamespace(run_polling=lambda **kw: seen.update(kw))

    monkeypatch.setattr(botmod, "build_application", fake_build)
    monkeypatch.setattr(botmod, "load_dotenv", lambda: None)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE")
    monkeypatch.setenv("CHANNEL_GROUP_MAP", '{"-1001": -1003}')
    botmod.main()
    assert seen == {"token": "123456:FAKE", "group_map": {-1001: -1003}, "allowed_updates": ["chat_member"]}


@pytest.mark.parametrize("env", [{"TELEGRAM_BOT_TOKEN": ""}, {"TELEGRAM_BOT_TOKEN": "your_bot_token_here"},
                                 {"TELEGRAM_BOT_TOKEN": "123456:FAKE", "CHANNEL_GROUP_MAP": "{bad}"}])
def test_main_refuses_bad_config(monkeypatch, env):
    monkeypatch.setattr(botmod, "load_dotenv", lambda: None)
    monkeypatch.delenv("CHANNEL_GROUP_MAP", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(SystemExit):
        botmod.main()


def errors_logged(error, caplog):
    caplog.clear()
    asyncio.run(on_error(None, SimpleNamespace(error=error)))
    return [(r.levelname, r.exc_info is not None) for r in caplog.records if r.name == "ban_sync_bot.bot"]


@pytest.mark.parametrize("error", [NetworkError("httpx.ConnectError: "), TimedOut()])
def test_network_errors_are_one_warning_line(error, caplog):
    # 连不上 Telegram 时库会自动重试：只记一行警告，不打印堆栈
    assert errors_logged(error, caplog) == [("WARNING", False)]


@pytest.mark.parametrize("error", [BadRequest("Chat not found"), Forbidden("bot was kicked"), ValueError("bug")])
def test_other_errors_keep_the_traceback(error, caplog):
    # BadRequest 在库里也是 NetworkError 的子类，但它是请求被拒绝，要照常报错
    assert errors_logged(error, caplog) == [("ERROR", True)]


class DeadTokenBot:
    """Updater 轮询时用到的几个方法；getUpdates 像 token 被吊销那样返回 401。"""

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def delete_webhook(self, **kwargs):
        return True

    async def get_updates(self, **kwargs):
        raise InvalidToken("Unauthorized")


def test_polling_watch_notices_when_the_real_updater_stops_polling():
    # 用库里真的 Updater：轮询任务改名或行为变了，这里会失败，而不是悄悄失去保护
    async def scenario():
        updater, watch = Updater(DeadTokenBot(), asyncio.Queue()), PollingWatch()
        await updater.initialize()
        await updater.start_polling(poll_interval=0)
        assert watch.failure() is None and watch.task is not None  # 找到了轮询任务
        for _ in range(100):
            await asyncio.sleep(0.01)
            if error := watch.failure():
                return error
        return None

    assert isinstance(asyncio.run(scenario()), InvalidToken)


def test_heartbeat_stops_and_app_stops_when_polling_dies(tmp_path, monkeypatch):
    monkeypatch.setenv("BAN_SYNC_BOT_HEARTBEAT_FILE", str(tmp_path / "hb"))
    stopped = []
    app = SimpleNamespace(stop_running=lambda: stopped.append(True))

    async def scenario():
        async def dead():
            await asyncio.sleep(0.05)  # 真的轮询任务先运行一阵（心跳任务启动时它还在），然后因 401 结束
            raise InvalidToken("Unauthorized")

        task = asyncio.create_task(dead(), name=botmod.POLLING_TASK_NAME)
        heartbeat = asyncio.create_task(botmod._heartbeat_forever(app))
        await asyncio.wait_for(heartbeat, 1)  # 正常情况下它永远不会结束
        with pytest.raises(InvalidToken):
            await task

    asyncio.run(scenario())
    assert stopped == [True]


def test_main_exits_with_a_message_when_the_token_is_rejected(monkeypatch):
    def fake_build(token, group_map, api_url=None):
        def run_polling(**kwargs):
            raise InvalidToken("Unauthorized")

        return SimpleNamespace(run_polling=run_polling)

    monkeypatch.setattr(botmod, "build_application", fake_build)
    monkeypatch.setattr(botmod, "load_dotenv", lambda: None)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE")
    with pytest.raises(SystemExit, match="rejected TELEGRAM_BOT_TOKEN") as exc:
        botmod.main()
    assert "123456:FAKE" not in str(exc.value)


def test_token_is_redacted_from_log_output_including_tracebacks():
    token = "123456:AAHsecretPART"
    formatter = botmod.RedactingFormatter("%(levelname)s %(message)s", [token, "AAHsecretPART"])
    record = logging.LogRecord("telegram.ext.ExtBot", logging.DEBUG, __file__, 1,
                               "Set Bot API URL: %s", (f"https://api.telegram.org/bot{token}",), None)
    assert formatter.format(record) == "DEBUG Set Bot API URL: https://api.telegram.org/bot***"
    try:
        raise ValueError("secret only: AAHsecretPART")
    except ValueError:
        import sys

        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    text = formatter.format(record)
    assert "secret only: ***" in text and "AAHsecretPART" not in text


def test_main_configures_redacting_logging(monkeypatch):
    seen = {}
    monkeypatch.setattr(botmod, "configure_logging", lambda level, token: seen.update(level=level, token=token))
    monkeypatch.setattr(botmod, "build_application", lambda *a: SimpleNamespace(run_polling=lambda **kw: None))
    monkeypatch.setattr(botmod, "load_dotenv", lambda: None)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", " 123456:FAKE ")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    botmod.main()
    assert seen == {"level": "debug", "token": "123456:FAKE"}


def test_user_names_cannot_forge_log_lines(caplog):
    # 名字里的换行原样写进日志，就能伪造出一行假记录
    caplog.set_level(logging.INFO)
    run(change("member", "kicked", name="Evil\n2026-01-01 INFO ban_sync_bot.bot: Synced fake"), FakeBot())
    assert caplog.records and not any("\n" in r.getMessage() for r in caplog.records)
