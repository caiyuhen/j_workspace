# -*- coding: utf-8 -*-
"""
多组（≥3 臂）连续终点回归测试：analyze_multi_group

被测函数：backend/modules/statistical_analysis/service.py::analyze_multi_group

覆盖点
------
1. 正常路径：同方差正态数据 → 单因素方差分析（ANOVA），效应量 η²
2. 依数据切换：偏态/方差不齐 → Kruskal-Wallis，效应量 ε²
3. SAP 预设优先：planned_family 写定时不得依数据擅自切换
4. 不做 [:2] 截断：三组数据必须全部纳入检验
5. 前置守卫：组数不足 3、组样本量不足 2 例、组名匹配不上
"""
import pandas as pd
import pytest

from backend.modules.statistical_analysis.service import analyze_multi_group
from tests.conftest import (
    G_CTL,
    G_EXP,
    G_THIRD,
    THREE_GROUPS,
    TWO_GROUPS,
    assert_common_shape,
    assert_error,
)


class TestAnalyzeMultiGroup:
    """三组及以上连续终点比较"""

    # ---------- 正常路径 ----------
    def test_anova_normal_path(self, df_multi_group):
        r = analyze_multi_group(df_multi_group, "分组", "评分", THREE_GROUPS)
        assert_common_shape(r, "multi_group")

        assert r["method"] == "单因素方差分析（ANOVA）"
        assert r["statistic_name"] == "F"
        assert r["statistic"] > 0
        assert r["effect_measure"] == "η²"
        assert 0.0 <= r["effect_size"] <= 1.0
        assert r["data_driven_switch"] is None, "未发生切换时不得留痕"

        assert r["n_groups"] == 3
        assert [row["n"] for row in r["groups"]] == [40, 40, 40]
        assert r["significant"] is True, "夹具均值差异明显，应达显著"

    def test_group_descriptives_complete(self, df_multi_group):
        """每组须给出 mean/sd/median/q1/q3，且分位数有序"""
        r = analyze_multi_group(df_multi_group, "分组", "评分", THREE_GROUPS)
        for row in r["groups"]:
            for key in ("mean", "sd", "median", "q1", "q3"):
                assert key in row, f"组描述缺少 {key}"
                assert row[key] is not None
            assert row["q1"] <= row["median"] <= row["q3"]
            assert row["sd"] > 0

    def test_group_order_preserved(self, df_multi_group):
        """输出组顺序须与传入 groups 顺序一致"""
        r = analyze_multi_group(df_multi_group, "分组", "评分", THREE_GROUPS)
        assert [row["group"] for row in r["groups"]] == THREE_GROUPS

    def test_all_groups_included_no_truncation(self, df_multi_group):
        """
        契约守卫：与两组分支不同，本函数不做 [:2] 截断。

        若被误改为只取前两组，n_groups 会变成 2、总样本量少 40 例。
        """
        r = analyze_multi_group(df_multi_group, "分组", "评分", THREE_GROUPS)
        assert r["n_groups"] == 3
        assert sum(row["n"] for row in r["groups"]) == 120

    # ---------- 依数据切换 ----------
    @pytest.mark.switch
    def test_kruskal_switch_on_skewed_data(self, df_multi_group_skewed):
        r = analyze_multi_group(df_multi_group_skewed, "分组", "评分",
                                THREE_GROUPS)
        assert_common_shape(r, "multi_group")

        assert r["method"] == "Kruskal-Wallis 检验"
        assert r["statistic_name"] == "H"
        assert r["statistic"] > 0
        assert r["effect_measure"] == "ε²"
        assert r["effect_size"] is not None

        switch = r["data_driven_switch"]
        assert switch, "依数据切换必须留痕，否则违反 ICH E9 方法偏离记录要求"
        assert "Kruskal-Wallis" in switch
        assert "正态性或方差齐性不满足" in switch

    @pytest.mark.switch
    def test_kruskal_switch_on_unequal_variance(self):
        """正态但方差严重不齐 → 同样应切换，且切换说明含 Levene P 值"""
        import numpy as np

        rng = np.random.default_rng(31415926)
        n = 40
        df = pd.DataFrame({
            "分组": [G_EXP] * n + [G_CTL] * n + [G_THIRD] * n,
            "评分": np.concatenate([
                rng.normal(70, 1.5, size=n),
                rng.normal(68, 15.0, size=n),
                rng.normal(66, 30.0, size=n),
            ]),
        })
        r = analyze_multi_group(df, "分组", "评分", THREE_GROUPS)
        assert r["method"] == "Kruskal-Wallis 检验"
        assert "Levene P=" in r["data_driven_switch"]

    # ---------- SAP 预设优先 ----------
    def test_planned_anova_not_overridden(self, df_multi_group_skewed):
        """SAP 写定 anova 时，即使数据偏态也不得切换，且不得留切换痕迹"""
        r = analyze_multi_group(df_multi_group_skewed, "分组", "评分",
                                THREE_GROUPS, planned_family="anova")
        assert r["method"] == "单因素方差分析（ANOVA）"
        assert r["statistic_name"] == "F"
        assert r["effect_measure"] == "η²"
        assert r["data_driven_switch"] is None

    def test_planned_kruskal_not_overridden(self, df_multi_group):
        """SAP 写定 kruskal 时，即使数据满足正态也须照办"""
        r = analyze_multi_group(df_multi_group, "分组", "评分",
                                THREE_GROUPS, planned_family="kruskal")
        assert r["method"] == "Kruskal-Wallis 检验"
        assert r["statistic_name"] == "H"
        assert r["effect_measure"] == "ε²"
        assert r["data_driven_switch"] is None

    def test_unknown_planned_family_falls_back_to_data_driven(
            self, df_multi_group):
        """无法识别的 planned_family 视为未写定，回到依数据选择"""
        r = analyze_multi_group(df_multi_group, "分组", "评分",
                                THREE_GROUPS, planned_family="不存在的方法")
        assert r["method"] == "单因素方差分析（ANOVA）"

    # ---------- 数据清洗 ----------
    def test_non_numeric_values_coerced(self):
        """非数值终点值须被丢弃，不得污染样本量"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 5 + [G_CTL] * 5 + [G_THIRD] * 5,
            "评分": [70, 72, "缺失", 68, 71,
                   65, 66, None, 64, 67,
                   60, 61, "NA", 59, 62],
        })
        r = analyze_multi_group(df, "分组", "评分", THREE_GROUPS)
        assert [row["n"] for row in r["groups"]] == [4, 4, 4]

    # ---------- 前置守卫 ----------
    @pytest.mark.guard
    def test_guard_less_than_three_groups(self, df_multi_group):
        r = analyze_multi_group(df_multi_group, "分组", "评分", TWO_GROUPS)
        assert_error(r, "多组比较需要 3 组及以上")

    @pytest.mark.guard
    def test_guard_group_sample_too_small(self):
        """某组仅 1 例 → 无法算标准差，须拦截并点名该组"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 5 + [G_CTL] * 5 + [G_THIRD] * 1,
            "评分": [70, 72, 71, 69, 73,
                   65, 66, 64, 67, 63,
                   60],
        })
        r = analyze_multi_group(df, "分组", "评分", THREE_GROUPS)
        msg = assert_error(r, "样本量不足 2 例")
        assert G_THIRD in msg, "错误信息须点名样本量不足的具体组"

    @pytest.mark.guard
    def test_guard_group_not_matched(self, df_multi_group):
        """组名完全匹配不上 → 各组均 0 例，按样本量不足拦截"""
        r = analyze_multi_group(df_multi_group, "分组", "评分",
                                ["甲组", "乙组", "丙组"])
        assert_error(r, "样本量不足 2 例")

    @pytest.mark.guard
    def test_guard_empty_dataframe(self):
        df = pd.DataFrame({"分组": [], "评分": []})
        r = analyze_multi_group(df, "分组", "评分", THREE_GROUPS)
        assert_error(r)
