# Telegram Channel to Group Ban Sync Bot

本项目是一个用于 Telegram 频道与关联讨论组同步封禁/解封用户的机器人。

## 功能介绍

- **自动检测与同步封禁 (Ban)**：当用户在 Telegram 频道中被封禁时，Bot 会在 0.5 秒内自动在关联的聊天群组中将其封禁，并清理其在群组中的所有历史消息。
- **自动检测与同步解封 (Unban)**：当用户在 Telegram 频道中被解除封禁时，Bot 会自动在群组中执行解封操作，使其可重新加群。
- **关联群组自动检测**：支持调用 API 自动获取频道正式绑定的讨论群组。
- **自定义映射支持**：支持配置静态的 `CHANNEL_GROUP_MAP`，适用于没有正式通过 Telegram 频道设置绑定、但实际需要同步封禁的群组。
- **Docker 容器化部署**：采用 Docker Compose 构建与运行，配置简单，防崩溃自动重启。

---

## 准备工作

### 1. 创建 Telegram Bot
1. 在 Telegram 中搜索并私聊 [@BotFather](https://t.me/BotFather)。
2. 发送 `/newbot` 指令，按照提示输入机器人的名字和用户名。
3. 创建成功后，获取 Bot Token (形如 `123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ`) 并记录。

### 2. 配置群组和频道权限
为了让机器人正常获取状态并执行封禁操作，请确保进行以下设置：

*   **频道设置**：
    1. 将机器人作为管理员 (Administrator) 添加进频道。
    2. 至少开启权限 **"发布消息 / Post messages"** (或管理聊天相关权限)，机器人才能获取频道成员的状态变化 (`chat_member` 权限)。
*   **群组设置**：
    1. 将机器人作为管理员 (Administrator) 添加进绑定的聊天群组。
    2. 必须开启 **"封禁成员 / Ban users"** 和 **"删除消息 / Delete messages"** 权限。
*   **关联配置**：
    *   **方式一 (自动检测，推荐)**：在频道设置的 **"讨论区 / Discussion"** 中，正式绑定该群组。此时无需手动配置映射，Bot 会自动识别。
    *   **方式二 (静态映射)**：若未绑定或希望映射到其他群组，请查阅下方 [静态映射配置](#静态映射配置) 获取频道和群组的 ID。

---

## 部署步骤 (Ubuntu 24.04)

### 1. 获取项目代码
将本项目代码拷贝至您的 Ubuntu 24.04 服务器目录（例如 `/opt/ban_sync_bot`）。

### 2. 创建并编辑配置文件
复制 `.env.example` 命名为 `.env`：
```bash
cp .env.example .env
```
使用您喜爱的编辑器（例如 `nano` 或 `vim`）修改 `.env`：
```bash
nano .env
```
配置项说明：
```env
# 填入您从 @BotFather 获取的 Token
TELEGRAM_BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ

# 静态映射配置 (默认 '{}'，仅在不正式绑定讨论组时使用)
CHANNEL_GROUP_MAP='{}'

# 日志级别
LOG_LEVEL=INFO
```

### <a id="静态映射配置"></a>静态映射配置 (可选)
如果使用**方式二**自定义映射，可以在 `.env` 的 `CHANNEL_GROUP_MAP` 传入 JSON 字符串。
> **提示**：Telegram 频道和超级群组的 ID 通常是以 `-100` 开头的 13 位数字（例如 `-1001234567890`）。
> 您可以通过将 [@RawDataBot](https://t.me/RawDataBot) 邀请进您的频道/群组，或转发频道消息给它来快速获取 Chat ID。

配置示例：
```env
CHANNEL_GROUP_MAP='{"-1001111111111": -1002222222222, "-1003333333333": -1004444444444}'
```

### 3. 安装 Docker & Docker Compose
如果在 Ubuntu 24.04 上还没有安装 Docker，请运行以下命令进行安装：
```bash
# 更新软件源
sudo apt-get update

# 安装 docker 引擎和 docker-compose 插件
sudo apt-get install -y docker.io docker-compose-v2

# 启动并设置开机自启
sudo systemctl enable --now docker
```

### 4. 启动机器人
在项目根目录下，使用 Docker Compose 启动容器：
```bash
# 后台启动并自动构建镜像
sudo docker compose up -d --build
```

### 5. 查看日志与状态
检查机器人运行状态：
```bash
sudo docker compose ps
```
查看实时运行日志：
```bash
sudo docker compose logs -f
```

### 6. 停止机器人
如果需要停止服务：
```bash
sudo docker compose down
```

---

## 常见问题 (FAQ)

1.  **为什么在频道封禁了用户，群组中没有反应？**
    *   请检查 Bot 是否拥有频道和群组的**管理员权限**（特别是群组的 **Ban users** 和频道监控权限）。
    *   检查日志 `sudo docker compose logs`，查看是否有 `Forbidden` 或 `Unauthorized` 报错，若有，说明权限配置有误。
    *   确认频道的“讨论区”是否正确绑定了群组。如未绑定，需在 `.env` 中正确配置 `CHANNEL_GROUP_MAP`。

2.  **动态检测关联群组的缓存逻辑是什么？**
    *   Bot 第一次收到某频道的状态更新时，会通过 API 查询其绑定的 `linked_chat_id`，并缓存在内存中，后续事件将直接读取缓存，以减少 API 请求次数，防止被 Telegram 限频 (Rate limit)。
    *   若更改了频道的绑定讨论组，重启 Docker 容器即可清空缓存：`sudo docker compose restart`。
