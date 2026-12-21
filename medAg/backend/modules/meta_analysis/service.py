"""
Meta 分析服务

支持效应量类型:
  - OR  (Odds Ratio, 比值比)          — 二分类数据
  - RR  (Risk Ratio, 相对危险度)      — 二分类数据
  - RD  (Risk Difference, 风险差)     — 二分类数据
  - SMD (Standardized Mean Difference, 标准化均数差) — 连续型数据

统计方法:
  - 固定效应模型 (Inverse Variance 法)
  - 随机效应模型 (DerSimonian-Laird 法)
  - 异质性检验: Cochran's Q, I-squared, tau-squared
  - 发表偏倚: Egger 回归检验, Begg 秩相关检验
"""
import math
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import desc

from backend.database.models import MetaAnalysis, MetaAnalysisStudy

# ============================================================
# 常量（集中出处见 backend/core/algorithm_params.py）
# ============================================================
from backend.core.algorithm_params import ALGORITHM_PARAMS as _AP  # noqa: E402

Z_95 = _AP.meta_z_95  # 95% CI 的 z 值


# ============================================================
# 效应量计算
# ============================================================

def _safe_ln(x: float) -> float:
    """安全取对数，避免 log(0)"""
    if x <= 0:
        return float("nan")
    return math.log(x)


def calc_or(events_exp: int, total_exp: int, events_ctrl: int, total_ctrl: int) -> Tuple[float, float]:
    """
    计算 ln(OR) 及其标准误
    :return: (ln_or, se)
    """
    a = events_exp
    b = total_exp - events_exp
    c = events_ctrl
    d = total_ctrl - events_ctrl
    # 连续性校正 (含零单元格时加 0.5)
    correction = 0.5 if (a == 0 or b == 0 or c == 0 or d == 0) else 0.0
    a_c = a + correction
    b_c = b + correction
    c_c = c + correction
    d_c = d + correction
    ln_or = math.log((a_c * d_c) / (b_c * c_c))
    se = math.sqrt(1.0 / a_c + 1.0 / b_c + 1.0 / c_c + 1.0 / d_c)
    return (ln_or, se)


def calc_rr(events_exp: int, total_exp: int, events_ctrl: int, total_ctrl: int) -> Tuple[float, float]:
    """
    计算 ln(RR) 及其标准误
    :return: (ln_rr, se)
    """
    correction = 0.5 if (events_exp == 0 or events_ctrl == 0) else 0.0
    p_exp = (events_exp + correction) / (total_exp + 2 * correction)
    p_ctrl = (events_ctrl + correction) / (total_ctrl + 2 * correction)
    if p_exp <= 0 or p_ctrl <= 0:
        return (float("nan"), float("nan"))
    ln_rr = math.log(p_exp / p_ctrl)
    se = math.sqrt(1.0 / (events_exp + correction) - 1.0 / (total_exp + correction)
                   + 1.0 / (events_ctrl + correction) - 1.0 / (total_ctrl + correction))
    return (ln_rr, se)


def calc_rd(events_exp: int, total_exp: int, events_ctrl: int, total_ctrl: int) -> Tuple[float, float]:
    """
    计算风险差 (RD) 及其标准误
    :return: (rd, se)
    """
    p_exp = events_exp / total_exp if total_exp > 0 else 0.0
    p_ctrl = events_ctrl / total_ctrl if total_ctrl > 0 else 0.0
    rd = p_exp - p_ctrl
    se = math.sqrt(
        p_exp * (1 - p_exp) / total_exp + p_ctrl * (1 - p_ctrl) / total_ctrl
    ) if total_exp > 0 and total_ctrl > 0 else float("nan")
    return (rd, se)


