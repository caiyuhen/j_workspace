---
name: paper-writer-polish
description: ai 痕迹扫描与改写、参考文献整理、质量评审与对抗性评审、投稿前材料准备与选刊。触发短语：投稿准备、投稿流程、期刊选择、选刊、cover letter、投稿信、去ai味
generator: skill_dev/build-trae-shards.py
---

# 去 ai 痕迹与投稿准备

> 本技能由 skill_dev 从 `paper-writer` 分片派生生成，请勿手工编辑；要改内容请改 `skill_dev\medag\triggers.json` 的 shards 配置后重跑 `skill_dev\tools\build-trae-shards.py`。
> 本片覆盖：ai 痕迹扫描与改写、参考文献整理、质量评审与对抗性评审、投稿前材料准备与选刊。
> 完整原始技能包位于 `skill_dev\skills\paper-writer\`；其余阶段见同系列 `paper-writer-*` 技能。

### Phase 4: Humanize

Read `references/humanizer-academic.md` with the `Read` tool.

After drafting, run a humanization pass on every section to remove AI-generated writing patterns.

#### Step 4.1: Scan for AI Patterns

Read each section file and identify:

**English papers** — check for these 18 patterns:
1. Significance inflation ("pivotal", "evolving landscape", "underscores")
2. Notability claims ("landmark", "renowned", "groundbreaking")
3. Superficial -ing analyses ("highlighting", "underscoring", "showcasing")
4. Promotional language ("profound impact", "remarkable", "dramatic")
5. Vague attributions ("Studies have shown", "Experts argue")
6. Formulaic challenges ("Despite challenges... future outlook")
7. AI vocabulary ("Additionally", "crucial", "delve", "landscape", "pivotal")
8. Copula avoidance ("serves as" instead of "is")
9. Negative parallelisms ("Not only... but also")
10. Rule of three overuse (forcing ideas into groups of three)
11. Synonym cycling ("Patients... Participants... Subjects")
12. False ranges ("from X to Y" on unrelated scales)
13. Em dash overuse
14. Title Case in headings
15. Curly quotation marks
16. Filler phrases ("In order to", "It is important to note", "comprehensive investigation")
17. Excessive hedging ("may suggest... have the potential to")
18. Generic positive conclusions ("The future looks bright")

**Japanese papers (日本語)** — 13パターン（A〜C）+ AIボキャブラリー一覧（D）をチェック:

A. 記号と表記（3パターン）:
- emダッシュ、カギ括弧多用、丸括弧補足しすぎ

B. 文のリズム（3パターン）:
- 同じ語尾の連続（である。である。である。）
- 接続詞過多（さらに、また、加えて）
- 段落の終わりが毎回きれいに閉じる

C. 学術文特有の問題（7パターン）:
- C-1 保険が多い（逃げ道の常設）
- C-2 根拠なき評価語（非常に有効、大きなメリット）
- C-3 抽象語だけで押し切る
- C-4 AIボキャブラリー（包括的、革新的、シームレス、示唆に富む）
- C-5 同義語の言い換え連打
- C-6 受動態の過剰使用（検討が行われた → 検討した）
- C-7 非学術的な文体の混入（「参考になれば幸いである」「ポイントは以下の通り」→ 削除）

D. AIボキャブラリー一覧: `references/humanizer-academic.md` の日本語セクションDを参照。C-4のパターン判定に使う語彙リスト。

#### Step 4.2: Rewrite

Consult `references/humanizer-academic.md` for specific before/after examples. For each identified pattern:
1. Replace with precise, specific academic language
2. Preserve all data, statistics, and citations exactly
3. Use simple constructions ("is" over "serves as")
4. Remove filler and reduce hedging to match evidence strength
5. Ensure consistent terminology throughout
6. If 3+ AI patterns appear in one sentence, rewrite the entire sentence rather than fixing patterns individually

#### Step 4.3: Section-Specific Focus

**English:**

| Section | Priority Patterns |
|---------|------------------|
| Introduction | #1 Significance inflation, #5 Vague attributions, #7 AI vocabulary, #3 -ing analyses |
| Methods | #16 Filler phrases, #8 Copula avoidance |
| Results | #3 -ing analyses, #4 Promotional language |
| Discussion | #17 Excessive hedging, #6 Formulaic challenges |
| Conclusion | #18 Generic conclusions, #1 Significance inflation |
| Abstract | ALL patterns (most visible section) |

**日本語:**

| セクション | 重点パターン |
|-----------|-------------|
| 緒言 | C-2 根拠なき評価語, B-2 接続詞過多 |
| 方法 | C-6 受動態の過剰使用, C-3 抽象語 |
| 結果 | B-1 同じ語尾, A-3 丸括弧多用 |
| 考察 | C-1 保険が多い, C-4 AIボキャブラリー |
| 結論 | C-2 根拠なき評価語, C-7 非学術的文体 |
| 抄録 | 全パターン |

#### Step 4.4: Verify

After humanization:

**English:**
- [ ] Scientific content unchanged (no data or citations lost)
- [ ] No "Additionally" / "Furthermore" at sentence start (max 1 per section)
- [ ] No "pivotal" / "crucial" / "landscape" / "delve"
- [ ] No "-ing" phrases tacked on for fake depth
- [ ] No "serves as" / "stands as" (use "is")
- [ ] Em dashes used sparingly (< 2 per page)
- [ ] Consistent terminology (no synonym cycling)
- [ ] Sentence rhythm varies (short and long sentences mixed)
- [ ] No generic conclusions remaining
- [ ] Hedging proportionate to evidence strength

**日本語:**
- [ ] 「さらに」「また」「加えて」の連発がない（各セクション最大1回）
- [ ] 同じ語尾が3回以上続いていない
- [ ] 根拠なき「非常に」「大きな」がない
- [ ] 受動態の過剰使用がない（能動態に直す）
- [ ] 定型的な締めの句がない（「参考になれば幸いである」等）
- [ ] 抽象語だけで押し切っていない
- [ ] カギ括弧を多用していない

### Phase 5: References

Read `references/citation-guide.md` with the `Read` tool.

Build `references/09_references.md` (or `references/07_references.md` for Case Reports):

1. Collect all cited papers from all sections
2. Format according to target journal style captured in Phase 0 (Vancouver, APA, etc.)
3. Number sequentially as cited
4. Verify completeness: every reference is cited in text, every citation has a reference entry
5. **Verify authenticity**: For EVERY AI-suggested reference, confirm the paper exists against a structured record — `mcp__claude_ai_PubMed__lookup_article_by_citation` or `mcp__claude_ai_PubMed__get_article_metadata` (by PMID/DOI), falling back to CrossRef (`https://api.crossref.org/works/{DOI}`) and `WebSearch` on the exact title for non-PubMed sources. AI frequently fabricates plausible-sounding citations; a citation that does not resolve to a real PMID/DOI is removed or replaced. See `references/citation-verification.md`.

