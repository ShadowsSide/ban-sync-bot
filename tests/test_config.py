import pytest

from ban_sync_bot.config import ConfigError, parse_group_map


@pytest.mark.parametrize("text", [None, "", "  ", "{}"])
def test_empty_map(text):
    assert parse_group_map(text) == {}


def test_valid_maps():
    assert parse_group_map('{"-100123456789": -100987654321}') == {-100123456789: -100987654321}
    assert parse_group_map('{"-1001": "-1002", "-1003": -1004}') == {-1001: -1002, -1003: -1004}


@pytest.mark.parametrize("text", [
    "{invalid}", "[1, 2]", '"-1001"', '{"not_a_number": "also_not"}', '{"-1001": null}',
    # 能被 int() 转换、但不是聊天 ID 的：以前会悄悄变成 1、-1002、0 或用户 ID
    '{"-1001": true}', '{"-1001": -1002.9}', '{"-1001": 0}', '{"-1001": 12345}', '{"12345": -1002}',
])
def test_malformed_map_is_a_config_error(text):
    # 写错时启动报错，不再当成空映射悄悄运行
    with pytest.raises(ConfigError, match="CHANNEL_GROUP_MAP"):
        parse_group_map(text)
