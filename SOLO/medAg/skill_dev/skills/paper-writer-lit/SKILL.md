---
name: paper-writer-lit
description: 检索策略制定、文献矩阵搭建、系统评价筛选执行、写作大纲与表图清单规划。触发短语：文献检索矩阵、文献筛选、图表清单
generator: skill_dev/build-trae-shards.py
---

# 文献检索与大纲图表规划

> 本技能由 skill_dev 从 `paper-writer` 分片派生生成，请勿手工编辑；要改内容请改 `skill_dev\medag\triggers.json` 的 shards 配置后重跑 `skill_dev\tools\build-trae-shards.py`。
> 本片覆盖：检索策略制定、文献矩阵搭建、系统评价筛选执行、写作大纲与表图清单规划。
> 完整原始技能包位于 `skill_dev\skills\paper-writer\`；其余阶段见同系列 `paper-writer-*` 技能。

### Phase 1: Literature Search & Organization

#### Step 1.1: Define Search Strategy

Create `00_literature/search-strategy.md` with:

- **Databases**: PubMed, Google Scholar (always available); Scopus, CiNii (if user has institutional access)
- **Search terms**: MeSH terms + free-text keywords
- **Inclusion/exclusion criteria** for papers
- **Date range**

**How to search — use REAL literature tools, not plain web search.**

This skill runs in an environment with a real PubMed MCP and research APIs. These
return structured, verifiable records (PMID, DOI, authors, abstract) — use them as
the primary path. Plain `WebSearch` is a fallback, not the default.

**Primary: PubMed MCP** (biomedical, authoritative). Build the query with
`references/pubmed-query-builder.md`, then:
- `mcp__claude_ai_PubMed__search_articles` — run the MeSH + free-text query
- `mcp__claude_ai_PubMed__get_article_metadata` — pull structured metadata per PMID
- `mcp__claude_ai_PubMed__find_related_articles` — snowball from a key seed paper
- `mcp__claude_ai_PubMed__lookup_article_by_citation` — resolve a citation to a PMID/DOI
- `mcp__claude_ai_PubMed__get_full_text_article` — fetch full text where available

**Supplementary APIs** (broader coverage; fetch via `WebFetch` / `firecrawl_scrape` / `tavily_search`):
- **OpenAlex** — `https://api.openalex.org/works?search=...` (filter by year, cited_by_count)
- **Europe PMC** — `https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=...&format=json` (full text, preprints)
- **Semantic Scholar** — `https://api.semanticscholar.org/graph/v1/paper/search?query=...` (citation graph, influential-citation counts)
- **Cochrane / PROSPERO / Epistemonikos** — check for existing or in-progress systematic reviews

**Why this matters**: structured-record retrieval means every paper carries a real
PMID/DOI, so the "is this citation fabricated?" risk drops sharply versus
free-text web search. Still verify per `references/citation-verification.md`.

**Workflow:**
1. Ask the user for their 3–5 key papers (they usually know them) — use these as snowball seeds for `find_related_articles`
2. Run the PubMed MCP query; supplement with OpenAlex / Europe PMC / Semantic Scholar for non-PubMed and preprint coverage
3. De-duplicate by DOI; have the user validate the final list for completeness
4. Verify every citation resolves to a real record (`references/citation-verification.md`)

#### Step 1.2: Build Literature Matrix

Read `templates/literature-matrix.md` with the `Read` tool.

For each relevant paper found, extract and organize:

| Author (Year) | Design | N | Population | Key Finding | Limitation | Relevance |
|----------------|--------|---|------------|-------------|------------|-----------|

Aim for **15-30 papers** for an original article, **8-15** for a case report, **30-50** for a systematic review.

#### Step 1.3: Identify Key Papers

For the 3-5 most important papers, create individual notes in `00_literature/key-papers/` with:

- Full citation
- Study design and quality assessment
- Key results with exact numbers
- How it relates to the current paper
- What gap it leaves (that our paper addresses)

### Phase 1.5: Screening Execution (Systematic Review only)

**Applies only to Systematic Reviews.** Skip for all other paper types.

Phase 1 builds a search; Phase 3-D writes the PRISMA Methods/Results. Between
them sits the actual study selection — dedup, dual screening, and the record
counts that fill the PRISMA flow diagram. This phase runs that pipeline.

Read `templates/sr-screening-pipeline.md` with the
`Read` tool for the full procedure. In brief:

1. **Prerequisite — registered protocol.** Eligibility criteria must exist in
   `00_literature/protocol.md` (from `templates/sr-prospero.md`) and the
   protocol must be registered (PROSPERO) BEFORE screening. Do not start
   otherwise.

