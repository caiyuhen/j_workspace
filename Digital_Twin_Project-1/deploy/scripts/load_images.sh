#!/bin/bash
# 加载 Docker 镜像脚本
# 使用方法: bash load_images.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
IMAGES_DIR="$SCRIPT_DIR/../images"

echo "正在加载 Docker 镜像..."
echo "镜像目录: $IMAGES_DIR"
echo ""

# 检查镜像目录是否存在
if [ ! -d "$IMAGES_DIR" ]; then
    echo "错误: 镜像目录不存在: $IMAGES_DIR"
    exit 1
fi

# 统计
TOTAL=0
SUCCESS=0
FAILED=0

# 加载所有 .tar 文件
for image_file in "$IMAGES_DIR"/*.tar; do
    if [ -f "$image_file" ]; then
        filename=$(basename "$image_file")
        echo "加载镜像: $filename"
        
        if docker load -i "$image_file"; then
            echo "  ✓ 成功"
            ((SUCCESS++))
        else
            echo "  ✗ 失败"
            ((FAILED++))
        fi
        ((TOTAL++))
        echo ""
    fi
done

# 显示结果
echo "================================"
echo "镜像加载完成"
echo "总计: $TOTAL"
echo "成功: $SUCCESS"
echo "失败: $FAILED"
echo "================================"

# 显示已加载的镜像
echo ""
echo "已加载的镜像:"
docker images | grep -E "REPOSITORY|digital-twin"

# 如果全部成功
if [ $FAILED -eq 0 ] && [ $TOTAL -gt 0 ]; then
    exit 0
else
    exit 1
fi
