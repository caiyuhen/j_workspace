"""
研究快照提取器 (Study Snapshot Extractor)

从论文元数据（标题/摘要/正文片段）中基于规则+可选 LLM 提取研究特征快照：
  - PICO
  - 随机化方法
  - 盲法
  - 主要结局显著性
  - 结论立场 (Yes/No/Mixed/Neutral)
  - Cochrane RoB 2.0 七域粗判
  - GRADE 证据等级/评分

提供两个入口：
  1. extract(paper, pico=None, *, llm=None)  async 主入口，规则 + 可选 LLM 补充
  2. extract_rules_only(paper, pico=None)    sync 纯规则入口，零延迟立即返回

设计原则：所有方法均为 @staticmethod / @classmethod，不持有实例状态，
可在任意后端进程中直接 import 调用，无需初始化上下文。
"""
import re
from typing import Any, Dict, List, Optional, Tuple


# ============================================================
# 正则表达式库（编译一次，全局复用）
# ============================================================

_RANDOMIZATION_PATTERNS = [
    (re.compile(r"\brandomi[sz]ed\b", re.IGNORECASE), "randomized"),
    (re.compile(r"\brandom(?:ly)?\s*(?:assign(?:ed|ment)?|allocat(?:ed|ion)?)\b", re.IGNORECASE), "random_allocation"),
    (re.compile(r"\bblock\s*random(?:i[sz]ation)?\b", re.IGNORECASE), "block_randomization"),
    (re.compile(r"\bstratif(?:y|ied|ication)\b", re.IGNORECASE), "stratified_randomization"),
    (re.compile(r"\bcluster\s*random(?:i[sz]ation)?\b", re.IGNORECASE), "cluster_randomization"),
    (re.compile(r"\bpermutation\s*block\b", re.IGNORECASE), "permutation_block"),
    (re.compile(r"\bcomputer(?:\-|\s)?generat(?:ed|ion)?\b", re.IGNORECASE), "computer_generated"),
    (re.compile(r"\bminimi[sz]ation\b", re.IGNORECASE), "minimization"),
    (re.compile(r"\bquasi\s*\-?random", re.IGNORECASE), "quasi_random"),
]

_RANDOMIZATION_LABELS = {
    "randomized": "随机对照（一般）",
    "random_allocation": "随机分配",
    "block_randomization": "区组随机",
    "stratified_randomization": "分层随机",
    "cluster_randomization": "整群随机",
    "permutation_block": "排列区组",
    "computer_generated": "计算机生成",
    "minimization": "最小化法",
    "quasi_random": "半随机/准随机",
}

_BLINDING_PATTERNS = [
    (re.compile(r"\bdouble\s*\-?\s*blind(?:ed|ing)?\b", re.IGNORECASE), "double_blind"),
    (re.compile(r"\bmask(?:ed|ing)\b.*\bdouble\b|\bdouble\b.*\bmask(?:ed|ing)\b", re.IGNORECASE), "double_blind"),
    (re.compile(r"\bsingle\s*\-?\s*blind(?:ed|ing)?\b", re.IGNORECASE), "single_blind"),
    (re.compile(r"\bmask(?:ed|ing)\b.*\bsingle\b|\bsingle\b.*\bmask(?:ed|ing)\b", re.IGNORECASE), "single_blind"),
    (re.compile(r"\btriple\s*\-?\s*blind(?:ed|ing)?\b", re.IGNORECASE), "triple_blind"),
    (re.compile(r"\bopen\s*\-?\s*label(?:led)?\b", re.IGNORECASE), "open_label"),
    (re.compile(r"\bunblind(?:ed|ing)?\b", re.IGNORECASE), "unblinded"),
    (re.compile(r"\bno\s*blind(?:ed|ing)?\b", re.IGNORECASE), "unblinded"),
    (re.compile(r"\bblind(?:ed|ing)\b", re.IGNORECASE), "blinded_unspecified"),
    (re.compile(r"\bsham\b", re.IGNORECASE), "sham_control"),
    (re.compile(r"\bplacebo\s*\-?\s*control(?:led)?\b", re.IGNORECASE), "placebo_controlled"),
]

