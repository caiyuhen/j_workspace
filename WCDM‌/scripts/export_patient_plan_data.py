"""
单患者全量数据导出：输出与全库快照（export_full_snapshot.py）完全同构的 JSON。

结构标准化说明：
- 本脚本不再自建平铺结构，而是复用全库快照的同一套构建函数 build_patient_snapshot，
  再按 OOH 患者号裁剪为单患者，确保两份文件的层级结构、节点顺序、字段命名 100% 一致。
- 顶层结构与全库快照相同：export_meta / shared / patients[]，
  其中 patients 仅含目标患者一名，其下完整嵌套健康管理计划、计划修订、管理任务及全部关联子表。
- 三类核心实体的「内容、状态、版本」三要素口径与全库快照一致；
  Task 无独立版本列，补 plan_version（取自所属 health_plan.version）与 version_source。

用法（项目根目录、conda 环境）：
  python scripts/export_patient_plan_data.py                      # 默认导出患者 80005483
  python scripts/export_patient_plan_data.py --ooh-id 80005483    # 指定 OOH 患者业务号
  python scripts/export_patient_plan_data.py --out 自定义路径.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from typing import Any

# 以脚本路径运行时把项目根目录、脚本目录加入 sys.path，确保能导入 app 包与同目录模块
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_SCRIPT_DIR))
sys.path.insert(0, _SCRIPT_DIR)

from app.db.connection import SessionLocal

# 复用全库快照的构建与序列化逻辑，保证两份文件同源同构
from export_full_snapshot import _default, build_patient_snapshot

DEFAULT_OOH_ID = 80005483
DEFAULT_OUT = "data/export/patient_{ooh_id}_plan_export.json"


def export(ooh_id: int, out_path: str) -> dict[str, Any]:
    db = SessionLocal()
    try:
        # 与全库快照完全同构，仅 patients 收窄为目标患者
        payload = build_patient_snapshot(db, ooh_id)
    finally:
        db.close()

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=_default)
    return payload["export_meta"]["counts"]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="导出单患者全量数据（与全库快照同构）为 JSON"
    )
    parser.add_argument("--ooh-id", type=int, default=DEFAULT_OOH_ID, help="OOH 患者业务号")
    parser.add_argument("--out", type=str, default=None, help="输出 JSON 路径")
    args = parser.parse_args()

    out_path = args.out or DEFAULT_OUT.format(ooh_id=args.ooh_id)
    counts = export(args.ooh_id, out_path)
    print(f"已导出患者 {args.ooh_id} → {out_path}")
    print(
        f"计划 {counts['health_plan']} 条 / 修订 {counts['plan_revision']} 条 / "
        f"任务 {counts['task']} 条；共 {sum(counts.values())} 行（含 shared 主数据）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
