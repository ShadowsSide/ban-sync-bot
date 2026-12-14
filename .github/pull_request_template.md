<!--
PR 请提到 DEV 分支；main 只通过 DEV → main 的 PR 更新。
Please target the DEV branch; main is only updated through DEV → main PRs.
-->

## 改了什么 / What changed

<!-- 按用户能感觉到的变化写，每条一行；修 issue 的话写 Fixes #123 -->
<!-- Describe what users will notice, one line each; for an issue, add Fixes #123 -->

-

## 为什么 / Why

## 验证 / How it was tested

- [ ] 测试和静态检查通过 / Tests and lint pass：`.venv/bin/pytest -q && .venv/bin/ruff check .`
- [ ] 新增或修改的测试在改动前的代码上会失败 / New or changed tests fail on the code before this change
- [ ] 在真实 Telegram 里试过（改了用户能看到的行为时）/ Tried in real Telegram (for user-visible changes)

## 检查清单 / Checklist

- [ ] 新配置项写进了 `README.md` 和 `.env.example` / New settings are in `README.md` and `.env.example`
- [ ] 提交已签名（main 的保护规则要求）/ Commits are signed (required by the main branch ruleset)
- [ ] 没有提交 token、`.env` 或其他敏感文件 / No tokens, `.env` or other secrets committed
