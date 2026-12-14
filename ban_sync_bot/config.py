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
        try:
            result[int(channel)] = int(group)
        except (TypeError, ValueError):
            raise ConfigError(f"CHANNEL_GROUP_MAP 里的 {channel!r}: {group!r} 不是数字 ID") from None
    return result
