# -*- coding: utf-8 -*-
"""h7 验证：DMP/DGP 降级渲染的结构完整性、内容密度、方案注入与逐章生成接线。"""
import io
import os
import re
import sys
import asyncio
import inspect

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")
ROOT = r"d:\d\solo\medAg"
sys.path.insert(0, ROOT)
os.chdir(ROOT)

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name} {extra}")
    else:
        FAIL += 1
        print(f"[FAIL] {name} {extra}")


from backend.modules.data_plan.service import (
    DataPlanService, DMP_SECTION_MIN_WORDS, DGP_SECTION_MIN_WORDS,
    is_rwe, is_interventional,
)
from backend.modules.data_plan.fallback_kb import DMP_KB, DGP_KB
from backend.modules.template_outlines import DMP_OUTLINE, DGP_OUTLINE
from backend.modules.fallback_render import match_kb

svc = DataPlanService()
svc.llm.is_available = lambda: False          # 隔离 LLM，只测降级链路

PH = re.compile(r"【[^】]*】")
CJK = re.compile(r"[\u4e00-\u9fff]")


def cjk_len(s):
    return len(CJK.findall(s or ""))


# ================================================== 1. 知识库覆盖
print("\n=== 1. 知识库覆盖大纲 ===")
check("DMP_KB 条目数 == 34", len(DMP_KB) == 34, f"got={len(DMP_KB)}")
check("DGP_KB 条目数 == 41", len(DGP_KB) == 41, f"got={len(DGP_KB)}")

miss_dmp = [t for lv, t in DMP_OUTLINE if not match_kb(t, DMP_KB)]
miss_dgp = [t for lv, t in DGP_OUTLINE if not match_kb(t, DGP_KB)]
check("DMP 大纲全部命中知识库", not miss_dmp, f"未命中={miss_dmp[:5]}")
check("DGP 大纲全部命中知识库", not miss_dgp, f"未命中={miss_dgp[:5]}")

for tag, outline, kb in (("DMP", DMP_OUTLINE, DMP_KB),
                         ("DGP", DGP_OUTLINE, DGP_KB)):
    seen = {}
    dup = []
    for lv, t in outline:
        body = match_kb(t, kb) or ""
        key = body[:60]
        if key and key in seen:
            dup.append((seen[key], t))
        seen[key] = t
    check(f"{tag} 无多标题共用同一条目", not dup, f"冲突={dup[:3]}")

check("「3 临床研究简介」与「3 研究简介」条目不同",
      (match_kb("3 临床研究简介", DMP_KB) or "")[:50]
      != (match_kb("3 研究简介", DGP_KB) or "")[:50])

# ================================================== 2. 阈值标定
print("\n=== 2. 最小字数阈值 ===")
dmp_titles = [t for lv, t in DMP_OUTLINE if lv == 1]
dgp_titles = [t for lv, t in DGP_OUTLINE if lv == 1]
check("DMP 阈值键 == 一级章标题集合",
      set(DMP_SECTION_MIN_WORDS) == set(dmp_titles),
      f"差集={set(dmp_titles) ^ set(DMP_SECTION_MIN_WORDS)}")
check("DGP 阈值键 == 一级章标题集合",
      set(DGP_SECTION_MIN_WORDS) == set(dgp_titles),
      f"差集={set(dgp_titles) ^ set(DGP_SECTION_MIN_WORDS)}")
check("DMP 阈值全部 >= 400",
      all(v >= 400 for v in DMP_SECTION_MIN_WORDS.values()),
      f"min={min(DMP_SECTION_MIN_WORDS.values())}")
check("DGP 阈值全部 >= 400",
      all(v >= 400 for v in DGP_SECTION_MIN_WORDS.values()),
      f"min={min(DGP_SECTION_MIN_WORDS.values())}")
check("DMP 主体章阈值 >= 3000",
      DMP_SECTION_MIN_WORDS["7 数据管理步骤和任务"] >= 3000)
check("DGP 主体章阈值 >= 3000",
      DGP_SECTION_MIN_WORDS["7 数据治理流程与任务"] >= 3000)

