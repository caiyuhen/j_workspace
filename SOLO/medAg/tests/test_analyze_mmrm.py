# -*- coding: utf-8 -*-
"""
重复测量回归测试：analyze_mmrm

被测函数（backend/modules/statistical_analysis/service.py:1766）
----------------------------------------------------------------
analyze_mmrm(df, group_col, ep_col, groups, time_col, subject_col,
             covariates=None)

以「受试者随机截距」的混合效应模型近似 MMRM，报末次访视的组间校正后均差
（Wald Z 检验），模型含 组别 + 时间 + 组别×时间 交互。

覆盖点
------
1. 正常路径：方法名、时间点集合、受试者/记录计数、参照组、效应量与区间
2. 时间轴判定：中文访视名走字典序、数值访视 ≤8 点走数值序、>8 点降为线性趋势
3. 交互项与哑变量命名：`组别 vs 参照`、`列=水平`、`A × B`（全角 ×）
4. 协变量处理：入模标签、恒定列被剔除并留痕
5. 契约恒定量：effect_null=0.0 / effect_log=False / data_driven_switch 恒非空
6. 三组场景：参照组、terms 规模、描述统计行数
7. 访视名归一化：`_norm` 去空白并转小写
8. 前置守卫：时间列、受试者列、组数、受试者数、重复测量成立性、时间点数

注意
----
- 本函数未在包 __init__ 导出，故直接从 service 导入。
- 所有数值断言均取自实际运行取证，未做理论推断。
- 关键反直觉点：中文访视名无法转数值，`t_levels` 用字典序排序，
  因此「末次访视」标签是「第8周」而非真实末次「第24周」。此行为被
  测试固化，若日后改为按真实时序排序，本文件会失败以提示契约变更。
"""
import numpy as np
import pandas as pd
import pytest

from backend.modules.statistical_analysis.service import analyze_mmrm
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

# MMRM 近似说明：无论何种分支都会写入 data_driven_switch 的首条留痕
APPROX_NOTE = (
    "本次以受试者随机截距近似 MMRM（复合对称协方差），"
    "非无结构协方差模型，标准误可能偏小"
)


# ======================================================================
# 本文件专用的派生数据构造
# ======================================================================
def _with_cov(df: pd.DataFrame) -> pd.DataFrame:
    """按受试者编号派生确定性协变量（不引入随机数，保证结果可复现）"""
    idx = df["受试者编号"].str[1:].astype(int)
    return df.assign(基线评分=50.0 + (idx % 11), 年龄=30.0 + (idx % 37))


def _make_long(n_subj, visits, seed=777) -> pd.DataFrame:
    """自建重复测量长表，用于访视点数量、样本规模等边界场景"""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_subj):
        grp = G_EXP if i % 2 == 0 else G_CTL
        b0 = rng.normal(0, 4.0)
        for k, v in enumerate(visits):
            y = (60 + b0 + 1.2 * k
                 + (1.5 * k if grp == G_EXP else 0.0)
                 + rng.normal(0, 3.0))
            rows.append({"受试者编号": f"S{i + 1:03d}", "分组": grp,
                         "访视": v, "评分": y})
    return pd.DataFrame(rows)


def _run(df, groups=TWO_GROUPS, **kw):
    return analyze_mmrm(df, "分组", "评分", groups, "访视", "受试者编号", **kw)