def calc_smd(
    mean_exp: float, sd_exp: float, n_exp: int,
    mean_ctrl: float, sd_ctrl: float, n_ctrl: int,
) -> Tuple[float, float]:
    """
    计算标准化均数差 (SMD, Hedges' g) 及其标准误
    :return: (smd, se)
    """
    if n_exp < 2 or n_ctrl < 2:
        return (float("nan"), float("nan"))
    # 合并标准差 (pooled SD)
    s_pooled = math.sqrt(
        ((n_exp - 1) * sd_exp ** 2 + (n_ctrl - 1) * sd_ctrl ** 2)
        / (n_exp + n_ctrl - 2)
    )
    if s_pooled == 0:
        return (float("nan"), float("nan"))
    # Cohen's d
    d = (mean_exp - mean_ctrl) / s_pooled
    # Hedges 校正因子 J
    df = n_exp + n_ctrl - 2
    j = 1.0 - 3.0 / (4.0 * df - 1.0)
    g = d * j
    # 标准误
    se = math.sqrt(
        (n_exp + n_ctrl) / (n_exp * n_ctrl)
        + g ** 2 / (2.0 * (n_exp + n_ctrl - 2))
    )
    return (g, se)


def calc_study_effect(study: Dict[str, Any], effect_measure: str) -> Tuple[float, float]:
    """
    根据效应量类型计算单个研究的效应量与标准误
    :return: (effect_size, se) — 效应量在自然对数尺度上 (OR/RR) 或原始尺度 (RD/SMD)
    """
    em = effect_measure.upper()
    if em in ("OR", "RR", "RD"):
        events_exp = int(study.get("events_exp", 0) or 0)
        total_exp = int(study.get("total_exp", 0) or 0)
        events_ctrl = int(study.get("events_ctrl", 0) or 0)
        total_ctrl = int(study.get("total_ctrl", 0) or 0)
        if total_exp == 0 or total_ctrl == 0:
            return (float("nan"), float("nan"))
        if em == "OR":
            return calc_or(events_exp, total_exp, events_ctrl, total_ctrl)
        elif em == "RR":
            return calc_rr(events_exp, total_exp, events_ctrl, total_ctrl)
        else:
            return calc_rd(events_exp, total_exp, events_ctrl, total_ctrl)
    elif em == "SMD":
        mean_exp = float(study.get("mean_exp", 0) or 0)
        sd_exp = float(study.get("sd_exp", 0) or 0)
        n_exp = int(study.get("n_exp", 0) or 0)
        mean_ctrl = float(study.get("mean_ctrl", 0) or 0)
        sd_ctrl = float(study.get("sd_ctrl", 0) or 0)
        n_ctrl = int(study.get("n_ctrl", 0) or 0)
        return calc_smd(mean_exp, sd_exp, n_exp, mean_ctrl, sd_ctrl, n_ctrl)
    else:
        raise ValueError(f"不支持的效应量类型: {effect_measure}")


# ============================================================
# 统计量转换
# ============================================================

def to_display_effect(effect_size: float, effect_measure: str) -> float:
    """将对数尺度效应量转换为展示尺度 (OR/RR 取指数, RD/SMD 不变)"""
    em = effect_measure.upper()
    if em in ("OR", "RR"):
        return math.exp(effect_size) if not math.isnan(effect_size) else float("nan")
    return effect_size


def effect_label(effect_measure: str) -> str:
    """效应量展示标签"""
    labels = {
        "OR": "OR (95% CI)",
        "RR": "RR (95% CI)",
        "RD": "RD (95% CI)",
        "SMD": "SMD (95% CI)",
    }
    return labels.get(effect_measure.upper(), effect_measure)


# ============================================================
# 固定/随机效应模型
# ============================================================

def fixed_effect_model(effects: List[float], ses: List[float],
                       z_crit: float = Z_95) -> Dict[str, float]:
    """
    固定效应模型 (Inverse Variance 法)
    :param z_crit: 置信区间所用双侧临界 z 值 (默认 1.96 对应 95% CI)
    :return: {"pooled": float, "se": float, "ci_lower": float, "ci_upper": float, "p_value": float}
    """
    valid = [(e, s) for e, s in zip(effects, ses) if not math.isnan(e) and not math.isnan(s) and s > 0]
    if len(valid) < 1:
        return {"pooled": float("nan"), "se": float("nan"), "ci_lower": float("nan"),
                "ci_upper": float("nan"), "p_value": float("nan")}

    weights = [1.0 / (s ** 2) for _, s in valid]
    sum_w = sum(weights)
    pooled = sum(w * e for (e, _), w in zip(valid, weights)) / sum_w
    se = math.sqrt(1.0 / sum_w)
    z = pooled / se if se > 0 else 0.0
    p_value = 2.0 * (1.0 - _norm_cdf(abs(z)))
    return {
        "pooled": pooled,
        "se": se,
        "ci_lower": pooled - z_crit * se,
        "ci_upper": pooled + z_crit * se,
        "p_value": p_value,
    }


