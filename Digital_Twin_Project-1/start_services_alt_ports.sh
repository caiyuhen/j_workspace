#!/bin/bash

# start_services_alt_ports.sh
# 脊柱数字孪生项目 - Linux/macOS 一键启动脚本 (9000-9005 端口段)

echo "Starting Spine Digital Twin Microservices on alt ports (9000-9005)..."

# 获取当前脚本所在目录的绝对路径
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 创建 logs 目录用于存放各服务的输出日志
mkdir -p "$PROJECT_ROOT/logs"

# 函数：在后台启动服务并将日志重定向到文件
# 用 (...) 子 shell 包裹，避免 cd 影响后续调用
start_service() {
    local SERVICE_DIR=$1
    local COMMAND=$2
    local LOG_FILE=$3

    echo "Starting $SERVICE_DIR..."

    (
        cd "$PROJECT_ROOT/services/$SERVICE_DIR/src" || exit 1
        nohup $COMMAND > "$PROJECT_ROOT/logs/$LOG_FILE.log" 2>&1 &
        echo $! > "$PROJECT_ROOT/logs/$LOG_FILE.pid"
        echo "  → PID: $(cat "$PROJECT_ROOT/logs/$LOG_FILE.pid")  |  Log: logs/$LOG_FILE.log"
    )
}

# 1. 启动基础支撑服务（注意：尽可能并行启动，但要等 gateway 依赖的服务就绪）
start_service "patient-service"        "python3 -m uvicorn main:app --host 0.0.0.0 --port 9003 --reload" "patient"
start_service "simulation-service"    "python3 -m uvicorn main:app --host 0.0.0.0 --port 9001 --reload" "simulation"
start_service "visualization-service"  "python3 -m uvicorn main:app --host 0.0.0.0 --port 9002 --reload" "visualization"
start_service "ocr-service"           "python3 -m uvicorn main:app --host 0.0.0.0 --port 9004 --reload" "ocr"
start_service "xray-analysis-service"  "python3 -m uvicorn main:app --host 0.0.0.0 --port 9005 --reload" "xray"

# 等后端服务启动（简单 sleep，或换成轮询 /health）
echo ""
echo "Waiting for backend services to be ready..."
sleep 3

# 2. 启动网关服务（依赖上面 5 个服务）
echo "Starting report-gateway..."
(
    cd "$PROJECT_ROOT/services/report-gateway/src" || exit 1
    export PATIENT_SERVICE_URL="http://127.0.0.1:9003"
    export SIMULATION_SERVICE_URL="http://127.0.0.1:9001"
    export VISUALIZATION_SERVICE_URL="http://127.0.0.1:9002"
    export OCR_SERVICE_URL="http://127.0.0.1:9004"
    export XRAY_SERVICE_URL="http://127.0.0.1:9005"
    nohup python3 -m uvicorn main:app --host 0.0.0.0 --port 9000 --reload > "$PROJECT_ROOT/logs/gateway.log" 2>&1 &
    echo $! > "$PROJECT_ROOT/logs/gateway.pid"
    echo "  → PID: $(cat "$PROJECT_ROOT/logs/gateway.pid")  |  Log: logs/gateway.log"
)

LOCAL_IP=$(ifconfig | grep "inet " | grep -v 127.0.0.1 | awk '{print $2}' | head -1)

echo ""
echo "========================================================"
echo "All services started in background."
echo "  Local:          http://127.0.0.1:9000/"
echo "  Network:        http://${LOCAL_IP:-YOUR_IP}:9000/"
echo "  Gateway health: http://127.0.0.1:9000/health"
echo "  Smoke test:     python ./run_multimodal_smoke_checks.py"
echo "  Logs:           $PROJECT_ROOT/logs/"
echo "========================================================"
echo "To stop all services: ./stop_services_alt_ports.sh"