# ======================================================================
# analyze_mmrm：正常路径
# ======================================================================
@requires_statsmodels
class TestMmrmNormal:
    """60 名受试者 × 4 个访视 = 240 行的标准重复测量场景"""

    def test_shape_and_labels(self, df_mmrm):
        r = _run(df_mmrm)
        assert_common_shape(r, "mmrm")

        assert r["method"] == "重复测量混合效应模型（MMRM）（未纳入协变量）"
        assert r["time_column"] == "访视"
        assert r["subject_column"] == "受试者编号"
        assert r["n_groups"] == 2
        assert r["reference_group"] == G_EXP
        assert r["n_subjects"] == 60
        assert r["n_records"] == 240
        assert r["n_used"] == 240

    def test_time_axis_is_lexicographic(self, df_mmrm):
        """中文访视名不可转数值 → 按字典序排序，末次标签落在「第8周」"""
        r = _run(df_mmrm)
        assert r["time_points"] == ["第12周", "第24周", "第4周", "第8周"]
        assert r["statistic_name"] == "Wald Z（第8周）"
        assert r["effect_measure"] == "第8周校正后均差"

    def test_effect_values(self, df_mmrm):
        r = _run(df_mmrm)
        assert r["statistic"] == pytest.approx(-2.360827999790793)
        assert r["p_value"] == pytest.approx(0.018234185521025733)
        assert r["adj_mean_diff"] == pytest.approx(-3.4854388342419216)
        assert r["adj_mean_diff_ci"][0] == pytest.approx(-6.3791100867514405)
        assert r["adj_mean_diff_ci"][1] == pytest.approx(-0.5917675817324022)
        assert r["significant"] is True
        assert_ci(*r["adj_mean_diff_ci"], point=r["adj_mean_diff"])

    def test_effect_aliases_share_one_source(self, df_mmrm):
        """adj_mean_diff / mean_diff / effect_value 必须同源，区间亦同"""
        r = _run(df_mmrm)
        assert r["mean_diff"] == r["adj_mean_diff"] == r["effect_value"]
        assert r["mean_diff_ci"] == r["adj_mean_diff_ci"] == r["effect_ci"]

    def test_effect_contract_is_difference_scale(self, df_mmrm):
        """均差型效应量：无效值 0、非对数尺度"""
        assert_regression_effect(_run(df_mmrm), null_value=0.0, is_log=False)

    def test_group_summary_rows(self, df_mmrm):
        r = _run(df_mmrm)
        assert r["groups"] == [
            {"group": G_EXP, "n": 120,
             "mean": pytest.approx(65.61054104561066),
             "sd": pytest.approx(6.431502353100954),
             "median": pytest.approx(65.87131568362197)},
            {"group": G_CTL, "n": 120,
             "mean": pytest.approx(61.92061507118906),
             "sd": pytest.approx(6.535224521673783),
             "median": pytest.approx(62.44708819938981)},
        ]

    def test_terms_order_and_naming(self, df_mmrm):
        """terms 顺序：组别哑变量 → 时间哑变量 → 交互项；交互用全角 ×"""
        r = _run(df_mmrm)
        assert [t["term"] for t in r["terms"]] == [
            "对照组 vs 试验组",
            "访视=第24周", "访视=第4周", "访视=第8周",
            "对照组 vs 试验组 × 访视=第24周",
            "对照组 vs 试验组 × 访视=第4周",
            "对照组 vs 试验组 × 访视=第8周",
        ]

    def test_term_keys_have_no_exponentiated_fields(self, df_mmrm):
        """连续终点不报 exp(β)，故 terms 不得出现 exp_ 系列键"""
        r = _run(df_mmrm)
        for item in r["terms"]:
            assert set(item) == {"term", "coef", "se", "stat",
                                 "p_value", "coef_ci"}
            assert_ci(*item["coef_ci"], point=item["coef"])

    def test_approximation_note_always_present(self, df_mmrm):
        """协方差结构为近似，必须无条件留痕"""
        r = _run(df_mmrm)
        assert r["data_driven_switch"] == APPROX_NOTE


# ======================================================================
# analyze_mmrm：协变量
# ======================================================================
@requires_statsmodels
class TestMmrmCovariates:

    def test_covariates_enter_model(self, df_mmrm):
        r = _run(_with_cov(df_mmrm), covariates=["基线评分", "年龄"])
        assert_ok(r)

        assert r["method"] == (
            "重复测量混合效应模型（MMRM）（校正协变量：基线评分、年龄）")
        assert r["covariates"] == ["基线评分", "年龄"]
        assert r["dropped_covariates"] == []
        # 协变量排在 terms 末尾
        assert [t["term"] for t in r["terms"]][-2:] == ["基线评分", "年龄"]

        assert r["statistic"] == pytest.approx(-2.3517660636309183)
        assert r["p_value"] == pytest.approx(0.018684521737918774)
        assert r["adj_mean_diff"] == pytest.approx(-3.524040504972812)
        assert r["adj_mean_diff_ci"][0] == pytest.approx(-6.461033047114835)
        assert r["adj_mean_diff_ci"][1] == pytest.approx(-0.5870479628307881)

    def test_covariates_do_not_alter_descriptive_rows(self, df_mmrm):
        """描述统计按原始观测计算，不受协变量影响"""
        plain = _run(df_mmrm)
        adj = _run(_with_cov(df_mmrm), covariates=["基线评分", "年龄"])
        assert adj["groups"] == plain["groups"]

    def test_constant_covariate_is_dropped_with_trace(self, df_mmrm):
        """取值单一的分类列不可入模，必须被剔除并写入 dropped_covariates"""
        df = df_mmrm.assign(中心="中心甲", 记录号=range(len(df_mmrm)))
        r = _run(df, covariates=["中心", "记录号"])
        assert_ok(r)

        assert r["method"] == (
            "重复测量混合效应模型（MMRM）（校正协变量：记录号）")
        assert r["covariates"] == ["记录号"]
        assert r["dropped_covariates"] == ["中心（取值单一或全空）"]
        assert r["p_value"] == pytest.approx(0.019276711471509805)


