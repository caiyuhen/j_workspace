#!/bin/bash
# 数据备份脚本
# 使用方法: bash backup_data.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA_DIR="/data/digital-twin"
BACKUP_DIR="/data/digital-twin-backup"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_NAME="digital-twin-backup-$TIMESTAMP"

echo "================================"
echo "脊柱数字孪生系统 - 数据备份"
echo "================================"
echo ""

# 创建备份目录
mkdir -p "$BACKUP_DIR"

echo "备份目录: $BACKUP_DIR"
echo "数据目录: $DATA_DIR"
echo "备份名称: $BACKUP_NAME"
echo ""

# 创建临时备份目录
TEMP_BACKUP="$BACKUP_DIR/$BACKUP_NAME"
mkdir -p "$TEMP_BACKUP"

# 备份数据库文件
echo "备份数据库..."
cp -r "$DATA_DIR/license" "$TEMP_BACKUP/" 2>/dev/null || echo "  跳过 license (不存在)"
cp -r "$DATA_DIR/users" "$TEMP_BACKUP/" 2>/dev/null || echo "  跳过 users (不存在)"
cp -r "$DATA_DIR/patients" "$TEMP_BACKUP/" 2>/dev/null || echo "  跳过 patients (不存在)"

# 备份配置文件
echo "备份配置..."
cp -r "$DATA_DIR/../deploy/config" "$TEMP_BACKUP/config" 2>/dev/null || true

# 备份上传文件（可选，文件可能很大）
read -p "是否备份上传文件? (y/N): " backup_uploads
if [ "$backup_uploads" = "y" ] || [ "$backup_uploads" = "Y" ]; then
    echo "备份上传文件..."
    cp -r "$DATA_DIR/uploads" "$TEMP_BACKUP/" 2>/dev/null || echo "  跳过 uploads (不存在)"
    cp -r "$DATA_DIR/source_data" "$TEMP_BACKUP/" 2>/dev/null || echo "  跳过 source_data (不存在)"
fi

# 压缩备份
echo ""
echo "压缩备份文件..."
tar -czf "$BACKUP_DIR/$BACKUP_NAME.tar.gz" -C "$BACKUP_DIR" "$BACKUP_NAME"

# 删除临时目录
rm -rf "$TEMP_BACKUP"

# 计算备份大小
BACKUP_SIZE=$(du -h "$BACKUP_DIR/$BACKUP_NAME.tar.gz" | cut -f1)

echo ""
echo "================================"
echo "备份完成!"
echo "备份文件: $BACKUP_DIR/$BACKUP_NAME.tar.gz"
echo "备份大小: $BACKUP_SIZE"
echo "================================"

# 清理旧备份（保留最近 7 个）
echo ""
echo "清理旧备份（保留最近 7 个）..."
cd "$BACKUP_DIR"
ls -t digital-twin-backup-*.tar.gz 2>/dev/null | tail -n +8 | xargs rm -f 2>/dev/null || true

# 显示现有备份
echo "现有备份:"
ls -lh digital-twin-backup-*.tar.gz 2>/dev/null || echo "无备份文件"
