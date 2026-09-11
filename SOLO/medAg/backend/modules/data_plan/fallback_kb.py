# -*- coding: utf-8 -*-
"""数据计划降级知识库聚合入口。

`data_plan` 的降级渲染需要两套知识库：

- ``DMP_KB``：干预性研究的数据管理计划（Data Management Plan），
  数据由研究中心按 eCRF 前瞻录入 EDC 系统；
- ``DGP_KB``：真实世界研究的数据治理计划（Data Governance Plan），
  数据来自 HIS/EMR/LIS/医保结算/疾病登记等既有数据源。

条目结构为 ``Entry = Tuple[Tuple[str, ...], str]``，即
（标题关键词元组, Markdown 正文）。匹配由
``backend.modules.fallback_render.match_kb`` 负责：标题归一化后做子串包含
匹配，命中关键词越长越优先。因此新增条目时务必确认关键词不会被大纲中
其它节标题包含，否则会发生「长节抢短节」的错配。

分册仅为控制单文件体积，聚合后的顺序与官方大纲一致：
``DMP_KB`` 34 条对应 ``DMP_OUTLINE`` 34 个节点，
``DGP_KB`` 41 条对应 ``DGP_OUTLINE`` 41 个节点，均为一对一全覆盖。
"""
from __future__ import annotations

from typing import List, Tuple

from backend.modules.data_plan.dgp_kb_p1 import DGP_KB_P1
from backend.modules.data_plan.dgp_kb_p2 import DGP_KB_P2
from backend.modules.data_plan.dgp_kb_p3 import DGP_KB_P3
from backend.modules.data_plan.dmp_kb_p1 import DMP_KB_P1
from backend.modules.data_plan.dmp_kb_p2 import DMP_KB_P2

Entry = Tuple[Tuple[str, ...], str]

DMP_KB: List[Entry] = list(DMP_KB_P1) + list(DMP_KB_P2)
DGP_KB: List[Entry] = list(DGP_KB_P1) + list(DGP_KB_P2) + list(DGP_KB_P3)

__all__ = ["DMP_KB", "DGP_KB", "Entry"]
