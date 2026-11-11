# -*- coding: utf-8 -*-
"""
倾向性评分类分析测试：analyze_psm / analyze_iptw

被测函数（backend/modules/statistical_analysis/service.py:2031 / :2219）
------------------------------------------------------------------
    analyze_psm(df, group_col, ep_col, groups, covariates=None, ep_type=None)
    analyze_iptw(df, group_col, ep_col, groups, covariates=None, ep_type=None)

两者共用一套倾向性评分拟合逻辑，但校正混杂的路径不同：PSM 走 logit 评分
1:1 无放回最近邻匹配，把非随机人群裁剪成一个协变量近似均衡的配对样本，再
对配对做 McNemar（二分类）或配对 t（连续）检验；IPTW 不丢样本，而是用稳定
化逆概率权重给每个个体重新加权，再跑加权 GLM / WLS。前者牺牲样本量换可解
释性，后者保留全样本但对极端权重敏感，因此两者的「数据驱动切换」文案、平
衡性诊断字段和返回键集合都必须分别锁定。

覆盖点
------
1. PSM 二分类：匹配后 groups 汇总、平衡性 SMD 前后、卡钳、匹配损失计数、
   McNemar 统计量（含连续性校正）、率差与其置信区间、不一致配对与 OR。
2. PSM 连续：配对 t 统计量、匹配后均差与 t 分布区间、mean_diff 别名同源。
3. PSM 终点类型自动判定分支与切换文案前缀。
4. PSM 三组输入仅取两组、恒定协变量被剔除、匹配后 SMD 仍不均衡三类提示。
5. PSM 边界：全部配对结局一致（P 按 1.0 报告）、配对差值方差为 0（P 为
   None）、协变量完全均衡（卡钳 0.000 且全部配对成功）。
6. PSM 守卫：无可用协变量、样本不足两组、两组样本过少、有效配对不足 5 对。
7. IPTW 二分类：加权 groups（weighted_n / 加权 events 与率）、加权 SMD、
   terms 单项系数、稳定化权重区间、截尾计数、ESS、加权 OR 与其区间。
8. IPTW 连续：加权 WLS 系数、加权后均差、beta 与 mean_diff 别名同源。
9. IPTW 三组文案（多项 Logistic 未实现的显式说明）、剔除协变量提示。
10. IPTW 极端权重：截尾前最大权重 > 10 的告警与加权后仍不均衡的告警并存。
11. IPTW 守卫：无可用协变量、样本不足两组、两组样本过少、终点单一取值。

注意
----
* 本函数未在包 __init__ 导出，故直接从 service 导入。
* 所有数值断言均取自实际运行取证，未做理论推断。
* 二分类与连续两条分支返回的键集合不同（PSM 28 / 26 键，IPTW 26 / 28 键），
  故对键集合做整体比对，防止将来误加或误删字段。
* 源码中「倾向性评分几乎无变异 → 卡钳无法确定」的守卫在浮点运算下不可达
  （完全均衡时卡钳约为 4.6e-17，仍大于 0），因此该场景按边界用例断言其正常
  返回，而不是断言错误，见 TestPsmEdge.test_perfectly_balanced_covariate。
* PSM 匹配顺序按倾向性评分降序且为 stable 排序，故配对结果可复现。
"""
import numpy as np
import pandas as pd
import pytest

from backend.modules.statistical_analysis.service import (
    analyze_iptw,
    analyze_psm,
)
from tests.conftest import (
    G_CTL,
    G_EXP,
    G_THIRD,
    THREE_GROUPS,
    TWO_GROUPS,
    assert_ci,
    assert_common_shape,
    assert_error,
    assert_ok,
    assert_regression_effect,
    requires_statsmodels,
)

AUTO_PREFIX = ("统计分析计划未写明终点「疗效」的数据类型，"
               "本次按数据实际取值判定为二分类终点；")
DROPPED_NOTE = "以下协变量未纳入倾向性评分模型：中心（取值单一或全空）"


# ======================================================================
# 本文件专用的派生数据构造
# ======================================================================
def _small(df: pd.DataFrame) -> pd.DataFrame:
    """暴露组仅 2 例、对照组 10 例，用于触发「样本过少」守卫"""
    return pd.concat([df[df["分组"] == G_EXP].head(2),
                      df[df["分组"] == G_CTL].head(10)])


def _balanced() -> pd.DataFrame:
    """协变量与分组完全独立（2x2 表 OR=1），倾向性评分无区分度"""
    return pd.DataFrame({
        "分组": [G_EXP] * 10 + [G_CTL] * 10,
        "疗效": [1, 0] * 10,
        "基线评分": [1.0] * 5 + [2.0] * 5 + [1.0] * 5 + [2.0] * 5,
    })


def _separated() -> pd.DataFrame:
    """两组倾向性评分完全分离，卡钳内配对数不足"""
    return pd.DataFrame({
        "分组": [G_EXP] * 8 + [G_CTL] * 8,
        "疗效": [1, 0, 1, 1, 0, 1, 0, 0] * 2,
        "基线评分": list(np.arange(80.0, 88.0)) + list(np.arange(40.0, 48.0)),
    })


