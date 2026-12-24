import { syncLatest } from '../lib/sync.js';

// 上一次因为限流或网络错误没成功，过一会儿再试（由 lib/sync.js 排队）
export default async function ({ channel, user, attempt }) {
  await syncLatest(channel, user, attempt);
}
