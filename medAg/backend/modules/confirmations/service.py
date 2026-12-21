"""统一确认事项服务：事项聚合、决策落库、下一步建议规则映射。

职责边界
--------
- **事项来源**：结构化确认块（``source=structured``，模型按提示词约定输出的
  ``medag-confirm`` 块，解析后落 ``task.meta["confirm_items_structured"]``）、
  节点预置（``source=node``，取自 ``task.meta["confirm_items"]``，即「请确认事项」），
  以及交付物正文解析（``source=deliverable``，仅在无结构化块时作为回退）。
- **决策落库**：只持久化用户选择，事项正文每次实时解析，天然跟随交付物更新。
- **下一步建议**：纯规则映射（不调用大模型），保证确定性与可测试性。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from backend.database.models import TaskConfirmation, TaskItem

from .parser import _make_title, content_hash, parse_confirmations

# 允许的决策取值（pending 表示未决，不接受提交）
DECISIONS = ("agree", "reject", "supplement", "pending")
SUBMITTABLE = ("agree", "reject", "supplement")

_DECISION_LABEL = {
    "agree": "同意",
    "reject": "拒绝",
    "supplement": "补充说明",
    "pending": "未确认",
}


class ConfirmationError(Exception):
    """业务校验失败。status 供接口层映射为 HTTP 状态码。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


