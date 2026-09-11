"""h8 验收：data/skills 技能加载、触发词命中、内容质量。"""
import io
import sys
import re
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(r"d:\d\solo\medAg")
sys.path.insert(0, str(ROOT))

from backend.core.skill_manager import get_skill_manager  # noqa: E402

PASS = 0
FAIL = 0


def ck(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {msg}")


print("=" * 60)
print("段 1：技能加载与 frontmatter 解析")
print("=" * 60)

sm = get_skill_manager()
sm.reload()
skills = {s.name: s for s in sm.list_skills()}
print(f"  已加载 {len(skills)} 个技能: {sorted(skills)}")

EXPECTED = [
    "literature-analysis",
    "protocol-writing",
    "sap-writing",
    "csr-writing",
    "rwe-study",
    "sample-size",
    "medical-writing-quality",
    "data-management-plan",
]
for name in EXPECTED:
    ck(name in skills, f"技能缺失: {name}")

for name, sk in skills.items():
    ck(bool(sk.title) and sk.title != name, f"{name}: title 未解析")
    ck(len(sk.description) >= 20, f"{name}: description 过短 ({len(sk.description)})")
    ck(len(sk.trigger_keywords) >= 5, f"{name}: 触发词不足 ({len(sk.trigger_keywords)})")
    ck("---" not in sk.content.splitlines()[0:1], f"{name}: 正文残留 frontmatter 分隔符")

print("=" * 60)
print("段 2：触发词命中（真实中文提问）")
print("=" * 60)

CASES = [
    ("帮我写一份 III 期临床研究方案的入排标准", "protocol-writing"),
    ("请起草统计分析计划，说明估计目标和缺失数据处理", "sap-writing"),
    ("生成临床研究报告的受试者处置章节", "csr-writing"),
    ("这个真实世界研究要用倾向性评分匹配吗", "rwe-study"),
    ("非劣效设计的样本量怎么估算，界值取多少", "sample-size"),
    ("这份文档有很多占位符和空壳章节，帮我补实", "medical-writing-quality"),
    ("写数据管理计划的逻辑核查规则和质疑流程", "data-management-plan"),
    ("帮我做一篇 meta 分析的文献质量评价", "literature-analysis"),
]

for msg, expect in CASES:
    matched = [s.name for s in sm.find_matching_skills(msg)]
    ck(expect in matched, f"「{msg[:20]}…」未命中 {expect}，实际={matched}")
    print(f"  {expect:26s} <- {msg[:26]}… 命中={matched}")

# 负控：无关提问不应命中任何技能
neutral = "今天天气怎么样"
ck(sm.find_matching_skills(neutral) == [], f"负控命中了技能: {[s.name for s in sm.find_matching_skills(neutral)]}")

print("=" * 60)
print("段 3：内容密度与结构")
print("=" * 60)

CJK = re.compile(r"[\u4e00-\u9fff]")
NEW = [
    "protocol-writing",
    "sap-writing",
    "csr-writing",
    "rwe-study",
    "sample-size",
    "medical-writing-quality",
    "data-management-plan",
]
for name in NEW:
    sk = skills.get(name)
    if not sk:
        continue
    cjk = len(CJK.findall(sk.content))
    heads = len([ln for ln in sk.content.splitlines() if ln.startswith("## ")])
    ck(cjk >= 1200, f"{name}: 正文汉字过少 {cjk}")
    ck(heads >= 5, f"{name}: 一级小节过少 {heads}")
    ck("|" in sk.content or "1." in sk.content, f"{name}: 无表格或编号清单")
    print(f"  {name:26s} 汉字={cjk:5d} 小节={heads:2d}")

print("=" * 60)
print("段 4：反空洞自检（技能文件自身不得含空洞句）")
print("=" * 60)

# 这些句式若出现在非「反面示例」上下文中即为缺陷；此处只检查是否成段出现
BAD = ["本章将介绍", "本节将介绍", "详见相关章节"]
for name in NEW:
    sk = skills.get(name)
    if not sk:
        continue
    for bad in BAD:
        # 允许出现在黑名单表格/反面写法中：
        # 1) markdown 表格行（以 | 开头）在这些技能里一律是反面示例对照表；
        # 2) 同行含「反面」「禁止」「空洞」「应改为」等显式标记。
        hits = [
            ln
            for ln in sk.content.splitlines()
            if bad in ln
            and not ln.lstrip().startswith("|")
            and not any(k in ln for k in ("反面", "禁止", "空洞", "应改为", "不写", "黑名单"))
        ]
        ck(not hits, f"{name}: 出现空洞句「{bad}」: {hits[:1]}")

# 每个技能都必须含「禁止」或「反面」类硬约束
for name in NEW:
    sk = skills.get(name)
    if not sk:
        continue
    ck(
        any(k in sk.content for k in ("禁止的写法", "反面写法", "禁止使用", "黑名单")),
        f"{name}: 缺少禁止/反面约束段",
    )

print("=" * 60)
print("段 5：提示词注入路径")
print("=" * 60)

summary = sm.get_capabilities_summary()
for name in EXPECTED:
    ck(name in summary, f"能力摘要缺少 {name}")
prompts = sm.get_all_prompts()
ck(len(prompts) > 20000, f"全量提示词过短 {len(prompts)}")
print(f"  能力摘要 {len(summary)} 字符 / 全量提示词 {len(prompts)} 字符")

# 经 agent 层构造技能上下文
from backend.core.agents import research_agent as RA  # noqa: E402

src = None
try:
    import inspect

    src = inspect.getsource(RA.ResearchAgent._build_skill_context)
except Exception as exc:  # pragma: no cover
    print(f"  WARN: 无法读取 _build_skill_context: {exc}")
if src:
    ck("find_matching_skills" in src, "_build_skill_context 未调用 find_matching_skills")
    ck("get_capabilities_summary" in src, "_build_skill_context 未回退能力摘要")

print("=" * 60)
print(f"===== h8 skills: PASS={PASS} FAIL={FAIL} =====")
print("=" * 60)
sys.exit(1 if FAIL else 0)