# ======================================================================
# analyze_mmrm：时间轴判定分支
# ======================================================================
@requires_statsmodels
class TestMmrmTimeAxis:

    def test_numeric_visits_sort_numerically(self, df_mmrm):
        """数值访视且取值数 ≤8 → 按数值排序后字符串化，末次为真实末次"""
        df = df_mmrm.assign(访视=df_mmrm["访视"].map(
            {"第4周": 4, "第8周": 8, "第12周": 12, "第24周": 24}))
        r = _run(df)
        assert_ok(r)

        assert r["time_points"] == ["4", "8", "12", "24"]
        assert r["statistic_name"] == "Wald Z（24）"
        assert r["effect_measure"] == "24校正后均差"
        assert [t["term"] for t in r["terms"]] == [
            "对照组 vs 试验组",
            "访视=8", "访视=12", "访视=24",
            "对照组 vs 试验组 × 访视=8",
            "对照组 vs 试验组 × 访视=12",
            "对照组 vs 试验组 × 访视=24",
        ]

        assert r["statistic"] == pytest.approx(-4.410647752910204)
        assert r["p_value"] == pytest.approx(1.0306185419488797e-05)
        assert r["adj_mean_diff"] == pytest.approx(-6.511716636501005)
        assert r["adj_mean_diff_ci"][0] == pytest.approx(-9.405387889010525)
        assert r["adj_mean_diff_ci"][1] == pytest.approx(-3.618045383991485)
        # 真实末次访视的组间差异远大于字典序末次「第8周」
        assert abs(r["adj_mean_diff"]) > abs(_run(df_mmrm)["adj_mean_diff"])

    def test_eight_visit_points_still_categorical(self):
        """恰好 8 个时间点仍走哑变量分支（阈值判定为 nunique > 8）"""
        r = _run(_make_long(30, list(range(1, 9))))
        assert_ok(r)
        assert r["time_points"] == ["1", "2", "3", "4", "5", "6", "7", "8"]
        assert r["statistic_name"] == "Wald Z（8）"
        assert r["data_driven_switch"] == APPROX_NOTE
        # 1 个组别项 + 7 个时间哑变量 + 7 个交互项
        assert len(r["terms"]) == 15

    def test_many_visit_points_degrade_to_linear_trend(self):
        """>8 个数值时间点 → 按连续时间线性建模，并留痕说明"""
        r = _run(_make_long(30, list(range(1, 13))))
        assert_ok(r)

        assert r["time_points"] == []
        assert r["statistic_name"] == "Wald Z（末次）"
        assert r["effect_measure"] == "末次校正后均差"
        assert r["n_subjects"] == 30
        assert r["n_records"] == 360
        assert r["n_used"] == 360
        assert [t["term"] for t in r["terms"]] == [
            "对照组 vs 试验组", "访视（线性）", "对照组 vs 试验组 × 访视（线性）",
        ]

        assert r["statistic"] == pytest.approx(1.1317540203872198)
        assert r["p_value"] == pytest.approx(0.25773786332626614)
        assert r["adj_mean_diff"] == pytest.approx(1.5981472326548838)
        assert r["significant"] is False

        assert r["data_driven_switch"] == (
            APPROX_NOTE + "；访视列「访视」有 12 个取值，按连续时间的线性趋势建模")

    def test_visit_labels_are_normalized(self, df_mmrm):
        """访视名经 _norm 处理：去除空白并转小写"""
        df = df_mmrm.assign(访视=df_mmrm["访视"].map(
            {"第4周": " W4 ", "第8周": "W8", "第12周": "w12", "第24周": "W24"}))
        r = _run(df)
        assert_ok(r)
        assert r["time_points"] == ["w12", "w24", "w4", "w8"]
        assert r["statistic_name"] == "Wald Z（w8）"
        assert r["effect_measure"] == "w8校正后均差"


