"""
统计分析回归测试集：共享夹具与断言工具

设计约束（依 service.py 实源码行为，不依赖记忆）：
  1. 13 个 analyze_* 函数均为同步纯函数，只接收 DataFrame 与列名，
     无数据库/网络依赖，故本文件不提供任何 DB 夹具。
  2. 失败契约统一为返回单键字典 ``{"error": "<中文原因>"}``，
     而非抛异常，故断言工具区分「成功结果」与「错误结果」两类。
  3. 组名匹配走 ``_group_score``：归一化后完全相等得 3 分最稳。
     构造数据时组名与传入 groups 必须字面一致，
     且两组名不得互为子串（避免「暴露组/非暴露组」式的归属冲突），
     故统一使用「试验组 / 对照组」这类互不包含的命名。
  4. 所有随机数据使用固定 seed，保证用例可重复。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

# 允许 pytest 从项目根目录导入 backend 包（pytest.ini 已设 pythonpath，
# 此处再做一次兜底，便于单独以 python 方式运行本目录用例）
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ============================================================
# 依赖可用性标记
# ============================================================
def _has(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


HAS_STATSMODELS = _has("statsmodels")
HAS_LIFELINES = _has("lifelines")
HAS_SCIPY = _has("scipy")

requires_statsmodels = pytest.mark.skipif(
    not HAS_STATSMODELS, reason="未安装 statsmodels，回归/加权类分析不可执行"
)


# ============================================================
# 常量：组名（互不为子串，保证 _group_score 归属互斥）
# ============================================================
G_EXP = "试验组"
G_CTL = "对照组"
G_THIRD = "安慰剂组"
TWO_GROUPS: List[str] = [G_EXP, G_CTL]
THREE_GROUPS: List[str] = [G_EXP, G_CTL, G_THIRD]


# ============================================================
# 断言工具
# ============================================================
def assert_error(result: Dict[str, Any], keyword: str = "") -> str:
    """断言返回的是错误契约；可选校验错误文案包含指定关键词"""
    assert isinstance(result, dict), f"返回值应为 dict，实为 {type(result)}"
    assert "error" in result, f"应返回错误契约，实际返回键：{sorted(result)}"
    msg = result["error"]
    assert isinstance(msg, str) and msg.strip(), "错误文案不得为空"
    if keyword:
        assert keyword in msg, f"错误文案应包含「{keyword}」，实际为：{msg}"
    return msg


def assert_ok(result: Dict[str, Any]) -> Dict[str, Any]:
    """断言分析成功（未返回 error 键）"""
    assert isinstance(result, dict), f"返回值应为 dict，实为 {type(result)}"
    assert "error" not in result, f"分析不应失败，实际错误：{result.get('error')}"
    return result


def assert_common_shape(result: Dict[str, Any], endpoint_type: str) -> None:
    """
    校验所有 analyze_* 成功返回都必须满足的公共结构。

    公共键（13 个函数共有）：endpoint_type / method / groups /
    statistic_name / statistic / p_value / significant
    注意：effect_value 等仅回归族有，data_driven_switch 在
    analyze_survival 中不存在，故均不在此处强制。
    """
    assert_ok(result)
    for key in ("endpoint_type", "method", "groups",
                "statistic_name", "p_value", "significant"):
        assert key in result, f"缺少公共键 {key}，实际键：{sorted(result)}"

    assert result["endpoint_type"] == endpoint_type, (
        f"endpoint_type 应为 {endpoint_type}，实为 {result['endpoint_type']}"
    )
    assert isinstance(result["method"], str) and result["method"].strip(), \
        "method 必须是非空中文方法名"
    assert isinstance(result["groups"], list) and result["groups"], \
        "groups 必须是非空列表"
    for row in result["groups"]:
        assert "group" in row and "n" in row, f"分组行缺少 group/n：{row}"

    p = result["p_value"]
    assert p is None or (isinstance(p, float) and 0.0 <= p <= 1.0), \
        f"p_value 应为 None 或 [0,1] 内的浮点，实为 {p!r}"
    assert isinstance(result["significant"], bool), \
        "significant 必须是 bool（不得为 numpy.bool_）"
    if p is not None:
        assert result["significant"] == (p < 0.05), \
            f"significant 与 p_value 不一致：p={p}, sig={result['significant']}"


def assert_ci(low: Any, high: Any, point: Any = None) -> None:
    """校验置信区间上下界有序，且点估计落在区间内"""
    assert low is not None and high is not None, "置信区间不得为 None"
    assert low <= high, f"置信区间上下界颠倒：[{low}, {high}]"
    if point is not None:
        assert low <= point <= high, \
            f"点估计 {point} 未落在区间 [{low}, {high}] 内"


def assert_regression_effect(result: Dict[str, Any], *,
                             null_value: float, is_log: bool) -> None:
    """
    校验回归/加权族特有的效应量四键。

    仅 logistic / linreg / ancova / cmh / mmrm / psm / iptw 具备。
    """
    for key in ("effect_value", "effect_measure", "effect_null", "effect_log"):
        assert key in result, f"回归族应含 {key}，实际键：{sorted(result)}"
    assert result["effect_null"] == null_value, (
        f"effect_null 应为 {null_value}，实为 {result['effect_null']}"
    )
    assert result["effect_log"] is is_log, (
        f"effect_log 应为 {is_log}，实为 {result['effect_log']}"
    )
    assert isinstance(result["effect_measure"], str) and result["effect_measure"]


# ============================================================
# 数据夹具：二分类终点
# ============================================================
@pytest.fixture()
def df_binary():
    """
    二分类终点：两组各 60 例，试验组有效率明显更高。

    期望频数均远大于 5，故走 Pearson 卡方而非 Fisher。
    """
    import pandas as pd

    rows = []
    # 试验组 60 例，45 例有效
    rows += [{"分组": G_EXP, "疗效": 1} for _ in range(45)]
    rows += [{"分组": G_EXP, "疗效": 0} for _ in range(15)]
    # 对照组 60 例，24 例有效
    rows += [{"分组": G_CTL, "疗效": 1} for _ in range(24)]
    rows += [{"分组": G_CTL, "疗效": 0} for _ in range(36)]
    return pd.DataFrame(rows)


@pytest.fixture()
def df_binary_small():
    """
    小样本二分类：期望频数 < 5，触发 Fisher 精确检验。

    2x2 表：试验组 5 例(4 有效) / 对照组 5 例(1 有效)
    """
    import pandas as pd

    rows = []
    rows += [{"分组": G_EXP, "疗效": 1} for _ in range(4)]
    rows += [{"分组": G_EXP, "疗效": 0} for _ in range(1)]
    rows += [{"分组": G_CTL, "疗效": 1} for _ in range(1)]
    rows += [{"分组": G_CTL, "疗效": 0} for _ in range(4)]
    return pd.DataFrame(rows)


@pytest.fixture()
def df_binary_chinese():
    """二分类终点使用中文「是/否」编码，校验 _pos 的多形态兼容"""
    import pandas as pd

    rows = []
    rows += [{"分组": G_EXP, "疗效": "是"} for _ in range(30)]
    rows += [{"分组": G_EXP, "疗效": "否"} for _ in range(10)]
    rows += [{"分组": G_CTL, "疗效": "是"} for _ in range(15)]
    rows += [{"分组": G_CTL, "疗效": "否"} for _ in range(25)]
    return pd.DataFrame(rows)


# ============================================================
# 数据夹具：连续终点
# ============================================================
@pytest.fixture()
def df_continuous():
    """
    连续终点：两组各 50 例，同方差正态，均值差约 5。

    期望走「两独立样本 t 检验」。
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240501)
    a = rng.normal(loc=70.0, scale=8.0, size=50)
    b = rng.normal(loc=65.0, scale=8.0, size=50)
    return pd.DataFrame({
        "分组": [G_EXP] * 50 + [G_CTL] * 50,
        "评分": np.concatenate([a, b]),
    })


