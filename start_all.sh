#!/usr/bin/env bash
# starMindAgent 全栈启动脚本：DB 容器(等就绪) -> 后端 :8000 -> 前端 :5166
# 供任务计划程序开机自启调用，也可手动执行。
# 幂等：已在监听的端口直接跳过，不重复起进程。

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

# 日志统一落文件（计划任务调 stdout 会被丢弃，脚本内部重定向保证可追溯）
# 周期触发下日志持续追加，超 1MB 轮转防膨胀
LOG=/tmp/starMind_autostart.log
if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 1048576 ]; then
  mv -f "$LOG" "$LOG.old"
fi
exec >> "$LOG" 2>&1

ROOT="$(cd "$(dirname "$0")" && pwd)"

# -- 1. DB 容器：Docker 引擎就绪后启动（开机时 Docker Desktop 可能还在启动） --
for i in $(seq 1 12); do
  if docker ps 2>/dev/null | grep -q growth-agent-db-1; then
    log "DB 容器已在运行"
    break
  fi
  if docker info >/dev/null 2>&1; then
    docker start growth-agent-db-1 >/dev/null 2>&1 && log "DB 容器已启动" && break
  fi
  log "等待 Docker 引擎... ($i/12)"
  sleep 10
done

# 端口占用检查：必须词边界匹配（":8000.*" 会误命中 :80001 这类长端口）
listening() { netstat -ano | grep "LISTENING" | grep -qE "[:.]$1\b"; }

# -- 2. 后端 :8000 --
if listening 8000; then
  log "后端 :8000 已在监听，跳过"
else
  # 密钥从仓库根 .env.local 加载（文件已被 .gitignore 忽略）；env 已有则直接用；
  # 两者皆无即明确报错退出（fail-fast），严禁硬编码进脚本（旧 key 已泄露进 git 历史）
  # set -a：source 进来的变量自动 export（否则 nohup 子进程拿不到 key，LLM 调用 Bearer 空值）
  [ -f "$ROOT/.env.local" ] && { set -a; . "$ROOT/.env.local"; set +a; }
  : "${LLM_API_KEY:?LLM_API_KEY 未设置：请在环境变量中提供该值，或写入仓库根 .env.local（已被 .gitignore 忽略，严禁提交）。旧 key 已泄露，见 .planning/STATE.md}"
  # LLM 网关选择固化（与 start_backend.sh 一致）：ai-nexus openai 兼容
  export LLM_BACKEND=openai
  export LLM_BASE_URL=https://ai-nexus-apisix-internal.prod.ecp.digitalvolvo.com/v1
  export LLM_MODEL=kimi-k3.1-pro
  cd "$ROOT/growth-agent-integrated/backend"
  nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 \
    > /tmp/starMind_backend.log 2>&1 &
  log "后端启动中 -> /tmp/starMind_backend.log"
fi

# -- 3. 前端 :5166 --
if listening 5166; then
  log "前端 :5166 已在监听，跳过"
else
  cd "$ROOT/growth-agent-integrated/frontend"
  nohup npx vite --port 5166 > /tmp/starMind_frontend.log 2>&1 &
  log "前端启动中 -> /tmp/starMind_frontend.log"
fi

log "完成。前端 http://localhost:5166"
