import asyncio
import datetime
from types import SimpleNamespace

import pytest
from telegram import Chat, ChatMemberBanned, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, Update
from telegram import User as TgUser
from telegram.error import BadRequest, Forbidden, NetworkError, TimedOut

from ban_sync_bot import bot as botmod
from ban_sync_bot.bot import GroupResolver, build_application, on_chat_member, on_error

CHANNEL, LINKED, MAPPED, USER = -1001, -1002, -1003, 42
NOW = datetime.datetime.now(datetime.UTC)


class FakeBot:
    """记录请求；get_chat 返回绑定了 LINKED 的频道（linked=None 时没有绑定）。fail：封禁 / 解封报错。"""

    def __init__(self, linked=LINKED, fail=False):
        self.calls, self.linked, self.fail = [], linked, fail

    async def get_chat(self, chat_id):
        self.calls.append(("get_chat", chat_id))
        return SimpleNamespace(id=chat_id, type=Chat.CHANNEL, linked_chat_id=self.linked)  # 只用到 linked_chat_id

    async def ban_chat_member(self, chat_id, user_id, revoke_messages=None):
        self.calls.append(("ban", chat_id, user_id, revoke_messages))
        if self.fail:
            raise BadRequest("Not enough rights to restrict/unrestrict chat member")

    async def unban_chat_member(self, chat_id, user_id, only_if_banned=None):
        self.calls.append(("unban", chat_id, user_id, only_if_banned))
        if self.fail:
            raise BadRequest("Not enough rights to restrict/unrestrict chat member")


def member(status):
    user = TgUser(id=USER, first_name="Spammer", is_bot=False)
    if status == "kicked":
        return ChatMemberBanned(user=user, until_date=NOW)
    if status == "left":
        return ChatMemberLeft(user=user)
    return ChatMemberMember(user=user)


def change(old, new, chat_id=CHANNEL, chat_type=Chat.CHANNEL):
    admin = TgUser(id=7, first_name="Admin", is_bot=False)
    return Update(update_id=1, chat_member=ChatMemberUpdated(
        chat=Chat(id=chat_id, type=chat_type), from_user=admin, date=NOW,
        old_chat_member=member(old), new_chat_member=member(new)))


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