class ConfirmationService:
    # ------------------------------------------------------------
    # 事项聚合
    # ------------------------------------------------------------
    def _deliverable_text(self, task: TaskItem) -> tuple[str, Optional[str]]:
        """读取节点交付物正文；返回 (正文, 文件名)。读不到时正文为空串。"""
        meta = task.meta or {}
        path = meta.get("deliverable_path") or meta.get("deliverable_file")
        if not path:
            return "", None
        fp = Path(str(path))
        if not fp.is_file():
            return "", fp.name
        try:
            return fp.read_text(encoding="utf-8", errors="ignore"), fp.name
        except OSError:
            return "", fp.name

    def _node_items(self, task: TaskItem) -> List[Dict]:
        """节点预置的「请确认事项」（task.meta.confirm_items）。"""
        raw = (task.meta or {}).get("confirm_items") or []
        items: List[Dict] = []
        for i, entry in enumerate(raw, start=1):
            if isinstance(entry, str):
                title, detail, risk = None, entry, None
            elif isinstance(entry, dict):
                title = entry.get("title")
                detail = entry.get("detail") or entry.get("text") or title or ""
                risk = entry.get("risk")
            else:
                continue
            if not (detail or "").strip():
                continue
            items.append(
                {
                    "seq": i,
                    "category": "请确认事项",
                    "source": "node",
                    "title": title or None,
                    "detail": detail.strip(),
                    "risk": risk if risk in ("high", "medium", "low") else "medium",
                }
            )
        return items

    def _structured_items(self, task: TaskItem) -> List[Dict]:
        """模型输出的「待确认事项」（task.meta.confirm_items_structured）。

        条目由模型按 medag-confirm 结构化块给出，执行节点时已由
        ``_normalize_confirm_items`` 归一（title / detail / risk）。"""
        raw = (task.meta or {}).get("confirm_items_structured") or []
        items: List[Dict] = []
        for i, entry in enumerate(raw, start=1):
            if isinstance(entry, str):
                title, detail, risk = None, entry, None
            elif isinstance(entry, dict):
                title = entry.get("title")
                detail = entry.get("detail") or entry.get("text") or title or ""
                risk = entry.get("risk")
            else:
                continue
            if not (detail or "").strip():
                continue
            items.append(
                {
                    "seq": i,
                    "category": "待确认事项",
                    "source": "structured",
                    "title": title or None,
                    "detail": detail.strip(),
                    "risk": risk if risk in ("high", "medium", "low") else "medium",
                }
            )
        return items

    def _parsed_items(self, task: TaskItem) -> tuple[List[Dict], Optional[str]]:
        """合并三类来源，并为每条生成 item_key 与标题。

        ``source=structured``（模型输出的 ``medag-confirm`` 块）与 ``source=node``
        （节点预置）直接可用；仅当**没有**结构化块时才回退解析交付物正文的文本
        小节——避免模型同时输出块与文字小节时同一事项被计两次。

        序号分两轮处理：``item_key`` 先用「来源内序号」拼装，保证标识不因合并
        顺序变化而漂移（否则历史决策会集体失效）；随后把 ``seq`` 统一改写为
        合并后的展示序号，避免多来源各自从 1 起、同屏出现重复编号。
        """
        text, fname = self._deliverable_text(task)
        structured = self._structured_items(task)
        items = self._node_items(task) + structured
        if not structured:
            items += parse_confirmations(text, source="deliverable")

        for it in items:
            ch = it.get("content_hash") or content_hash(it["detail"])
            it["content_hash"] = ch
            it["item_key"] = f"{it['source']}-{it['seq']}-{ch[:10]}"
            if not it.get("title"):
                it["title"] = _make_title(it["detail"])
        for display_seq, it in enumerate(items, start=1):
            it["seq"] = display_seq
        return items, fname

    def _rows_by_key(self, db: Session, task_id: int) -> Dict[str, TaskConfirmation]:
        rows = (
            db.query(TaskConfirmation)
            .filter(TaskConfirmation.task_id == task_id)
            .all()
        )
        return {r.item_key: r for r in rows}

    def list_items(self, db: Session, task: TaskItem) -> Dict:
        """聚合事项 + 既有决策，返回弹窗所需的完整状态。"""
        items, fname = self._parsed_items(task)
        rows = self._rows_by_key(db, task.id)

        payload_items: List[Dict] = []
        for it in items:
            row = rows.get(it["item_key"])
            payload_items.append(
                {
                    **it,
                    "decision": row.decision if row else "pending",
                    "note": (row.note if row else "") or "",
                    "decided_at": row.decided_at.isoformat() if row and row.decided_at else None,
                }
            )

        # 旧决策失效统计：存在落库行、但当前解析结果已不含该 item_key
        current_keys = {it["item_key"] for it in items}
        stale = sum(1 for k in rows if k not in current_keys)

        payload = {
            "task_id": task.id,
            "flow_id": task.flow_id,
            "deliverable": {"name": fname, "available": bool(fname)},
            "items": payload_items,
            "stale_decisions": stale,
            "progress": self._progress(payload_items),
        }
        payload["submitted"] = payload["progress"]["total"] > 0 and payload["progress"]["pending"] == 0
        payload["next_steps"] = (
            self.build_next_steps(db, task, payload["items"]) if payload["submitted"] else []
        )
        if not payload_items:
            payload["message"] = (
                "该节点暂无可确认事项（模型未输出结构化确认块，交付物中也无可解析的"
                "「待确认事项」小节，且未预置「请确认事项」）。"
            )
        return payload

    @staticmethod
    def _progress(items: Sequence[Dict]) -> Dict:
        counts = {"agree": 0, "reject": 0, "supplement": 0, "pending": 0}
        for it in items:
            d = it.get("decision") or "pending"
            if d not in counts:
                d = "pending"
            counts[d] += 1
        total = len(items)
        return {
            "total": total,
            "decided": total - counts["pending"],
            "pending": counts["pending"],
            **counts,
        }

    # ------------------------------------------------------------
    # 提交决策
    # ------------------------------------------------------------
    def submit(self, db: Session, task: TaskItem, decisions: Sequence[Dict],
               user_id: Optional[int]) -> Dict:
        """校验并落库决策，返回含下一步建议的结果。"""
        items, _ = self._parsed_items(task)
        if not items:
            raise ConfirmationError("该节点暂无可确认事项，无法提交", 400)

        by_key = {it["item_key"]: it for it in items}

        # 入参校验（边界处的强校验，避免前端绕过门控）
        incoming: Dict[str, Dict] = {}
        for d in decisions or []:
            key = (d or {}).get("item_key")
            if not key or key not in by_key:
                raise ConfirmationError(
                    "提交内容与当前交付物不一致（可能交付物已被重新生成），请重新打开确认弹窗",
                    409,
                )
            decision = (d.get("decision") or "").strip()
            if decision not in SUBMITTABLE:
                raise ConfirmationError(f"非法选择：{decision or '空'}", 400)
            note = (d.get("note") or "").strip()
            if decision == "supplement" and not note:
                raise ConfirmationError(
                    f"「{by_key[key]['title']}」选择了补充说明，请填写补充内容", 400
                )
            incoming[key] = {"decision": decision, "note": note}

        # 必须一次性覆盖全部事项（含此前已决策的）
        rows = self._rows_by_key(db, task.id)
        missing = [
            it["title"]
            for it in items
            if it["item_key"] not in incoming and (rows.get(it["item_key"]) is None)
        ]
        if missing:
            raise ConfirmationError(
                "尚有未确认事项：" + "、".join(missing[:5]) + ("…" if len(missing) > 5 else ""),
                400,
            )

        batch_id = uuid.uuid4().hex[:16]
        now = datetime.utcnow()
        for key, val in incoming.items():
            row = rows.get(key)
            if row is None:
                row = TaskConfirmation(
                    task_id=task.id,
                    flow_id=task.flow_id,
                    user_id=user_id,
                    source=by_key[key]["source"],
                    item_key=key,
                    content_hash=by_key[key]["content_hash"],
                    title=by_key[key]["title"],
                    detail=by_key[key]["detail"],
                    risk=by_key[key]["risk"],
                )
                db.add(row)
            row.decision = val["decision"]
            row.note = val["note"]
            row.user_id = user_id if user_id is not None else row.user_id
            row.batch_id = batch_id
            row.decided_at = now
        db.commit()

        result = self.list_items(db, task)
        result["batch_id"] = batch_id
        return result

    # ------------------------------------------------------------
    # 下一步建议（纯规则映射）
    # ------------------------------------------------------------
    def _downstream_titles(self, db: Session, task: TaskItem) -> List[str]:
        """查找依赖本节点的下游节点标题（用于生成推进提示）。"""
        if not task.flow_id:
            return []
        siblings = (
            db.query(TaskItem).filter(TaskItem.flow_id == task.flow_id).all()
        )
        titles = []
        for s in siblings:
            deps = s.depends_on or []
            if task.id in deps:
                titles.append(s.title)
        return titles

    def build_next_steps(self, db: Session, task: TaskItem, items: Sequence[Dict]) -> List[Dict]:
        """按决策结果映射下一步操作建议（确定性规则，不调用大模型）。"""
        rejects = [it for it in items if it.get("decision") == "reject"]
        supplements = [it for it in items if it.get("decision") == "supplement"]
        agrees = [it for it in items if it.get("decision") == "agree"]
        steps: List[Dict] = []

        if rejects:
            steps.append(
                {
                    "code": "revise_rejected",
                    "level": "high",
                    "title": f"存在 {len(rejects)} 项被拒绝事项，需修订后重新确认",
                    "description": "被拒绝事项：" + "、".join(
                        it.get("title") or "" for it in rejects[:3]
                    ) + ("…" if len(rejects) > 3 else "")
                    + "。请修订对应内容并重新生成本节点交付物，随后回到确认弹窗复核。",
                    "action": {
                        "type": "regenerate_deliverable",
                        "label": "重新生成本节点交付物",
                        "task_id": task.id,
                    },
                    "blocking": True,
                }
            )

        if supplements:
            steps.append(
                {
                    "code": "apply_supplements",
                    "level": "medium",
                    "title": f"已记录 {len(supplements)} 条补充说明",
                    "description": "补充说明将并入本节点上下文；建议带补充信息重新执行本节点，使结果反映最新输入。",
                    "action": {
                        "type": "rerun_node_with_context",
                        "label": "带补充说明重新执行本节点",
                        "task_id": task.id,
                    },
                    "blocking": False,
                }
            )

        if not rejects:
            downs = self._downstream_titles(db, task)
            if downs:
                desc = "可继续推进后续节点：" + "、".join(downs[:3]) + ("…" if len(downs) > 3 else "")
            else:
                desc = "本节点为末节点或无下游依赖，可结束本任务流或按需新增节点。"
            steps.append(
                {
                    "code": "proceed_next",
                    "level": "low",
                    "title": "确认通过，可推进后续流程",
                    "description": desc,
                    "action": {
                        "type": "proceed_next",
                        "label": "继续执行后续节点",
                        "task_id": task.id,
                    },
                    "blocking": False,
                }
            )

        if rejects and not supplements and agrees:
            steps.append(
                {
                    "code": "partial_agree",
                    "level": "medium",
                    "title": f"已同意 {len(agrees)} 项，将按原方案保留",
                    "description": "被拒绝事项需处理完毕后，再一并重新确认。",
                    "action": {"type": "none", "label": "无需操作", "task_id": task.id},
                    "blocking": False,
                }
            )
        return steps


_service: Optional[ConfirmationService] = None


def get_confirmation_service() -> ConfirmationService:
    global _service
    if _service is None:
        _service = ConfirmationService()
    return _service
