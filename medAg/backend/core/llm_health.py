"""维塔大模型健康探针（medag 侧主动探活）。

背景：llm_service 的 /health 只判断「模型对象是否已加载」，属于浅检查，
推理引擎卡死时它仍返回 200；medag 侧此前也没有任何对 LLM 的主动探活，
于是「LLM 调用失败 / 推理引擎停滞」只能等用户真正提问时才暴露，
表现为「提问后长时间无响应 / 报错」，排查只能翻日志。

本模块在 medag 进程内起一个后台协程，周期性对维塔通道做一次极小生成
（1 token）探活并计时，把结果缓存在内存里，由 /api/v1/health 暴露，
使「进程活着但推理不可用」成为可观测状态。

设计取舍：
- 探活走与业务完全相同的维塔通道（LLMService.from_config(vita_config())），
  只把生成量压到 1 token，避免引入「探针通过但业务不通」的假阴性。
- 单次探活硬超时（默认 30s）：健康的 vLLM 对 1-token 请求应在 1s 内返回，
  30s 仍无结果即判定引擎停滞——这正是要捕捉的故障形态。
- 探针失败不抛出、不影响主进程，仅记录状态。
"""
import asyncio
import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, Optional

from backend.core.algorithm_params import ALGORITHM_PARAMS

logger = logging.getLogger(__name__)

# 探活间隔与单次上限（秒），可用环境变量覆盖，便于按机器负载调整。
PROBE_INTERVAL_S = float(os.getenv("LLM_HEALTH_PROBE_INTERVAL", "60"))
PROBE_TIMEOUT_S = float(os.getenv("LLM_HEALTH_PROBE_TIMEOUT", "30"))
# 供测试 / 特殊部署关闭后台探活（不设置即默认开启）。
PROBE_DISABLED = os.getenv("LLM_HEALTH_PROBE_DISABLED", "").lower() in ("1", "true", "yes")
# 迟滞阈值：连续失败达到该次数才把对外状态置为 down，单次成功立即恢复 up，
# 避免上游单次抖动导致健康状态频繁跳变与误告警。首次探活（状态为 unknown）
# 失败时仍立即置 down，不让健康检查长时间停留在未知态。
# 默认值集中出处见 backend/core/algorithm_params.py（llm_health_fail_threshold）；
# 仍保留原 LLM_HEALTH_FAIL_THRESHOLD 环境变量以覆盖该值。
FAIL_THRESHOLD = int(os.getenv(
    "LLM_HEALTH_FAIL_THRESHOLD", str(ALGORITHM_PARAMS.llm_health_fail_threshold)
))


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class LLMHealthProbe:
    """后台周期探活器（单例）。"""

    def __init__(self, interval_s: float = PROBE_INTERVAL_S, timeout_s: float = PROBE_TIMEOUT_S):
        self.interval_s = interval_s
        self.timeout_s = timeout_s
        self._task: Optional[asyncio.Task] = None
        self._stopped = asyncio.Event()
        self._lock = asyncio.Lock()
        # state: "unknown"(尚未探活) / "up" / "down"
        self._state: str = "unknown"
        self._latency_ms: Optional[float] = None
        self._checked_at: Optional[str] = None
        self._last_ok_at: Optional[str] = None
        self._last_error: Optional[str] = None
        self._consecutive_failures: int = 0
        self._total_probes: int = 0
        self._total_failures: int = 0

    # ---------------- 生命周期 ----------------
    async def start(self) -> None:
        if PROBE_DISABLED:
            logger.info("LLM 健康探针已通过 LLM_HEALTH_PROBE_DISABLED 关闭")
            return
        if self._task and not self._task.done():
            return
        self._stopped.clear()
        self._task = asyncio.create_task(self._run(), name="llm-health-probe")
        logger.info(
            "LLM 健康探针已启动: interval=%ss, timeout=%ss", self.interval_s, self.timeout_s
        )

    async def stop(self) -> None:
        self._stopped.set()
        task = self._task
        self._task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.debug("LLM 健康探针退出异常", exc_info=True)

    async def _run(self) -> None:
        # 启动即探一次，尽快把状态从 unknown 转为 up/down；之后按间隔轮询。
        while not self._stopped.is_set():
            try:
                await self._probe_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("LLM 健康探针执行异常", exc_info=True)
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self.interval_s)
            except asyncio.TimeoutError:
                continue

    # ---------------- 单次探活 ----------------
    async def _probe_once(self) -> None:
        from backend.core.llm_service import LLMService
        from backend.core.user_models import vita_config

        messages = [{"role": "user", "content": "ping"}]
        started = time.monotonic()
        error: Optional[str] = None
        try:
            svc = LLMService.from_config(vita_config())
            await asyncio.wait_for(
                svc._vita_request(messages, budget=self.timeout_s, max_tokens=1),
                timeout=self.timeout_s + 5.0,
            )
        except asyncio.TimeoutError:
            error = f"探针超时(>{self.timeout_s:.0f}s)，推理引擎可能已停滞"
        except Exception as exc:  # noqa: BLE001 - 探针失败一律降级为 down
            error = f"{type(exc).__name__}: {exc}"
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)

        async with self._lock:
            self._total_probes += 1
            self._checked_at = _now_iso()
            self._latency_ms = elapsed_ms
            if error is None:
                self._state = "up"
                self._last_ok_at = self._checked_at
                self._last_error = None
                self._consecutive_failures = 0
            else:
                self._last_error = error
                self._consecutive_failures += 1
                self._total_failures += 1
                # 迟滞：仅当连续失败达到阈值、或此前尚为 unknown 时才置 down，
                # 否则维持上一次状态（单次抖动不改变对外健康判定）。
                if (
                    self._consecutive_failures >= FAIL_THRESHOLD
                    or self._state == "unknown"
                ):
                    self._state = "down"
                logger.warning("LLM 健康探针失败(连续 %d 次): %s", self._consecutive_failures, error)

    # ---------------- 对外快照 ----------------
    def snapshot(self) -> Dict[str, Any]:
        """返回最近一次探活结果，供 /api/v1/health 暴露。"""
        return {
            "enabled": not PROBE_DISABLED,
            "state": self._state,
            "up": self._state == "up",
            "latency_ms": self._latency_ms,
            "checked_at": self._checked_at,
            "last_ok_at": self._last_ok_at,
            "last_error": self._last_error,
            "consecutive_failures": self._consecutive_failures,
            "total_probes": self._total_probes,
            "total_failures": self._total_failures,
            "probe_interval_s": self.interval_s,
            "probe_timeout_s": self.timeout_s,
        }


# 全局单例：main.py 的 lifespan 负责 start/stop，/api/v1/health 读 snapshot()。
llm_health_probe = LLMHealthProbe()
