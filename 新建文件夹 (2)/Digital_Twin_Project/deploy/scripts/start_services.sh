#!/bin/bash
# 启动服务脚本
# 使用方法: bash start_services.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_DIR="$SCRIPT_DIR/../config"
DATA_DIR="/data/digital-twin"

echo "================================"
echo "脊柱数字孪生系统 - 启动服务"
echo "================================"
echo ""

# 检查数据目录
echo "检查数据目录..."
for dir in license users patients extracted_data output timeseries_output source_data uploads logs; do
    if [ ! -d "$DATA_DIR/$dir" ]; then
        echo "创建目录: $DATA_DIR/$dir"
        mkdir -p "$DATA_DIR/$dir"
    fi
done

# 设置权限
chown -R $(whoami):$(whoami) "$DATA_DIR" 2>/dev/null || true

# 检查配置文件
if [ ! -f "$CONFIG_DIR/docker-compose.yml" ]; then
    echo "错误: 未找到 docker-compose.yml"
    exit 1
fi

if [ ! -f "$CONFIG_DIR/.env" ]; then
    echo "警告: 未找到 .env 文件，使用默认配置"
    cp "$CONFIG_DIR/.env.example" "$CONFIG_DIR/.env"
fi

# 检查 Docker 服务
if ! systemctl is-active --quiet docker; then
    echo "启动 Docker 服务..."
    systemctl start docker
fi

# 停止旧容器
echo "停止旧容器..."
docker compose -f "$CONFIG_DIR/docker-compose.yml" down 2>/dev/null || true

# 启动服务
echo ""
echo "启动服务..."
docker compose -f "$CONFIG_DIR/docker-compose.yml" up -d

# 等待服务启动
echo ""
echo "等待服务启动..."
sleep 10

# 检查服务状态
echo ""
echo "服务状态:"
docker compose -f "$CONFIG_DIR/docker-compose.yml" ps

# 健康检查
echo ""
echo "健康检查..."
sleep 5

HEALTH_URL="http://localhost:8080/health"
if curl -s -o /dev/null -w "%{http_code}" "$HEALTH_URL" | grep -q "200"; then
    echo "✓ 系统健康检查通过"
else
    echo "⚠ 系统健康检查失败，请检查日志"
fi

echo ""
echo "================================"
echo "服务启动完成!"
echo "访问地址: http://$(hostname -I | awk '{print $1}'):8080"
echo "================================"
