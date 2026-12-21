"""
统计分析执行服务

依据 SAP（统计分析计划）与研究设计基线，对上传的研究数据执行统计分析，
产出可直接写入 CSR 的结果表与图表。

设计要点：
  1. 检验方法以 SAP 预先设定的方法为**第一优先**（来源依次为
     sap_text 正文、baseline.statistical_method），「主要终点数据类型」
     仅在 SAP 未写明方法时作为缺省回退。
     sap_text 是用户上传/确认的 SAP 原文，而 baseline.statistical_method
     可能由设计类型规则回退推测而来（例如按 survival 缺省写出
     Log-rank/Cox 方法句），故不得让推测句压过 SAP 原文；
     两个来源识别到不同方法族时，以 SAP 原文为准并写入 ``method_deviation``。
     ICH E9 要求分析方法在揭盲前写定，故不得按数据分布另行择优；
     一切与 SAP 预设不同的实际执行（含依数据切换 Fisher / Welch /
     Mann-Whitney / Kruskal、组数降级、预设方法未实现而回退）必须写入
     ``method_deviation`` 随结果上抛，并在 CSR 中如实披露。
     各终点数据类型对应的缺省方法：
       binary      -> 卡方检验 / Fisher 精确检验（含率差、RR、OR 及其 95%CI）
       continuous  -> 两独立样本 t 检验 / Mann-Whitney U（含均差及 95%CI）
       survival    -> Log-rank 检验（含中位生存时间、风险比）
       count       -> 泊松率比（含 IRR 及 95%CI，过散布时改用稳健方差）
       correlation -> Pearson / Spearman 相关
       multi_group -> 单因素方差分析 / Kruskal-Wallis（支持 3 组及以上）
  2. 下列 7 类方法**只能由 SAP 预设识别触发**（``resolve_planned_method``
     命中对应方法族），不进入「按终点数据类型缺省回退」的路径，
     以免在 SAP 未写明时被自动加上校正模型：
       logistic -> Logistic 回归（二分类终点，输出校正 OR 及 95%CI）
       linreg   -> 多重线性回归（连续终点，输出校正 β 及 95%CI）
       ancova   -> 协方差分析（连续终点，以基线协变量校正后作组间 F 检验；
                   无可用协变量时等价于方差分析，须记入偏离）
       mmrm     -> 重复测量混合效应模型（需长表：同一受试者多行、每行一时点；
                   本实现以受试者随机截距近似复合对称协方差，
                   非无结构协方差矩阵，标准误可能偏小，恒记入偏离）
       cmh      -> Cochran-Mantel-Haenszel 分层卡方（分层因子须由方案写定，
                   输出合并 OR 与 RBG 方差法 95%CI；层内边际为 0 的层剔除留痕）
       psm      -> 倾向性评分匹配（logit 评分 1:1 无放回最近邻，
                   卡钳 0.2×logit(PS) 标准差；匹配后作 McNemar / 配对 t；
                   匹配损失样本与 SMD 均衡性须如实披露）
       iptw     -> 逆概率处理加权（稳定化权重 + 1%~99% 分位截尾，
                   报告有效样本量 ESS，优先使用 HC1 稳健标准误）
     其中 logistic / linreg / ancova / mmrm 以组别哑变量建模，3 组及以上
     天然可估，不作组数降级；cmh / psm / iptw 的实现口径为两组对照，
     超过两组时只取前两组并记入偏离。
     以上除 cmh 外均依赖 statsmodels（可选依赖）；缺失时返回明确错误，
     绝不静默换用其他检验。
  3. 绝不编造数据。没有上传数据时不产生任何统计数值。
  4. 同时输出「分析集人数」「基线可比性」「主要/次要终点」「安全性」四组结果，
     与 CSR 的 11/12 章结构对应。
"""
from __future__ import annotations

import io
import json
import math
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ============================================================
# 依赖可用性
# ============================================================
def _deps() -> Dict[str, bool]:
    out = {}
    for m in ("pandas", "numpy", "scipy", "statsmodels", "matplotlib"):
        try:
            __import__(m)
            out[m] = True
        except ImportError:
            out[m] = False
    return out


def is_available() -> bool:
    d = _deps()
    return d.get("pandas", False) and d.get("scipy", False)


# ============================================================
# 数据载入
# ============================================================
def load_dataframe(file_path: str):
    """
    载入 CSV / Excel 数据文件。

    :return: pandas.DataFrame
    """
    import pandas as pd

    p = Path(file_path)
    if not p.exists():
        raise FileNotFoundError(f"数据文件不存在：{file_path}")
    suf = p.suffix.lower()
    if suf in (".xlsx", ".xls", ".xlsm"):
        return pd.read_excel(p)
    # CSV：依次尝试常见编码，避免中文列名乱码
    last_exc: Optional[Exception] = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return pd.read_csv(p, encoding=enc)
        except UnicodeDecodeError as exc:
            last_exc = exc
            continue
    raise ValueError(f"无法解析数据文件编码：{last_exc}")


# ============================================================
# 列识别
# ============================================================
GROUP_COL_HINTS = ["组别", "分组", "treatment", "group", "arm", "trt"]
SUBJ_COL_HINTS = ["受试者", "编号", "subjid", "subject", "id", "patient"]


def _norm(s: Any) -> str:
    """
    归一化为可比较的字符串（去空白、转小写）。

    注意：不能写成 str(s or "")——数值 0 与 False 都是 falsy，
    会被求值成空字符串，导致 0/1 编码的事件列被误判为非二值列，
    进而使生存分析拿不到事件列。这里只把 None 视为空。
    """
    import re
    if s is None:
        return ""
    return re.sub(r"\s+", "", str(s)).lower()


def _is_binary_like(df, col: str) -> bool:
    """
    判断某列是否为 0/1 事件指示变量。

    生存分析的事件列必须是二值指示（1=发生事件，0=删失）。
    允许的取值形式包括 0/1、是/否、Y/N、发生/未发生。

    :param df: 数据框
    :param col: 列名
    :return: True 表示可作为事件指示列
    """
    if col not in df.columns:
        return False
    vals = {_norm(v) for v in df[col].dropna().unique()}
    if not vals or len(vals) > 3:
        return False
    ALLOWED = {
        "0", "1", "0.0", "1.0",
        "是", "否", "y", "n", "yes", "no",
        "true", "false", "发生", "未发生", "有", "无",
    }
    return vals.issubset(ALLOWED)


def _group_score(val: Any, g: str) -> int:
    """
    单行取值对某个组名的匹配强度：越大越精确，0 表示不匹配。

    不能用「双向子串包含」来判定组归属：观察性研究常见的
    「暴露组 / 非暴露组」命名中，「暴露组」是「非暴露组」的子串，
    双向包含会让两组同时匹配全部行，另一组变成空集，
    进而使 Log-rank、Cox 等分析报「need at least one array」。

    判定优先级：
      1. 归一化后完全相等；
      2. 数据值以组名结尾/开头（如「SGLT2抑制剂暴露组」对「暴露组」）；
      3. 兜底用子串包含，但归属到匹配更强的一组，保证互斥。
    """
    v = _norm(val)
    if not g:
        return 0
    if v == g:
        return 3
    if v.endswith(g) or v.startswith(g):
        return 2
    if g in v or v in g:
        return 1
    return 0


def group_mask_list(df, group_col: str, groups: List[str]) -> List[Any]:
    """
    为任意组数生成互斥的行掩码（判定规则见 _group_score）。

    原实现只支持两组（``_group_masks``），三臂及以上研究因此被
    ``[:2]`` 静默截断，第三组数据凭行序被丢弃。本函数按「匹配强度
    唯一最高」归组：强度并列的行两组都不计入，宁可少算也不重复计数。

    :return: 与 groups 等长的布尔 Series 列表
    """
    col = df[group_col].astype(str)
    normed = [_norm(g) for g in groups]
    scores = [col.map(lambda v, g=g: _group_score(v, g)) for g in normed]
    masks = []
    for i, si in enumerate(scores):
        mask = si > 0
        for j, sj in enumerate(scores):
            if j != i:
                mask = mask & (si > sj)
        masks.append(mask)
    return masks


def _group_masks(df, group_col: str, groups: List[str]):
    """两组情形的兼容入口，保持既有调用方签名不变"""
    gs = [groups[0], groups[1] if len(groups) > 1 else ""]
    m1, m2 = group_mask_list(df, group_col, gs)
    return m1, m2


# ============================================================
# SAP 预设方法解析（ICH E9：方法须在揭盲前写定）
# ============================================================
# 方法族 -> 本模块可执行的分析类型。None 表示本模块尚未实现该方法，
# 此时不得静默换用别的检验，必须记入 method_deviation 并如实披露。
FAMILY_ANALYSIS: Dict[str, Optional[str]] = {
    "chisq": "binary",
    "fisher": "binary",
    "ttest": "continuous",
    "ranksum": "continuous",
    "anova": "multi_group",
    "kruskal": "multi_group",
    "logrank": "survival",
    "cox": "survival",
    "poisson": "count",
    "negbin": "count",
    "pearson": "correlation",
    "spearman": "correlation",
    "logistic": "logistic",
    "cmh": "cmh",
    "ancova": "ancova",
    "mmrm": "mmrm",
    "linreg": "linreg",
    "psm": "psm",
    "iptw": "iptw",
}

# 方法族 -> 中文标准名（写入结果与 CSR 的方法名以此为准）
FAMILY_LABELS: Dict[str, str] = {
    "chisq": "Pearson 卡方检验",
    "fisher": "Fisher 精确检验",
    "ttest": "两独立样本 t 检验",
    "ranksum": "Mann-Whitney U 检验（秩和检验）",
    "anova": "单因素方差分析",
    "kruskal": "Kruskal-Wallis 检验",
    "logrank": "Log-rank 检验",
    "cox": "Cox 比例风险模型",
    "poisson": "泊松回归（率比 IRR）",
    "negbin": "负二项回归（率比 IRR）",
    "pearson": "Pearson 相关分析",
    "spearman": "Spearman 相关分析",
    "logistic": "Logistic 回归",
    "cmh": "CMH 分层卡方检验",
    "ancova": "协方差分析（ANCOVA）",
    "mmrm": "重复测量混合效应模型（MMRM）",
    "linreg": "线性回归",
    "psm": "倾向性评分匹配",
    "iptw": "逆概率加权（IPTW）",
}

# 终点数据类型 -> 缺省分析类型（仅在 SAP 未写明方法时使用）
TYPE_ANALYSIS: Dict[str, str] = {
    "binary": "binary",
    "continuous": "continuous",
    "survival": "survival",
    "count": "count",
    "correlation": "correlation",
    "multi_group": "multi_group",
}


def _method_families() -> Dict[str, List[str]]:
    """
    复用 consistency_check.METHOD_FAMILIES 词表。

    方法族词表只应有一份：横向一致性校验（检查 6）判定「正文方法 ↔
    基线预设方法」是否一致时用的就是它，本模块若另建一份，两处词表
    一旦漂移，就会出现「校验说一致、实际执行的却是另一种方法」。
    """
    try:
        from backend.modules.consistency_check import METHOD_FAMILIES
        return METHOD_FAMILIES
    except Exception:
        try:
            from ..consistency_check import METHOD_FAMILIES  # type: ignore
            return METHOD_FAMILIES
        except Exception as exc:
            logger.warning("方法族词表不可用，SAP 预设方法将无法识别: %s", exc)
            return {}


def _match_family(text: str, fams: Dict[str, List[str]]) -> Optional[Tuple[str, int]]:
    """
    在一段文本中找出最早出现的方法族关键词。

    文本里可能提到多种方法（含敏感性分析），取最早出现者作为主要分析方法。

    :return: (方法族名, 归一化文本中的命中下标)；未命中返回 None
    """
    if not text:
        return None
    norm = _norm(text)
    best: Optional[Tuple[int, str]] = None
    for fam, kws in fams.items():
        for kw in kws:
            idx = norm.find(_norm(kw))
            if idx >= 0 and (best is None or idx < best[0]):
                best = (idx, fam)
    if best is None:
        return None
    return best[1], best[0]


def _method_excerpt(text: str, norm_idx: int, width: int = 120) -> str:
    """
    截取方法句附近的原文片段，供偏离说明标注依据。

    ``norm_idx`` 是归一化（去空白）文本中的下标，需换算回原文位置：
    原文中前 norm_idx 个非空白字符对应的截止位置即为起点。
    SAP 全文可能很长，直接取前 120 字会截到研究设计段落而非方法句。
    """
    if not text:
        return ""
    if norm_idx <= 0:
        return text[:width].strip()
    seen = 0
    start = len(text)
    for pos, ch in enumerate(text):
        if seen >= norm_idx:
            start = pos
            break
        if not ch.isspace():
            seen += 1
    else:
        start = len(text)
    start = max(0, min(start, len(text)))
    # 往前回溯到句首，让片段读起来完整
    head = text[:start]
    cut = max(head.rfind("。"), head.rfind("\n"), head.rfind("；"))
    if cut >= 0 and start - cut <= 40:
        start = cut + 1
    seg = text[start:start + width]
    # 遇到下一个 Markdown 标题就停：标题属于另一章节，混进依据里像跑题
    hpos = seg.find("\n#")
    if hpos >= 20:
        seg = seg[:hpos]
    # 再按句号收尾，避免半句话结尾
    tail = seg.rfind("。")
    if tail >= 20:
        seg = seg[:tail + 1]
    return seg.strip()


def resolve_planned_method(baseline: Optional[Dict[str, Any]] = None,
                           sap_text: str = "") -> Dict[str, Any]:
    """
    解析 SAP 预先设定的统计方法，供分析分支优先采用。

    来源优先级：
      1. sap_text 正文（用户上传/确认的 SAP 原文，最可信）
      2. baseline.statistical_method（设计基线里写定的主要分析方法；
         该字段可能由设计类型规则回退推测而来，可信度低于 SAP 原文）
      3. 都没写 -> family 为 None，由调用方回退到终点数据类型

    正文中可能提到多种方法（含敏感性分析），取最早出现的方法族，
    并把原文片段一并返回，便于在偏离说明中标注依据。
    当两个来源识别到不同方法族时，以 SAP 原文为准，并通过
    ``overridden`` 返回被压制的基线方法，供调用方写入偏离说明。

    :return: {"family","label","raw","source","analysis","overridden"}
    """
    fams = _method_families()
    bl = baseline or {}

    raw_bl = str(bl.get("statistical_method") or "").strip()
    raw_sap = str(sap_text or "").strip()

    candidates: List[Tuple[str, str, Optional[Tuple[str, int]]]] = []
    for text, source in ((raw_sap, "sap_text"),
                         (raw_bl, "baseline.statistical_method")):
        if not text:
            continue
        candidates.append((text, source, _match_family(text, fams)))

    hits = [(text, source, m[0], m[1]) for text, source, m in candidates if m]
    if hits:
        text, source, fam, idx = hits[0]
        excerpt = _method_excerpt(text, idx)
        overridden = None
        for o_text, o_source, o_fam, o_idx in hits[1:]:
            if o_fam != fam:
                overridden = {
                    "family": o_fam,
                    "label": FAMILY_LABELS.get(o_fam, o_text[:40]),
                    "raw": _method_excerpt(o_text, o_idx),
                    "source": o_source,
                    "analysis": FAMILY_ANALYSIS.get(o_fam),
                }
                break
        return {
            "family": fam,
            "label": FAMILY_LABELS.get(fam, excerpt[:40]),
            "raw": excerpt,
            "source": source,
            "analysis": FAMILY_ANALYSIS.get(fam),
            "overridden": overridden,
        }

    return {"family": None, "label": "", "raw": raw_bl[:120],
            "source": "", "analysis": None, "overridden": None}


