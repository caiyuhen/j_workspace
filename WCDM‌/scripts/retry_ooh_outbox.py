"""手动重试 OOH outbox 到期事件，只输出聚合计数。

必须显式设置 WCDM_DSN，避免误用默认数据库连接。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Optional

from app.db.connection import SessionLocal
from app.services.ooh_outbox_service import retry_pending_outbox


def _limit(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit 必须是 1..500 的整数") from exc
    if not 1 <= limit <= 500:
        raise argparse.ArgumentTypeError("limit 必须在 1..500 之间")
    return limit


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=_limit, default=50, help="本次最多处理 1..500 条")
    parser.add_argument("--force", action="store_true", help="忽略下次重试时间，立即重试")
    args = parser.parse_args(argv)

    if not os.getenv("WCDM_DSN"):
        print("拒绝运行：必须显式设置 WCDM_DSN 指向目标数据库。", file=sys.stderr)
        return 2

    with SessionLocal() as db:
        summary = retry_pending_outbox(db, limit=args.limit, force=args.force)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
