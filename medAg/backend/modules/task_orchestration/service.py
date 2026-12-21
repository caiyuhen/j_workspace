"""聊天内容任务编排服务

职责
----
1. **任务流 CRUD**：由聊天内容提取结果创建任务流，并支持后续编辑。
2. **节点编排**：任务节点的新增 / 调整 / 删除 / 排序 / **依赖配置**。
3. **依赖计算**：环检测、拓扑排序、就绪态判定（纯函数，便于单测）。
4. **来源回溯**：按任务节点回溯其原始聊天上下文。
5. **节点执行**：任务关联了现有生成模块时，调用 HookLoopEngine 实际生成，
   并把结果写回节点 meta。

与既有「项目自动完成」的关系
----------------------------
ProjectAutoComplete 是**项目级固定阶段流水线**（顺序写死在 DELIVERABLE_STAGES）；
本服务是**聊天内容驱动、用户可编辑的任意 DAG 任务流**，两者共用底层
HookLoopEngine 生成能力，互不改写：任务流节点通过 module 字段复用同一批
模块处理器，从而既能手动编排，又能真正执行。
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from backend.database.models import (
    Conversation,
    ConversationMessage,
    TaskFlow,
    TaskItem,
)

logger = logging.getLogger(__name__)

# ---- 枚举值 ----
FLOW_STATUSES = ("draft", "active", "completed", "archived")
TASK_STATUSES = ("pending", "ready", "running", "done", "failed", "blocked")
PRIORITIES = ("high", "medium", "low")

# 节点执行超时（秒）：按模块体量区分，与 auto_complete 保持同一口径，
# 避免长文档模块用短超时被必然判失败。
_TASK_TIMEOUT_DEFAULT = 120
_TASK_TIMEOUT_MEDIUM = 300
_TASK_TIMEOUT_LONG = 900
_MEDIUM_MODULES = {"literature_search"}
_LONG_MODULES = {
    "protocol_generation", "sap_generation", "csr_generation",
    "proposal_writing", "data_plan", "data_suitability",
}


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _parse_dt(value: Any) -> Optional[datetime]:
    """把前端传入的时间（ISO 字符串或 datetime）解析为 datetime。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00").replace("+00:00", ""))
    except (ValueError, TypeError):
        return None


class TaskOrchestrationError(Exception):
    """编排业务错误（依赖成环、节点不存在等），由端点层转为 400。"""


# ============================================================
# 依赖计算（纯函数：入参为 [{id, depends_on, status}]，出参为不可变结果）
# ============================================================
def build_graph(tasks: Sequence[Dict[str, Any]]) -> Dict[int, List[int]]:
    """构建邻接表：{任务 id: 其依赖的任务 id 列表}（仅保留同流内合法 id）。"""
    ids = {int(t["id"]) for t in tasks if t.get("id") is not None}
    graph: Dict[int, List[int]] = {}
    for t in tasks:
        if t.get("id") is None:
            continue
        tid = int(t["id"])
        deps = [int(d) for d in (t.get("depends_on") or []) if int(d) in ids and int(d) != tid]
        graph[tid] = sorted(set(deps))
    return graph


def find_cycles(graph: Dict[int, List[int]]) -> List[int]:
    """返回构成环的任务 id 列表（无环返回空列表）。

    用 Kahn 拓扑消解：无法被消解的节点必在环上或环的下游。
    """
    indeg = {n: 0 for n in graph}
    for n, deps in graph.items():
        for _ in deps:
            indeg[n] += 1
    # 反向边：依赖 → 依赖者
    reverse: Dict[int, List[int]] = {n: [] for n in graph}
    for n, deps in graph.items():
        for d in deps:
            reverse[d].append(n)

    queue = [n for n, d in indeg.items() if d == 0]
    resolved = 0
    while queue:
        n = queue.pop()
        resolved += 1
        for m in reverse.get(n, []):
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    if resolved == len(graph):
        return []
    return sorted(n for n, d in indeg.items() if d > 0)


