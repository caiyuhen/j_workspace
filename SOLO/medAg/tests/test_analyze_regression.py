# -*- coding: utf-8 -*-
"""
回归族回归测试：analyze_logistic / analyze_linreg / analyze_ancova / analyze_cmh

被测函数（均在 backend/modules/statistical_analysis/service.py）
----------------------------------------------------------------
- analyze_logistic：二分类终点的 Logistic 回归，报 OR
- analyze_linreg  ：连续终点的线性回归，报 β（校正后均差）
- analyze_ancova  ：连续终点的协方差分析，报校正后均差 + 组别整体 F
- analyze_cmh     ：二分类终点的 CMH 分层卡方，报合并 OR

覆盖点
------
1. 正常路径：方法名、统计量名、效应量方向、置信区间包含点估计
2. 协变量处理：入模标签、哑变量命名、恒定列/高基数列被剔除并留痕
3. 依数据切换与留痕：ANCOVA 无协变量降级、CMH 分层退化/剔层/效应修饰
4. 契约守卫：linreg 的 data_driven_switch 恒为 None；参照组恒为首个有样本组
5. 前置守卫：组数不足、终点单一取值、样本量少于模型参数个数

注意
----
本文件只从 service 直接导入，因为这 4 个函数未在包 __init__ 中导出。
所有数值断言均以实际运行取证为准，不做理论推断。
"""
import numpy as np
import pandas as pd
import pytest

