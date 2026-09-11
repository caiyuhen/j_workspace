#!/bin/bash

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

mkdir -p "$PROJECT_ROOT/logs"
mkdir -p "$PROJECT_ROOT/data/license"
mkdir -p "$PROJECT_ROOT/data/users"
mkdir -p "$PROJECT_ROOT/data/patients"
mkdir -p "$PROJECT_ROOT/data/extracted_data"

export LICENSE_SERVICE_DB_PATH="$PROJECT_ROOT/data/users/users.db"
export LICENSE_SERVICE_LICENSE_PATH="$PROJECT_ROOT/data/license/license.lic"
export PATIENT_SERVICE_DB_PATH="$PROJECT_ROOT/data/patients/patients.db"

if [ ! -f "$LICENSE_SERVICE_LICENSE_PATH" ]; then
    LICENSE_JSON=$(cat << 'EOF'
{
    "version": "1.0",
    "license_id": "LOCAL-DEV-001",
    "license_type": "local-dev",
    "hospital_info": {"name": "Local Dev", "contact": "", "phone": ""},
    "authorization": {
        "max_users": 10,
        "valid_from": "2024-01-01",
        "valid_until": "2099-12-31",
        "features": ["ocr", "xray", "simulation", "visualization"]
    },
    "signature": "local-dev"
}
EOF
)
    KEY=$(python3 -c "
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b'SpineDigitalTwinLicenseSalt2024', iterations=100000)
key = base64.urlsafe_b64encode(kdf.derive(b'SpineDigitalTwin2024LicenseSecretKey32B!'))
fernet = Fernet(key)
import json
data = json.loads('''$LICENSE_JSON''')
encrypted = fernet.encrypt(json.dumps(data, ensure_ascii=False).encode('utf-8'))
print(encrypted.decode('utf-8'))
")
    echo "$KEY" > "$LICENSE_SERVICE_LICENSE_PATH"
    echo "Created default encrypted license.lic"
fi

start_service() {
    local NAME=$1
    local SERVICE_DIR=$2
    local PORT=$3
    local LOG_FILE=$4

    echo "Starting [$NAME] port $PORT..."

    (
        cd "$PROJECT_ROOT/$SERVICE_DIR" || exit 1
        nohup python3 -u -m uvicorn main:app --host 127.0.0.1 --port $PORT > "$PROJECT_ROOT/logs/$LOG_FILE.log" 2>&1 &
        echo $! > "$PROJECT_ROOT/logs/$LOG_FILE.pid"
        echo "  → PID: $(cat "$PROJECT_ROOT/logs/$LOG_FILE.pid")  |  Log: logs/$LOG_FILE.log"
    )
}

echo ""
echo "========================================"
echo "    Starting Digital Twin Services"
echo "========================================"
echo ""

services=(
    "License:services/license-service/src:9006:license"
    "Patient:services/patient-service/src:9013:patient"
    "Simulation:services/simulation-service/src:9002:simulation"
    "Visualization:services/visualization-service/src:9001:visualization"
    "OCR:services/ocr-service/src:9005:ocr"
    "X-Ray:services/xray-analysis-service/src:9004:xray"
    "Gateway:services/report-gateway/src:9997:gateway"
)

echo "Starting services:"
for service in "${services[@]}"; do
    IFS=':' read -r name dir port logfile <<< "$service"
    start_service "$name" "$dir" "$port" "$logfile"
    sleep 2
done

echo ""
echo "Health check:"
all_ok=true
for service in "${services[@]}"; do
    IFS=':' read -r name dir port logfile <<< "$service"
    pidfile="$PROJECT_ROOT/logs/$logfile.pid"

    if [ -f "$pidfile" ]; then
        pid=$(cat "$pidfile")
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "  [FAIL] $name:$port (process exited)"
            all_ok=false
            continue
        fi
    else
        echo "  [FAIL] $name:$port (no PID file)"
        all_ok=false
        continue
    fi

    ok=false
    for attempt in {1..10}; do
        if curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$port/health" | grep -q "200"; then
            ok=true
            break
        fi
        sleep 1
    done

    if $ok; then
        echo "  [OK] $name:$port"
    else
        echo "  [FAIL] $name:$port"
        all_ok=false
    fi
done

echo ""
echo "========================================"
if $all_ok; then
    echo "  All services started successfully!"
    echo ""
    echo "  Main Gateway:   http://127.0.0.1:9997/"
    echo "  Admin Console:  http://127.0.0.1:9997/admin"
else
    echo "  Some services failed to start!"
fi
echo "========================================"
echo ""
echo "Logs: $PROJECT_ROOT/logs/"
echo "To stop all services: ./stop_all.sh"