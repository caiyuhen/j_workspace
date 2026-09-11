#!/bin/bash

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log_files=("license" "patient" "simulation" "visualization" "ocr" "xray" "gateway")

echo ""
echo "========================================"
echo "    Stopping Digital Twin Services"
echo "========================================"
echo ""

for logfile in "${log_files[@]}"; do
    pidfile="$PROJECT_ROOT/logs/$logfile.pid"
    if [ -f "$pidfile" ]; then
        pid=$(cat "$pidfile")
        if kill -0 "$pid" 2>/dev/null; then
            echo "Stopping $logfile (PID: $pid)..."
            kill "$pid"
            for wait_attempt in {1..10}; do
                if ! kill -0 "$pid" 2>/dev/null; then
                    echo "  → $logfile stopped"
                    break
                fi
                sleep 0.5
            done
            if kill -0 "$pid" 2>/dev/null; then
                echo "  → Force killing $logfile (PID: $pid)..."
                kill -9 "$pid"
            fi
        else
            echo "$logfile is not running (PID: $pid)"
        fi
        rm -f "$pidfile"
    else
        echo "$logfile: no PID file found"
    fi
done

echo ""
echo "========================================"
echo "  All services stopped."
echo "========================================"