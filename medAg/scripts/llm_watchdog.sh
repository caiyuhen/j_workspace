#!/usr/bin/env bash
# ============================================================
# medAg LLM 自愈看门狗（宿主机侧）
# ------------------------------------------------------------
# 背景：内置「维塔」通道背后的 llm_service（vLLM）偶发僵死——进程活着、
# /health 仍返回 200，但推理引擎卡死（GPU 0%、output 0 toks/s、/ready 503），
# 表现为「提问后长时间无响应 → 前端超时」。而此时 medag 自身的健康探针
# （backend/core/llm_health.py）已能把该状态暴露为 llm.state=down 且
# consecutive_failures 递增——它是「探测器」，但 medag 进程内没有
# docker.sock / docker CLI，无法自行重启容器，所以由本脚本在宿主机侧
# 读取该探针状态，连续失败达到阈值即重启 llm_service 完成「自愈」。
#
# 部署：crontab 每分钟执行一次（见 medAg/scripts/README 或下方注释）。
#   * * * * * /home/user/medAg/scripts/llm_watchdog.sh
#
# 可用环境变量覆盖默认值：
#   MEDAG_HEALTH_URL / LLM_SELFHEAL_THRESHOLD / LLM_SELFHEAL_COOLDOWN_S
#   LLM_SELFHEAL_TARGET / LLM_SELFHEAL_LOG
# ============================================================
set -uo pipefail

HEALTH_URL="${MEDAG_HEALTH_URL:-http://localhost:8765/api/v1/health}"
THRESHOLD="${LLM_SELFHEAL_THRESHOLD:-3}"          # 连续失败次数阈值
COOLDOWN_S="${LLM_SELFHEAL_COOLDOWN_S:-600}"      # 两次重启的最小间隔(秒)，避免重启风暴
TARGET_CONTAINER="${LLM_SELFHEAL_TARGET:-llm_service}"
LOG_FILE="${LLM_SELFHEAL_LOG:-/tmp/medag_llm_watchdog.log}"
STATE_FILE="${LLM_SELFHEAL_STATE:-/tmp/medag_llm_watchdog.last}"

log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*" >> "$LOG_FILE" 2>/dev/null || true; }

resp="$(curl -fsS -m 10 "$HEALTH_URL" 2>/dev/null || true)"
if [ -z "$resp" ]; then
  # 连 medag 健康端点都拿不到（medag 本身异常），不属于 llm 自愈范畴，跳过。
  exit 0
fi

# 从快照里取 llm.enabled / state / consecutive_failures（缺失一律按「无需处理」处理）。
read -r enabled state fails <<EOF
$(printf '%s' "$resp" | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
except Exception:
    print("0 unknown 0"); raise SystemExit
llm = d.get("llm") or {}
enabled = 1 if llm.get("enabled") else 0
state = llm.get("state", "unknown")
fails = int(llm.get("consecutive_failures", 0) or 0)
print(enabled, state, fails)
' 2>/dev/null || echo "0 unknown 0")
EOF

[ "${enabled:-0}" = "1" ] || exit 0
# 仅在「探针判定 down 且连续失败达阈值」时动作；up/unknown 一律不动。
[ "${state:-unknown}" = "down" ] || exit 0
if [ "${fails:-0}" -lt "$THRESHOLD" ]; then exit 0; fi

now="$(date +%s)"
last=0
[ -f "$STATE_FILE" ] && last="$(cat "$STATE_FILE" 2>/dev/null || echo 0)"
if [ $((now - last)) -lt "$COOLDOWN_S" ]; then
  log "LLM 连续失败 ${fails} 次，但仍在冷却期(${COOLDOWN_S}s)内，跳过重启"
  exit 0
fi

log "检测到 LLM 连续失败 ${fails} 次(state=${state})，重启容器 ${TARGET_CONTAINER}"
if docker restart "$TARGET_CONTAINER" >> "$LOG_FILE" 2>&1; then
  echo "$now" > "$STATE_FILE"
  log "已重启 ${TARGET_CONTAINER}，等待其重新加载模型（约数分钟）"
else
  log "重启 ${TARGET_CONTAINER} 失败，请人工检查"
fi
