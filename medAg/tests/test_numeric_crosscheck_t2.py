# -*- coding: utf-8 -*-
"""
T2 数值对照实测（主线③ 收口）

目的
----
对「补精确算法」的近似口径项做**独立数值对照**，把误差界固定下来并纳入回归，
防止将来悄悄回退为近似。所有对照均以 scipy / statsmodels 的独立实现为基准，
逐值比对并给出容差。

对照清单
--------
1. 两组率差 95%CI：``analyze_binary`` 的 Newcombe 区间 vs
   ``statsmodels.confint_proportions_2indep(method="newcomb")``；
2. 连续终点均差 95%CI：``analyze_continuous`` 的 t 区间 vs
   ``scipy.stats.ttest_ind(...).confidence_interval()``（等方差/Welch 分流）；
3. 中位生存时间：``analyze_survival`` 的 KM 中位 vs
   ``statsmodels.duration.survfunc.SurvfuncRight.quantile(0.5)``；
4. Log-rank 统计量 vs ``statsmodels.duration.survfunc.survdiff``；
5. Meta 异质性 Q 的 p 值：``_chi2_sf`` vs ``scipy.stats.chi2.sf``；
6. PSM 的 McNemar 检验 vs ``statsmodels.stats.contingency_tables.mcnemar``；
7. IPTW 的加权 OR vs 独立复算的 ``statsmodels`` 加权 Logistic。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from backend.modules.meta_analysis.service import (
    _chi2_sf,
    random_effect_model,
)
from backend.modules.statistical_analysis.service import (
    analyze_binary,
    analyze_continuous,
    analyze_iptw,
    analyze_psm,
    analyze_survival,
)
from tests.conftest import G_CTL, G_EXP, TWO_GROUPS


def _has(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


HAS_STATSMODELS = _has("statsmodels")
HAS_SCIPY = _has("scipy")

requires_statsmodels = pytest.mark.skipif(
    not HAS_STATSMODELS, reason="未安装 statsmodels，无法做对照"
)
requires_scipy = pytest.mark.skipif(
    not HAS_SCIPY, reason="未安装 scipy，无法做对照"
)


# ======================================================================
# 1. 两组率差 CI：Newcombe vs statsmodels
# ======================================================================
@requires_statsmodels
@requires_scipy
def test_rate_diff_ci_matches_statsmodels_newcomb(df_binary):
    from statsmodels.stats.proportion import confint_proportions_2indep

    r = analyze_binary(df_binary, "分组", "疗效", TWO_GROUPS)
    x1, n1 = r["groups"][0]["events"], r["groups"][0]["n"]
    x2, n2 = r["groups"][1]["events"], r["groups"][1]["n"]

    lo, hi = confint_proportions_2indep(x1, n1, x2, n2, method="newcomb")
    assert r["rate_diff"] == pytest.approx(x1 / n1 - x2 / n2, abs=1e-12)
    assert r["rate_diff_ci"][0] == pytest.approx(float(lo), abs=1e-10)
    assert r["rate_diff_ci"][1] == pytest.approx(float(hi), abs=1e-10)


# ======================================================================
# 2. 连续终点均差 CI：t 分位数 vs scipy ttest_ind.confidence_interval
# ======================================================================
@requires_scipy
def test_mean_diff_ci_matches_scipy_ttest(df_continuous):
    from scipy import stats

    r = analyze_continuous(df_continuous, "分组", "评分", TWO_GROUPS)
    a = df_continuous.loc[df_continuous["分组"] == G_EXP, "评分"].to_numpy(float)
    b = df_continuous.loc[df_continuous["分组"] == G_CTL, "评分"].to_numpy(float)

    equal_var = "Welch" not in r["method"]
    lo, hi = stats.ttest_ind(a, b, equal_var=equal_var).confidence_interval(0.95)

    assert r["mean_diff"] == pytest.approx(float(a.mean() - b.mean()), abs=1e-12)
    assert r["mean_diff_ci"][0] == pytest.approx(float(lo), rel=1e-9, abs=1e-9)
    assert r["mean_diff_ci"][1] == pytest.approx(float(hi), rel=1e-9, abs=1e-9)


@requires_scipy
def test_mean_diff_ci_matches_scipy_ttest_welch(df_continuous_unequal_var):
    from scipy import stats

    r = analyze_continuous(df_continuous_unequal_var, "分组", "评分", TWO_GROUPS)
    assert "Welch" in r["method"], "夹具须触发 Welch 分支"
    a = df_continuous_unequal_var.loc[
        df_continuous_unequal_var["分组"] == G_EXP, "评分"].to_numpy(float)
    b = df_continuous_unequal_var.loc[
        df_continuous_unequal_var["分组"] == G_CTL, "评分"].to_numpy(float)

    lo, hi = stats.ttest_ind(a, b, equal_var=False).confidence_interval(0.95)
    assert r["mean_diff_ci"][0] == pytest.approx(float(lo), rel=1e-9, abs=1e-9)
    assert r["mean_diff_ci"][1] == pytest.approx(float(hi), rel=1e-9, abs=1e-9)


# ======================================================================
# 3/4. 生存：KM 中位与 Log-rank 对照 statsmodels
# ======================================================================
@requires_statsmodels
def test_km_median_matches_statsmodels(df_survival):
    from statsmodels.duration.survfunc import SurvfuncRight

    r = analyze_survival(df_survival, "分组", "生存时间", "事件", TWO_GROUPS)
    assert str(r.get("median_time_method", "")).startswith("Kaplan-Meier")

    for row in r["groups"]:
        seg = df_survival[df_survival["分组"] == row["group"]]
        sf = SurvfuncRight(seg["生存时间"].to_numpy(float),
                           seg["事件"].to_numpy(float))
        ref = sf.quantile(0.5)
        ref = None if ref is None or (isinstance(ref, float) and math.isnan(ref)) \
            else float(ref)
        if ref is None:
            assert row["median_time"] is None
        else:
            assert row["median_time"] == pytest.approx(ref, abs=1e-9)
        # 未校正删失的观测中位数单独保留，供对照
        assert row["median_observed_time"] == pytest.approx(
            float(seg["生存时间"].median()), abs=1e-9)


@requires_statsmodels
def test_logrank_matches_statsmodels_survdiff(df_survival):
    from statsmodels.duration.survfunc import survdiff

    r = analyze_survival(df_survival, "分组", "生存时间", "事件", TWO_GROUPS)
    keep = df_survival["分组"].isin([G_EXP, G_CTL])
    grp = (df_survival.loc[keep, "分组"] == G_CTL).astype(int).to_numpy()
    stat, p = survdiff(df_survival.loc[keep, "生存时间"].to_numpy(float),
                       df_survival.loc[keep, "事件"].to_numpy(float), grp)

    assert r["statistic"] == pytest.approx(float(stat), rel=1e-9)
    assert r["p_value"] == pytest.approx(float(p), rel=1e-9)


# ======================================================================
# 5. Meta 卡方生存函数：精确 scipy 值
# ======================================================================
@requires_scipy
def test_chi2_sf_matches_scipy_exact():
    from scipy.stats import chi2

    for x, df in [(0.5, 1), (3.0, 2), (7.81, 3), (12.0, 5), (25.0, 10)]:
        assert _chi2_sf(x, df) == pytest.approx(float(chi2.sf(x, df)),
                                                rel=1e-12, abs=1e-15)


@requires_scipy
def test_meta_qp_matches_scipy():
    from scipy.stats import chi2

    effects = [0.20, 0.35, 0.15, 0.28, 0.42]
    ses = [0.08, 0.12, 0.10, 0.09, 0.15]
    res = random_effect_model(effects, ses)
    ref = float(chi2.sf(res["q"], res["q_df"]))
    assert res["q_p"] == pytest.approx(ref, rel=1e-12, abs=1e-15)


# ======================================================================
# 6. PSM McNemar vs statsmodels
# ======================================================================
@requires_statsmodels
def test_psm_mcnemar_matches_statsmodels(df_cov_binary):
    from statsmodels.stats.contingency_tables import mcnemar

    r = analyze_psm(df_cov_binary, "分组", "疗效", TWO_GROUPS,
                    covariates=["年龄", "性别"], ep_type="binary")
    b = r["discordant_pairs"]["exposed_only"]
    c = r["discordant_pairs"]["reference_only"]
    ref = mcnemar([[0, b], [c, 0]], exact=False, correction=True)

    assert r["statistic"] == pytest.approx(float(ref.statistic), rel=1e-9,
                                           abs=1e-9)
    assert r["p_value"] == pytest.approx(float(ref.pvalue), rel=1e-9, abs=1e-12)


# ======================================================================
# 7. IPTW 加权 OR vs 独立复算 statsmodels 加权 Logistic
# ======================================================================
@requires_statsmodels
def test_iptw_weighted_or_matches_statsmodels_glm(df_cov_binary):
    import statsmodels.api as sm

    r = analyze_iptw(df_cov_binary, "分组", "疗效", TWO_GROUPS,
                     covariates=["年龄", "性别"], ep_type="binary")

    # 独立复算同一条 IPTW 管线：PS → 稳定化权重 → 1%/99% 截尾 → 加权 GLM
    age = df_cov_binary["年龄"].to_numpy(float)
    sex_m = (df_cov_binary["性别"] == "男").to_numpy(float)
    # 与实现一致：第二个有样本的组（对照组）为「暴露」侧
    treat = (df_cov_binary["分组"] == G_CTL).to_numpy(float)
    y = df_cov_binary["疗效"].to_numpy(float)

    Xps = sm.add_constant(np.column_stack([age, sex_m]))
    ps = np.asarray(sm.GLM(treat, Xps, family=sm.families.Binomial())
                    .fit().predict(Xps), dtype=float)
    ps = np.clip(ps, 1e-6, 1.0 - 1e-6)
    p_marg = float(treat.mean())
    w = np.where(treat == 1.0, p_marg / ps, (1.0 - p_marg) / (1.0 - ps))
    lo_q, hi_q = np.percentile(w, [1.0, 99.0])
    w = np.clip(w, lo_q, hi_q)

    X = sm.add_constant(treat.reshape(-1, 1))
    ref = sm.GLM(y, X, family=sm.families.Binomial(),
                 freq_weights=w).fit(cov_type="HC1")

    assert r["or"] == pytest.approx(float(np.exp(ref.params[1])), rel=1e-6,
                                    abs=1e-9)
    assert r["or_ci"][0] == pytest.approx(
        float(np.exp(ref.params[1] - 1.96 * ref.bse[1])), rel=1e-6, abs=1e-9)
    assert r["or_ci"][1] == pytest.approx(
        float(np.exp(ref.params[1] + 1.96 * ref.bse[1])), rel=1e-6, abs=1e-9)
