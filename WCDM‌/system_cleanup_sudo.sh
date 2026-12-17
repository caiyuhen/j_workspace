#!/usr/bin/env bash
# =============================================================================
# WCDM 服务器 root 级清理脚本（B 级）
# 执行方式： sudo bash /home/user/WCDM‌/system_cleanup_sudo.sh
# 安全原则：
#   1. 只清理日志/缓存/临时文件/测试服务，不删除任何业务数据、配置、镜像、容器、数据卷
#   2. 容器日志采用 truncate 截断（保留文件句柄），运行中的容器无感知
#   3. 旧内核不在本次处理（当前运行 6.8.0-142，建议重启进入 6.8.0-155 验证后再手动清理）
#   4. 每一步先审计后动作，完整日志写入 /var/log/wcdm_cleanup_<时间戳>.log
# =============================================================================
set -uo pipefail

LOG="/var/log/wcdm_cleanup_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee "$LOG") 2>&1

section() { printf '\n========== %s ==========\n' "$1"; }
fail=0

if [ "$(id -u)" -ne 0 ]; then
  echo "请使用 sudo 或 root 身份执行本脚本"; exit 1
fi

section "0. 清理前基线"
df -hT / | tail -1
free -h | head -2
BEFORE_USED=$(df -B1 / | tail -1 | awk '{print $3}')

# -----------------------------------------------------------------------------
section "1. Docker 容器 JSON 日志（先统计，后 truncate 截断）"
if command -v docker >/dev/null 2>&1; then
  echo "--- 截断前 TOP10 容器日志 ---"
  find /var/lib/docker/containers -name '*-json.log' -type f -printf '%s\t%p\n' 2>/dev/null \
    | sort -rn | head -10 | awk -F'\t' '{printf "%.1f MB\t%s\n", $1/1048576, $2}'
  LOG_TOTAL_BEFORE=$(find /var/lib/docker/containers -name '*-json.log' -type f -printf '%s\n' 2>/dev/null | awk '{s+=$1} END{print s+0}')
  echo "容器日志合计: $((LOG_TOTAL_BEFORE/1048576)) MB"
  find /var/lib/docker/containers -name '*-json.log' -type f -print0 2>/dev/null \
    | xargs -0 -r truncate -s 0 || fail=1
  LOG_TOTAL_AFTER=$(find /var/lib/docker/containers -name '*-json.log' -type f -printf '%s\n' 2>/dev/null | awk '{s+=$1} END{print s+0}')
  echo "截断后合计: $((LOG_TOTAL_AFTER/1048576)) MB（容器运行不受影响，fd 保持打开）"
  echo "运行中容器数: $(docker ps -q | wc -l)"
else
  echo "未安装 docker，跳过"
fi

# -----------------------------------------------------------------------------
section "2. systemd journal 日志真空（保留最近 100MB）"
journalctl --vacuum-size=100M 2>&1 | tail -5 || fail=1

# -----------------------------------------------------------------------------
section "3. sysstat 历史采样（删除 14 天前的 sa 文件）"
if [ -d /var/log/sysstat ]; then
  echo "清理前: $(du -sh /var/log/sysstat | cut -f1)"
  find /var/log/sysstat -maxdepth 1 -type f -name 'sa[0-9]*' -mtime +14 -print -delete 2>/dev/null
  echo "清理后: $(du -sh /var/log/sysstat | cut -f1)"
fi

# -----------------------------------------------------------------------------
section "4. apt 缓存与软件源索引（索引会在 apt update 后自动重建）"
apt-get clean 2>&1 | tail -2
rm -rf /var/lib/apt/lists/*
echo "apt 清理完成，下次 apt update 将自动重建索引"

# -----------------------------------------------------------------------------
section "5. snap 旧版本 revision（仅移除 disabled 的历史修订）"
if command -v snap >/dev/null 2>&1; then
  snap list --all 2>/dev/null | awk '/disabled/{print $1, $3}' | while read -r name rev; do
    [ -n "${name:-}" ] && echo "移除旧修订: $name revision $rev" && snap remove "$name" --revision="$rev"
  done
else
  echo "未安装 snap，跳过"
fi

# -----------------------------------------------------------------------------
section "6. 停用并禁用 iperf3 带宽测试服务（用户确认项）"
if systemctl list-unit-files iperf3.service >/dev/null 2>&1; then
  systemctl disable --now iperf3.service 2>&1 || true
  echo "iperf3 当前状态: active=$(systemctl is-active iperf3 2>/dev/null) enabled=$(systemctl is-enabled iperf3 2>/dev/null)"
else
  echo "未发现 iperf3 服务，跳过"
fi

# -----------------------------------------------------------------------------
section "7. 旧内核（仅提示，不自动删除）"
echo "当前运行内核: $(uname -r)"
dpkg -l 'linux-image-*' 2>/dev/null | awk '/^ii/{print "  已安装: "$2}'
echo "建议：重启确认 6.8.0-155 正常后，再执行（手动）:"
echo "  sudo apt autoremove --purge -y"

# -----------------------------------------------------------------------------
section "8. 清理后状态与稳定性验证"
df -hT / | tail -1
AFTER_USED=$(df -B1 / | tail -1 | awk '{print $3}')
awk -v b="$BEFORE_USED" -v a="$AFTER_USED" 'BEGIN{printf "本次 root 级清理释放: %.2f MB\n", (b-a)/1048576}'
free -h | head -2
uptime
if command -v docker >/dev/null 2>&1; then
  echo "Docker 容器: 运行中 $(docker ps -q | wc -l) 个 / 异常 $(docker ps -q -f health=unhealthy | wc -l) 个"
  docker ps --format 'table {{.Names}}\t{{.Status}}' | head -30
fi
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=index,name,memory.used,memory.total,utilization.gpu --format=csv
fi

section "完成（失败标记: $fail）完整日志: $LOG"
