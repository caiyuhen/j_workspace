"""
样本量计算服务 (R008)

纯数学计算模块，不依赖 LLM。支持 6 种研究设计：
  - two_means          两组均值比较 (两独立样本 t 检验)
  - two_proportions    两组率比较 (卡方检验 / 比例检验)
  - single_proportion  单臂单组率 (与外部参照值比较，或按估计精度)
  - survival           生存分析 (log-rank 检验, Schoenfeld 公式)
  - correlation        相关分析 (Fisher z 检验)
  - anova              方差分析 (F 检验)

优先使用 statsmodels.stats.power；不可用时回退到 scipy.stats 的手动公式实现，
保证本模块在任何环境下都完全可用。
"""
import math
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.core.algorithm_params import ALGORITHM_PARAMS as _AP


# ----------------------------------------------------------------------
# 工具函数
# ----------------------------------------------------------------------
def _to_dict(req: Any) -> Dict[str, Any]:
    """将 Pydantic 模型 / dict / 普通对象统一转换为 dict"""
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


def _num(p: Dict[str, Any], key: str, default: float = 0.0) -> Optional[float]:
    """安全取数值参数"""
    v = p.get(key)
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _z_ppf(q: float) -> float:
    """标准正态分布分位数，优先 scipy，回退内置近似"""
    try:
        from scipy.stats import norm

        return float(norm.ppf(q))
    except Exception:
        # Acklam 近似算法 (无需 scipy)
        # 系数
        a = (-3.969683028665376e+01, 2.209460984245205e+02,
             -2.759285104469687e+02, 1.383577518672690e+02,
             -3.066479806614716e+01, 2.506628277459239e+00)
        b = (-5.447609879822406e+01, 1.615858368580409e+02,
             -1.556989798598866e+02, 6.680131188771972e+01,
             -1.328068155288572e+01)
        c = (-7.784894002430293e-03, -3.223964580411365e-01,
             -2.400758277161838e+00, -2.549732539343734e+00,
             4.374664141464968e+00, 2.938163982698783e+00)
        d = (7.784695709041462e-03, 3.224671290700398e-01,
             2.445134137142996e+00, 3.754408661907416e+00)
        plow = 0.02425
        phigh = 1 - plow
        if q < plow:
            t = math.sqrt(-2.0 * math.log(q))
            r = (((((c[0]*t + c[1])*t + c[2])*t + c[3])*t + c[4])*t + c[5])
            s = ((((d[0]*t + d[1])*t + d[2])*t + d[3])*t + 1.0)
            return r / s
        if q <= phigh:
            t = q - 0.5
            r = t * t
            num = (((((a[0]*r + a[1])*r + a[2])*r + a[3])*r + a[4])*r + a[5]) * t
            den = (((((b[0]*r + b[1])*r + b[2])*r + b[3])*r + b[4])*r + 1.0)
            return num / den
        t = math.sqrt(-2.0 * math.log(1 - q))
        r = (((((c[0]*t + c[1])*t + c[2])*t + c[3])*t + c[4])*t + c[5])
        s = ((((d[0]*t + d[1])*t + d[2])*t + d[3])*t + 1.0)
        # 上尾 q>phigh=0.97575，分位数应为正：取有理式的相反数（Acklam 原式在此处带负号）
        return -r / s


