#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  echo '需要服务器已安装 Docker 和 Compose v2；未自动安装或修改系统。' >&2; exit 1
fi
if [ ! -f .env ]; then
  umask 077
  printf 'MI_USER=mi\nMI_PASSWORD=%s\nMI_PORT=8765\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')" > .env
  echo '已创建私有 .env；请在服务器本地安全查看账号。'
fi
docker compose up -d --build
docker compose ps
echo '仅监听 127.0.0.1；通过 SSH 隧道或已有 HTTPS 反向代理访问。不改防火墙或其他服务。'