def _third_group(df: pd.DataFrame) -> pd.DataFrame:
    """把每 6 行中的 1 行改判为第三组，构造三组输入"""
    out = df.copy()
    out.loc[out.index % 6 == 0, "分组"] = G_THIRD
    return out


def _extreme_weights() -> pd.DataFrame:
    """协变量近乎完全分离 → 稳定化权重出现极端值"""
    rng = np.random.default_rng(99)
    x = np.concatenate([np.linspace(60, 90, 30), np.linspace(20, 55, 30)])
    x[0], x[30] = 25.0, 85.0
    return pd.DataFrame({
        "分组": [G_EXP] * 30 + [G_CTL] * 30,
        "疗效": rng.binomial(1, 0.5, 60),
        "基线评分": x,
    })


def _psm_bin(df, groups=TWO_GROUPS, **kw):
    return analyze_psm(df, "分组", "疗效", groups, **kw)


def _psm_cont(df, groups=TWO_GROUPS, **kw):
    return analyze_psm(df, "分组", "终点评分", groups, **kw)


def _iptw_bin(df, groups=TWO_GROUPS, **kw):
    return analyze_iptw(df, "分组", "疗效", groups, **kw)


def _iptw_cont(df, groups=TWO_GROUPS, **kw):
    return analyze_iptw(df, "分组", "终点评分", groups, **kw)


# ======================================================================
# analyze_psm：二分类终点正常路径
# ======================================================================
@requires_statsmodels
class TestPsmBinary:
    """120 例二分类终点 + 年龄/性别协变量，匹配得到 42 对"""

    def test_shape_and_labels(self, df_cov_binary):
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert_common_shape(r, "psm")

        assert r["method"] == "倾向性评分匹配（校正协变量：年龄、性别=男）"
        assert r["outcome_kind"] == "binary"
        assert r["reference_group"] == G_EXP
        assert r["covariates"] == ["年龄", "性别=男"]
        assert r["dropped_covariates"] == []
        assert r["statistic_name"] == "McNemar χ²"
        assert r["effect_measure"] == "匹配后率差"

    def test_matching_counts(self, df_cov_binary):
        """匹配是有损的：120 例进、84 例出，其余 36 例被卡钳排除"""
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["caliper"] == pytest.approx(0.15832447160990626)
        assert r["matched_pairs"] == 42
        assert r["n_before_matching"] == 120
        assert r["n_after_matching"] == 84
        assert r["n_unmatched"] == 36
        assert r["n_used"] == 84
        assert r["n_after_matching"] == 2 * r["matched_pairs"]
        assert (r["n_before_matching"] - r["n_after_matching"]
                == r["n_unmatched"])

    def test_groups_summary(self, df_cov_binary):
        """groups 顺序为 [参照组, 暴露组]，二分类行给 events 与 rate"""
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["groups"] == [
            {"group": G_EXP, "n": 42, "events": 23,
             "rate": pytest.approx(0.5476190476190477)},
            {"group": G_CTL, "n": 42, "events": 20,
             "rate": pytest.approx(0.47619047619047616)},
        ]

    def test_balance_improves_after_matching(self, df_cov_binary):
        """匹配的意义就在这里：两个协变量的 |SMD| 都被压到 0.1 以下"""
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["balance"] == [
            {"covariate": "年龄",
             "smd_before": pytest.approx(0.5910748757945237),
             "smd_after": pytest.approx(0.08986462845090835)},
            {"covariate": "性别=男",
             "smd_before": pytest.approx(-0.3674414168640438),
             "smd_after": pytest.approx(-0.04718266684499112)},
        ]
        for row in r["balance"]:
            assert abs(row["smd_after"]) < abs(row["smd_before"])
            assert abs(row["smd_after"]) < 0.1

    def test_mcnemar_statistics(self, df_cov_binary):
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["statistic"] == pytest.approx(0.21052631578947367)
        assert r["p_value"] == pytest.approx(0.6463551955394902)
        assert r["significant"] is False
        assert r["discordant_pairs"] == {"exposed_only": 8,
                                         "reference_only": 11}
        assert r["or"] == pytest.approx(0.7272727272727273)

    def test_statistic_uses_continuity_correction(self, df_cov_binary):
        """统计量按 (|b-c|-1)^2/(b+c) 计算，含连续性校正"""
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        b = r["discordant_pairs"]["exposed_only"]
        c = r["discordant_pairs"]["reference_only"]
        assert r["statistic"] == pytest.approx((abs(b - c) - 1.0) ** 2
                                               / (b + c))
        assert r["or"] == pytest.approx(b / c)

    def test_rate_diff_and_ci(self, df_cov_binary):
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["effect_value"] == pytest.approx(-0.07142857142857142)
        assert r["effect_ci"][0] == pytest.approx(-0.27369352417894566)
        assert r["effect_ci"][1] == pytest.approx(0.13083638132180278)
        assert_ci(*r["effect_ci"], point=r["effect_value"])
        assert_regression_effect(r, null_value=0.0, is_log=False)

    def test_rate_diff_alias_is_same_source(self, df_cov_binary):
        """rate_diff 与 effect_value 必须同源，区间亦同"""
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["rate_diff"] == pytest.approx(r["effect_value"])
        assert r["rate_diff_ci"] == pytest.approx(r["effect_ci"])
        b = r["discordant_pairs"]["exposed_only"]
        c = r["discordant_pairs"]["reference_only"]
        assert r["rate_diff"] == pytest.approx((b - c) / r["matched_pairs"])

    def test_switch_reports_matching_loss(self, df_cov_binary):
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert r["data_driven_switch"] == (
            "匹配后 84 例（42 对）进入分析，两组原 120 例中有 36 例未匹配上而被"
            "排除（卡钳 0.158，按 logit 倾向性评分 1:1 无放回最近邻匹配）；"
            "匹配人群与全分析集不同，结论外推须谨慎")

    def test_binary_key_set(self, df_cov_binary):
        """二分类分支 28 键：有率差族，无 mean_diff 族"""
        r = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                     ep_type="binary")
        assert set(r) == {
            "endpoint_type", "method", "groups", "reference_group",
            "outcome_kind", "covariates", "dropped_covariates", "balance",
            "caliper", "matched_pairs", "n_before_matching",
            "n_after_matching", "n_unmatched", "n_used", "statistic_name",
            "statistic", "p_value", "effect_measure", "effect_value",
            "effect_ci", "effect_null", "effect_log", "significant",
            "data_driven_switch", "rate_diff", "rate_diff_ci",
            "discordant_pairs", "or",
        }
        assert "mean_diff" not in r

    def test_outcome_kind_auto_detect(self, df_cov_binary):
        """不传 ep_type 时按实际取值判定为二分类，结果与显式指定一致"""
        auto = _psm_bin(df_cov_binary, covariates=["年龄", "性别"])
        explicit = _psm_bin(df_cov_binary, covariates=["年龄", "性别"],
                            ep_type="binary")
        assert_ok(auto)
        assert auto["outcome_kind"] == "binary"
        assert auto["statistic_name"] == "McNemar χ²"
        assert auto["p_value"] == pytest.approx(explicit["p_value"])
        assert auto["data_driven_switch"].startswith(AUTO_PREFIX)
        assert (auto["data_driven_switch"]
                == AUTO_PREFIX + explicit["data_driven_switch"])


