#!/bin/bash
# backup_data.sh
# 数据备份脚本 - Linux版本

BACKUP_PATH="${1:-./backup}"
KEEP_DAYS="${2:-7}"

echo "========================================"
echo "数据备份工具"
echo "========================================"

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="$BACKUP_PATH/$TIMESTAMP"

# 创建备份目录
mkdir -p "$BACKUP_DIR"

# 备份数据目录
DATA_DIRS=(
    "data/users"
    "data/patients"
    "data/license"
    "data/extracted_data"
    "data/output"
    "data/timeseries_output"
    "data/source_data"
    "data/logs"
)

BACKUP_COUNT=0

for DIR in "${DATA_DIRS[@]}"; do
    if [ -d "$DIR" ]; then
        mkdir -p "$BACKUP_DIR/$DIR"
        cp -r "$DIR"/* "$BACKUP_DIR/$DIR/" 2>/dev/null
        echo "已备份: $DIR"
        ((BACKUP_COUNT++))
    fi
done

if [ $BACKUP_COUNT -eq 0 ]; then
    echo "警告: 没有找到需要备份的数据目录"
    rm -rf "$BACKUP_DIR"
    exit 1
fi

# 创建压缩包
ZIP_FILE="$BACKUP_PATH/backup_$TIMESTAMP.zip"
cd "$BACKUP_PATH"
zip -r "backup_$TIMESTAMP.zip" "$TIMESTAMP" > /dev/null 2>&1
cd - > /dev/null

# 删除临时目录
rm -rf "$BACKUP_DIR"

# 清理旧备份（保留最近N天）
find "$BACKUP_PATH" -name "backup_*.zip" -mtime +$KEEP_DAYS -delete

BACKUP_SIZE=$(du -h "$ZIP_FILE" | cut -f1)

echo "========================================"
echo "备份完成！"
echo "备份文件: $ZIP_FILE"
echo "备份大小: $BACKUP_SIZE"
echo "保留天数: $KEEP_DAYS 天"
echo "========================================"