def detect_group_column(df, baseline: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """
    识别分组列。优先按基线中的组名匹配列取值，其次按列名关键词。
    """
    cols = list(df.columns)
    # 1) 按基线组名匹配：某列的取值集合与基线组名高度重合
    groups = [(baseline or {}).get("groups") or []][0]
    if groups:
        gset = {_norm(g) for g in groups}
        for c in cols:
            try:
                vals = {_norm(v) for v in df[c].dropna().unique()}
            except Exception:
                continue
            if not vals or len(vals) > 8:
                continue
            # 交集覆盖至少两个组名，或取值被组名包含
            hit = sum(
                1 for v in vals
                if any(v in g or g in v for g in gset)
            )
            if hit >= min(2, len(gset)):
                return c
    # 2) 按列名关键词
    for c in cols:
        cn = _norm(c)
        if any(h in cn for h in (_norm(x) for x in GROUP_COL_HINTS)):
            # 分组列取值数应较少
            try:
                if 2 <= df[c].nunique(dropna=True) <= 8:
                    return c
            except Exception:
                continue
    # 3) 兜底：取值数为 2 且非数值的列
    for c in cols:
        try:
            if df[c].nunique(dropna=True) == 2 and df[c].dtype == object:
                return c
        except Exception:
            continue
    return None


# ------------------------------------------------------------
# 终点事件同义词表
# ------------------------------------------------------------
# LLM 生成的次要终点描述是整句中文，且用词与数据列名往往不同
# （描述写「死亡发生率」，列名是「全因死亡」）。
# 下面 detect_endpoint_column 的关键词层依赖 re.findall 切词，
# 但中文里「与」「的」都落在 [\u4e00-\u9fa5] 内，
# 「替格瑞洛组与氯吡格雷组的死亡发生率」整段会被当成一个「词」，
# 剥掉「发生率」后得到「替格瑞洛组与氯吡格雷组的死亡」，
# 与任何列名都不匹配 —— 长句次要终点因此全部落空。
# 故补一层不依赖分词的同义词映射：直接在描述全文里找触发词。
#
# 每条规则 = (描述触发词, 描述排除词, 列名特征词, 严格)，按顺序匹配，
# 特异性高的规则必须排在前面（先「心血管死亡」再「死亡」）；
# 排除词把上位规则挡在下位规则之外
# （描述说「心血管死亡」时不得落到「全因死亡」列）。
#
# 严格=True：规则命中描述但数据无对应列时立即判定落空，
#   不再往下匹配。否则「缺血性脑卒中」会被后面的规则或
#   兜底层拖去配一个毫无关系的事件列，得出假结果。
# 严格=False：仅用于复合终点（MACE）—— 复合终点描述里必然
#   列举各成分事件，数据无 MACE 列时应允许退回成分列匹配。
#
# 全部词形均须写成 _norm 之后的形态（小写、无空白）。
ENDPOINT_SYNONYMS = (
    # 复合终点必须排在成分事件之前：否则「MACE（心血管死亡、
    # 心肌梗死或卒中的复合终点）」会被「心血管死亡」规则劫持，
    # 主要终点从复合事件列被错换成单一成分列。
    (("mace", "主要不良心血管事件", "主要心血管不良事件", "复合终点"),
     (),
     ("mace", "复合终点", "复合事件"),
     False),
    (("心血管死亡", "心源性死亡", "cv死亡"),
     (),
     ("心血管死亡", "心源性死亡"),
     True),
    (("全因死亡", "总死亡", "任何原因死亡", "死亡"),
     ("心血管死亡", "心源性死亡", "cv死亡"),
     ("全因死亡", "总死亡", "全因病死"),
     True),
    (("心肌梗死", "心梗"),
     (),
     ("心肌梗死", "心梗"),
     True),
    (("脑卒中", "卒中", "中风", "脑梗"),
     (),
     ("脑卒中", "卒中", "中风", "脑梗"),
     True),
    (("心衰住院", "心力衰竭住院", "心衰再住院"),
     (),
     ("心衰住院", "心力衰竭住院"),
     True),
    (("心衰", "心力衰竭"),
     (),
     ("心衰", "心力衰竭"),
     True),
    (("再住院", "再入院"),
     (),
     ("再住院", "再入院"),
     True),
)

# 协变量 / 既往史 / 合用药列不是随访终点。
# 实测数据里「既往心梗」nunique=2、dtype=object，
# 与真终点列在数据结构上完全不可区分；
# 若不排除，描述里的「心肌梗死」会直接错配到入组前既往史列，
# 得出的 P 值看着像结果、实则毫无意义。
# 宁可让该终点正确落空（记入「未纳入分析」），也不能配错列。
COVARIATE_MARKERS = (
    "基线", "既往", "合并", "术前", "入组前", "筛选期", "随机前",
    "baseline", "history", "prior", "past", "screening", "concomitant",
)


def detect_endpoint_column(
    df, endpoint_desc: str, endpoint_type: str = "",
) -> Optional[str]:
    """
    依据终点描述识别对应数据列。

    终点描述形如「治疗第16周时IGA评分达到0或1的患者比例」，
    据其中的量表名（IGA/EASI/PASI 等）与关键词匹配列名。
    """
    import re

    if not endpoint_desc:
        return None
    cols = list(df.columns)
    cols_n = {c: _norm(c) for c in cols}
    desc_n = _norm(endpoint_desc)

    def _allowed(cn: str) -> bool:
        """列 cn 是否可作为本终点的候选列。

        协变量/既往史/合用药列默认排除，但描述本身就带同一标记时
        （如方案确实要分析「基线HbA1c变化」），该列是正当目标，不排除。
        """
        for mk in COVARIATE_MARKERS:
            if mk in cn and mk not in desc_n:
                return False
        return True

    # 1) 量表名精确匹配
    scales = re.findall(
        r"(IGA|EASI|PASI|DLQI|NRS|VAS|SCORAD|HbA1c|BMI|ACR|HAQ|ODI|VAS)",
        endpoint_desc, re.I,
    )
    for sc in scales:
        scn = _norm(sc)
        # 二分类终点优先匹配「达标/应答」列
        if endpoint_type == "binary":
            for c, cn in cols_n.items():
                if scn in cn and any(
                    k in cn for k in ("达标", "应答", "响应", "resp", "达到", "75")
                ) and _allowed(cn):
                    return c
        for c, cn in cols_n.items():
            if scn in cn and _allowed(cn):
                return c

    # 2) 同义词匹配
    # 不依赖分词：直接在描述全文里找触发词，再据列名特征词定位列。
    # 这一层专门解决 LLM 长句描述（「A组与B组的死亡发生率」）
    # 在关键词层被整段切成一个词而必然失配的问题。
    col_order = {c: i for i, c in enumerate(cols)}
    for triggers, blockers, feats, strict in ENDPOINT_SYNONYMS:
        if not any(t in desc_n for t in triggers):
            continue
        if any(b in desc_n for b in blockers):
            continue
        cands = [
            c for c, cn in cols_n.items()
            if any(f in cn for f in feats) and _allowed(cn)
        ]
        if not cands:
            if strict:
                # 规则命中描述但数据无对应列 —— 立即判定落空，
                # 不得退到下一条规则或兜底层，
                # 否则「缺血性脑卒中」会被拖去配无关事件列。
                # 该终点由调用方记入「未纳入分析」。
                return None
            continue
        # 完全等于特征词的列最具体；其次取列名更短者（更接近事件本身，
        # 避免「心衰住院日数」这类派生列压过「心衰住院」）；
        # 再同则按原列序，保证结果可复现。
        cands.sort(key=lambda c: (
            0 if cols_n[c] in feats else 1, len(cols_n[c]), col_order[c],
        ))
        return cands[0]

    # 3) 关键词匹配
    # 终点描述常写成统计量形式（如「MACE发生率」「全因死亡率」），
    # 而数据列名通常是事件本身（「MACE发生」「全因死亡」）。
    # 若把「发生率」整词去匹配「MACE发生」列会失配，
    # 故先剥离统计量后缀，再用词根匹配。
    STAT_SUFFIX = ("发生率", "发生比例", "阳性率", "缓解率", "应答率",
                   "有效率", "死亡率", "住院率", "比例", "百分比", "率")
    STOP_WORDS = ("患者", "比例", "治疗", "基线", "较", "复合", "终点",
                  "主要", "次要", "评估", "时间", "变化", "差值")

    raw_kws = re.findall(r"[\u4e00-\u9fa5A-Za-z0-9_]{2,}", endpoint_desc)
    kws: List[str] = []
    for k in raw_kws:
        if k in STOP_WORDS or len(k) < 2:
            continue
        kws.append(k)
        # 追加剥离统计量后缀后的词根，扩大命中面
        for suf in STAT_SUFFIX:
            if k.endswith(suf) and len(k) > len(suf) + 1:
                stem = k[: -len(suf)]
                if len(stem) >= 2 and stem not in STOP_WORDS:
                    kws.append(stem)
                break
    # 去重保序
    seen_kw = set()
    kws = [k for k in kws if not (k in seen_kw or seen_kw.add(k))][:10]

    best, best_hit = None, 0
    for c, cn in cols_n.items():
        if not _allowed(cn):
            continue
        hit = sum(1 for k in kws if _norm(k) in cn)
        if hit > best_hit:
            best, best_hit = c, hit
    if best_hit > 0:
        return best

    # 4) 反向包含兜底
    # 上面只判断「关键词 in 列名」。中文终点描述常常整段连写
    # （「总生存时间」「终点评分的相关性」），分词切不开时关键词会比列名更长，
    # 正向匹配必然失配，而列名其实就嵌在描述里。
    # 故反过来判断「列名 in 描述」，取命中列名最长者（最具体），
    # 长度相同时取在描述中出现更早者，保证结果稳定。
    rev: List[Tuple[int, int, str]] = []
    for c, cn in cols_n.items():
        if len(cn) >= 2 and cn in desc_n and _allowed(cn):
            rev.append((-len(cn), desc_n.index(cn), c))
    if rev:
        rev.sort()
        return rev[0][2]
    return None


# ============================================================
# 统计量计算
# ============================================================
# 双侧 95% 的标准正态临界值 z = Φ^{-1}(0.975)，取足精度以便与
# statsmodels 的 Newcombe/Wilson 区间逐值对齐（1.96 会带来 ~3e-6 偏差）。
_Z95 = 1.959963984540054


def _wilson_ci(x: int, n: int, z: float = _Z95) -> Tuple[float, float]:
    """单组率的 Wilson 得分区间（score interval）。

    相对 Wald 区间，Wilson 在 p 接近 0/1 或样本量小时仍保持较好的覆盖率，
    且区间天然落在 [0,1] 内。n=0 时退化为 (0.0, 1.0)。
    """
    if n <= 0:
        return 0.0, 1.0
    p = x / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
            / denom)
    return max(0.0, center - half), min(1.0, center + half)


def _ci_proportion_diff(x1: int, n1: int, x2: int, n2: int
                        ) -> Tuple[float, float, float]:
    """两组率差及其 95%CI（Newcombe 法，基于两组 Wilson 得分区间的组合）。

    相比原 Wald 法（率差 ±1.96·SE），Newcombe(1998) method 10 由两组
    Wilson 区间反推率差区间，在 p 接近 0/1 或小样本时覆盖率更接近名义
    95%，且不会越出 [-1,1]。与 statsmodels
    ``confint_proportions_2indep(method="newcomb")`` 对照一致。
    """
    p1 = x1 / n1 if n1 else 0.0
    p2 = x2 / n2 if n2 else 0.0
    diff = p1 - p2
    l1, u1 = _wilson_ci(x1, n1)
    l2, u2 = _wilson_ci(x2, n2)
    lo = diff - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    hi = diff + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return diff, lo, hi


def _t_crit_95(df: float) -> float:
    """双侧 95% 置信区间的 t 分位数 t_{0.975, df}。

    小样本均差 CI 应使用 t 分位数（而非正态 1.96）以保证区间覆盖；
    scipy 不可用时回退 1.96（大样本下两者趋于一致）。
    """
    try:
        from scipy import stats as _st

        if df is not None and df > 0:
            return float(_st.t.ppf(0.975, df))
    except Exception:
        pass
    return 1.96


def _km_median(times, events) -> Optional[float]:
    """Kaplan-Meier 中位生存时间（乘积极限估计，校正删失）。

    逐事件时点按风险集更新生存函数 S(t)，返回 S(t) 首次 ≤0.5 的时点；
    若随访不足、生存函数始终 >0.5（未达中位），返回 None。
    观测时间的中位数并不等于 KM 中位，故不能用 ``median()`` 代替。
    """
    import numpy as np

    t = np.asarray(times, dtype=float)
    e = np.asarray(events, dtype=float)
    if t.size == 0:
        return None
    order = np.argsort(t, kind="mergesort")
    t, e = t[order], e[order]
    at_risk = int(t.size)
    surv = 1.0
    i, n = 0, int(t.size)
    while i < n:
        time_i = t[i]
        d = 0
        j = i
        while j < n and t[j] == time_i:
            if e[j] > 0:
                d += 1
            j += 1
        if d > 0 and at_risk > 0:
            surv *= (1.0 - d / at_risk)
            if surv <= 0.5:
                return float(time_i)
        at_risk -= (j - i)
        i = j
    return None


def _rr_or(x1: int, n1: int, x2: int, n2: int) -> Dict[str, Any]:
    """相对危险度与比值比（含 95%CI，使用 Haldane 校正避免除零）"""
    a, b = x1, n1 - x1
    c, d = x2, n2 - x2
    # Haldane-Anscombe 校正
    if 0 in (a, b, c, d):
        a, b, c, d = a + 0.5, b + 0.5, c + 0.5, d + 0.5
    p1, p2 = a / (a + b), c / (c + d)
    rr = p1 / p2 if p2 else float("nan")
    orv = (a * d) / (b * c) if (b * c) else float("nan")
    se_ln_rr = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    se_ln_or = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    return {
        "rr": rr,
        "rr_ci": (rr * math.exp(-1.96 * se_ln_rr),
                  rr * math.exp(1.96 * se_ln_rr)),
        "or": orv,
        "or_ci": (orv * math.exp(-1.96 * se_ln_or),
                  orv * math.exp(1.96 * se_ln_or)),
    }


def analyze_binary(df, group_col: str, ep_col: str,
                   groups: List[str]) -> Dict[str, Any]:
    """二分类终点：卡方 / Fisher 精确检验"""
    import numpy as np
    from scipy import stats

    sub = df[[group_col, ep_col]].dropna()
    g1, g2 = groups[0], groups[1]
    # 达标判定：兼容 1/0、是/否、Y/N、True/False
    def _pos(v: Any) -> bool:
        s = _norm(v)
        return s in ("1", "1.0", "是", "y", "yes", "true", "达标", "应答", "有效")

    rows = []
    table = []
    # 用互斥掩码划分，避免「暴露组/非暴露组」子串歧义
    gm1, gm2 = _group_masks(sub, group_col, [g1, g2])
    for g, mask in zip((g1, g2), (gm1, gm2)):
        seg = sub[mask]
        n = int(len(seg))
        x = int(seg[ep_col].map(_pos).sum())
        table.append([x, n - x])
        rows.append({"group": g, "n": n, "events": x,
                     "rate": (x / n) if n else 0.0})

    if len(table) != 2 or any(sum(r) == 0 for r in table):
        return {"error": "分组数据不足，无法完成二分类终点检验"}

    arr = np.array(table)
    # 期望频数 <5 时改用 Fisher 精确检验
    chi2, p_chi, dof, expected = stats.chi2_contingency(arr, correction=False)
    use_fisher = bool((expected < 5).any())
    if use_fisher:
        _, p_val = stats.fisher_exact(arr)
        method = "Fisher 精确检验"
        stat_name, stat_val = "-", None
        # 依数据切换必须留痕：SAP 若写定卡方检验，这里实际执行的是 Fisher
        switch_reason = ("四格表期望频数存在 <5 的单元格，"
                         "由 Pearson 卡方检验改用 Fisher 精确检验")
    else:
        p_val = p_chi
        method = "Pearson 卡方检验"
        stat_name, stat_val = "χ²", float(chi2)
        switch_reason = None

    x1, n1 = rows[0]["events"], rows[0]["n"]
    x2, n2 = rows[1]["events"], rows[1]["n"]
    diff, lo, hi = _ci_proportion_diff(x1, n1, x2, n2)
    eff = _rr_or(x1, n1, x2, n2)

    return {
        "endpoint_type": "binary",
        "method": method,
        "groups": rows,
        "statistic_name": stat_name,
        "statistic": stat_val,
        "p_value": float(p_val),
        "rate_diff": diff,
        "rate_diff_ci": (lo, hi),
        "rr": eff["rr"], "rr_ci": eff["rr_ci"],
        "or": eff["or"], "or_ci": eff["or_ci"],
        "significant": bool(p_val < 0.05),
        "data_driven_switch": switch_reason,
    }


def analyze_continuous(df, group_col: str, ep_col: str,
                       groups: List[str]) -> Dict[str, Any]:
    """连续终点：两独立样本 t 检验（方差齐性检验决定是否用 Welch）"""
    import numpy as np
    from scipy import stats

    import pandas as pd
    sub = df[[group_col, ep_col]].copy()
    sub[ep_col] = pd.to_numeric(sub[ep_col], errors="coerce")
    sub = sub.dropna()

    arrs, rows = [], []
    # 用互斥掩码划分，避免组名子串歧义
    cm1, cm2 = _group_masks(sub, group_col, groups[:2])
    for g, mask in zip(groups[:2], (cm1, cm2)):
        v = sub.loc[mask, ep_col].to_numpy(dtype=float)
        arrs.append(v)
        rows.append({
            "group": g, "n": int(len(v)),
            "mean": float(np.mean(v)) if len(v) else None,
            "sd": float(np.std(v, ddof=1)) if len(v) > 1 else None,
            "median": float(np.median(v)) if len(v) else None,
            "q1": float(np.percentile(v, 25)) if len(v) else None,
            "q3": float(np.percentile(v, 75)) if len(v) else None,
        })

    if any(len(a) < 2 for a in arrs):
        return {"error": "分组样本量不足，无法完成连续终点检验"}

    # 正态性与方差齐性
    norm_ok = True
    for a in arrs:
        if 3 <= len(a) <= 5000:
            try:
                if stats.shapiro(a)[1] < 0.05:
                    norm_ok = False
            except Exception:
                pass
    lev_p = None
    try:
        lev_p = float(stats.levene(*arrs)[1])
    except Exception:
        pass
    equal_var = (lev_p is None) or (lev_p >= 0.05)

    if norm_ok:
        t, p = stats.ttest_ind(arrs[0], arrs[1], equal_var=equal_var)
        method = ("两独立样本 t 检验" if equal_var
                  else "Welch 校正 t 检验（方差不齐）")
        stat_name, stat_val = "t", float(t)
        # 依数据切换必须留痕（ICH E9：方法应在揭盲前写定）
        switch_reason = (None if equal_var else
                         f"Levene 方差齐性检验 P={lev_p:.4f} < 0.05，"
                         "由等方差 t 检验改用 Welch 校正 t 检验")
    else:
        u, p = stats.mannwhitneyu(arrs[0], arrs[1], alternative="two-sided")
        method = "Mann-Whitney U 检验（非正态分布）"
        stat_name, stat_val = "U", float(u)
        switch_reason = ("Shapiro-Wilk 正态性检验 P < 0.05，"
                         "由 t 检验改用 Mann-Whitney U 秩和检验")

    m1, m2 = float(np.mean(arrs[0])), float(np.mean(arrs[1]))
    n1, n2 = len(arrs[0]), len(arrs[1])
    s1, s2 = float(np.std(arrs[0], ddof=1)), float(np.std(arrs[1], ddof=1))
    se = math.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
    diff = m1 - m2
    # 合并标准差用于 Cohen's d
    sp = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2))
    # 均差 95%CI 用对应 t 分位数而非正态 1.96：
    #   等方差分支 df = n1+n2-2、标准误用合并方差；
    #   方差不齐（Welch）分支用 Satterthwaite 自由度，避免小样本下区间偏窄。
    if equal_var:
        dfree = float(n1 + n2 - 2)
        se_ci = sp * math.sqrt(1.0 / n1 + 1.0 / n2)
    else:
        v1, v2 = s1 ** 2 / n1, s2 ** 2 / n2
        dfree = (((v1 + v2) ** 2 /
                  (v1 ** 2 / (n1 - 1) + v2 ** 2 / (n2 - 1)))
                 if (v1 + v2) > 0 else 0.0)
        se_ci = se
    tcrit = _t_crit_95(dfree)
    ci_lo, ci_hi = diff - tcrit * se_ci, diff + tcrit * se_ci

    return {
        "endpoint_type": "continuous",
        "method": method,
        "groups": rows,
        "statistic_name": stat_name,
        "statistic": stat_val,
        "p_value": float(p),
        "mean_diff": diff,
        "mean_diff_ci": (ci_lo, ci_hi),
        "cohens_d": (diff / sp) if sp else None,
        "normality_ok": norm_ok,
        "levene_p": lev_p,
        "significant": bool(p < 0.05),
        "data_driven_switch": switch_reason,
    }


