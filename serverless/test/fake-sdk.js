// 只实现用到的部分，行为照 SDK 文档（tgcloud 0.3.0）：api 失败时抛 BotApiError，kv / cache 的值经过 JSON
export class BotApiError extends Error {
  constructor(code, description, parameters) {
    super(description);
    Object.assign(this, { code, description, parameters });
  }
}

export const calls = []; // [方法, 参数]
export const queue = []; // { name, input, delay }
export const replies = {}; // 方法名 → 函数，返回结果或抛错；没写的返回 true
export const api = new Proxy({}, {
  get: (_, method) => async (params) => {
    calls.push([method, params]);
    return replies[method] ? replies[method](params) : true;
  },
});

class Store {
  data = new Map();
  async get(key) {
    return this.data.has(key) ? JSON.parse(this.data.get(key)) : null;
  }
  async set(key, value) {
    this.data.set(key, JSON.stringify(value));
    return true;
  }
  async compareAndSwap(key, expected, value) {
    const current = this.data.get(key) ?? null;
    if (current !== (expected === null ? null : JSON.stringify(expected))) {
      return { ok: false, value: current === null ? null : JSON.parse(current) };
    }
    this.data.set(key, JSON.stringify(value));
    return { ok: true, value };
  }
  async entries({ prefix }) {
    const keys = [...this.data.keys()].filter((k) => k.startsWith(prefix)).sort();
    return { entries: keys.map((k) => [k, JSON.parse(this.data.get(k))]), cursor: null };
  }
}
export const kv = new Store();
export const cache = new Store();

export const tasks = {
  async enqueue(name, input, { delay }) {
    queue.push({ name, input, delay });
  },
};

export function reset() {
  calls.length = queue.length = 0;
  for (const key of Object.keys(replies)) delete replies[key];
  kv.data.clear();
  cache.data.clear();
}
