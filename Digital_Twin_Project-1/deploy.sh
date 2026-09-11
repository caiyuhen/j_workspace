#!/bin/bash
# deploy.sh
# 部署脚本 - Linux版本

ACTION="${1:-start}"

echo "========================================"
echo "脊柱数字孪生系统 - 部署工具"
echo "========================================"

create_data_directories() {
    echo "创建数据目录..."
    
    DATA_DIRS=(
        "data/license"
        "data/users"
        "data/patients"
        "data/extracted_data"
        "data/output"
        "data/timeseries_output"
        "data/source_data"
        "data/logs"
        "backup"
    )
    
    for DIR in "${DATA_DIRS[@]}"; do
        if [ ! -d "$DIR" ]; then
            mkdir -p "$DIR"
            echo "  创建: $DIR"
        fi
    done
}

create_env_file() {
    if [ ! -f ".env" ]; then
        echo "创建环境配置文件..."
        
        # 生成随机JWT密钥
        JWT_SECRET=$(openssl rand -hex 32 2>/dev/null || cat /dev/urandom | tr -dc 'a-zA-Z0-9' | fold -w 32 | head -n 1)
        
        cat > .env << EOF
# JWT密钥（请修改为安全的随机字符串）
JWT_SECRET=$JWT_SECRET
EOF
        
        echo "  已创建 .env 文件"
        echo "  JWT密钥已自动生成"
    fi
}

create_default_license() {
    LICENSE_FILE="data/license/license.lic"
    if [ ! -f "$LICENSE_FILE" ]; then
        echo "创建默认License文件..."
        
        cat > "$LICENSE_FILE" << 'EOF'
{
    "version": "1.0",
    "license_id": "DEMO-00000000-000001",
    "license_type": "demo",
    "hospital_info": {
        "name": "演示医院",
        "contact": "演示",
        "phone": "00000000000"
    },
    "authorization": {
        "max_users": 5,
        "valid_from": "2024-01-01",
        "valid_until": "2099-12-31",
        "features": ["ocr", "xray", "simulation", "visualization"]
    },
    "hardware_binding": {
        "cpu_id_hash": "",
        "mac_hash": "",
        "disk_hash": "",
        "combined_hash": ""
    },
    "metadata": {
        "created_at": "2024-01-01T00:00:00Z",
        "created_by": "演示系统",
        "checksum": "demo"
    },
    "signature": "demo-signature"
}
EOF
        
        echo "  已创建演示License: $LICENSE_FILE"
    fi
}

case "$ACTION" in
    start)
        create_data_directories
        create_env_file
        create_default_license
        
        echo "启动服务..."
        docker-compose up -d
        
        echo "========================================"
        echo "服务已启动！"
        echo "访问地址: http://localhost:8080"
        echo "登录页面: http://localhost:8080/login"
        echo "管理员页面: http://localhost:8080/admin"
        echo "默认管理员账号: admin / admin123"
        echo "========================================"
        ;;
    
    stop)
        echo "停止服务..."
        docker-compose down
        echo "服务已停止"
        ;;
    
    restart)
        echo "重启服务..."
        docker-compose down
        docker-compose up -d
        echo "服务已重启"
        ;;
    
    build)
        echo "构建Docker镜像..."
        docker-compose build
        echo "构建完成"
        ;;
    
    logs)
        docker-compose logs -f
        ;;
    
    status)
        docker-compose ps
        ;;
    
    backup)
        chmod +x backup_data.sh
        ./backup_data.sh
        ;;
    
    *)
        echo "用法: ./deploy.sh <start|stop|restart|build|logs|status|backup>"
        echo ""
        echo "  start   - 启动服务"
        echo "  stop    - 停止服务"
        echo "  restart - 重启服务"
        echo "  build   - 构建Docker镜像"
        echo "  logs    - 查看日志"
        echo "  status  - 查看状态"
        echo "  backup  - 备份数据"
        ;;
esac
