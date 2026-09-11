#!/bin/bash
# 导出 Docker 镜像脚本
# 在有网络的环境中运行此脚本，导出镜像用于离线部署
# 使用方法: bash export_images.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
IMAGES_DIR="$SCRIPT_DIR/../images"

echo "================================"
echo "导出 Docker 镜像用于离线部署"
echo "================================"
echo ""

# 创建镜像目录
mkdir -p "$IMAGES_DIR"

# 进入项目目录
cd "$PROJECT_DIR"

# 检查 docker-compose.yml
if [ ! -f "docker-compose.yml" ]; then
    echo "错误: 未找到 docker-compose.yml"
    exit 1
fi

# 构建所有镜像
echo "1. 构建 Docker 镜像..."
echo ""
docker-compose build

echo ""
echo "2. 导出镜像..."
echo ""

# 镜像列表
IMAGES=(
    "digital-twin-license-service:latest"
    "digital-twin-report-gateway:latest"
    "digital-twin-patient-service:latest"
    "digital-twin-simulation-service:latest"
    "digital-twin-visualization-service:latest"
    "digital-twin-ocr-service:latest"
    "digital-twin-xray-analysis-service:latest"
)

# 导出镜像
for image in "${IMAGES[@]}"; do
    # 提取服务名
    name=$(echo "$image" | sed 's/digital-twin-//' | sed 's/:latest//')
    output_file="$IMAGES_DIR/${name}.tar"
    
    printf "导出 %-30s " "$name"
    
    if docker save -o "$output_file" "$image"; then
        size=$(du -h "$output_file" | cut -f1)
        echo "✓ 完成 ($size)"
    else
        echo "✗ 失败"
    fi
done

# 导出基础镜像（可选）
echo ""
read -p "是否导出 Python 基础镜像? (y/N): " export_python
if [ "$export_python" = "y" ] || [ "$export_python" = "Y" ]; then
    echo ""
    echo "拉取并导出 Python 基础镜像..."
    docker pull python:3.10-slim
    docker save -o "$IMAGES_DIR/python-3.10-slim.tar" python:3.10-slim
    echo "✓ Python 基础镜像导出完成"
fi

# 显示结果
echo ""
echo "================================"
echo "镜像导出完成!"
echo "================================"
echo ""
echo "导出目录: $IMAGES_DIR"
echo ""
echo "镜像文件列表:"
ls -lh "$IMAGES_DIR"/*.tar 2>/dev/null || echo "无镜像文件"

# 计算总大小
total_size=$(du -sh "$IMAGES_DIR" | cut -f1)
echo ""
echo "总大小: $total_size"
echo ""
echo "下一步: 将 deploy/ 目录复制到医院内网服务器"