# ======================================================================
# analyze_mmrm：三组
# ======================================================================
@requires_statsmodels
class TestMmrmThreeGroups:

    @staticmethod
    def _three(df: pd.DataFrame) -> pd.DataFrame:
        seq = [G_EXP, G_CTL, G_THIRD]
        idx = df["受试者编号"].str[1:].astype(int)
        return df.assign(分组=idx.map(lambda i: seq[i % 3]))

    def test_reference_group_and_terms(self, df_mmrm):
        r = _run(self._three(df_mmrm), groups=THREE_GROUPS)
        assert_common_shape(r, "mmrm")

        assert r["n_groups"] == 3
        assert r["reference_group"] == G_EXP
        assert [row["group"] for row in r["groups"]] == [G_EXP, G_CTL, G_THIRD]
        assert [row["n"] for row in r["groups"]] == [80, 80, 80]

        # 2 个组别哑变量 + 3 个时间哑变量 + 6 个交互项
        assert [t["term"] for t in r["terms"]] == [
            "对照组 vs 试验组", "安慰剂组 vs 试验组",
            "访视=第24周", "访视=第4周", "访视=第8周",
            "对照组 vs 试验组 × 访视=第24周",
            "对照组 vs 试验组 × 访视=第4周",
            "对照组 vs 试验组 × 访视=第8周",
            "安慰剂组 vs 试验组 × 访视=第24周",
            "安慰剂组 vs 试验组 × 访视=第4周",
            "安慰剂组 vs 试验组 × 访视=第8周",
        ]

    def test_effect_values(self, df_mmrm):
        r = _run(self._three(df_mmrm), groups=THREE_GROUPS)
        assert r["statistic"] == pytest.approx(1.6950219568278118)
        assert r["p_value"] == pytest.approx(0.09007125561788998)
        assert r["adj_mean_diff"] == pytest.approx(3.1736844969810645)
        assert r["significant"] is False
        assert_ci(*r["adj_mean_diff_ci"], point=r["adj_mean_diff"])


# ======================================================================
# analyze_mmrm：前置守卫
# ======================================================================
@requires_statsmodels
class TestMmrmGuards:
    """守卫必须返回 {"error": ...} 契约，不得抛异常、不得静默降级"""

    @pytest.mark.guard
    @pytest.mark.parametrize("time_col", ["", "无此列"])
    def test_missing_time_column(self, df_mmrm, time_col):
        r = analyze_mmrm(df_mmrm, "分组", "评分", TWO_GROUPS,
                         time_col, "受试者编号")
        assert_error(r, "未能定位重复测量的访视/时间点列")

    @pytest.mark.guard
    @pytest.mark.parametrize("subject_col", ["", "无此列"])
    def test_missing_subject_column(self, df_mmrm, subject_col):
        r = analyze_mmrm(df_mmrm, "分组", "评分", TWO_GROUPS,
                         "访视", subject_col)
        assert_error(r, "未能定位受试者编号列")

    @pytest.mark.guard
    def test_single_group(self, df_mmrm):
        only_exp = df_mmrm[df_mmrm["分组"] == G_EXP]
        assert_error(_run(only_exp),
                     "可归组样本不足两组，无法完成重复测量混合效应分析")

    @pytest.mark.guard
    def test_one_record_per_subject(self, df_mmrm_single_visit):
        """每人 1 条记录不构成重复测量，错误文案须回报实际规模"""
        assert_error(
            _run(df_mmrm_single_visit),
            "每名受试者仅 1 条记录（40 例 / 40 行），"
            "数据不构成重复测量，不能拟合混合效应模型")

    @pytest.mark.guard
    def test_too_few_subjects(self):
        r = _run(_make_long(2, ["第4周", "第8周", "第12周"]))
        assert_error(r, "可分析受试者仅 2 例，重复测量模型无法估计")

    @pytest.mark.guard
    def test_single_time_point_with_repeats(self):
        """多条记录但只有 1 个访视水平：有重复无时间对比"""
        df = pd.concat([_make_long(30, ["第4周"]),
                        _make_long(30, ["第4周"], seed=888)])
        assert_error(_run(df), "访视列「访视」只有 1 个时间点，不构成重复测量")


# ======================================================================
# analyze_mmrm：小样本仍应给出结果
# ======================================================================
@requires_statsmodels
class TestMmrmSmallSample:
    """样本极小但参数可估时，不得误拦，须照常返回结果"""

    def test_three_subjects_three_visits(self):
        r = _run(_make_long(3, ["第4周", "第8周", "第12周"]))
        assert_common_shape(r, "mmrm")
        assert r["n_subjects"] == 3
        assert r["n_records"] == 9
        assert r["data_driven_switch"]

    def test_four_subjects_two_visits(self):
        r = _run(_make_long(4, ["第4周", "第8周"]))
        assert_common_shape(r, "mmrm")
        assert r["n_subjects"] == 4
        assert r["n_records"] == 8
        assert r["time_points"] == ["第4周", "第8周"]
