"""
MedAg Batch Runner（批量任务入口）

参考 Hermes Agent Runtime 图1：Batch Runner 是「批量任务入口」，
逐条把任务经 ``BatchAdapter`` → ``UnifiedTaskEntry.submit(entry_kind="batch")``
流入同一个 Agent 核心，与 HTTP / WS / CLI 共享运行时。

输入 JSON 格式（数组，每项至少含 message）::

    [
      {"message": "检索 NSCLC 最新进展", "module": "literature_search"},
      {"message": "计算样本量", "module": "sample_size", "context": {"alpha": 0.05}}
    ]

用法::

    python -m cli.batch_runner tasks.json
    python -m cli.batch_runner tasks.json --output results.json
    python -m cli.batch_runner tasks.json --token <jwt>
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# 确保 medAg 仓库根目录在 sys.path 中
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _resolve_user_id(token: Optional[str]) -> Optional[int]:
    if not token:
        return None
    try:
        from backend.modules.auth.security import decode_access_token

        payload = decode_access_token(token)
        if payload and payload.get("sub") is not None:
            return int(payload["sub"])
    except Exception as exc:  # noqa: BLE001
        print(f"[batch] token 解析失败，回退内置模型: {exc}", file=sys.stderr)
    return None


def _load_tasks(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("任务文件必须是 JSON 数组")
    return data


async def _run_batch(tasks: List[Dict[str, Any]], user_id: Optional[int]) -> List[Dict[str, Any]]:
    from backend.core.task_entry import UnifiedTaskEntry, ResultReturnLayer

    results: List[Dict[str, Any]] = []
    entry = UnifiedTaskEntry(entry_kind="batch")

    for idx, task in enumerate(tasks, start=1):
        message = task.get("message", "")
        module = (task.get("module") or "general").strip().lower()
        context = task.get("context") or {}
        print(f"[batch] [{idx}/{len(tasks)}] module={module} message_len={len(message)}", flush=True)
        t0 = time.perf_counter()
        try:
            raw = await entry.submit(
                {"message": message, "module": module, "context": context},
                user_id=user_id,
                scope_user_id=user_id,
                active_scope_id=user_id,
                owner_user_id=user_id,
            )
            packaged = ResultReturnLayer.package(raw, entry_kind="batch")
            elapsed = int((time.perf_counter() - t0) * 1000)
            print(f"[batch] [{idx}/{len(tasks)}] done in {elapsed}ms, reply_len={len(packaged.get('reply',''))}", flush=True)
            results.append({
                "index": idx,
                "status": "ok",
                "module": packaged.get("module", module),
                "reply": packaged.get("reply", ""),
                "suggestions": packaged.get("suggestions") or [],
                "trace_id": packaged.get("trace_id") or "",
                "elapsed_ms": elapsed,
            })
        except Exception as exc:  # noqa: BLE001
            elapsed = int((time.perf_counter() - t0) * 1000)
            print(f"[batch] [{idx}/{len(tasks)}] failed: {exc}", file=sys.stderr, flush=True)
            results.append({
                "index": idx,
                "status": "error",
                "module": module,
                "error": str(exc),
                "elapsed_ms": elapsed,
            })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(prog="medag-batch", description="MedAg 批量任务执行器")
    parser.add_argument("tasks", help="任务 JSON 文件路径")
    parser.add_argument("--output", default=None, help="结果输出 JSON 文件路径（默认不写文件，仅打印汇总）")
    parser.add_argument("--token", default=None, help="登录令牌（也可通过 MEDAG_TOKEN 环境变量提供）")
    args = parser.parse_args()

    token = args.token or os.environ.get("MEDAG_TOKEN")
    user_id = _resolve_user_id(token)

    try:
        tasks = _load_tasks(args.tasks)
    except Exception as exc:  # noqa: BLE001
        print(f"[batch] 加载任务文件失败: {exc}", file=sys.stderr)
        return 2

    if not tasks:
        print("[batch] 任务列表为空")
        return 0

    print(f"[batch] 共 {len(tasks)} 条任务，开始执行...", flush=True)
    started = time.perf_counter()
    try:
        results = asyncio.run(_run_batch(tasks, user_id))
    except KeyboardInterrupt:
        print("\n[batch] 已中断", file=sys.stderr)
        return 130

    total = int((time.perf_counter() - started) * 1000)
    ok = sum(1 for r in results if r.get("status") == "ok")
    failed = len(results) - ok
    print(f"[batch] 完成: 成功 {ok}/{len(results)}，失败 {failed}，总耗时 {total}ms", flush=True)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                json.dump({"total": len(results), "ok": ok, "failed": failed,
                           "elapsed_ms": total, "results": results}, f,
                          ensure_ascii=False, indent=2)
            print(f"[batch] 结果已写入 {args.output}")
        except Exception as exc:  # noqa: BLE001
            print(f"[batch] 写入结果文件失败: {exc}", file=sys.stderr)
            return 1

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
