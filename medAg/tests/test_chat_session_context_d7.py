"""
会话上下文优先于默认项目（chat-routing-report D7，P1）回归测试。

背景
----
实机缺陷：账号的「活跃项目」此前被无条件注入为「强制约束」，导致在明确声明
「适应症是银屑病」的会话里，多处回答仍以「本项目（NSCLC）」为参数来源，样本量
重算标题甚至直接写「NSCLC 项目样本量重算」——即把「用户默认项目」当成了
「当前对话上下文」。

修复约束
--------
1. 会话内一旦显式声明研究要素（适应症/疾病），即优先于账号默认项目；
2. 会话声明与默认项目冲突时，默认项目降级为「背景参考」；
3. 回答引用项目参数时应能区分来源（会话声明 vs 账号默认项目）。
"""

from __future__ import annotations

import sys

sys.path.insert(0, "/home/user/medAg")

from backend.core.agents.research_agent import ResearchAgent


# ==== 1. 会话研究要素抽取（纯函数） ==================================

class TestExtractSessionIndication:

    def test_explicit_indication_phrase(self):
        assert ResearchAgent._extract_session_indication(
            "我这个对话要做的适应症是银屑病，生物制剂 III 期试验。"
        ) == "银屑病"

    def test_indication_with_colon(self):
        assert ResearchAgent._extract_session_indication("适应症：银屑病") == "银屑病"
        assert ResearchAgent._extract_session_indication("疾病为湿疹") == "湿疹"

    def test_no_declaration_returns_empty(self):
        assert ResearchAgent._extract_session_indication("帮我生成一份研究方案") == ""

    def test_first_declaration_wins_across_history(self):
        # 历史中先声明的适应症优先
        assert ResearchAgent._extract_session_indication(
            "研究方案怎么写", "适应症是银屑病", "适应症是湿疹"
        ) == "银屑病"


# ==== 2. 会话声明块内容 ==============================================

class TestSessionContextBlock:

    def test_block_states_source_and_precedence(self):
        block = ResearchAgent()._session_context_block("银屑病")
        assert "本会话已声明的研究要素" in block
        assert "银屑病" in block
        # 必须写明来源，供回答区分「会话声明」与「账号默认项目」
        assert "来源" in block and "本会话用户输入" in block
        assert "优先于账号默认项目" in block

    def test_empty_indication_returns_empty_block(self):
        assert ResearchAgent()._session_context_block("") == ""


# ==== 3. 冲突判定：默认项目降级为背景参考 ===========================

class _FakeProjectService:
    def __init__(self, project):
        self._project = project

    def get_active_project_id(self, user_id=None):
        return 1

    def get_project(self, db, pid, user_id=None):
        return self._project


class _FakeDB:
    def close(self):
        pass


def _patch_project(monkeypatch, project):
    import backend.modules.project_management.service as pjs
    import backend.database.connection as dbc

    monkeypatch.setattr(pjs, "get_project_service", lambda: _FakeProjectService(project))
    monkeypatch.setattr(dbc, "SessionLocal", lambda: _FakeDB())


class TestProjectContextConflict:

    _NSCLC = {"name": "NSCLC", "description": "", "specialty": "内科", "status": "draft"}

    def test_conflict_demotes_project_to_background(self, monkeypatch):
        _patch_project(monkeypatch, self._NSCLC)
        agent = ResearchAgent()
        ctx = agent._build_project_context("银屑病")
        # 会话声明块在最前，且默认项目被降级
        assert "本会话已声明的研究要素" in ctx
        assert "背景参考" in ctx
        assert "当前科研项目上下文（强制约束）" not in ctx
        # 冲突时明确要求以会话声明为准、不得用默认项目命名交付物
        assert "以本会话声明为准" in ctx

    def test_no_conflict_keeps_mandatory_project(self, monkeypatch):
        _patch_project(monkeypatch, self._NSCLC)
        agent = ResearchAgent()
        # 未声明适应症 -> 保持原「强制约束」口径
        ctx = agent._build_project_context("")
        assert "当前科研项目上下文（强制约束）" in ctx
        assert "背景参考" not in ctx

    def test_matching_indication_is_not_conflict(self, monkeypatch):
        _patch_project(
            monkeypatch,
            {"name": "银屑病生物制剂研究", "description": "", "specialty": "皮肤科"},
        )
        agent = ResearchAgent()
        ctx = agent._build_project_context("银屑病")
        # 会话声明与项目一致 -> 不降级
        assert "当前科研项目上下文（强制约束）" in ctx
        assert "背景参考" not in ctx
