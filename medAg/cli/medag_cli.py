"""
MedAg CLI 入口（本地交互入口）

参考 Hermes Agent Runtime 图1「Hermes 从哪里接收任务」：
CLI 是「本地交互入口」，与 HTTP / WS / Batch 一样只是不同的门；
进门以后走进的是同一个 Agent 核心（HookLoopEngine）。

用法::

    python -m cli.medag_cli chat "帮我检索 NSCLC 最新治疗进展"
    python -m cli.medag_cli chat "计算样本量" --module sample_size
    python -m cli.medag_cli chat "问题" --token <jwt>
    MEDAG_TOKEN=<jwt> python -m cli.medag_cli chat "问题"

设计要点：
- CLI 经 ``CliAdapter`` → ``UnifiedTaskEntry.submit(entry_kind="cli")`` 流入核心，
  不直接调用 HookLoopEngine，保证「表面不同，核心不分叉」。
- token 用于解析 user_id（取该用户的模型配置）；无 token 时回退内置维塔模型。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Optional

# 确保 medAg 仓库根目录在 sys.path 中，使 `from backend...` 可解析
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _resolve_user_id(token: Optional[str]) -> Optional[int]:
    """从 token 解析 user_id；无 token 或解析失败返回 None（回退内置模型）。"""
    if not token:
        return None
    try:
        from backend.modules.auth.security import decode_access_token

        payload = decode_access_token(token)
        if payload and payload.get("sub") is not None:
            return int(payload["sub"])
    except Exception as exc:  # noqa: BLE001 - token 解析失败只降级
        print(f"[cli] token 解析失败，回退内置模型: {exc}", file=sys.stderr)
    return None


async def _run_chat(message: str, module: str, token: Optional[str]) -> int:
    """执行一次 CLI 对话，返回进程退出码。"""
    from backend.core.task_entry import UnifiedTaskEntry, ResultReturnLayer

    user_id = _resolve_user_id(token)
    entry = UnifiedTaskEntry(entry_kind="cli")
    result = await entry.submit(
        {"message": message, "module": module},
        user_id=user_id,
        scope_user_id=user_id,
        active_scope_id=user_id,
        owner_user_id=user_id,
    )
    packaged = ResultReturnLayer.package(result, entry_kind="cli")

    # 终端输出：正文 + 结构化元信息
    reply = packaged.get("reply", "")
    print(reply)
    print()
    print("---")
    print(f"module: {packaged.get('module', 'general')}")
    suggestions = packaged.get("suggestions") or []
    if suggestions:
        print("suggestions:")
        for s in suggestions:
            print(f"  - {s}")
    trace_id = packaged.get("trace_id") or (packaged.get("data") or {}).get("trace_id", "")
    if trace_id:
        print(f"trace_id: {trace_id}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="medag", description="MedAg 临床科研智能助手 - CLI 入口")
    sub = parser.add_subparsers(dest="command", required=True)

    chat_p = sub.add_parser("chat", help="发起一次对话")
    chat_p.add_argument("message", help="用户提问内容")
    chat_p.add_argument("--module", default="general", help="功能模块（默认 general 自动识别）")
    chat_p.add_argument("--token", default=None, help="登录令牌（也可通过 MEDAG_TOKEN 环境变量提供）")

    args = parser.parse_args()

    if args.command == "chat":
        token = args.token or os.environ.get("MEDAG_TOKEN")
        try:
            return asyncio.run(_run_chat(args.message, args.module or "general", token))
        except KeyboardInterrupt:
            print("\n[cli] 已中断", file=sys.stderr)
            return 130
        except Exception as exc:  # noqa: BLE001
            print(f"[cli] 执行失败: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
