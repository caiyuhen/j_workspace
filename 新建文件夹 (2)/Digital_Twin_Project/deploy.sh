#!/bin/bash
# deploy.sh
# 部署脚本 - Linux版本

ACTION="${1:-start}"

echo "========================================"
echo "脊柱数字孪生系统 - 部署工具"
echo "========================================"

create_data_directories() {
    echo "创建数据目录..."
    
    DATA_DIRS="data/license data/users data/patients data/extracted_data data/output data/timeseries_output data/source_data data/uploads data/logs backup"
    
    for DIR in $DATA_DIRS; do
        if [ ! -d "$DIR" ]; then
            mkdir -p "$DIR"
            echo "  创建: $DIR"
        fi
    done
}

create_encrypted_license() {
    LICENSE_FILE="data/license/license.lic"
    if [ ! -f "$LICENSE_FILE" ]; then
        echo "创建默认License文件（加密格式）..."
        
        if command -v python3 &> /dev/null; then
            python3 << 'PYEOF'
import json
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

def get_fernet_key(password: str) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"SpineDigitalTwinLicenseSalt2024",
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode()))

lic = {
    "version": "1.0",
    "license_id": "DEMO-DOCKER-000001",
    "license_type": "demo",
    "hospital_info": {
        "name": "演示医院",
        "contact": "演示",
        "phone": "00000000000"
    },
    "authorization": {
        "max_users": 10,
        "valid_from": "2024-01-01",
        "valid_until": "2099-12-31",
        "features": ["ocr", "xray", "simulation", "visualization"]
    },
    "signature": "demo-license"
}

key = get_fernet_key("SpineDigitalTwin2024LicenseSecretKey32B!")
fernet = Fernet(key)
encrypted = fernet.encrypt(json.dumps(lic, ensure_ascii=False).encode('utf-8'))

with open("data/license/license.lic", "w", encoding="utf-8") as f:
    f.write(encrypted.decode('utf-8'))

print("  已创建加密演示License")
PYEOF
        else
            echo "  警告: 未找到 Python，请手动上传加密的 License 文件到 data/license/license.lic"
        fi
    fi
}

case "$ACTION" in
    start)
        create_data_directories
        create_encrypted_license
        
        echo "启动服务..."
        docker compose up -d
        
        echo "========================================"
        echo "服务已启动！"
        echo "访问地址: http://localhost:9997"
        echo "管理员页面: http://localhost:9997/admin"
        echo "默认管理员账号: admin / admin123"
        echo "========================================"
        echo ""
        echo "提示:"
        echo "  首次访问请先完成系统初始化（自动生成 RSA 密钥）"
        echo "  如需对接外部系统，请在管理员页面配置外部公钥"
        ;;
    
    stop)
        echo "停止服务..."
        docker compose down
        echo "服务已停止"
        ;;
    
    restart)
        echo "重启服务..."
        docker compose down
        docker compose up -d
        echo "服务已重启"
        ;;
    
    build)
        echo "构建Docker镜像..."
        docker compose build
        echo "构建完成"
        ;;
    
    logs)
        docker compose logs -f
        ;;
    
    status)
        docker compose ps
        ;;
    
    update)
        echo "更新服务..."
        docker compose pull
        docker compose up -d
        echo "更新完成"
        ;;
    
    *)
        echo "用法: ./deploy.sh <start|stop|restart|build|logs|status|update>"
        echo ""
        echo "  start   - 启动服务"
        echo "  stop    - 停止服务"
        echo "  restart - 重启服务"
        echo "  build   - 构建Docker镜像"
        echo "  logs    - 查看日志"
        echo "  status  - 查看状态"
        echo "  update  - 更新并重启服务"
        ;;
esac