# ======================================================================
# analyze_psm：连续终点正常路径
# ======================================================================
@requires_statsmodels
class TestPsmContinuous:
    """120 例连续终点 + 基线评分/年龄协变量，匹配得到 42 对"""

    def test_shape_and_labels(self, df_cov_continuous):
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        assert_common_shape(r, "psm")

        assert r["method"] == "倾向性评分匹配（校正协变量：基线评分、年龄）"
        assert r["outcome_kind"] == "continuous"
        assert r["statistic_name"] == "配对 t"
        assert r["effect_measure"] == "匹配后均差"
        assert r["caliper"] == pytest.approx(0.15585535857758412)
        assert r["matched_pairs"] == 42
        assert r["n_used"] == 84

    def test_groups_summary(self, df_cov_continuous):
        """连续行给 mean / sd / median，不给 events 与 rate"""
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        assert r["groups"] == [
            {"group": G_EXP, "n": 42,
             "mean": pytest.approx(54.54737541992073),
             "sd": pytest.approx(9.390175829069172),
             "median": pytest.approx(55.22301892036032)},
            {"group": G_CTL, "n": 42,
             "mean": pytest.approx(51.28216509990435),
             "sd": pytest.approx(8.56352487918347),
             "median": pytest.approx(50.177227895659684)},
        ]

    def test_paired_t_statistics(self, df_cov_continuous):
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        assert r["statistic"] == pytest.approx(-1.5342636174099897)
        assert r["p_value"] == pytest.approx(0.13264619663720786)
        assert r["significant"] is False
        assert r["effect_value"] == pytest.approx(-3.2652103200164015)
        assert r["effect_ci"][0] == pytest.approx(-7.56318489462889)
        assert r["effect_ci"][1] == pytest.approx(1.0327642545960867)
        assert_ci(*r["effect_ci"], point=r["effect_value"])
        assert_regression_effect(r, null_value=0.0, is_log=False)

    def test_mean_diff_alias_is_same_source(self, df_cov_continuous):
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        assert r["mean_diff"] == pytest.approx(r["effect_value"])
        assert r["mean_diff_ci"] == pytest.approx(r["effect_ci"])

    def test_effect_sign_matches_group_means(self, df_cov_continuous):
        """效应是「参照组 - 暴露组」的配对差，故与两组均值之差同号"""
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        exp_mean = r["groups"][0]["mean"]
        ctl_mean = r["groups"][1]["mean"]
        assert r["effect_value"] == pytest.approx(ctl_mean - exp_mean)

    def test_residual_imbalance_is_disclosed(self, df_cov_continuous):
        """年龄匹配后 SMD 仍为 -0.16（>=0.1），必须显式提示残留混杂"""
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        assert r["balance"] == [
            {"covariate": "基线评分",
             "smd_before": pytest.approx(-0.4111834178424993),
             "smd_after": pytest.approx(0.026711177418770854)},
            {"covariate": "年龄",
             "smd_before": pytest.approx(-0.6083925826831912),
             "smd_after": pytest.approx(-0.16397438990184482)},
        ]
        assert r["data_driven_switch"] == (
            "匹配后 84 例（42 对）进入分析，两组原 120 例中有 36 例未匹配上而被"
            "排除（卡钳 0.156，按 logit 倾向性评分 1:1 无放回最近邻匹配）；"
            "匹配人群与全分析集不同，结论外推须谨慎；"
            "匹配后以下协变量标准化均差仍不小于 0.1：年龄（SMD=-0.16），"
            "组间基线未完全均衡，效应估计可能残留混杂")

    def test_continuous_key_set(self, df_cov_continuous):
        """连续分支 26 键：有 mean_diff 族，无率差族"""
        r = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                      ep_type="continuous")
        assert set(r) == {
            "endpoint_type", "method", "groups", "reference_group",
            "outcome_kind", "covariates", "dropped_covariates", "balance",
            "caliper", "matched_pairs", "n_before_matching",
            "n_after_matching", "n_unmatched", "n_used", "statistic_name",
            "statistic", "p_value", "effect_measure", "effect_value",
            "effect_ci", "effect_null", "effect_log", "significant",
            "data_driven_switch", "mean_diff", "mean_diff_ci",
        }
        for key in ("rate_diff", "discordant_pairs", "or"):
            assert key not in r