def topological_order(tasks: Sequence[Dict[str, Any]]) -> List[int]:
    """拓扑排序，返回任务 id 的执行顺序；存在环时抛 TaskOrchestrationError。"""
    graph = build_graph(tasks)
    if not graph:
        return []
    cycles = find_cycles(graph)
    if cycles:
        raise TaskOrchestrationError(f"任务依赖存在环路，涉及节点: {cycles}")
    indeg = {n: len(deps) for n, deps in graph.items()}
    reverse: Dict[int, List[int]] = {n: [] for n in graph}
    for n, deps in graph.items():
        for d in deps:
            reverse[d].append(n)
    order_meta = {int(t["id"]): int(t.get("order_index") or 0) for t in tasks if t.get("id") is not None}
    # 同为就绪时按 order_index 稳定排序，保证结果可预期
    ready = sorted([n for n, d in indeg.items() if d == 0], key=lambda x: (order_meta.get(x, 0), x))
    out: List[int] = []
    while ready:
        n = ready.pop(0)
        out.append(n)
        for m in sorted(reverse.get(n, []), key=lambda x: (order_meta.get(x, 0), x)):
            indeg[m] -= 1
            if indeg[m] == 0:
                ready.append(m)
        ready.sort(key=lambda x: (order_meta.get(x, 0), x))
    return out


def unmet_dependencies(task: Dict[str, Any], tasks: Sequence[Dict[str, Any]]) -> List[int]:
    """返回该任务尚未完成（status != done）的前置任务 id 列表。"""
    by_id = {int(t["id"]): t for t in tasks if t.get("id") is not None}
    out: List[int] = []
    for d in (task.get("depends_on") or []):
        try:
            did = int(d)
        except (TypeError, ValueError):
            continue
        dep = by_id.get(did)
        if dep is None:
            continue
        if str(dep.get("status")) != "done":
            out.append(did)
    return out


def compute_ready_status(tasks: List[Dict[str, Any]]) -> None:
    """就地刷新 pending ↔ ready：无未完成前置的 pending 节点变为 ready。

    只动 pending / ready 两种状态，不覆盖 running / done / failed / blocked，
    避免把正在跑或已结束的节点打回。
    """
    for t in tasks:
        status = str(t.get("status") or "pending")
        if status not in ("pending", "ready"):
            continue
        t["status"] = "ready" if not unmet_dependencies(t, tasks) else "pending"


def _normalize_confirm_items(raw: Any) -> List[Any]:
    """规范化节点预置确认事项（「请确认事项」），写入 ``task.meta["confirm_items"]``。

    接受字符串列表（每项一条）、字典列表（可带 title / detail / risk），或单个
    多行字符串（按行切分）。空项被丢弃；字典项 risk 非法时归一为 medium；上限
    50 条以免节点元数据失控。产物由确认事项服务以 ``source=node`` 聚合展示。
    """
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[Any] = []
    for entry in raw:
        if isinstance(entry, str):
            text = entry.strip()
            if text:
                out.append(text)
        elif isinstance(entry, dict):
            title = str(entry.get("title") or "").strip()
            detail = str(entry.get("detail") or entry.get("text") or title or "").strip()
            if not detail:
                continue
            risk = entry.get("risk")
            out.append({
                "title": title,
                "detail": detail,
                "risk": risk if risk in ("high", "medium", "low") else "medium",
            })
    return out[:50]


