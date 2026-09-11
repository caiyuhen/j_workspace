"""
基础族分析函数回归测试：binary / continuous / count / correlation

覆盖三类断言：
  1. 正常路径的返回结构与统计口径（含效应量与置信区间的一致性）；
  2. 依数据切换检验方法的行为（须写入 data_driven_switch 留痕）；
  3. 前置守卫与错误契约（返回 {"error": ...} 而非抛异常）。

所有期望值均依 service.py 实源码行为写定，不作猜测。
"""
from __future__ import annotations

import pandas as pd
import pytest

from backend.modules.statistical_analysis.service import (
    analyze_binary,
    analyze_continuous,
    analyze_count,
    analyze_correlation,
)
from tests.conftest import (
    G_CTL,
    G_EXP,
    TWO_GROUPS,
    assert_ci,
    assert_common_shape,
    assert_error,
    assert_ok,
)


# ============================================================
# analyze_binary
# ============================================================
class TestAnalyzeBinary:
    def test_chi_square_normal_path(self, df_binary):
        """大样本、期望频数均 ≥5 → Pearson 卡方，不触发切换"""
        r = analyze_binary(df_binary, "分组", "疗效", TWO_GROUPS)
        assert_common_shape(r, "binary")

        assert r["method"] == "Pearson 卡方检验"
        assert r["statistic_name"] == "χ²"
        assert isinstance(r["statistic"], float) and r["statistic"] > 0
        assert r["data_driven_switch"] is None, "未发生切换时不得留痕"

        # 分组计数须与构造数据完全一致
        assert [row["n"] for row in r["groups"]] == [60, 60]
        assert [row["events"] for row in r["groups"]] == [45, 24]
        assert r["groups"][0]["rate"] == pytest.approx(45 / 60)
        assert r["groups"][1]["rate"] == pytest.approx(24 / 60)

        # 试验组疗效更好 → 率差为正、RR 与 OR > 1，且结果显著
        assert r["rate_diff"] == pytest.approx(45 / 60 - 24 / 60)
        assert_ci(*r["rate_diff_ci"], point=r["rate_diff"])
        assert r["rr"] > 1.0 and r["or"] > 1.0
        assert_ci(*r["rr_ci"], point=r["rr"])
        assert_ci(*r["or_ci"], point=r["or"])
        assert r["significant"] is True

    def test_fisher_switch_on_small_expected(self, df_binary_small):
        """期望频数 <5 → 切换 Fisher，statistic 置空并留痕"""
        r = analyze_binary(df_binary_small, "分组", "疗效", TWO_GROUPS)
        assert_common_shape(r, "binary")

        assert r["method"] == "Fisher 精确检验"
        assert r["statistic_name"] == "-"
        assert r["statistic"] is None, "Fisher 无卡方统计量，须为 None"
        assert r["data_driven_switch"], "依数据切换必须写入留痕"
        assert "Fisher" in r["data_driven_switch"]

    def test_chinese_yes_no_encoding(self, df_binary_chinese):
        """中文「是/否」编码须被正确识别为事件"""
        r = analyze_binary(df_binary_chinese, "分组", "疗效", TWO_GROUPS)
        assert_common_shape(r, "binary")
        assert [row["events"] for row in r["groups"]] == [30, 15]
        assert [row["n"] for row in r["groups"]] == [40, 40]

    def test_group_order_affects_direction(self, df_binary):
        """交换组顺序 → 率差反号，P 值不变"""
        a = analyze_binary(df_binary, "分组", "疗效", [G_EXP, G_CTL])
        b = analyze_binary(df_binary, "分组", "疗效", [G_CTL, G_EXP])
        assert a["p_value"] == pytest.approx(b["p_value"])
        assert a["rate_diff"] == pytest.approx(-b["rate_diff"])

    @pytest.mark.guard
    def test_guard_group_not_matched(self, df_binary):
        """组名匹配不到任何行 → 错误契约"""
        r = analyze_binary(df_binary, "分组", "疗效", ["不存在的组", "另一个不存在"])
        assert_error(r, "分组数据不足")

    @pytest.mark.guard
    def test_guard_empty_dataframe(self):
        """空数据 → 错误契约，不得抛异常"""
        empty = pd.DataFrame({"分组": [], "疗效": []})
        r = analyze_binary(empty, "分组", "疗效", TWO_GROUPS)
        assert_error(r, "分组数据不足")

    @pytest.mark.guard
    def test_guard_single_group_only(self):
        """只有一组数据 → 另一组为空，错误契约"""
        df = pd.DataFrame({"分组": [G_EXP] * 20, "疗效": [1, 0] * 10})
        r = analyze_binary(df, "分组", "疗效", TWO_GROUPS)
        assert_error(r, "分组数据不足")


