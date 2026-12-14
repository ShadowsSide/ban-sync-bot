"""版本号：CI 构建镜像时通过环境变量传入（git 标签名，DEV 推送为 dev）和提交号。

本机直接运行时没有这两个变量，显示为 local。不另设 VERSION 文件：版本号就是 git 标签。
"""

import os

VERSION = os.environ.get("BAN_SYNC_BOT_VERSION") or "local"
COMMIT = os.environ.get("BAN_SYNC_BOT_COMMIT") or "unknown"


def version_string() -> str:
    return f"{VERSION} ({COMMIT})"
