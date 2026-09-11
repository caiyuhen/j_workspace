"""
生存分析回归测试：analyze_survival

特别注意（依 service.py 实源码）：
  1. analyze_survival 是 13 个函数中**唯一不含 data_driven_switch 键**的，
     故本文件显式断言该键缺失，防止后续改动悄悄改变契约；
  2. 主路径用 lifelines.statistics.logrank_test，
     失败时回退 statsmodels.duration.survfunc.survdiff。
     历史上曾误写为 statsmodels.duration.hypothesis_test.compare_survival
     （该模块不存在），导致回退分支抛 'NoneType' object is not callable。
     本文件用 monkeypatch 强制屏蔽 lifelines 来覆盖回退分支，
     确保该缺陷不会复发；
  3. HR 由 statsmodels PHReg 尽力计算，失败时保持 None 而不报错，
     故 HR 相关断言必须容忍 None。
"""
from __future__ import annotations

import builtins

import pandas as pd
import pytest

from backend.modules.statistical_analysis.service import analyze_survival
from tests.conftest import (
    G_CTL,
    G_EXP,
    TWO_GROUPS,
    assert_ci,
    assert_common_shape,
    assert_error,
)


class TestAnalyzeSurvival:
    def test_logrank_normal_path(self, df_survival):
        """常规路径：Log-rank 检验，试验组生存更优"""
        r = analyze_survival(df_survival, "分组", "生存时间", "事件",
                             TWO_GROUPS)
        assert_common_shape(r, "survival")

        assert r["method"] == "Log-rank 检验"
        assert r["statistic_name"] == "χ²"
        assert r["statistic"] is not None and r["statistic"] > 0
        assert r["effect_measure"] == "HR"
        assert r["significant"] is True, "夹具风险差异明显，应达显著"

        assert [row["n"] for row in r["groups"]] == [60, 60]
        for row in r["groups"]:
            assert 0 <= row["events"] <= row["n"]
            assert row["median_time"] is None or row["median_time"] > 0

        # HR 的参照方向以源码注释为准：HR > 1 表示第二组（groups[1]，
        # 此处为对照组）风险更高。夹具中对照组生存时间尺度更短
        # （scale 10 vs 24），故 HR 应显著大于 1。
        # PHReg 估计失败时该键为 None，不影响 Log-rank 结论。
        if r["hr"] is not None:
            assert r["hr"] > 1.0, "对照组风险更高，HR 须 > 1"
            assert_ci(r["hr_ci_low"], r["hr_ci_high"], point=r["hr"])
            assert r["hr_ci_low"] > 1.0, "风险差异明显，CI 下界应越过 1"

    def test_no_data_driven_switch_key(self, df_survival):
        """契约守卫：analyze_survival 不含 data_driven_switch 键"""
        r = analyze_survival(df_survival, "分组", "生存时间", "事件",
                             TWO_GROUPS)
        assert "data_driven_switch" not in r, (
            "analyze_survival 历来不返回 data_driven_switch；"
            "若需新增，须同步更新 CSR 写入逻辑与本用例"
        )

    def test_survdiff_fallback_when_lifelines_missing(self, df_survival,
                                                      monkeypatch):
        """
        屏蔽 lifelines → 必须回退 statsmodels survdiff 且给出有效结果。

        这是历史缺陷的回归防线：回退分支曾因导入错误模块而崩溃。
        """
        real_import = builtins.__import__

        def _blocked(name, *args, **kwargs):
            if name.startswith("lifelines"):
                raise ImportError("测试用例强制屏蔽 lifelines")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _blocked)

        r = analyze_survival(df_survival, "分组", "生存时间", "事件",
                             TWO_GROUPS)
        # statsmodels 已安装，survdiff 可用，故应成功而非报错
        assert_common_shape(r, "survival")
        assert r["statistic"] is not None, "回退路径须给出卡方统计量"
        assert r["p_value"] is not None

    def test_chinese_event_encoding(self):
        """事件列用中文「是/否」时，to_numeric 会全部转为缺失 → 数据为空"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 5 + [G_CTL] * 5,
            "生存时间": [10.0, 12.0, 8.0, 15.0, 9.0,
                       6.0, 5.0, 7.0, 4.0, 8.0],
            "事件": ["是", "否", "是", "是", "否",
                   "是", "是", "否", "是", "是"],
        })
        r = analyze_survival(df, "分组", "生存时间", "事件", TWO_GROUPS)
        assert_error(r, "生存数据为空")

    def test_all_censored(self):
        """全部删失（事件列全为 0）→ 无事件，仍不应抛异常"""
        n = 20
        df = pd.DataFrame({
            "分组": [G_EXP] * n + [G_CTL] * n,
            "生存时间": list(range(1, n + 1)) * 2,
            "事件": [0] * (2 * n),
        })
        r = analyze_survival(df, "分组", "生存时间", "事件", TWO_GROUPS)
        # 无事件时 Log-rank 无法区分，返回成功或错误契约均可接受，
        # 关键是不得抛异常
        assert isinstance(r, dict)
        if "error" not in r:
            assert all(row["events"] == 0 for row in r["groups"])

    @pytest.mark.guard
    def test_guard_empty_after_coercion(self):
        """时间列全非数值 → 强转后为空，错误契约"""
        df = pd.DataFrame({
            "分组": [G_EXP] * 5 + [G_CTL] * 5,
            "生存时间": ["未知"] * 10,
            "事件": [1, 0] * 5,
        })
        r = analyze_survival(df, "分组", "生存时间", "事件", TWO_GROUPS)
        assert_error(r, "生存数据为空")

    @pytest.mark.guard
    def test_guard_group_not_matched_with_diagnostic(self, df_survival):
        """
        组名匹配失败 → 错误文案须含诊断信息（匹配行数 + 实际组名）。

        这条诊断是排查「need at least one array」类问题的关键线索，
        不得在后续改动中被简化掉。
        """
        r = analyze_survival(df_survival, "分组", "生存时间", "事件",
                             ["甲组", "乙组"])
        msg = assert_error(r, "无法按组名划分数据")
        assert "匹配 0 行" in msg, f"须报告匹配行数，实际：{msg}"
        assert "数据中实际组名" in msg, f"须列出实际组名，实际：{msg}"
        assert G_EXP in msg or G_CTL in msg, f"实际组名须出现在诊断中：{msg}"

    @pytest.mark.guard
    def test_guard_single_group_only(self):
        """只有一组 → 另一组为空，错误契约含诊断"""
        n = 20
        df = pd.DataFrame({
            "分组": [G_EXP] * n,
            "生存时间": list(range(1, n + 1)),
            "事件": [1, 0] * (n // 2),
        })
        r = analyze_survival(df, "分组", "生存时间", "事件", TWO_GROUPS)
        assert_error(r, "无法按组名划分数据")

    @pytest.mark.guard
    def test_guard_empty_dataframe(self):
        """空数据框 → 错误契约"""
        df = pd.DataFrame({"分组": [], "生存时间": [], "事件": []})
        r = analyze_survival(df, "分组", "生存时间", "事件", TWO_GROUPS)
        assert_error(r, "生存数据为空")