def random_effect_model(effects: List[float], ses: List[float],
                        z_crit: float = Z_95) -> Dict[str, Any]:
    """
    随机效应模型 (DerSimonian-Laird 法)
    :param z_crit: 置信区间所用双侧临界 z 值 (默认 1.96 对应 95% CI)
    :return: {"pooled", "se", "ci_lower", "ci_upper", "p_value", "tau_squared", "q", "q_df", "q_p", "i_squared"}
    """
    valid = [(e, s) for e, s in zip(effects, ses) if not math.isnan(e) and not math.isnan(s) and s > 0]
    k = len(valid)
    if k < 1:
        return {"pooled": float("nan"), "se": float("nan"), "ci_lower": float("nan"),
                "ci_upper": float("nan"), "p_value": float("nan"),
                "tau_squared": 0.0, "q": 0.0, "q_df": 0, "q_p": 1.0, "i_squared": 0.0}

    # 固定效应权重
    w_fixed = [1.0 / (s ** 2) for _, s in valid]
    sum_w = sum(w_fixed)
    pooled_fixed = sum(w * e for (e, _), w in zip(valid, w_fixed)) / sum_w

    # Cochran's Q
    q = sum(w * (e - pooled_fixed) ** 2 for (e, _), w in zip(valid, w_fixed))
    df = k - 1
    q_p = _chi2_sf(q, df) if df > 0 else 1.0

    # tau-squared (DerSimonian-Laird)
    c = sum_w - sum(w ** 2 for w in w_fixed) / sum_w
    tau_sq = max(0.0, (q - df) / c) if c > 0 and df > 0 else 0.0

    # I-squared
    i_sq = max(0.0, (q - df) / q * 100.0) if q > 0 else 0.0

    # 随机效应权重
    w_random = [1.0 / (s ** 2 + tau_sq) for _, s in valid]
    sum_w_random = sum(w_random)
    pooled = sum(w * e for (e, _), w in zip(valid, w_random)) / sum_w_random
    se = math.sqrt(1.0 / sum_w_random)
    z = pooled / se if se > 0 else 0.0
    p_value = 2.0 * (1.0 - _norm_cdf(abs(z)))

    return {
        "pooled": pooled,
        "se": se,
        "ci_lower": pooled - z_crit * se,
        "ci_upper": pooled + z_crit * se,
        "p_value": p_value,
        "tau_squared": tau_sq,
        "q": q,
        "q_df": df,
        "q_p": q_p,
        "i_squared": i_sq,
    }


# ============================================================
# 发表偏倚检验
# ============================================================

def egger_test(effects: List[float], ses: List[float]) -> Dict[str, float]:
    """
    Egger 回归检验
    :return: {"intercept": float, "p_value": float}
    """
    valid = [(e, s) for e, s in zip(effects, ses) if not math.isnan(e) and not math.isnan(s) and s > 0]
    k = len(valid)
    if k < 3:
        return {"intercept": float("nan"), "p_value": float("nan")}

    # 1/SE 作为自变量, 效应量/SE 作为因变量
    x = [1.0 / s for _, s in valid]
    y = [e / s for e, s in valid]

    n = len(x)
    sum_x = sum(x)
    sum_y = sum(y)
    sum_xx = sum(xi * xi for xi in x)
    sum_xy = sum(xi * yi for xi, yi in zip(x, y))

    slope = (n * sum_xy - sum_x * sum_y) / (n * sum_xx - sum_x ** 2)
    intercept = (sum_y - slope * sum_x) / n

    # 残差与 t 检验
    y_pred = [slope * xi + intercept for xi in x]
    residuals = [yi - yp for yi, yp in zip(y, y_pred)]
    ss_res = sum(r * r for r in residuals)
    # 截距标准误须用标准 OLS 公式 SE(b0) = sqrt(MSE·(1/n + x̄²/Sxx))，
    # MSE = ss_res/(n-2)，Sxx = Σ(x-x̄)² = sum_xx - sum_x²/n。
    # 等价形式 = sqrt(MSE·sum_xx / (n·sum_xx - sum_x²))；此前漏乘 sum_xx(即 Σx²)，
    # 会把截距标准误低估 sqrt(Σx²) 倍，进而高估 Egger 检验的显著性。
    se_intercept = math.sqrt(ss_res / (n - 2) * sum_xx / (n * sum_xx - sum_x ** 2)) if (n * sum_xx - sum_x ** 2) > 0 else float("nan")
    if math.isnan(se_intercept) or se_intercept == 0:
        return {"intercept": intercept, "p_value": float("nan")}
    t_stat = intercept / se_intercept
    # 双侧 p 值 (t 分布, df = n-2)
    p_value = 2.0 * _t_sf(abs(t_stat), n - 2)
    return {"intercept": intercept, "p_value": p_value}


