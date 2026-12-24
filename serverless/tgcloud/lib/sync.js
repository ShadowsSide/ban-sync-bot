// 频道封禁 / 解封 → 群里做同样的操作。
//
// 和 Python 版不同：更新可能同时处理，重试也不是原地等，而是排一个后台任务。所以不能“收到什么就做什么”：
// 先封禁（被限流，等重试）再解封，重试会把已经解封的人又封上。做法是把每个人在频道里的最新状态记在 kv 里，
// 每次执行都以它为准；执行完发现状态又变了，就按新的再做一次。封禁、解封重复执行没有副作用。
import { api, BotApiError, cache, kv, tasks } from 'sdk';
import { CHANNEL_GROUP_MAP } from './config.js';

export const MAX_ATTEMPTS = 5;
export const MAX_DELAY = 3600; // 秒：限流要求等得比这还久就放弃，记为失败
export const FAILURE_PREFIX = 'failed:';
// 要比全部重试加起来长；又要短于 7 天：Telegram 一周没有新更新时，update_id 会重新随机取，不能再和旧的比大小
const STATE_TTL = 2 * 86400;
const FAILURE_TTL = 30 * 86400;
const GROUP_TTL = 3600; // 换绑讨论群后最多 1 小时生效

const stateKey = (channel, user) => `state:${channel}:${user}`;

/** 频道里的封禁返回 true，解封返回 false；加入、退出、设为管理员等，以及频道以外的变化返回 null。 */
export function banChange(update) {
  if (update.chat.type !== 'channel') return null;
  const before = update.old_chat_member.status === 'kicked';
  const after = update.new_chat_member.status === 'kicked';
  return before === after ? null : after;
}

/** 记下最新状态 { id: update_id, banned }。已经有更新的状态（更新到达的顺序乱了）时不记，返回 false。 */
export async function recordChange(channel, user, change) {
  const key = stateKey(channel, user);
  let current = await kv.get(key);
  while (!current || current.id < change.id) {
    const result = await kv.compareAndSwap(key, current, change, { ttl: STATE_TTL });
    if (result.ok) return true;
    current = result.value;
  }
  return false;
}

/** 把记下的最新状态同步到群里。attempt：第几次尝试，从 1 开始。 */
export async function syncLatest(channel, user, attempt) {
  const latest = () => kv.get(stateKey(channel, user), { consistent: true });
  let state = await latest();
  while (state) {
    let group = null;
    try {
      group = await targetGroup(channel);
      if (group === null) {
        return await recordFailure(channel, user, state, null, '频道没有绑定讨论群，也不在 CHANNEL_GROUP_MAP 里');
      }
      await apply(group, user, state.banned);
    } catch (e) {
      const delay = retryDelay(e, attempt);
      if (delay === null) return await recordFailure(channel, user, state, group, describe(e));
      console.warn(`同步失败，${delay} 秒后重试（第 ${attempt} 次）：${describe(e)}`);
      return await tasks.enqueue('retrySync', { channel, user, attempt: attempt + 1 }, { delay });
    }
    const now = await latest();
    if (!now || now.id === state.id) return;
    state = now;
  }
}

function apply(group, user, banned) {
  return banned
    ? api.banChatMember({ chat_id: group, user_id: user, revoke_messages: true }) // 一并删掉他在群里的消息
    : api.unbanChatMember({ chat_id: group, user_id: user, only_if_banned: true }); // 不会把普通成员踢出去
}

/** 频道对应的群：CHANNEL_GROUP_MAP 优先，其次是绑定的讨论群（查到才缓存）。没有就返回 null。 */
async function targetGroup(channel) {
  if (Object.hasOwn(CHANNEL_GROUP_MAP, channel)) return CHANNEL_GROUP_MAP[channel];
  const key = `group:${channel}`;
  const cached = await cache.get(key);
  if (cached !== null) return cached;
  const { linked_chat_id: group } = await api.getChat({ chat_id: channel });
  if (!group) return null;
  await cache.set(key, group, { ttl: GROUP_TTL });
  return group;
}

/** 多少秒后重试；null 表示不用再试（没权限、找不到群等 4xx，次数用完，或要等太久）。 */
function retryDelay(error, attempt) {
  if (attempt >= MAX_ATTEMPTS) return null;
  if (error instanceof BotApiError) {
    if (error.code === 429) {
      const wait = error.parameters?.retry_after ?? 1;
      return wait <= MAX_DELAY ? wait : null;
    }
    if (error.code >= 400 && error.code < 500) return null;
  }
  return 2 ** (attempt - 1); // Telegram 出错或网络错误：1、2、4、8 秒
}

function describe(error) {
  return error instanceof BotApiError ? `${error.code} ${error.description}` : String(error);
}

/** 部署后看不到日志，失败要存下来，否则没人知道漏了哪个（npm run failures 查看）。 */
async function recordFailure(channel, user, state, group, reason) {
  const time = new Date().toISOString();
  console.error(`没能同步${state.banned ? '封禁' : '解封'}：用户 ${user}，频道 ${channel}：${reason}`);
  await kv.set(`${FAILURE_PREFIX}${Date.now()}:${user}`,
    { time, channel, group, user, banned: state.banned, reason }, { ttl: FAILURE_TTL });
}
