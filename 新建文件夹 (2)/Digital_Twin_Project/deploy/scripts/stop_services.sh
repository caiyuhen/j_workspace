#!/bin/bash
# 停止服务脚本
# 使用方法: bash stop_services.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_DIR="$SCRIPT_DIR/../config"

echo "================================"
echo "脊柱数字孪生系统 - 停止服务"
echo "================================"
echo ""

# 停止服务
echo "正在停止服务..."
docker compose -f "$CONFIG_DIR/docker-compose.yml" down

echo ""
echo "服务已停止"

# 显示容器状态
echo ""
echo "当前容器状态:"
docker ps -a | grep -E "CONTAINER ID|digital-twin" || echo "无相关容器"

echo ""
echo "================================"
echo "服务停止完成"
echo "================================"
