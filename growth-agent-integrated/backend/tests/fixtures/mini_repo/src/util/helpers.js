// mini_repo 工具函数（摄取管线测试夹具，假数据）

export function fmtName(first, last) {
  // 把姓与名拼成展示名：空格分隔，全部大写
  const firstPart = (first || "").trim();
  const lastPart = (last || "").trim();
  const full = `${firstPart} ${lastPart}`.trim();
  if (!full) {
    return "ANONYMOUS";
  }
  return full.toUpperCase();
}

export class Store {
  // 极简键值存储（假实现）：内存 Map，无持久化
  constructor(namespace = "default") {
    this.namespace = namespace;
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