@pytest.fixture()
def df_continuous_unequal_var():
    """方差显著不齐：Levene p < 0.05，期望走 Welch 校正 t 检验"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240502)
    a = rng.normal(loc=70.0, scale=2.0, size=60)
    b = rng.normal(loc=72.0, scale=20.0, size=60)
    return pd.DataFrame({
        "分组": [G_EXP] * 60 + [G_CTL] * 60,
        "评分": np.concatenate([a, b]),
    })


@pytest.fixture()
def df_continuous_skewed():
    """强偏态（对数正态）：Shapiro 拒绝正态，期望走 Mann-Whitney U"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240503)
    a = rng.lognormal(mean=1.0, sigma=1.6, size=60)
    b = rng.lognormal(mean=0.5, sigma=1.6, size=60)
    return pd.DataFrame({
        "分组": [G_EXP] * 60 + [G_CTL] * 60,
        "评分": np.concatenate([a, b]),
    })


# ============================================================
# 数据夹具：生存终点
# ============================================================
@pytest.fixture()
def df_survival():
    """
    生存数据：两组各 60 例，试验组风险更低（生存时间更长）。

    事件列为 0/1 指示，删失比例约 25%。
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240504)
    n = 60
    t_exp = rng.exponential(scale=24.0, size=n)
    t_ctl = rng.exponential(scale=10.0, size=n)
    e_exp = rng.binomial(1, 0.70, size=n)
    e_ctl = rng.binomial(1, 0.85, size=n)
    return pd.DataFrame({
        "分组": [G_EXP] * n + [G_CTL] * n,
        "生存时间": np.concatenate([t_exp, t_ctl]),
        "事件": np.concatenate([e_exp, e_ctl]),
    })


# ============================================================
# 数据夹具：计数终点
# ============================================================
@pytest.fixture()
def df_count():
    """
    计数终点：带暴露时间（人年），试验组事件率更低。

    方差与均值接近，不触发过散布校正。
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240505)
    n = 50
    ev_exp = rng.poisson(lam=1.2, size=n)
    ev_ctl = rng.poisson(lam=2.6, size=n)
    return pd.DataFrame({
        "分组": [G_EXP] * n + [G_CTL] * n,
        "急性加重次数": np.concatenate([ev_exp, ev_ctl]),
        "随访人年": np.concatenate([
            rng.uniform(0.8, 1.2, size=n), rng.uniform(0.8, 1.2, size=n)
        ]),
    })