def analyze_survival(df, group_col: str, time_col: str, event_col: str,
                     groups: List[str]) -> Dict[str, Any]:
    """生存终点：Log-rank 检验 + Cox 模型估计 HR"""
    import numpy as np
    import pandas as pd

    try:
        # statsmodels 中 Log-rank 检验的正确入口是
        # statsmodels.duration.survfunc.survdiff。
        # 此前误写为 statsmodels.duration.hypothesis_test.compare_survival，
        # 该模块并不存在，导入失败后变量被置 None，
        # 回退分支仍去调用它，抛出 'NoneType' object is not callable，
        # 使得未安装 lifelines 的环境下生存分析必然失败。
        from statsmodels.duration.survfunc import survdiff
    except Exception:
        survdiff = None

    sub = df[[group_col, time_col, event_col]].copy()
    sub[time_col] = pd.to_numeric(sub[time_col], errors="coerce")
    sub[event_col] = pd.to_numeric(sub[event_col], errors="coerce")
    sub = sub.dropna()
    if sub.empty:
        return {"error": "生存数据为空"}

    # 统一用互斥掩码划分两组，避免「暴露组/非暴露组」这类
    # 子串关系导致的组归属歧义
    m1, m2 = _group_masks(sub, group_col, groups[:2])
    if not m1.any() or not m2.any():
        return {
            "error": f"无法按组名划分数据：组「{groups[0]}」匹配 {int(m1.sum())} 行，"
                     f"组「{groups[1] if len(groups) > 1 else ''}」"
                     f"匹配 {int(m2.sum())} 行。"
                     f"数据中实际组名：{[str(v) for v in sub[group_col].unique()[:4]]}"
        }

    rows = []
    for g, mask in zip(groups[:2], (m1, m2)):
        seg = sub[mask]
        rows.append({
            "group": g, "n": int(len(seg)),
            "events": int(seg[event_col].sum()),
            # 中位生存时间：Kaplan-Meier 乘积极限估计（校正删失），
            # 随访不足未达中位时为 None。
            "median_time": _km_median(seg[time_col].to_numpy(dtype=float),
                                      seg[event_col].to_numpy(dtype=float)),
            # 观测时间的中位数（未校正删失，仅描述性，与 KM 中位不同名同义）
            "median_observed_time": (float(seg[time_col].median())
                                     if len(seg) else None),
        })

    p_val = None
    stat_val = None
    method = "Log-rank 检验"
    try:
        from lifelines.statistics import logrank_test  # type: ignore
        r = logrank_test(
            sub.loc[m1, time_col], sub.loc[m2, time_col],
            sub.loc[m1, event_col], sub.loc[m2, event_col],
        )
        p_val, stat_val = float(r.p_value), float(r.test_statistic)
    except Exception:
        # lifelines 不可用时改用 statsmodels 的 survdiff
        if survdiff is None:
            return {
                "error": "生存分析不可用：未安装 lifelines，"
                         "且 statsmodels 的 survdiff 不可导入"
            }
        try:
            # 只取被明确归组的行，组编码 0/1
            keep = m1 | m2
            grp = m2[keep].astype(int)
            # survdiff 返回 (chisq, pvalue)
            res = survdiff(
                sub.loc[keep, time_col].to_numpy(),
                sub.loc[keep, event_col].to_numpy(),
                grp.to_numpy(),
            )
            stat_val, p_val = float(res[0]), float(res[1])
        except Exception as exc:
            return {"error": f"生存分析执行失败：{exc}"}

    # ---- 风险比（HR）：队列研究的核心效应量 ----
    # Log-rank 只给出组间差异的显著性，不提供效应量大小。
    # 用 Cox 比例风险模型补充 HR 及其 95% CI，
    # 缺失该指标时 CSR 无法给出「暴露与结局关联强度」的结论。
    # HR > 1 表示第二组（m2）风险更高。
    hr = hr_lo = hr_hi = None
    try:
        from statsmodels.duration.hazard_regression import PHReg
        keep = m1 | m2
        grp01 = m2[keep].astype(float)
        mod = PHReg(
            sub.loc[keep, time_col].to_numpy(),
            grp01.to_numpy().reshape(-1, 1),
            status=sub.loc[keep, event_col].to_numpy(),
        ).fit(disp=False)
        coef = float(mod.params[0])
        se = float(mod.bse[0])
        hr = float(np.exp(coef))
        hr_lo = float(np.exp(coef - 1.96 * se))
        hr_hi = float(np.exp(coef + 1.96 * se))
    except Exception as exc:
        logger.debug("Cox 模型估计 HR 失败（不影响 Log-rank 结果）: %s", exc)

    return {
        "endpoint_type": "survival",
        "method": method,
        "groups": rows,
        "statistic_name": "χ²",
        "statistic": stat_val,
        "p_value": p_val,
        "significant": bool(p_val is not None and p_val < 0.05),
        # 效应量：Cox 模型估计的风险比及其 95% 置信区间
        "hr": hr,
        "hr_ci_low": hr_lo,
        "hr_ci_high": hr_hi,
        "effect_measure": "HR",
        # 口径标注：中位生存时间为 KM 校正删失估计；未达中位时为空，
        # 各组的 median_observed_time 为未校正删失的观测中位数（描述性）。
        "median_time_method": "Kaplan-Meier 乘积极限估计（校正删失）",
    }


def analyze_count(df, group_col: str, ep_col: str, groups: List[str],
                  exposure_col: Optional[str] = None) -> Dict[str, Any]:
    """
    计数终点：泊松率比（IRR）及其 95% 置信区间。

    ``exposure_col`` 为暴露时间（人时）列，缺失时以「每人 1 个观察单位」计，
    此时 IRR 退化为发生率比。过散布（方差 > 均值）时改用负二项近似的
    稳健方差，并在 ``data_driven_switch`` 中留痕。
    """
    import numpy as np
    import pandas as pd

    cols = [group_col, ep_col] + ([exposure_col] if exposure_col else [])
    sub = df[cols].copy()
    sub[ep_col] = pd.to_numeric(sub[ep_col], errors="coerce")
    if exposure_col:
        sub[exposure_col] = pd.to_numeric(sub[exposure_col], errors="coerce")
    sub = sub.dropna()

    masks = group_mask_list(sub, group_col, groups[:2])
    rows, agg = [], []
    for g, mask in zip(groups[:2], masks):
        seg = sub[mask]
        n = int(len(seg))
        events = float(seg[ep_col].sum()) if n else 0.0
        expo = (float(seg[exposure_col].sum()) if (exposure_col and n)
                else float(n))
        rows.append({
            "group": g, "n": n, "events": int(round(events)),
            "exposure": expo,
            "rate": (events / expo) if expo else None,
            "mean": (events / n) if n else None,
            "var": (float(np.var(seg[ep_col].to_numpy(dtype=float), ddof=1))
                    if n > 1 else None),
        })
        agg.append((events, expo))

    if len(rows) != 2 or any(a[1] <= 0 for a in agg):
        return {"error": "分组暴露时间不足，无法完成计数终点的率比估计"}
    if agg[0][0] <= 0 or agg[1][0] <= 0:
        return {"error": "存在事件数为 0 的组，泊松率比无法估计"}

    (x1, t1), (x2, t2) = agg
    log_irr = math.log((x1 / t1) / (x2 / t2))
    se = math.sqrt(1.0 / x1 + 1.0 / x2)

    # 过散布检测：任一组样本方差显著大于均值即视为过散布
    over = any(r["var"] is not None and r["mean"] is not None
               and r["mean"] > 0 and r["var"] > 2.0 * r["mean"] for r in rows)
    switch_reason = None
    if over:
        # 以 Pearson 离散参数放大标准误，等价于负二项/准泊松的稳健方差
        phi = max(
            (r["var"] / r["mean"]) for r in rows
            if r["var"] is not None and r["mean"] not in (None, 0)
        )
        se *= math.sqrt(phi)
        switch_reason = (f"计数数据过散布（方差/均值 ≈ {phi:.2f} > 1），"
                         "泊松模型标准误已按准泊松稳健方差校正")
        method = "泊松率比（过散布校正，准泊松稳健方差）"
    else:
        method = "泊松率比（IRR）"

    z = log_irr / se if se else None
    try:
        from scipy import stats as _st
        p_val = float(2 * (1 - _st.norm.cdf(abs(z)))) if z is not None else None
    except Exception:
        p_val = None

    return {
        "endpoint_type": "count",
        "method": method,
        "groups": rows,
        "statistic_name": "Z",
        "statistic": float(z) if z is not None else None,
        "p_value": p_val,
        "irr": float(math.exp(log_irr)),
        "irr_ci": (float(math.exp(log_irr - 1.96 * se)),
                   float(math.exp(log_irr + 1.96 * se))),
        "effect_measure": "IRR",
        "significant": bool(p_val is not None and p_val < 0.05),
        "data_driven_switch": switch_reason,
    }


def analyze_correlation(df, x_col: str, y_col: str,
                        planned_family: str = "") -> Dict[str, Any]:
    """
    相关性终点：Pearson / Spearman 相关系数及其 95% 置信区间。

    ``planned_family`` 为 SAP 写定的方法族（pearson / spearman）；未写定时
    按正态性检验结果选择，并把这一「依数据选择」写入 ``data_driven_switch``。
    """
    import numpy as np
    import pandas as pd
    from scipy import stats

    sub = df[[x_col, y_col]].copy()
    for c in (x_col, y_col):
        sub[c] = pd.to_numeric(sub[c], errors="coerce")
    sub = sub.dropna()
    if len(sub) < 3:
        return {"error": "有效配对样本不足 3 例，无法估计相关系数"}

    x = sub[x_col].to_numpy(dtype=float)
    y = sub[y_col].to_numpy(dtype=float)

    switch_reason = None
    if planned_family in ("pearson", "spearman"):
        use = planned_family
    else:
        norm_ok = True
        for a in (x, y):
            if 3 <= len(a) <= 5000:
                try:
                    if stats.shapiro(a)[1] < 0.05:
                        norm_ok = False
                except Exception:
                    pass
        use = "pearson" if norm_ok else "spearman"
        if not norm_ok:
            switch_reason = ("Shapiro-Wilk 正态性检验 P < 0.05，"
                             "由 Pearson 相关改用 Spearman 秩相关")

    if use == "pearson":
        r, p = stats.pearsonr(x, y)
        method = "Pearson 相关分析"
    else:
        r, p = stats.spearmanr(x, y)
        method = "Spearman 秩相关分析"

    r = float(r)
    # Fisher z 变换求相关系数的 95% 置信区间
    ci = None
    n = len(sub)
    if n > 3 and abs(r) < 1:
        zr = 0.5 * math.log((1 + r) / (1 - r))
        se = 1.0 / math.sqrt(n - 3)
        lo, hi = zr - 1.96 * se, zr + 1.96 * se
        ci = (float(np.tanh(lo)), float(np.tanh(hi)))

    return {
        "endpoint_type": "correlation",
        "method": method,
        "groups": [{"group": f"{x_col} × {y_col}", "n": n,
                    "mean": float(np.mean(y))}],
        "x_column": x_col,
        "y_column": y_col,
        "statistic_name": "r" if use == "pearson" else "ρ",
        "statistic": r,
        "p_value": float(p),
        "r": r,
        "r_ci": ci,
        "effect_measure": "r",
        "significant": bool(p < 0.05),
        "data_driven_switch": switch_reason,
    }


def analyze_multi_group(df, group_col: str, ep_col: str,
                        groups: List[str],
                        planned_family: str = "") -> Dict[str, Any]:
    """
    多组（≥3 臂）连续终点：单因素方差分析 / Kruskal-Wallis。

    ``planned_family`` 为 SAP 写定的方法族（anova / kruskal）；未写定时按
    正态性与方差齐性选择，并把这一「依数据选择」写入 ``data_driven_switch``。
    与两组分支不同，本函数**不做 ``[:2]`` 截断**，全部组别一并纳入检验。
    """
    import numpy as np
    import pandas as pd
    from scipy import stats

    sub = df[[group_col, ep_col]].copy()
    sub[ep_col] = pd.to_numeric(sub[ep_col], errors="coerce")
    sub = sub.dropna()

    masks = group_mask_list(sub, group_col, groups)
    arrs, rows = [], []
    for g, mask in zip(groups, masks):
        v = sub.loc[mask, ep_col].to_numpy(dtype=float)
        arrs.append(v)
        rows.append({
            "group": g, "n": int(len(v)),
            "mean": float(np.mean(v)) if len(v) else None,
            "sd": float(np.std(v, ddof=1)) if len(v) > 1 else None,
            "median": float(np.median(v)) if len(v) else None,
            "q1": float(np.percentile(v, 25)) if len(v) else None,
            "q3": float(np.percentile(v, 75)) if len(v) else None,
        })

    if len(arrs) < 3:
        return {"error": "多组比较需要 3 组及以上，当前不足 3 组"}
    if any(len(a) < 2 for a in arrs):
        short = [r["group"] for r, a in zip(rows, arrs) if len(a) < 2]
        return {"error": f"以下组样本量不足 2 例，无法完成多组比较：{short}"}

    switch_reason = None
    if planned_family in ("anova", "kruskal"):
        use = planned_family
    else:
        norm_ok = True
        for a in arrs:
            if 3 <= len(a) <= 5000:
                try:
                    if stats.shapiro(a)[1] < 0.05:
                        norm_ok = False
                except Exception:
                    pass
        lev_p = None
        try:
            lev_p = float(stats.levene(*arrs)[1])
        except Exception:
            pass
        ok = norm_ok and (lev_p is None or lev_p >= 0.05)
        use = "anova" if ok else "kruskal"
        if not ok:
            switch_reason = ("正态性或方差齐性不满足"
                             + (f"（Levene P={lev_p:.4f}）" if lev_p is not None
                                else "")
                             + "，由单因素方差分析改用 Kruskal-Wallis 检验")

    if use == "anova":
        f, p = stats.f_oneway(*arrs)
        method = "单因素方差分析（ANOVA）"
        stat_name, stat_val = "F", float(f)
        # 效应量 η²：组间平方和 / 总平方和
        allv = np.concatenate(arrs)
        gm = float(np.mean(allv))
        ss_b = sum(len(a) * (float(np.mean(a)) - gm) ** 2 for a in arrs)
        ss_t = float(np.sum((allv - gm) ** 2))
        eff, eff_name = ((ss_b / ss_t) if ss_t else None), "η²"
    else:
        h, p = stats.kruskal(*arrs)
        method = "Kruskal-Wallis 检验"
        stat_name, stat_val = "H", float(h)
        n_all = sum(len(a) for a in arrs)
        k = len(arrs)
        # ε²：Kruskal-Wallis 的秩方差解释比例
        eff = ((float(h) - k + 1) / (n_all - k)) if n_all > k else None
        eff_name = "ε²"

    return {
        "endpoint_type": "multi_group",
        "method": method,
        "groups": rows,
        "n_groups": len(arrs),
        "statistic_name": stat_name,
        "statistic": stat_val,
        "p_value": float(p),
        "effect_size": eff,
        "effect_measure": eff_name,
        "significant": bool(p < 0.05),
        "data_driven_switch": switch_reason,
    }


# ============================================================
# 回归 / 加权类方法的公共准备
# ============================================================
# 二分类终点的「事件发生 / 达标」取值，与 analyze_binary 内的判定保持一致：
# 两处一旦漂移，同一份数据在卡方与 Logistic 下会得出不同的事件数。
_POSITIVE_VALUES = ("1", "1.0", "是", "y", "yes", "true", "达标", "应答", "有效")


def _is_positive(v) -> bool:
    """二分类终点取值是否代表「事件发生 / 达标」。"""
    return _norm(v) in _POSITIVE_VALUES


def _statsmodels():
    """
    惰性载入 statsmodels。

    is_available() 只要求 pandas 与 scipy，statsmodels 属于可选依赖。
    这里不抛栈也不静默换用别的检验：返回 None 由调用方给出明确错误，
    绝不能让「依赖没装」表现成「分析已完成」。
    """
    try:
        import statsmodels.api as sm
        return sm
    except Exception:
        return None