class SampleSizeService:
    """样本量计算服务"""

    SUPPORTED_DESIGNS: List[str] = [
        "two_means",
        "two_proportions",
        "single_proportion",
        "survival",
        "correlation",
        "anova",
    ]

    # 单臂单组率在未给出外部参照值（p0）时改用「估计精度法」，允许的绝对误差半宽。
    # 0.10 即 95% 置信区间半宽约 ±10 个百分点，是单臂描述性研究常用的精度要求。
    # 集中出处见 backend/core/algorithm_params.py（precision_half_width）。
    DEFAULT_PRECISION_HALF_WIDTH = _AP.precision_half_width

    # 观察性研究（真实世界研究）样本量膨胀的默认假设。
    # RCT 通过随机化消除组间混杂，样本量公式只需覆盖抽样误差；
    # 观察性研究需要多因素校正或倾向性评分匹配，暴露变量与协变量共线
    # 会抬高效应估计的方差，若直接套用 RCT 公式会系统性低估所需样本量。
    #
    # confounder_r2: 暴露变量被协变量解释的比例 R²（多重共线程度）。
    #   方差膨胀因子 VIF = 1 / (1 - R²)（Hsieh 1998，多因素回归样本量修正）。
    # ps_match_retention: 倾向性评分匹配后可保留的暴露组比例
    #   （共同支持域外的对象会被剔除，真实数据中常见 70%~90%）。
    # 集中出处见 backend/core/algorithm_params.py（confounder_r2 / ps_match_retention）。
    DEFAULT_CONFOUNDER_R2 = _AP.confounder_r2
    DEFAULT_PS_MATCH_RETENTION = _AP.ps_match_retention

    # ------------------------------------------------------------------
    # 观察性研究判定
    # ------------------------------------------------------------------
    @staticmethod
    def _is_observational(study_type: str) -> bool:
        """依据研究类型判定是否为观察性/真实世界研究。"""
        st = (study_type or "").strip()
        if not st:
            return False
        try:
            from backend.modules.data_plan.service import is_rwe, is_interventional
        except Exception:
            return any(
                k in st
                for k in ("真实世界", "队列", "病例对照", "横断面", "观察性", "登记")
            )
        if is_interventional(st):
            return False
        return bool(is_rwe(st))

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------
    def calculate(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        design = (p.get("design_type") or "").strip().lower()
        alpha = _num(p, "alpha", _AP.alpha_default) or _AP.alpha_default
        power = _num(p, "power", _AP.power_default) or _AP.power_default
        # 兼容百分数写法：把握度常被写成 80 / 90（%）而非 0.8 / 0.9。
        # 仅当取值明显是百分数（≥10）时才折算，避免把非法的 1.5 误当作 1.5%。
        if power is not None and 10 <= power <= 100:
            power = power / 100.0
        dropout = _num(p, "dropout_rate", _AP.dropout_rate_default) or _AP.dropout_rate_default

        # 参数校验
        if not (0 < alpha < 1):
            return {"error": f"alpha 须在 (0,1) 区间, 当前={alpha}"}
        if not (0 < power < 1):
            return {"error": f"power 须在 (0,1) 区间, 当前={power}"}
        if not (0 <= dropout < 1):
            return {"error": f"dropout_rate 须在 [0,1) 区间, 当前={dropout}"}

        if design == "two_means":
            res = self._two_means(p, alpha, power)
        elif design == "two_proportions":
            res = self._two_proportions(p, alpha, power)
        elif design == "single_proportion":
            res = self._single_proportion(p, alpha, power)
        elif design == "survival":
            res = self._survival(p, alpha, power)
        elif design == "correlation":
            res = self._correlation(p, alpha, power)
        elif design == "anova":
            res = self._anova(p, alpha, power)
        else:
            return {
                "error": f"不支持的设计类型: {design}",
                "supported_designs": self.SUPPORTED_DESIGNS,
            }

        n_per_group = res["sample_size_per_group"]
        total = res["total_sample_size"]
        groups = res.get("_groups")

        # 失访率调整: n_adj = n / (1 - dropout)
        if dropout > 0:
            adjusted_per_group = math.ceil(n_per_group / (1 - dropout))
        else:
            adjusted_per_group = n_per_group
        # 调整后总样本量
        if groups:
            adjusted_total = adjusted_per_group * groups
        else:
            adjusted_total = adjusted_per_group

        res.update(
            {
                "design_type": design,
                "alpha": alpha,
                "power": power,
                "dropout_rate": dropout,
                "sample_size_per_group": n_per_group,
                "total_sample_size": total,
                "adjusted_sample_size": adjusted_per_group,
                "adjusted_total_sample_size": adjusted_total,
                "num_groups": int(groups) if groups else 1,
            }
        )

        # ---- 观察性研究：混杂校正 + PS 匹配损耗膨胀 ----
        study_type = str(p.get("study_type") or "").strip()
        observational = (
            bool(p.get("is_observational"))
            if p.get("is_observational") is not None
            else self._is_observational(study_type)
        )
        res["study_type"] = study_type
        res["is_observational"] = observational
        # 参数校验失败（res 含 error）时不再叠加观察性研究膨胀，
        # 避免在「未给出任何样本量数值」的结果里混入派生例数。
        if observational and not res.get("error"):
            res.update(
                self._apply_observational_inflation(
                    p, adjusted_per_group, groups,
                )
            )

        res.pop("_groups", None)
        return res

    # ------------------------------------------------------------------
    # 观察性研究样本量膨胀
    # ------------------------------------------------------------------
    def _apply_observational_inflation(
        self,
        p: Dict[str, Any],
        adjusted_per_group: int,
        groups: Optional[int],
    ) -> Dict[str, Any]:
        """
        在 RCT 基础公式之上叠加观察性研究特有的膨胀：

        1. 混杂校正方差膨胀：VIF = 1 / (1 - R²)，R² 为暴露变量被协变量
           解释的比例（Hsieh 1998）；
        2. 未随机化导致的额外损耗：匹配设计按倾向性评分匹配保留率上调
           （共同支持域外的对象会被剔除）；单臂设计无匹配，改按可分析
           数据保留率上调。

        两组设计另按暴露组:对照组匹配比 k 给出非暴露组例数，并给出有效
        样本量；单臂设计（groups == 1）没有平行对照组，不做任何匹配，
        绝不凭空生成一个对照臂。
        """
        r2 = _num(p, "confounder_r2")
        if r2 is None or not (0 <= r2 < 0.95):
            r2 = self.DEFAULT_CONFOUNDER_R2
            r2_source = "未提供协变量共线假设，采用文献常用中等混杂水平 R²=0.20"
        else:
            r2_source = f"按输入的协变量共线程度 R²={r2:.2f}"

        retention = _num(p, "ps_match_retention")
        if retention is None or not (0 < retention <= 1):
            retention = self.DEFAULT_PS_MATCH_RETENTION
            retention_source = (
                "未提供匹配保留率，采用真实世界研究常见值 80%"
            )
        else:
            retention_source = f"按输入的匹配保留率 {retention*100:.0f}%"

        match_ratio = _num(p, "match_ratio")
        if match_ratio is None or match_ratio <= 0:
            match_ratio = 1.0

        vif = 1.0 / (1.0 - r2)
        # 混杂校正后的可分析例数
        analyzable_exposed = math.ceil(adjusted_per_group * vif)
        # 损耗后需筛查/纳入的例数
        enroll_exposed = math.ceil(analyzable_exposed / retention)

        # ---- 单臂设计：无平行对照组，不涉及匹配比 ----
        if (groups or 2) <= 1:
            return {
                "rwe_single_arm": True,
                "confounder_r2": round(r2, 4),
                "variance_inflation_factor": round(vif, 4),
                "ps_match_retention": round(retention, 4),
                "rwe_analyzable_exposed": analyzable_exposed,
                "rwe_enroll_exposed": enroll_exposed,
                "rwe_total_analyzable": analyzable_exposed,
                "rwe_total_enroll": enroll_exposed,
                "rwe_effective_sample_size": analyzable_exposed,
                "rwe_parameter_sources": [
                    r2_source,
                    "单臂设计无平行对照组，不适用倾向性评分匹配；"
                    "按可分析数据保留率 " + f"{retention*100:.0f}%" + " 上调需识别例数",
                ],
                "rwe_note": (
                    f"本研究为单臂真实世界研究，不设平行对照组，不做暴露-非暴露匹配。"
                    f"在基础样本量（{adjusted_per_group} 例）之上，先按混杂校正方差膨胀"
                    f"因子 VIF={vif:.2f} 上调至 {analyzable_exposed} 例可分析对象，"
                    f"再按可分析数据保留率 {retention*100:.0f}% 上调至需从数据源中"
                    f"识别约 {enroll_exposed} 例。与外部参照值（文献/登记/历史队列）"
                    f"的比较属间接比较，须在方案中注明参照来源与可比性局限。"
                ),
            }

        analyzable_control = math.ceil(analyzable_exposed * match_ratio)
        enroll_control = math.ceil(enroll_exposed * match_ratio)

        n_groups = groups or 2
        rwe_total_analyzable = analyzable_exposed + analyzable_control
        rwe_total_enroll = enroll_exposed + enroll_control
        if n_groups > 2:
            # 多组设计按等比例外推
            rwe_total_analyzable = analyzable_exposed * n_groups
            rwe_total_enroll = enroll_exposed * n_groups

        # 匹配设计的有效样本量：非等比匹配时，实际统计效能等价于
        # n_eff = 2·n₁·n₂/(n₁+n₂) 的等比设计（调和平均，Fleiss 1986）。
        if analyzable_exposed + analyzable_control > 0:
            effective_n = math.ceil(
                2.0 * analyzable_exposed * analyzable_control
                / (analyzable_exposed + analyzable_control)
            )
        else:
            effective_n = rwe_total_analyzable

        return {
            "confounder_r2": round(r2, 4),
            "variance_inflation_factor": round(vif, 4),
            "ps_match_retention": round(retention, 4),
            "match_ratio": match_ratio,
            "rwe_analyzable_exposed": analyzable_exposed,
            "rwe_analyzable_control": analyzable_control,
            "rwe_enroll_exposed": enroll_exposed,
            "rwe_enroll_control": enroll_control,
            "rwe_total_analyzable": rwe_total_analyzable,
            "rwe_total_enroll": rwe_total_enroll,
            "rwe_effective_sample_size": effective_n,
            "rwe_parameter_sources": [r2_source, retention_source],
            "rwe_note": (
                f"观察性研究在 RCT 基础样本量（每组 {adjusted_per_group} 例）之上，"
                f"先按混杂校正方差膨胀因子 VIF={vif:.2f} 上调至每组 "
                f"{analyzable_exposed} 例可分析对象，再按倾向性评分匹配保留率 "
                f"{retention*100:.0f}% 上调至暴露组需筛查 {enroll_exposed} 例；"
                f"按暴露组:对照组 1:{match_ratio:g} 匹配，"
                f"合计需从数据源中识别约 {rwe_total_enroll} 例。"
            ),
        }


    # ------------------------------------------------------------------
    # 1) 两组均值比较
    # ------------------------------------------------------------------
    def _two_means(self, p: Dict[str, Any], alpha: float, power: float) -> Dict[str, Any]:
        mean1 = _num(p, "mean1")
        mean2 = _num(p, "mean2")
        std = _num(p, "std")
        effect_size = _num(p, "effect_size")

        # 计算效应量
        if effect_size is not None and effect_size != 0:
            es = abs(effect_size)
            source = f"直接给定效应量 d = {es:.3f}"
        elif None not in (mean1, mean2, std) and std > 0:
            es = abs(mean1 - mean2) / std
            source = f"均值差 = {abs(mean1-mean2):.3f}, 标准差 = {std:.3f} → d = {es:.3f}"
        else:
            # 关键参数缺失时硬阻断：不得用默认效应量给出确定的样本量数值。
            # 对临床研究而言，「凭默认中等效应量给出每组例数」会被误当成
            # 已核实的结果，风险远大于不给数值。
            missing = [
                name for name, val in (("mean1", mean1), ("mean2", mean2), ("std", std))
                if val is None
            ]
            return {
                "error": (
                    "参数不足，已阻断计算：请提供 effect_size（标准化效应量），"
                    "或同时提供 mean1、mean2、std"
                ),
                "missing_params": missing,
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 2,
                "parameters": {"mean1": mean1, "mean2": mean2, "std": std,
                               "effect_size": effect_size},
                "explanation": "关键参数缺失，未给出任何样本量数值；请补充参数后重试。",
                "formula": "n/组 = 2·(Z_{α/2} + Z_{β})² / d²,  其中 d = |μ₁-μ₂|/σ",
            }

        # 效应量为 0（如 mean1 == mean2）或非法时无法估算，返回错误契约而非抛异常
        if es == 0 or not math.isfinite(es):
            return {
                "error": (
                    "two_means 的两组均值相同（效应量 d = 0），无法估算样本量；"
                    "请检查 mean1 / mean2 或 effect_size"
                ),
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 2,
                "parameters": {"effect_size": es, "mean1": mean1, "mean2": mean2, "std": std},
                "explanation": "效应量为 0，无法计算样本量。",
                "formula": "n/组 = 2·(Z_{α/2} + Z_{β})² / d²,  其中 d = |μ₁-μ₂|/σ",
            }

        n_per_group = None
        # 优先 statsmodels
        try:
            from statsmodels.stats.power import TTestIndPower

            n = TTestIndPower().solve_power(
                effect_size=es, alpha=alpha, power=power,
                ratio=1.0, alternative="two-sided",
            )
            n_per_group = math.ceil(n)
        except Exception:
            pass
        # 回退 scipy 手动公式 (大样本近似, 双侧)
        if n_per_group is None:
            z_a = _z_ppf(1 - alpha / 2)
            z_b = _z_ppf(power)
            n_per_group = math.ceil(2 * ((z_a + z_b) ** 2) / (es ** 2))

        params = {"effect_size": es, "mean1": mean1, "mean2": mean2, "std": std}
        explanation = (
            f"采用两独立样本 t 检验, 双侧 α = {alpha}, 检验效能 1-β = {power}。"
            f"{source}。每组所需样本量约 {n_per_group} 例, 两组共 {n_per_group*2} 例。"
        )
        formula = "n/组 = 2·(Z_{α/2} + Z_{β})² / d²,  其中 d = |μ₁-μ₂|/σ"
        return {
            "sample_size_per_group": n_per_group,
            "total_sample_size": n_per_group * 2,
            "_groups": 2,
            "parameters": params,
            "explanation": explanation,
            "formula": formula,
        }

    # ------------------------------------------------------------------
    # 2) 两组率比较
    # ------------------------------------------------------------------
    def _two_proportions(self, p: Dict[str, Any], alpha: float, power: float) -> Dict[str, Any]:
        p1 = _num(p, "p1")
        p2 = _num(p, "p2")
        if p1 is None or p2 is None or not (0 < p1 < 1) or not (0 < p2 < 1):
            return {
                "error": "two_proportions 需提供 0<p1<1 与 0<p2<1 两个率",
                "missing_params": [
                    name for name, val in (("p1", p1), ("p2", p2))
                    if val is None or not (0 < val < 1)
                ],
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 2,
                "parameters": {"p1": p1, "p2": p2},
                "explanation": "参数不足, 无法计算。",
                "formula": "n/组 = (Z_{α/2}√(2p̄(1-p̄)) + Z_{β}√(p₁(1-p₁)+p₂(1-p₂)))² / (p₁-p₂)²",
            }

        # p1 与 p2 相等（或差异极小）时 Cohen's h = 0：statsmodels 会因 effect_size=0
        # 抛错被吞，回退分支再对 (p1-p2)² 除零而崩溃。此处显式守卫，返回错误契约，
        # 写法与 _two_means 的效应量为 0 守卫保持一致。
        if abs(p1 - p2) < 1e-12:
            return {
                "error": (
                    "two_proportions 的两组率相同（p1 == p2，Cohen's h = 0），"
                    "无法估算样本量；请检查 p1 / p2"
                ),
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 2,
                "parameters": {"p1": p1, "p2": p2, "cohens_h": 0.0},
                "explanation": "两组率相同，效应量为 0，无法计算样本量。",
                "formula": ("n/组 = (Z_{α/2}·√(2p̄(1-p̄)) + Z_{β}·√(p₁(1-p₁)+p₂(1-p₂)))² / (p₁-p₂)², "
                            "p̄ = (p₁+p₂)/2"),
            }

        # Cohen's h 效应量
        try:
            import numpy as np
            h = 2 * np.arcsin(np.sqrt(p1)) - 2 * np.arcsin(np.sqrt(p2))
        except Exception:
            h = 2 * (math.asin(math.sqrt(p1)) - math.asin(math.sqrt(p2)))
        h = abs(h)

        n_per_group = None
        try:
            from statsmodels.stats.power import NormalIndPower

            n = NormalIndPower().solve_power(
                effect_size=h, alpha=alpha, power=power,
                ratio=1.0, alternative="two-sided",
            )
            n_per_group = math.ceil(n)
        except Exception:
            pass
        if n_per_group is None:
            z_a = _z_ppf(1 - alpha / 2)
            z_b = _z_ppf(power)
            pbar = (p1 + p2) / 2
            num = (z_a * math.sqrt(2 * pbar * (1 - pbar))
                   + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
            n_per_group = math.ceil(num / (p1 - p2) ** 2)

        params = {"p1": p1, "p2": p2, "cohens_h": round(h, 4)}
        explanation = (
            f"采用两组率比较 (卡方检验), 双侧 α = {alpha}, 检验效能 = {power}。"
            f"对照组率 p₁ = {p1}, 试验组率 p₂ = {p2}, Cohen's h = {h:.3f}。"
            f"每组所需样本量约 {n_per_group} 例, 两组共 {n_per_group*2} 例。"
        )
        formula = ("n/组 = (Z_{α/2}·√(2p̄(1-p̄)) + Z_{β}·√(p₁(1-p₁)+p₂(1-p₂)))² / (p₁-p₂)², "
                   "p̄ = (p₁+p₂)/2")
        return {
            "sample_size_per_group": n_per_group,
            "total_sample_size": n_per_group * 2,
            "_groups": 2,
            "parameters": params,
            "explanation": explanation,
            "formula": formula,
        }

    # ------------------------------------------------------------------
    # 3) 单臂单组率
    # ------------------------------------------------------------------
    def _single_proportion(self, p: Dict[str, Any], alpha: float, power: float) -> Dict[str, Any]:
        """
        单臂（单组）二分类终点。

        单臂研究没有平行对照组，因此不接受「对照组预期发生率 p1」。两类口径：
          1. 与外部参照值比较（给出 p0，来自文献/登记/历史队列的性能目标值）：
             按单组率与已知常数的效能公式估算，属确证性口径；
          2. 仅描述估计精度（未给出 p0）：按 95% 置信区间半宽 d 估算，
             属描述性口径，d 未给出时采用 DEFAULT_PRECISION_HALF_WIDTH。
        """
        p_exp = _num(p, "p_expected")
        if p_exp is None:
            p_exp = _num(p, "p2")
        if p_exp is None:
            p_exp = _num(p, "p")
        if p_exp is None or not (0 < p_exp < 1):
            return {
                "error": "single_proportion 需提供 0<p_expected<1 的单组预期发生率",
                "missing_params": ["p_expected"],
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 1,
                "parameters": {"p_expected": p_exp},
                "explanation": "参数不足, 无法计算。",
                "formula": (
                    "与外部参照值比较 n = (Z_{α/2}·√(p₀(1-p₀)) + Z_{β}·√(p₁(1-p₁)))² / (p₁-p₀)²; "
                    "或精度法 n = Z²_{α/2}·p(1-p)/d²"
                ),
            }

        z_a = _z_ppf(1 - alpha / 2)
        z_b = _z_ppf(power)
        p0 = _num(p, "p0")

        if p0 is not None and 0 < p0 < 1 and abs(p_exp - p0) > 1e-9:
            # 口径 1：单组率与外部参照值的效能法
            num = (
                z_a * math.sqrt(p0 * (1 - p0))
                + z_b * math.sqrt(p_exp * (1 - p_exp))
            ) ** 2
            n = math.ceil(num / (p_exp - p0) ** 2)
            params = {"p_expected": p_exp, "p0": p0, "method": "power"}
            explanation = (
                f"单臂设计，主要终点为率，与外部参照值（p₀ = {p0}）比较，"
                f"双侧 α = {alpha}，检验效能 = {power}。预期发生率 p₁ = {p_exp}，"
                f"所需样本量约 {n} 例。参照值须来自文献/登记/历史队列并注明来源；"
                f"若例数较少或 p 接近 0/1，建议改用 A'Hern 精确二项法复核。"
            )
            formula = (
                "n = (Z_{α/2}·√(p₀(1-p₀)) + Z_{β}·√(p₁(1-p₁)))² / (p₁-p₀)², "
                "p₀ 为外部参照值"
            )
        else:
            # 口径 2：仅描述估计精度
            half = _num(p, "half_width")
            if half is None or not (0 < half < 1):
                half = self.DEFAULT_PRECISION_HALF_WIDTH
            n = math.ceil((z_a ** 2) * p_exp * (1 - p_exp) / (half ** 2))
            # 精度法采用 Wald 式 n=Z²_{α/2}·p(1-p)/d²，是「期望半宽 ≈ d」的近似。
            # 显式给出在该 n 下用 Wilson 得分区间实际可达的半宽作为误差界；
            # Wilson 区间在 p 接近 0/1 或小样本时覆盖率明显优于 Wald。
            denom = 1.0 + z_a ** 2 / n if n > 0 else 1.0
            wilson_half = (z_a * math.sqrt(p_exp * (1 - p_exp) / n
                                           + z_a ** 2 / (4.0 * n * n)) / denom
                           if n > 0 else None)
            extreme_p = p_exp < 0.15 or p_exp > 0.85
            params = {"p_expected": p_exp, "half_width": half,
                      "method": "precision",
                      "wilson_half_width_at_n": wilson_half}
            explanation = (
                f"单臂设计，未提供外部参照值，按估计精度法估算：双侧 α = {alpha}，"
                f"预期发生率 p = {p_exp}，允许的绝对误差半宽 d = {half}，"
                f"所需样本量约 {n} 例。该口径给出的是「足以把率估准」的例数，"
                f"不构成与任何对照的比较；如需确证性结论，请补充外部参照值 p₀。"
                f"【口径与误差界】基础式为 Wald 精度近似 n=Z²_{{α/2}}·p(1-p)/d²；"
                + (f"在该 n 下 Wilson 得分区间半宽约 ±{wilson_half:.4f}。"
                   if wilson_half is not None else "")
                + ("因 p 接近 0/1，Wald 区间覆盖不足的风险升高，建议分析阶段"
                   "改用 Wilson 得分区间（或 A'Hern 精确二项法）并据其复核例数。"
                   if extreme_p else
                   "分析阶段建议用 Wilson 得分区间计算率的 95%CI。")
            )
            formula = ("n = Z²_{α/2}·p(1-p)/d²（Wald 精度近似，d 为允许的绝对误差半宽；"
                       "分析阶段用 Wilson 得分区间，小样本/极端 p 下更稳）")

        return {
            "sample_size_per_group": n,
            "total_sample_size": n,
            "_groups": 1,
            "parameters": params,
            "explanation": explanation,
            "formula": formula,
        }

    # ------------------------------------------------------------------
    # 4) 生存分析 (log-rank, Schoenfeld)
    # ------------------------------------------------------------------
    def _survival(self, p: Dict[str, Any], alpha: float, power: float) -> Dict[str, Any]:
        hr = _num(p, "hazard_ratio")
        median_control = _num(p, "median_control")
        accrual = _num(p, "accrual_time")
        follow_up = _num(p, "follow_up")

        if hr is None or hr <= 0 or hr == 1:
            return {
                "error": "survival 需提供 hazard_ratio (>0 且 ≠1)",
                "missing_params": ["hazard_ratio"],
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 2,
                "parameters": {"hazard_ratio": hr, "median_control": median_control,
                               "accrual_time": accrual, "follow_up": follow_up},
                "explanation": "参数不足, 无法计算。",
                "formula": "事件数 d = 4·(Z_{α/2}+Z_{β})² / (ln HR)²;  N = d / p_event",
            }

        # 随访时长: 优先 follow_up, 否则用 median_control, 再否则默认 12
        fu = follow_up or median_control or 12.0

        # 入组期 accrual 参与随访时长估计：受试者在入组期 [0, accrual] 内按均匀
        # 速率入组，入组即刻者随访 accrual 时长、入组期末者随访 0，平均多随访
        # accrual/2。故平均随访时长 = accrual/2 + follow_up，据此估计事件概率。
        # 未提供 accrual_time 时保持既有行为（fu_eff == fu）。
        accrual_active = bool(accrual and accrual > 0)
        fu_eff = (accrual / 2.0 + fu) if accrual_active else fu

        z_a = _z_ppf(1 - alpha / 2)
        z_b = _z_ppf(power)
        # Schoenfeld: 所需总事件数 (双侧, 1:1 分配)
        # d = 4·(Z_{α/2}+Z_{β})² / (ln HR)²
        # 1:1 等分配下的 log-rank 检验，事件数公式含系数 4（Schoenfeld 1983）。
        # 缺少该系数会把所需事件数低估约 4 倍，直接导致样本量严重偏小。
        d = 4 * (z_a + z_b) ** 2 / (math.log(hr)) ** 2

        # 估计事件发生率 p_event (指数分布假设)
        if median_control and median_control > 0:
            rate_c = math.log(2) / median_control
            rate_t = rate_c * hr
            p_c = 1 - math.exp(-rate_c * fu_eff)
            p_t = 1 - math.exp(-rate_t * fu_eff)
            p_event = (p_c + p_t) / 2
        else:
            p_event = 0.5  # 保守估计

        p_event = max(p_event, 1e-3)
        total_n = math.ceil(d / p_event)
        n_per_group = math.ceil(total_n / 2)
        # 保证偶数对称
        total_n = n_per_group * 2

        params = {
            "hazard_ratio": hr, "median_control": median_control,
            "accrual_time": accrual, "follow_up": fu,
            "required_events": math.ceil(d), "estimated_event_rate": round(p_event, 4),
        }
        accrual_note = ""
        if accrual_active:
            params["average_follow_up"] = round(fu_eff, 4)
            accrual_note = (
                f"入组期 {accrual}，按均匀入组计平均随访时长 = {accrual}/2 + {fu} "
                f"= {fu_eff}。"
            )
        explanation = (
            f"采用 log-rank 检验 (Schoenfeld 公式), 双侧 α = {alpha}, 检验效能 = {power}。"
            f"风险比 HR = {hr}, 中位生存(对照) = {median_control}, 随访 = {fu}。"
            f"{accrual_note}"
            f"所需总事件数约 {math.ceil(d)} 例, 估计事件发生率 {p_event:.2%}。"
            f"每组所需样本量约 {n_per_group} 例, 两组共 {total_n} 例。"
        )
        fu_symbol = "fu_eff" if accrual_active else "fu"
        formula = ("事件数 d = 4·(Z_{α/2}+Z_{β})² / (ln HR)²;  "
                   f"N = d / p_event;  p_event = (1-e^{{-λc·{fu_symbol}}} + 1-e^{{-λc·HR·{fu_symbol}}})/2")
        if accrual_active:
            formula += ";  fu_eff = accrual/2 + fu (均匀入组假设)"
        return {
            "sample_size_per_group": n_per_group,
            "total_sample_size": total_n,
            "_groups": 2,
            "parameters": params,
            "explanation": explanation,
            "formula": formula,
        }

    # ------------------------------------------------------------------
    # 4) 相关分析 (Fisher z)
    # ------------------------------------------------------------------
    def _correlation(self, p: Dict[str, Any], alpha: float, power: float) -> Dict[str, Any]:
        r = _num(p, "r")
        if r is None or not (-1 < r < 1) or r == 0:
            return {
                "error": "correlation 需提供相关系数 r (-1<r<1 且 r≠0)",
                "missing_params": ["r"],
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": 1,
                "parameters": {"r": r},
                "explanation": "参数不足, 无法计算。",
                "formula": "n = ((Z_{α/2}+Z_{β}) / 0.5·ln((1+r)/(1-r)))² + 3",
            }

        z_r = 0.5 * math.log((1 + r) / (1 - r))  # Fisher z 变换
        z_a = _z_ppf(1 - alpha / 2)
        z_b = _z_ppf(power)
        n = math.ceil(((z_a + z_b) / z_r) ** 2 + 3)

        params = {"r": r, "fisher_z": round(z_r, 4)}
        explanation = (
            f"采用 Pearson 相关分析 (Fisher z 检验), 双侧 α = {alpha}, 检验效能 = {power}。"
            f"相关系数 r = {r}, Fisher z = {z_r:.3f}。"
            f"所需样本量约 {n} 例 (单组)。"
        )
        formula = "n = ((Z_{α/2}+Z_{β}) / 0.5·ln((1+r)/(1-r)))² + 3"
        return {
            "sample_size_per_group": n,
            "total_sample_size": n,
            "_groups": 1,
            "parameters": params,
            "explanation": explanation,
            "formula": formula,
        }

    # ------------------------------------------------------------------
    # 5) 方差分析 (单因素 ANOVA, F 检验)
    # ------------------------------------------------------------------
    def _anova(self, p: Dict[str, Any], alpha: float, power: float) -> Dict[str, Any]:
        num_groups = p.get("num_groups")
        if num_groups is None:
            num_groups = 3
        try:
            k = int(num_groups)
        except (TypeError, ValueError):
            k = 3
        if k < 2:
            k = 2

        f_effect = _num(p, "f_effect")
        if f_effect is None or f_effect <= 0:
            # 关键参数缺失时硬阻断：不得用默认中等效应量 f=0.25 给出确定的
            # 样本量数值（D5）。组数 k、α、把握度、脱落率均可取惯例默认值，
            # 唯独效应量必须由研究者给出——否则「默认中效应」会被误读为已核实
            # 的结果。此处把完整参数口径一并写清，避免只提示半个清单。
            return {
                "error": (
                    "anova 需提供效应量 f_effect (>0)；组数 num_groups 默认 3，"
                    "显著性水平 alpha 默认 0.05（双侧），把握度 power 默认 0.80，"
                    "脱落率 dropout_rate 默认 0"
                ),
                "missing_params": ["f_effect"],
                "sample_size_per_group": 0,
                "total_sample_size": 0,
                "_groups": k,
                "parameters": {"num_groups": k, "f_effect": f_effect},
                "explanation": "关键参数缺失，未给出任何样本量数值；请补充参数后重试。",
                "formula": "基于非中心 F 分布: λ = n·f², 求解 P(F > F_crit) = 1-β 得 n/组",
            }

        n_per_group = None
        try:
            from statsmodels.stats.power import FTestAnovaPower

            n = FTestAnovaPower().solve_power(
                effect_size=f_effect, nobs=None, alpha=alpha, power=power,
                k_groups=k,
            )
            # statsmodels 的 nobs 是「各组总样本量」，须按组数换算为每组例数。
            n_per_group = math.ceil(n / k)
        except Exception:
            pass
        if n_per_group is None:
            # 回退近似公式 (大样本, 基于 λ = n·f² 的非中心 F 近似)
            z_a = _z_ppf(1 - alpha / 2)
            z_b = _z_ppf(power)
            n_per_group = math.ceil(((z_a + z_b) ** 2 * k) / (f_effect ** 2))

        total = n_per_group * k
        params = {"num_groups": k, "f_effect": f_effect}
        explanation = (
            f"采用单因素方差分析 (F 检验), 双侧 α = {alpha}, 检验效能 = {power}。"
            f"组数 k = {k}, 效应量 f = {f_effect}。"
            f"每组所需样本量约 {n_per_group} 例, 共 {total} 例。"
        )
        formula = "基于非中心 F 分布: λ = n·f², 求解 P(F > F_crit) = 1-β 得 n/组"
        return {
            "sample_size_per_group": n_per_group,
            "total_sample_size": total,
            "_groups": k,
            "parameters": params,
            "explanation": explanation,
            "formula": formula,
        }
