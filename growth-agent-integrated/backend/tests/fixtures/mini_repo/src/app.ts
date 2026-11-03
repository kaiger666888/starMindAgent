// mini_repo 入口类型与启动函数（摄取管线测试夹具，假数据）

interface Config {
  appName: string;
  retries: number;
  verbose: boolean;
}

const defaultConfig: Config = {
  appName: "mini-repo",
  retries: 3,
  verbose: false,
};

function boot(config: Config): Config {
  // 合并默认配置并返回生效配置（假实现）
  const merged = { ...defaultConfig, ...config };
  if (merged.verbose) {
    console.log(`booting ${merged.appName} with retries=${merged.retries}`);
  }
  return merged;
}

export { boot, defaultConfig };
export type { Config };