@pytest.fixture()
def df_count_overdispersed():
    """过散布计数数据：方差 > 2×均值，期望走准泊松稳健方差"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240506)
    n = 50
    # 负二项：均值 2，形状参数小 → 方差远大于均值
    ev_exp = rng.negative_binomial(n=1, p=1 / 3, size=n)
    ev_ctl = rng.negative_binomial(n=1, p=1 / 5, size=n)
    return pd.DataFrame({
        "分组": [G_EXP] * n + [G_CTL] * n,
        "急性加重次数": np.concatenate([ev_exp, ev_ctl]),
        "随访人年": np.ones(2 * n),
    })


# ============================================================
# 数据夹具：相关性
# ============================================================
@pytest.fixture()
def df_correlation():
    """双变量正态，相关性中等偏强（r 约 0.7），期望走 Pearson"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240507)
    n = 80
    x = rng.normal(50, 10, size=n)
    y = 0.8 * x + rng.normal(0, 8, size=n)
    return pd.DataFrame({"基线评分": x, "终点评分": y})


@pytest.fixture()
def df_correlation_skewed():
    """强偏态双变量：Shapiro 拒绝正态，期望自动切换 Spearman"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240508)
    n = 80
    x = rng.lognormal(1.0, 1.5, size=n)
    y = x ** 1.5 + rng.lognormal(0.5, 1.2, size=n)
    return pd.DataFrame({"基线评分": x, "终点评分": y})


# ============================================================
# 数据夹具：多组（3 组及以上）
# ============================================================
@pytest.fixture()
def df_multi_group():
    """三组连续终点，同方差正态，均值递减，期望走单因素方差分析"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240509)
    n = 40
    a = rng.normal(72, 7, size=n)
    b = rng.normal(66, 7, size=n)
    c = rng.normal(60, 7, size=n)
    return pd.DataFrame({
        "分组": [G_EXP] * n + [G_CTL] * n + [G_THIRD] * n,
        "评分": np.concatenate([a, b, c]),
    })