def begg_test(effects: List[float], ses: List[float]) -> Dict[str, float]:
    """
    Begg 秩相关检验 (Kendall's tau)
    :return: {"tau": float, "p_value": float}
    """
    valid = [(e, s) for e, s in zip(effects, ses) if not math.isnan(e) and not math.isnan(s) and s > 0]
    k = len(valid)
    if k < 4:
        return {"tau": float("nan"), "p_value": float("nan")}

    # 标准化效应量 (方差稳定化)
    variances = [s ** 2 for _, s in valid]
    std_effects = [e / s for e, s in valid]  # z 值
    # 秩
    ranks_effect = _rank(std_effects)
    ranks_var = _rank(variances)

    # Kendall's tau
    n = k
    concordant = 0
    discordant = 0
    for i in range(n):
        for j in range(i + 1, n):
            diff_e = ranks_effect[i] - ranks_effect[j]
            diff_v = ranks_var[i] - ranks_var[j]
            if diff_e * diff_v > 0:
                concordant += 1
            elif diff_e * diff_v < 0:
                discordant += 1
    tau = (concordant - discordant) / (n * (n - 1) / 2.0) if n > 1 else 0.0

    # 近似 p 值 (正态近似)
    var_tau = 2.0 * (2 * n + 5) / (9.0 * n * (n - 1))
    z = tau / math.sqrt(var_tau) if var_tau > 0 else 0.0
    p_value = 2.0 * (1.0 - _norm_cdf(abs(z)))
    return {"tau": tau, "p_value": p_value}


# ============================================================
# 辅助函数
# ============================================================

