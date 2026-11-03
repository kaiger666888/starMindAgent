// mini_repo 工具函数（摄取管线测试夹具，假数据）

export function fmtName(first, last) {
  // 把姓与名拼成展示名
  const full = `${first} ${last}`.trim();
  return full.toUpperCase();
}

export class Store {
  // 极简键值存储（假实现）
  constructor() {
    this.items = new Map();
  }

  set(key, value) {
    this.items.set(key, value);
    return this;
  }

  get(key) {
    return this.items.get(key) || null;
  }

  size() {
    return this.items.size;
  }
}