# ======================================================================
# analyze_psm：数据驱动切换与协变量处理
# ======================================================================
@requires_statsmodels
class TestPsmSwitch:
    """三组降为两组、恒定协变量剔除等「悄悄改口径」的场景必须留痕"""

    def test_three_groups_reduced_to_two(self, df_cov_continuous):
        """PSM 只做两组对比，第三组被排除，n_before_matching 随之降为 100"""
        r = _psm_cont(_third_group(df_cov_continuous), THREE_GROUPS,
                      covariates=["基线评分", "年龄"], ep_type="continuous")
        assert_common_shape(r, "psm")

        assert r["groups"] == [
            {"group": G_EXP, "n": 34,
             "mean": pytest.approx(55.289246210757874),
             "sd": pytest.approx(8.860862195632127),
             "median": pytest.approx(54.468740129991055)},
            {"group": G_CTL, "n": 34,
             "mean": pytest.approx(51.77077934547946),
             "sd": pytest.approx(9.802138689071471),
             "median": pytest.approx(51.45512652684228)},
        ]
        assert r["reference_group"] == G_EXP
        assert r["n_before_matching"] == 100
        assert r["matched_pairs"] == 34
        assert r["p_value"] == pytest.approx(0.09801194869730055)
        assert r["effect_value"] == pytest.approx(-3.5184668652784152)
        assert r["data_driven_switch"].startswith(
            "倾向性评分匹配为两组对比，本次仅纳入「试验组」与「对照组」两组，"
            "其余组别未参与本次分析；")
        assert G_THIRD not in [g["group"] for g in r["groups"]]

    def test_constant_covariate_is_dropped(self, df_cov_continuous):
        """恒定协变量无信息量，剔除后结果应与不传它完全一致"""
        with_const = df_cov_continuous.assign(中心=["A"] * len(df_cov_continuous))
        r = _psm_cont(with_const, covariates=["基线评分", "年龄", "中心"],
                      ep_type="continuous")
        base = _psm_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                         ep_type="continuous")

        assert r["method"] == "倾向性评分匹配（校正协变量：基线评分、年龄）"
        assert r["covariates"] == ["基线评分", "年龄"]
        assert r["dropped_covariates"] == ["中心（取值单一或全空）"]
        assert r["p_value"] == pytest.approx(base["p_value"])
        assert r["effect_value"] == pytest.approx(base["effect_value"])
        assert r["data_driven_switch"] == (
            base["data_driven_switch"] + "；" + DROPPED_NOTE)