# ============================================================
# 服务
# ============================================================
class TaskOrchestrationService:
    """聊天内容任务编排服务"""

    # ---------------- 序列化 ----------------
    @staticmethod
    def serialize_task(t: TaskItem) -> Dict[str, Any]:
        data = {
            "id": t.id,
            "flow_id": t.flow_id,
            "title": t.title,
            "description": t.description or "",
            "assignee": t.assignee or "",
            "due_at": _iso(t.due_at),
            "due_text": t.due_text or "",
            "priority": t.priority or "medium",
            "status": t.status or "pending",
            "module": t.module or "",
            "order_index": t.order_index or 0,
            "depends_on": [int(d) for d in (t.depends_on or [])],
            "source_conversation_id": t.source_conversation_id,
            "source_message_id": t.source_message_id,
            "meta": t.meta or {},
            "created_at": _iso(t.created_at),
            "updated_at": _iso(t.updated_at),
        }
        return data

    def serialize_flow(self, flow: TaskFlow, detailed: bool = True) -> Dict[str, Any]:
        data = {
            "id": flow.id,
            "title": flow.title,
            "description": flow.description or "",
            "project_id": flow.project_id,
            "conversation_id": flow.conversation_id,
            "status": flow.status,
            "meta": flow.meta or {},
            "created_at": _iso(flow.created_at),
            "updated_at": _iso(flow.updated_at),
        }
        if detailed:
            tasks = list(flow.tasks or [])
            serialized = [self.serialize_task(t) for t in tasks]
            compute_ready_status(serialized)
            # 回填 blocked_by：每个节点列出尚未完成的前置节点 id，供界面提示
            for item in serialized:
                item["blocked_by"] = unmet_dependencies(item, serialized)
            data["tasks"] = sorted(serialized, key=lambda x: (x["order_index"], x["id"]))
            data["task_count"] = len(serialized)
            data["progress"] = self._progress(serialized)
            try:
                data["execution_order"] = topological_order(serialized)
            except TaskOrchestrationError as exc:
                data["execution_order"] = []
                data["dependency_error"] = str(exc)
        return data

    @staticmethod
    def _progress(tasks: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        total = len(tasks)
        done = sum(1 for t in tasks if str(t.get("status")) == "done")
        return {
            "total": total,
            "done": done,
            "percent": round(done * 100 / total, 1) if total else 0.0,
        }

    # ---------------- 归属过滤 ----------------
    @staticmethod
    def _scope(query, user_id: Optional[int]):
        """user_id 为 None 表示不限制（管理员）；否则只看自己名下。"""
        if user_id is None:
            return query
        return query.filter(TaskFlow.user_id == user_id)

    def _get_flow(self, db: Session, flow_id: int, user_id: Optional[int]) -> Optional[TaskFlow]:
        return self._scope(db.query(TaskFlow).filter(TaskFlow.id == flow_id), user_id).first()

    def _get_task(self, db: Session, task_id: int, user_id: Optional[int]) -> Optional[TaskItem]:
        q = db.query(TaskItem).filter(TaskItem.id == task_id)
        if user_id is not None:
            q = q.filter(TaskItem.user_id == user_id)
        return q.first()

    # ---------------- 任务流 CRUD ----------------
    def list_flows(
        self,
        db: Session,
        user_id: Optional[int] = None,
        project_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        q = self._scope(db.query(TaskFlow), user_id)
        if project_id is not None:
            q = q.filter(TaskFlow.project_id == project_id)
        if conversation_id is not None:
            q = q.filter(TaskFlow.conversation_id == conversation_id)
        if status:
            q = q.filter(TaskFlow.status == status)
        flows = q.order_by(TaskFlow.updated_at.desc()).all()
        return [self.serialize_flow(f, detailed=False) for f in flows]

    def get_flow(self, db: Session, flow_id: int, user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            return None
        return self.serialize_flow(f, detailed=True)

    def create_flow(
        self,
        db: Session,
        *,
        user_id: Optional[int],
        title: str,
        description: str = "",
        project_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        tasks: Optional[Sequence[Dict[str, Any]]] = None,
        meta: Optional[Dict[str, Any]] = None,
        activate: bool = True,
    ) -> Dict[str, Any]:
        """创建任务流。tasks 中的 depends_on_index（1 基）会映射为真实节点 id。"""
        flow = TaskFlow(
            user_id=user_id,
            project_id=project_id,
            conversation_id=conversation_id,
            title=(title or "未命名任务流").strip()[:255],
            description=(description or "").strip() or None,
            status="active" if activate else "draft",
            meta=meta or {},
        )
        db.add(flow)
        db.flush()

        created: List[TaskItem] = []
        for idx, item in enumerate(tasks or []):
            task = self._build_task(flow, user_id, item, order_index=idx,
                                    conversation_id=conversation_id)
            db.add(task)
            created.append(task)
        db.flush()

        # 依赖序号 → 真实 id（必须在全部节点拿到 id 之后再做）
        for idx, item in enumerate(tasks or []):
            deps_idx = item.get("depends_on_index") or []
            dep_ids: List[int] = []
            for di in deps_idx:
                try:
                    di = int(di)
                except (TypeError, ValueError):
                    continue
                if 1 <= di <= len(created) and created[di - 1].id != created[idx].id:
                    dep_ids.append(created[di - 1].id)
            if dep_ids:
                created[idx].depends_on = sorted(set(dep_ids))

        error = self._validate_flow_dependencies(created)
        if error:
            db.rollback()
            raise TaskOrchestrationError(error)

        db.commit()
        db.refresh(flow)
        return self.serialize_flow(flow, detailed=True)

    def update_flow(
        self,
        db: Session,
        flow_id: int,
        updates: Dict[str, Any],
        user_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            return None
        if updates.get("title"):
            f.title = str(updates["title"]).strip()[:255]
        if "description" in updates:
            f.description = (str(updates["description"]).strip() or None)
        if updates.get("status") in FLOW_STATUSES:
            f.status = updates["status"]
        if "meta" in updates and isinstance(updates["meta"], dict):
            f.meta = updates["meta"]
        db.commit()
        db.refresh(f)
        return self.serialize_flow(f, detailed=True)

    def delete_flow(self, db: Session, flow_id: int, user_id: Optional[int] = None) -> bool:
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            return False
        db.delete(f)  # tasks 由 relationship 级联删除
        db.commit()
        return True

    # ---------------- 任务节点 ----------------
    @staticmethod
    def _build_task(
        flow: TaskFlow,
        user_id: Optional[int],
        item: Dict[str, Any],
        order_index: int,
        conversation_id: Optional[int] = None,
    ) -> TaskItem:
        source_msg = item.get("source_message_id")
        try:
            source_msg = int(source_msg) if source_msg not in (None, "") else None
        except (TypeError, ValueError):
            source_msg = None
        due_text = str(item.get("due_text") or "").strip()[:128]
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        if "confirm_items" in item:
            meta = {**meta}
            confirm_items = _normalize_confirm_items(item.get("confirm_items"))
            if confirm_items:
                meta["confirm_items"] = confirm_items
            else:
                meta.pop("confirm_items", None)
        return TaskItem(
            flow_id=flow.id,
            user_id=user_id,
            title=str(item.get("title") or "").strip()[:255] or "未命名任务",
            description=str(item.get("description") or "").strip() or None,
            assignee=(str(item.get("assignee") or "").strip()[:128] or None),
            due_text=due_text or None,
            due_at=_parse_dt(item.get("due_at")),
            priority=item.get("priority") if item.get("priority") in PRIORITIES else "medium",
            status="pending",
            module=(str(item.get("module") or "").strip() or None),
            order_index=order_index,
            depends_on=[],
            source_conversation_id=conversation_id or item.get("source_conversation_id"),
            source_message_id=source_msg,
            meta=meta,
        )

    def add_task(self, db: Session, flow_id: int, data: Dict[str, Any],
                 user_id: Optional[int] = None) -> Dict[str, Any]:
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            raise TaskOrchestrationError("任务流不存在")
        # 新节点排到末尾（除非显式指定 order_index）
        if data.get("order_index") is None:
            max_idx = max([t.order_index or 0 for t in f.tasks] or [-1])
            order_index = max_idx + 1
        else:
            order_index = int(data["order_index"])
        task = self._build_task(f, f.user_id, data, order_index=order_index,
                                conversation_id=f.conversation_id)
        db.add(task)
        db.flush()
        if data.get("depends_on"):
            self._assign_dependencies(db, f, task, data["depends_on"])
        # 依赖变更可能影响其它节点就绪态，仅做校验
        all_tasks = list(f.tasks) + [task]
        error = self._validate_flow_dependencies(all_tasks)
        if error:
            db.rollback()
            raise TaskOrchestrationError(error)
        # meta.auto_created 标记：手动新增与提取新增可区分
        task.meta = {**(task.meta or {}), "origin": (data.get("meta") or {}).get("origin", "manual")}
        db.commit()
        db.refresh(f)
        return self.serialize_flow(f, detailed=True)

    def update_task(self, db: Session, flow_id: int, task_id: int, data: Dict[str, Any],
                    user_id: Optional[int] = None) -> Dict[str, Any]:
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            raise TaskOrchestrationError("任务流不存在")
        task = next((t for t in f.tasks if t.id == task_id), None)
        if task is None:
            raise TaskOrchestrationError("任务节点不存在")
        if data.get("title"):
            task.title = str(data["title"]).strip()[:255]
        for field, limit in (("description", None), ("assignee", 128), ("due_text", 128), ("module", 64)):
            if field in data:
                val = "" if data[field] is None else str(data[field]).strip()
                if limit:
                    val = val[:limit]
                setattr(task, field, val or None)
        if "due_at" in data:
            task.due_at = _parse_dt(data.get("due_at"))
        if data.get("priority") in PRIORITIES:
            task.priority = data["priority"]
        if data.get("status") in TASK_STATUSES:
            task.status = data["status"]
        if "order_index" in data and data.get("order_index") is not None:
            task.order_index = int(data["order_index"])
        if isinstance(data.get("meta"), dict):
            task.meta = {**(task.meta or {}), **data["meta"]}
        if "confirm_items" in data:
            merged = {**(task.meta or {})}
            confirm_items = _normalize_confirm_items(data.get("confirm_items"))
            if confirm_items:
                merged["confirm_items"] = confirm_items
            else:
                merged.pop("confirm_items", None)
            task.meta = merged
        if "depends_on" in data:
            self._assign_dependencies(db, f, task, data["depends_on"])
        db.flush()
        error = self._validate_flow_dependencies(list(f.tasks))
        if error:
            db.rollback()
            raise TaskOrchestrationError(error)
        db.commit()
        db.refresh(f)
        return self.serialize_flow(f, detailed=True)

    def delete_task(self, db: Session, flow_id: int, task_id: int,
                    user_id: Optional[int] = None) -> Dict[str, Any]:
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            raise TaskOrchestrationError("任务流不存在")
        task = next((t for t in f.tasks if t.id == task_id), None)
        if task is None:
            raise TaskOrchestrationError("任务节点不存在")
        # 摘除其它节点对它的依赖，避免留下悬空 id
        for other in f.tasks:
            if other.id == task.id:
                continue
            deps = [int(d) for d in (other.depends_on or []) if int(d) != task.id]
            other.depends_on = deps or None
        db.delete(task)
        db.commit()
        db.refresh(f)
        return self.serialize_flow(f, detailed=True)

    def reorder_tasks(self, db: Session, flow_id: int, ordered_ids: Sequence[Any],
                      user_id: Optional[int] = None) -> Dict[str, Any]:
        """按给定顺序重排节点（仅影响展示/并列时的执行次序，不改变依赖语义）。"""
        f = self._get_flow(db, flow_id, user_id)
        if not f:
            raise TaskOrchestrationError("任务流不存在")
        by_id = {t.id: t for t in f.tasks}
        for idx, tid in enumerate(ordered_ids):
            try:
                tid = int(tid)
            except (TypeError, ValueError):
                continue
            if tid in by_id:
                by_id[tid].order_index = idx
        db.commit()
        db.refresh(f)
        return self.serialize_flow(f, detailed=True)

    @staticmethod
    def _assign_dependencies(db: Session, flow: TaskFlow, task: TaskItem, depends_on: Any) -> None:
        """写入依赖：只接受同流内、非自身的节点 id。"""
        flow_ids = {t.id for t in flow.tasks if t.id != task.id}
        deps: List[int] = []
        for d in (depends_on or []):
            try:
                did = int(d)
            except (TypeError, ValueError):
                continue
            if did in flow_ids:
                deps.append(did)
        task.depends_on = sorted(set(deps)) or None

    def _validate_flow_dependencies(self, tasks: Sequence[TaskItem]) -> Optional[str]:
        """校验整条流依赖合法（无环）；返回错误信息或 None。"""
        plain = [
            {"id": t.id, "depends_on": list(t.depends_on or []), "status": t.status}
            for t in tasks if t.id is not None
        ]
        cycles = find_cycles(build_graph(plain))
        if cycles:
            return f"依赖配置存在环路，涉及节点: {cycles}"
        return None

    # ---------------- 来源回溯 ----------------
    def get_task_context(self, db: Session, task_id: int, user_id: Optional[int] = None,
                         window: int = 6) -> Optional[Dict[str, Any]]:
        """返回任务节点对应的原始聊天上下文，供任务管理界面回溯查看。"""
        task = self._get_task(db, task_id, user_id)
        if not task:
            return None
        conv_id = task.source_conversation_id
        data: Dict[str, Any] = {
            "task_id": task.id,
            "flow_id": task.flow_id,
            "title": task.title,
            "source_conversation_id": conv_id,
            "source_message_id": task.source_message_id,
            "conversation_title": "",
            "messages": [],
        }
        if not conv_id:
            data["note"] = "该任务未绑定来源会话（手工创建）"
            return data

        conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
        if not conv:
            data["note"] = "来源会话已被删除"
            return data
        data["conversation_title"] = conv.title

        q = db.query(ConversationMessage).filter(ConversationMessage.conversation_id == conv_id)
        # 以来源消息为中心取前后各 window 条，构成可读的上下文窗口
        if task.source_message_id:
            anchor = task.source_message_id
            q = q.filter(
                ConversationMessage.id >= anchor - window,
                ConversationMessage.id <= anchor + window,
            )
        msgs = q.order_by(ConversationMessage.id.asc()).limit(window * 2 + 1).all()
        data["messages"] = [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "module": m.module,
                "is_source": (m.id == task.source_message_id),
                "created_at": _iso(m.created_at),
            }
            for m in msgs
        ]
        return data

    # ---------------- 节点执行 ----------------
    def _task_timeout(self, module: Optional[str]) -> int:
        if module in _LONG_MODULES:
            return _TASK_TIMEOUT_LONG
        if module in _MEDIUM_MODULES:
            return _TASK_TIMEOUT_MEDIUM
        return _TASK_TIMEOUT_DEFAULT

    def _persist_deliverable(
        self,
        task: TaskItem,
        reply: str,
        engine_data: Optional[Dict[str, Any]],
        project_name: str,
        project_id: Optional[Any],
    ) -> Optional[str]:
        """把节点产出落盘为交付物文件，返回文件绝对路径；非交付物模块或空产出返回 None。

        引擎在「节点标题命中模块的交付物生成 handler」时已在 feedback() 落盘，
        此时直接复用 data["file_path"]；否则（节点标题未命中生成闸门、走通用问答
        回落，_fallback_qa=True 而跳过落盘）在此补写一份，使「自动执行」跑完的
        节点始终有可下载的交付物，而不是只有前端看不到的 meta 摘要。
        """
        if not reply or not reply.strip():
            return None
        existing = engine_data.get("file_path") if isinstance(engine_data, dict) else None
        if existing:
            return existing
        try:
            from backend.core.agents.research_agent import ResearchAgent
            from backend.core.deliverable_storage import MODULE_CN_MAP, save_deliverable
        except Exception:  # noqa: BLE001 - 依赖导入失败不影响节点执行结果
            logger.debug("交付物落盘依赖导入失败，跳过 task_id=%s", task.id)
            return None
        if task.module not in ResearchAgent.DELIVERABLE_MODULES:
            return None
        try:
            return save_deliverable(
                project_name=project_name or "独立对话",
                stage_name=MODULE_CN_MAP.get(task.module, task.module),
                module=task.module,
                content=reply,
                project_id=(str(project_id) if project_id else None),
            )
        except Exception:  # noqa: BLE001 - 落盘失败不影响节点执行结果
            logger.exception("任务节点交付物落盘失败 task_id=%s", task.id)
            return None

    async def execute_task(
        self,
        db: Session,
        task_id: int,
        *,
        user_id: Optional[int] = None,
        project_context: str = "",
        deliverable_project_name: str = "",
        deliverable_project_id: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """执行任务节点：调用 HookLoopEngine 产出内容，并写回节点状态与 meta。

        前置条件：节点已关联 module，且所有前置任务状态为 done。
        """
        import asyncio

        task = self._get_task(db, task_id, user_id)
        if not task:
            return {"success": False, "error": "任务节点不存在"}
        if not task.module:
            return {"success": False, "error": "该任务未关联可执行模块，请先为节点选择模块"}

        flow = db.query(TaskFlow).filter(TaskFlow.id == task.flow_id).first()
        siblings = list(flow.tasks) if flow else [task]
        plain = [
            {"id": t.id, "depends_on": list(t.depends_on or []), "status": t.status}
            for t in siblings if t.id is not None
        ]
        self_plain = next((p for p in plain if p["id"] == task.id), None)
        if self_plain:
            blocked = unmet_dependencies(self_plain, plain)
            if blocked:
                return {
                    "success": False,
                    "error": "存在未完成的前置任务，请先完成依赖节点",
                    "blocked_by": blocked,
                }

        task.status = "running"
        db.commit()

        from backend.core.engine import HookLoopEngine
        from backend.main import ChatRequest

        message = (task.description or task.title or "").strip() or task.title
        engine = HookLoopEngine(user_id=user_id, interactive=True)
        chat_request = ChatRequest(
            message=message,
            module=task.module,
            context={"task_orchestration": True, "task_id": task.id,
                     "project_context": project_context},
        )
        timeout_s = self._task_timeout(task.module)
        started = datetime.utcnow()
        try:
            result = await asyncio.wait_for(engine.process(chat_request), timeout=timeout_s)
            reply = str(result.get("reply") or "")
            # 结构化确认通道：模型按提示词约定在回复末尾输出 medag-confirm 块，
            # 在此解析为一等事项并从正文剥离（避免 JSON 块污染交付物/质检），
            # 落入 meta.confirm_items_structured 供确认服务以 source=structured 聚合。
            # 未输出该块时 items 为空，确认服务自动回退解析正文的文本小节。
            from backend.modules.confirmations.parser import extract_confirm_block

            reply, _structured_raw = extract_confirm_block(reply)
            _structured_confirm = _normalize_confirm_items(_structured_raw)
            # 交付物落盘：命中模块生成器的节点已由引擎落盘，其余在此补写一份，
            # 保证「自动执行」跑完的节点在任务流界面可直接查看/下载产出。
            _deliverable_path = self._persist_deliverable(
                task, reply, result.get("data"),
                deliverable_project_name, deliverable_project_id,
            )
            meta = {**(task.meta or {})}
            meta.update({
                "last_run_at": _iso(started),
                "last_reply_len": len(reply),
                "last_module": task.module,
                "last_summary": (reply[:500] if reply else ""),
                "last_conversation_message_id": (result.get("data") or {}).get("conversation_message_id"),
            })
            if _structured_confirm:
                meta["confirm_items_structured"] = _structured_confirm
            else:
                meta.pop("confirm_items_structured", None)
            if _deliverable_path:
                meta["deliverable_path"] = _deliverable_path
                meta["deliverable_file"] = os.path.basename(_deliverable_path)
            task.meta = meta
            task.status = "done" if reply else "failed"
            db.commit()
            db.refresh(task)
            return {
                "success": bool(reply),
                "task_id": task.id,
                "status": task.status,
                "module": task.module,
                "reply": reply,
                "reply_len": len(reply),
                "deliverable_path": _deliverable_path,
                "duration_ms": int((datetime.utcnow() - started).total_seconds() * 1000),
                "error": None if reply else "引擎未返回内容",
            }
        except asyncio.TimeoutError:
            task.status = "failed"
            task.meta = {**(task.meta or {}), "last_error": f"执行超时（{timeout_s}s）", "last_run_at": _iso(started)}
            db.commit()
            return {"success": False, "task_id": task.id, "status": "failed",
                    "error": f"执行超时（{timeout_s}s）"}
        except Exception as exc:  # noqa: BLE001 - 单节点失败不阻断整条流
            logger.exception("任务节点执行失败 task_id=%s", task_id)
            task.status = "failed"
            task.meta = {**(task.meta or {}), "last_error": f"{type(exc).__name__}: {exc}", "last_run_at": _iso(started)}
            db.commit()
            return {"success": False, "task_id": task.id, "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}"}

    async def auto_execute_flow(
        self,
        db: Session,
        flow_id: int,
        *,
        user_id: Optional[int] = None,
        project_context: str = "",
        deliverable_project_name: str = "",
        deliverable_project_id: Optional[Any] = None,
        max_steps: int = 200,
    ) -> Dict[str, Any]:
        """按依赖顺序自动跑完整条任务流（「自动执行」入口）。

        规则：
        - 只处理「前置全部 done」的节点，因此天然按拓扑顺序推进；
        - 无 module 的节点直接标记 done（无内容产出，仅用于推进流程）；
        - 有 module 的节点调用 execute_task 真实执行；
        - 某节点失败即停止（后续节点依赖不满足），已完成的节点保留；
        - 已 done 的节点跳过，故失败后重跑可续做，不会重复生成。
        """
        flow = self._get_flow(db, flow_id, user_id)
        if not flow:
            return {"success": False, "error": "任务流不存在"}

        executed: List[Dict[str, Any]] = []
        for _ in range(max_steps):
            tasks = sorted(list(flow.tasks or []), key=lambda t: (t.order_index or 0, t.id or 0))
            plain = [
                {"id": t.id, "depends_on": list(t.depends_on or []), "status": t.status}
                for t in tasks if t.id is not None
            ]
            candidate = None
            for t in tasks:
                if str(t.status) == "done":
                    continue
                self_plain = next((p for p in plain if p["id"] == t.id), None)
                if self_plain is None:
                    continue
                if not unmet_dependencies(self_plain, plain):
                    candidate = t
                    break
            if candidate is None:
                # 没有可推进的节点：要么已全部完成，要么剩余节点被失败/阻塞节点卡住
                break

            if not candidate.module:
                candidate.status = "done"
                candidate.meta = {
                    **(candidate.meta or {}),
                    "auto_done": True,
                    "auto_done_at": _iso(datetime.utcnow()),
                }
                db.commit()
                executed.append({
                    "task_id": candidate.id,
                    "title": candidate.title,
                    "action": "mark_done",
                    "success": True,
                })
                continue

            res = await self.execute_task(
                db, candidate.id, user_id=user_id, project_context=project_context,
                deliverable_project_name=deliverable_project_name,
                deliverable_project_id=deliverable_project_id,
            )
            executed.append({
                "task_id": candidate.id,
                "title": candidate.title,
                "action": "execute",
                "module": candidate.module,
                "success": bool(res.get("success")),
                "error": res.get("error"),
                "deliverable_file": os.path.basename(res["deliverable_path"])
                if res.get("deliverable_path") else None,
            })
            if not res.get("success"):
                db.refresh(flow)
                return {
                    "success": False,
                    "error": res.get("error") or "节点执行失败",
                    "failed_task_id": candidate.id,
                    "executed": executed,
                    "flow": self.serialize_flow(flow, detailed=True),
                }

        db.refresh(flow)
        serialized = self.serialize_flow(flow, detailed=True)
        remaining = [t["id"] for t in serialized["tasks"] if t["status"] != "done"]
        # 全部完成则把流状态推进到 completed，避免停在进行中与实际不符
        if not remaining and flow.status != "completed":
            flow.status = "completed"
            db.commit()
            db.refresh(flow)
            serialized = self.serialize_flow(flow, detailed=True)
        return {
            "success": not remaining,
            "executed": executed,
            "remaining": remaining,
            "error": None if not remaining else "仍有节点未完成（依赖未满足或被失败节点阻塞）",
            "flow": serialized,
        }

    # ---------------- 从提取结果创建任务流 ----------------
    def create_flow_from_extraction(
        self,
        db: Session,
        *,
        user_id: Optional[int],
        conversation_id: Optional[int],
        extracted: Sequence[Dict[str, Any]],
        title: str = "",
        description: str = "",
        project_id: Optional[int] = None,
        method: str = "rule",
    ) -> Dict[str, Any]:
        """把聊天解析结果落成任务流（统一入口，供「转为任务」端点调用）。"""
        flow_title = (title or "").strip() or "来自聊天内容的任务流"
        return self.create_flow(
            db,
            user_id=user_id,
            title=flow_title,
            description=description,
            project_id=project_id,
            conversation_id=conversation_id,
            tasks=list(extracted),
            meta={"source": "chat", "extract_method": method,
                  "conversation_id": conversation_id},
        )


# 单例
_service: Optional[TaskOrchestrationService] = None


def get_task_orchestration_service() -> TaskOrchestrationService:
    global _service
    if _service is None:
        _service = TaskOrchestrationService()
    return _service