# ============================================================
# analyze_continuous
# ============================================================
class TestAnalyzeContinuous:
    def test_ttest_normal_path(self, df_continuous):
        """同方差正态 → 两独立样本 t 检验"""
        r = analyze_continuous(df_continuous, "分组", "评分", TWO_GROUPS)
        assert_common_shape(r, "continuous")

        assert r["method"] == "两独立样本 t 检验"
        assert r["statistic_name"] == "t"
        assert r["normality_ok"] is True
        assert r["levene_p"] is not None and r["levene_p"] >= 0.05
        assert r["data_driven_switch"] is None

        assert [row["n"] for row in r["groups"]] == [50, 50]
        # 构造均值差约 5，方向为正
        assert r["mean_diff"] > 0
        assert_ci(*r["mean_diff_ci"], point=r["mean_diff"])
        assert r["cohens_d"] > 0

    @pytest.mark.switch
    def test_welch_switch_on_unequal_variance(self, df_continuous_unequal_var):
        """Levene p < 0.05 → Welch 校正，statistic_name 仍为 t"""
        r = analyze_continuous(df_continuous_unequal_var, "分组", "评分",
                               TWO_GROUPS)
        assert_common_shape(r, "continuous")
        assert r["levene_p"] < 0.05, "夹具须确实触发方差不齐"
        assert r["method"] == "Welch 校正 t 检验（方差不齐）"
        assert r["statistic_name"] == "t"
        assert r["data_driven_switch"], "方差不齐切换须留痕"

    @pytest.mark.switch
    def test_mann_whitney_switch_on_skewed(self, df_continuous_skewed):
        """Shapiro 拒绝正态 → Mann-Whitney U，统计量名改为 U"""
        r = analyze_continuous(df_continuous_skewed, "分组", "评分", TWO_GROUPS)
        assert_common_shape(r, "continuous")
        assert r["normality_ok"] is False, "夹具须确实触发非正态"
        assert r["method"] == "Mann-Whitney U 检验（非正态分布）"
        assert r["statistic_name"] == "U"
        assert r["data_driven_switch"], "非正态切换须留痕"

    def test_non_numeric_values_coerced(self):
        """非数值内容须被强制转换为缺失并剔除，而非抛异常"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 12 + [G_CTL] * 12,
            "评分": ([70, 72, 68, 75, 71, 69, 73, 74, 70, 72, "缺失", None]
                     + [64, 66, 62, 65, 63, 67, 61, 60, 64, 66, "NA", None]),
        })
        r = analyze_continuous(df, "分组", "评分", TWO_GROUPS)
        assert_common_shape(r, "continuous")
        assert [row["n"] for row in r["groups"]] == [10, 10]

    @pytest.mark.guard
    def test_guard_insufficient_sample(self):
        """任一组不足 2 例 → 错误契约"""
        df = pd.DataFrame({
            "分组": [G_EXP, G_CTL, G_CTL, G_CTL],
            "评分": [70.0, 65.0, 66.0, 64.0],
        })
        r = analyze_continuous(df, "分组", "评分", TWO_GROUPS)
        assert_error(r, "分组样本量不足")

    @pytest.mark.guard
    def test_guard_all_values_missing(self):
        """终点列全为非数值 → 错误契约"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 5 + [G_CTL] * 5,
            "评分": ["无"] * 10,
        })
        r = analyze_continuous(df, "分组", "评分", TWO_GROUPS)
        assert_error(r, "分组样本量不足")