# ======================================================================
# analyze_psm：边界与退化场景
# ======================================================================
@requires_statsmodels
class TestPsmEdge:
    """检验退化数据下不会崩、也不会伪造出一个能用的 P 值"""

    def test_all_pairs_concordant(self, df_cov_binary):
        """全部结局取 1 → 无不一致配对，P 按 1.0 报告且 OR 为 None"""
        r = _psm_bin(df_cov_binary.assign(疗效=[1] * len(df_cov_binary)),
                     covariates=["年龄", "性别"], ep_type="binary")
        assert_common_shape(r, "psm")

        assert r["statistic"] == pytest.approx(0.0)
        assert r["p_value"] == pytest.approx(1.0)
        assert r["effect_value"] == pytest.approx(0.0)
        assert r["effect_ci"] == (0.0, 0.0)
        assert r["discordant_pairs"] == {"exposed_only": 0,
                                         "reference_only": 0}
        assert r["or"] is None
        assert r["significant"] is False
        assert r["data_driven_switch"].endswith(
            "；所有配对的结局完全一致，McNemar 检验无可用的不一致配对，"
            "P 值按 1.0 报告")

    def test_zero_variance_paired_difference(self, df_cov_continuous):
        """终点恒为常数 → 配对差全为 0，P 与区间必须留空而非伪造"""
        r = _psm_cont(df_cov_continuous.assign(
            终点评分=[75.0] * len(df_cov_continuous)),
            covariates=["基线评分", "年龄"], ep_type="continuous")
        assert_common_shape(r, "psm")

        assert r["statistic"] is None
        assert r["p_value"] is None
        assert r["effect_value"] == pytest.approx(0.0)
        assert r["effect_ci"] is None
        assert r["significant"] is False
        assert r["data_driven_switch"].endswith(
            "；配对差值方差为 0，配对 t 检验无法给出 P 值")

    def test_perfectly_balanced_covariate(self):
        """协变量与分组完全独立：卡钳约 0（4.6e-17）但仍 > 0，全员配对成功

        源码中「卡钳无法确定」的守卫因此在浮点下不可达，这里锁定其真实行为，
        避免将来有人误以为该守卫会触发而改动阈值。
        """
        r = _psm_bin(_balanced(), covariates=["基线评分"], ep_type="binary")
        assert_common_shape(r, "psm")

        assert r["caliper"] > 0
        assert r["caliper"] < 1e-15
        assert r["balance"] == [{"covariate": "基线评分",
                                 "smd_before": pytest.approx(0.0),
                                 "smd_after": pytest.approx(0.0)}]
        assert r["matched_pairs"] == 10
        assert r["n_before_matching"] == 20
        assert r["n_after_matching"] == 20
        assert r["n_unmatched"] == 0
        assert r["groups"] == [
            {"group": G_EXP, "n": 10, "events": 5, "rate": pytest.approx(0.5)},
            {"group": G_CTL, "n": 10, "events": 5, "rate": pytest.approx(0.5)},
        ]
        assert r["statistic"] == pytest.approx(0.0)
        assert r["p_value"] == pytest.approx(1.0)
        assert r["or"] is None
        assert "卡钳 0.000" in r["data_driven_switch"]


# ======================================================================
# analyze_psm：守卫
# ======================================================================
@requires_statsmodels
@pytest.mark.guard
class TestPsmGuards:
    """宁可拒绝出结果，也不能拿未匹配的直接比较冒充匹配结果"""

    def test_requires_at_least_one_covariate(self, df_cov_binary):
        assert_error(_psm_bin(df_cov_binary, ep_type="binary"),
                     "至少需要 1 个可用协变量")

    def test_requires_two_groups(self, df_cov_binary):
        one = df_cov_binary.assign(分组=[G_EXP] * len(df_cov_binary))
        assert_error(_psm_bin(one, covariates=["年龄"], ep_type="binary"),
                     "可归组样本不足两组")

    def test_rejects_tiny_groups(self, df_cov_binary):
        assert_error(
            _psm_bin(_small(df_cov_binary), covariates=["年龄"],
                     ep_type="binary"),
            "两组可分析样本过少（暴露组 10 例 / 对照组 2 例），无法匹配")

    def test_rejects_too_few_matched_pairs(self):
        """两组评分完全分离 → 卡钳内 0 对，必须报错而非返回空结果"""
        assert_error(
            _psm_bin(_separated(), covariates=["基线评分"], ep_type="binary"),
            "有效配对过少")


