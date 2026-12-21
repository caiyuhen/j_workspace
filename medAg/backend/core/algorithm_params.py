"""
算法参数集中注册表（Algorithm Params Registry）

对应《系统算法逐函数深度评估报告》§7.3「主线① 阈值 / 权重集中化 + 口径文档化」：
把此前散落在各业务模块内部的「魔数 / 阈值 / 权重」收敛为本模块的**唯一出处**，
使每个阈值都能在代码中定位到唯一来源，并支持关键标量项经环境变量覆盖。

分层（与报告的分层口径一致）：
  - A 统计与计算层：样本量默认假设、Meta 置信区间 z 值、观察性研究膨胀假设
  - B 智能与规则层：loop_checker 评分权重 / 最低达标分 / 占位符与空心阈值、
                    文献去重 / 标题解析 / 立场判定 / 参考文献解析阈值
  - C 基础设施与编排层：重试退避、限流间隔、token 折算系数、连接空闲阈值、
                        健康探活迟滞阈值

用法：
    from backend.core.algorithm_params import ALGORITHM_PARAMS as AP
    ...AP.alpha_default...

环境变量覆盖：
  标量项均支持 ``MEDAG_<NAME>`` 形式覆盖，例如
  ``MEDAG_ALPHA_DEFAULT=0.025``、``MEDAG_DEDUP_THRESHOLD=0.9``；
  未设置或解析失败时回落到本文件默认值。字典型权重（CHECK_WEIGHTS /
  CHECK_MIN_SCORE 等）不支持环境变量覆盖——其口径由本模块统一维护。

约束：
  1. 本模块**零业务依赖**（仅标准库 os），不得 import 任何业务模块，
     以避免引入循环依赖；
  2. 默认值一经变更即构成「算法口径变更」，须同步更新
     docs/算法口径说明.md，并复核相关回归测试；
  3. 各业务模块应 **re-export / 引用** 本模块的值，不得再写同名魔数。
"""
from __future__ import annotations

import os
from typing import Dict, List


def _env_float(name: str, default: float) -> float:
    """读取浮点型环境变量，缺失或非法时回落默认值。"""
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


