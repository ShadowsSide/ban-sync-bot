# 频道封禁同步 Telegram Bot

Telegram 频道的评论区是一个单独的讨论群：在频道里封禁的人，照样能在评论区发言。这个 bot 替你在群里补上同一个操作：

- **同步封禁**：有人在频道里被封禁时，在对应的群里也封禁他，并删除他在群里的所有消息。
- **同步解封**：在频道里解除封禁时，在群里也解除（只解除封禁，不会把群里的普通成员踢出去）。
- **自动找到讨论群**：默认用频道设置里绑定的讨论群；也可以用 `CHANNEL_GROUP_MAP` 指定，一个 bot 可以同时服务多个频道。

## 权限设置

1. 在 @BotFather 用 `/newbot` 创建 bot，拿到 token。
2. **频道**：把 bot 设为管理员（任意权限即可，bot 要是管理员才收得到频道的成员变化）。
3. **群**：把 bot 设为管理员，开启“封禁成员 / Ban users”和“删除消息 / Delete messages”两项权限。
4. **频道和群的对应关系**，两种方式任选：
   - 在频道设置的“讨论 / Discussion”里绑定这个群（推荐），不用另外配置；
   - 在 `.env` 的 `CHANNEL_GROUP_MAP` 里写明频道 ID 和群 ID，适用于没有绑定、或者想同步到另一个群的情况。频道和超级群的 ID 是 `-100` 开头的数字，可以把频道消息转发给 [@RawDataBot](https://t.me/RawDataBot) 查看。

讨论群的 ID 查到后缓存在内存里。换绑了讨论群，重启 bot 才会生效。

## 部署（Docker Compose）

镜像发布在 GHCR：`ghcr.io/shadowsside/ban-sync-bot`，同时有 amd64 和 arm64 两种架构。

| 标签 | 内容 |
| --- | --- |
| `latest` | 最新的正式版（默认） |
| `vX.Y.Z` | 某个固定版本，比如 `v0.1.0` |
| `dev` | `DEV` 分支的最新代码，合并到 `main` 之前在服务器上试新功能用 |

镜像是公开的，不用登录 GHCR 就能拉取。

在服务器上建一个目录，下载 `compose.yaml`，再把 [.env.example](.env.example) 下载成 `.env`：

```bash
mkdir -p ~/ban-sync-bot && cd ~/ban-sync-bot
```

```bash
curl -fsSLO https://raw.githubusercontent.com/ShadowsSide/ban-sync-bot/main/compose.yaml
```

```bash
curl -fsSL -o .env https://raw.githubusercontent.com/ShadowsSide/ban-sync-bot/main/.env.example && chmod 600 .env
```

把 `.env` 里的 `TELEGRAM_BOT_TOKEN` 换成 @BotFather 给的 token，然后启动：

```bash
docker compose pull && docker compose up -d
```

```bash
docker compose logs -f bot
```

- 要固定版本，在 `.env` 里写 `BAN_SYNC_BOT_IMAGE=ghcr.io/shadowsside/ban-sync-bot:v0.1.0`；想试 `DEV` 上的新功能就写 `:dev`。
- 不想用发布的镜像，也可以在仓库目录里用源码构建：`docker compose up -d --build`。
- 容器以非 root 用户运行，根文件系统只读，去掉了所有 Linux capabilities；bot 只发出站请求，不需要映射端口，也不存数据。
- 镜像带健康检查：bot 每 30 秒更新一次心跳文件，超过 120 秒没更新时 `docker compose ps` 显示 `unhealthy`。Docker 只标记状态，不会自动重启。
- token 被吊销或在 @BotFather 重置后，Telegram 会拒绝轮询：bot 发现后退出（日志里是 `Telegram rejected TELEGRAM_BOT_TOKEN`），compose 会不断重启它，直到换上新 token。
- 日志按 10 MB × 3 个文件轮转。

### 升级

```bash
docker compose pull && docker compose up -d
```

固定了版本的，先把 `.env` 里的 `BAN_SYNC_BOT_IMAGE` 改成新版本号再执行。要回滚，就改回旧版本号再执行一次。停止用 `docker compose down`。

### 本地直接运行（不用 Docker）

需要 Python 3.14+。macOS 自带的 `python3` 是 3.9，请用 `brew install python@3.14` 安装后用 `python3.14` 建虚拟环境。

```bash
python3.14 -m venv .venv
```

```bash
.venv/bin/pip install --require-hashes -r requirements.txt
```

```bash
cp .env.example .env   # 然后填入 TELEGRAM_BOT_TOKEN
```

```bash
.venv/bin/python -m ban_sync_bot
```

## 配置

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | — | 必填 |
| `CHANNEL_GROUP_MAP` | `{}` | 频道 ID → 群 ID 的 JSON，如 `{"-1001111111111": -1002222222222}`；写在这里的频道优先用它，其余用频道绑定的讨论群。ID 必须是负整数，格式写错时启动报错 |
| `ALLOWED_CHANNEL_IDS` | 空 | 只处理这些频道，多个 ID 用逗号隔开，如 `-1001111111111,-1002222222222`；`CHANNEL_GROUP_MAP` 里的频道自动算在内。留空不限制：任何人把 bot 加进自己的频道都能用，他的频道被限流时会拖慢你的，建议设置 |
| `NOTIFY_CHAT_ID` | 空 | 同步失败时发消息通知的聊天。填自己的用户 ID（先给 bot 发一次 `/start`）或群 ID；留空只记日志 |
| `LOG_LEVEL` | `INFO` | 日志级别（`DEBUG`、`INFO`、`WARNING`、`ERROR`），写错时启动报错 |
| `TELEGRAM_API_URL` | `https://api.telegram.org/bot` | 自建 Bot API 服务器的地址 |
| `BAN_SYNC_BOT_IMAGE` | `ghcr.io/shadowsside/ban-sync-bot:latest` | Docker Compose 使用的镜像（只在 compose 里用） |

## 常见问题

**频道里封禁了，群里没反应？**

- 看日志：`docker compose logs bot`。有 `Failed to sync` 和 `Not enough rights`，说明 bot 在群里缺权限；有 `no linked discussion group`，说明频道没绑定讨论群，也不在 `CHANNEL_GROUP_MAP` 里。
- 日志里连 `Channel …: ban user …` 都没有：bot 不是频道管理员，收不到成员变化。
- 管理员在频道里封禁或移除订阅者都会触发：Telegram 对这两种操作给出的是同一个状态，bot 区分不了，所以只想移除、不想在群里封禁的人，请不要用这种方式移除。用户自己退出频道不会触发。
- 遇到 Telegram 限流（一次封禁很多人时常见）、超时或断网，bot 会等一会儿再试，最多 5 次、总共最多等 60 秒；日志里是 `retrying in …` 的 WARNING。还是不成功才记 `Failed to sync`，这时要到群里手动补上；设置了 `NOTIFY_CHAT_ID` 会发消息提醒你。
- 停止、升级或崩溃时没处理完的封禁不会丢：bot 处理完才向 Telegram 确认，重启后会重新收到（Telegram 最多保留 24 小时）。
- 启动时连不上 Telegram，bot 不会退出，会一直重试，日志里是 `Cannot reach Telegram to start`；连上之前健康检查显示 `unhealthy`。
- 频道里限时封禁的，群里也按同样的期限封禁（剩余不到 1 分钟的按 1 分钟）；收到时已经到期的不再同步。

## 开发

日常开发在 `DEV` 分支上提交；`main` 只通过 `DEV → main` 的 PR 更新。

```bash
.venv/bin/pip install --require-hashes -r requirements-dev.txt
```

推送前在本机跑和 CI 相同的检查：

```bash
.venv/bin/pytest -q && .venv/bin/ruff check .
```

### 提交前检查（prek）

用 [prek](https://github.com/j178/prek) 在 `git commit` 时自动跑几秒内能完成的检查（配置在 [.pre-commit-config.yaml](.pre-commit-config.yaml)，与 pre-commit 格式相同）：行尾空白和文件末尾换行、YAML/TOML 语法、ruff、compileall、锁文件是否和 `*.in` 同步（只在改了 `requirements*` 时跑，需要联网）、改了 `.github/` 时跑 zizmor 和 actionlint。pytest 不在里面，推送前手动跑。

prek 和 zizmor 已在 `requirements-dev.txt` 里，装好开发依赖后在仓库里安装一次 hook：

```bash
.venv/bin/prek install
```

actionlint 没放进锁文件（PyPI 上的包要在安装时另外下载二进制），本机用 Homebrew 装；没装时这一项会跳过，CI 里照样检查：

```bash
brew install actionlint shellcheck
```

手动对所有文件跑一遍：

```bash
.venv/bin/prek run --all-files
```

### CI 与发布

CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)）在 GitHub 托管的 runner 上运行（x64 用 `ubuntu-latest`，arm64 用 `ubuntu-24.04-arm`）：

- **什么时候跑**：推送 `DEV`、推送 `v*` 标签、提到 `main` 或 `DEV` 的 PR。只改 Markdown 的不跑；`DEV → main` 的 PR 跳过（推送 `DEV` 时已经对同一个提交跑过）；推送 `main` 不跑。
- **测试**：锁文件是否最新、ruff、pytest。
- **workflow 检查**（[.github/workflows/workflow-lint.yml](.github/workflows/workflow-lint.yml)）：只在改了 `.github/`、`.pre-commit-config.yaml` 或开发依赖时运行。[zizmor](https://docs.zizmor.sh/) 查安全问题（配置 [.github/zizmor.yml](.github/zizmor.yml)，接受 `@v7` 这样的版本标签），actionlint 查语法和 `run:` 脚本。
- **权限**：workflow 顶层 `permissions: {}`，每个任务写明自己需要的权限；所有 checkout 都不保留 git 凭据（`persist-credentials: false`），没有任务需要用 git 推送。
- **冒烟测试**：两种架构分别在原生机器上构建镜像，用 [ci/mock_bot_api.py](ci/mock_bot_api.py) 模拟 Telegram，把 bot 真正启动起来，检查模拟的频道封禁同步到了群里（`banChatMember`、删除消息）、启动日志里的版本号、架构和 Python 版本、非 root、健康检查、`docker compose stop` 正常退出、token 不出现在日志里（以 `LOG_LEVEL=DEBUG` 运行）。
- **发布**：测试和冒烟测试都通过后才发布到 GHCR。推送 `DEV` → `:dev`；推送 `vX.Y.Z` 标签 → `:vX.Y.Z`，正式版（不带 `-`）同时更新 `:latest`，预发布（如 `v0.2.0-rc1`）不动 `latest`。
- **Docker Hub（可选）**：在仓库 Settings → Secrets and variables → Actions 里添加变量 `DOCKERHUB_USERNAME` 和密钥 `DOCKERHUB_TOKEN` 后，同样的标签也会推送到 `docker.io/<用户名>/ban-sync-bot`。没设置时不推送。
- **旧镜像不清理**：公开镜像在 GHCR 上的存储和流量免费，旧版本留着不删。不要在网页上手动删没有标签的版本：多架构镜像的各架构子版本也没有标签，会被误删。

**Action 版本**：workflow 里的 Action 一律用 `@v7` 这样的版本标签，由 Dependabot 每月合成一个 PR 更新。

**发版**：`DEV → main` 的 PR 合并后，在 `main` 的合并提交上打签名标签并推送。版本号就是 git 标签，不另设 VERSION 文件：

```bash
git fetch origin && git tag -s v0.1.0 -m v0.1.0 origin/main
```

```bash
git push origin v0.1.0
```

### 依赖与锁文件

| 文件 | 内容 | 是否手改 |
| --- | --- | --- |
| `requirements.in` | 运行依赖的版本范围 | 手改 |
| `requirements-dev.in` | 运行依赖 + 开发工具（pytest、ruff、pip-tools、zizmor、prek），版本受 `requirements.txt` 约束 | 手改 |
| `requirements.txt` / `requirements-dev.txt` | pip-compile 生成的锁文件，固定版本并带哈希 | 不要手改 |

Docker 镜像和 CI 都按锁文件安装（`--require-hashes`），每次构建装到的依赖完全一致。

Dependabot 的 PR 都开到 DEV：pip 依赖和基础镜像每周一检查，Action 每月检查；新版本发布 7 天后才提 PR（`cooldown`），避开发布后很快被撤回的恶意版本。没有开启 Dependabot 安全更新（它只能开到 `main`），安全修复也会晚 7 天进来；看到漏洞告警且情况紧急时手动升级。

改了 `*.in` 之后重新生成锁文件（CI 会检查锁文件是否和 `*.in` 一致）：

```bash
.venv/bin/pip-compile -q --generate-hashes --strip-extras --allow-unsafe -o requirements.txt requirements.in
```

```bash
.venv/bin/pip-compile -q --generate-hashes --strip-extras --allow-unsafe -o requirements-dev.txt requirements-dev.in
```

想主动把所有依赖升到范围内的最新版，在上面两条命令里加 `--upgrade`。

## 许可证

[MIT](LICENSE)
