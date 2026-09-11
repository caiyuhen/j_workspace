#!/bin/bash
# 健康检查脚本
# 使用方法: bash health_check.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_DIR="$SCRIPT_DIR/../config"

echo "================================"
echo "脊柱数字孪生系统 - 健康检查"
echo "================================"
echo ""

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 检查结果
PASS=0
FAIL=0

# 检查函数
check_service() {
    local name=$1
    local url=$2
    
    printf "检查 %-25s " "$name"
    
    response=$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null || echo "000")
    
    if [ "$response" = "200" ]; then
        echo -e "${GREEN}[正常]${NC} (HTTP $response)"
        ((PASS++))
    else
        echo -e "${RED}[异常]${NC} (HTTP $response)"
        ((FAIL++))
    fi
}

# 检查 Docker 服务
echo "1. Docker 服务状态"
echo "--------------------------------"
if systemctl is-active --quiet docker; then
    echo -e "Docker 服务:              ${GREEN}[运行中]${NC}"
    ((PASS++))
else
    echo -e "Docker 服务:              ${RED}[未运行]${NC}"
    ((FAIL++))
fi
echo ""

# 检查容器状态
echo "2. 容器状态"
echo "--------------------------------"
containers=$(docker compose -f "$CONFIG_DIR/docker-compose.yml" ps -q 2>/dev/null || true)

if [ -z "$containers" ]; then
    echo -e "${RED}警告: 没有运行中的容器${NC}"
    ((FAIL++))
else
    docker compose -f "$CONFIG_DIR/docker-compose.yml" ps
fi
echo ""

# 检查服务健康
echo "3. 服务健康检查"
echo "--------------------------------"

# Gateway (对外暴露)
check_service "Gateway (8080)" "http://localhost:8080/health"

# 内部服务（通过 Gateway 代理检查）
check_service "License Service" "http://localhost:8006/health"
check_service "Patient Service" "http://localhost:8003/health"
check_service "Simulation Service" "http://localhost:8001/health"
check_service "Visualization Service" "http://localhost:8002/health"
check_service "OCR Service" "http://localhost:8004/health"
check_service "X-Ray Service" "http://localhost:8005/health"

echo ""

# 检查数据目录
echo "4. 数据目录检查"
echo "--------------------------------"
DATA_DIR="/data/digital-twin"

for dir in license users patients uploads logs; do
    if [ -d "$DATA_DIR/$dir" ]; then
        size=$(du -sh "$DATA_DIR/$dir" 2>/dev/null | cut -f1)
        printf "%-25s " "$dir"
        echo -e "${GREEN}[存在]${NC} (大小: $size)"
        ((PASS++))
    else
        printf "%-25s " "$dir"
        echo -e "${YELLOW}[不存在]${NC}"
    fi
done
echo ""

# 检查磁盘空间
echo "5. 磁盘空间检查"
echo "--------------------------------"
df -h /data 2>/dev/null || df -h /
echo ""

# 检查内存
echo "6. 内存使用"
echo "--------------------------------"
free -h
echo ""

# 汇总
echo "================================"
echo "检查结果汇总"
echo "================================"
echo -e "通过: ${GREEN}$PASS${NC}"
echo -e "失败: ${RED}$FAIL${NC}"
echo ""

if [ $FAIL -eq 0 ]; then
    echo -e "${GREEN}系统状态: 健康${NC}"
    exit 0
else
    echo -e "${RED}系统状态: 异常${NC}"
    echo "请检查日志: docker compose -f $CONFIG_DIR/docker-compose.yml logs"
    exit 1
fi
