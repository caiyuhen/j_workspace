"""
一次性清理：把已落库的相同/相似任务（含跨天重复）按全计划聚类合并。

用法（在项目根目录、conda 环境下执行）：
  python scripts/consolidate_tasks.py             # dry-run，仅打印合并计划
  python scripts/consolidate_tasks.py --apply     # 真正落库
  python scripts/consolidate_tasks.py --plan-id 3 # 只处理指定 plan
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from app.db.connection import SessionLocal
from app.db.models import HealthPlan, Task
from app.services import task_service


def _group_preview(db, plan_id):
    rows = (
        db.query(Task)
        .filter(Task.plan_id == plan_id, Task.status != "SKIPPED")
        .order_by(Task.id.asc())
        .all()
    )
    clusters = []
    for row in rows:
        cand = task_service._row_to_cand(row)
        cluster = task_service._find_cluster(clusters, cand)
        if cluster is None:
            cluster = task_service._new_cluster(cand)
            clusters.append(cluster)
        else:
            task_service._merge_into_cluster(cluster, cand)
        cluster["existing"].append(row)
    return rows, clusters


def main() -> int:
    parser = argparse.ArgumentParser(description="合并相同/相似的每日任务")
    parser.add_argument("--apply", action="store_true", help="真正写库；默认只 dry-run")
    parser.add_argument("--plan-id", type=int, default=None, help="仅处理指定 plan_id")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        plan_ids = [r[0] for r in db.query(HealthPlan.id).all()]
        if args.plan_id is not None:
            plan_ids = [pid for pid in plan_ids if pid == args.plan_id]

        total_before = total_after = 0
        for pid in plan_ids:
            rows, clusters = _group_preview(db, pid)
            total_before += len(rows)
            total_after += len(clusters)
            print(f"\n===== plan_id={pid}：{len(rows)} 条 -> {len(clusters)} 条 =====")
            for ci, cluster in enumerate(clusters, 1):
                period = task_service._dates_to_period(cluster["due_dates"])
                print(f"  [聚类 {ci}] 《{cluster['title']}》 类目={cluster['category']} 周期={period}")
                for row in cluster["existing"]:
                    print(f"      - id={row.id} period={row.period_key} status={row.status}")

        print(f"\n合计：{total_before} 条 -> {total_after} 条，减少 {total_before - total_after} 条")
        if not args.apply:
            print("dry-run 完成，未写库；确认无误后追加 --apply 执行。")
            return 0

        result = task_service.consolidate_existing_tasks(db, plan_id=args.plan_id)
        print("已写库：", result)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
