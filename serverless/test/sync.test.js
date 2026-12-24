import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import handler from '../tgcloud/handlers/chat_member.js';
import { CHANNEL_GROUP_MAP } from '../tgcloud/lib/config.js';
import { FAILURE_PREFIX, MAX_ATTEMPTS, MAX_DELAY } from '../tgcloud/lib/sync.js';
import retrySync from '../tgcloud/tasks/retrySync.js';
import showFailures from '../tgcloud/tasks/showFailures.js';
import { BotApiError, calls, kv, queue, replies, reset } from './fake-sdk.js';

const CHANNEL = -1001, LINKED = -1002, MAPPED = -1003, USER = 42;
const BAN = ['banChatMember', { chat_id: LINKED, user_id: USER, revoke_messages: true }];
const UNBAN = ['unbanChatMember', { chat_id: LINKED, user_id: USER, only_if_banned: true }];
const LOOKUP = ['getChat', { chat_id: CHANNEL }];

beforeEach((t) => {
  reset();
  for (const key of Object.keys(CHANNEL_GROUP_MAP)) delete CHANNEL_GROUP_MAP[key];
  replies.getChat = () => ({ id: CHANNEL, type: 'channel', linked_chat_id: LINKED });
  for (const level of ['log', 'warn', 'error']) t.mock?.method(console, level, () => {});
});

const change = (before, after, id = 1, type = 'channel') => handler({
  chat: { id: CHANNEL, type },
  old_chat_member: { status: before, user: { id: USER } },
  new_chat_member: { status: after, user: { id: USER } },
}, { update: { update_id: id } });

const actions = () => calls.filter(([method]) => method !== 'getChat');
const failures = async () => (await kv.entries({ prefix: FAILURE_PREFIX })).entries.map(([, f]) => f);
const failTimes = (n, error) => () => {
  if (n-- > 0) throw error;
  return true;
};
/** 依次执行排队的重试，返回每次等的秒数 */
async function runQueue() {
  const delays = [];
  while (queue.length) {
    const task = queue.shift();
    assert.equal(task.name, 'retrySync');
    delays.push(task.delay);
    await retrySync(task.input);
  }
  return delays;
}

test('封禁同步到讨论群，并删除消息', async () => {
  await change('member', 'kicked');
  assert.deepEqual(calls, [LOOKUP, BAN]);
});

test('解封只解除封禁，不踢普通成员', async () => {
  await change('kicked', 'left');
  assert.deepEqual(actions(), [UNBAN]);
});

test('其他成员变化和频道以外的变化不管', async () => {
  await change('left', 'member');
  await change('member', 'left');
  await change('kicked', 'kicked');
  await change('member', 'kicked', 1, 'supergroup');
  assert.deepEqual(calls, []);
});

test('CHANNEL_GROUP_MAP 优先，不查频道', async () => {
  CHANNEL_GROUP_MAP[String(CHANNEL)] = MAPPED;
  await change('member', 'kicked');
  assert.deepEqual(calls, [['banChatMember', { ...BAN[1], chat_id: MAPPED }]]);
});

test('讨论群查到后缓存', async () => {
  await change('member', 'kicked', 1);
  await change('kicked', 'left', 2);
  assert.deepEqual(calls, [LOOKUP, BAN, UNBAN]);
});

test('没有绑定讨论群：记为失败，不缓存，绑定后就能同步', async () => {
  replies.getChat = () => ({ id: CHANNEL });
  await change('member', 'kicked', 1);
  assert.deepEqual(actions(), []);
  assert.match((await failures())[0].reason, /没有绑定讨论群/);
  replies.getChat = () => ({ linked_chat_id: LINKED });
  await change('kicked', 'left', 2);
  assert.deepEqual(actions(), [UNBAN]);
});

test('限流：按 Telegram 给的秒数重试', async () => {
  replies.banChatMember = failTimes(1, new BotApiError(429, 'Too Many Requests', { retry_after: 90 }));
  await change('member', 'kicked');
  assert.deepEqual(await runQueue(), [90]);
  assert.deepEqual(actions(), [BAN, BAN]);
  assert.deepEqual(await failures(), []);
});

test('限流要等太久：放弃并记为失败', async () => {
  replies.banChatMember = failTimes(1, new BotApiError(429, 'Too Many Requests', { retry_after: MAX_DELAY + 1 }));
  await change('member', 'kicked');
  assert.deepEqual(queue, []);
  assert.equal((await failures()).length, 1);
});

for (const error of [new BotApiError(502, 'Bad Gateway'), new Error('request failed')]) {
  test(`临时错误（${error.message}）：间隔翻倍，次数用完记为失败`, async () => {
    replies.banChatMember = failTimes(Infinity, error);
    await change('member', 'kicked');
    assert.deepEqual(await runQueue(), [1, 2, 4, 8]);
    assert.equal(actions().length, MAX_ATTEMPTS);
    const [failure] = await failures();
    assert.deepEqual([failure.user, failure.channel, failure.group, failure.banned], [USER, CHANNEL, LINKED, true]);
  });
}

test('查频道失败也重试', async () => {
  let first = true;
  replies.getChat = () => {
    if (first) { first = false; throw new Error('request failed'); }
    return { linked_chat_id: LINKED };
  };
  await change('member', 'kicked');
  assert.deepEqual(await runQueue(), [1]);
  assert.deepEqual(actions(), [BAN]);
});

test('没权限：不重试，记为失败', async () => {
  replies.banChatMember = failTimes(1, new BotApiError(400, 'Bad Request: not enough rights'));
  await change('member', 'kicked');
  assert.deepEqual(queue, []);
  assert.match((await failures())[0].reason, /400 .*not enough rights/);
});

test('封禁等待重试期间解封了：重试不会再封上', async () => {
  replies.banChatMember = failTimes(1, new BotApiError(429, 'Too Many Requests', { retry_after: 5 }));
  await change('member', 'kicked', 1);
  await change('kicked', 'left', 2);
  await runQueue();
  assert.deepEqual(actions(), [BAN, UNBAN, UNBAN]);
});

test('更新到达的顺序乱了：旧的不执行', async () => {
  await change('kicked', 'left', 2);
  await change('member', 'kicked', 1);
  assert.deepEqual(actions(), [UNBAN]);
});

test('执行封禁的同时解封了：最后以解封为准', async () => {
  let once = true;
  replies.banChatMember = async () => {
    if (once) { once = false; await change('kicked', 'left', 2); } // 解封先完成，封禁后完成
    return true;
  };
  await change('member', 'kicked', 1);
  assert.deepEqual(actions(), [BAN, UNBAN, UNBAN]);
});

test('showFailures 列出失败记录', async (t) => {
  const log = t.mock.method(console, 'log', () => {});
  await showFailures();
  assert.equal(log.mock.calls[0].arguments[0], '没有失败记录');
  replies.unbanChatMember = failTimes(1, new BotApiError(403, 'Forbidden'));
  await change('kicked', 'left');
  await showFailures();
  assert.match(log.mock.calls[1].arguments[0], /解封 用户 42，频道 -1001，群 -1002：403 Forbidden/);
});
