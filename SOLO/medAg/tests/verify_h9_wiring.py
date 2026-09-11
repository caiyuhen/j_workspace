# -*- coding: utf-8 -*-
"""
h9 端到端接线验证。

单测只覆盖 service 层时，会漏掉「上游根本没把数据传下来」这类缺陷。
本脚本专门验证跨层接线：

1. research_agent._handle_data_plan_action 能否从 project_context 里
   抽出方案分章（两种上下文形态：◆ 列表式 / 【小节】式），
   并让 data_plan 的方案覆盖项真正生效；
2. docx_writer 的模板查找能否兼容「模板 / 模版」文件名变体
   与多个候选目录，尤其是 data_plan_rwe（数据治理计划）分支；
3. 四类交付物（protocol / SAP / CSR / DMP+DGP）的降级正文
   在同一次运行里都不出现整章空壳。
"""

import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name +
          (("  " + str(extra)) if (extra and not cond) else ""))


PH = re.compile(r"【[^】]*】")


def cjk_len(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


# ---------------------------------------------------------------- 1
print("\n=== 1. agent 层方案分章抽取（◆ 列表式上下文） ===")

# 复刻 auto_complete._format_prior_results 的输出形态
CTX_BULLET = """=== 项目上下文 ===
【项目信息】
名称：药物 A 治疗 2 型糖尿病的随机双盲对照研究
类型：RCT

【研究方案要点】
◆ 研究人群：纳入 18~75 岁 2 型糖尿病患者，排除 eGFR<45 mL/min/1.73m2 者。
◆ 临床结局：主要终点为 HbA1c 相对基线变化，次要终点包含空腹血糖、体重。
◆ 数据管理：全部数据经 EDC 系统采集，源数据核查比例不低于 20%。
◆ 患者随访：随机后第 4、8、12 周随访，访视窗 ±3 天。

【统计分析计划要点】
采用 mixed model repeated measures 分析主要终点。
"""

CTX_BRACKET = """=== 项目上下文 ===
【研究人群】纳入 18~75 岁 2 型糖尿病患者，排除 eGFR<45 mL/min/1.73m2 者。
【临床结局】主要终点为 HbA1c 相对基线变化，次要终点包含空腹血糖、体重。
【数据管理】全部数据经 EDC 系统采集，源数据核查比例不低于 20%。
【患者随访】随机后第 4、8、12 周随访，访视窗 ±3 天。
"""


def extract_via_agent(ctx: str):
    """
    调用 agent 实际使用的公共抽取函数。

    该函数由 study_baseline 提供，research_agent 与 auto_complete 两条
    链路共用，因此这里的断言等价于对两条真实链路的断言。
    """
    from backend.modules.study_baseline import (
        parse_protocol_sections_from_context,
    )
    return parse_protocol_sections_from_context(ctx), ""


# 确认 agent 与 auto_complete 确实调用了这个公共函数，
# 防止将来有人把逻辑复制回内联实现而使本脚本失去意义
import inspect  # noqa: E402
from backend.core.agents import research_agent as RA  # noqa: E402
from backend.modules.project_management import auto_complete as AC  # noqa: E402

_ra_src = inspect.getsource(RA.ResearchAgent._handle_data_plan_action)
check("research_agent 使用公共抽取函数",
      "parse_protocol_sections_from_context" in _ra_src)
check("research_agent 不再传空 sections",
      '"sections": []' not in _ra_src)
_ac_src = inspect.getsource(AC)
check("auto_complete 降级路径也透传方案分章",
      "parse_protocol_sections_from_context" in _ac_src)


for tag, ctx in (("◆列表式", CTX_BULLET), ("【小节】式", CTX_BRACKET)):
    secs, err = extract_via_agent(ctx)
    check(f"{tag} 抽取代码块可定位并执行", secs is not None, err)
    if secs is None:
        continue
    titles = [s["title"] for s in secs]
    check(f"{tag} 抽到 4 个方案小节", len(secs) == 4, f"got={titles}")
    for want in ("研究人群", "临床结局", "数据管理", "患者随访"):
        check(f"{tag} 含「{want}」", want in titles)
    joined = "\n".join(s["content"] for s in secs)
    check(f"{tag} 保留 eGFR<45 原文", "eGFR<45" in joined)
    check(f"{tag} 保留 EDC 系统采集 原文", "EDC 系统采集" in joined)
    check(f"{tag} 保留 访视窗 ±3 天 原文", "访视窗 ±3 天" in joined)
    check(f"{tag} 无重复小节", len(titles) == len(set(titles)), titles)
    check(f"{tag} 未把统计要点混入方案分章",
          "mixed model" not in joined)

# ---------------------------------------------------------------- 2
print("\n=== 2. 抽取结果驱动 data_plan 方案覆盖项 ===")

import asyncio  # noqa: E402
from backend.modules.data_plan.service import DataPlanService  # noqa: E402

secs_bullet, _ = extract_via_agent(CTX_BULLET)
TITLE = "药物 A 治疗 2 型糖尿病的随机双盲对照研究"
BASELINE = {
    "primary_endpoint": "HbA1c 相对基线变化",
    "sample_size": "240 例",
    "followup": "第 4、8、12 周",
}


def gen(study_type: str, sections):
    svc = DataPlanService()
    svc.llm.is_available = lambda: False
    return asyncio.run(svc.generate({
        "study_title": TITLE,
        "study_type": study_type,
        "specialty": "内分泌科",
        "baseline": BASELINE,
        "protocol_essentials": "见方案要点",
        "protocol": {"title": TITLE, "study_type": study_type,
                     "sections": sections},
    }))


dmp = gen("RCT", secs_bullet)
dgp = gen("RWE-回顾性队列", secs_bullet)
dmp_map = {s["title"]: s["content"] for s in dmp["sections"]}
dgp_map = {s["title"]: s["content"] for s in dgp["sections"]}
dmp_ch7 = dmp_map.get("7 数据管理步骤和任务", "")
dgp_ch7 = dgp_map.get("7 数据治理流程与任务", "")

check("DMP 第 7 章存在", bool(dmp_ch7), f"keys={list(dmp_map)[:3]}")
check("DGP 第 7 章存在", bool(dgp_ch7), f"keys={list(dgp_map)[:3]}")
check("DMP 注入方案数据管理表述（EDC 系统采集）",
      "EDC 系统采集" in dmp_ch7)
check("DMP 注入方案随访表述（访视窗 ±3 天）",
      "访视窗 ±3 天" in dmp_ch7)
check("DGP 注入方案入排表述（eGFR<45）", "eGFR<45" in dgp_ch7)
check("DGP 注入方案终点表述（空腹血糖）", "空腹血糖" in dgp_ch7)

# 与「上游不传 sections」对照，确认差异确实来自这条链路
dmp_bare = gen("RCT", [])
bare_ch7 = {s["title"]: s["content"]
            for s in dmp_bare["sections"]}.get("7 数据管理步骤和任务", "")
check("空 sections 时确实取不到方案原文（说明链路有效）",
      "EDC 系统采集" not in bare_ch7)
check("空 sections 时第 7 章仍有实质内容（不退化成空壳）",
      cjk_len(PH.sub("", bare_ch7)) > 1500,
      f"汉字={cjk_len(PH.sub('', bare_ch7))}")

# ---------------------------------------------------------------- 3
print("\n=== 3. docx_writer 模板查找兼容性 ===")

from backend.core import docx_writer as DW  # noqa: E402

check("docx_writer 暴露模板查找函数", hasattr(DW, "get_template_path"),
      f"dir={[d for d in dir(DW) if 'templ' in d.lower()]}")

if hasattr(DW, "get_template_path"):
    dmp_tpl = DW.get_template_path("data_plan", "数据管理计划", "")
    dgp_tpl = DW.get_template_path(
        "data_plan", "数据治理计划", "本计划描述真实世界数据治理流程",
    )
    print(f"    DMP 模板 -> {dmp_tpl}")
    print(f"    DGP 模板 -> {dgp_tpl}")
    check("DMP 能解析到模板", bool(dmp_tpl))
    check("DGP 能解析到模板（模板/模版 变体兼容）", bool(dgp_tpl))
    if dgp_tpl:
        check("DGP 命中数据治理计划模板本体，而非退回 DMP 模板",
              "数据治理计划" in os.path.basename(dgp_tpl),
              os.path.basename(dgp_tpl))
        check("DGP 模板文件真实存在", os.path.exists(dgp_tpl))
    if dmp_tpl:
        check("DMP 模板文件真实存在", os.path.exists(dmp_tpl))
        check("DMP 命中数据管理计划模板",
              "数据管理计划" in os.path.basename(dmp_tpl),
              os.path.basename(dmp_tpl))
    # 仅凭正文也应能判定为治理计划（阶段名缺失的兜底路径）
    only_body = DW.get_template_path("data_plan", "", "本数据治理计划适用于……")
    check("阶段名缺失时可凭正文判定为治理计划",
          bool(only_body) and "数据治理计划" in os.path.basename(only_body),
          str(only_body))
    check("未知模块返回 None", DW.get_template_path("no_such_module") is None)

# data_plan 自己那份查找也一并确认
from backend.modules.data_plan.service import DataPlanService as _DPS  # noqa: E402

p_dmp = _DPS.get_template_path(False)
p_dgp = _DPS.get_template_path(True)
check("data_plan.get_template_path(RCT) 命中", bool(p_dmp), str(p_dmp))
check("data_plan.get_template_path(RWE) 命中", bool(p_dgp), str(p_dgp))
if p_dgp:
    check("data_plan RWE 命中数据治理计划模板",
          "数据治理计划" in os.path.basename(p_dgp),
          os.path.basename(p_dgp))

# ---------------------------------------------------------------- 4
print("\n=== 4. 四类交付物降级正文无整章空壳 ===")


def audit(tag, sections, min_chapter_cjk=400, max_ph_ratio=0.06):
    hollow, thin = [], []
    total_cjk = total_ph = 0
    for s in sections:
        body = s.get("content", "") or ""
        clean = PH.sub("", body)
        n, nph = cjk_len(clean), sum(cjk_len(x) for x in PH.findall(body))
        total_cjk += n
        total_ph += nph
        if not clean.strip() or clean.strip() in ("【需提供】", ""):
            hollow.append(s.get("title"))
        elif n < min_chapter_cjk:
            thin.append((s.get("title"), n))
    ratio = total_ph / max(total_cjk + total_ph, 1)
    print(f"    {tag}: {len(sections)} 章 / 正文 {total_cjk} 汉字 / "
          f"占位符占比 {ratio*100:.2f}%")
    check(f"{tag} 无整章空壳", not hollow, f"空壳={hollow[:5]}")
    check(f"{tag} 无过薄章节(<{min_chapter_cjk} 汉字)", not thin,
          f"过薄={thin[:5]}")
    check(f"{tag} 占位符占比 < {max_ph_ratio*100:.0f}%",
          ratio < max_ph_ratio, f"实际={ratio*100:.2f}%")
    return total_cjk


audit("DMP", dmp["sections"])
audit("DGP", dgp["sections"])

from backend.modules.protocol_generation.service import (  # noqa: E402
    ProtocolGenerationService,
)

psvc = ProtocolGenerationService()
psvc.llm.is_available = lambda: False
proto = asyncio.run(psvc.generate({
    "research_idea": "评价药物 A 对 2 型糖尿病患者 HbA1c 的降低作用",
    "specialty": "内分泌科", "study_type": "RCT",
}))
audit("Protocol", proto["sections"])

from backend.modules.sap_generation.service import (  # noqa: E402
    SAPGenerationService,
)

ssvc = SAPGenerationService()
ssvc.llm.is_available = lambda: False
sap = asyncio.run(ssvc.generate({
    "protocol": {"title": TITLE, "study_type": "RCT",
                 "sections": secs_bullet},
}))
audit("SAP", sap["sections"])

from backend.modules.csr_generation.service import (  # noqa: E402
    CSRGenerationService,
)

csvc = CSRGenerationService()
csvc.llm.is_available = lambda: False
csr = asyncio.run(csvc.generate({
    "sap": {"title": TITLE, "study_type": "RCT",
            "sections": [{"title": "统计方法", "content": "MMRM 分析主要终点"}]},
    "study_data": {"sample_size": 240, "completed": 228},
}))
audit("CSR", csr["sections"])

print(f"\n通过 {len(PASS)} / 失败 {len(FAIL)}")
if FAIL:
    print("失败项：")
    for f in FAIL:
        print("  - " + f)
sys.exit(1 if FAIL else 0)