check("_chapter_min_words 精确命中",
      svc._chapter_min_words("8 质量控制", False)
      == DMP_SECTION_MIN_WORDS["8 质量控制"])
check("_chapter_min_words 编号前缀兜底",
      svc._chapter_min_words("7 数据管理步骤与任务（改名）", False) >= 3000)
check("_chapter_min_words 未知标题有默认值",
      svc._chapter_min_words("99 未知章", False) >= 600)

# ================================================== 3. DMP 降级输出
print("\n=== 3. DMP 降级输出 ===")
BASE = {
    "primary_endpoint": "12 周后 HbA1c 相对基线变化值",
    "population": "18~75 岁 2 型糖尿病患者",
    "groups": ["试验组：药物 A", "对照组：安慰剂"],
    "sample_size_adjusted_total": 240,
    "follow_up": "随机后第 4、8、12 周共 3 次访视",
}
PROTO = {"sections": [
    {"title": "6 研究人群",
     "content": "入选标准：确诊 2 型糖尿病且 HbA1c 7.0%~10.0%。"
                "排除标准：eGFR<45、妊娠期女性。"},
    {"title": "9 临床结局评价",
     "content": "主要终点为 12 周 HbA1c 变化，次要终点包括空腹血糖与体重。"},
    {"title": "10 数据管理",
     "content": "采用 EDC 系统采集，研究中心 48 小时内录入。"},
    {"title": "7 患者随访",
     "content": "第 4/8/12 周门诊访视，各访视窗 ±3 天。"},
]}


async def gen(study_type):
    return await svc.generate({
        "study_title": "药物 A 治疗 2 型糖尿病的随机双盲对照研究",
        "study_type": study_type,
        "specialty": "内分泌科",
        "baseline": BASE,
        "protocol": PROTO,
    })


def chapters(outline):
    """一级章标题序列"""
    return [t for lv, t in outline if lv <= 1]


def subs_of(outline, chap):
    """某一级章下的全部子节标题"""
    out, cur = [], None
    for lv, t in outline:
        if lv <= 1:
            cur = t
        elif cur == chap:
            out.append(t)
    return out


DMP_CH = chapters(DMP_OUTLINE)
DGP_CH = chapters(DGP_OUTLINE)

dmp = asyncio.run(gen("RCT"))
dmp_secs = dmp["sections"]
check("DMP plan_kind == DMP", dmp.get("plan_kind") == "DMP")
check("DMP is_rwe == False", dmp.get("is_rwe") is False)
# 交付结构：一节 = 一个一级章，子节以 Markdown 标题合并进章正文
# （与 protocol / SAP / CSR 各模块保持一致）
check(f"DMP 章节数 == 一级章数 {len(DMP_CH)}", len(dmp_secs) == len(DMP_CH),
      f"got={len(dmp_secs)}")
check("DMP 章标题序列与大纲完全一致",
      [s["title"] for s in dmp_secs] == DMP_CH)

# ================================================== 4. DGP 降级输出
print("\n=== 4. DGP 降级输出 ===")
dgp = asyncio.run(gen("回顾性真实世界研究"))
dgp_secs = dgp["sections"]
check("DGP plan_kind == DGP", dgp.get("plan_kind") == "DGP")
check("DGP is_rwe == True", dgp.get("is_rwe") is True)
check(f"DGP 章节数 == 一级章数 {len(DGP_CH)}", len(dgp_secs) == len(DGP_CH),
      f"got={len(dgp_secs)}")
check("DGP 章标题序列与大纲完全一致",
      [s["title"] for s in dgp_secs] == DGP_CH)

# 大纲被填满：每个子节都必须在所属章正文里出现为标题
for tag, secs, outline in (("DMP", dmp_secs, DMP_OUTLINE),
                           ("DGP", dgp_secs, DGP_OUTLINE)):
    cmap = {s["title"]: s["content"] for s in secs}
    missing = []
    for chap in chapters(outline):
        body = cmap.get(chap, "")
        for sub in subs_of(outline, chap):
            if f" {sub}\n" not in body and not body.rstrip().endswith(sub):
                missing.append(f"{chap} > {sub}")
    check(f"{tag} 全部子节标题均已落章", not missing,
          f"缺失={missing[:5]}")

