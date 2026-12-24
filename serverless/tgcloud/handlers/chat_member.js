import { banChange, recordChange, syncLatest } from '../lib/sync.js';

// 频道里有人被封禁 / 解封时，在对应的群里做同样的操作。其他成员变化不管。
export default async function (update, ctx) {
  const banned = banChange(update);
  if (banned === null) return;
  const channel = update.chat.id;
  const user = update.new_chat_member.user.id;
  if (await recordChange(channel, user, { id: ctx.update.update_id, banned })) {
    await syncLatest(channel, user, 1);
  }
}
