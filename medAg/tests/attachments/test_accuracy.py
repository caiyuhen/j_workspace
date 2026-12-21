"""
设计规格 §9.1 / §9.2 的验收用例：

  - §9.1 样本 ≥40 份，覆盖「格式 × 规模 × 语言 × 状态」四个维度；
  - §9.2 准确率 = 正确数 / 总数，要求 ≥ 95%，其中「正确」定义为
    「解析结果包含该样本的全部关键字段」（判定口径见 ``_fixtures.check_case``）。
"""
from __future__ import annotations

MIN_CASES = 40
MIN_ACCURACY = 95.0


def test_fixture_coverage(corpus):
    """样本数量与维度覆盖（§9.1）。"""
    assert len(corpus) >= MIN_CASES, f"样本数 {len(corpus)} < {MIN_CASES}"

    families = {c.family for c in corpus}
    assert {"text", "csv", "docx", "xlsx", "pptx", "pdf", "rtf", "legacy", "zip", "image"} <= families, (
        f"格式覆盖不足，缺少：{sorted({'text','csv','docx','xlsx','pptx','pdf','rtf','legacy','zip','image'} - families)}"
    )

    states = {c.state for c in corpus}
    assert {"normal", "encrypted", "corrupted", "empty", "oversize"} <= states, (
        f"状态覆盖不足，缺少：{sorted({'normal','encrypted','corrupted','empty','oversize'} - states)}"
    )

    langs = {c.lang for c in corpus}
    assert {"zh", "en", "mixed"} <= langs, f"多语言覆盖不足，缺少：{sorted({'zh','en','mixed'} - langs)}"

    sizes = {c.size for c in corpus}
    assert {"small", "medium", "large"} <= sizes, f"规模覆盖不足，缺少：{sorted({'small','medium','large'} - sizes)}"


def test_corpus_accuracy(attachments):
    """全量语料准确率 ≥95%（§9.2）；失败用例逐条打印，便于定位回归。"""
    cases = list(attachments.cases.values())
    ok = 0
    fails = []
    per_family = {}
    for case in cases:
        reasons = attachments.check(case.key)
        fam = per_family.setdefault(case.family, [0, 0])
        fam[1] += 1
        if reasons:
            fails.append((case.key, case.group, reasons))
        else:
            ok += 1
            fam[0] += 1

    total = len(cases)
    accuracy = 100.0 * ok / max(1, total)
    print(f"\n[attachments] 准确率 {accuracy:.1f}% ({ok}/{total})，失败 {len(fails)} 例")
    for name, (o, t) in sorted(per_family.items()):
        print(f"  - {name:8s} {o}/{t}")
    for key, group, reasons in fails:
        print(f"  FAIL {key} [{group}] -> {reasons}")

    assert accuracy >= MIN_ACCURACY, f"准确率 {accuracy:.1f}% < {MIN_ACCURACY}%（失败：{fails}）"


def test_no_hard_failures(attachments):
    """加权口径之外的单例硬失败清单（便于 CI 直接读出坏样本）。"""
    bad = [c.key for c in attachments.cases.values() if attachments.check(c.key)]
    assert not bad, f"以下样本未满足关键字段期望：{bad}"