from backend.modules.statistical_analysis.service import (
    analyze_ancova,
    analyze_cmh,
    analyze_linreg,
    analyze_logistic,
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


# ======================================================================
# analyze_logistic
# ======================================================================
@requires_statsmodels
class TestAnalyzeLogistic:
    """二分类终点 Logistic 回归"""

    # ---------- 正常路径 ----------
    def test_with_covariates(self, df_cov_binary):
        r = analyze_logistic(
            df_cov_binary, "分组", "疗效", TWO_GROUPS,
            covariates=["年龄", "性别"])
        assert_common_shape(r, "logistic")

        assert r["method"] == "Logistic 回归（校正协变量：年龄、性别=男）"
        assert r["statistic_name"] == "Wald Z"
        assert r["n_used"] == 120

        # 分类协变量按 levels[1:] 造哑变量，标签形如「列名=水平」
        assert r["covariates"] == ["年龄", "性别=男"]
        assert r["dropped_covariates"] == []

        # 参照组恒为 groups 中首个有样本的组
        assert r["reference_group"] == G_EXP

        assert_ci(*r["or_ci"], point=r["or"])
        assert_regression_effect(r, null_value=1.0, is_log=True)
        assert r["effect_measure"] == "OR"
        assert r["effect_value"] == r["or"]
        assert tuple(r["effect_ci"]) == tuple(r["or_ci"])

        assert r["data_driven_switch"] is None, "未发生分离时不得留痕"

    def test_group_rows_shape(self, df_cov_binary):
        """groups 行应带 n/events/rate，且顺序与传入 groups 一致"""
        r = analyze_logistic(df_cov_binary, "分组", "疗效", TWO_GROUPS)
        rows = assert_ok(r)["groups"]

        assert [g["group"] for g in rows] == [G_EXP, G_CTL]
        for g in rows:
            assert g["n"] > 0
            assert 0 <= g["events"] <= g["n"]
            assert g["rate"] == pytest.approx(g["events"] / g["n"])

    def test_terms_first_is_group_effect(self, df_cov_binary):
        """terms[0] 必须是组间效应项，且与顶层 or/p_value 同源"""
        r = analyze_logistic(
            df_cov_binary, "分组", "疗效", TWO_GROUPS, covariates=["年龄"])
        terms = assert_ok(r)["terms"]

        assert terms[0]["term"] == f"{G_CTL} vs {G_EXP}"
        assert terms[0]["exp_coef"] == r["or"]
        assert terms[0]["p_value"] == r["p_value"]
        assert terms[0]["stat"] == r["statistic"]
        # 协变量项紧随其后
        assert [t["term"] for t in terms[1:]] == ["年龄"]

    def test_no_covariates_label(self, df_cov_binary):
        r = analyze_logistic(df_cov_binary, "分组", "疗效", TWO_GROUPS)
        assert_ok(r)
        assert r["method"] == "Logistic 回归（未纳入协变量）"
        assert r["covariates"] == []

    # ---------- 协变量剔除 ----------
    def test_covariate_dropped(self, df_cov_binary):
        """恒定列与高基数列必须被剔除，且在 dropped_covariates 留痕"""
        df = df_cov_binary.copy()
        df["恒定列"] = "同一值"
        df["高基数"] = [f"编码{i}" for i in range(len(df))]

        r = analyze_logistic(
            df, "分组", "疗效", TWO_GROUPS,
            covariates=["年龄", "恒定列", "高基数"])
        assert_ok(r)

        assert r["covariates"] == ["年龄"]
        assert r["dropped_covariates"] == [
            "恒定列（取值单一或全空）",
            "高基数（120 个水平过多，未作为哑变量入模）",
        ]
        assert r["method"] == "Logistic 回归（校正协变量：年龄）"

    # ---------- 前置守卫 ----------
    def test_guard_single_outcome_value(self):
        df = pd.DataFrame(
            [{"分组": G_EXP, "疗效": 1} for _ in range(10)]
            + [{"分组": G_CTL, "疗效": 1} for _ in range(10)])
        msg = assert_error(
            analyze_logistic(df, "分组", "疗效", TWO_GROUPS), "单一取值")
        assert "Logistic 回归无法估计" in msg

    def test_guard_single_group(self):
        df = pd.DataFrame([{"分组": G_EXP, "疗效": i % 2} for i in range(10)])
        assert_error(
            analyze_logistic(df, "分组", "疗效", TWO_GROUPS),
            "可归组样本不足两组")


# ======================================================================
# analyze_linreg
# ======================================================================
@requires_statsmodels
class TestAnalyzeLinreg:
    """连续终点线性回归"""

    def test_with_covariates(self, df_cov_continuous):
        r = analyze_linreg(
            df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
            covariates=["基线评分", "年龄"])
        assert_common_shape(r, "linreg")

        assert r["method"] == "线性回归（校正协变量：基线评分、年龄）"
        assert r["statistic_name"] == "t"
        assert r["covariates"] == ["基线评分", "年龄"]
        assert r["reference_group"] == G_EXP
        assert r["n_used"] == 120

        assert 0.0 < r["r_squared"] < 1.0

        # beta 与 mean_diff 是同一个数的两种叫法，必须严格相等
        assert r["beta"] == r["mean_diff"]
        assert tuple(r["beta_ci"]) == tuple(r["mean_diff_ci"])
        assert_ci(*r["beta_ci"], point=r["beta"])

        assert_regression_effect(r, null_value=0.0, is_log=False)
        assert r["effect_measure"] == "β（校正后均差）"
        assert r["effect_value"] == r["beta"]

    def test_switch_always_none(self, df_cov_continuous):
        """线性回归不做任何依数据切换，该键硬编码为 None，属对外契约"""
        for cov in (None, ["基线评分", "年龄"]):
            r = analyze_linreg(
                df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
                covariates=cov)
            assert_ok(r)
            assert r["data_driven_switch"] is None

    def test_covariate_adjustment_changes_estimate(self, df_cov_continuous):
        """校正基线后效应估计应与未校正不同，证明协变量确实入模"""
        raw = analyze_linreg(
            df_cov_continuous, "分组", "终点评分", TWO_GROUPS)
        adj = analyze_linreg(
            df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
            covariates=["基线评分", "年龄"])
        assert_ok(raw)
        assert_ok(adj)

        assert raw["beta"] != adj["beta"]
        assert adj["r_squared"] > raw["r_squared"], "纳入协变量后 R² 应提高"
        assert raw["method"] == "线性回归（未纳入协变量）"

    def test_guard_sample_less_than_params(self):
        df = pd.DataFrame([
            {"分组": G_EXP, "终点评分": 10.0},
            {"分组": G_CTL, "终点评分": 12.0},
        ])
        msg = assert_error(
            analyze_linreg(df, "分组", "终点评分", TWO_GROUPS),
            "少于模型参数个数")
        assert "线性回归无法估计" in msg

    def test_guard_single_group(self):
        df = pd.DataFrame(
            [{"分组": G_EXP, "终点评分": float(i)} for i in range(20)])
        assert_error(
            analyze_linreg(df, "分组", "终点评分", TWO_GROUPS),
            "无法拟合线性回归")


# ======================================================================
# analyze_ancova
# ======================================================================
@requires_statsmodels
class TestAnalyzeAncova:
    """连续终点协方差分析"""

    def test_with_covariates(self, df_cov_continuous):
        r = analyze_ancova(
            df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
            covariates=["基线评分", "年龄"])
        assert_common_shape(r, "ancova")

        assert r["method"] == "协方差分析（ANCOVA）（校正协变量：基线评分、年龄）"
        assert r["statistic_name"] == "F（组别整体）"
        assert r["statistic"] > 0, "F 统计量必须为正"
        assert r["n_groups"] == 2
        assert 0.0 < r["r_squared"] < 1.0

        assert_ci(*r["adj_mean_diff_ci"], point=r["adj_mean_diff"])
        assert_regression_effect(r, null_value=0.0, is_log=False)
        assert r["effect_measure"] == "校正后均差"
        assert r["effect_value"] == r["adj_mean_diff"]

        assert r["data_driven_switch"] is None

    def test_f_equals_squared_t_in_two_groups(self, df_cov_continuous):
        """两组时组别整体 F 应等于回归 t 的平方，据此验证对比矩阵搭对了"""
        anc = analyze_ancova(
            df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
            covariates=["基线评分", "年龄"])
        lin = analyze_linreg(
            df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
            covariates=["基线评分", "年龄"])
        assert_ok(anc)
        assert_ok(lin)

        assert anc["statistic"] == pytest.approx(lin["statistic"] ** 2)
        assert anc["p_value"] == pytest.approx(lin["p_value"])
        assert anc["adj_mean_diff"] == lin["beta"]

    def test_switch_when_no_covariate(self, df_cov_continuous):
        """定位不到协变量时不得伪装成 ANCOVA，须写明等价于方差分析"""
        r = analyze_ancova(df_cov_continuous, "分组", "终点评分", TWO_GROUPS)
        assert_ok(r)

        assert r["method"] == "协方差分析（ANCOVA）（未纳入协变量）"
        note = r["data_driven_switch"]
        assert note is not None
        assert "未定位到可用的基线协变量" in note
        assert "等价于方差分析" in note

    def test_switch_when_covariate_all_dropped(self, df_cov_continuous):
        """协变量全部被剔除，等同于没有协变量，同样必须留痕"""
        df = df_cov_continuous.copy()
        df["恒定列"] = 1.0

        r = analyze_ancova(
            df, "分组", "终点评分", TWO_GROUPS, covariates=["恒定列"])
        assert_ok(r)

        assert r["covariates"] == []
        assert r["dropped_covariates"] == ["恒定列（取值单一）"]
        assert "等价于方差分析" in r["data_driven_switch"]

    def test_three_groups(self, df_cov_continuous):
        """三组传入时不得截断，n_groups 应如实反映纳入组数"""
        df = df_cov_continuous.copy()
        extra = df.head(30).copy()
        extra["分组"] = G_THIRD
        df = pd.concat([df, extra], ignore_index=True)

        r = analyze_ancova(
            df, "分组", "终点评分", THREE_GROUPS, covariates=["基线评分"])
        assert_ok(r)

        assert r["n_groups"] == 3
        assert len(r["groups"]) == 3
        assert r["statistic_name"] == "F（组别整体）"

    def test_guard_sample_less_than_params(self):
        df = pd.DataFrame([
            {"分组": G_EXP, "终点评分": 10.0},
            {"分组": G_CTL, "终点评分": 12.0},
        ])
        msg = assert_error(
            analyze_ancova(df, "分组", "终点评分", TWO_GROUPS),
            "少于模型参数个数")
        assert "协方差分析无法估计" in msg

    def test_guard_single_group(self):
        df = pd.DataFrame(
            [{"分组": G_EXP, "终点评分": float(i)} for i in range(20)])
        assert_error(
            analyze_ancova(df, "分组", "终点评分", TWO_GROUPS),
            "无法完成协方差分析")


# ======================================================================
# analyze_cmh
# ======================================================================
class TestAnalyzeCmh:
    """二分类终点 CMH 分层卡方检验（自实现 MH + RBG 方差，不依赖 statsmodels）"""

    # ---------- 正常路径 ----------
    def test_stratified_normal_path(self, df_cmh):
        r = analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS,
                        strata_col="研究中心")
        assert_common_shape(r, "cmh")

        assert r["method"] == "CMH 分层卡方检验（分层因子：研究中心）"
        assert r["statistic_name"] == "Mantel-Haenszel χ²"
        assert r["statistic"] > 0
        assert r["strata_column"] == "研究中心"
        assert r["n_used"] == 180
        assert r["dropped_strata"] == []
        assert r["data_driven_switch"] is None, "各层 OR 方向一致时不应留痕"

        assert_ci(*r["or_ci"], point=r["or"])
        assert_regression_effect(r, null_value=1.0, is_log=True)
        assert r["effect_measure"] == "合并 OR"
        assert r["effect_value"] == r["or"]

    def test_strata_rows(self, df_cmh):
        """三层应逐层给出四格表信息，层名经归一化（去空格并转小写）"""
        r = analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS,
                        strata_col="研究中心")
        strata = assert_ok(r)["strata"]

        assert len(strata) == 3
        assert [s["stratum"] for s in strata] == ["中心a", "中心b", "中心c"]

        for s in strata:
            assert s["n"] == s["exposed_n"] + s["reference_n"]
            assert 0 <= s["exposed_events"] <= s["exposed_n"]
            assert 0 <= s["reference_events"] <= s["reference_n"]
            assert s["or"] > 0

        assert sum(s["n"] for s in strata) == r["n_used"]

    def test_or_direction_is_second_vs_first(self, df_cmh):
        """合并 OR 方向为「第二组 vs 第一组」，参照组为 groups[0]"""
        r = analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS,
                        strata_col="研究中心")
        assert_ok(r)

        assert r["reference_group"] == G_EXP
        assert [g["group"] for g in r["groups"]] == [G_EXP, G_CTL]

        # 夹具中对照组事件率低于试验组，故 OR（对照 vs 试验）应 < 1
        exp_rate = r["groups"][0]["rate"]
        ctl_rate = r["groups"][1]["rate"]
        assert ctl_rate < exp_rate
        assert r["or"] < 1.0

        # 反转 groups 顺序，OR 应变为原值的倒数方向（> 1）
        rev = analyze_cmh(df_cmh, "分组", "疗效", [G_CTL, G_EXP],
                          strata_col="研究中心")
        assert_ok(rev)
        assert rev["reference_group"] == G_CTL
        assert rev["or"] > 1.0
        assert rev["p_value"] == pytest.approx(r["p_value"])

    # ---------- 依数据退化与留痕 ----------
    def test_switch_when_no_strata_column(self, df_cmh):
        r = analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS)
        assert_ok(r)

        assert r["method"] == "CMH 分层卡方检验（未分层）"
        assert r["strata_column"] is None
        assert len(r["strata"]) == 1
        assert r["strata"][0]["stratum"] == "全体"
        assert "未定位到分层因子列" in r["data_driven_switch"]

    def test_switch_when_single_level(self, df_cmh):
        df = df_cmh.copy()
        df["研究中心"] = "唯一中心"

        r = analyze_cmh(df, "分组", "疗效", TWO_GROUPS, strata_col="研究中心")
        assert_ok(r)

        assert r["method"] == "CMH 分层卡方检验（未分层）"
        assert len(r["strata"]) == 1
        note = r["data_driven_switch"]
        assert "只有 1 个水平" in note
        assert "等价于未分层的合并分析" in note

    def test_switch_when_too_many_levels(self, df_cmh):
        """分层过细（>20 层）会使期望频数过低，须退化为未分层并留痕"""
        df = df_cmh.copy()
        df["研究中心"] = [f"中心{i % 25}" for i in range(len(df))]

        r = analyze_cmh(df, "分组", "疗效", TWO_GROUPS, strata_col="研究中心")
        assert_ok(r)

        assert r["method"] == "CMH 分层卡方检验（未分层）"
        assert len(r["strata"]) == 1
        note = r["data_driven_switch"]
        assert "25 个水平" in note
        assert "分层过细" in note

    def test_dropped_stratum(self, df_cmh):
        """只含单组的层无法对比，须剔除并在 dropped_strata 与留痕中写明"""
        df = pd.concat([
            df_cmh,
            pd.DataFrame([{"分组": G_EXP, "疗效": 1, "研究中心": "中心D"}] * 5),
        ], ignore_index=True)

        r = analyze_cmh(df, "分组", "疗效", TWO_GROUPS, strata_col="研究中心")
        assert_ok(r)

        assert r["dropped_strata"] == ["中心d（该层缺少对比信息，n=5）"]
        assert len(r["strata"]) == 3
        assert r["n_used"] == 180, "被剔除的层不得计入 n_used"
        assert "以下层未纳入合并" in r["data_driven_switch"]
        # 仍有 3 层可合并，故后缀保持分层形态
        assert r["method"] == "CMH 分层卡方检验（分层因子：研究中心）"

    def test_effect_modification_warning(self):
        """各层 OR 分处无效线两侧时须提示效应修饰"""
        rows = []
        for center, e_ev, e_non, c_ev, c_non in (
            ("中心A", 10, 20, 25, 5),
            ("中心B", 20, 10, 5, 25),
        ):
            rows += [{"分组": G_EXP, "疗效": 1, "研究中心": center}] * e_ev
            rows += [{"分组": G_EXP, "疗效": 0, "研究中心": center}] * e_non
            rows += [{"分组": G_CTL, "疗效": 1, "研究中心": center}] * c_ev
            rows += [{"分组": G_CTL, "疗效": 0, "研究中心": center}] * c_non

        r = analyze_cmh(pd.DataFrame(rows), "分组", "疗效", TWO_GROUPS,
                        strata_col="研究中心")
        assert_ok(r)

        layer_ors = [s["or"] for s in r["strata"]]
        assert min(layer_ors) < 0.80 and max(layer_ors) > 1.25
        note = r["data_driven_switch"]
        assert "效应修饰" in note
        assert "合并 OR 的解释须谨慎" in note

    def test_only_first_two_groups_used(self, df_cmh):
        """CMH 为两组对比，传入三组时只取前两组并留痕说明"""
        df = pd.concat([
            df_cmh,
            pd.DataFrame(
                [{"分组": G_THIRD, "疗效": 1, "研究中心": "中心A"}] * 10
                + [{"分组": G_THIRD, "疗效": 0, "研究中心": "中心A"}] * 10),
        ], ignore_index=True)

        r = analyze_cmh(df, "分组", "疗效", THREE_GROUPS,
                        strata_col="研究中心")
        assert_ok(r)

        assert len(r["groups"]) == 2
        assert [g["group"] for g in r["groups"]] == [G_EXP, G_CTL]
        note = r["data_driven_switch"]
        assert "CMH 检验为两组对比" in note
        assert G_THIRD not in note

    # ---------- 前置守卫 ----------
    def test_guard_single_group(self):
        df = pd.DataFrame(
            [{"分组": G_EXP, "疗效": i % 2, "研究中心": "中心A"}
             for i in range(20)])
        assert_error(
            analyze_cmh(df, "分组", "疗效", TWO_GROUPS, strata_col="研究中心"),
            "无法完成 CMH 分层卡方检验")

    def test_guard_no_comparable_stratum(self):
        """所有层都缺少对比信息时必须报错，不得给出无意义的合并 OR"""
        df = pd.DataFrame(
            [{"分组": G_EXP, "疗效": 1, "研究中心": "中心A"}] * 5
            + [{"分组": G_EXP, "疗效": 1, "研究中心": "中心B"}] * 5
            + [{"分组": G_CTL, "疗效": 1, "研究中心": "中心C"}] * 5)
        assert_error(
            analyze_cmh(df, "分组", "疗效", TWO_GROUPS, strata_col="研究中心"),
            "CMH 分层卡方检验无法计算")