_BLINDING_LABELS = {
    "double_blind": "双盲",
    "single_blind": "单盲",
    "triple_blind": "三盲",
    "open_label": "开放标签",
    "unblinded": "非盲法",
    "blinded_unspecified": "盲法（未说明类型）",
    "sham_control": "假对照/模拟对照",
    "placebo_controlled": "安慰剂对照",
}

_P_VALUE_PATTERN = re.compile(
    r"\bP\s*(?:=|<|>|≤|≥)\s*([0-9]*(?:\.[0-9]+)?(?:[eE]\s*[+\-]?\s*[0-9]+)?|ns|not\s*significant)",
    re.IGNORECASE,
)

_CI_PATTERN = re.compile(
    r"(?:95\s*%?\s*)?CI\s*[:=]?\s*[\[\(\{]\s*([+\-]?[0-9]+(?:\.[0-9]+)?)\s*[,;–—\-]\s*([+\-]?[0-9]+(?:\.[0-9]+)?)\s*[\]\)\}]",
    re.IGNORECASE,
)

_EFFECT_RATIO_PATTERN = re.compile(
    r"\b(HR|OR|RR|RD|MD|SMD)\s*(?:=|:)\s*([+\-]?[0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)

_CONCLUSION_POSITIVE = [
    r"benefit", r"beneficial", r"superior", r"improve", r"improved", r"improvement",
    r"reduce", r"reduced", r"reduction", r"decrease", r"decreased", r"effective",
    r"efficacy", r"efficacious", r"better", r"significant(?:ly)?\s*(?:better|improve|reduce|lower|higher|increase)",
    r"favorable", r"favourable", r"promising", r"success", r"successful",
    r"outperform", r"outperformed", r"greater", r"higher\s*response",
    r"non\s*\-?\s*inferior", r"noninferior",
]

_CONCLUSION_NEGATIVE = [
    r"no\s*difference", r"not\s*significant", r"no\s*significant", r"similar",
    r"comparable", r"no\s*effect", r"ineffective", r"failed", r"failure",
    r"no\s*benefit", r"not\s*better", r"not\s*superior", r"inferior",
    r"no\s*improvement", r"no\s*reduction",
]

_CONCLUSION_MIXED = [
    r"mixed", r"inconclusive", r"inconsistent", r"conflicting", r"uncertain",
    r"unclear", r"further\s*research", r"larger\s*study", r"need\s*more\s*data",
]

_POSITIVE_RE = re.compile(r"\b(" + "|".join(_CONCLUSION_POSITIVE) + r")\b", re.IGNORECASE)
_NEGATIVE_RE = re.compile(r"\b(" + "|".join(_CONCLUSION_NEGATIVE) + r")\b", re.IGNORECASE)
_MIXED_RE = re.compile(r"\b(" + "|".join(_CONCLUSION_MIXED) + r")\b", re.IGNORECASE)

_CONCLUSION_CN_POSITIVE = [
    "优于", "有效", "疗效", "改善", "降低", "减少", "提高", "增加",
    "显著", "获益", "受益", "成功", "较好", "更好", "非劣效",
]
_CONCLUSION_CN_NEGATIVE = [
    "无差异", "无显著", "无统计学", "相似", "相当", "无效", "未显著",
    "未见", "没有改善", "没有降低",
]
_CONCLUSION_CN_MIXED = [
    "混合", "不确定", "不一致", "矛盾", "需进一步", "尚需",
]

_CN_POSITIVE_RE = re.compile(r"(" + "|".join(_CONCLUSION_CN_POSITIVE) + r")")
_CN_NEGATIVE_RE = re.compile(r"(" + "|".join(_CONCLUSION_CN_NEGATIVE) + r")")
_CN_MIXED_RE = re.compile(r"(" + "|".join(_CONCLUSION_CN_MIXED) + r")")

_FULL_TEXT_INDICATORS = [
    r"full\s*text", r"full\-text", r"pdf\s*available",
    r"methods:", r"materials\s*and\s*methods", r"introduction",
    r"discussion", r"reference", r"acknowledg",
]
_FULL_TEXT_RE = re.compile(r"\b(" + "|".join(_FULL_TEXT_INDICATORS) + r")\b", re.IGNORECASE)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


# ============================================================
# Cochrane RoB 2.0 七域定义
# ============================================================

_ROB_7_DOMAINS = [
    {"id": "D1", "name": "随机过程偏倚", "name_en": "Bias arising from the randomization process"},
    {"id": "D2", "name": "偏离预期干预偏倚", "name_en": "Bias due to deviations from intended interventions"},
    {"id": "D3", "name": "缺失结局数据偏倚", "name_en": "Bias due to missing outcome data"},
    {"id": "D4", "name": "结局测量偏倚", "name_en": "Bias in measurement of the outcome"},
    {"id": "D5", "name": "报告结果选择偏倚", "name_en": "Bias in selection of the reported result"},
    {"id": "D6", "name": "其他偏倚", "name_en": "Other bias"},
    {"id": "D7", "name": "整体偏倚风险", "name_en": "Overall risk of bias"},
]


class SnapshotExtractor:
    """研究快照独立提取器（无状态，纯 static/classmethod）"""

    # ============================================================
    # 内部工具方法
    # ============================================================

    @staticmethod
    def _get_text(paper: Dict[str, Any]) -> str:
        """从 paper dict 中提取可用文本（摘要+标题），顺序拼接。"""
        parts: List[str] = []
        title = paper.get("title") or ""
        abstract = paper.get("abstract") or paper.get("summary") or ""
        full_text = paper.get("full_text") or paper.get("body") or paper.get("content") or ""
        conclusions = paper.get("conclusions") or paper.get("conclusion") or ""
        methods = paper.get("methods") or paper.get("methodology") or ""
        results = paper.get("results") or ""
        for seg in (title, abstract, full_text, methods, results, conclusions):
            if seg:
                s = str(seg).strip()
                if s:
                    parts.append(s)
        return "\n".join(parts)

    @staticmethod
    def _has_cjk(text: str) -> bool:
        return bool(_CJK_RE.search(text or ""))

    @staticmethod
    def _parse_p_value(raw: str) -> Tuple[Optional[float], Optional[str]]:
        """解析 P 值匹配文本，返回 (数值, 比较符方向提示)。"""
        raw = (raw or "").strip().lower()
        if raw in ("ns", "not significant", "n.s."):
            return None, "ns"
        try:
            val = float(raw)
            return val, None
        except (TypeError, ValueError):
            return None, None

    # ============================================================
    # 1) 随机化方法提取
    # ============================================================

    @staticmethod
    def extract_randomization(text: str) -> Dict[str, Any]:
        """
        基于正则匹配随机化关键词。
        返回 {"detected": bool, "labels": [...], "raw_matches": [...], "is_rct_like": bool}
        """
        labels: List[str] = []
        raw: List[str] = []
        seen = set()
        for pattern, key in _RANDOMIZATION_PATTERNS:
            for m in pattern.finditer(text or ""):
                if key not in seen:
                    seen.add(key)
                    labels.append(key)
                matched = m.group(0)
                if matched not in raw:
                    raw.append(matched)
        is_rct_like = any(k in seen for k in (
            "randomized", "random_allocation", "block_randomization",
            "stratified_randomization", "cluster_randomization",
            "permutation_block", "computer_generated", "minimization",
        ))
        labeled = [{"key": k, "label": _RANDOMIZATION_LABELS.get(k, k)} for k in labels]
        return {
            "detected": bool(labels),
            "labels": labeled,
            "label_keys": labels,
            "raw_matches": raw,
            "is_rct_like": is_rct_like,
        }

    # ============================================================
    # 2) 盲法提取
    # ============================================================

    @staticmethod
    def extract_blinding(text: str) -> Dict[str, Any]:
        """
        基于正则匹配盲法关键词。
        返回 {"detected": bool, "labels": [...], "raw_matches": [...]}
        """
        labels: List[str] = []
        raw: List[str] = []
        seen = set()
        for pattern, key in _BLINDING_PATTERNS:
            for m in pattern.finditer(text or ""):
                if key not in seen:
                    seen.add(key)
                    labels.append(key)
                matched = m.group(0)
                if matched not in raw:
                    raw.append(matched)
        labeled = [{"key": k, "label": _BLINDING_LABELS.get(k, k)} for k in labels]
        return {
            "detected": bool(labels),
            "labels": labeled,
            "label_keys": labels,
            "raw_matches": raw,
            "has_double_blind": "double_blind" in seen,
            "has_single_blind": "single_blind" in seen,
            "is_open_label": "open_label" in seen or "unblinded" in seen,
        }

    # ============================================================
    # 3) 显著性提取
    # ============================================================

    @classmethod
    def extract_significance(cls, text: str) -> Dict[str, Any]:
        """
        抓取 P 值、95% CI 是否跨 null（0 或 1，取决于效应量类型）、
        HR/OR/RR 点估计与区间，汇总为三档：
          sig_positive  - 显著且方向有利（效应量远离 null）
          sig_negative  - 显著但方向不利（通常不出现，保留位）
          not_significant - 不显著（P≥0.05 或 CI 跨 null）
        返回 {"level": ..., "p_values": [...], "ci_intervals": [...], "effect_ratios": [...]}
        """
        p_values: List[Dict[str, Any]] = []
        for m in _P_VALUE_PATTERN.finditer(text or ""):
            full = m.group(0)
            raw_val = m.group(1)
            direction = None
            if "<" in full or "≤" in full:
                direction = "lt"
            elif ">" in full or "≥" in full:
                direction = "gt"
            val, hint = cls._parse_p_value(raw_val)
            p_values.append({
                "raw": full,
                "value": val,
                "direction": direction,
                "hint": hint,
            })

        ci_intervals: List[Dict[str, Any]] = []
        for m in _CI_PATTERN.finditer(text or ""):
            try:
                lo = float(m.group(1))
                hi = float(m.group(2))
                if lo > hi:
                    lo, hi = hi, lo
            except (TypeError, ValueError):
                continue
            crosses_null_one = (lo <= 1.0 <= hi)
            crosses_null_zero = (lo <= 0.0 <= hi)
            ci_intervals.append({
                "raw": m.group(0),
                "low": lo,
                "high": hi,
                "crosses_null_1": crosses_null_one,
                "crosses_null_0": crosses_null_zero,
            })

        effect_ratios: List[Dict[str, Any]] = []
        for m in _EFFECT_RATIO_PATTERN.finditer(text or ""):
            metric = m.group(1).upper()
            try:
                val = float(m.group(2))
            except (TypeError, ValueError):
                continue
            effect_ratios.append({
                "metric": metric,
                "value": val,
                "favorable_direction": (
                    (metric in ("HR", "OR", "RR") and val < 1.0)
                    or (metric in ("RD", "MD", "SMD") and val > 0.0)
                ),
            })

        has_sig_p = False
        for p in p_values:
            if p["hint"] == "ns":
                continue
            if p["value"] is not None:
                if p["value"] < 0.05 or p["direction"] == "lt":
                    has_sig_p = True
                    break
            elif p["direction"] == "lt":
                has_sig_p = True
                break

        all_ci_not_cross = bool(ci_intervals) and all(
            (not c["crosses_null_1"]) and (not c["crosses_null_0"])
            for c in ci_intervals
        )
        any_ci_cross = any(c["crosses_null_1"] or c["crosses_null_0"] for c in ci_intervals)

        any_favorable_ratio = any(e["favorable_direction"] for e in effect_ratios)

        if has_sig_p or all_ci_not_cross:
            if any_favorable_ratio or not effect_ratios:
                level = "sig_positive"
            else:
                level = "sig_negative"
        elif any_ci_cross or (not p_values and not ci_intervals):
            level = "not_significant"
        else:
            level = "not_significant"

        return {
            "level": level,
            "p_values": p_values,
            "ci_intervals": ci_intervals,
            "effect_ratios": effect_ratios,
            "has_significant_p": has_sig_p,
            "has_ci_not_crossing_null": all_ci_not_cross,
        }

    # ============================================================
    # 4) 结论立场四分类
    # ============================================================

    @classmethod
    def extract_conclusion_position(
        cls, text: str, significance: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        基于效应量符号 + 结论关键词，四分类：
          Yes     - 明确获益/优效/改善/降低（正面结论）
          No      - 明确无差异/无效/不优效（负面结论）
          Mixed   - 结论不一致/混合/不确定/需进一步研究
          Neutral - 信息不足，无法判断
        """
        sig = significance or cls.extract_significance(text)
        sig_level = sig.get("level", "not_significant")

        t = text or ""
        has_cjk = cls._has_cjk(t)

        pos_matches: List[str] = []
        neg_matches: List[str] = []
        mixed_matches: List[str] = []

        if has_cjk:
            for m in _CN_POSITIVE_RE.findall(t):
                pos_matches.append(m)
            for m in _CN_NEGATIVE_RE.findall(t):
                neg_matches.append(m)
            for m in _CN_MIXED_RE.findall(t):
                mixed_matches.append(m)
        else:
            for m in _POSITIVE_RE.finditer(t):
                pos_matches.append(m.group(0))
            for m in _NEGATIVE_RE.finditer(t):
                neg_matches.append(m.group(0))
            for m in _MIXED_RE.finditer(t):
                mixed_matches.append(m.group(0))

        pos_count = len(pos_matches)
        neg_count = len(neg_matches)
        mixed_count = len(mixed_matches)

        if mixed_count > 0 and mixed_count >= max(pos_count, neg_count):
            position = "Mixed"
        elif sig_level == "not_significant" and neg_count >= pos_count:
            position = "No"
        elif sig_level in ("sig_positive", "sig_negative") and pos_count > 0:
            position = "Yes"
        elif pos_count > neg_count:
            position = "Yes"
        elif neg_count > pos_count:
            position = "No"
        elif pos_count == 0 and neg_count == 0 and mixed_count == 0:
            position = "Neutral"
        else:
            position = "Neutral"

        return {
            "position": position,
            "positive_matches": pos_matches,
            "negative_matches": neg_matches,
            "mixed_matches": mixed_matches,
            "based_on_significance": sig_level,
        }

    # ============================================================
    # 5) Cochrane RoB 七域粗判
    # ============================================================

    @classmethod
    def extract_cochrane_rob_7(
        cls, text: str, rand_info: Optional[Dict[str, Any]] = None,
        blind_info: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        RoB 2.0 七域粗判（规则启发式）：
          - 无信息默认 some_concerns
          - 随机规则匹配到 → D1（随机过程）low
          - 双盲匹配到 → D2（偏离干预）+ D4（结局测量）low
          - 开放标签 → D2/D4 some_concerns ~ high
        返回 [{id, name, level, justification}, ...]
        """
        rand = rand_info or cls.extract_randomization(text)
        blind = blind_info or cls.extract_blinding(text)

        def _mk(domain: Dict[str, Any], level: str, just: str) -> Dict[str, Any]:
            return {
                "id": domain["id"],
                "name": domain["name"],
                "name_en": domain["name_en"],
                "level": level,
                "justification": just,
            }

        domains: List[Dict[str, Any]] = []

        # D1 随机过程
        if rand.get("is_rct_like"):
            raw_samples = ", ".join(rand.get("raw_matches", [])[:3]) or "随机关键词命中"
            d1_level = "low"
            d1_just = f"匹配到随机化方法描述: {raw_samples}"
        else:
            d1_level = "some_concerns"
            d1_just = "未检测到明确的随机化方法描述，基于规则默认 some_concerns"
        domains.append(_mk(_ROB_7_DOMAINS[0], d1_level, d1_just))

        # D2 偏离干预
        if blind.get("has_double_blind"):
            d2_level = "low"
            d2_just = "检测到双盲描述，偏离预期干预风险低"
        elif blind.get("is_open_label"):
            d2_level = "some_concerns"
            d2_just = "检测到开放标签/非盲法，可能存在偏离干预偏倚"
        else:
            d2_level = "some_concerns"
            d2_just = "盲法信息不足，默认 some_concerns"
        domains.append(_mk(_ROB_7_DOMAINS[1], d2_level, d2_just))

        # D3 缺失结局数据
        domains.append(_mk(
            _ROB_7_DOMAINS[2], "some_concerns",
            "摘要层面通常不报告缺失数据细节，默认 some_concerns；需查全文判断",
        ))

        # D4 结局测量
        if blind.get("has_double_blind"):
            d4_level = "low"
            d4_just = "检测到双盲描述，结局测量偏倚风险低"
        elif blind.get("is_open_label"):
            d4_level = "some_concerns"
            d4_just = "开放标签/非盲法下主观结局可能受测量偏倚影响"
        else:
            d4_level = "some_concerns"
            d4_just = "盲法信息不足，默认 some_concerns"
        domains.append(_mk(_ROB_7_DOMAINS[3], d4_level, d4_just))

        # D5 选择性报告
        domains.append(_mk(
            _ROB_7_DOMAINS[4], "some_concerns",
            "摘要层面无法核实方案注册与报告一致性，默认 some_concerns",
        ))

        # D6 其他偏倚
        domains.append(_mk(
            _ROB_7_DOMAINS[5], "some_concerns",
            "摘要层面信息有限，默认 some_concerns",
        ))

        # D7 整体：任一域 high → 整体 high；≥2 个 some_concerns → some_concerns；否则 low
        non_overall = domains[:6]
        any_high = any(d["level"] == "high" for d in non_overall)
        some_count = sum(1 for d in non_overall if d["level"] == "some_concerns")
        if any_high:
            overall_level = "high"
            overall_just = "存在 high 级别的偏倚域，整体偏倚风险高"
        elif some_count >= 3:
            overall_level = "some_concerns"
            overall_just = f"{some_count} 个域存在 some_concerns，整体存在一定担忧"
        elif some_count >= 1:
            overall_level = "some_concerns"
            overall_just = f"{some_count} 个域存在 some_concerns"
        else:
            overall_level = "low"
            overall_just = "所有可评估域均为 low，整体偏倚风险低"
        domains.append(_mk(_ROB_7_DOMAINS[6], overall_level, overall_just))

        return domains

    # ============================================================
    # 6) GRADE 等级计算
    # ============================================================

    @classmethod
    def calculate_grade(
        cls, rand_info: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        基于是否 RCT 推断 study_type，其他因素默认 none/False。
        尝试调用 GradeService，失败时降级为规则内联计算（避免 import 时未就绪）。
        返回 {"level": "High|Moderate|Low|Very Low", "score": 1..4, "source": ...}
        """
        is_rct = bool(rand_info and rand_info.get("is_rct_like"))
        study_type = "RCT" if is_rct else "observational"
        score = 4 if is_rct else 2
        source = "rules_inline"
        try:
            from backend.modules.grade_assessment.service import GradeService
            svc = GradeService()
            calc = svc.calculate_quality(
                study_type=study_type,
                risk_of_bias="none",
                inconsistency="none",
                indirectness="none",
                imprecision="none",
                publication_bias="none",
                large_effect=False,
                dose_response=False,
                plausible_confounding=False,
            )
            score = int(calc.get("score", score))
            raw_level = (calc.get("label_en") or calc.get("level") or "").lower()
            source = "GradeService"
        except Exception:
            raw_level = ""

        if raw_level in ("high",):
            level_en = "High"
        elif raw_level in ("moderate",):
            level_en = "Moderate"
        elif raw_level in ("low",):
            level_en = "Low"
        elif raw_level in ("very_low", "very low", "very-low"):
            level_en = "Very Low"
        else:
            if score >= 4:
                level_en = "High"
            elif score == 3:
                level_en = "Moderate"
            elif score == 2:
                level_en = "Low"
            else:
                level_en = "Very Low"

        return {
            "level": level_en,
            "score": score,
            "study_type_mapped": study_type,
            "source": source,
        }

    # ============================================================
    # 7) has_full_text 与 source_tag 推断
    # ============================================================

    @staticmethod
    def detect_full_text(paper: Dict[str, Any], text: str) -> bool:
        """粗判是否具备全文级文本量。"""
        if paper.get("full_text") or paper.get("body"):
            return True
        explicit = paper.get("has_full_text")
        if isinstance(explicit, bool):
            return explicit
        if _FULL_TEXT_RE.search(text or "") and len(text or "") > 2500:
            return True
        return len(text or "") > 4000

    @staticmethod
    def detect_source_tag(paper: Dict[str, Any]) -> str:
        """根据 paper 字段推断来源标签。"""
        if paper.get("pmid") or str(paper.get("url") or "").find("pubmed") >= 0:
            return "pubmed"
        if paper.get("doi"):
            return "doi"
        if paper.get("source"):
            return str(paper["source"]).lower()
        if paper.get("db") or paper.get("database"):
            return str(paper.get("db") or paper.get("database")).lower()
        return "unknown"

    # ============================================================
    # 纯规则同步入口
    # ============================================================

    @classmethod
    def extract_rules_only(
        cls, paper: Dict[str, Any], pico: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        纯规则同步入口：任何后端可立即调用，无需等待 LLM。
        返回 study_snapshot 结构字典。
        """
        text = cls._get_text(paper)

        rand_info = cls.extract_randomization(text)
        blind_info = cls.extract_blinding(text)
        sig_info = cls.extract_significance(text)
        conc_info = cls.extract_conclusion_position(text, sig_info)
        rob_7 = cls.extract_cochrane_rob_7(text, rand_info, blind_info)
        grade = cls.calculate_grade(rand_info)
        has_ft = cls.detect_full_text(paper, text)
        source_tag = cls.detect_source_tag(paper)

        pico_out = pico if isinstance(pico, dict) else {
            "P": paper.get("population") or "",
            "I": paper.get("intervention") or "",
            "C": paper.get("comparison") or "",
            "O": paper.get("outcome") or "",
        }

        return {
            "pico": pico_out,
            "randomization_method": {
                "labels": rand_info.get("labels", []),
                "label_keys": rand_info.get("label_keys", []),
                "is_rct_like": rand_info.get("is_rct_like", False),
                "raw_matches": rand_info.get("raw_matches", []),
            },
            "blinding_method": {
                "labels": blind_info.get("labels", []),
                "label_keys": blind_info.get("label_keys", []),
                "has_double_blind": blind_info.get("has_double_blind", False),
                "is_open_label": blind_info.get("is_open_label", False),
                "raw_matches": blind_info.get("raw_matches", []),
            },
            "primary_outcome_significance": sig_info,
            "conclusion_position": conc_info.get("position", "Neutral"),
            "conclusion_position_detail": conc_info,
            "cochrane_rob_7_domains": rob_7,
            "grade_level": grade["level"],
            "grade_score": grade["score"],
            "grade_detail": grade,
            "has_full_text": has_ft,
            "source_tag": source_tag,
            "extraction_method": "rules_only",
        }

    # ============================================================
    # 异步主入口（规则 + 可选 LLM 补充）
    # ============================================================

    @classmethod
    async def extract(
        cls,
        paper: Dict[str, Any],
        pico: Optional[Dict[str, Any]] = None,
        *,
        llm: Any = None,
    ) -> Dict[str, Any]:
        """
        对外主入口：先跑规则取 base，如提供 llm 则对关键字段做 LLM 复核/补充。
        llm 需暴露 async ask(user, system=...) -> str 或 async generate(prompt, ...) -> str。
        失败时静默降级为纯规则结果，保证始终返回结构完整的快照。
        """
        base = cls.extract_rules_only(paper, pico)

        if llm is None:
            return base

        try:
            llm_result = await cls._llm_refine(base, paper, llm)
            if llm_result and isinstance(llm_result, dict):
                base.update({k: v for k, v in llm_result.items() if v is not None})
            base["extraction_method"] = "rules_plus_llm"
        except Exception:
            base["extraction_method"] = "rules_only"
            return base

        return base

    @classmethod
    async def _llm_refine(
        cls, base: Dict[str, Any], paper: Dict[str, Any], llm: Any,
    ) -> Dict[str, Any]:
        """LLM 复核关键字段（conclusion_position / grade_level / rob 7 简述）。"""
        title = paper.get("title") or ""
        abstract = paper.get("abstract") or paper.get("summary") or ""

        system_prompt = (
            "你是医学证据评价专家。基于论文标题和摘要，对以下已提取的研究特征做复核。\n"
            "只返回 JSON，包含字段: conclusion_position, grade_level, grade_score，\n"
            "以及 conclusion_position_reason (≤30 字)。\n"
            "conclusion_position 取值 Yes/No/Mixed/Neutral。\n"
            "grade_level 取值 High/Moderate/Low/Very Low，grade_score 1-4。\n"
        )

        current_pos = base.get("conclusion_position", "Neutral")
        current_grade = base.get("grade_level", "Low")
        current_score = base.get("grade_score", 2)

        user_prompt = (
            f"标题: {title}\n"
            f"摘要: {abstract}\n\n"
            f"规则已提取:\n"
            f"  conclusion_position={current_pos}\n"
            f"  grade_level={current_grade}\n"
            f"  grade_score={current_score}\n\n"
            f"请复核并输出 JSON。"
        )

        text = ""
        try:
            if hasattr(llm, "ask") and callable(getattr(llm, "ask")):
                text = await llm.ask(user_prompt, system=system_prompt)
            elif hasattr(llm, "generate") and callable(getattr(llm, "generate")):
                text = await llm.generate(user_prompt, system=system_prompt)
        except Exception:
            return {}

        if not text:
            return {}

        try:
            import json
            cleaned = (text or "").strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
            if cleaned.endswith("```"):
                cleaned = cleaned.rsplit("```", 1)[0]
            cleaned = cleaned.strip()
            obj = json.loads(cleaned)
        except Exception:
            return {}

        updates: Dict[str, Any] = {}
        pos = str(obj.get("conclusion_position") or "").strip()
        if pos in ("Yes", "No", "Mixed", "Neutral"):
            updates["conclusion_position"] = pos
        gl = str(obj.get("grade_level") or "").strip()
        if gl in ("High", "Moderate", "Low", "Very Low"):
            updates["grade_level"] = gl
        try:
            gs = int(obj.get("grade_score", 0))
            if 1 <= gs <= 4:
                updates["grade_score"] = gs
        except (TypeError, ValueError):
            pass
        return updates