# ======================================================================
# analyze_iptw：二分类终点正常路径
# ======================================================================
@requires_statsmodels
class TestIptwBinary:
    """加权 Logistic 边际结构模型：全样本保留，效应为加权 OR"""

    def test_shape_and_labels(self, df_cov_binary):
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert_common_shape(r, "iptw")

        assert r["method"] == "逆概率加权（IPTW）（校正协变量：年龄、性别=男）"
        assert r["reference_group"] == G_EXP
        assert r["outcome_kind"] == "binary"
        assert r["covariates"] == ["年龄", "性别=男"]
        assert r["dropped_covariates"] == []
        assert r["statistic_name"] == "Wald Z"
        assert r["effect_measure"] == "加权 OR"
        assert r["n_used"] == 120
        assert_regression_effect(r, null_value=1.0, is_log=True)

    def test_full_sample_is_retained(self, df_cov_binary):
        """与 PSM 不同，IPTW 不丢弃任何可分析样本"""
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["n_used"] == len(df_cov_binary)
        assert sum(g["n"] for g in r["groups"]) == len(df_cov_binary)

    def test_weighted_group_summary(self, df_cov_binary):
        """加权后事件数与例数均为小数，须原样披露而不是四舍五入成整数"""
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["groups"] == [
            {"group": G_EXP, "n": 57, "weighted_n": pytest.approx(55.2),
             "events": pytest.approx(30.1),
             "rate": pytest.approx(0.546038501676131)},
            {"group": G_CTL, "n": 63, "weighted_n": pytest.approx(63.7),
             "events": pytest.approx(29.1),
             "rate": pytest.approx(0.45644901917002)},
        ]

    def test_balance_improves_after_weighting(self, df_cov_binary):
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["balance"] == [
            {"covariate": "年龄",
             "smd_before": pytest.approx(0.5910748757945237),
             "smd_after": pytest.approx(0.044110492792708955)},
            {"covariate": "性别=男",
             "smd_before": pytest.approx(-0.3674414168640438),
             "smd_after": pytest.approx(-0.043884769327630926)},
        ]
        for row in r["balance"]:
            assert abs(row["smd_after"]) < abs(row["smd_before"])
            assert abs(row["smd_after"]) < 0.1

    def test_wald_term_matches_effect(self, df_cov_binary):
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert len(r["terms"]) == 1
        t = r["terms"][0]
        assert set(t) == {"term", "coef", "se", "stat", "p_value",
                          "coef_ci", "exp_coef", "exp_ci"}
        assert t["term"] == f"{G_CTL} vs {G_EXP}"
        assert t["coef"] == pytest.approx(-0.35932358710895806)
        assert t["se"] == pytest.approx(0.36924514073588466)
        assert t["coef_ci"] == pytest.approx(
            (-1.0830440629512919, 0.36439688873337583))
        assert r["statistic"] == pytest.approx(t["stat"])
        assert r["p_value"] == pytest.approx(t["p_value"])
        assert r["effect_value"] == pytest.approx(t["exp_coef"])
        assert r["effect_ci"] == pytest.approx(t["exp_ci"])

    def test_effect_values(self, df_cov_binary):
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["statistic"] == pytest.approx(-0.9731301714434115)
        assert r["p_value"] == pytest.approx(0.3304886103803366)
        assert r["effect_value"] == pytest.approx(0.6981484029732121)
        assert r["effect_ci"] == pytest.approx(
            (0.3385633472918818, 1.4396454798570983))
        assert r["significant"] is False
        assert_ci(*r["effect_ci"], point=r["effect_value"])

    def test_or_alias_is_same_source(self, df_cov_binary):
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["or"] == pytest.approx(r["effect_value"])
        assert r["or_ci"] == pytest.approx(r["effect_ci"])

    def test_truncation_and_ess_are_disclosed(self, df_cov_binary):
        """权重截尾区间、截断例数、ESS 三者必须同时可查"""
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["weight_range"] == pytest.approx(
            (0.5787954951006465, 2.2688893155156253))
        assert r["weight_max_raw"] == pytest.approx(2.9528716242126456)
        assert r["n_truncated"] == 4
        assert r["effective_sample_size"] == pytest.approx(105.39032567375929)
        assert r["effective_sample_size"] < r["n_used"]
        assert r["data_driven_switch"] == (
            "权重在 1%/99% 分位（0.579~2.269）处截尾，共 4 例的权重被截断；"
            "加权后有效样本量 ESS≈105.4（实际 120 例）")

    def test_moderate_weights_raise_no_extreme_warning(self, df_cov_binary):
        """截尾前最大权重 2.95 < 10 → 不应出现极端权重提示"""
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert r["weight_max_raw"] < 10.0
        assert "极端权重" not in r["data_driven_switch"]

    def test_binary_key_set(self, df_cov_binary):
        r = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                      ep_type="binary")
        assert set(r) == {
            "endpoint_type", "method", "groups", "reference_group",
            "outcome_kind", "covariates", "dropped_covariates", "balance",
            "terms", "weight_range", "weight_max_raw", "n_truncated",
            "effective_sample_size", "n_used", "statistic_name", "statistic",
            "p_value", "effect_measure", "effect_value", "effect_ci",
            "effect_null", "effect_log", "significant", "data_driven_switch",
            "or", "or_ci",
        }
        assert "mean_diff" not in r
        assert "matched_pairs" not in r

    def test_outcome_kind_auto_detect(self, df_cov_binary):
        """未写明终点类型时按实际取值判定，并把该判定前置到披露串首"""
        auto = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"])
        explicit = _iptw_bin(df_cov_binary, covariates=["年龄", "性别"],
                             ep_type="binary")
        assert auto["outcome_kind"] == "binary"
        assert auto["statistic_name"] == "Wald Z"
        assert auto["p_value"] == pytest.approx(explicit["p_value"])
        assert auto["data_driven_switch"] == (
            AUTO_PREFIX + explicit["data_driven_switch"])


