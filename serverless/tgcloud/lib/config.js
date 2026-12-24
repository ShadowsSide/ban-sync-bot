// 频道 ID → 群 ID，写在这里的频道优先用它，其余用频道设置里绑定的讨论群。
// 相当于 Python 版的 CHANNEL_GROUP_MAP（Serverless 没有环境变量）。改完要重新部署。
// 例如：'-1001111111111': -1002222222222,
export const CHANNEL_GROUP_MAP = {};