# ======================================================================
# 跨函数一致性
# ======================================================================
@requires_statsmodels
class TestRegressionFamilyConsistency:
    """回归族对外契约的横向守卫"""

    def test_reference_group_is_first_available(self, df_cov_binary,
                                               df_cov_continuous, df_cmh):
        """四个函数的参照组一律为 groups 中首个有样本的组"""
        assert analyze_logistic(
            df_cov_binary, "分组", "疗效", TWO_GROUPS)["reference_group"] == G_EXP
        assert analyze_linreg(
            df_cov_continuous, "分组", "终点评分",
            TWO_GROUPS)["reference_group"] == G_EXP
        assert analyze_ancova(
            df_cov_continuous, "分组", "终点评分",
            TWO_GROUPS)["reference_group"] == G_EXP
        assert analyze_cmh(
            df_cmh, "分组", "疗效", TWO_GROUPS,
            strata_col="研究中心")["reference_group"] == G_EXP

    def test_effect_null_and_log_flags(self, df_cov_binary,
                                      df_cov_continuous, df_cmh):
        """比值型效应量走对数刻度、无效值 1；差值型走原刻度、无效值 0"""
        ratio = [
            analyze_logistic(df_cov_binary, "分组", "疗效", TWO_GROUPS),
            analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS,
                        strata_col="研究中心"),
        ]
        for r in ratio:
            assert_regression_effect(r, null_value=1.0, is_log=True)
            assert r["effect_value"] > 0, "比值型效应量必须为正"

        diff = [
            analyze_linreg(df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
                           covariates=["基线评分"]),
            analyze_ancova(df_cov_continuous, "分组", "终点评分", TWO_GROUPS,
                           covariates=["基线评分"]),
        ]
        for r in diff:
            assert_regression_effect(r, null_value=0.0, is_log=False)

    def test_endpoint_type_matches_family(self, df_cov_binary,
                                          df_cov_continuous, df_cmh):
        """endpoint_type 是前端选渲染分支的依据，不得与方法族错位"""
        pairs = [
            (analyze_logistic(df_cov_binary, "分组", "疗效", TWO_GROUPS),
             "logistic"),
            (analyze_linreg(df_cov_continuous, "分组", "终点评分", TWO_GROUPS),
             "linreg"),
            (analyze_ancova(df_cov_continuous, "分组", "终点评分", TWO_GROUPS),
             "ancova"),
            (analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS,
                         strata_col="研究中心"), "cmh"),
        ]
        for r, expected in pairs:
            assert_common_shape(r, expected)

    def test_all_expose_switch_key(self, df_cov_binary, df_cov_continuous,
                                   df_cmh):
        """回归族四函数一律带 data_driven_switch 键（值可为 None）"""
        results = [
            analyze_logistic(df_cov_binary, "分组", "疗效", TWO_GROUPS),
            analyze_linreg(df_cov_continuous, "分组", "终点评分", TWO_GROUPS),
            analyze_ancova(df_cov_continuous, "分组", "终点评分", TWO_GROUPS),
            analyze_cmh(df_cmh, "分组", "疗效", TWO_GROUPS,
                        strata_col="研究中心"),
        ]
        for r in results:
            assert "data_driven_switch" in r