def _norm_cdf(x: float) -> float:
    """标准正态分布 CDF ( erf 近似 )"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_sf(x: float) -> float:
    """标准正态分布生存函数 (1 - CDF)"""
    return 1.0 - _norm_cdf(x)


def _z_for_confidence(confidence_level: float) -> float:
    """按置信水平求双侧临界 z 值 z = Φ^{-1}(1-(1-cl)/2)。

    默认 cl=0.95 时 z≈1.96，与既有 Z_95 常量一致，故默认行为不变。
    非法/缺失的置信水平回退到 0.95。
    """
    cl = confidence_level if confidence_level and 0 < confidence_level < 1 else 0.95
    q = 1.0 - (1.0 - cl) / 2.0
    try:
        from scipy.stats import norm

        return float(norm.ppf(q))
    except Exception:
        # 无 scipy 时复用 sample_size 服务内置的纯 Python 正态分位数近似
        from backend.modules.sample_size.service import _z_ppf

        return _z_ppf(q)


def _chi2_sf(x: float, df: int) -> float:
    """卡方分布生存函数。

    优先使用 scipy 的精确值；仅在 scipy 不可用时回退 Wilson-Hilferty 近似
    （该近似随 df 减小误差增大，故仅作兜底，正式环境一律走精确值）。
    """
    if df <= 0:
        return 1.0
    if x <= 0:
        return 1.0
    try:
        from scipy.stats import chi2

        return float(chi2.sf(x, df))
    except Exception:
        # Wilson-Hilferty 近似（df 越小误差越大）
        z = ((x / df) ** (1.0 / 3.0) - (1 - 2.0 / (9 * df))) / math.sqrt(2.0 / (9 * df))
        return _norm_sf(z)


def _t_sf(t: float, df: int) -> float:
    """t 分布生存函数。

    优先使用 scipy 的精确值；仅在 scipy 不可用时回退 Fisher 正态近似。
    """
    if df <= 0:
        return 0.5
    try:
        from scipy.stats import t as _t_dist

        return float(_t_dist.sf(t, df))
    except Exception:
        if df > 200:
            return _norm_sf(t)
        # Fisher 近似: z = sqrt(df * ln(1 + t^2/df))
        z = math.sqrt(df * math.log(1 + t * t / df))
        # 符号修正
        if t < 0:
            z = -z
        return _norm_sf(z)


def _rank(values: List[float]) -> List[float]:
    """计算秩 (平均秩处理并列)"""
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


# ============================================================
# Meta 分析服务
# ============================================================

class MetaAnalysisService:
    """Meta 分析服务"""

    def run_meta_analysis(
        self,
        studies: List[Dict[str, Any]],
        effect_measure: str = "OR",
        model_type: str = "random",
        confidence_level: float = 0.95,
    ) -> Dict[str, Any]:
        """
        执行 Meta 分析
        :param studies: 研究列表, 每个研究含 events_exp/total_exp/events_ctrl/total_ctrl 或 mean/sd/n
        :param effect_measure: OR / RR / RD / SMD
        :param model_type: fixed / random
        :param confidence_level: 置信水平 (默认 0.95)
        :return: Meta 分析结果字典
        """
        # 空研究列表属于用户输入问题, 直接返回 error, 不抛异常 (避免路由 500)
        if not studies:
            return {"error": "studies 不能为空，至少需要 1 项研究"}

        em = effect_measure.upper()
        mt = model_type.lower()

        # 置信区间的双侧临界 z 值由 confidence_level 决定；默认 0.95 时 z≈1.96，
        # 与既有 Z_95 常量一致，故默认行为不变。
        z_crit = _z_for_confidence(confidence_level)

        # 计算各研究效应量
        study_results = []
        for i, s in enumerate(studies):
            effect, se = calc_study_effect(s, em)
            study_results.append({
                "index": i,
                "label": s.get("label") or s.get("study_label") or f"Study {i + 1}",
                "year": s.get("year"),
                "effect_size": effect,
                "standard_error": se,
                "ci_lower": effect - z_crit * se if not math.isnan(effect) and not math.isnan(se) else float("nan"),
                "ci_upper": effect + z_crit * se if not math.isnan(effect) and not math.isnan(se) else float("nan"),
                "display_effect": to_display_effect(effect, em),
                "display_ci_lower": to_display_effect(effect - z_crit * se, em) if not math.isnan(effect) and not math.isnan(se) else float("nan"),
                "display_ci_upper": to_display_effect(effect + z_crit * se, em) if not math.isnan(effect) and not math.isnan(se) else float("nan"),
                "raw_data": s,
            })

        effects = [r["effect_size"] for r in study_results]
        ses = [r["standard_error"] for r in study_results]

        # 异质性检验 (始终计算)
        heterogeneity = self._calc_heterogeneity(effects, ses)

        # 合并效应量
        if mt == "fixed":
            pooled = fixed_effect_model(effects, ses, z_crit)
            model_used = "fixed"
        else:
            pooled = random_effect_model(effects, ses, z_crit)
            model_used = "random"

        # 计算各研究权重
        if model_used == "fixed":
            weights = [1.0 / (s ** 2) if not math.isnan(s) and s > 0 else 0.0 for s in ses]
        else:
            tau_sq = pooled.get("tau_squared", 0.0)
            weights = [1.0 / (s ** 2 + tau_sq) if not math.isnan(s) and s > 0 else 0.0 for s in ses]
        sum_w = sum(weights)
        for i, r in enumerate(study_results):
            r["weight"] = (weights[i] / sum_w * 100.0) if sum_w > 0 else 0.0

        # 发表偏倚检验
        publication_bias = self._calc_publication_bias(effects, ses)

        # 展示尺度转换
        display_pooled = to_display_effect(pooled["pooled"], em)
        display_ci_lower = to_display_effect(pooled["ci_lower"], em)
        display_ci_upper = to_display_effect(pooled["ci_upper"], em)

        return {
            "effect_measure": em,
            "effect_measure_label": effect_label(em),
            "model_type": model_used,
            "n_studies": len(study_results),
            "n_valid_studies": sum(1 for r in study_results if not math.isnan(r["effect_size"])),
            "pooled_effect": pooled["pooled"],
            "pooled_se": pooled["se"],
            "pooled_ci_lower": pooled["ci_lower"],
            "pooled_ci_upper": pooled["ci_upper"],
            "pooled_p_value": pooled["p_value"],
            "display_pooled": display_pooled,
            "display_ci_lower": display_ci_lower,
            "display_ci_upper": display_ci_upper,
            "heterogeneity": heterogeneity,
            "publication_bias": publication_bias,
            "forest_plot_data": study_results,
            "funnel_plot_data": [
                {"effect": r["effect_size"], "se": r["standard_error"], "label": r["label"]}
                for r in study_results if not math.isnan(r["effect_size"])
            ],
            "conclusion": self._generate_conclusion(
                em, model_used, display_pooled, display_ci_lower, display_ci_upper,
                pooled["p_value"], heterogeneity
            ),
        }

    def _calc_heterogeneity(self, effects: List[float], ses: List[float]) -> Dict[str, Any]:
        """计算异质性统计量"""
        valid = [(e, s) for e, s in zip(effects, ses) if not math.isnan(e) and not math.isnan(s) and s > 0]
        k = len(valid)
        if k < 2:
            return {"q": 0.0, "q_df": 0, "q_p": 1.0, "i_squared": 0.0, "tau_squared": 0.0,
                    "interpretation": "研究数不足，无法评估异质性"}

        # 使用随机效应模型的计算结果 (包含 Q 和 tau_sq)
        result = random_effect_model(effects, ses)
        q = result["q"]
        i_sq = result["i_squared"]
        tau_sq = result["tau_squared"]
        q_p = result["q_p"]

        # 异质性解读
        if i_sq < 25:
            interp = "异质性低 (I<50)"
        elif i_sq < 50:
            interp = "异质性中等 (I=2550)"
        elif i_sq < 75:
            interp = "异质性较高 (I=5075)"
        else:
            interp = "异质性高 (I75)"

        if q_p < 0.10:
            interp += f"，Q 检验提示存在显著异质性 (p={q_p:.3f})"
        else:
            interp += f"，Q 检验未发现显著异质性 (p={q_p:.3f})"

        return {
            "q": round(q, 4),
            "q_df": result["q_df"],
            "q_p": round(q_p, 4),
            "i_squared": round(i_sq, 2),
            "tau_squared": round(tau_sq, 4),
            "interpretation": interp,
        }

    def _calc_publication_bias(self, effects: List[float], ses: List[float]) -> Dict[str, Any]:
        """计算发表偏倚检验"""
        egger = egger_test(effects, ses)
        begg = begg_test(effects, ses)

        interp_parts = []
        if not math.isnan(egger["p_value"]):
            if egger["p_value"] < 0.05:
                interp_parts.append(f"Egger 检验提示可能存在发表偏倚 (p={egger['p_value']:.3f})")
            else:
                interp_parts.append(f"Egger 检验未发现显著发表偏倚 (p={egger['p_value']:.3f})")
        if not math.isnan(begg["p_value"]):
            if begg["p_value"] < 0.05:
                interp_parts.append(f"Begg 检验提示可能存在发表偏倚 (p={begg['p_value']:.3f})")
            else:
                interp_parts.append(f"Begg 检验未发现显著发表偏倚 (p={begg['p_value']:.3f})")

        return {
            "egger_intercept": round(egger["intercept"], 4) if not math.isnan(egger["intercept"]) else None,
            "egger_p_value": round(egger["p_value"], 4) if not math.isnan(egger["p_value"]) else None,
            "begg_tau": round(begg["tau"], 4) if not math.isnan(begg["tau"]) else None,
            "begg_p_value": round(begg["p_value"], 4) if not math.isnan(begg["p_value"]) else None,
            "interpretation": " ".join(interp_parts) if interp_parts else "研究数不足，无法评估发表偏倚",
        }

    def _generate_conclusion(
        self, em: str, model: str,
        pooled: float, ci_lo: float, ci_hi: float,
        p_value: float, heterogeneity: Dict[str, Any],
    ) -> str:
        """生成结论文字"""
        model_label = "随机效应模型" if model == "random" else "固定效应模型"
        parts = [f"基于{model_label}的合并结果:"]

        if em in ("OR", "RR"):
            if pooled < 1 and ci_hi < 1:
                parts.append(f"合并 {em} = {pooled:.2f} (95% CI: {ci_lo:.2f}-{ci_hi:.2f})，p = {p_value:.4f}，提示干预可显著降低事件风险。")
            elif pooled > 1 and ci_lo > 1:
                parts.append(f"合并 {em} = {pooled:.2f} (95% CI: {ci_lo:.2f}-{ci_hi:.2f})，p = {p_value:.4f}，提示干预可显著增加事件风险。")
            else:
                parts.append(f"合并 {em} = {pooled:.2f} (95% CI: {ci_lo:.2f}-{ci_hi:.2f})，p = {p_value:.4f}，差异无统计学意义。")
        elif em == "RD":
            if ci_lo > 0 or ci_hi < 0:
                parts.append(f"合并 RD = {pooled:.3f} (95% CI: {ci_lo:.3f}-{ci_hi:.3f})，p = {p_value:.4f}，差异有统计学意义。")
            else:
                parts.append(f"合并 RD = {pooled:.3f} (95% CI: {ci_lo:.3f}-{ci_hi:.3f})，p = {p_value:.4f}，差异无统计学意义。")
        elif em == "SMD":
            abs_pooled = abs(pooled)
            if abs_pooled < 0.2:
                magnitude = "极小"
            elif abs_pooled < 0.5:
                magnitude = "小"
            elif abs_pooled < 0.8:
                magnitude = "中等"
            else:
                magnitude = "大"
            if ci_lo > 0 or ci_hi < 0:
                parts.append(f"合并 SMD = {pooled:.2f} (95% CI: {ci_lo:.2f}-{ci_hi:.2f})，p = {p_value:.4f}，效应量{magnitude}，差异有统计学意义。")
            else:
                parts.append(f"合并 SMD = {pooled:.2f} (95% CI: {ci_lo:.2f}-{ci_hi:.2f})，p = {p_value:.4f}，差异无统计学意义。")

        parts.append(heterogeneity.get("interpretation", ""))
        return " ".join(parts)

    # ============================================================
    # CRUD 操作
    # ============================================================

    def _scope(self, query, user_id: Optional[int]):
        """按归属收敛查询范围

        user_id 为 None → 不过滤（管理员/内部调用）；
        否则只放行该用户名下的记录。加列之前的历史数据 user_id 为 NULL，
        按「无主」处理，普通用户看不到。
        """
        if user_id is None:
            return query
        return query.filter(MetaAnalysis.user_id == user_id)

    def create_analysis(self, db: Session, data: Dict[str, Any],
                        user_id: Optional[int] = None) -> Dict[str, Any]:
        """创建 Meta 分析记录（含研究结果）"""
        studies_data = data.pop("studies", [])
        result = self.run_meta_analysis(
            studies=studies_data,
            effect_measure=data.get("effect_measure", "OR"),
            model_type=data.get("model_type", "random"),
        )

        ma = MetaAnalysis(
            user_id=user_id,
            project_id=data.get("project_id"),
            grade_assessment_id=data.get("grade_assessment_id"),
            title=data.get("title", data.get("outcome", "未命名 Meta 分析")),
            outcome=data.get("outcome"),
            effect_measure=result["effect_measure"],
            model_type=result["model_type"],
            pooled_effect=result["pooled_effect"],
            pooled_se=result["pooled_se"],
            pooled_ci_lower=result["pooled_ci_lower"],
            pooled_ci_upper=result["pooled_ci_upper"],
            pooled_p_value=result["pooled_p_value"],
            q_statistic=result["heterogeneity"]["q"],
            q_df=result["heterogeneity"]["q_df"],
            q_p_value=result["heterogeneity"]["q_p"],
            i_squared=result["heterogeneity"]["i_squared"],
            tau_squared=result["heterogeneity"]["tau_squared"],
            egger_intercept=result["publication_bias"].get("egger_intercept"),
            egger_p_value=result["publication_bias"].get("egger_p_value"),
            begg_tau=result["publication_bias"].get("begg_tau"),
            begg_p_value=result["publication_bias"].get("begg_p_value"),
            forest_plot_data=result["forest_plot_data"],
            funnel_plot_data=result["funnel_plot_data"],
            notes=data.get("notes"),
            meta=data.get("meta"),
        )
        db.add(ma)
        db.flush()

        for s in studies_data:
            study = MetaAnalysisStudy(
                meta_analysis_id=ma.id,
                study_label=s.get("label") or s.get("study_label", ""),
                year=s.get("year"),
                events_exp=s.get("events_exp"),
                total_exp=s.get("total_exp"),
                events_ctrl=s.get("events_ctrl"),
                total_ctrl=s.get("total_ctrl"),
                mean_exp=s.get("mean_exp"),
                sd_exp=s.get("sd_exp"),
                n_exp=s.get("n_exp"),
                mean_ctrl=s.get("mean_ctrl"),
                sd_ctrl=s.get("sd_ctrl"),
                n_ctrl=s.get("n_ctrl"),
            )
            db.add(study)

        db.commit()
        db.refresh(ma)
        result["id"] = ma.id
        result["title"] = ma.title
        return result

    def list_analyses(self, db: Session, project_id: Optional[int] = None,
                      user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """列出 Meta 分析记录"""
        query = self._scope(db.query(MetaAnalysis), user_id)
        if project_id:
            query = query.filter(MetaAnalysis.project_id == project_id)
        results = query.order_by(desc(MetaAnalysis.updated_at)).all()
        return [self._serialize(ma) for ma in results]

    def get_analysis(self, db: Session, analysis_id: int,
                     user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """获取单条 Meta 分析"""
        ma = self._scope(
            db.query(MetaAnalysis).filter(MetaAnalysis.id == analysis_id), user_id
        ).first()
        if not ma:
            return None
        return self._serialize(ma, include_studies=True)

    def delete_analysis(self, db: Session, analysis_id: int,
                        user_id: Optional[int] = None) -> bool:
        """删除 Meta 分析"""
        ma = self._scope(
            db.query(MetaAnalysis).filter(MetaAnalysis.id == analysis_id), user_id
        ).first()
        if not ma:
            return False
        db.delete(ma)
        db.commit()
        return True

    def _serialize(self, ma: MetaAnalysis, include_studies: bool = False) -> Dict[str, Any]:
        """序列化"""
        data = {
            "id": ma.id,
            "project_id": ma.project_id,
            "title": ma.title,
            "outcome": ma.outcome or "",
            "effect_measure": ma.effect_measure,
            "model_type": ma.model_type,
            "pooled_effect": ma.pooled_effect,
            "pooled_se": ma.pooled_se,
            "pooled_ci_lower": ma.pooled_ci_lower,
            "pooled_ci_upper": ma.pooled_ci_upper,
            "pooled_p_value": ma.pooled_p_value,
            "q_statistic": ma.q_statistic,
            "q_df": ma.q_df,
            "q_p_value": ma.q_p_value,
            "i_squared": ma.i_squared,
            "tau_squared": ma.tau_squared,
            "egger_intercept": ma.egger_intercept,
            "egger_p_value": ma.egger_p_value,
            "begg_tau": ma.begg_tau,
            "begg_p_value": ma.begg_p_value,
            "forest_plot_data": ma.forest_plot_data,
            "funnel_plot_data": ma.funnel_plot_data,
            "created_at": ma.created_at.isoformat() if ma.created_at else None,
            "updated_at": ma.updated_at.isoformat() if ma.updated_at else None,
        }
        if include_studies:
            data["studies"] = [
                {
                    "id": s.id,
                    "study_label": s.study_label,
                    "year": s.year,
                    "events_exp": s.events_exp,
                    "total_exp": s.total_exp,
                    "events_ctrl": s.events_ctrl,
                    "total_ctrl": s.total_ctrl,
                    "mean_exp": s.mean_exp,
                    "sd_exp": s.sd_exp,
                    "n_exp": s.n_exp,
                    "mean_ctrl": s.mean_ctrl,
                    "sd_ctrl": s.sd_ctrl,
                    "n_ctrl": s.n_ctrl,
                    "effect_size": s.effect_size,
                    "standard_error": s.standard_error,
                    "weight": s.weight,
                }
                for s in (ma.studies or [])
            ]
        return data


# 单例
_ma_service: Optional[MetaAnalysisService] = None


def get_meta_service() -> MetaAnalysisService:
    global _ma_service
    if _ma_service is None:
        _ma_service = MetaAnalysisService()
    return _ma_service
