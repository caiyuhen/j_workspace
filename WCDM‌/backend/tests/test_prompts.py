import pytest

from app.prompts.defaults import DEFAULT_PROMPTS
from app.prompts.service import PromptService


def test_falls_back_to_default_when_no_db_record(db):
    service = PromptService(db)
    assert service.get_content("chat") == DEFAULT_PROMPTS["chat"]


def test_render_substitutes_variables(db):
    service = PromptService(db)
    text = service.render("chat", {"rag_context": "知识片段A"})
    assert "知识片段A" in text


def test_render_keeps_template_on_missing_variable(db):
    service = PromptService(db)
    # 缺失变量时不抛错，返回原文
    text = service.render("chat", {})
    assert "{rag_context}" in text


def test_save_and_activate_version(db):
    service = PromptService(db)
    row = service.save_version("chat", "新的提示词内容", name="chat-v2")
    assert row.version == 1

    activated = service.activate(row.id)
    assert activated.is_active is True
    assert service.get_content("chat") == "新的提示词内容"


def test_activate_archives_previous_active(db):
    service = PromptService(db)
    first = service.save_version("chat", "v1 内容")
    service.activate(first.id)
    second = service.save_version("chat", "v2 内容")
    service.activate(second.id)

    assert service.get_active("chat").id == second.id
    assert db.get(type(first), first.id).is_active is False


class _StubLlm:
    def chat(self, prompt: str, **opts) -> dict:
        return {"response": "优化后的提示词"}


def test_optimize_creates_draft_version(db):
    service = PromptService(db, _StubLlm())
    draft = service.optimize("chat", "希望更简洁")
    assert draft.status == "draft"
    assert draft.version == 1
    assert draft.content == "优化后的提示词"
    assert service.get_active("chat") is None


def test_optimize_without_llm_raises(db):
    """提示词优化必须经大模型出口完成，未注入时直接失败，不以原文兜底。"""
    with pytest.raises(RuntimeError):
        PromptService(db).optimize("chat", "希望更简洁")
