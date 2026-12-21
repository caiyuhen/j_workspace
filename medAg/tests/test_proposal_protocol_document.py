"""课题标书「上传研究方案文档」回归测试。

对应用户反馈：标书模块的研究方案此前只能靠粘贴文字，
无法直接上传 word/PDF 方案文件。

修复后与 eCRF/SAP 同口径：``protocol_document``（由
``/api/v1/attachments/upload`` 抽取的正文）中的设计要素会被保守抽取并
补进 ``baseline`` 的空缺项，方案正文也作为「研究方案」章的事实依据。
抽取只补空缺、不覆盖调用方已给的值。

本文件走规则引擎分支（无 LLM），全部为同步断言，不触网。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.modules.proposal_writing.service import ProposalWritingService


def _rule_engine_service() -> ProposalWritingService:
    svc = ProposalWritingService()
    # 强制走降级模板，避免真实 LLM 调用，保证用例可重复
    svc.llm.is_available = lambda: False  # type: ignore[assignment]
    return svc


# 一份带显式标题的研究方案文档正文
_DOC = (
    "## 研究人群\n"
    "既往未接受系统治疗的晚期非小细胞肺癌患者。\n\n"
    "## 入选标准\n"
    "1. 年龄 18-75 岁\n"
    "2. 病理确诊为非小细胞肺癌\n\n"
    "## 排除标准\n"
    "1. 合并活动性感染\n\n"
    "## 主要终点\n"
    "无进展生存期（PFS）\n\n"
    "## 随机分组\n"
    "试验组与对照组按 1:1 随机分组\n"
)


def test_uploaded_protocol_document_feeds_baseline():
    """上传方案中的人排标准/人群/终点/分组应进入标书正文。"""
    svc = _rule_engine_service()
    result = asyncio.run(svc.generate({
        "protocol": {},
        "template": "national_fund",
        "protocol_document": {"content": _DOC, "file_name": "研究方案.docx"},
    }))

    content = result["content"]
    assert "非小细胞肺癌" in content, "上传方案中的研究人群未进入标书"
    assert "18-75" in content or "18 - 75" in content, "入选标准未进入标书"
    assert "活动性感染" in content, "排除标准未进入标书"
    assert "PFS" in content or "无进展生存期" in content, "主要终点未进入标书"


def test_explicit_baseline_not_overwritten_by_document():
    """显式传入的 baseline 优先，上传文档只补空缺、不覆盖。"""
    svc = _rule_engine_service()
    result = asyncio.run(svc.generate({
        "protocol": {},
        "template": "national_fund",
        "baseline": {"population": "本项目自定义人群X"},
        "protocol_document": {"content": _DOC},
    }))
    assert "本项目自定义人群X" in result["content"]


def test_no_protocol_document_still_works():
    """不提供上传文档时行为与历史一致，不报错。"""
    svc = _rule_engine_service()
    result = asyncio.run(svc.generate({
        "protocol": {"title": "某临床研究"},
        "template": "national_fund",
    }))
    assert result["title"] == "某临床研究"
    assert result["sections"], "标书应仍生成章节"
