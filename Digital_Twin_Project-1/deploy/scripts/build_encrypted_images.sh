#!/usr/bin/env bash
# ============================================================
# 一键构建所有加密镜像
# 用途: 在部署服务器执行此脚本，构建7个服务的加密Docker镜像
# 依赖: Docker, Git（代码已在此仓库中）
# 输出: 7个 Docker 镜像（digital-twin-*-service:latest）
# ============================================================
set -e

# --- 颜色输出 ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../" && pwd)"
SERVICES_DIR="${PROJECT_ROOT}/services"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}   数字孪生系统 - 加密镜像构建工具${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# --- 服务清单（名称 端口）---
SERVICES=(
    "license-service:8006"
    "patient-service:8003"
    "simulation-service:8001"
    "visualization-service:8002"
    "ocr-service:8004"
    "xray-analysis-service:8005"
    "report-gateway:8000"
)

echo -e "${YELLOW}>>> 检查 Docker 是否运行...${NC}"
if ! docker info > /dev/null 2>&1; then
    echo -e "${RED}错误: Docker 未启动或不可访问${NC}"
    exit 1
fi
echo -e "${GREEN}  ✓ Docker 正常${NC}"
echo ""

echo -e "${YELLOW}>>> 开始构建 ${#SERVICES[@]} 个加密镜像...${NC}"
echo ""

FAILED=()

for SERVICE_INFO in "${SERVICES[@]}"; do
    SERVICE_NAME="${SERVICE_INFO%%:*}"
    PORT="${SERVICE_INFO##*:}"

    echo -e "------------------------------------------------"
    echo -e "${YELLOW}正在构建: ${SERVICE_NAME} (端口 ${PORT})${NC}"

    SERVICE_DIR="${SERVICES_DIR}/${SERVICE_NAME}"

    if [ ! -d "${SERVICE_DIR}" ]; then
        echo -e "${RED}  ✗ 目录不存在: ${SERVICE_DIR}${NC}"
        FAILED+=("${SERVICE_NAME}(目录缺失)")
        continue
    fi

    if [ ! -f "${SERVICE_DIR}/Dockerfile.encrypted" ]; then
        echo -e "${RED}  ✗ 未找到 Dockerfile.encrypted，尝试使用普通 Dockerfile${NC}"
        DOCKERFILE="Dockerfile"
    else
        DOCKERFILE="Dockerfile.encrypted"
    fi

    if [ ! -f "${SERVICE_DIR}/${DOCKERFILE}" ]; then
        echo -e "${RED}  ✗ 没有可用的 Dockerfile${NC}"
        FAILED+=("${SERVICE_NAME}(Dockerfile缺失)")
        continue
    fi

    echo -e "  使用 Dockerfile: ${DOCKERFILE}"

    # --- 构建镜像 ---
    IMAGE_NAME="digital-twin-${SERVICE_NAME}:latest"
    echo -e "  目标镜像: ${IMAGE_NAME}"

    if docker build \
        -f "${SERVICE_DIR}/${DOCKERFILE}" \
        -t "${IMAGE_NAME}" \
        "${SERVICE_DIR}/" 2>&1; then
        echo -e "${GREEN}  ✓ ${SERVICE_NAME} 构建成功${NC}"
    else
        echo -e "${RED}  ✗ ${SERVICE_NAME} 构建失败${NC}"
        FAILED+=("${SERVICE_NAME}")
    fi
    echo ""
done

echo -e "------------------------------------------------"
if [ ${#FAILED[@]} -eq 0 ]; then
    echo -e "${GREEN}✓ 全部 ${#SERVICES[@]} 个镜像构建成功！${NC}"
else
    echo -e "${RED}✗ 失败 ${#FAILED[@]} 个服务:${NC}"
    for s in "${FAILED[@]}"; do
        echo -e "  - ${s}"
    done
fi

echo ""
echo -e "${YELLOW}>>> 当前镜像列表:${NC}"
docker images | grep -E "digital-twin|REPOSITORY" || echo "  (无)"

echo ""
echo -e "下一步: 执行 docker-compose -f docker-compose.encrypted.yml up -d 启动服务"
