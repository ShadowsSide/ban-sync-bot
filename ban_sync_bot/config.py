"""读取配置。"""

import json


class ConfigError(ValueError):
    """配置写错了：启动时报错退出，不带着错误的配置悄悄运行。"""


def parse_group_map(text: str | None) -> dict[int, int]:
    """CHANNEL_GROUP_MAP：频道 ID → 群组 ID 的 JSON 对象，如 '{"-1001111111111": -1002222222222}'。

    留空或 {} 表示不用静态映射，只用频道设置里绑定的讨论群。键和值都转成整数（Telegram 的聊天 ID 是数字）。
    """
    text = (text or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as e:
        raise ConfigError(f"CHANNEL_GROUP_MAP 不是有效的 JSON：{e}") from None
    if not isinstance(parsed, dict):
        raise ConfigError('CHANNEL_GROUP_MAP 必须是 JSON 对象，例如 {"-1001111111111": -1002222222222}')
    result = {}
    for channel, group in parsed.items():
        channel_id, group_id = _chat_id(channel), _chat_id(group)
        if channel_id is None or group_id is None:
            raise ConfigError(f"CHANNEL_GROUP_MAP 里的 {channel!r}: {group!r} 不是频道 / 群的 ID（-100 开头的负整数）")
        result[channel_id] = group_id
    return result


def _chat_id(value: object) -> int | None:
    """频道和群的 ID 是负整数，可以写成数字或字符串。true、小数、0 和正数（用户 ID）都不算。"""
    if isinstance(value, bool):  # bool 是 int 的子类：true 会变成 1
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        try:
            number = int(value.strip())
        except ValueError:
            return None
    else:  # 小数、null、列表等
        return None
    return number if number < 0 else None