# ================================================== 5. 空壳消除
print("\n=== 5. 空壳消除（核心）===")
for tag, secs in (("DMP", dmp_secs), ("DGP", dgp_secs)):
    empty = [s["title"] for s in secs if not (s.get("content") or "").strip()]
    check(f"{tag} 无空正文章节", not empty, f"空={empty[:5]}")

    only_ph = [s["title"] for s in secs
               if PH.sub("", s.get("content") or "").strip() == ""]
    check(f"{tag} 无「正文只有占位符」章节", not only_ph, f"={only_ph[:5]}")

    thin = [(s["title"], cjk_len(PH.sub("", s["content"])))
            for s in secs if cjk_len(PH.sub("", s["content"])) < 300]
    check(f"{tag} 每节去占位符后汉字数 >= 300", not thin, f"过薄={thin[:5]}")

    total = sum(cjk_len(s["content"]) for s in secs)
    ph_chars = sum(len(m) for s in secs for m in PH.findall(s["content"]))
    ratio = ph_chars / max(total, 1)
    check(f"{tag} 占位符字符占比 < 3%", ratio < 0.03, f"ratio={ratio:.4%}")
    print(f"       {tag} 全文汉字数={total}")

check("DMP 全文汉字数 >= 25000",
      sum(cjk_len(s["content"]) for s in dmp_secs) >= 25000)
check("DGP 全文汉字数 >= 30000",
      sum(cjk_len(s["content"]) for s in dgp_secs) >= 30000)

for tag, secs in (("DMP", dmp_secs), ("DGP", dgp_secs)):
    leak = [s["title"] for s in secs
            if re.search(r"\{(title|study_type|specialty)\}", s["content"])]
    check(f"{tag} 无未回填的模板变量", not leak, f"泄漏={leak[:5]}")

# ================================================== 6. 一级章达到阈值
print("\n=== 6. 一级章正文达到最小字数 ===")
for tag, secs, outline, mins in (
        ("DMP", dmp_secs, DMP_OUTLINE, DMP_SECTION_MIN_WORDS),
        ("DGP", dgp_secs, DGP_OUTLINE, DGP_SECTION_MIN_WORDS)):
    # 一节即一章，章正文已含全部子节
    body = {s["title"]: cjk_len(PH.sub("", s["content"])) for s in secs}
    bad = [(k, body.get(k, 0), v) for k, v in mins.items()
           if body.get(k, 0) < v]
    check(f"{tag} 全部一级章（含子节）达到阈值", not bad, f"未达={bad[:4]}")

# ================================================== 7. 基线注入
print("\n=== 7. 项目基线注入章级导语 ===")
dmp_txt = "\n".join(s["content"] for s in dmp_secs)
dgp_txt = "\n".join(s["content"] for s in dgp_secs)
for tag, txt in (("DMP", dmp_txt), ("DGP", dgp_txt)):
    check(f"{tag} 含研究名称", "药物 A 治疗 2 型糖尿病" in txt)
    check(f"{tag} 含主要终点", "HbA1c" in txt)
    check(f"{tag} 含研究人群", "2 型糖尿病患者" in txt)
    check(f"{tag} 含样本量 240", "240 例" in txt)
    check(f"{tag} 含随访安排", "第 4、8、12 周" in txt)
    check(f"{tag} 含 Markdown 表格", "| :--- |" in txt)

# ================================================== 8. 方案覆盖项注入
print("\n=== 8. 方案内容注入对应子节 ===")
dmp_map = {s["title"]: s["content"] for s in dmp_secs}
dgp_map = {s["title"]: s["content"] for s in dgp_secs}
# 覆盖项写在子节里，子节归属于「7 数据管理步骤和任务」/「7 数据治理流程与任务」
dmp_ch7 = dmp_map.get("7 数据管理步骤和任务", "")
dgp_ch7 = dgp_map.get("7 数据治理流程与任务", "")
check("DMP 7.1 病例报告表 注入方案数据管理表述",
      "EDC 系统采集" in dmp_ch7, f"章长度={len(dmp_ch7)}")