def _prep_frame(df, group_col: str, ep_col: str, groups: List[str],
                covariates: Optional[List[str]] = None,
                outcome: str = "continuous",
                extra_cols: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    把「分组列 + 终点列 + 协变量列」整理成回归可用的数据框。

    - 组别归属复用 ``group_mask_list``：只有匹配强度唯一最高的行才归入某组，
      组名互相包含（如「暴露组 / 非暴露组」）时不会互吞；
    - 组别按 ``groups`` 的顺序编码为 0,1,2…，第一个有样本的组恒为参照组；
    - 终点列按 ``outcome`` 处理：``binary`` 用 ``_is_positive`` 转 0/1，
      其余按 ``to_numeric`` 转连续量，转不成的记为缺失；
    - 协变量能转成数值的按连续变量入模，否则按类别变量做哑变量（丢首个水平）；
      取值单一、全空或水平过多的协变量剔除后写进 ``dropped_cov``，
      由调用方记入 ``method_deviation``，不静默丢弃。

    :param extra_cols: 额外必须齐全的列（如重复测量的时间列、分层因子列），
                       缺失值同样参与整行剔除。
    """
    import numpy as np
    import pandas as pd

    covariates = [c for c in (covariates or [])
                  if c in df.columns and c not in (group_col, ep_col)]
    extra_cols = [c for c in (extra_cols or []) if c in df.columns]
    keep = list(dict.fromkeys([group_col, ep_col] + covariates + extra_cols))
    sub = df[keep].copy()

    masks = group_mask_list(sub, group_col, groups)
    gidx = pd.Series(np.nan, index=sub.index, dtype=float)
    for i, mask in enumerate(masks):
        gidx[mask] = float(i)
    sub["__g"] = gidx

    if outcome == "binary":
        y = pd.Series([1.0 if _is_positive(v) else 0.0 for v in sub[ep_col]],
                      index=sub.index, dtype=float)
        y[sub[ep_col].isna()] = np.nan
        sub["__y"] = y
    else:
        sub["__y"] = pd.to_numeric(sub[ep_col], errors="coerce")

    cov_terms: List[tuple] = []
    dropped: List[str] = []
    for c in covariates:
        num = pd.to_numeric(sub[c], errors="coerce")
        # 半数以上能转成数值才当连续变量，避免把编码混乱的类别列误作数值
        if num.notna().sum() >= max(3, int(0.5 * len(sub))):
            if num.dropna().nunique() < 2:
                dropped.append(f"{c}（取值单一）")
                continue
            name = f"cov{len(cov_terms)}"
            sub[name] = num
            cov_terms.append((name, c))
            continue
        vals = sub[c].astype(str).where(sub[c].notna())
        levels = sorted({v for v in vals.dropna().tolist()})
        if len(levels) < 2:
            dropped.append(f"{c}（取值单一或全空）")
            continue
        if len(levels) > 10:
            dropped.append(f"{c}（{len(levels)} 个水平过多，未作为哑变量入模）")
            continue
        for lv in levels[1:]:
            name = f"cov{len(cov_terms)}"
            # 缺失行必须置 NaN 后整行剔除，不能当成参照水平的 0
            sub[name] = np.where(vals.isna(), np.nan,
                                 (vals == lv).astype(float))
            cov_terms.append((name, f"{c}={lv}"))

    need = ["__g", "__y"] + [n for n, _ in cov_terms] + extra_cols
    frame = sub.dropna(subset=need).copy()

    rows: List[Dict[str, Any]] = []
    for i, g in enumerate(groups):
        seg = frame[frame["__g"] == float(i)]
        n = int(len(seg))
        yv = seg["__y"].to_numpy(dtype=float)
        row: Dict[str, Any] = {"group": g, "n": n}
        if outcome == "binary":
            ev = int(yv.sum()) if n else 0
            row.update({"events": ev, "rate": (ev / n) if n else None})
        else:
            row.update({
                "mean": float(np.mean(yv)) if n else None,
                "sd": float(np.std(yv, ddof=1)) if n > 1 else None,
                "median": float(np.median(yv)) if n else None,
            })
        rows.append(row)

    return {
        "frame": frame,
        "cov_terms": cov_terms,
        "cov_labels": [lab for _, lab in cov_terms],
        "dropped_cov": dropped,
        "rows": rows,
        "used_idx": [i for i, r in enumerate(rows) if r["n"] > 0],
        "n_used": int(len(frame)),
    }


def _add_group_dummies(frame, groups: List[str],
                       used_idx: List[int]) -> List[tuple]:
    """组别哑变量，``used_idx[0]`` 为参照组。返回 [(列名, 对比标签)]。"""
    terms = []
    ref = groups[used_idx[0]]
    for i in used_idx[1:]:
        name = f"grp{i}"
        frame[name] = (frame["__g"] == float(i)).astype(float)
        terms.append((name, f"{groups[i]} vs {ref}"))
    return terms


def _wald_terms(res, x_terms: List[tuple],
                exp_transform: bool = False) -> List[Dict[str, Any]]:
    """
    从拟合结果逐项提取系数、标准误、Wald 统计量、P 值与 95% 置信区间。

    设计矩阵由 ``add_constant`` 前置常数项，因此参数下标从 1 开始对应
    ``x_terms``。``exp_transform`` 为真时同时给出 exp(β) 及其区间（OR / HR）。
    """
    import numpy as np

    params = np.asarray(res.params, dtype=float).ravel()
    bse = np.asarray(res.bse, dtype=float).ravel()
    pvals = np.asarray(res.pvalues, dtype=float).ravel()
    out = []
    for k, (_, lab) in enumerate(x_terms, start=1):
        if k >= len(params):
            break
        b, se, p = float(params[k]), float(bse[k]), float(pvals[k])
        lo, hi = b - 1.96 * se, b + 1.96 * se
        item: Dict[str, Any] = {
            "term": lab, "coef": b, "se": se,
            "stat": (b / se) if se else None,
            "p_value": p, "coef_ci": (lo, hi),
        }
        if exp_transform:
            item["exp_coef"] = float(math.exp(b))
            item["exp_ci"] = (float(math.exp(lo)), float(math.exp(hi)))
        out.append(item)
    return out


def _cov_suffix(cov_labels: List[str]) -> str:
    """方法名里的协变量说明。未纳入协变量时如实写明，不含糊。"""
    if not cov_labels:
        return "（未纳入协变量）"
    return "（校正协变量：" + "、".join(cov_labels) + "）"


def analyze_logistic(df, group_col: str, ep_col: str, groups: List[str],
                     covariates: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    二分类终点的 Logistic 回归：以第一个有样本的组为参照，
    报告各组的校正 OR 及其 95% 置信区间（Wald）。
    """
    sm = _statsmodels()
    if sm is None:
        return {"error": "Logistic 回归需要 statsmodels，当前环境未安装该依赖，"
                         "不能改用其他检验代替"}
    import numpy as np

    prep = _prep_frame(df, group_col, ep_col, groups, covariates,
                       outcome="binary")
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法拟合 Logistic 回归"}

    g_terms = _add_group_dummies(frame, groups, used)
    x_terms = g_terms + prep["cov_terms"]
    y = frame["__y"].to_numpy(dtype=float)
    if len(set(y.tolist())) < 2:
        return {"error": f"终点列「{ep_col}」在可分析样本中只有单一取值，"
                         "Logistic 回归无法估计"}

    X = sm.add_constant(
        frame[[n for n, _ in x_terms]].to_numpy(dtype=float),
        has_constant="add")
    try:
        res = sm.GLM(y, X, family=sm.families.Binomial()).fit()
    except Exception as exc:
        return {"error": f"Logistic 回归拟合失败：{exc}"}

    terms = _wald_terms(res, x_terms, exp_transform=True)
    if not terms:
        return {"error": "Logistic 回归未能给出组间效应估计"}
    main = terms[0]

    # 完全分离：某组事件数为 0 或全部发生时，OR 与其区间不可信，必须留痕
    warn = None
    for r in prep["rows"]:
        if r["n"] > 0 and r["events"] in (0, r["n"]):
            warn = (f"「{r['group']}」组事件数为 {r['events']}/{r['n']}，"
                    "存在完全分离，OR 及其置信区间不稳定，仅供参考")
            break

    return {
        "endpoint_type": "logistic",
        "method": FAMILY_LABELS["logistic"] + _cov_suffix(prep["cov_labels"]),
        "groups": prep["rows"],
        "reference_group": groups[used[0]],
        "covariates": prep["cov_labels"],
        "dropped_covariates": prep["dropped_cov"],
        "terms": terms,
        "n_used": prep["n_used"],
        "statistic_name": "Wald Z",
        "statistic": main["stat"],
        "p_value": main["p_value"],
        "or": main["exp_coef"],
        "or_ci": main["exp_ci"],
        "effect_measure": "OR",
        # 通用效应量字段：供森林图与报告渲染统一取用。
        # OR 为比值型，参照线在 1 且须用对数轴，否则置信区间在图上会失真
        "effect_value": main["exp_coef"],
        "effect_ci": main["exp_ci"],
        "effect_null": 1.0,
        "effect_log": True,
        "significant": bool(main["p_value"] < 0.05),
        "data_driven_switch": warn,
    }


def analyze_linreg(df, group_col: str, ep_col: str, groups: List[str],
                   covariates: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    连续终点的线性回归（OLS）：以第一个有样本的组为参照，
    报告组别回归系数 β（即校正后均差）及其 95% 置信区间。
    """
    sm = _statsmodels()
    if sm is None:
        return {"error": "线性回归需要 statsmodels，当前环境未安装该依赖，"
                         "不能改用其他检验代替"}
    import numpy as np

    prep = _prep_frame(df, group_col, ep_col, groups, covariates,
                       outcome="continuous")
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法拟合线性回归"}

    g_terms = _add_group_dummies(frame, groups, used)
    x_terms = g_terms + prep["cov_terms"]
    y = frame["__y"].to_numpy(dtype=float)
    if len(y) <= len(x_terms) + 1:
        return {"error": f"有效样本 {len(y)} 例少于模型参数个数，线性回归无法估计"}

    X = sm.add_constant(
        frame[[n for n, _ in x_terms]].to_numpy(dtype=float),
        has_constant="add")
    try:
        res = sm.OLS(y, X).fit()
    except Exception as exc:
        return {"error": f"线性回归拟合失败：{exc}"}

    terms = _wald_terms(res, x_terms)
    if not terms:
        return {"error": "线性回归未能给出组间效应估计"}
    main = terms[0]

    return {
        "endpoint_type": "linreg",
        "method": FAMILY_LABELS["linreg"] + _cov_suffix(prep["cov_labels"]),
        "groups": prep["rows"],
        "reference_group": groups[used[0]],
        "covariates": prep["cov_labels"],
        "dropped_covariates": prep["dropped_cov"],
        "terms": terms,
        "n_used": prep["n_used"],
        "r_squared": float(res.rsquared),
        "statistic_name": "t",
        "statistic": main["stat"],
        "p_value": main["p_value"],
        "beta": main["coef"],
        "beta_ci": main["coef_ci"],
        "mean_diff": main["coef"],
        "mean_diff_ci": main["coef_ci"],
        "effect_measure": "β（校正后均差）",
        # 通用效应量字段：均差为差值型，参照线在 0，不取对数轴
        "effect_value": main["coef"],
        "effect_ci": main["coef_ci"],
        "effect_null": 0.0,
        "effect_log": False,
        "significant": bool(main["p_value"] < 0.05),
        "data_driven_switch": None,
    }


def analyze_ancova(df, group_col: str, ep_col: str, groups: List[str],
                   covariates: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    连续终点的协方差分析（ANCOVA）：组别为固定效应、基线量为协变量，
    报告组别整体 F 检验与各组相对参照组的校正后均差。

    数据中定位不到任何可用协变量时不伪装成 ANCOVA：结果照常给出，
    但在 ``data_driven_switch`` 中写明本次等价于不含协变量的组间比较。
    """
    sm = _statsmodels()
    if sm is None:
        return {"error": "协方差分析需要 statsmodels，当前环境未安装该依赖，"
                         "不能改用其他检验代替"}
    import numpy as np

    prep = _prep_frame(df, group_col, ep_col, groups, covariates,
                       outcome="continuous")
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法完成协方差分析"}

    g_terms = _add_group_dummies(frame, groups, used)
    x_terms = g_terms + prep["cov_terms"]
    y = frame["__y"].to_numpy(dtype=float)
    if len(y) <= len(x_terms) + 1:
        return {"error": f"有效样本 {len(y)} 例少于模型参数个数，协方差分析无法估计"}

    X = sm.add_constant(
        frame[[n for n, _ in x_terms]].to_numpy(dtype=float),
        has_constant="add")
    try:
        res = sm.OLS(y, X).fit()
    except Exception as exc:
        return {"error": f"协方差分析拟合失败：{exc}"}

    terms = _wald_terms(res, x_terms)
    if not terms:
        return {"error": "协方差分析未能给出组间效应估计"}

    # 组别整体效应：对所有组别哑变量系数同时为 0 做 F 检验
    f_val = f_p = None
    try:
        names = [n for n, _ in x_terms]
        R = np.zeros((len(g_terms), len(names) + 1))
        for r, (name, _) in enumerate(g_terms):
            R[r, names.index(name) + 1] = 1.0
        ft = res.f_test(R)
        f_val = float(np.squeeze(np.asarray(ft.fvalue)))
        f_p = float(np.squeeze(np.asarray(ft.pvalue)))
    except Exception as exc:
        logger.warning("ANCOVA 组别整体 F 检验失败: %s", exc)

    main = terms[0]
    switch_reason = None
    if not prep["cov_labels"]:
        switch_reason = ("SAP 预设协方差分析，但数据中未定位到可用的基线协变量，"
                         "本次为不含协变量的组间比较（等价于方差分析），"
                         "校正效应的解释须谨慎")

    p_main = f_p if f_p is not None else main["p_value"]
    return {
        "endpoint_type": "ancova",
        "method": FAMILY_LABELS["ancova"] + _cov_suffix(prep["cov_labels"]),
        "groups": prep["rows"],
        "n_groups": len(used),
        "reference_group": groups[used[0]],
        "covariates": prep["cov_labels"],
        "dropped_covariates": prep["dropped_cov"],
        "terms": terms,
        "n_used": prep["n_used"],
        "r_squared": float(res.rsquared),
        "statistic_name": "F（组别整体）" if f_val is not None else "t",
        "statistic": f_val if f_val is not None else main["stat"],
        "p_value": p_main,
        "adj_mean_diff": main["coef"],
        "adj_mean_diff_ci": main["coef_ci"],
        "effect_measure": "校正后均差",
        # 通用效应量字段：校正后均差为差值型，参照线在 0，不取对数轴
        "effect_value": main["coef"],
        "effect_ci": main["coef_ci"],
        "effect_null": 0.0,
        "effect_log": False,
        "significant": bool(p_main is not None and p_main < 0.05),
        "data_driven_switch": switch_reason,
    }


def analyze_cmh(df, group_col: str, ep_col: str, groups: List[str],
                strata_col: Optional[str] = None) -> Dict[str, Any]:
    """
    二分类终点的 CMH（Cochran-Mantel-Haenszel）分层卡方检验。

    自实现 Mantel-Haenszel 统计量与合并 OR（方差用 Robins-Breslow-Greenland
    公式），只依赖 numpy 与 scipy，不需要 statsmodels。

    - 表中第一组为参照组，合并 OR 的方向为「第二组 vs 第一组」；
    - 某层的行合计或列合计为 0 时该层不提供信息，剔除后写入
      ``dropped_strata``，不静默并入其它层；
    - 未指定分层因子时不假装已分层：按单层计算并在
      ``data_driven_switch`` 中写明本次未做分层校正。
    """
    import numpy as np

    extra = [strata_col] if (strata_col and strata_col in df.columns) else []
    prep = _prep_frame(df, group_col, ep_col, groups, None,
                       outcome="binary", extra_cols=extra)
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法完成 CMH 分层卡方检验"}

    i_ref, i_exp = used[0], used[1]
    notes: List[str] = []
    if len(used) > 2:
        notes.append("CMH 检验为两组对比，本次仅纳入「"
                     f"{groups[i_ref]}」与「{groups[i_exp]}」两组")

    if extra:
        raw = frame[strata_col]
        levels = sorted({_norm(v) for v in raw.tolist() if _norm(v)})
        if len(levels) < 2:
            notes.append(f"分层因子「{strata_col}」在可分析样本中只有 "
                         f"{len(levels)} 个水平，本次等价于未分层的合并分析")
            layers = [("全体", frame)]
        elif len(levels) > 20:
            notes.append(f"分层因子「{strata_col}」有 {len(levels)} 个水平，"
                         "分层过细会使各层期望频数过低，本次按未分层处理")
            layers = [("全体", frame)]
        else:
            layers = [(lv, frame[raw.map(_norm) == lv]) for lv in levels]
    else:
        notes.append("SAP 预设 CMH 分层卡方检验，但数据中未定位到分层因子列，"
                     "本次为未分层的 Mantel-Haenszel 合并分析，"
                     "分层校正效应无法体现")
        layers = [("全体", frame)]

    strata: List[Dict[str, Any]] = []
    dropped_strata: List[str] = []
    sum_a = sum_ea = sum_va = 0.0
    sR = sS = 0.0
    sPR = sPSQR = sQS = 0.0
    for name, seg in layers:
        e = seg[seg["__g"] == float(i_exp)]
        r = seg[seg["__g"] == float(i_ref)]
        a = float(e["__y"].sum())
        b = float(len(e) - a)
        c = float(r["__y"].sum())
        d = float(len(r) - c)
        n = a + b + c + d
        if n <= 1 or (a + b) == 0 or (c + d) == 0 \
                or (a + c) == 0 or (b + d) == 0:
            dropped_strata.append(f"{name}（该层缺少对比信息，n={int(n)}）")
            continue
        sum_a += a
        sum_ea += (a + b) * (a + c) / n
        sum_va += (a + b) * (c + d) * (a + c) * (b + d) / (n * n * (n - 1.0))
        R, S = a * d / n, b * c / n
        P, Q = (a + d) / n, (b + c) / n
        sR += R
        sS += S
        sPR += P * R
        sPSQR += P * S + Q * R
        sQS += Q * S
        strata.append({
            "stratum": name,
            "n": int(n),
            "exposed_events": int(a), "exposed_n": int(a + b),
            "reference_events": int(c), "reference_n": int(c + d),
            "or": (a * d / (b * c)) if (b * c) > 0 else None,
        })

    if not strata:
        return {"error": "各层均缺少可对比的事件/非事件信息，"
                         "CMH 分层卡方检验无法计算"}

    chi2 = ((sum_a - sum_ea) ** 2 / sum_va) if sum_va > 0 else None
    p_val = None
    if chi2 is not None:
        try:
            from scipy import stats as _st
            p_val = float(_st.chi2.sf(chi2, 1))
        except Exception as exc:
            logger.warning("CMH P 值计算失败: %s", exc)

    or_mh = or_ci = None
    if sR > 0 and sS > 0:
        or_mh = sR / sS
        var_ln = (sPR / (2.0 * sR * sR) + sPSQR / (2.0 * sR * sS)
                  + sQS / (2.0 * sS * sS))
        if var_ln > 0:
            se = math.sqrt(var_ln)
            or_ci = (float(or_mh * math.exp(-1.96 * se)),
                     float(or_mh * math.exp(1.96 * se)))

    # 各层 OR 分处 1 的两侧时，合并 OR 掩盖了效应修饰，必须提示而非直接下结论
    layer_ors = [s["or"] for s in strata if s["or"] is not None]
    if len(layer_ors) > 1 and min(layer_ors) < 0.80 and max(layer_ors) > 1.25:
        notes.append(f"各层 OR 介于 {min(layer_ors):.2f}~{max(layer_ors):.2f}，"
                     "分处无效线两侧，提示可能存在效应修饰，"
                     "合并 OR 的解释须谨慎")
    if dropped_strata:
        notes.append("以下层未纳入合并：" + "、".join(dropped_strata))

    suffix = (f"（分层因子：{strata_col}）"
              if extra and len(strata) > 1 else "（未分层）")
    return {
        "endpoint_type": "cmh",
        "method": FAMILY_LABELS["cmh"] + suffix,
        "groups": [prep["rows"][i_ref], prep["rows"][i_exp]],
        "reference_group": groups[i_ref],
        "strata_column": strata_col if extra else None,
        "strata": strata,
        "dropped_strata": dropped_strata,
        "n_used": int(sum(s["n"] for s in strata)),
        "statistic_name": "Mantel-Haenszel χ²",
        "statistic": chi2,
        "p_value": p_val,
        "or": or_mh,
        "or_ci": or_ci,
        "effect_measure": "合并 OR",
        "effect_value": or_mh,
        "effect_ci": or_ci,
        "effect_null": 1.0,
        "effect_log": True,
        "significant": bool(p_val is not None and p_val < 0.05),
        "data_driven_switch": "；".join(notes) if notes else None,
    }


def analyze_mmrm(df, group_col: str, ep_col: str, groups: List[str],
                 time_col: str, subject_col: str,
                 covariates: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    重复测量数据的混合效应模型：固定效应为组别、访视、组别×访视与基线协变量，
    随机效应为受试者截距，主要报告末次访视的组间校正均差。

    实现说明（必须如实告知，不能含糊）：本函数用受试者随机截距近似 MMRM，
    等价于复合对称协方差结构，而非 SAS 中常用的无结构协方差 MMRM，
    因此差异估计的标准误可能偏乐观。该说明会写入 ``data_driven_switch``。
    """
    sm = _statsmodels()
    if sm is None:
        return {"error": "重复测量混合效应模型需要 statsmodels，"
                         "当前环境未安装该依赖，不能改用其他检验代替"}
    import numpy as np
    import pandas as pd

    if not time_col or time_col not in df.columns:
        return {"error": "未能定位重复测量的访视/时间点列，"
                         "无法拟合重复测量混合效应模型"}
    if not subject_col or subject_col not in df.columns:
        return {"error": "未能定位受试者编号列，无法界定重复测量的个体，"
                         "不能拟合混合效应模型"}

    prep = _prep_frame(df, group_col, ep_col, groups, covariates,
                       outcome="continuous",
                       extra_cols=[time_col, subject_col])
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法完成重复测量混合效应分析"}

    subj = frame[subject_col].astype(str)
    n_subj = int(subj.nunique())
    if n_subj < 3:
        return {"error": f"可分析受试者仅 {n_subj} 例，重复测量模型无法估计"}
    if n_subj >= len(frame):
        return {"error": f"每名受试者仅 1 条记录（{n_subj} 例 / "
                         f"{len(frame)} 行），数据不构成重复测量，"
                         "不能拟合混合效应模型"}

    notes: List[str] = ["本次以受试者随机截距近似 MMRM（复合对称协方差），"
                        "非无结构协方差模型，标准误可能偏小"]

    # 访视变量：水平不多时按分类处理，水平很多且可转数值时按线性时间处理
    t_num = pd.to_numeric(frame[time_col], errors="coerce")
    t_terms: List[tuple] = []
    if t_num.notna().all() and t_num.nunique() > 8:
        frame["__t"] = t_num.astype(float)
        t_terms.append(("__t", f"{time_col}（线性）"))
        t_levels: List[str] = []
        notes.append(f"访视列「{time_col}」有 {int(t_num.nunique())} 个取值，"
                     "按连续时间的线性趋势建模")
    else:
        raw_t = frame[time_col].map(_norm)
        uniq = [v for v in raw_t.unique().tolist() if v]
        try:
            t_levels = [str(v) for v in sorted(uniq, key=lambda s: float(s))]
        except Exception:
            t_levels = sorted(uniq)
        if len(t_levels) < 2:
            return {"error": f"访视列「{time_col}」只有 {len(t_levels)} 个时间点，"
                             "不构成重复测量"}
        for k, lv in enumerate(t_levels[1:], start=1):
            name = f"t{k}"
            frame[name] = (raw_t == lv).astype(float)
            t_terms.append((name, f"{time_col}={lv}"))

    g_terms = _add_group_dummies(frame, groups, used)
    it_terms: List[tuple] = []
    for gn, glab in g_terms:
        for tn, tlab in t_terms:
            name = f"x_{gn}_{tn}"
            frame[name] = frame[gn] * frame[tn]
            it_terms.append((name, f"{glab} × {tlab}"))

    x_terms = g_terms + t_terms + it_terms + prep["cov_terms"]
    y = frame["__y"].to_numpy(dtype=float)
    if len(y) <= len(x_terms) + 2:
        return {"error": f"有效记录 {len(y)} 条少于模型参数个数，"
                         "重复测量混合效应模型无法估计"}

    X = sm.add_constant(
        frame[[n for n, _ in x_terms]].to_numpy(dtype=float),
        has_constant="add")
    try:
        res = sm.MixedLM(y, X, groups=subj.to_numpy()).fit()
    except Exception as exc:
        return {"error": f"重复测量混合效应模型拟合失败：{exc}"}

    terms = _wald_terms(res, x_terms)
    if not terms:
        return {"error": "重复测量混合效应模型未能给出组间效应估计"}

    # 末次访视的组间差异 = 组别主效应 + 该组在末次访视上的交互效应
    main_g = g_terms[0][0]
    last_t = t_terms[-1][0] if t_terms else None
    inter = f"x_{main_g}_{last_t}" if last_t else None
    names = [n for n, _ in x_terms]
    est = se = z = p_last = None
    lo = hi = None
    try:
        params = np.asarray(res.params, dtype=float).ravel()
        cov = np.asarray(res.cov_params(), dtype=float)
        L = np.zeros(len(params))
        L[names.index(main_g) + 1] = 1.0
        if inter and inter in names:
            L[names.index(inter) + 1] = 1.0
        est = float(L @ params)
        var = float(L @ cov @ L)
        if var > 0:
            se = math.sqrt(var)
            z = est / se
            lo, hi = est - 1.96 * se, est + 1.96 * se
            try:
                from scipy import stats as _st
                p_last = float(2.0 * _st.norm.sf(abs(z)))
            except Exception as exc:
                logger.warning("MMRM 末次访视 P 值计算失败: %s", exc)
    except Exception as exc:
        logger.warning("MMRM 末次访视对比构造失败: %s", exc)

    if est is None:
        main = terms[0]
        est, lo, hi = main["coef"], main["coef_ci"][0], main["coef_ci"][1]
        z, p_last = main["stat"], main["p_value"]
        notes.append("末次访视线性组合构造失败，改报组别主效应")

    label_time = (t_levels[-1] if t_terms and t_levels else "末次")
    return {
        "endpoint_type": "mmrm",
        "method": FAMILY_LABELS["mmrm"] + _cov_suffix(prep["cov_labels"]),
        "groups": prep["rows"],
        "n_groups": len(used),
        "reference_group": groups[used[0]],
        "time_column": time_col,
        "subject_column": subject_col,
        "time_points": t_levels,
        "n_subjects": n_subj,
        "n_records": int(len(frame)),
        "covariates": prep["cov_labels"],
        "dropped_covariates": prep["dropped_cov"],
        "terms": terms,
        "n_used": prep["n_used"],
        "statistic_name": f"Wald Z（{label_time}）",
        "statistic": z,
        "p_value": p_last,
        "adj_mean_diff": est,
        "adj_mean_diff_ci": (lo, hi) if lo is not None else None,
        "mean_diff": est,
        "mean_diff_ci": (lo, hi) if lo is not None else None,
        "effect_measure": f"{label_time}校正后均差",
        "effect_value": est,
        "effect_ci": (lo, hi) if lo is not None else None,
        "effect_null": 0.0,
        "effect_log": False,
        "significant": bool(p_last is not None and p_last < 0.05),
        "data_driven_switch": "；".join(notes),
    }


def _summary_row(group: str, yv, outcome: str, weights=None) -> Dict[str, Any]:
    """按终点类型汇总一组的描述统计；给出 weights 时按加权口径汇总。"""
    import numpy as np

    yv = np.asarray(yv, dtype=float)
    n = int(len(yv))
    row: Dict[str, Any] = {"group": group, "n": n}
    if weights is not None and n:
        w = np.asarray(weights, dtype=float)
        sw = float(w.sum())
        row["weighted_n"] = round(sw, 1)
        if outcome == "binary":
            ev = float((w * yv).sum())
            row["events"] = round(ev, 1)
            row["rate"] = (ev / sw) if sw > 0 else None
        else:
            m = float((w * yv).sum() / sw) if sw > 0 else None
            row["mean"] = m
            if m is not None and sw > 0 and n > 1:
                var = float((w * (yv - m) ** 2).sum() / sw)
                row["sd"] = var ** 0.5 if var > 0 else None
            else:
                row["sd"] = None
            row["median"] = float(np.median(yv))
        return row
    if outcome == "binary":
        ev = int(yv.sum()) if n else 0
        row.update({"events": ev, "rate": (ev / n) if n else None})
    else:
        row.update({
            "mean": float(np.mean(yv)) if n else None,
            "sd": float(np.std(yv, ddof=1)) if n > 1 else None,
            "median": float(np.median(yv)) if n else None,
        })
    return row


def _smd(x1, x0, w1=None, w0=None) -> Optional[float]:
    """
    标准化均差（standardized mean difference）。

    习惯上以 |SMD| < 0.1 作为组间均衡的判断界值；样本不足或方差为 0 时
    返回 None，由调用方如实标注为无法计算，不能用 0 冒充「已均衡」。
    """
    import numpy as np

    x1 = np.asarray(x1, dtype=float)
    x0 = np.asarray(x0, dtype=float)
    if len(x1) < 2 or len(x0) < 2:
        return None
    if w1 is None or w0 is None:
        m1, m0 = float(x1.mean()), float(x0.mean())
        v1, v0 = float(x1.var(ddof=1)), float(x0.var(ddof=1))
    else:
        w1 = np.asarray(w1, dtype=float)
        w0 = np.asarray(w0, dtype=float)
        s1, s0 = float(w1.sum()), float(w0.sum())
        if s1 <= 0 or s0 <= 0:
            return None
        m1 = float((w1 * x1).sum() / s1)
        m0 = float((w0 * x0).sum() / s0)
        v1 = float((w1 * (x1 - m1) ** 2).sum() / s1)
        v0 = float((w0 * (x0 - m0) ** 2).sum() / s0)
    pooled = ((v1 + v0) / 2.0) ** 0.5
    if not pooled or pooled <= 0:
        return None
    return float((m1 - m0) / pooled)


def _resolve_outcome(df, ep_col: str, ep_type: Optional[str],
                     notes: List[str]) -> str:
    """
    确定终点按二分类还是连续量处理。

    优先采用统计分析计划中写定的终点类型；计划未写明时才按数据实际取值判定，
    并把这一判定写入 notes，由调用方记入分析方法偏离说明。
    """
    if ep_type in ("binary", "continuous"):
        return ep_type
    guess = "binary" if _is_binary_like(df, ep_col) else "continuous"
    notes.append(
        f"统计分析计划未写明终点「{ep_col}」的数据类型，本次按数据实际取值"
        f"判定为{'二分类' if guess == 'binary' else '连续'}终点")
    return guess


def _ps_fit(sm, frame, cov_names: List[str], treat):
    """用 Logistic 回归估计倾向性评分，返回 (ps 数组, 拟合结果) 或 (None, 错误信息)。"""
    import numpy as np

    X = sm.add_constant(frame[cov_names].to_numpy(dtype=float),
                        has_constant="add")
    try:
        res = sm.GLM(treat, X, family=sm.families.Binomial()).fit()
        ps = np.asarray(res.predict(X), dtype=float)
    except Exception as exc:
        return None, f"倾向性评分模型拟合失败：{exc}"
    if not np.all(np.isfinite(ps)):
        return None, "倾向性评分含非有限值，无法继续匹配或加权"
    # 数值兜底：评分贴到 0/1 时 logit 会溢出，截到可计算范围
    ps = np.clip(ps, 1e-6, 1.0 - 1e-6)
    return ps, None


def analyze_psm(df, group_col: str, ep_col: str, groups: List[str],
                covariates: Optional[List[str]] = None,
                ep_type: Optional[str] = None) -> Dict[str, Any]:
    """
    倾向性评分匹配（PSM）：Logistic 回归估计倾向性评分，按 logit(PS) 做
    1:1 最近邻卡钳匹配（无放回，卡钳 = 0.2 × logit(PS) 的标准差），
    再在匹配人群中做配对比较（连续终点配对 t 检验，二分类终点 McNemar 检验）。

    必须如实披露的三件事，均写入 ``data_driven_switch``：
    1. 匹配损失了多少例、匹配人群与全分析集不同，外推须谨慎；
    2. 匹配后仍未均衡（|SMD| ≥ 0.1）的协变量；
    3. 协变量被剔除或终点类型系按数据判定的情况。
    """
    sm = _statsmodels()
    if sm is None:
        return {"error": "倾向性评分匹配需要 statsmodels，当前环境未安装该依赖，"
                         "不能改用未匹配的直接比较代替"}
    import numpy as np

    notes: List[str] = []
    outcome = _resolve_outcome(df, ep_col, ep_type, notes)
    prep = _prep_frame(df, group_col, ep_col, groups, covariates,
                       outcome=outcome)
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法做倾向性评分匹配"}
    if not prep["cov_terms"]:
        return {"error": "倾向性评分匹配至少需要 1 个可用协变量，当前未能定位到"
                         "任何基线协变量列，不能用未匹配的直接比较冒充匹配结果"}
    if len(used) > 2:
        notes.append(f"倾向性评分匹配为两组对比，本次仅纳入「{groups[used[0]]}」与"
                     f"「{groups[used[1]]}」两组，其余组别未参与本次分析")
    i_ref, i_exp = used[0], used[1]

    cov_names = [n for n, _ in prep["cov_terms"]]
    cov_labels = prep["cov_labels"]
    sub = frame[frame["__g"].isin([float(i_ref), float(i_exp)])].reset_index(
        drop=True)
    treat = (sub["__g"] == float(i_exp)).to_numpy(dtype=float)
    if treat.sum() < 3 or (len(treat) - treat.sum()) < 3:
        return {"error": f"两组可分析样本过少（暴露组 {int(treat.sum())} 例 / "
                         f"对照组 {int(len(treat) - treat.sum())} 例），无法匹配"}

    ps, err = _ps_fit(sm, sub, cov_names, treat)
    if ps is None:
        return {"error": err}

    lp = np.log(ps / (1.0 - ps))
    caliper = 0.2 * float(np.std(lp, ddof=1)) if len(lp) > 1 else 0.0
    if not caliper or caliper <= 0:
        return {"error": "倾向性评分在两组间几乎没有变异，卡钳无法确定，"
                         "提示协变量对分组无区分度，不适合做匹配"}

    t_idx = np.where(treat == 1.0)[0]
    c_idx = np.where(treat == 0.0)[0]
    # 按倾向性评分从高到低依次为暴露组个体寻找对照，保证结果可复现
    order = t_idx[np.argsort(-ps[t_idx], kind="stable")]
    taken = np.zeros(len(treat), dtype=bool)
    pairs: List[tuple] = []
    for i in order:
        cand = c_idx[~taken[c_idx]]
        if len(cand) == 0:
            break
        dist = np.abs(lp[cand] - lp[i])
        k = int(np.argmin(dist))
        if float(dist[k]) <= caliper:
            taken[cand[k]] = True
            pairs.append((int(i), int(cand[k])))
    if len(pairs) < 5:
        return {"error": f"卡钳 {caliper:.3f} 内仅匹配到 {len(pairs)} 对，"
                         "有效配对过少，无法给出可解释的匹配后比较结果"}

    ei = np.array([p[0] for p in pairs], dtype=int)
    ri = np.array([p[1] for p in pairs], dtype=int)
    y = sub["__y"].to_numpy(dtype=float)
    y_e, y_r = y[ei], y[ri]

    # 匹配前后的协变量均衡性
    balance: List[Dict[str, Any]] = []
    unbalanced: List[str] = []
    for name, label in prep["cov_terms"]:
        col = sub[name].to_numpy(dtype=float)
        before = _smd(col[t_idx], col[c_idx])
        after = _smd(col[ei], col[ri])
        balance.append({"covariate": label, "smd_before": before,
                        "smd_after": after})
        if after is not None and abs(after) >= 0.1:
            unbalanced.append(f"{label}（SMD={after:.2f}）")

    n_before = int(len(sub))
    n_after = int(2 * len(pairs))
    notes.append(
        f"匹配后 {n_after} 例（{len(pairs)} 对）进入分析，两组原 {n_before} 例中"
        f"有 {n_before - n_after} 例未匹配上而被排除（卡钳 {caliper:.3f}，"
        "按 logit 倾向性评分 1:1 无放回最近邻匹配）；匹配人群与全分析集不同，"
        "结论外推须谨慎")
    if unbalanced:
        notes.append("匹配后以下协变量标准化均差仍不小于 0.1："
                     + "、".join(unbalanced) + "，组间基线未完全均衡，"
                     "效应估计可能残留混杂")
    if prep["dropped_cov"]:
        notes.append("以下协变量未纳入倾向性评分模型："
                     + "、".join(prep["dropped_cov"]))

    stat_name = ""
    stat_val: Optional[float] = None
    p_val: Optional[float] = None
    est: Optional[float] = None
    ci: Optional[tuple] = None
    extra: Dict[str, Any] = {}
    try:
        from scipy import stats as _st
    except Exception:
        return {"error": "配对比较需要 scipy，当前环境不可用"}

    if outcome == "binary":
        b = int(np.sum((y_e == 1.0) & (y_r == 0.0)))
        c = int(np.sum((y_e == 0.0) & (y_r == 1.0)))
        npair = len(pairs)
        stat_name = "McNemar χ²"
        if b + c == 0:
            stat_val, p_val = 0.0, 1.0
            notes.append("所有配对的结局完全一致，McNemar 检验无可用的不一致配对，"
                         "P 值按 1.0 报告")
        else:
            stat_val = float((abs(b - c) - 1.0) ** 2 / (b + c))
            p_val = float(_st.chi2.sf(stat_val, 1))
        est = float((b - c) / npair)
        inner = (b + c) - (b - c) ** 2 / npair
        if inner >= 0:
            se = float(inner ** 0.5 / npair)
            ci = (est - 1.96 * se, est + 1.96 * se)
        extra = {
            "rate_diff": est,
            "rate_diff_ci": ci,
            "discordant_pairs": {"exposed_only": b, "reference_only": c},
            "or": (float(b / c) if c > 0 else None),
        }
        effect_measure = "匹配后率差"
    else:
        d = y_e - y_r
        npair = len(d)
        est = float(np.mean(d))
        sd = float(np.std(d, ddof=1)) if npair > 1 else 0.0
        stat_name = "配对 t"
        if sd > 0:
            se = sd / (npair ** 0.5)
            stat_val = float(est / se)
            p_val = float(2.0 * _st.t.sf(abs(stat_val), npair - 1))
            tc = float(_st.t.ppf(0.975, npair - 1))
            ci = (est - tc * se, est + tc * se)
        else:
            notes.append("配对差值方差为 0，配对 t 检验无法给出 P 值")
        extra = {"mean_diff": est, "mean_diff_ci": ci}
        effect_measure = "匹配后均差"

    return {
        "endpoint_type": "psm",
        "method": FAMILY_LABELS["psm"] + _cov_suffix(cov_labels),
        "groups": [
            _summary_row(groups[i_ref], y_r, outcome),
            _summary_row(groups[i_exp], y_e, outcome),
        ],
        "reference_group": groups[i_ref],
        "outcome_kind": outcome,
        "covariates": cov_labels,
        "dropped_covariates": prep["dropped_cov"],
        "balance": balance,
        "caliper": caliper,
        "matched_pairs": len(pairs),
        "n_before_matching": n_before,
        "n_after_matching": n_after,
        "n_unmatched": n_before - n_after,
        "n_used": n_after,
        "statistic_name": stat_name,
        "statistic": stat_val,
        "p_value": p_val,
        "effect_measure": effect_measure,
        "effect_value": est,
        "effect_ci": ci,
        "effect_null": 0.0,
        "effect_log": False,
        "significant": bool(p_val is not None and p_val < 0.05),
        "data_driven_switch": "；".join(notes) if notes else None,
        **extra,
    }


def analyze_iptw(df, group_col: str, ep_col: str, groups: List[str],
                 covariates: Optional[List[str]] = None,
                 ep_type: Optional[str] = None) -> Dict[str, Any]:
    """
    逆概率加权（IPTW）：Logistic 回归估计倾向性评分，构造稳定化权重
    （暴露组 p/PS，对照组 (1-p)/(1-PS)），在 1% / 99% 分位处截尾，
    再拟合仅含处理变量的加权边际结构模型
    （二分类终点加权 Logistic → OR；连续终点加权最小二乘 → 均差）。

    必须如实披露：权重截尾例数、有效样本量（ESS）、极端权重、
    加权后仍未均衡的协变量，以及标准误是否做了稳健校正。
    """
    sm = _statsmodels()
    if sm is None:
        return {"error": "逆概率加权需要 statsmodels，当前环境未安装该依赖，"
                         "不能改用未加权的直接比较代替"}
    import numpy as np

    notes: List[str] = []
    outcome = _resolve_outcome(df, ep_col, ep_type, notes)
    prep = _prep_frame(df, group_col, ep_col, groups, covariates,
                       outcome=outcome)
    frame, used = prep["frame"], prep["used_idx"]
    if len(used) < 2:
        return {"error": "可归组样本不足两组，无法做逆概率加权"}
    if not prep["cov_terms"]:
        return {"error": "逆概率加权至少需要 1 个可用协变量，当前未能定位到"
                         "任何基线协变量列，不能用未加权的直接比较冒充加权结果"}
    if len(used) > 2:
        notes.append(f"本次逆概率加权按两组处理，仅纳入「{groups[used[0]]}」与"
                     f"「{groups[used[1]]}」两组；多组处理需多项 Logistic 模型，"
                     "本模块尚未实现")
    i_ref, i_exp = used[0], used[1]

    cov_names = [n for n, _ in prep["cov_terms"]]
    cov_labels = prep["cov_labels"]
    sub = frame[frame["__g"].isin([float(i_ref), float(i_exp)])].reset_index(
        drop=True)
    treat = (sub["__g"] == float(i_exp)).to_numpy(dtype=float)
    n_e = int(treat.sum())
    n_r = int(len(treat) - n_e)
    if n_e < 3 or n_r < 3:
        return {"error": f"两组可分析样本过少（暴露组 {n_e} 例 / 对照组 {n_r} 例），"
                         "无法做逆概率加权"}

    ps, err = _ps_fit(sm, sub, cov_names, treat)
    if ps is None:
        return {"error": err}

    p_marginal = float(treat.mean())
    w = np.where(treat == 1.0, p_marginal / ps,
                 (1.0 - p_marginal) / (1.0 - ps)).astype(float)
    w_max_raw = float(np.max(w))
    lo_q, hi_q = np.percentile(w, [1.0, 99.0])
    n_trunc = int(np.sum((w < lo_q) | (w > hi_q)))
    w = np.clip(w, lo_q, hi_q)
    if not np.all(np.isfinite(w)) or float(w.sum()) <= 0:
        return {"error": "逆概率权重含非有限值或全为 0，无法拟合加权模型"}

    ess = float(w.sum() ** 2 / np.sum(w ** 2))
    notes.append(
        f"权重在 1%/99% 分位（{lo_q:.3f}~{hi_q:.3f}）处截尾，共 {n_trunc} 例的"
        f"权重被截断；加权后有效样本量 ESS≈{ess:.1f}（实际 {len(w)} 例）")
    if w_max_raw > 10.0:
        notes.append(f"截尾前最大权重为 {w_max_raw:.1f}，存在极端权重，"
                     "提示部分个体的倾向性评分接近 0 或 1，效应估计不稳定")

    # 加权前后的协变量均衡性
    ti = np.where(treat == 1.0)[0]
    ri = np.where(treat == 0.0)[0]
    balance: List[Dict[str, Any]] = []
    unbalanced: List[str] = []
    for name, label in prep["cov_terms"]:
        col = sub[name].to_numpy(dtype=float)
        before = _smd(col[ti], col[ri])
        after = _smd(col[ti], col[ri], w[ti], w[ri])
        balance.append({"covariate": label, "smd_before": before,
                        "smd_after": after})
        if after is not None and abs(after) >= 0.1:
            unbalanced.append(f"{label}（加权 SMD={after:.2f}）")
    if unbalanced:
        notes.append("加权后以下协变量标准化均差仍不小于 0.1："
                     + "、".join(unbalanced) + "，加权未使组间基线充分均衡，"
                     "效应估计可能残留混杂")
    if prep["dropped_cov"]:
        notes.append("以下协变量未纳入倾向性评分模型："
                     + "、".join(prep["dropped_cov"]))

    y = sub["__y"].to_numpy(dtype=float)
    label = f"{groups[i_exp]} vs {groups[i_ref]}"
    sub["__t1"] = treat
    x_terms = [("__t1", label)]
    X = sm.add_constant(sub[["__t1"]].to_numpy(dtype=float),
                        has_constant="add")

    robust = True
    try:
        if outcome == "binary":
            if len(set(y.tolist())) < 2:
                return {"error": f"终点列「{ep_col}」在可分析样本中只有单一取值，"
                                 "加权 Logistic 模型无法估计"}
            model = sm.GLM(y, X, family=sm.families.Binomial(),
                           freq_weights=w)
        else:
            model = sm.WLS(y, X, weights=w)
        try:
            res = model.fit(cov_type="HC1")
        except Exception:
            res = model.fit()
            robust = False
    except Exception as exc:
        return {"error": f"加权模型拟合失败：{exc}"}
    if not robust:
        notes.append("加权模型未能给出稳健标准误，权重带来的方差低估未作校正，"
                     "置信区间可能偏窄")

    terms = _wald_terms(res, x_terms, exp_transform=(outcome == "binary"))
    if not terms:
        return {"error": "加权模型未能给出组间效应估计"}
    main = terms[0]

    if outcome == "binary":
        est, ci = main["exp_coef"], main["exp_ci"]
        extra = {"or": est, "or_ci": ci}
        effect_measure = "加权 OR"
        effect_null, effect_log = 1.0, True
        stat_name = "Wald Z"
    else:
        est, ci = main["coef"], main["coef_ci"]
        extra = {"mean_diff": est, "mean_diff_ci": ci,
                 "beta": est, "beta_ci": ci}
        effect_measure = "加权后均差"
        effect_null, effect_log = 0.0, False
        stat_name = "t"

    return {
        "endpoint_type": "iptw",
        "method": FAMILY_LABELS["iptw"] + _cov_suffix(cov_labels),
        "groups": [
            _summary_row(groups[i_ref], y[ri], outcome, w[ri]),
            _summary_row(groups[i_exp], y[ti], outcome, w[ti]),
        ],
        "reference_group": groups[i_ref],
        "outcome_kind": outcome,
        "covariates": cov_labels,
        "dropped_covariates": prep["dropped_cov"],
        "balance": balance,
        "terms": terms,
        "weight_range": (float(lo_q), float(hi_q)),
        "weight_max_raw": w_max_raw,
        "n_truncated": n_trunc,
        "effective_sample_size": ess,
        "n_used": int(len(sub)),
        "statistic_name": stat_name,
        "statistic": main["stat"],
        "p_value": main["p_value"],
        "effect_measure": effect_measure,
        "effect_value": est,
        "effect_ci": ci,
        "effect_null": effect_null,
        "effect_log": effect_log,
        "significant": bool(main["p_value"] is not None
                            and main["p_value"] < 0.05),
        "data_driven_switch": "；".join(notes) if notes else None,
        **extra,
    }


# ============================================================
# 图表
# ============================================================
def make_charts(result: Dict[str, Any], out_dir: str,
                endpoint_desc: str = "", df: Any = None) -> List[Dict[str, str]]:
    """
    绘制主要终点图表。中文标签需显式设置字体，否则输出方框。

    :param df: 原始数据，仅相关性终点画散点图时需要；
               不放进 result 里是因为 result 要随接口序列化返回
    :return: [{"name","path","caption"}, ...]
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
    except Exception as exc:
        logger.warning("matplotlib 不可用，跳过图表生成: %s", exc)
        return []

    # 中文字体
    for fam in ("Noto Sans CJK SC", "WenQuanYi Micro Hei",
                "Microsoft YaHei", "SimHei"):
        try:
            font_manager.findfont(fam, fallback_to_default=False)
            matplotlib.rcParams["font.family"] = fam
            break
        except Exception:
            continue
    matplotlib.rcParams["axes.unicode_minus"] = False

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    figs: List[Dict[str, str]] = []
    et = result.get("endpoint_type")
    rows = result.get("groups") or []
    if not rows:
        return figs

    # 原实现固定两色，三臂以上研究会因颜色列表长度不足而抛错，
    # 这里按组数循环取色，任意组数都能出图
    _PALETTE = ["#4285f4", "#9aa0a6", "#34a853", "#fbbc04",
                "#ea4335", "#a142f4"]
    colors = [_PALETTE[i % len(_PALETTE)] for i in range(len(rows))]

    # 回归 / 分层 / 加权类方法（logistic、cmh、ancova、mmrm、linreg、psm、
    # iptw）各有独立的 endpoint_type，但其 groups 行结构与二分类 / 连续终点
    # 完全一致，故描述性图沿用同一套画法，只需先把绘图口径归一。
    # psm 与 iptw 的终点类型在运行时确定，由结果中的 outcome_kind 给出。
    kind = et
    if et in ("logistic", "cmh"):
        kind = "binary"
    elif et in ("linreg", "ancova", "mmrm"):
        kind = "continuous"
    elif et in ("psm", "iptw"):
        kind = "binary" if result.get("outcome_kind") == "binary" \
            else "continuous"

    try:
        if kind == "binary":
            fig, ax = plt.subplots(figsize=(6, 4.2), dpi=150)
            names = [r["group"] for r in rows]
            rates = [(r.get("rate") or 0) * 100 for r in rows]
            bars = ax.bar(names, rates, color=colors, width=0.5)
            for b, r in zip(bars, rows):
                ax.text(b.get_x() + b.get_width() / 2,
                        b.get_height() + 1.2,
                        f"{(r.get('rate') or 0)*100:.1f}%\n"
                        f"({r.get('events', 0)}/{r.get('n', 0)})",
                        ha="center", va="bottom", fontsize=9)
            ax.set_ylabel("应答率 (%)")
            ax.set_ylim(0, max(rates + [10]) * 1.30)
            ax.set_title("主要终点：各组应答率比较")
            p = result.get("p_value")
            if p is not None:
                ax.text(0.98, 0.02, f"P = {p:.4f}", transform=ax.transAxes,
                        ha="right", va="bottom", fontsize=9, color="#555")
            ax.spines[["top", "right"]].set_visible(False)
            fig.tight_layout()
            fp = str(Path(out_dir) / "主要终点_应答率.png")
            fig.savefig(fp); plt.close(fig)
            figs.append({"name": "主要终点应答率", "path": fp,
                         "caption": "图1 各组主要终点应答率比较"})

        elif kind in ("continuous", "multi_group"):
            fig, ax = plt.subplots(figsize=(6, 4.2), dpi=150)
            names = [r["group"] for r in rows]
            means = [r.get("mean") or 0 for r in rows]
            sds = [r.get("sd") or 0 for r in rows]
            ax.bar(names, means, yerr=sds, capsize=6,
                   color=colors, width=0.5)
            for i, (m, s) in enumerate(zip(means, sds)):
                ax.text(i, m + s * 1.05,
                        f"{m:.2f}±{s:.2f}\n(n={rows[i].get('n', 0)})",
                        ha="center", va="bottom", fontsize=9)
            ax.set_ylabel("测量值（均值 ± 标准差）")
            ax.set_title("主要终点：各组均值比较")
            p = result.get("p_value")
            if p is not None:
                ax.text(0.98, 0.02, f"P = {p:.4f}", transform=ax.transAxes,
                        ha="right", va="bottom", fontsize=9, color="#555")
            ax.spines[["top", "right"]].set_visible(False)
            fig.tight_layout()
            fp = str(Path(out_dir) / "主要终点_均值比较.png")
            fig.savefig(fp); plt.close(fig)
            figs.append({"name": "主要终点均值", "path": fp,
                         "caption": "图1 各组主要终点均值比较"})

        elif kind == "count":
            fig, ax = plt.subplots(figsize=(6, 4.2), dpi=150)
            names = [r["group"] for r in rows]
            rts = [(r.get("rate") or 0) for r in rows]
            bars = ax.bar(names, rts, color=colors, width=0.5)
            for b, r in zip(bars, rows):
                ax.text(b.get_x() + b.get_width() / 2,
                        b.get_height() * 1.02,
                        f"{(r.get('rate') or 0):.4f}\n"
                        f"({r['events']}/{r.get('exposure', 0):.0f})",
                        ha="center", va="bottom", fontsize=9)
            ax.set_ylabel("发生率（事件数 / 暴露量）")
            ax.set_ylim(0, (max(rts) if rts else 1) * 1.35 or 1)
            ax.set_title("主要终点：各组发生率比较")
            p = result.get("p_value")
            if p is not None:
                ax.text(0.98, 0.02, f"P = {p:.4f}", transform=ax.transAxes,
                        ha="right", va="bottom", fontsize=9, color="#555")
            ax.spines[["top", "right"]].set_visible(False)
            fig.tight_layout()
            fp = str(Path(out_dir) / "主要终点_发生率.png")
            fig.savefig(fp); plt.close(fig)
            figs.append({"name": "主要终点发生率", "path": fp,
                         "caption": "图1 各组主要终点发生率比较"})

        elif et == "correlation":
            # 相关性终点画散点图与拟合线，条形图无意义
            xc, yc = result.get("x_column"), result.get("y_column")
            src = df
            if src is not None and xc and yc:
                import numpy as _np
                import pandas as _pd
                sub = src[[xc, yc]].copy()
                for c in (xc, yc):
                    sub[c] = _pd.to_numeric(sub[c], errors="coerce")
                sub = sub.dropna()
                if len(sub) >= 3:
                    xv = sub[xc].to_numpy(dtype=float)
                    yv = sub[yc].to_numpy(dtype=float)
                    fig, ax = plt.subplots(figsize=(5.6, 4.4), dpi=150)
                    ax.scatter(xv, yv, s=22, color="#4285f4", alpha=0.75)
                    try:
                        k, b = _np.polyfit(xv, yv, 1)
                        xs = _np.linspace(float(xv.min()), float(xv.max()), 50)
                        ax.plot(xs, k * xs + b, color="#ea4335", linewidth=1.4)
                    except Exception:
                        pass
                    ax.set_xlabel(str(xc))
                    ax.set_ylabel(str(yc))
                    rr = result.get("r")
                    sname = result.get("statistic_name", "r")
                    p = result.get("p_value")
                    ttl = f"{xc} 与 {yc} 的相关性"
                    if rr is not None:
                        ttl += f"（{sname} = {rr:.3f}"
                        ttl += (f"，P = {p:.4f}）" if p is not None else "）")
                    ax.set_title(ttl, fontsize=10)
                    ax.spines[["top", "right"]].set_visible(False)
                    fig.tight_layout()
                    fp = str(Path(out_dir) / "主要终点_相关性散点图.png")
                    fig.savefig(fp); plt.close(fig)
                    figs.append({"name": "相关性散点图", "path": fp,
                                 "caption": "图1 主要终点变量间相关性散点图"})

        # 森林图：效应量与置信区间
        # 差值型效应量参照线在 0，比值型（IRR）参照线在 1 且用对数轴，
        # 否则置信区间在图上会失真
        _EFFECT_SPEC = {
            "binary": ("rate_diff", "率差", 0.0, False),
            "continuous": ("mean_diff", "均差", 0.0, False),
            "count": ("irr", "发生率比 IRR", 1.0, True),
            "correlation": ("r", "相关系数", 0.0, False),
        }
        # 回归 / 分层 / 加权类方法（logistic、cmh、ancova、mmrm、linreg、psm、
        # iptw）不写入 _EFFECT_SPEC，而是各自返回通用效应量字段
        # effect_value / effect_ci / effect_null / effect_log / effect_measure，
        # 由此统一取用；这样新增方法时无需再改本表。
        est = lo = hi = None
        unit, ref, log_scale = "", 0.0, False
        if et in _EFFECT_SPEC:
            key, unit, ref, log_scale = _EFFECT_SPEC[et]
            ci_key = "irr_ci" if et == "count" else (
                "r_ci" if et == "correlation" else key + "_ci")
            if result.get(key) is not None and result.get(ci_key):
                est = result[key]
                lo, hi = result[ci_key]
        elif result.get("effect_value") is not None and result.get("effect_ci"):
            est = result["effect_value"]
            lo, hi = result["effect_ci"]
            unit = str(result.get("effect_measure") or "效应量")
            ref = float(result.get("effect_null") or 0.0)
            log_scale = bool(result.get("effect_log"))
        if est is not None and lo is not None and hi is not None:
            try:
                est = float(est); lo = float(lo); hi = float(hi)
            except (TypeError, ValueError):
                est = None
        if est is not None:
            # 置信区间上下限颠倒或含非有限值时不绘图，避免画出误导性的图形
            if lo > hi:
                lo, hi = hi, lo
            if all(math.isfinite(v) for v in (est, lo, hi)):
                fig, ax = plt.subplots(figsize=(6, 2.6), dpi=150)
                ax.errorbar([est], [0], xerr=[[est - lo], [hi - est]],
                            fmt="s", color="#4285f4", capsize=6, markersize=8)
                if log_scale and lo > 0:
                    ax.set_xscale("log")
                ax.axvline(ref, color="#999", linestyle="--", linewidth=1)
                ax.set_yticks([])
                ax.set_xlabel(f"{unit}（95% CI）")
                ax.set_title(f"主要终点效应量：{unit} {est:.3f} "
                             f"(95%CI {lo:.3f}~{hi:.3f})")
                ax.spines[["top", "right", "left"]].set_visible(False)
                fig.tight_layout()
                fp = str(Path(out_dir) / "主要终点_效应量.png")
                fig.savefig(fp); plt.close(fig)
                figs.append({"name": "效应量森林图", "path": fp,
                             "caption": "图2 主要终点效应量及 95% 置信区间"})
    except Exception as exc:
        logger.warning("绘制图表失败: %s", exc)

    return figs


# ============================================================
# 主服务
# ============================================================
def align_groups(actual: List[str], planned: List[str]) -> List[str]:
    """
    把数据中实际出现的组名按基线 ``groups`` 的顺序排列。

    此前实现直接取 ``unique()[:2]``，保留哪两组取决于数据行序，
    三臂研究的第三组会被静默丢弃。本函数按基线预设顺序对齐，
    基线未提及的组排在后面，一个都不丢。
    """
    if not planned:
        return list(actual)
    ordered: List[str] = []
    remaining = list(actual)
    for g in planned:
        gn = _norm(g)
        best, best_s = None, 0
        for a in remaining:
            s = _group_score(a, gn)
            if s > best_s:
                best, best_s = a, s
        if best is not None:
            ordered.append(best)
            remaining.remove(best)
    return ordered + remaining


def detect_correlation_columns(df, endpoint_desc: str
                               ) -> Tuple[Optional[str], Optional[str]]:
    """
    相关性终点需要两个变量列，从终点描述中按「与/和/vs」切分后分别定位。

    :return: (x_col, y_col)，任一为 None 表示未能定位，调用方须显式报错
    """
    import re

    if not endpoint_desc:
        return None, None
    parts = [s for s in re.split(r"与|和|vs\.?|VS\.?|、", endpoint_desc)
             if len(s.strip()) >= 2]
    cols: List[str] = []
    for seg in parts:
        c = detect_endpoint_column(df, seg, "")
        if c and c not in cols:
            cols.append(c)
        if len(cols) == 2:
            break
    if len(cols) == 2:
        return cols[0], cols[1]
    return (cols[0] if cols else None), None


def detect_exposure_column(df) -> Optional[str]:
    """计数终点的人时（暴露时间）列；未找到时率比退化为发生率比"""
    for c in df.columns:
        cn = _norm(c)
        if any(k in cn for k in ("人时", "暴露时间", "观察时长", "观察时间",
                                 "随访月数", "随访时长", "随访时间",
                                 "persontime", "personyear", "exposure",
                                 "followup", "fu_time")):
            return c
    return None


# 人口学基线列：这些列虽不带「基线/既往」字样，但在回归与加权类方法中
# 是最常写入 SAP 的校正变量，需一并识别
DEMOGRAPHIC_MARKERS = (
    "年龄", "性别", "体重", "身高", "民族", "种族", "病程", "身体质量",
    "age", "sex", "gender", "weight", "height", "bmi", "race", "ethnic",
    "duration",
)

# 分层因子列：随机化分层变量通常是研究中心、地区或疾病严重程度
STRATA_MARKERS = (
    "分层", "层别", "研究中心", "中心编号", "中心", "地区", "区域", "国家",
    "严重程度", "分期", "分级", "亚组",
    "stratum", "strata", "stratif", "site", "center", "centre", "region",
    "country", "severity", "stage", "grade",
)

# 访视列：重复测量数据的时点标识
VISIT_MARKERS = (
    "访视", "访问", "时点", "时间点", "周次", "第几周", "月次", "阶段",
    "visit", "timepoint", "time_point", "week", "period", "avisit",
)

# 受试者标识列
SUBJECT_MARKERS = (
    "受试者", "受试者编号", "患者编号", "病例号", "筛选号", "随机号", "编号",
    "subject", "subjid", "usubjid", "patient", "patid", "pid", "case_id",
)


def detect_covariate_columns(df, group_col: Optional[str] = None,
                             ep_col: Optional[str] = None,
                             exclude: Optional[List[str]] = None,
                             max_n: int = 6) -> List[str]:
    """
    识别可作为协变量的基线列，供 Logistic / 线性回归 / ANCOVA / MMRM /
    PSM / IPTW 使用。

    只取「基线/既往」类标记列与人口学列，绝不把分组列、终点列或其他
    终点后测量值当协变量 —— 用治疗后的变量做校正会引入中介偏倚。
    识别不到时返回空列表，由调用方如实记入偏离说明，不得用随意选列凑数。

    :param max_n: 上限，避免高维数据把自由度耗尽导致模型不可估
    """
    skip = {group_col, ep_col} | set(exclude or [])
    out: List[str] = []
    for c in df.columns:
        if c in skip:
            continue
        cn = _norm(c)
        hit = (any(mk in cn for mk in COVARIATE_MARKERS)
               or any(mk in cn for mk in DEMOGRAPHIC_MARKERS))
        if not hit:
            continue
        # 受试者编号、访视号是标识列不是协变量
        if any(mk in cn for mk in SUBJECT_MARKERS + VISIT_MARKERS):
            continue
        out.append(c)
        if len(out) >= max_n:
            break
    return out


def detect_strata_column(df, group_col: Optional[str] = None,
                         ep_col: Optional[str] = None,
                         sap_text: str = "") -> Optional[str]:
    """
    识别 CMH 分层校正用的分层因子列。

    优先采用 SAP 正文明确提到的列名（分层因子必须由方案写定，不能由数据
    挑选）；正文未点名时才按关键词识别。取值水平数须在 2~20 之间，
    否则不是分层因子（1 个水平无信息，过多水平层内样本不足）。
    """
    skip = {group_col, ep_col}
    sap_n = _norm(sap_text or "")

    def _usable(col: str) -> bool:
        try:
            k = int(df[col].dropna().nunique())
        except Exception:
            return False
        return 2 <= k <= 20

    # 1) SAP 正文点名的列优先
    if sap_n:
        for c in df.columns:
            if c in skip:
                continue
            cn = _norm(c)
            if len(cn) >= 2 and cn in sap_n and _usable(c):
                return c

    # 2) 关键词识别
    for c in df.columns:
        if c in skip:
            continue
        cn = _norm(c)
        if any(mk in cn for mk in STRATA_MARKERS) and _usable(c):
            return c
    return None


def detect_visit_column(df, ep_col: Optional[str] = None) -> Optional[str]:
    """
    识别重复测量数据的访视（时点）列，供 MMRM 使用。

    与生存分析的「随访时间」列不同：访视列是离散时点标识，水平数须 ≥ 2，
    否则数据不是重复测量结构，MMRM 无从拟合。
    """
    for c in df.columns:
        if c == ep_col:
            continue
        cn = _norm(c)
        if not any(mk in cn for mk in VISIT_MARKERS):
            continue
        try:
            if int(df[c].dropna().nunique()) >= 2:
                return c
        except Exception:
            continue
    return None


def detect_subject_column(df, group_col: Optional[str] = None
                          ) -> Optional[str]:
    """
    识别受试者标识列，供 MMRM 指定随机效应分组。

    要求同一标识出现多次（长表结构），否则每行都是独立个体，
    不存在需要建模的组内相关性。
    """
    cands: List[str] = []
    for c in df.columns:
        if c == group_col:
            continue
        if any(mk in _norm(c) for mk in SUBJECT_MARKERS):
            cands.append(c)
    # 优先返回有重复取值的列（真正的长表受试者标识）
    for c in cands:
        try:
            s = df[c].dropna()
            if len(s) > int(s.nunique()) >= 2:
                return c
        except Exception:
            continue
    return cands[0] if cands else None


class StatisticalAnalysisService:
    """按 SAP 与设计基线执行统计分析"""

    async def run(self, req: Any) -> Dict[str, Any]:
        p = req if isinstance(req, dict) else getattr(req, "__dict__", {})
        data_file = p.get("data_file") or ""
        baseline: Dict[str, Any] = p.get("baseline") or {}
        out_dir = p.get("output_dir") or "."
        sap_text = p.get("sap_text") or ""

        if not is_available():
            return {"error": "统计依赖未安装（需 pandas 与 scipy）"}
        if not data_file:
            return {"error": "未提供数据文件"}

        try:
            df = load_dataframe(data_file)
        except Exception as exc:
            return {"error": f"数据载入失败：{exc}"}

        if df.empty:
            return {"error": "数据文件为空"}

        n_total = int(len(df))
        planned_groups = [str(g) for g in (baseline.get("groups") or [])]
        group_col = detect_group_column(df, baseline)
        if not group_col:
            return {
                "error": "未能识别分组列。请确保数据中包含分组列"
                         f"（如「组别」），当前列：{list(df.columns)[:12]}"
            }
        # 实际数据中的组名（以数据为准，避免基线组名与数据写法不一致），
        # 但顺序按基线 groups 对齐，且不做截断——组数丢弃必须显式声明。
        actual_groups = [str(v) for v in df[group_col].dropna().unique()]
        use_groups = align_groups(actual_groups, planned_groups)
        if len(use_groups) < 2:
            return {"error": f"分组列「{group_col}」中不足两组，无法比较"}

        ep_desc = baseline.get("primary_endpoint") or ""
        ep_type = baseline.get("primary_endpoint_type") or ""

        # ---------- 方法选择：SAP 预设第一优先（ICH E9） ----------
        deviations: List[Dict[str, str]] = []
        planned = resolve_planned_method(baseline, sap_text)
        type_analysis = TYPE_ANALYSIS.get(ep_type, "continuous")

        if planned.get("family") and planned.get("analysis"):
            analysis = planned["analysis"]
            if analysis != type_analysis:
                deviations.append({
                    "type": "方法与终点类型不一致",
                    "detail": f"SAP 预设方法为「{planned['label']}」"
                              f"（来源：{planned['source']}），据此按 {analysis} "
                              f"分析；而「主要终点数据类型」标注为 {ep_type or '未标注'}"
                              f"（对应 {type_analysis}）。已以 SAP 预设为准。",
                })
        elif planned.get("family"):
            # 词表识别出方法族，但本模块未实现 → 显式降级，绝不静默换检验
            analysis = type_analysis
            deviations.append({
                "type": "预设方法未实现",
                "detail": f"SAP 预设方法为「{planned['label']}」"
                          f"（来源：{planned['source']}），本模块尚未实现该方法，"
                          f"实际按终点数据类型 {ep_type or '未标注'} 执行 "
                          f"{analysis} 分析。该偏离须在 CSR 统计方法章节如实披露。",
            })
        else:
            analysis = type_analysis
            if not ep_type:
                deviations.append({
                    "type": "方法未预设",
                    "detail": "基线与 SAP 正文均未写明统计方法，"
                              "且未标注主要终点数据类型，已按连续终点缺省处理。",
                })

        # SAP 原文与设计基线写的方法族不一致时，以 SAP 原文为准，
        # 但两者的差异必须如实披露（基线方法可能由设计类型规则回退推测而来）。
        _ovr = planned.get("overridden") or {}
        if _ovr.get("label"):
            deviations.append({
                "type": "方法来源不一致",
                "detail": f"SAP 原文写明「{planned.get('label')}」"
                          f"（依据：{planned.get('raw')}），而设计基线的"
                          f"「主要统计分析方法」写为「{_ovr.get('label')}」"
                          f"（依据：{_ovr.get('raw')}）。已以 SAP 原文为准执行，"
                          "请核对设计基线与 SAP 的一致性。",
            })

        # ---------- 组数与分析方法的匹配 ----------
        # 回归类方法（Logistic / 线性回归 / ANCOVA / MMRM）以组别哑变量建模，
        # 对 3 组及以上天然可估，不需要也不应当降级为两组比较；
        # 而 CMH、PSM、IPTW 的实现口径是两组对照，超出两组必须显式降级留痕。
        _MULTI_GROUP_OK = ("multi_group", "logistic", "linreg", "ancova",
                           "mmrm")
        n_groups = len(use_groups)
        if n_groups > 2:
            if analysis == "continuous":
                deviations.append({
                    "type": "多组比较",
                    "detail": f"数据含 {n_groups} 组（{use_groups}），"
                              "两组 t 检验不适用，已改按多组比较"
                              "（单因素方差分析 / Kruskal-Wallis）执行。",
                })
                analysis = "multi_group"
            elif analysis not in _MULTI_GROUP_OK:
                deviations.append({
                    "type": "组数降级",
                    "detail": f"数据含 {n_groups} 组（{use_groups}），"
                              f"{analysis} 分析目前仅支持两组比较，"
                              f"实际仅纳入前两组「{use_groups[0]}」与"
                              f"「{use_groups[1]}」，其余 {n_groups - 2} 组"
                              "未参与主要终点检验。该降级须在 CSR 中声明。",
                })
            else:
                # 多组可估，但主效应量只针对参照组与第一个对比组，须说明
                deviations.append({
                    "type": "多组模型效应量口径",
                    "detail": f"数据含 {n_groups} 组（{use_groups}），"
                              f"{analysis} 已把全部组别纳入同一模型估计，"
                              f"整体组间差异由模型的联合检验给出；"
                              f"报告中的主要效应量为「{use_groups[1]}」相对"
                              f"参照组「{use_groups[0]}」的估计值，"
                              "其余组的组间估计见模型系数表。",
                })
        elif analysis == "multi_group":
            deviations.append({
                "type": "组数不足",
                "detail": f"预设为多组比较，但数据仅 {n_groups} 组，"
                          "已改按两组连续终点检验执行。",
            })
            analysis = "continuous"

        # ---------- 执行分析 ----------
        if analysis == "correlation":
            xcol, ycol = detect_correlation_columns(df, ep_desc)
            if not xcol or not ycol:
                return {
                    "error": f"相关性分析需要两个变量列（终点：{ep_desc[:40]}），"
                             f"仅定位到 {[c for c in (xcol, ycol) if c]}。"
                             f"当前列：{list(df.columns)[:12]}"
                }
            primary = analyze_correlation(df, xcol, ycol,
                                          planned.get("family") or "")
            ep_col = xcol
        else:
            ep_col = detect_endpoint_column(df, ep_desc, ep_type)
            if not ep_col:
                return {
                    "error": f"未能在数据中定位主要终点列（终点：{ep_desc[:40]}）。"
                             f"当前列：{list(df.columns)[:12]}"
                }

            if analysis == "binary":
                primary = analyze_binary(df, group_col, ep_col, use_groups)
            elif analysis == "multi_group":
                primary = analyze_multi_group(df, group_col, ep_col,
                                              use_groups,
                                              planned.get("family") or "")
            elif analysis == "count":
                expo = detect_exposure_column(df)
                if not expo:
                    deviations.append({
                        "type": "缺少人时",
                        "detail": "未识别到暴露时间（人时）列，"
                                  "率比按「每例 1 个观察单位」估计，"
                                  "即等同于发生率比而非真正的人时率比。",
                    })
                primary = analyze_count(df, group_col, ep_col, use_groups,
                                        expo)
            elif analysis == "survival":
                # 时间列：随访时长或至事件时间
                tcol = next(
                    (c for c in df.columns
                     if any(k in _norm(c) for k in (
                         "时间", "time", "月数", "月", "天数", "day", "周数",
                         "随访时长", "duration", "fu"))),
                    None,
                )
                # 事件列：已定位的主要终点列本身就是事件指示变量
                # （如「MACE发生」取值 0/1）。此前只按「事件/event/status」
                # 关键词另找一列，导致 MACE 这类命名无法通过生存分析，
                # 即使终点列已正确识别也会报「需要事件列」。
                ecol = ep_col
                if not _is_binary_like(df, ecol):
                    # 终点列不是 0/1 事件指示，再按关键词兜底寻找
                    ecol = next(
                        (c for c in df.columns
                         if any(k in _norm(c) for k in (
                             "事件", "event", "status", "结局"))
                         and _is_binary_like(df, c)),
                        None,
                    )
                if not tcol:
                    return {
                        "error": "生存分析需要随访时间列（如「随访月数」"
                                 "「至事件时间」），未能在数据中识别。"
                                 f"当前列：{list(df.columns)[:12]}"
                    }
                if not ecol:
                    return {
                        "error": f"生存分析需要 0/1 事件指示列，"
                                 f"主要终点列「{ep_col}」不是二值变量，"
                                 f"且未找到其他事件列"
                    }
                primary = analyze_survival(df, group_col, tcol, ecol,
                                           use_groups)
            elif analysis in ("logistic", "linreg", "ancova", "mmrm",
                              "psm", "iptw", "cmh"):
                # 回归 / 分层 / 加权类方法：协变量与分层因子必须由 SAP 写定，
                # 识别不到时不得随意选列凑数，而要如实记入偏离说明。
                covs = detect_covariate_columns(df, group_col, ep_col)
                if analysis in ("logistic", "linreg", "ancova", "mmrm",
                                "psm", "iptw"):
                    if covs:
                        deviations.append({
                            "type": "协变量来源",
                            "detail": f"{analysis} 分析的校正协变量由数据列名"
                                      f"自动识别得出：{covs}。请核对其与 SAP "
                                      "预设的协变量清单是否一致；SAP 写定但"
                                      "数据中缺失的协变量未纳入模型。",
                        })
                    else:
                        deviations.append({
                            "type": "协变量缺失",
                            "detail": f"{analysis} 分析未能在数据中识别到任何"
                                      "基线协变量列，本次为未校正估计。"
                                      "该偏离须在 CSR 统计方法章节如实披露。",
                        })
                if analysis == "logistic":
                    primary = analyze_logistic(df, group_col, ep_col,
                                               use_groups, covs)
                elif analysis == "linreg":
                    primary = analyze_linreg(df, group_col, ep_col,
                                             use_groups, covs)
                elif analysis == "ancova":
                    primary = analyze_ancova(df, group_col, ep_col,
                                             use_groups, covs)
                elif analysis == "cmh":
                    strata = detect_strata_column(df, group_col, ep_col,
                                                  sap_text)
                    if not strata:
                        deviations.append({
                            "type": "分层因子缺失",
                            "detail": "CMH 分析需要分层因子列（如研究中心、"
                                      "疾病严重程度），未能在 SAP 正文与数据"
                                      "列名中定位，本次按未分层的卡方检验"
                                      "执行。该偏离须在 CSR 中如实披露。",
                        })
                    primary = analyze_cmh(df, group_col, ep_col,
                                          use_groups, strata)
                elif analysis == "mmrm":
                    tcol = detect_visit_column(df, ep_col)
                    scol = detect_subject_column(df, group_col)
                    if not tcol:
                        return {
                            "error": "MMRM 需要访视（时点）列且数据须为长表"
                                     "结构（同一受试者多行、每行一个时点），"
                                     "未能在数据中识别。若数据为宽表，"
                                     "请先转换为长表后重新上传。"
                                     f"当前列：{list(df.columns)[:12]}"
                        }
                    if not scol:
                        return {
                            "error": "MMRM 需要受试者标识列以指定重复测量的"
                                     "组内相关结构，未能在数据中识别。"
                                     f"当前列：{list(df.columns)[:12]}"
                        }
                    primary = analyze_mmrm(df, group_col, ep_col, use_groups,
                                           tcol, scol, covs)
                elif analysis == "psm":
                    primary = analyze_psm(df, group_col, ep_col,
                                          use_groups[:2], covs, ep_type)
                else:
                    primary = analyze_iptw(df, group_col, ep_col,
                                           use_groups[:2], covs, ep_type)
            else:
                primary = analyze_continuous(df, group_col, ep_col, use_groups)

        if primary.get("error"):
            return {"error": primary["error"]}

        # 依数据切换检验方法（Fisher / Welch / Mann-Whitney / Kruskal）留痕
        if primary.get("data_driven_switch"):
            deviations.append({
                "type": "依数据切换方法",
                "detail": primary["data_driven_switch"]
                          + "。ICH E9 要求分析方法在揭盲前写定，"
                            "该切换须在 CSR 统计方法章节如实披露。",
            })
        # 实际执行的方法名与 SAP 预设名不一致时同样留痕
        if planned.get("label"):
            exec_m = _norm(primary.get("method"))
            if _norm(planned["label"]) not in exec_m:
                deviations.append({
                    "type": "方法名不一致",
                    "detail": f"SAP 预设「{planned['label']}」，"
                              f"实际执行「{primary.get('method', '')}」。",
                })

        primary["endpoint_desc"] = ep_desc
        primary["endpoint_column"] = ep_col
        primary["group_column"] = group_col
        primary["planned_method"] = planned.get("label") or ""
        primary["planned_method_source"] = planned.get("source") or ""

        # 次要终点：逐个尝试定位并分析；丢弃必须留痕
        secondary: List[Dict[str, Any]] = []
        skipped: List[Dict[str, str]] = []
        se_type_default = ep_type if ep_type in TYPE_ANALYSIS else ""
        for se in (baseline.get("secondary_endpoints") or [])[:6]:
            col = detect_endpoint_column(df, se, se_type_default)
            if not col:
                skipped.append({"endpoint": str(se)[:80],
                                "reason": "未能在数据中定位对应列"})
                continue
            if col == ep_col:
                skipped.append({"endpoint": str(se)[:80],
                                "reason": f"与主要终点列「{ep_col}」重复"})
                continue
            try:
                import pandas as pd
                numeric_ratio = pd.to_numeric(
                    df[col], errors="coerce").notna().mean()
                uniq = df[col].nunique(dropna=True)
                sub_groups = (use_groups if len(use_groups) > 2
                              else use_groups[:2])
                if uniq <= 3:
                    r = analyze_binary(df, group_col, col, use_groups[:2])
                elif numeric_ratio > 0.8:
                    r = (analyze_multi_group(df, group_col, col, sub_groups)
                         if len(sub_groups) > 2
                         else analyze_continuous(df, group_col, col,
                                                 sub_groups))
                else:
                    skipped.append({
                        "endpoint": str(se)[:80],
                        "reason": f"列「{col}」既非二分类也非数值型"
                                  f"（可数值化比例 {numeric_ratio:.0%}，"
                                  f"取值数 {uniq}），无适用检验",
                    })
                    continue
                if r.get("error"):
                    skipped.append({"endpoint": str(se)[:80],
                                    "reason": r["error"]})
                    continue
                r["endpoint_desc"] = se
                r["endpoint_column"] = col
                secondary.append(r)
            except Exception as exc:
                logger.warning("次要终点「%s」分析失败: %s", se, exc)
                skipped.append({"endpoint": str(se)[:80],
                                "reason": f"分析过程异常：{exc}"})

        # 分析集人数（互斥划分，避免组名子串歧义导致人数重复计算）
        analysis_set = []
        for g, mask in zip(use_groups,
                           group_mask_list(df, group_col, use_groups)):
            analysis_set.append({"group": g, "n": int(mask.sum())})

        figures = make_charts(primary, out_dir, ep_desc, df)

        return {
            "data_file": data_file,
            "n_total": n_total,
            "columns": list(df.columns),
            "group_column": group_col,
            "groups": use_groups,
            "analysis_set": analysis_set,
            "planned_method": planned,
            "analysis_type": analysis,
            "method_deviation": deviations,
            "primary": primary,
            "secondary": secondary,
            "skipped_endpoints": skipped,
            "figures": figures,
            "message": "统计分析已完成",
        }

    # ------------------------------------------------------------------
    @staticmethod
    def to_markdown(result: Dict[str, Any], image_url_prefix: str = "") -> str:
        """
        把统计结果渲染为 Markdown（可直接写入 CSR 结果章节）

        :param result: run() 的返回值
        :param image_url_prefix: 统计图表的可访问 URL 前缀（须以 / 结尾）。
                                 给出时图表以 ``![图注](前缀+文件名)`` 输出，
                                 前端可直接显示；DOCX 渲染器会按文件名回退到
                                 本地目录嵌入图片。留空则只写文件名。
        """
        if not result or result.get("error"):
            return f"统计分析未完成：{(result or {}).get('error', '未知原因')}"

        L: List[str] = ["## 统计分析结果", ""]
        L.append(f"**数据集：** 共 {result['n_total']} 例，"
                 f"分组列「{result['group_column']}」")
        L.append("")
        L.append("### 分析集人数")
        L.append("")
        L.append("| 组别 | 例数 |")
        L.append("| :--- | ---: |")
        for a in result.get("analysis_set", []):
            L.append(f"| {a['group']} | {a['n']} |")
        L.append("")

        pr = result.get("primary") or {}
        L.append("### 主要终点分析")
        L.append("")
        L.append(f"**终点定义：** {pr.get('endpoint_desc', '')}")
        L.append("")
        L.append(f"**检验方法：** {pr.get('method', '')}")
        L.append("")
        # SAP 预设方法必须与实际执行方法同时呈现，
        # 否则审核者无从判断有没有偏离预先设定的分析计划
        if pr.get("planned_method"):
            src = {"baseline.statistical_method": "设计基线",
                   "sap_text": "统计分析计划正文"}.get(
                pr.get("planned_method_source") or "", "")
            L.append(f"**SAP 预设方法：** {pr['planned_method']}"
                     + (f"（来源：{src}）" if src else ""))
            L.append("")
        et = pr.get("endpoint_type")
        if et == "binary":
            L.append("| 组别 | 例数 | 达标例数 | 应答率 |")
            L.append("| :--- | ---: | ---: | ---: |")
            for g in pr.get("groups", []):
                L.append(f"| {g['group']} | {g['n']} | {g['events']} "
                         f"| {g['rate']*100:.1f}% |")
            L.append("")
            d, (lo, hi) = pr["rate_diff"], pr["rate_diff_ci"]
            L.append(f"- 率差：{d*100:.1f}%（95%CI {lo*100:.1f}% ~ {hi*100:.1f}%）")
            L.append(f"- 相对危险度 RR：{pr['rr']:.3f}"
                     f"（95%CI {pr['rr_ci'][0]:.3f} ~ {pr['rr_ci'][1]:.3f}）")
            L.append(f"- 比值比 OR：{pr['or']:.3f}"
                     f"（95%CI {pr['or_ci'][0]:.3f} ~ {pr['or_ci'][1]:.3f}）")
        elif et == "continuous":
            L.append("| 组别 | 例数 | 均值 | 标准差 | 中位数 | Q1~Q3 |")
            L.append("| :--- | ---: | ---: | ---: | ---: | :--- |")
            for g in pr.get("groups", []):
                L.append(
                    f"| {g['group']} | {g['n']} | {g['mean']:.2f} "
                    f"| {g['sd']:.2f} | {g['median']:.2f} "
                    f"| {g['q1']:.2f}~{g['q3']:.2f} |"
                )
            L.append("")
            d, (lo, hi) = pr["mean_diff"], pr["mean_diff_ci"]
            L.append(f"- 均值差：{d:.3f}（95%CI {lo:.3f} ~ {hi:.3f}）")
            if pr.get("cohens_d") is not None:
                L.append(f"- 效应量 Cohen's d：{pr['cohens_d']:.3f}")
        elif et == "survival":
            L.append("| 组别 | 例数 | 事件数 | 中位生存时间 |")
            L.append("| :--- | ---: | ---: | ---: |")
            for g in pr.get("groups", []):
                mt = g.get("median_time")
                L.append(f"| {g['group']} | {g['n']} | {g['events']} "
                         f"| {mt if mt is None else f'{mt:.1f}'} |")
            # 风险比是队列研究的核心效应量，必须输出，
            # 否则 CSR 只能写「差异有统计学意义」而无法给出关联强度
            if pr.get("hr") is not None:
                L.append("")
                lo, hi = pr.get("hr_ci_low"), pr.get("hr_ci_high")
                ci = (f"（95%CI {lo:.3f} ~ {hi:.3f}）"
                      if lo is not None and hi is not None else "")
                L.append(f"- 风险比 HR：{pr['hr']:.3f}{ci}")
                L.append(
                    "  注：HR 以表中第一组为参照，"
                    "HR > 1 表示第二组风险更高。"
                )
        elif et == "count":
            L.append("| 组别 | 例数 | 事件数 | 暴露量 | 发生率 |")
            L.append("| :--- | ---: | ---: | ---: | ---: |")
            for g in pr.get("groups", []):
                rt = g.get("rate")
                L.append(f"| {g['group']} | {g['n']} | {g['events']} "
                         f"| {g.get('exposure', 0):.1f} "
                         f"| {'-' if rt is None else f'{rt:.4f}'} |")
            L.append("")
            if pr.get("irr") is not None:
                ci = pr.get("irr_ci")
                cis = (f"（95%CI {ci[0]:.3f} ~ {ci[1]:.3f}）" if ci else "")
                L.append(f"- 发生率比 IRR：{pr['irr']:.3f}{cis}")
                L.append("  注：IRR 以表中第二组为参照，"
                         "IRR > 1 表示第一组发生率更高。")
        elif et == "correlation":
            L.append(f"- 变量对：`{pr.get('x_column','')}` 与 "
                     f"`{pr.get('y_column','')}`")
            g0 = (pr.get("groups") or [{}])[0]
            L.append(f"- 有效配对例数：{g0.get('n', 0)}")
            if pr.get("r") is not None:
                ci = pr.get("r_ci")
                cis = (f"（95%CI {ci[0]:.3f} ~ {ci[1]:.3f}）" if ci else "")
                L.append(f"- 相关系数 {pr.get('statistic_name','r')}："
                         f"{pr['r']:.3f}{cis}")
        elif et == "multi_group":
            L.append("| 组别 | 例数 | 均值 | 标准差 | 中位数 | Q1~Q3 |")
            L.append("| :--- | ---: | ---: | ---: | ---: | :--- |")
            for g in pr.get("groups", []):
                def _n(v, nd=2):
                    return "-" if v is None else f"{v:.{nd}f}"
                L.append(
                    f"| {g['group']} | {g['n']} | {_n(g.get('mean'))} "
                    f"| {_n(g.get('sd'))} | {_n(g.get('median'))} "
                    f"| {_n(g.get('q1'))}~{_n(g.get('q3'))} |"
                )
            L.append("")
            L.append(f"- 纳入组数：{pr.get('n_groups', 0)}")
            if pr.get("effect_size") is not None:
                L.append(f"- 效应量 {pr.get('effect_measure','')}："
                         f"{pr['effect_size']:.3f}")
            L.append("  注：多组整体检验仅说明各组间总体差异，"
                     "两组间的具体差异需另行做事后多重比较。")
        elif et in ("logistic", "linreg", "ancova", "mmrm",
                    "cmh", "psm", "iptw"):
            # 回归 / 分层 / 加权类方法：描述性行不含四分位数，不能复用
            # 上面 continuous 分支的表头；且各自另有模型系数表、分层表、
            # 均衡性诊断与样本损失需如实呈现，故单独渲染。
            def _v(v, nd=2):
                if v is None:
                    return "-"
                try:
                    return f"{float(v):.{nd}f}"
                except (TypeError, ValueError):
                    return str(v)

            rows = pr.get("groups") or []
            # psm / iptw 的终点类型由结果自报；logistic 与 CMH 恒为二分类
            kind = pr.get("outcome_kind") or (
                "binary" if et in ("logistic", "cmh") else "continuous")
            # IPTW 的描述统计是加权口径，须与原始例数并列，不能只报一个
            wtd = any((r or {}).get("weighted_n") is not None for r in rows)
            wh = " 加权例数 |" if wtd else ""
            wa = " ---: |" if wtd else ""
            if kind == "binary":
                L.append(f"| 组别 | 例数 |{wh} 事件数 | 发生率 |")
                L.append(f"| :--- | ---: |{wa} ---: | ---: |")
                for g in rows:
                    wv = f" {_v(g.get('weighted_n'), 1)} |" if wtd else ""
                    rt = g.get("rate")
                    rs = "-" if rt is None else f"{float(rt) * 100:.1f}%"
                    L.append(f"| {g.get('group', '')} | {g.get('n', '-')} |"
                             f"{wv} {_v(g.get('events'), 1)} | {rs} |")
            else:
                L.append(f"| 组别 | 例数 |{wh} 均值 | 标准差 | 中位数 |")
                L.append(f"| :--- | ---: |{wa} ---: | ---: | ---: |")
                for g in rows:
                    wv = f" {_v(g.get('weighted_n'), 1)} |" if wtd else ""
                    L.append(f"| {g.get('group', '')} | {g.get('n', '-')} |"
                             f"{wv} {_v(g.get('mean'))} | {_v(g.get('sd'))} "
                             f"| {_v(g.get('median'))} |")
            L.append("")
            if pr.get("reference_group"):
                L.append(f"- 参照组：{pr['reference_group']}")
            ev, eci = pr.get("effect_value"), pr.get("effect_ci")
            if ev is not None:
                cis = (f"（95%CI {eci[0]:.3f} ~ {eci[1]:.3f}）" if eci
                       else "（95%CI 【需提供】，模型未能给出区间估计）")
                L.append(f"- {pr.get('effect_measure', '效应量')}："
                         f"{_v(ev, 3)}{cis}")
            if pr.get("r_squared") is not None:
                L.append(f"- 模型决定系数 R²：{_v(pr['r_squared'], 3)}")

            # 协变量：未纳入不能默不作声，否则读者会误以为已校正
            covs = pr.get("covariates")
            if covs:
                L.append("- 校正协变量：" + "、".join(str(c) for c in covs))
            elif et != "cmh":
                L.append("- 校正协变量：未纳入任何基线协变量，"
                         "本次为未校正估计")
            if pr.get("dropped_covariates"):
                L.append("- 已剔除的候选协变量："
                         + "、".join(str(c) for c in pr["dropped_covariates"]))

            if et == "mmrm":
                L.append(f"- 重复测量结构：受试者列 "
                         f"`{pr.get('subject_column', '')}`、访视列 "
                         f"`{pr.get('time_column', '')}`；"
                         f"{pr.get('n_subjects', '-')} 例受试者共 "
                         f"{pr.get('n_records', '-')} 条记录")
                tps = pr.get("time_points") or []
                if tps:
                    L.append("- 访视时点：" + "、".join(str(t) for t in tps))

            if et == "cmh":
                strata = pr.get("strata") or []
                if pr.get("strata_column"):
                    L.append(f"- 分层因子：`{pr['strata_column']}`"
                             f"（{len(strata)} 层纳入合并）")
                else:
                    L.append("- 分层因子：未指定，本次按未分层计算")
                if len(strata) > 1:
                    _gs = pr.get("groups") or []
                    _g_ref = str(_gs[0].get("group")) if _gs else "对照组"
                    _g_exp = (str(_gs[1].get("group"))
                              if len(_gs) > 1 else "试验组")
                    L.append("")
                    L.append("**各层事件分布**")
                    L.append("")
                    L.append(f"| 层 | 例数 | {_g_exp} 事件/例数 | "
                             f"{_g_ref} 事件/例数 | 层内 OR |")
                    L.append("| :--- | ---: | :--- | :--- | ---: |")
                    for s in strata:
                        L.append(
                            f"| {s.get('stratum', '')} | {s.get('n', '-')} "
                            f"| {s.get('exposed_events', '-')}/"
                            f"{s.get('exposed_n', '-')} "
                            f"| {s.get('reference_events', '-')}/"
                            f"{s.get('reference_n', '-')} "
                            f"| {_v(s.get('or'), 3)} |")
                    L.append("")
                if pr.get("dropped_strata"):
                    L.append("- 未纳入合并的层："
                             + "、".join(str(x) for x in pr["dropped_strata"]))

            if et == "psm":
                L.append(f"- 匹配方式：按 logit 倾向性评分 1:1 无放回"
                         f"最近邻匹配，卡钳 {_v(pr.get('caliper'), 3)}")
                L.append(f"- 匹配结果：{pr.get('matched_pairs', '-')} 对"
                         f"（{pr.get('n_after_matching', '-')} 例）进入分析；"
                         f"匹配前 {pr.get('n_before_matching', '-')} 例中有 "
                         f"{pr.get('n_unmatched', '-')} 例未匹配上而被排除，"
                         f"匹配人群与全分析集不同，结论外推须谨慎")

            if et == "iptw":
                L.append(f"- 加权方式：稳定化逆概率处理加权；有效样本量 ESS "
                         f"{_v(pr.get('effective_sample_size'), 1)}"
                         f"（原始 {pr.get('n_used', '-')} 例）")
                wr = pr.get("weight_range")
                if wr:
                    L.append(f"- 权重截尾：按 1%~99% 分位截至 "
                             f"{_v(wr[0], 3)} ~ {_v(wr[1], 3)}，共 "
                             f"{pr.get('n_truncated', 0)} 例权重被截尾"
                             f"（截尾前最大权重 "
                             f"{_v(pr.get('weight_max_raw'), 3)}）")

            bal = pr.get("balance") or []
            if bal:
                lab = "匹配后" if et == "psm" else "加权后"
                L.append("")
                L.append("**协变量均衡性（标准化均差 SMD）**")
                L.append("")
                L.append(f"| 协变量 | 处理前 SMD | {lab} SMD | 是否均衡 |")
                L.append("| :--- | ---: | ---: | :--- |")
                for b in bal:
                    aft = b.get("smd_after")
                    if aft is None:
                        ok = "无法计算"
                    else:
                        ok = "均衡" if abs(float(aft)) < 0.1 else "未均衡"
                    L.append(f"| {b.get('covariate', '')} "
                             f"| {_v(b.get('smd_before'), 3)} "
                             f"| {_v(aft, 3)} | {ok} |")
                L.append("")
                L.append("  注：习惯以 |SMD| < 0.1 判断组间均衡；"
                         "仍未均衡的协变量提示残余混杂，"
                         "该效应估计的因果解释须谨慎。")

            terms = pr.get("terms") or []
            if terms:
                # Logistic 的系数需同时给出 exp(β)（即 OR），
                # 否则读者无法直接引用；线性类模型只报 β。
                expo = any((t or {}).get("exp_coef") is not None
                           for t in terms)
                L.append("")
                L.append("**模型系数**")
                L.append("")
                if expo:
                    L.append("| 变量 | 系数 β | 标准误 | exp(β) | "
                             "95%CI | P 值 |")
                    L.append("| :--- | ---: | ---: | ---: | :--- | ---: |")
                else:
                    L.append("| 变量 | 系数 β | 标准误 | 95%CI | P 值 |")
                    L.append("| :--- | ---: | ---: | :--- | ---: |")
                for t in terms:
                    ci = t.get("exp_ci") if expo else t.get("coef_ci")
                    cis = f"{ci[0]:.3f} ~ {ci[1]:.3f}" if ci else "-"
                    pvt = t.get("p_value")
                    ps = "-" if pvt is None else f"{pvt:.4f}"
                    base = (f"| {t.get('term', '')} | {_v(t.get('coef'), 3)} "
                            f"| {_v(t.get('se'), 3)} ")
                    if expo:
                        base += f"| {_v(t.get('exp_coef'), 3)} "
                    L.append(base + f"| {cis} | {ps} |")
                L.append("")

        L.append("")
        sn, sv = pr.get("statistic_name"), pr.get("statistic")
        if sv is not None:
            L.append(f"**检验统计量：** {sn} = {sv:.4f}")
        # 计数终点在 scipy 缺失时 p_value 可能为 None，不能直接格式化
        pv = pr.get("p_value")
        if pv is None:
            L.append("**P 值：** 【需提供】（未能完成假设检验）")
        else:
            L.append(f"**P 值：** {pv:.4f}"
                     f"（{'差异有统计学意义' if pr.get('significant') else '差异无统计学意义'}）")
        L.append("")

        # 方法偏离必须在结果章节显式披露，不能只留在返回值里
        devs = result.get("method_deviation") or []
        if devs:
            L.append("### 分析方法偏离说明")
            L.append("")
            L.append("| 偏离类型 | 说明 |")
            L.append("| :--- | :--- |")
            for d in devs:
                detail = str(d.get("detail", "")).replace("|", "／")
                L.append(f"| {d.get('type', '')} | {detail} |")
            L.append("")
            L.append("上述偏离依 ICH E9 要求如实披露，"
                     "结论解释时须一并考虑其影响。")
            L.append("")

        sec = result.get("secondary") or []
        if sec:
            L.append("### 次要终点分析")
            L.append("")
            # 必须披露实际使用的数据列：终点描述由 LLM 生成、
            # 与列名不同名（「死亡发生率」→「全因死亡」列），
            # 且描述在表中被截断，不列出列名则审阅者无从核验
            # 这条匹配是否正确 —— 属 CSR 可审计性缺口。
            # 主要终点侧 correlation 分支已披露 x_column/y_column，
            # 此处对齐同一约定。
            L.append("| 终点 | 数据列 | 检验方法 | 组1 | 组2 | P 值 | 结论 |")
            L.append("| :--- | :--- | :--- | :--- | :--- | ---: | :--- |")
            for s in sec:
                gs = s.get("groups", [])
                # 次要终点可能是任意一种终点类型，
                # 原实现只认二分类与均值±标准差，其余类型会 KeyError
                def _fmt(g):
                    et_s = s.get("endpoint_type")
                    if et_s == "binary" and g.get("rate") is not None:
                        return f"{g['rate']*100:.1f}% ({g['events']}/{g['n']})"
                    if et_s == "count" and g.get("rate") is not None:
                        return f"{g['rate']:.4f} ({g['events']}/{g['n']})"
                    if et_s == "survival":
                        mt = g.get("median_time")
                        return (f"{g.get('events', 0)}/{g['n']}"
                                + ("" if mt is None else f"，中位 {mt:.1f}"))
                    if g.get("mean") is not None:
                        sd = g.get("sd")
                        return (f"{g['mean']:.2f}±{sd:.2f}" if sd is not None
                                else f"{g['mean']:.2f}")
                    return f"n={g.get('n', 0)}"
                v1 = _fmt(gs[0]) if len(gs) > 0 else "-"
                v2 = _fmt(gs[1]) if len(gs) > 1 else "-"
                pv_s = s.get("p_value")
                pv_txt = "【需提供】" if pv_s is None else f"{pv_s:.4f}"
                # endpoint_column 由 run() 的次要终点循环写入；理论上必有值，
                # 但表格渲染不得因缺键抛 KeyError 而毁掉整份 CSR
                ep_c = str(s.get("endpoint_column") or "-").replace("|", "／")
                # 描述里的 | 会破坏表格结构，与「未纳入」表同样处理
                ep_d = str(s.get("endpoint_desc", ""))[:26].replace("|", "／")
                L.append(
                    f"| {ep_d} | `{ep_c}` | {s['method']} "
                    f"| {v1} | {v2} | {pv_txt} "
                    f"| {'有意义' if s.get('significant') else '无意义'} |"
                )
            L.append("")
            if any(len(x.get("groups", [])) > 2 for x in sec):
                L.append("注：组数超过 2 的次要终点，表中仅列出前两组的描述统计，"
                         "P 值对应全部组别的整体检验。")
                L.append("")

        # 未能分析的次要终点必须留痕，否则 CSR 会看不出终点缺失
        skipped = result.get("skipped_endpoints") or []
        if skipped:
            L.append("### 未纳入分析的次要终点")
            L.append("")
            L.append("| 终点 | 未纳入原因 |")
            L.append("| :--- | :--- |")
            for s in skipped:
                rsn = str(s.get("reason", "")).replace("|", "／")
                L.append(f"| {str(s.get('endpoint', ''))[:40]} | {rsn} |")
            L.append("")

        figs = result.get("figures") or []
        if figs:
            L.append("### 统计图表")
            L.append("")
            for f in figs:
                fname = Path(f['path']).name
                if image_url_prefix:
                    # 图片语法独占一行：前端渲染为 <img>，DOCX 渲染器嵌入图片
                    L.append(f"![{f['caption']}]({image_url_prefix}{fname})")
                    L.append("")
                else:
                    L.append(f"- {f['caption']}：`{fname}`")
            L.append("")
        return "\n".join(L)