# ======================================================================
# analyze_iptw：连续终点正常路径
# ======================================================================
@requires_statsmodels
class TestIptwContinuous:
    """加权最小二乘边际结构模型：效应为加权后均差"""

    def test_shape_and_labels(self, df_cov_continuous):
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert_common_shape(r, "iptw")

        assert r["method"] == "逆概率加权（IPTW）（校正协变量：基线评分、年龄）"
        assert r["reference_group"] == G_EXP
        assert r["outcome_kind"] == "continuous"
        assert r["covariates"] == ["基线评分", "年龄"]
        assert r["statistic_name"] == "t"
        assert r["effect_measure"] == "加权后均差"
        assert r["n_used"] == 120
        assert_regression_effect(r, null_value=0.0, is_log=False)

    def test_weighted_group_summary(self, df_cov_continuous):
        """连续终点的加权汇总给出加权均值与加权标准差，中位数不加权"""
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert r["groups"] == [
            {"group": G_EXP, "n": 57, "weighted_n": pytest.approx(56.9),
             "mean": pytest.approx(55.073686083333634),
             "sd": pytest.approx(9.152423144276813),
             "median": pytest.approx(56.66370145252573)},
            {"group": G_CTL, "n": 63, "weighted_n": pytest.approx(62.8),
             "mean": pytest.approx(51.797252378936435),
             "sd": pytest.approx(8.620426134254311),
             "median": pytest.approx(49.465928857035905)},
        ]

    def test_balance_after_weighting_is_near_zero(self, df_cov_continuous):
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert r["balance"] == [
            {"covariate": "基线评分",
             "smd_before": pytest.approx(-0.4111834178424993),
             "smd_after": pytest.approx(-1.041768019850838e-05)},
            {"covariate": "年龄",
             "smd_before": pytest.approx(-0.6083925826831912),
             "smd_after": pytest.approx(0.0016861552834488821)},
        ]
        assert "残留混杂" not in r["data_driven_switch"]

    def test_wls_term_carries_no_exponentiated_effect(self, df_cov_continuous):
        """连续终点不做指数变换，terms 内不得出现 exp_coef / exp_ci"""
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        t = r["terms"][0]
        assert set(t) == {"term", "coef", "se", "stat", "p_value", "coef_ci"}
        assert t["term"] == f"{G_CTL} vs {G_EXP}"
        assert t["se"] == pytest.approx(1.7511044593116987)

    def test_effect_values(self, df_cov_continuous):
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert r["statistic"] == pytest.approx(-1.8710669640376907)
        assert r["p_value"] == pytest.approx(0.061335799907656245)
        assert r["effect_value"] == pytest.approx(-3.276433704397202)
        assert r["effect_ci"] == pytest.approx(
            (-6.708598444648131, 0.15573103585372738))
        assert r["significant"] is False
        assert_ci(*r["effect_ci"], point=r["effect_value"])

    def test_effect_sign_matches_weighted_means(self, df_cov_continuous):
        """效应为「对照组 − 试验组」，符号须与加权均值之差一致"""
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        exp_mean = r["groups"][0]["mean"]
        ctl_mean = r["groups"][1]["mean"]
        assert r["effect_value"] == pytest.approx(ctl_mean - exp_mean)

    def test_mean_diff_and_beta_aliases(self, df_cov_continuous):
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert r["mean_diff"] == pytest.approx(r["effect_value"])
        assert r["beta"] == pytest.approx(r["effect_value"])
        assert r["mean_diff_ci"] == pytest.approx(r["effect_ci"])
        assert r["beta_ci"] == pytest.approx(r["effect_ci"])

    def test_truncation_and_ess_are_disclosed(self, df_cov_continuous):
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert r["weight_range"] == pytest.approx(
            (0.5948513172275425, 2.6706306485717737))
        assert r["weight_max_raw"] == pytest.approx(3.4522041814547553)
        assert r["n_truncated"] == 4
        assert r["effective_sample_size"] == pytest.approx(103.3496693228258)
        assert r["data_driven_switch"] == (
            "权重在 1%/99% 分位（0.595~2.671）处截尾，共 4 例的权重被截断；"
            "加权后有效样本量 ESS≈103.3（实际 120 例）")

    def test_continuous_key_set(self, df_cov_continuous):
        r = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                       ep_type="continuous")
        assert set(r) == {
            "endpoint_type", "method", "groups", "reference_group",
            "outcome_kind", "covariates", "dropped_covariates", "balance",
            "terms", "weight_range", "weight_max_raw", "n_truncated",
            "effective_sample_size", "n_used", "statistic_name", "statistic",
            "p_value", "effect_measure", "effect_value", "effect_ci",
            "effect_null", "effect_log", "significant", "data_driven_switch",
            "mean_diff", "mean_diff_ci", "beta", "beta_ci",
        }
        assert "or" not in r
        assert "or_ci" not in r