2. **Stage 1 — De-duplicate (deterministic).** Place raw DB exports in
   `00_literature/screening/00_imported/` (one file per database), then run:
   ```bash
   python scripts/sr-dedup.py \
     --input 00_literature/screening/00_imported \
     --output 00_literature/screening/01_deduplicated.csv \
     --counts 00_literature/screening/counts/identification.json
   ```

3. **Stage 2 — Title/Abstract screening (DUAL).** Spawn **two independent
   screener passes** (Agent tool, or team mode) that cannot see each other's
   decisions; each judges include/exclude/unclear against `protocol.md` only.
   Reconcile into `02_title_abstract_screen.csv`; surface every conflict to the
   user. **An LLM is one arm of a dual review, never the sole arbiter.**

4. **Stage 3 — Full-text screening (DUAL).** Link PDFs to records, then run two
   independent full-text passes:
   ```bash
   python scripts/sr-pdf-link.py \
     --pdfs 00_literature/screening/full-texts \
     --records 00_literature/screening/02_title_abstract_screen.csv \
     --include-only --rename
   ```
   Every full-text exclude carries a PRISMA reason category. Write
   `03_fulltext_screen.csv`; the human resolves all conflicts.

5. **Stage 4 — Extraction hand-off.** For each included study, create one
   `extraction/{record_id}.md` from `templates/sr-data-extraction.md` (dual,
   no guessing — `NR`/`N/A` only).

6. **Produce PRISMA numbers (deterministic).**
   ```bash
   python scripts/sr-prisma-count.py \
     --identification 00_literature/screening/counts/identification.json \
     --ta 00_literature/screening/02_title_abstract_screen.csv \
     --ft 00_literature/screening/03_fulltext_screen.csv \
     --output 00_literature/screening/counts/prisma-summary.md
   ```
   Copy the counts into `templates/sr-prisma-flow.md` and the Cohen's κ values
   into the Methods selection-process paragraph (Phase 3-D, item 5).

**Team mode:** the two screening passes per stage are naturally parallel — run
them as two concurrent agents, each given only `protocol.md` + the records, then
reconcile. κ < 0.6 means the criteria are ambiguous: revise `protocol.md` and
re-screen rather than proceeding.

### Phase 2: Outline

Create `01_outline.md` with the paper skeleton.

Read `references/imrad-guide.md` with the `Read` tool for the detailed IMRAD structure. For Case Reports, this guide does not apply directly — use the CARE structure instead.

The outline should specify:

- Each section's key points (bullet list)
- Which papers support which points
- Which Tables/Figures go where
- The **story arc**: Background Problem → Gap → Our Approach → Findings → Implications
- For Case Reports: Background → Why Reportable → Case Details → Clinical Lesson

**Get user approval on outline before proceeding to drafting.**

### Phase 2.5: Tables & Figures

Read `references/tables-figures-guide.md` with the `Read` tool.

Tables and figures are the backbone of a paper — many reviewers look at the abstract, then the tables/figures, before reading the text. **Design them before writing prose** so the text can reference them naturally.

#### Step 2.5.1: Plan Tables & Figures

Based on the outline, determine:
- Which data belongs in a table vs. a figure vs. the text
- Table 1 is almost always "Baseline Characteristics" (use the template in `references/tables-figures-guide.md`)
- How many tables/figures are allowed by the journal (check Phase 0 requirements)

#### Step 2.5.2: Create Tables

Create table files in `tables/` directory:
- `table1_baseline.md` — Baseline characteristics (standard format)
- `table2_*.md` — Additional tables as needed (regression results, outcomes, etc.)

**Rules:**
- Title above the table
- No vertical lines (horizontal lines only)
- Consistent decimal places within each column
- Footnotes for abbreviations and statistical tests
- Total sample size in the header row

#### Step 2.5.3: Plan Figures

Create caption files in `figures/` directory:
- `fig1_caption.md` — Often a flow diagram (CONSORT/PRISMA) or study design
- `fig2_caption.md` — Key result visualization

**Rules:**
- Captions must be self-explanatory without reading the main text
- Include key statistics in captions
- Specify resolution requirements (300+ DPI for print, 600+ for line art)
- Use colorblind-friendly palettes

#### Step 2.5.4: Graphical Abstract (if required)

If the journal requires or encourages a graphical abstract, read `templates/graphical-abstract.md` and plan the visual summary.

**Get user review on table/figure plan before proceeding to drafting.**
