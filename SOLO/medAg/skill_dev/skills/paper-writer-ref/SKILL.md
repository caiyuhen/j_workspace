---
name: paper-writer-ref
description: 技能包内参考文件与模板资产的分层清单、各自用途与取用位置说明。触发短语：论文模板清单
generator: skill_dev/build-trae-shards.py
---

# 论文参考资产清单

> 本技能由 skill_dev 从 `paper-writer` 分片派生生成，请勿手工编辑；要改内容请改 `skill_dev\medag\triggers.json` 的 shards 配置后重跑 `skill_dev\tools\build-trae-shards.py`。
> 本片覆盖：技能包内参考文件与模板资产的分层清单、各自用途与取用位置说明。
> 完整原始技能包位于 `skill_dev\skills\paper-writer\`；其余阶段见同系列 `paper-writer-*` 技能。

## Reference Files

### AI-for-Science layer (Phase −1 Discovery + Phase 6.5 Adversarial Review)

- `references/ai-for-science-model.md` - **Read first.** Operating model: the two human-sovereign inputs (💡 IDEA, 📊 DATA), the discovery loop, the three integrity guardrails, the autonomy dial
- `templates/research-question.md` - Phase −1 hypothesis forge (clinical observation → FINER-scored candidates → human selects)
- `references/novelty-check.md` - Live-literature novelty sweep via real APIs (PubMed MCP, OpenAlex, Europe PMC, Semantic Scholar); four-verdict gap classification
- `templates/study-design.md` - Design selection, PICO→variables, DAG/confounding, sample-size/power, pre-specified analysis plan
- `templates/preregistration.md` - Pre-registration lock (anti-HARKing): registry selection, fillable record, confirmatory/exploratory firewall, deviations log
- `references/adversarial-review.md` - Phase 6.5 red-team: four hostile reviewers + steelman-the-null; KILL/MAJOR/MINOR/PASS verdict
- `templates/human-loop-ledger.md` - Accountability ledger (💡/📊/🤖 decision tagging) → rolls up into AI-disclosure + CRediT
- agent `paper-red-team` (`~/.claude/agents/paper-red-team.md`, opus) - Adversarial reviewer for team mode

### Core writing layer

- `references/imrad-guide.md` - IMRAD structure and writing principles
- `references/section-checklist.md` - per-section quality checklist (Original Article + Case Report)
- `references/citation-guide.md` - citation formatting and management
- `references/reporting-guidelines.md` - CONSORT, STROBE, PRISMA, CARE summaries
- `references/humanizer-academic.md` - AI writing pattern detection (EN 18 + JP 13 patterns)
- `templates/project-init.md` - project README template (Original Article)
- `templates/project-init-case.md` - project README template (Case Report)
- `templates/literature-matrix.md` - literature comparison matrix
- `templates/methods.md` - Methods section writing guide (Original Article)
- `templates/results.md` - Results section writing guide (Original Article)
- `templates/case-report.md` - Case presentation writing guide (Case Report, CARE-compliant)
- `templates/case-introduction.md` - Case Report introduction guide
- `templates/case-abstract.md` - Case Report abstract guide (CARE format)
- `templates/introduction.md` - Introduction section writing guide (Original Article)
- `templates/discussion.md` - Discussion section writing guide
- `templates/conclusion.md` - Conclusion writing guide
- `templates/abstract.md` - Abstract writing guide (Original Article)
- `templates/cover-letter.md` - Cover letter template
- `templates/submission-ready.md` - Pre-submission checklist template
- `templates/sr-outline.md` - Systematic review outline (PRISMA 2020)
- `templates/sr-screening-pipeline.md` - SR screening execution (dedup → dual TA → dual FT → extraction → PRISMA counts); Phase 1.5
- `scripts/sr-dedup.py` - Deterministic de-duplication of RIS/NBIB/BibTeX/CSV exports + identification counts
- `scripts/sr-pdf-link.py` - Link full-text PDFs to records by DOI, rename to canonical names (originals untouched)
- `scripts/sr-prisma-count.py` - Compute PRISMA flow numbers + Cohen's κ + internal-consistency checks from stage CSVs
- `templates/declarations.md` - Declarations templates (Ethics, COI, Funding, AI, CRediT)
- `templates/graphical-abstract.md` - Graphical abstract design guide
- `references/ai-disclosure.md` - AI tool disclosure guide (ICMJE 2023)
- `references/tables-figures-guide.md` - Tables and figures creation guide
- `references/keywords-guide.md` - Keywords and MeSH term selection guide
- `references/supplementary-materials.md` - Supplementary materials strategy guide
- `references/citation-verification.md` - Citation authenticity verification guide
- `references/pubmed-query-builder.md` - PubMed search query construction guide
- `templates/title-page.md` - Title page template (running head, ORCID, affiliations)
- `templates/highlights.md` - Key Points / Highlights / Summary boxes (JAMA, BMJ, Elsevier, etc.)
- `templates/limitations-guide.md` - Limitations section writing guide with templates
- `templates/acknowledgments.md` - Acknowledgments template (AI tools, medical writing)
- `templates/proof-correction.md` - Post-acceptance proof correction guide
- `references/submission-portals.md` - Submission portal guide (ScholarOne, Editorial Manager, etc.)
- `references/open-access-guide.md` - Open Access models, APCs, preprints, funder mandates
- `references/clinical-trial-registration.md` - Clinical trial registration guide (ClinicalTrials.gov, UMIN-CTR, jRCT)
- `references/abstract-formats.md` - Journal-specific abstract formats (JAMA, NEJM, Lancet, BMJ, etc.)
- `references/word-count-limits.md` - Word count limits by journal and paper type
- `references/coi-detailed.md` - Detailed COI categories, CRediT taxonomy, ORCID guide
- `references/desk-rejection-prevention.md` - Desk rejection prevention and journal selection
- `references/journal-reformatting.md` - Quick reformatting guide after rejection
- `references/statistical-reporting-full.md` - Extended SAMPL statistical reporting guide
- `references/reporting-guidelines-full.md` - Comprehensive reporting guidelines (20+ guidelines with checklists)
- `references/master-reference-list.md` - Master reference list with URLs (all resources)
- `templates/data-management.md` - Data management template (raw/processed/analysis, data dictionary, de-identification)
- `templates/analysis-workflow.md` - Data analysis workflow guide (Table 1, regression, survival, figures)
- `scripts/table1.py` - Table 1 generator (auto-detect variable types, normality test, group comparison)
- `scripts/analysis-template.py` - Statistical analysis template (descriptive, t-test, logistic, survival)