### Phase 6: Quality Review

Read `references/section-checklist.md` with the `Read` tool. For Case Reports, also check the CARE-specific items in `templates/case-report.md`.

Run the quality checklist against each section. Update `checklists/section-quality.md` with results.

**Verification checklist:**
- [ ] Methods ↔ Results correspondence (Original Article only)
- [ ] Introduction objective ↔ Conclusion answer
- [ ] All Tables/Figures mentioned in text
- [ ] No interpretation in Results (Original Article only)
- [ ] No new results in Discussion
- [ ] Abstract numbers match full text
- [ ] All references cited and formatted
- [ ] Word count within target journal limits (check Phase 0 requirements)
- [ ] Reporting guideline followed (check Phase 0 selected guideline)
- [ ] AI writing patterns removed (Phase 4 verification passed)
- [ ] Consistent terminology throughout all sections
- [ ] Ethics approval and informed consent documented

### Phase 6.5: Adversarial Review (red-team the claim)

**Before any journal's red team sees the paper, run your own.** Quality Review
(Phase 6) checks that the manuscript is internally consistent and well-formatted.
This phase checks something different and harder: **is the central claim actually
true and supported?** It is the corrective to the Sakana v2 failure mode (nothing in
that loop tried to make the paper fail, so hallucinations and novelty inflation
shipped).

Read `references/adversarial-review.md`. Run a hostile
internal panel that attacks the central claim from four angles, plus a
"steelman the null" pass:

1. **Statistical reviewer** — p-hacking, multiplicity, power, post-hoc subgroups; does every confirmatory claim trace to the pre-registered plan (`templates/preregistration.md`)?
2. **Methodological reviewer** — confounding, selection/information bias, the DAG; is each causal-sounding claim supported by the design?
3. **Novelty reviewer** — re-attack the novelty claim against `references/novelty-check.md`; has a larger/better study already shown this?
4. **Integrity / clinical reviewer** — every number traces to raw data (📊 gate), citations are real, no overclaiming, no clinical harm if a reader acts on the conclusion.
5. **Steelman the null** — argue as hard as possible that the finding is chance, confounding, or bias; does the paper already answer that argument?

**Verdict:** KILL (claim not supported → return to Phase −1 Discovery; this is the
system working, not a failure) / MAJOR / MINOR / PASS. **The human owns the final
KILL/PASS adjudication (💡 gate)** — the AI panel advises. Record the verdict in
`log/human-loop-ledger.md`. Only a PASS proceeds to Pre-Submission.

In team mode, run the four reviewers as four parallel `paper-red-team` agents (opus,
distinct lenses) and synthesize the verdict. A KILL or MAJOR loops back: fix the
affected sections, then re-run Phase 4 (Humanize) and Phase 6 (Quality) before
re-entering Phase 6.5.

### Phase 7: Pre-Submission

Read `templates/cover-letter.md` and `templates/submission-ready.md` with the `Read` tool.

Create:
1. **Title page** — read `templates/title-page.md` for the template (running head, all authors with ORCID, affiliations, word counts, corresponding author, clinical trial registration)
2. **Highlights / Key Points** — read `templates/highlights.md` and create the appropriate summary box for the target journal (JAMA Key Points, BMJ "What is known", Elsevier Highlights, Lay Summary, etc.)
3. **Acknowledgments** — read `templates/acknowledgments.md` and draft (non-author contributions, AI tool disclosure, patient acknowledgment)
4. **Declarations** — read `templates/declarations.md` and complete (Ethics, COI using `references/coi-detailed.md`, Funding, Data Availability, AI Disclosure, CRediT)
5. Cover letter using the template
6. `checklists/submission-ready.md` using the template — fill in journal-specific limits from Phase 0
7. Compile all sections into a single reading-order Markdown file → `submissions/v1_{journal}/compiled-manuscript.md`
8. Create `submissions/v1_{journal}/submission-log.md` with submission date, portal, manuscript ID
9. Log the submission in `log/timeline.md`

**Final compilation order (reading order):**

For Original Article:
```
Title → Abstract → Introduction → Methods → Results → Discussion → Conclusion → References
```

For Case Report:
```
Title → Abstract → Introduction → Case Presentation → Discussion → References
```

The compiled file should include all section content in sequence. Tables and Figures should be referenced but kept in their separate folders. All submission documents go into `submissions/v1_{journal}/`.
