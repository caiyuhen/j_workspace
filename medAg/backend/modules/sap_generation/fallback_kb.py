"""
SAP 降级正文方法学知识库（聚合入口）

内容按 ``SAP_OUTLINE`` 的章节归属拆成三个文件维护，避免单文件过大：

  - ``sap_kb_p1``：前置页（封面/保密声明/状态页/目录/签字批准页/修订历史/
    缩略语）与第 1 章「简介」全部子节；
  - ``sap_kb_p2``：第 2 章「一般分析定义」与第 3 章「受试者信息」；
  - ``sap_kb_p3``：第 4 章「疗效分析」至第 10 章「附录」。

条目格式与 CSR 知识库一致::

    Entry = Tuple[Tuple[str, ...], str]   # (标题关键词元组, Markdown 正文)

``fallback_render.match_kb`` 按「归一化标题包含关键词、关键词越长越优先」
的规则匹配，因此关键词不带章节编号，且避免互相包含的短词。

正文写作口径：每条 3～4 段实质论述，段首加粗小标题，依次回答
「写什么 / 依据什么规范 / 谁来定与何时定稿 / 定稿前须补充什么」，
末段统一以 ``**定稿前须补充。**`` 起首。全库不含研究特异数值，
``【需提供】`` 仅出现在登记项表格单元格内。
"""
from typing import List, Tuple

from backend.modules.sap_generation.sap_kb_p1 import SAP_KB_P1
from backend.modules.sap_generation.sap_kb_p2 import SAP_KB_P2
from backend.modules.sap_generation.sap_kb_p3 import SAP_KB_P3

Entry = Tuple[Tuple[str, ...], str]

SAP_KB: List[Entry] = list(SAP_KB_P1) + list(SAP_KB_P2) + list(SAP_KB_P3)

__all__ = ["SAP_KB", "Entry"]
