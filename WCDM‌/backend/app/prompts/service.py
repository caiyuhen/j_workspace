"""提示词服务：默认库回退 + 版本管理 + 优化增强（元提示生成候选草稿）。"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.models.prompt import PromptTemplate
from app.prompts.defaults import DEFAULT_PROMPTS


class PromptService:
    def __init__(self, db: Session, llm: LlmClient | None = None):
        self.db = db
        self.llm = llm

    # ---------- 查询 ----------
    def get_active(self, scene: str) -> PromptTemplate | None:
        stmt = (
            select(PromptTemplate)
            .where(PromptTemplate.scene == scene, PromptTemplate.is_active.is_(True))
            .order_by(PromptTemplate.version.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def get_content(self, scene: str) -> str:
        """优先返回已激活版本，否则回退默认库。"""
        active = self.get_active(scene)
        if active:
            return active.content
        return DEFAULT_PROMPTS.get(scene, "")

    def render(self, scene: str, variables: dict | None = None) -> str:
        template = self.get_content(scene)
        if not variables:
            return template
        try:
            return template.format(**variables)
        except (KeyError, IndexError, ValueError):
            # 占位符缺失时不抛错，保留原文，避免阻断主流程
            return template

    # ---------- 版本管理 ----------
    def save_version(
        self,
        scene: str,
        content: str,
        name: str | None = None,
        variables: list[str] | None = None,
        status: str = "draft",
        note: str | None = None,
    ) -> PromptTemplate:
        next_version = (
            self.db.execute(
                select(func.coalesce(func.max(PromptTemplate.version), 0)).where(
                    PromptTemplate.scene == scene
                )
            ).scalar_one()
            + 1
        )
        row = PromptTemplate(
            scene=scene,
            name=name or f"{scene}-v{next_version}",
            content=content,
            variables=variables,
            version=next_version,
            is_active=False,
            status=status,
            note=note,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def activate(self, prompt_id: int) -> PromptTemplate:
        row = self.db.get(PromptTemplate, prompt_id)
        if row is None:
            raise ValueError(f"提示词不存在: {prompt_id}")
        # 同场景其它版本取消激活
        for other in self.db.execute(
            select(PromptTemplate).where(PromptTemplate.scene == row.scene)
        ).scalars():
            other.is_active = False
            if other.status == "active":
                other.status = "archived"
        row.is_active = True
        row.status = "active"
        self.db.commit()
        self.db.refresh(row)
        return row

    # ---------- 优化增强 ----------
    def optimize(self, scene: str, feedback: str) -> PromptTemplate:
        """基于反馈用元提示生成改进候选，保存为 draft（需人工确认后 activate）。"""
        current = self.get_content(scene)
        meta_prompt = (
            "你是提示词优化专家。请在保持原有约束与占位符不变的前提下，"
            "根据反馈改进以下提示词，使其更清晰、更可控。只输出改进后的提示词正文。\n\n"
            f"【原提示词】\n{current}\n\n【反馈】\n{feedback}"
        )
        improved = current
        if self.llm is not None:
            result = self.llm.chat(meta_prompt, use_rag=False, retrieval_methods=[])
            # 大模型不可用回退 Mock 时 response 是 prompt 回显，不能存成新版本
            if not (result.get("rag_meta") or {}).get("fallback_reason"):
                improved = (result.get("response") or result.get("reply") or current).strip() or current
        return self.save_version(
            scene, improved, name=f"{scene}-optimized", status="draft", note=f"optimize: {feedback}"
        )
