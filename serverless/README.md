# ban-sync-bot（Telegram Serverless 版，试验）

功能和仓库根目录的 Python 版相同，跑在 [Telegram Serverless](https://core.telegram.org/bots/serverless) 上，不需要服务器。频道和群的权限设置照[主 README](../README.md#权限设置)。

> [!IMPORTANT]
> 同一个 bot 不能同时跑两个版本：打开 Serverless 后更新由平台接收，Python 版就收不到了。先用一个新建的测试 bot、测试频道和测试群试。

## 部署

需要 Node.js 22.15+。

1. 在 @BotFather 打开这个 bot → **Serverless**，启用它，再到 **CLI Access** 复制 Access token（和 bot token 不是同一个）。
2. 需要指定群的话，编辑 [tgcloud/lib/config.js](tgcloud/lib/config.js)；用频道绑定的讨论群就不用改。
3. 在这个目录里运行：

```bash
npm ci && npm test
```

```bash
npx tgcloud login
```

```bash
npm run deploy
```

4. 检查 webhook 是 in sync，`allowed_updates` 里有 `chat_member`：

```bash
npx tgcloud webhook
```

5. 在测试频道里封禁一个测试账号，看讨论群里是否也封禁了、消息是否删掉；再解封一次。

没同步成功的（没权限、没绑定讨论群、重试用完）会保存 30 天，这样查看，然后到群里手动补上：

```bash
npm run failures
```

## 和 Python 版的不同

| | Python 版 | Serverless 版 |
| --- | --- | --- |
| 频道和群的对应 | `.env` 的 `CHANNEL_GROUP_MAP` | `tgcloud/lib/config.js`，改完重新部署 |
| 换绑讨论群 | 重启后生效 | 最多 1 小时后自动生效 |
| 失败重试 | 原地等，最多 5 次、共 60 秒 | 排后台任务，最多 5 次，每次最多等 1 小时 |
| 查看失败 | `docker compose logs` | `npm run failures` |
| 自建 Bot API 服务器、`LOG_LEVEL` | 支持 | 不支持 |

平台的后台任务最多执行一次：任务运行中途被平台终止的话，那次操作会漏掉，也不会出现在失败记录里。

## 换回 Python 版

在 @BotFather 关闭这个 bot 的 Serverless，再启动 Python 版。
