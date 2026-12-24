import { kv } from 'sdk';
import { FAILURE_PREFIX } from '../lib/sync.js';

// 列出最近 30 天没同步成功的操作，要到群里手动补上：npm run failures
export default async function () {
  let cursor = null;
  let count = 0;
  do {
    const page = await kv.entries({ prefix: FAILURE_PREFIX, limit: 100, cursor });
    for (const [, f] of page.entries) {
      count += 1;
      console.log(`${f.time} ${f.banned ? '封禁' : '解封'} 用户 ${f.user}，频道 ${f.channel}，群 ${f.group ?? '未知'}：${f.reason}`);
    }
    cursor = page.cursor;
  } while (cursor !== null);
  if (!count) console.log('没有失败记录');
}