check("DMP 7.2 数据库设计 注入方案随访表述",
      "访视窗 ±3 天" in dmp_ch7)
check("DGP 7.3.2 入排标准的数据化实现 注入方案入排表述",
      "eGFR<45" in dgp_ch7, f"章长度={len(dgp_ch7)}")
check("DGP 7.3.3 暴露与结局变量派生 注入方案终点表述",
      "空腹血糖" in dgp_ch7)

no_proto = asyncio.run(svc.generate({
    "study_title": "某观察性研究", "study_type": "真实世界研究",
    "baseline": {}, "protocol": {},
}))
check(f"无方案无基线时仍输出 {len(DGP_CH)} 章",
      len(no_proto["sections"]) == len(DGP_CH),
      f"got={len(no_proto['sections'])}")
check("无方案时无空正文",
      all((s.get("content") or "").strip() for s in no_proto["sections"]))

# ================================================== 9. 语域隔离
print("\n=== 9. DMP/DGP 语域隔离 ===")
# 注：「而非研究者按 eCRF 前瞻录入」是 DGP 导语里刻意的对比句，
# 因此这里只断言 DGP 不把 eCRF 录入写成自己的数据来源正向表述。
check("DGP 不把 eCRF 前瞻录入写成主要数据来源",
      "研究中心人员录入 eCRF" not in dgp_txt
      and "数据来源为研究者录入的 eCRF" not in dgp_txt)
for kw in ("HIS", "EMR", "OMOP", "去标识化", "个人信息保护法"):
    check(f"DGP 含 RWE 治理要点 {kw}", kw in dgp_txt)
for kw in ("eCRF", "EDC", "CDASH", "SDTM", "MedDRA", "ICH E6"):
    check(f"DMP 含干预性数据管理要点 {kw}", kw in dmp_txt)

# ================================================== 10. 逐章生成接线
print("\n=== 10. 逐章生成接线 ===")
src = inspect.getsource(DataPlanService._llm_sections)
check("_llm_sections 使用 generate_by_chapter", "generate_by_chapter" in src)
check("_llm_sections 不再使用 _parse_sections", "_parse_sections" not in src)
check("_llm_sections 传入 min_words 回调", "min_words=" in src)
check("_llm_sections 传入单章 fallback", "fallback=" in src)

pr = inspect.getsource(DataPlanService._build_chapter_prompt)
check("章提示词禁止用占位符代替方法学论述", "不得用【需提供】" in pr)
check("章提示词要求输出 Markdown 而非 JSON", "不要输出 JSON" in pr)
check("章提示词带最小字数约束", "min_words" in pr)
check("章提示词区分 RWE 与干预性合规要求",
      "真实世界" in pr and "ICH E6" in pr)

ts = inspect.getsource(DataPlanService._template_sections)
check("_template_sections 由大纲+知识库驱动",
      "render_sections" in ts and "DGP_KB" in ts)
check("_template_sections 回填模板变量", "fill_context" in ts)
check("_template_sections 接受 sec_map", "sec_map" in ts)

gsrc = inspect.getsource(DataPlanService.generate)
check("generate 兜底路径传入 sec_map", "baseline, rwe, sec_map" in gsrc)

# ================================================== 11. 类型判定
print("\n=== 11. 研究类型判定 ===")
check("RCT -> 干预性", is_interventional("RCT") and not is_rwe("RCT"))
check("回顾性真实世界研究 -> RWE", is_rwe("回顾性真实世界研究"))
check("pRCT -> 干预性优先",
      is_interventional("真实世界实用性随机对照试验 pRCT"))

print(f"\n===== 结果：PASS={PASS} FAIL={FAIL} =====")
sys.exit(0 if FAIL == 0 else 1)