# ======================================================================
# analyze_iptw：数据驱动切换
# ======================================================================
@requires_statsmodels
@pytest.mark.switch
class TestIptwSwitch:
    """任何对计划的偏离都必须写进 data_driven_switch"""

    def test_three_groups_reduced_to_two(self, df_cov_continuous):
        """多组处理尚未实现，只能降为两组并如实说明"""
        r = _iptw_cont(_third_group(df_cov_continuous), groups=THREE_GROUPS,
                       covariates=["基线评分", "年龄"], ep_type="continuous")
        assert_ok(r)
        assert r["n_used"] == 100
        assert r["groups"][0]["n"] == 49
        assert r["groups"][1]["n"] == 51
        assert r["p_value"] == pytest.approx(0.03816612457442632)
        assert r["effect_value"] == pytest.approx(-3.820917918587428)
        assert r["significant"] is True
        assert r["data_driven_switch"] == (
            f"本次逆概率加权按两组处理，仅纳入「{G_EXP}」与「{G_CTL}」两组；"
            "多组处理需多项 Logistic 模型，本模块尚未实现；"
            "权重在 1%/99% 分位（0.612~2.566）处截尾，共 2 例的权重被截断；"
            "加权后有效样本量 ESS≈88.4（实际 100 例）")

    def test_constant_covariate_is_dropped(self, df_cov_continuous):
        """取值单一的列进不了倾向性评分模型，剔除动作须留痕"""
        df = df_cov_continuous.assign(中心=["A"] * len(df_cov_continuous))
        r = _iptw_cont(df, covariates=["基线评分", "年龄", "中心"],
                       ep_type="continuous")
        base = _iptw_cont(df_cov_continuous, covariates=["基线评分", "年龄"],
                          ep_type="continuous")
        assert_ok(r)
        assert r["covariates"] == ["基线评分", "年龄"]
        assert r["dropped_covariates"] == ["中心（取值单一或全空）"]
        assert r["p_value"] == pytest.approx(base["p_value"])
        assert r["data_driven_switch"] == (
            base["data_driven_switch"] + "；" + DROPPED_NOTE)


# ======================================================================
# analyze_iptw：极端权重
# ======================================================================
@requires_statsmodels
class TestIptwExtremeWeights:
    """倾向性评分接近 0/1 时，结果的不可靠必须写在脸上"""

    def test_extreme_weight_warning_and_ess_collapse(self):
        r = _iptw_bin(_extreme_weights(), covariates=["基线评分"],
                      ep_type="binary")
        assert_ok(r)
        assert r["weight_max_raw"] == pytest.approx(68.0784112389452)
        assert r["weight_max_raw"] > 10.0
        assert r["weight_range"] == pytest.approx(
            (0.5023301610669769, 47.35018991246854))
        assert r["n_truncated"] == 2
        assert r["effective_sample_size"] == pytest.approx(3.8382672714584993)
        assert r["n_used"] == 60
        assert r["effective_sample_size"] < 0.1 * r["n_used"]

    def test_disclosure_covers_extreme_and_residual_imbalance(self):
        """极端权重与加权后残留不均衡两条提示必须同时给出"""
        r = _iptw_bin(_extreme_weights(), covariates=["基线评分"],
                      ep_type="binary")
        assert r["data_driven_switch"] == (
            "权重在 1%/99% 分位（0.502~47.350）处截尾，共 2 例的权重被截断；"
            "加权后有效样本量 ESS≈3.8（实际 60 例）；"
            "截尾前最大权重为 68.1，存在极端权重，提示部分个体的倾向性评分"
            "接近 0 或 1，效应估计不稳定；"
            "加权后以下协变量标准化均差仍不小于 0.1：基线评分（加权 SMD=1.44），"
            "加权未使组间基线充分均衡，效应估计可能残留混杂")

    def test_significance_alone_must_not_be_trusted(self):
        """ESS≈3.8 却给出 P<1e-10 —— 这正是必须靠披露串识别的假精确"""
        r = _iptw_bin(_extreme_weights(), covariates=["基线评分"],
                      ep_type="binary")
        assert r["statistic"] == pytest.approx(-6.602453295188374)
        assert r["p_value"] == pytest.approx(4.044087050897761e-11)
        assert r["effect_value"] == pytest.approx(0.026448088257400013)
        assert r["effect_ci"] == pytest.approx(
            (0.008996369343592325, 0.07775374106549339))
        assert r["significant"] is True
        assert "效应估计不稳定" in r["data_driven_switch"]


# ======================================================================
# analyze_iptw：守卫
# ======================================================================
@requires_statsmodels
@pytest.mark.guard
class TestIptwGuards:
    """加权分析的前置条件不满足时，必须拒绝而不是退化成直接比较"""

    def test_requires_at_least_one_covariate(self, df_cov_binary):
        assert_error(_iptw_bin(df_cov_binary, ep_type="binary"),
                     "不能用未加权的直接比较冒充加权结果")

    def test_requires_two_groups(self, df_cov_binary):
        one = df_cov_binary.assign(分组=[G_EXP] * len(df_cov_binary))
        assert_error(_iptw_bin(one, covariates=["年龄"], ep_type="binary"),
                     "可归组样本不足两组，无法做逆概率加权")

    def test_rejects_tiny_groups(self, df_cov_binary):
        assert_error(
            _iptw_bin(_small(df_cov_binary), covariates=["年龄"],
                      ep_type="binary"),
            "两组可分析样本过少（暴露组 10 例 / 对照组 2 例），无法做逆概率加权")

    def test_rejects_single_valued_endpoint(self, df_cov_binary):
        """终点全为 1 时加权 Logistic 无法估计，不能返回伪结果"""
        flat = df_cov_binary.assign(疗效=[1] * len(df_cov_binary))
        assert_error(
            _iptw_bin(flat, covariates=["年龄", "性别"], ep_type="binary"),
            "只有单一取值，加权 Logistic 模型无法估计")
