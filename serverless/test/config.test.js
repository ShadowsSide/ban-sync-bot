import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CHANNEL_GROUP_MAP } from '../tgcloud/lib/config.js';

// Python 版写错时启动报错；这里没有启动这一步，部署前跑一遍测试来查
test('CHANNEL_GROUP_MAP 的频道和群 ID 都是负整数', () => {
  for (const [channel, group] of Object.entries(CHANNEL_GROUP_MAP)) {
    assert.match(channel, /^-[1-9]\d*$/, `频道 ID 写错了：${channel}`);
    assert.ok(Number.isSafeInteger(group) && group < 0, `频道 ${channel} 对应的群 ID 写错了：${group}`);
  }
});