@pytest.fixture()
def df_multi_group_skewed():
    """三组强偏态终点，期望自动切换 Kruskal-Wallis"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240510)
    n = 40
    a = rng.lognormal(1.4, 1.5, size=n)
    b = rng.lognormal(1.0, 1.5, size=n)
    c = rng.lognormal(0.6, 1.5, size=n)
    return pd.DataFrame({
        "分组": [G_EXP] * n + [G_CTL] * n + [G_THIRD] * n,
        "评分": np.concatenate([a, b, c]),
    })


# ============================================================
# 数据夹具：带协变量（回归族通用）
# ============================================================
@pytest.fixture()
def df_cov_binary():
    """
    二分类终点 + 连续协变量(年龄) + 分类协变量(性别)。

    供 logistic / psm / iptw(binary) 使用；协变量与分组存在关联，
    使倾向性评分有区分度、卡钳可确定。
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240511)
    n = 120
    age = rng.normal(58, 9, size=n)
    sex = rng.choice(["男", "女"], size=n)
    # 年龄越大越可能进入试验组 → 保证 PS 有变异
    lp = -0.06 * (age - 58) + np.where(sex == "男", 0.4, -0.4)
    p_treat = 1 / (1 + np.exp(-lp))
    treat = rng.binomial(1, p_treat)
    # 终点受分组与年龄共同影响
    lp_y = -0.4 + 0.9 * treat - 0.03 * (age - 58)
    y = rng.binomial(1, 1 / (1 + np.exp(-lp_y)))
    return pd.DataFrame({
        "分组": np.where(treat == 1, G_EXP, G_CTL),
        "疗效": y,
        "年龄": age,
        "性别": sex,
    })


@pytest.fixture()
def df_cov_continuous():
    """
    连续终点 + 基线协变量。

    供 linreg / ancova / psm(continuous) / iptw(continuous) 使用。
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240512)
    n = 120
    base = rng.normal(70, 10, size=n)
    age = rng.normal(60, 8, size=n)
    lp = 0.05 * (age - 60)
    treat = rng.binomial(1, 1 / (1 + np.exp(-lp)))
    y = 0.6 * base + 5.0 * treat - 0.2 * age + rng.normal(0, 5, size=n) + 20
    return pd.DataFrame({
        "分组": np.where(treat == 1, G_EXP, G_CTL),
        "终点评分": y,
        "基线评分": base,
        "年龄": age,
    })


# ============================================================
# 数据夹具：CMH 分层
# ============================================================
@pytest.fixture()
def df_cmh():
    """
    二分类终点 + 分层因子(中心)，3 个层，每层均有事件与非事件。

    各层 OR 方向一致，不触发效应修饰警示。
    """
    import pandas as pd

    rows = []
    # (层名, 试验组事件, 试验组非事件, 对照组事件, 对照组非事件)
    layers = [
        ("中心A", 18, 12, 10, 20),
        ("中心B", 15, 10, 8, 17),
        ("中心C", 20, 15, 12, 23),
    ]
    for name, a, b, c, d in layers:
        rows += [{"分组": G_EXP, "疗效": 1, "研究中心": name} for _ in range(a)]
        rows += [{"分组": G_EXP, "疗效": 0, "研究中心": name} for _ in range(b)]
        rows += [{"分组": G_CTL, "疗效": 1, "研究中心": name} for _ in range(c)]
        rows += [{"分组": G_CTL, "疗效": 0, "研究中心": name} for _ in range(d)]
    return pd.DataFrame(rows)


# ============================================================
# 数据夹具：MMRM 长表
# ============================================================
@pytest.fixture()
def df_mmrm():
    """
    重复测量长表：60 名受试者 × 4 个访视 = 240 行。

    含受试者随机截距、时间趋势与组别×时间交互，
    末次访视组间差异明显。
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240513)
    n_subj, visits = 60, ["第4周", "第8周", "第12周", "第24周"]
    rows = []
    for i in range(n_subj):
        grp = G_EXP if i % 2 == 0 else G_CTL
        b0 = rng.normal(0, 4.0)          # 受试者随机截距
        for k, v in enumerate(visits):
            trend = 1.5 * k
            inter = (2.0 * k) if grp == G_EXP else 0.0
            y = 60 + b0 + trend + inter + rng.normal(0, 3.0)
            rows.append({
                "受试者编号": f"S{i + 1:03d}",
                "分组": grp,
                "访视": v,
                "评分": y,
            })
    return pd.DataFrame(rows)


@pytest.fixture()
def df_mmrm_single_visit():
    """每名受试者仅 1 条记录：不构成重复测量，应被守卫拦截"""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(20240514)
    n = 40
    return pd.DataFrame({
        "受试者编号": [f"S{i:03d}" for i in range(n)],
        "分组": [G_EXP if i % 2 == 0 else G_CTL for i in range(n)],
        "访视": ["第4周"] * n,
        "评分": rng.normal(60, 5, size=n),
    })