def _env_int(name: str, default: int) -> int:
    """读取整型环境变量，缺失或非法时回落默认值。"""
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return int(default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        # 容忍 "3.0" 这类写法
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return int(default)


class AlgorithmParams:
    """全系统算法参数唯一出处（单例见文件末尾 ALGORITHM_PARAMS）。"""

    # ============================================================
    # A 统计与计算层
    # ============================================================
    # 样本量计算的默认假设（调用方未显式给出时使用）。
    alpha_default: float = _env_float("MEDAG_ALPHA_DEFAULT", 0.05)
    power_default: float = _env_float("MEDAG_POWER_DEFAULT", 0.80)
    dropout_rate_default: float = _env_float("MEDAG_DROPOUT_RATE_DEFAULT", 0.0)

    # 单臂单组率在未给出外部参照值 p0 时改用「估计精度法」的绝对误差半宽。
    # 0.10 即 95% CI 半宽约 ±10 个百分点（单臂描述性研究常用精度要求）。
    precision_half_width: float = _env_float("MEDAG_PRECISION_HALF_WIDTH", 0.10)

    # 观察性研究（真实世界研究）样本量膨胀的默认假设（RCT 公式会系统性低估）。
    #   confounder_r2: 暴露变量被协变量解释的比例 R²，VIF = 1/(1-R²)（Hsieh 1998）。
    #   ps_match_retention: 倾向性评分匹配后可保留的暴露组比例（常见 70%~90%）。
    confounder_r2: float = _env_float("MEDAG_CONFOUNDER_R2", 0.20)
    ps_match_retention: float = _env_float("MEDAG_PS_MATCH_RETENTION", 0.80)

    # Meta 分析 95% 置信区间 z 值（标准正态 97.5% 分位数）。
    meta_z_95: float = _env_float("MEDAG_META_Z_95", 1.959963984540054)

    # ============================================================
    # B 智能与规则层 —— 交付物质量检查（loop_checker）
    # ============================================================
    # 各检查项权重（用于计算总分，须合计为 1.0）。
    check_weights: Dict[str, float] = {
        "format_check": 0.10,
        "display_check": 0.10,
        "logic_check": 0.15,
        "quantity_check": 0.15,
        "method_result_check": 0.15,
        "no_mock_check": 0.15,
        "llm_supplement_check": 0.10,
        "hallucination_check": 0.06,
        "reference_check": 0.04,
    }

    # 各检查项的最低达标分（低于此分视为该维度不达标）。
    check_min_score: Dict[str, float] = {
        "format_check": 60.0,
        "display_check": 60.0,
        "logic_check": 70.0,
        "quantity_check": 70.0,
        "method_result_check": 65.0,
        "no_mock_check": 100.0,        # 任何 mock 痕迹都不可接受
        "llm_supplement_check": 60.0,
        "hallucination_check": 70.0,   # 关键维度：低于 70 视为不达标
        "reference_check": 80.0,       # 高特异性：任意一次「引用不可溯源」即不达标
    }

    # 关键维度：不达标时总分被「木桶原理」封顶。
    critical_checks: List[str] = [
        "no_mock_check",
        "quantity_check",
        "logic_check",
        "method_result_check",
        "hallucination_check",
        "reference_check",
        "llm_supplement_check",
    ]

    # 短板惩罚系数：某维度低于最低达标分时，按 (缺口 × 权重 × 系数) 额外扣总分。
    shortfall_penalty_factor: float = _env_float("MEDAG_SHORTFALL_PENALTY_FACTOR", 1.5)
    # 木桶封顶余量：总分不得超过「关键维度最低分 + 该余量」。
    bucket_cap_bonus: float = _env_float("MEDAG_BUCKET_CAP_BONUS", 10.0)
    # 总分通过阈值。
    pass_threshold: float = _env_float("MEDAG_PASS_THRESHOLD", 70.0)

    # 一票否决的分数阈值：no_mock_check 得分 ≤ 该值时总分封顶 50。
    mock_veto_score_threshold: float = _env_float("MEDAG_MOCK_VETO_SCORE_THRESHOLD", 60.0)

    # 占位符标记（【需提供…】样式）密度阈值（占位符字符数 / 全文字符数）。
    placeholder_density_warn: float = _env_float("MEDAG_PLACEHOLDER_DENSITY_WARN", 0.05)
    placeholder_density_fail: float = _env_float("MEDAG_PLACEHOLDER_DENSITY_FAIL", 0.12)
    # 占位符出现率阈值（每千字有效内容中的占位符个数）。
    placeholder_rate_warn: float = _env_float("MEDAG_PLACEHOLDER_RATE_WARN", 8.0)
    placeholder_rate_fail: float = _env_float("MEDAG_PLACEHOLDER_RATE_FAIL", 15.0)

    # 「空心章节」判定：某章节剔除占位符后正文不足该字数即视为有标题无内容。
    hollow_section_max_body: int = _env_int("MEDAG_HOLLOW_SECTION_MAX_BODY", 40)
    # 空心章节占比阈值（需达到最小样本章节数才启用，避免短文档误判）。
    hollow_section_min_sample: int = _env_int("MEDAG_HOLLOW_SECTION_MIN_SAMPLE", 5)
    hollow_ratio_warn: float = _env_float("MEDAG_HOLLOW_RATIO_WARN", 0.20)
    hollow_ratio_fail: float = _env_float("MEDAG_HOLLOW_RATIO_FAIL", 0.30)

    # 项目描述相关性达标阈值：去停用后的有效词片命中率达该比例即视为相关。
    desc_relevance_threshold: float = _env_float("MEDAG_DESC_RELEVANCE_THRESHOLD", 0.2)

    # ============================================================
    # B 智能与规则层 —— 文献检索与对比
    # ============================================================
    # 文献去重的标题相似度阈值（≥ 该值判为重复）。
    dedup_threshold: float = _env_float("MEDAG_DEDUP_THRESHOLD", 0.85)
    # 按标题回查文献时的最低标题相似度（低于该值判为未命中，避免张冠李戴）。
    title_resolve_min_sim: float = _env_float("MEDAG_TITLE_RESOLVE_MIN_SIM", 0.85)
    # 论文对比「立场判定」的效应比值区间：< low 视为支持，> high 视为不支持。
    position_ratio_low: float = _env_float("MEDAG_POSITION_RATIO_LOW", 0.9)
    position_ratio_high: float = _env_float("MEDAG_POSITION_RATIO_HIGH", 1.1)

    # ============================================================
    # B 智能与规则层 —— 参考文献 / 指南条目超链接器
    # ============================================================
    reflink_whole_match_ratio: float = _env_float("MEDAG_REFLINK_WHOLE_MATCH_RATIO", 0.90)
    reflink_abstract_match_ratio: float = _env_float("MEDAG_REFLINK_ABSTRACT_MATCH_RATIO", 0.90)
    reflink_journal_min_ratio: float = _env_float("MEDAG_REFLINK_JOURNAL_MIN_RATIO", 0.45)
    reflink_token_coverage_min: float = _env_float("MEDAG_REFLINK_TOKEN_COVERAGE_MIN", 0.90)
    reflink_title_cover_min: float = _env_float("MEDAG_REFLINK_TITLE_COVER_MIN", 0.50)
    # PubMed 未注册 API key 时限 3 请求/秒，这里留出余量串行化。
    reflink_pubmed_min_interval: float = _env_float("MEDAG_REFLINK_PUBMED_MIN_INTERVAL", 0.36)
    # Crossref 匿名调用易触发 429，串行化并保持最小间隔。
    reflink_crossref_min_interval: float = _env_float("MEDAG_REFLINK_CROSSREF_MIN_INTERVAL", 0.25)
    # 外网偶发 DNS/超时/429 不应导致合法条目被误判为「无法解析」。
    reflink_http_retries: int = _env_int("MEDAG_REFLINK_HTTP_RETRIES", 5)
    reflink_http_retry_backoff: float = _env_float("MEDAG_REFLINK_HTTP_RETRY_BACKOFF", 0.8)

    # ============================================================
    # C 基础设施与编排层
    # ============================================================
    # httpx 重试传输层：最大重试次数与指数退避 + 对称抖动参数。
    retry_max_retries: int = _env_int("MEDAG_RETRY_MAX_RETRIES", 5)
    retry_backoff_base: float = _env_float("MEDAG_RETRY_BACKOFF_BASE", 2.0)
    retry_backoff_jitter: float = _env_float("MEDAG_RETRY_BACKOFF_JITTER", 0.3)
    retry_min_delay: float = _env_float("MEDAG_RETRY_MIN_DELAY", 0.1)
    retry_max_delay: float = _env_float("MEDAG_RETRY_MAX_DELAY", 60.0)

    # token 计数折算系数（无依赖字符加权估算）：
    #   CJK 约 1.5 字 / token；ASCII 约 4 字符 / token；其他保守按 1 字符 / token。
    token_cjk_chars_per_token: float = _env_float("MEDAG_TOKEN_CJK_CHARS_PER_TOKEN", 1.5)
    token_ascii_chars_per_token: float = _env_float("MEDAG_TOKEN_ASCII_CHARS_PER_TOKEN", 4.0)
    token_other_chars_per_token: float = _env_float("MEDAG_TOKEN_OTHER_CHARS_PER_TOKEN", 1.0)

    # LLM 健康探活的迟滞阈值：连续失败达该次数才把对外状态置为 down。
    llm_health_fail_threshold: int = _env_int("MEDAG_LLM_HEALTH_FAIL_THRESHOLD", 3)

    # 连接管理器：空闲连接回收阈值、扫描周期、单次关闭超时（秒）。
    conn_idle_threshold: float = _env_float("MEDAG_CONN_IDLE_THRESHOLD", 300.0)
    conn_scan_interval: float = _env_float("MEDAG_CONN_SCAN_INTERVAL", 60.0)
    conn_stale_close_timeout: float = _env_float("MEDAG_CONN_STALE_CLOSE_TIMEOUT", 5.0)


# 全局单例：各业务模块从此处取参数。
ALGORITHM_PARAMS = AlgorithmParams()

__all__ = ["AlgorithmParams", "ALGORITHM_PARAMS"]