# ============================================================
# analyze_count
# ============================================================
class TestAnalyzeCount:
    def test_poisson_irr_normal_path(self, df_count):
        """常规泊松率比：IRR < 1（试验组事件更少）"""
        r = analyze_count(df_count, "分组", "急性加重次数", TWO_GROUPS,
                          exposure_col="随访人年")
        assert_common_shape(r, "count")

        assert r["method"] == "泊松率比（IRR）"
        assert r["statistic_name"] == "Z"
        assert r["effect_measure"] == "IRR"
        assert 0 < r["irr"] < 1, "试验组事件率更低，IRR 应小于 1"
        assert_ci(*r["irr_ci"], point=r["irr"])

        for row in r["groups"]:
            assert row["exposure"] > 0
            assert row["rate"] == pytest.approx(row["events"] / row["exposure"])

    @pytest.mark.switch
    def test_quasi_poisson_switch_on_overdispersion(self,
                                                   df_count_overdispersed):
        """方差 > 2×均值 → 过散布校正，置信区间被放宽"""
        r = analyze_count(df_count_overdispersed, "分组", "急性加重次数",
                          TWO_GROUPS, exposure_col="随访人年")
        assert_common_shape(r, "count")
        assert r["method"] == "泊松率比（过散布校正，准泊松稳健方差）"
        assert r["data_driven_switch"], "过散布校正须留痕"
        assert_ci(*r["irr_ci"], point=r["irr"])

    def test_without_exposure_column(self, df_count):
        """未提供暴露列时须仍能给出率比（以人数为暴露）"""
        r = analyze_count(df_count, "分组", "急性加重次数", TWO_GROUPS)
        assert_common_shape(r, "count")
        assert r["irr"] > 0

    @pytest.mark.guard
    def test_guard_zero_events_group(self):
        """某组事件数为 0 → 泊松率比无法估计"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 10 + [G_CTL] * 10,
            "次数": [0] * 10 + [2] * 10,
            "人年": [1.0] * 20,
        })
        r = analyze_count(df, "分组", "次数", TWO_GROUPS, exposure_col="人年")
        assert_error(r, "事件数为 0")

    @pytest.mark.guard
    def test_guard_zero_exposure(self):
        """暴露时间为 0 → 率比无法估计"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 10 + [G_CTL] * 10,
            "次数": [1] * 20,
            "人年": [0.0] * 20,
        })
        r = analyze_count(df, "分组", "次数", TWO_GROUPS, exposure_col="人年")
        assert_error(r, "暴露时间不足")

    @pytest.mark.guard
    def test_guard_group_not_matched(self, df_count):
        """组名匹配失败 → 错误契约"""
        r = analyze_count(df_count, "分组", "急性加重次数",
                          ["无此组", "亦无此组"], exposure_col="随访人年")
        assert_error(r)


# ============================================================
# analyze_correlation
# ============================================================
class TestAnalyzeCorrelation:
    def test_pearson_normal_path(self, df_correlation):
        """双变量正态 → Pearson，r 为正且区间不含 0"""
        r = analyze_correlation(df_correlation, "基线评分", "终点评分")
        assert_common_shape(r, "correlation")

        assert r["statistic_name"] == "r"
        assert r["effect_measure"] == "r"
        assert 0.5 < r["r"] < 1.0
        assert_ci(*r["r_ci"], point=r["r"])
        assert r["r_ci"][0] > 0, "强相关时区间下界应大于 0"
        assert r["significant"] is True

        assert len(r["groups"]) == 1
        assert r["groups"][0]["group"] == "基线评分 × 终点评分"
        assert r["groups"][0]["n"] == 80

    @pytest.mark.switch
    def test_spearman_switch_on_skewed(self, df_correlation_skewed):
        """强偏态 → 自动切换 Spearman，统计量名改为 ρ"""
        r = analyze_correlation(df_correlation_skewed, "基线评分", "终点评分")
        assert_common_shape(r, "correlation")
        assert r["statistic_name"] == "ρ"
        assert r["data_driven_switch"], "相关方法切换须留痕"

    def test_planned_family_respected(self, df_correlation_skewed):
        """SAP 预设 Pearson 时须遵从预设，不因分布另行择优"""
        r = analyze_correlation(df_correlation_skewed, "基线评分", "终点评分",
                                planned_family="pearson")
        assert_common_shape(r, "correlation")
        assert r["statistic_name"] == "r", "预设 Pearson 时不得擅自切换"

    def test_planned_spearman_respected(self, df_correlation):
        """SAP 预设 Spearman 时须遵从预设"""
        r = analyze_correlation(df_correlation, "基线评分", "终点评分",
                                planned_family="spearman")
        assert_common_shape(r, "correlation")
        assert r["statistic_name"] == "ρ"

    @pytest.mark.guard
    def test_guard_insufficient_pairs(self):
        """有效配对不足 3 例 → 错误契约"""
        df = pd.DataFrame({"x": [1.0, 2.0], "y": [2.0, 4.0]})
        r = analyze_correlation(df, "x", "y")
        assert_error(r, "不足 3 例")

    @pytest.mark.guard
    def test_guard_non_numeric_pairs(self):
        """全部为非数值 → 有效配对为 0，错误契约"""
        df = pd.DataFrame({"x": ["a", "b", "c", "d"], "y": ["e", "f", "g", "h"]})
        r = analyze_correlation(df, "x", "y")
        assert_error(r, "不足 3 例")
