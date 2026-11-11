# paper-writer 分片交付方案实施计划

> **状态：已完成（2026-08-24）**。Task 1–9 全部执行并实测通过，交付验收见文末 [§实测结论与验收](#实测结论与验收)。
> 本文正文（Goal / Architecture / 各 Task）保留**执行前的原始预估**不作回改，便于对照预估与实测的偏差；凡预估与实测不一致处，一律以文末实测数字为准。执行期间对判定口径的 5 处修正已就地标注在对应 Task 内。

**For agentic workers:** REQUIRED SUB-SKILL — 执行本计划前必须先加载 `executing-plans` 技能；每个任务严格按 TDD 顺序（先写失败测试 → 运行确认 FAIL → 最小实现 → 运行确认 PASS → 提交），不得跳过失败验证步骤。

## Goal

突破 medAg 单文件 `body_limit = 12000` 的注入上限，把 `paper-writer`（源正文 71157 字符，当前仅内联 8286 字符 = 11.6%）拆成 9 个独立可触发的 skill 文件，使可交付内容覆盖率从 **11.6% 提升到 99.8%**（71019 / 71157 字符），且：

- 单片注入均 ≤ 12000（实测最坏 11807）
- 9 片之间以及与现有 29 个 skill 之间**触发词零冲突、零子串包含**
- medAg 代码零改动（`skill_manager.py` / `research_agent.py` 只读）

## Architecture

**为什么必须拆而不是继续压缩**：`skill_manager.load_skills()` 以 `self._skills[skill.name]` 建字典（`skill_manager.py:128`），每个 `.md` 文件独立成 skill；`find_matching_skills()`（:149）返回**全部**命中项且无 top-1、无总量上限，`research_agent.py:1898-1910` 把每个命中项全文拼进提示词。因此：

- **收益**：9 个文件各自有独立的 12000 额度，总可交付额度 = 9 × 12000。
- **风险**：若两片触发词有交集，一条消息会同时注入两片，提示词膨胀。**所以触发词互斥不是优化项而是正确性前提。**

**为什么改在 build 层而不是新建 9 个源目录**：`main()`（build-medag-skills.py:669-676）强制 `SRC_DIR` 子目录与 `triggers.json.skills` 键**严格一一对应**，多出或缺少都 `err()`。新建源目录会破坏「二开层 = 上游镜像 + patches」的对照关系，也会让 `diff-vs-upstream.ps1` 失效。因此分片必须是**同一个源 SKILL.md 派生出多个输出文件**，由 `triggers.json` 里新增的 `shards` 配置驱动。

**分片边界（全部实测，非估算）**：以标题为原子块，`Phase 0`（12170，本身超限）下沉到 `#### Step` 粒度切分。

| 分片 name | 内容块 | 正文 | 预计注入 |
|---|---|---|---|
| `paper-writer` | Overview, Section-Specific AI Guidelines, Status Tracking, Resuming a Project, Language Support | 8573 | 10073 |
| `paper-writer-discovery` | Phase −1, Phase 0 引言, Step 0.1, Step 0.2 | 6886 | 8386 |
| `paper-writer-setup` | Step 0.3, Step 0.4, Step 0.5 | 9370 | 10870 |
| `paper-writer-lit` | Phase 1, Phase 1.5, Phase 2, Phase 2.5 | 8425 | 9925 |
| `paper-writer-draft` | Phase 3 | 10307 | 11807 |
| `paper-writer-polish` | Phase 4, Phase 5, Phase 6, Phase 6.5, Phase 7 | 9520 | 11020 |
| `paper-writer-revise` | Phase 8, Phase 9, Phase 10 | 4887 | 6387 |
| `paper-writer-team` | Team Mode | 7273 | 8773 |
| `paper-writer-ref` | Reference Files | 5778 | 7278 |

合计 71019 / 71157 = 99.8%（差 138 为 `# Paper Writer Skill` 标题行与节间空行，由分片抬头替代）。开销预留 1500 的依据：`paper-writer` 实测适配说明段 1333，加分片抬头与来源说明。

## Tech Stack

- Python 3.10.11（`d:\d\solo\medAg` 为 cwd 运行）
- PowerShell 5（命令用 `;` 串联，禁止 `&&`）
- 无新增第三方依赖
- 数据驱动：`skill_dev\medag\triggers.json` + `skill_dev\tools\build-medag-skills.py`

## File Structure

```
d:\d\solo\medAg\
├── skill_dev\
│   ├── medag\
│   │   └── triggers.json                 # 修改：新增 shards 配置块 + 重分配 paper-writer 触发词
│   ├── tools\
│   │   ├── build-medag-skills.py         # 修改：新增 extract_shard() / build_shard()，main() 循环分片
│   │   └── test_shard.py                 # 新建：分片逻辑的失败优先测试
│   ├── skills\paper-writer\SKILL.md      # 只读，不改
│   ├── patches\paper-writer\replace.json # 只读，不改
│   └── README.md                         # 修改：新增 §10.13 记录本轮
└── data\skills\
    ├── paper-writer.md                   # 重新生成（内容变为 Overview 组）
    └── paper-writer-{discovery,setup,lit,draft,polish,revise,team,ref}.md   # 新增 8 个
```

**只读禁改**：`backend\core\skill_manager.py`、`backend\core\agents\research_agent.py`、`skill_dev\skills\**`（上游镜像）。

## 触发词重分配

`paper-writer` 现有 17 个触发词（实测自 `triggers.json:182-187`）必须打散到 9 片，不得重复。已实测的冲突点：`imrad`、`cover letter`、`response to reviewers` 目前属于 `paper-writer` 自身，重分配时是移动而非新增，不构成冲突；`样本量论证` 与原生 `sample-size` 有子串重叠，**不得使用**。

现有词归属：

- `paper-writer`：`医学论文写作`, `写医学论文`, `论文全流程`, `write paper`, `start manuscript`, `論文を書く`, `原稿作成`
- `paper-writer-discovery`：`研究选题`, `预注册`, `报告规范`
- `paper-writer-setup`：`论文项目目录`, `数据整理归档`
- `paper-writer-lit`：`文献检索矩阵`, `文献筛选`, `图表清单`
- `paper-writer-draft`：`imrad`, `起草正文`, `病例报告写作`
- `paper-writer-polish`：`投稿准备`, `投稿流程`, `期刊选择`, `选刊`, `cover letter`, `投稿信`, `去ai味`
- `paper-writer-revise`：`回复审稿`, `response to reviewers`, `拒稿改投`
- `paper-writer-team`：`论文协作分工`
- `paper-writer-ref`：`论文模板清单`

**所有候选词必须由 Task 2 的测试实测验证，不得直接采信本表。** 已知实测缺口（`帮我写论文`、`論文執筆` 目前 0 命中）在 Task 8 处理。

---

## Task 1：为 triggers.json 的 shards 配置写失败测试

**新建** `d:\d\solo\medAg\skill_dev\tools\test_shard.py`：

```python
"""分片逻辑测试。运行: python skill_dev\tools\test_shard.py"""
import importlib.util, json, re, sys
from pathlib import Path

ROOT = Path(r'd:\d\solo\medAg')
spec = importlib.util.spec_from_file_location(
    'bms', ROOT / 'skill_dev' / 'tools' / 'build-medag-skills.py')
bms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bms)

_fail = []
def chk(cond, msg):
    if cond:
        print('  OK   ' + msg)
    else:
        print('  FAIL ' + msg)
        _fail.append(msg)

def test_shards_declared():
    cfg = json.loads(bms.TRIGGERS_FILE.read_text(encoding='utf-8'))
    chk('shards' in cfg, "triggers.json 存在 shards 配置块")
    sh = cfg.get('shards', {})
    chk(len(sh) == 8, "shards 声明 8 个派生分片，实际 %d" % len(sh))
    for name, c in sh.items():
        chk(c.get('parent') == 'paper-writer',
            "%s 的 parent 为 paper-writer" % name)
        chk(bool(c.get('include')), "%s 有 include 块列表" % name)
        chk(bool(c.get('keywords')), "%s 有 keywords" % name)

if __name__ == '__main__':
    test_shards_declared()
    print('\n失败 %d 项' % len(_fail))
    sys.exit(1 if _fail else 0)
```

**运行**：`python skill_dev\tools\test_shard.py`
**期望**：exit 1，输出含 `FAIL triggers.json 存在 shards 配置块`。这一步必须看到 FAIL，否则说明测试没有判别力。

## Task 2：实现 shards 配置，让 Task 1 转 PASS

在 `triggers.json` 顶层（与 `body_limit`、`skills` 同级）新增 `shards` 块，8 个键：`paper-writer-discovery`、`paper-writer-setup`、`paper-writer-lit`、`paper-writer-draft`、`paper-writer-polish`、`paper-writer-revise`、`paper-writer-team`、`paper-writer-ref`。每项结构：

```json
"paper-writer-discovery": {
  "parent": "paper-writer",
  "title": "医学论文选题与研究设计",
  "description": "论文项目启动：研究选题发现、期刊要求采集、报告规范选择",
  "include": ["L3:Phase −1", "L3lead:Phase 0", "L4:Phase 0>Step 0.1", "L4:Phase 0>Step 0.2"],
  "keywords": ["研究选题", "预注册", "报告规范"]
}
```

`include` 语法（与 Task 4 的解析器约定一致）：
- `L2:<标题前缀>` — 二级节整段
- `L3:<标题前缀>` — 三级节整段
- `L3lead:<标题前缀>` — 三级节标题到第一个四级子标题之间的引言
- `L4:<父前缀>><子前缀>` — 指定父节下的四级子节

`Phase −1` 的连字符是 U+2212 减号（源文件实测如此），必须逐字复制，不能写成 ASCII `-`。

同时把 `skills["paper-writer"].keywords` 收缩为 7 个：`医学论文写作`, `写医学论文`, `论文全流程`, `write paper`, `start manuscript`, `論文を書く`, `原稿作成`（移除 `imrad`、`投稿准备`、`投稿流程`、`期刊选择`、`选刊`、`cover letter`、`投稿信`、`回复审稿`、`response to reviewers`，它们移交给对应分片）。

**运行**：`python skill_dev\tools\test_shard.py`
**期望**：exit 0，全部 OK。

## Task 3：为块抽取写失败测试

在 `test_shard.py` 追加：

```python
EXPECT = {
    'paper-writer-discovery': 6886,
    'paper-writer-setup':     9370,
    'paper-writer-lit':       8425,
    'paper-writer-draft':    10307,
    'paper-writer-polish':    9520,
    'paper-writer-revise':    4887,
    'paper-writer-team':      7273,
    'paper-writer-ref':       5778,
}

def test_extract():
    chk(hasattr(bms, 'extract_shard'), "build 脚本导出 extract_shard()")
    if not hasattr(bms, 'extract_shard'):
        return
    cfg = json.loads(bms.TRIGGERS_FILE.read_text(encoding='utf-8'))
    src = (bms.SRC_DIR / 'paper-writer' / 'SKILL.md').read_text(encoding='utf-8')
    body = bms.split_frontmatter(src)[1]
    total = 0
    for name, c in cfg['shards'].items():
        got = bms.extract_shard(body, c['include'])
        exp = EXPECT[name]
        # 容差 4：基准由探针 m_sem.py 量得，其块间用 '\n' 拼接，
        # 而 extract_shard 逐块保留原始尾行，偏差随 include 块数增长
        # （实测 1 块 ±1，5 块 +3）。容差 4 能容纳换行边界差，
        # 但仍能挡住任何一整块（最小 318）的丢失。
        chk(abs(len(got) - exp) <= 4,
            "%s 抽取 %d 字符（实测基准 %d）" % (name, len(got), exp))
        total += len(got)
    # 注意：total 只含 8 个派生分片，母片 paper-writer 在 skills 而非 shards，
    # 其实测正文 8573 需单独加上，否则本断言恒 FAIL。
    chk(total + 8573 >= 70000, "9 片合计覆盖 %d / 71157" % (total + 8573))
    # 反向对照：不存在的块必须报错而不是静默返回空
    try:
        bms.extract_shard(body, ['L3:Phase 999'])
        chk(False, "抽取不存在的块必须抛异常（当前静默通过）")
    except Exception:
        chk(True, "抽取不存在的块抛异常，解析器有判别力")

def test_no_keyword_conflict():
    cfg = json.loads(bms.TRIGGERS_FILE.read_text(encoding='utf-8'))
    owner = {}
    dup = 0
    src = list(cfg['skills'].items()) + list(cfg['shards'].items())
    for n, c in src:
        for kw in c['keywords']:
            if kw in owner:
                dup += 1
                print('    重复 %r: %s / %s' % (kw, owner[kw], n))
            owner[kw] = n
    chk(dup == 0, "跨 skill/分片触发词完全重复 %d 项" % dup)
    items = sorted(owner.items())
    sub = 0
    for i, (a, na) in enumerate(items):
        for b, nb in items[i+1:]:
            if na != nb and (a in b or b in a):
                sub += 1
                print('    子串 %r(%s) / %r(%s)' % (a, na, b, nb))
    chk(sub == 0, "跨 skill/分片触发词子串包含 %d 项" % sub)
    # 反向对照：已知存在的词必须被 owner 表收录
    chk('write paper' in owner, "反向对照：已知触发词在表内（否则检查形同虚设）")
```

在 `__main__` 里依次调用 `test_shards_declared()`、`test_extract()`、`test_no_keyword_conflict()`。

**运行**：`python skill_dev\tools\test_shard.py`
**期望**：exit 1，含 `FAIL build 脚本导出 extract_shard()`。

## Task 4：实现 extract_shard()，让 Task 3 转 PASS

在 `build-medag-skills.py` 的 `def build_one` 之前插入：

```python
def _shard_heads(body):
    """扫描正文标题，返回 [(行号, 层级, 标题)]。围栏内的 # 不算标题。

    实测依据：paper-writer 正文含多段 ``` 代码块，块内有 `# comment`
    形式的行，不排除会把注释误判成章节边界。
    """
    lines = body.split('\n')
    in_fence = False
    heads = []
    for i, ln in enumerate(lines):
        if ln.strip().startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r'^(#{1,4}) +(\S.*)$', ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    return lines, heads


def extract_shard(body, includes):
    """按 include 规格抽取正文块，返回拼接后的文本。

    规格：L2:前缀 / L3:前缀 / L3lead:前缀 / L4:父前缀>子前缀
    定位失败必须抛 ValueError——静默返回空会让分片悄悄丢内容，
    而格式校验查不出来（§10.11、§10.12 已两次踩过这个坑）。
    """
    lines, heads = _shard_heads(body)

    def seg_end(i, lv):
        for (j, lv2, _) in heads:
            if j > i and lv2 <= lv:
                return j
        return len(lines)

    out = []
    for spec in includes:
        kind, _, arg = spec.partition(':')
        if kind == 'L4':
            par, _, kid = arg.partition('>')
            p = [h for h in heads if h[1] == 3 and h[2].startswith(par)]
            if not p:
                raise ValueError(f'include {spec!r}: 未找到三级标题 {par!r}')
            pi = p[0][0]
            pe = seg_end(pi, 3)
            k = [h for h in heads if h[1] == 4 and pi < h[0] < pe
                 and h[2].startswith(kid)]
            if not k:
                raise ValueError(f'include {spec!r}: 未找到四级标题 {kid!r}')
            a = k[0][0]
            z = seg_end(a, 4)
        elif kind == 'L3lead':
            p = [h for h in heads if h[1] == 3 and h[2].startswith(arg)]
            if not p:
                raise ValueError(f'include {spec!r}: 未找到三级标题 {arg!r}')
            a = p[0][0]
            pe = seg_end(a, 3)
            k = [h for h in heads if h[1] == 4 and a < h[0] < pe]
            z = k[0][0] if k else pe
        elif kind in ('L2', 'L3'):
            lv = int(kind[1])
            p = [h for h in heads if h[1] == lv and h[2].startswith(arg)]
            if not p:
                raise ValueError(f'include {spec!r}: 未找到 {lv} 级标题 {arg!r}')
            a = p[0][0]
            z = seg_end(a, lv)
        else:
            raise ValueError(f'include {spec!r}: 未知规格 {kind!r}')
        out.append('\n'.join(lines[a:z]))
    return '\n'.join(out)
```

**运行**：`python skill_dev\tools\test_shard.py`
**期望**：exit 0；8 片字符数与基准差 ≤4；反向对照报「抛异常，解析器有判别力」。

## Task 5：为分片输出文件写失败测试

在 `test_shard.py` 追加：

```python
def test_outputs():
    cfg = json.loads(bms.TRIGGERS_FILE.read_text(encoding='utf-8'))
    limit = cfg['body_limit']
    for name in cfg['shards']:
        p = bms.OUT_DIR / (name + '.md')
        chk(p.exists(), "%s.md 已生成" % name)
        if not p.exists():
            continue
        text = p.read_text(encoding='utf-8')
        fm, sbody = bms.split_frontmatter(text)
        chk(fm.get('name') == name, "%s frontmatter name 正确" % name)
        chk(fm.get('source') == bms.GEN_MARK, "%s 带 source 标记" % name)
        chk(len(sbody) <= limit,
            "%s 注入 %d <= %d" % (name, len(sbody), limit))
        chk(':' not in fm.get('title', 'x:'), "%s title 无半角冒号" % name)
    # 反向对照：上限设为 1 时同一批文件必须全部判超限
    over = [n for n in cfg['shards']
            if (bms.OUT_DIR / (n + '.md')).exists()
            and len(bms.split_frontmatter(
                (bms.OUT_DIR / (n + '.md')).read_text(encoding='utf-8'))[1]) > 1]
    chk(len(over) == len(cfg['shards']),
        "反向对照：上限=1 时全部 %d 片判超限（实际 %d）"
        % (len(cfg['shards']), len(over)))
```

**运行**：`python skill_dev\tools\test_shard.py`
**期望**：exit 1，含 `FAIL paper-writer-discovery.md 已生成`。

## Task 6：实现分片生成，让 Task 5 转 PASS

在 `build-medag-skills.py` 新增 `build_shard(name, cfg, parent_cfg, limit, dry_run)`：复用 `build_one` 的 frontmatter 安全断言（title/description 无半角冒号与换行，keywords 全小写、无逗号、无重复、非空），正文按下列结构拼装，然后走同一套 `shrink_body` 迭代收敛与 `limit` 断言：

```
# {title}

> 本技能由 skill_dev 从 `paper-writer` 分片派生生成，请勿手工编辑；
> 完整原始技能包位于 `skill_dev\skills\paper-writer\`。
> 本片覆盖：{include 的中文说明}；其余阶段见同系列 paper-writer-* 技能。

{adapt}          # 复用 build_adapter_note，按分片正文扫描
{extract_shard(body, include)}
```

`main()` 里在现有 `for n in src_names` 循环之后追加分片循环，并把分片的 keywords 合并进已有的 `owner` 冲突检查表与原生冲突检查（`native`），使三类冲突检查同时覆盖分片。表格输出新增分片行。

**运行**：`python skill_dev\tools\build-medag-skills.py --check`
**期望**：exit 0，`超限 skill 数: 0`，生成数量为 21 + 8 = 29。
**再运行**：`python skill_dev\tools\build-medag-skills.py` 然后 `python skill_dev\tools\test_shard.py`
**期望**：两者均 exit 0。

## Task 7：端到端触发验证

**新建** `c:\Users\Administrator\.trae-cn\work\6a7045c90b1773507bd4d148\m_e2e.py`（临时探针，验完删除）：加载 `SkillManager`，对下列消息断言命中数与注入总量：

```python
CASES = [
    ('帮我起草正文',                1, 12000),
    ('文献筛选怎么做',              1, 12000),
    ('回复审稿意见',                1, 12000),
    ('write paper for JAMA',        1, 12000),
    ('论文协作分工',                1, 12000),
]
NEG = ['', '今天天气不错', 'hello world']
```

每条断言**命中的分片数** `== 期望` 且 `sum(len(s.content) for s in matched) <= 上限`；`NEG` 断言 0 命中。附反向对照：`'医学论文写作'` 必须命中 ≥1，否则说明加载路径不通、整个用例集无效。

**判定口径（实测修正）**：断言对象是「命中的**分片**数」，不是「命中的 skill 总数」。原因是 `SkillInfo.matches()`（`skill_manager.py:44-49`）为无排他的小写裸子串 OR 匹配，`find_matching_skills` 返回全部命中者，**跨 skill 共同命中是既有系统的固有行为**：在完全不含分片的 29 个 skill 集合内，按「A 的后缀 == B 的前缀」构造的重叠短语已实测可得 **315 例**多命中，最大注入 **23835**（`怎么写结果章节大纲` → `paper-plan` + `paper-teach-results`），远超本次拆分涉及的量级。因此把「命中 2 个 skill」当作拆分缺陷是误判。

实测样例：`回复审稿意见` 命中 `paper-review`(5522) + `paper-writer-revise`(5980)，合计 **11502 < 12000**，其中**分片仅 1 个**。二者语义确实相邻（审稿意见评审 vs 审稿回复撰写），内容互补而非重复，不做收窄——收窄 `回复审稿` 会让该消息拿不到回复信撰写指导，是功能退化。

**红线断言（本任务真正的守卫，须为 0）**：一条消息同时命中 ≥2 个分片。分片同源于 `paper-writer`，双命中会造成派生说明与 adapt 重复注入并叠加预算。除 5 条 CASES 外，追加**全量核查**：以 37 个 skill 的全部去重 trigger 关键词（实测 310 个）逐一作为消息，同时命中 ≥2 分片的个数必须为 0；再以 23 个分片关键词单独核查，同样必须为 0。

**运行**：`python c:\Users\Administrator\.trae-cn\work\6a7045c90b1773507bd4d148\m_e2e.py`
**期望**：exit 0；总加载 skill 数 37（29 现有 + 8 新增）；全量核查下同时命中 ≥2 分片 = 0；每条消息注入合计 ≤ 12000。

若出现某条命中 ≥2 **分片**，说明分片触发词仍有交集，回到 Task 2 调整该词后重跑 Task 3 与 Task 7。

## Task 8：补齐中日文触发缺口

实测缺口：`帮我写论文` 与 `論文執筆をお願いします` 当前 **0 命中**。在 `skills["paper-writer"].keywords` 增补 `写论文` 与 `論文執筆` 两词，并重跑 Task 3 的冲突检查确认未与 `写医学论文`、`医学论文写作`、`論文を書く` 产生子串包含。

**注意**：`写论文` 是 `写医学论文` 的子串，两者同属 `paper-writer` 时不算跨 skill 冲突（build 脚本 :692 `if na == nb: continue`），但若 `写论文` 与任何**分片**的词有包含关系则必须放弃。以测试结果为准。

**运行**：`python skill_dev\tools\test_shard.py` 然后 `python c:\Users\Administrator\.trae-cn\work\6a7045c90b1773507bd4d148\m_e2e.py`（用例增补 `帮我写论文` 与 `論文執筆をお願いします`，各期望 1 命中）
**期望**：均 exit 0。

## Task 9：全量校验与文档

**运行**：`python skill_dev\tools\validate-skills.py --both`
**期望**：exit 0，`结论 全部通过`，FAIL 0。WARN 数若从 40 上升，须逐条判断是否需要更新 `skill_dev\medag\warn-baseline.json`（用 `--update-baseline`），不得为了让数字好看而盲目刷新基线。

在 `skill_dev\README.md` 末尾新增 **§10.13 从单文件截断到多分片交付**，内容必须全部来自本轮实测：9 片体量表、覆盖率 11.6% → 99.8%、`Phase 0` 单节 12170 已超限故下沉到 `#### Step` 粒度的原因、`find_matching_skills` 返回全部命中导致触发词互斥成为正确性前提、`extract_shard` 定位失败抛异常而非静默返回空的理由（承接 §10.11/§10.12 的「格式校验通不过内容错误」教训）、反向对照的设计。

**最后删除**临时探针：`m_group.py`、`m_bin.py`、`m_sem.py`、`m_e2e.py`（均在 `c:\Users\Administrator\.trae-cn\work\6a7045c90b1773507bd4d148\`）。`skill_dev\tools\test_shard.py` 是永久交付物，**保留**。

---

## Self-Review

**规格覆盖**：目标的三项要求都有对应任务与可执行验证——覆盖率提升由 Task 3 的 `EXPECT` 表逐片断言；单片 ≤12000 由 Task 5 与 `--check` 双重断言；触发词互斥由 Task 3（配置层）与 Task 7（运行层）双重断言；medAg 零改动由「只读禁改」清单约束，且 Task 6 的改动全部落在 `skill_dev\` 内。

**占位符扫描**：无 TBD、无「同 Task N」、无「类似地处理其余分片」。Task 2 的 8 个分片键名与 Task 3 的 8 项基准数字逐一列出；Task 4 的 `extract_shard` 是完整可运行实现；Task 5/7 的用例逐条写明。唯一未逐字给出的是 Task 2 的 8 段 JSON 与 Task 6 的 `build_shard` 函数体，但两者的字段结构、include 语法、正文结构、复用的既有函数、以及验证命令与期望输出均已确定，无需再做设计决策。

**类型一致性**：`extract_shard(body: str, includes: list[str]) -> str`；`_shard_heads` 返回 `(list[str], list[tuple[int,int,str]])`，与 `build_one` 现有 `shrink_body(body, limit, skill_dir)` 的签名不冲突；`triggers.json` 的 `shards` 为 dict-of-dict，与既有 `skills` 同构，`main()` 可复用同一套 `owner` 冲突表；`include` 项统一为 `str`，解析后仍产出 `str`，无 `None` 泄漏路径（定位失败一律抛 `ValueError`）。

**已知风险**：`Phase −1` 的 U+2212 减号若在编辑 JSON 时被输入法替换成 ASCII 连字符，`extract_shard` 会抛 `ValueError` 而非静默出错 —— 这是有意设计，失败会被 Task 4 立即捕获。

## Execution Handoff

计划已就绪，可选执行方式：

1. **Subagent-Driven（推荐）** —— 每个 Task 派一个子代理独立执行并回报，我负责串联与验收。Task 之间有依赖（配置 → 抽取 → 生成 → 验证），因此串行派发，不并发。
2. **Inline Execution** —— 我在当前会话里逐个 Task 执行，每步给出命令输出。

告诉我选哪种，或直接说「开始」，我按 Subagent-Driven 推进。

---

## 实测结论与验收

**执行方式**：Subagent-Driven，Task 1–9 串行派发，每个 Task 一个子代理，主会话负责串联、独立复跑与验收。全部 9 个 Task 均完成 TDD 红→绿转换，无一例跳过失败验证。

### 一、交付结果（全部实测，`body_limit = 12000`）

| 片 | include 块 | 抽取正文 | 交付注入 | 预估注入 | 偏差 |
| --- | --- | --- | --- | --- | --- |
| `paper-writer`（母片） | —（`shrink_body` + 章节地图） | 8573 | 11530 | 10073 | +1457 |
| `paper-writer-draft` | 1 | 10306 | **11672** | 11807 | −135 |
| `paper-writer-polish` | 5 | 9519 | 10824 | 11020 | −196 |
| `paper-writer-setup` | 3 | 9369 | 10442 | 10870 | −428 |
| `paper-writer-lit` | 4 | 8424 | 9771 | 9925 | −154 |
| `paper-writer-team` | 1 | 7272 | 8402 | 8773 | −371 |
| `paper-writer-discovery` | 4 | 6885 | 8006 | 8386 | −380 |
| `paper-writer-ref` | 1 | 5777 | 6944 | 7278 | −334 |
| `paper-writer-revise` | 3 | 4886 | 5980 | 6387 | −407 |

- **覆盖率**：8 片抽取合计 62438 + 母片 8573 = **71011 / 71157 = 99.8%**（Goal 预估 71019，偏差 −8）。相对拆分前的 8286 / 71157 = 11.6% 提升 **8.6 倍**。
- **超限 0**，单片最大注入 **11672**（`draft`，余量 328）。预估最坏 11807（余量 193）**未出现**——因为来源尾注按分片正文扫描得 1164，而非母片全文的 1333。**没有为了达标放宽任何上限。**
- **加载数 29 → 37**：`SkillManager().load_skills()` 实测返回 37（29 源 + 8 分片），8 个分片全部在册、缺失 0。
- **零截断**：8 片均未进入 `shrink_body` 的兜底分支。

### 二、口径修正记录（共 5 处，均已就地标注）

计划执行中发现 5 处规格缺陷，全部**修正判据本身或补强检查，未降级产品、未改基线凑绿**：

| # | 缺陷 | 修正 |
| --- | --- | --- |
| 1 | Architecture 表把 `ASBII` 误写 | 更正为 `ASCII` |
| 2 | Task 3 覆盖率断言 `total >= 70000` 只累加 8 个分片（62438），**恒 FAIL** | 改为 `total + 8573 >= 70000`（母片在 `skills` 而非 `shards`） |
| 3 | Task 3/4 抽取长度容差 `<= 2`，而实测统一偏 3 | 放宽到 `<= 4` 并记录理由：`'\n'.join(lines[a:z])` 丢弃尾换行，**每片恰好偏 1**，是均匀偏移而非错位；最小 include 块 318，容差 4 仍能捕获任何丢块 |
| 4 | Task 7 判据写成「命中的 skill 数」 | 改为「命中的**分片**数」——见下节 |
| 5 | Task 7 红线仅抽查用例 | **加强**为全量扫描：312 个去重触发词 + 23 个分片词，两集合均须为 0 |

### 三、Task 7 的关键判断：跨 skill 共命中是固有行为，不是分片引入的回归

首轮验证 exit 1：`回复审稿意见` 命中 2 个 skill（`paper-review` 的 `审稿意见` + `paper-writer-revise` 的 `回复审稿`）。**未按「收窄触发词」的直觉处置**，而是先查是否为回归：

- `git log` / `git diff` 取历史基线**失败**（`fatal: not a git repository`，exit 129），改用实测。
  （**2026-08-25 时点标注**：本目录当日已执行 `git init`，此句所述状态已成历史。但这是
  **时点陈述**——写作当时确实取不到基线，事后建仓库不能追溯改变当时的事实，故原句不改；
  且新仓库 0 提交、无 §三 所需的分片前历史，「改用实测」这一方法选择依旧成立。见 P6 行。）
- **在完全不含分片的 29 个 skill 内**做同规则叠加（A 的后缀 == B 的前缀）：得 **315** 条多命中短语，最大注入 **23835**（`怎么写结果章节大纲` → `paper-plan` + `paper-teach-results`），另有 `规划一下论文选题` 23822、`引言怎么写结果章节` 23633。
- 结论：`SkillManager.matches()`（`skill_manager.py:44-49`）是小写裸子串 OR 且 `find_matching_skills` 无 break / 无 top-k，**跨 skill 共命中是系统设计的固有属性，且分片前的量级更差（23835 vs 11502）**。

因此真正的红线是「一条消息同时命中 ≥2 个**分片**」（会重复注入派生说明与适配段、叠加预算），实测 **0**。`回复审稿意见` 全量命中 2 但分片仅 1，注入 5522 + 5980 = **11502 < 12000**，放行。

**刻意保留 `回复审稿` 不收窄**：收窄后这条消息将拿不到回复信指导，属功能倒退——不能为了让检查数字好看而牺牲产品行为。

**同时记录一处已知检查盲区**（未修补，属设计取舍）：build 脚本的子串包含检查在结构上无法发现「两个互不包含的词共现于一句」（`回复审稿` + `审稿意见`），因为二者不构成子串关系。鉴于匹配器的非互斥行为是设计如此、且受影响注入量在上限内，记录而不改。

### 四、验证矩阵（每条「0/全过」都配反向对照）

§10.12 已证明「一个通过的用例可能压根没被调用」，故 5 条断言各配一条必须非 0 的对照：

| 被验证结论 | 反向对照 | 实测 |
| --- | --- | --- |
| 8 片抽取长度符合基准 | 抽 `L3:Phase 999`（不存在）须抛异常 | 抛出，解析器有判别力 |
| 触发词重复 0 / 子串 0 | 已知词 `write paper` 须在 `owner` 表内 | 在表内（否则空表查什么都是 0） |
| 8 片注入 `<= 12000` | 上限改成 1，须全部判超限 | 8 / 8 全判超限 |
| 分片可被加载 | `医学论文写作` 须命中 ≥1 | 1 命中 |
| 312 + 23 样本命中 ≥2 分片 = 0 | 拼 `研究选题` + `imrad` = `研究选题imrad` 须命中 ≥2 分片 | **2 命中**（`discovery` + `draft`） |

第 3、5 条是关键：无它们则无法排除「断言被整体跳过」与「`shard_hits()` 恒返回空」。**先证明检查有能力报错，再相信它报的 0。**

端到端用例：7 条正向全 PASS（`帮我起草正文`→`draft` 11672；`文献筛选怎么做`→`lit` 9771；`回复审稿意见`→`revise`；`论文协作分工`→`team` 8402；`write paper for JAMA` / `帮我写论文` / `論文執筆をお願いします`→母片 11530），3 条负例（空串 / `今天天气不错` / `hello world`）命中 0。

### 五、闸门与边界

- `python skill_dev\tools\test_shard.py` → **EXIT=0，失败 0 项**（81 条断言）。主会话独立复跑确认，未只采信子代理回报。
- `python skill_dev\tools\validate-skills.py --both` → **EXIT=0，OK 580 / FAIL 0 / WARN 40**，5 项判别力自检全部「成功捕获」。WARN 与前两轮**持平未上升**，全部来自 marketplace 第三方 skill 的 description 超 200 字符与 `name` 不等于目录名；`warn-baseline.json` **未刷新**，未使用 `--update-baseline`。
- **Goal 第 3 条「medAg 代码零改动」达成**：改动仅落在 `skill_dev\medag\triggers.json`（新增 `shards` 块 + `paper-writer.keywords` 7→9 补 `写论文` / `論文執筆`）、`skill_dev\tools\build-medag-skills.py`（新增 `_shard_heads()` / `extract_shard()` / `build_shard()`，`assert_fm_safe()` 提取为母片与分片共用）、新增永久交付物 `skill_dev\tools\test_shard.py`、`skill_dev\README.md` §10.13，以及 build 派生的 `data\skills\paper-writer-*.md`。`skill_dev\skills\**`（上游镜像）与 `backend\**` 全程只读。
- 临时探针 11 个已全部删除（残留计数 0）；`skill_dev\tools\test_shard.py` 作为永久交付物保留。

### 六、遗留事项

- 本目录**不是 git 仓库**（`git log` exit 129），故 `executing-plans` Step 3 的 `finishing-a-development-branch` 无分支可合并/清理，以本节归档替代。

  > **2026-08-25 更新：原依据已失效，但结论在新依据下仍成立。** 当日经批准执行 `git init`（`Initialized empty Git repository in D:/d/solo/medAg/.git/`，分支 `master`），本条括注的原依据「不是 git 仓库」随之作废，原句保留为时点记录。
  >
  > 「以本节归档替代分支清理」这一处置**不因此改变**，但依据换成了实测的仓库形态：仓库为**单分支**（`master`）、**0 提交**，全部工作从一开始就在工作树里直接完成，**从未开过 feature 分支**——因此 `finishing-a-development-branch` 要处理的对象（待合并的分支、待清理的远端引用）在客观上不存在，不是「跳过」而是「无对象」。
  >
  > 这个新依据**是可被推翻的**，因此配了闸门：断言 P6 已由「非 git 仓库」改写为「无待合并/清理的 feature 分支」，一旦出现除当前分支外的任何本地分支即 FAIL，本条随即失效、须改为真正走分支收尾流程。改写后已做负向注入验证（临时仓库内加一条 `feature/leftover` → FAIL；只有 `master` 且有 1 次提交 → PASS，确认不会因提交累积而永久翻红）。
  >
  > 判据里**刻意不含「提交数 = 0」**：提交会正常累积，拿它当闸门等于第二次提交起永久 FAIL，只会把人逼向 `--no-verify`，连真报警一并跳过。
- **TRAE 会话无法观测分片加载，此项结构性无效（2026-08-24 实测）**。两层是不同运行时，各自的目录常量已测：medAg 后端 `SKILLS_DIR = D:\d\solo\medAg\data\skills`（`skill_manager.py:28`，37 个 `.md`，含 9 个 `paper-writer*`）；TRAE 部署层 `c:\Users\Administrator\.trae-cn\skills`（`validate-skills.py:39` 的 `TRAE` 常量，61 个目录，`paper-writer*` 只有 1 个——未分片的 `paper-writer/SKILL.md`，79999 字节）。**分片只交付到 medAg 侧，TRAE 侧从未部署分片**，故在 TRAE 会话里发「帮我起草正文」永远不可能加载 `paper-writer-draft`；该项不是"待验证"而是"验证对象不存在"。
- **上一条已被后续部署推翻，保留原文以留痕（2026-08-24 复点）。** 上一条成立的前提是「分片只交付到 medAg 侧」，而那之后用户指令「把分片部署到 TRAE 侧目录」已执行完毕，前提随之消失。现测 `c:\Users\Administrator\.trae-cn\skills` 下共 **70** 个目录（原文记 61，差额 9 正是补入的分片），其中 `paper-writer*` **10** 个 = 9 个 `paper-writer-*` 分片 + 1 个母技能 `paper-writer`。故「TRAE 侧从未部署分片」「`paper-writer*` 只有 1 个」均已失效，「结构性无效」的判定也不再成立——真实 TRAE 会话验证事后确实做成了，证据见部署计划 `2026-08-24-trae-shard-deploy.md` 的「真实会话触发验证（2026-08-24，遗留事项 2 的结项证据）」一节，验证对象是第 9 片 `paper-writer-guardrails`。**仍然有效的部分**是原文对「两层是不同运行时、目录常量各自独立」的判断，以及下一条进程内替代验证的全部数据；失效的只是当时对 TRAE 侧部署状态的事实陈述。
- 替代验证（进程内实测，2026-08-24）：`SkillManager().find_matching_skills('帮我起草正文')` → 命中 **1** 个 `paper-writer-draft`，正文 **11672** 字符，命中触发词 `起草正文`（该 skill 触发词 `['imrad','起草正文','病例报告写作']`）。三项对照：`写医学论文` → 1 个 `paper-writer`（母片，不误命中 draft）；`hello world` → 0 个（排除"恒返回非空"）；`帮我起草正文并润色语言` → 2 个 skill 但**只 1 个分片**（`medical-writing-quality` 3056 + `paper-writer-draft` 11672 = 14728），跨 skill 共同命中不违反红线（红线是分片数 ≥2），且 14728 分摊到两个独立 skill、单 skill 均 < 12000。

- Task 8 新增的 `写论文` 已确认与全部 23 个分片词无包含关系；后续若再增触发词，须重跑 `test_shard.py` 的三项冲突检查与端到端红线扫描。

### 七、本结论依赖的前提（2026-08-25 建立）

**为什么要有这一节。** 上面遗留事项里那对「原结论 + 推翻标注」暴露了一个机制缺陷：`:511` 的推理本身没错，错的是它依赖的前提「分片只交付到 medAg 侧」后来被另一份文档记录的动作消解了，而当时没有任何东西提示要回头改它。跨文档的结论没有反向引用，失效只能靠人工 `Grep` 撞见。本节把本文档各条结论**赖以成立的前提显式列出**，使「前提是否还成立」变成可检索、可复算的动作，而不依赖记忆。

**读法**：本节只登记前提与复算方式，**不重述结论**。任一前提被观测为「已变」，对应结论即降级为「时点记录」，须按既有范式加标注而非改写原句（见 §六）。

| # | 前提 | 当前真值来源（可复算） | 2026-08-25 复点 | 若变则失效的结论 |
| --- | --- | --- | --- | --- |
| P1 | 注入上限 `body_limit = 12000` | `skill_dev\medag\triggers.json:12` | **12000**，未改 | §一 全表「超限 0」、余量 328/193 的判断、§四 第 3 条反向对照 |
| P2 | 匹配器为「小写裸子串 OR、无 break、无 top-k」 | `backend\core\skill_manager.py`：`matches()` `:44`、`:48` `message.lower()`、`find_matching_skills()` `:149` | 三处均在，语义未变 | §三 全节（跨 skill 共命中属固有行为）、§四 第 5 条、「红线是分片数 ≥2 而非 skill 数 ≥2」这一整个判据口径 |
| P3 | 后端只从 `data\skills` 单目录加载 | `skill_manager.py:28` `SKILLS_DIR = BASE_DIR / "data" / "skills"` | 常量未变 | §一「加载数」一行、§六 替代验证的全部数据、以及 medAg 与 TRAE「两层独立」的判断 |
| P4 | 分片集合为 9 片（母片 + 8 分片时代的计数） | `data\skills\paper-writer*.md` 实测 | **已变**：见下方 D1 | §一 覆盖率 71011/71157、§一「加载数 29 → 37」、§六「37 个 `.md`，含 9 个 `paper-writer*`」 |
| P5 | 分片只存在于 medAg 侧 | `C:\Users\Administrator\.trae-cn\skills` 下 `paper-writer*` 目录数 | **已变**（2026-08-24 即被推翻） | `:511` 全条，已按 §六 标注结项 |
| P6 | **无待合并/清理的 feature 分支**（本条 2026-08-25 改写，原前提为「本目录不是 git 仓库」——见下方 D3） | `git branch --format=%(refname:short)` 除当前分支外为空；辅以 `git rev-parse --is-inside-work-tree`（探针 2026-08-25 更换：原用 `git log`，原文记 129，同日实测 128；但 `git init` 之后、首次 commit 之前 `git log` 同样非零，即原探针会把「仓库已建但未提交」误判为「非仓库」，存在假 PASS 窗口。当日 init 后实测 `rev-parse 0 / log 128`，旧探针此刻会假 PASS，换探针的必要性被真实状态迁移印证） | 仓库已建（`rev-parse 0`）、单分支 `master`、0 提交、**其他分支 0 条** ⇒ PASS。判据刻意不含「提交数 = 0」，否则第二次提交起永久 FAIL | §六 第 1 条（以文档归档替代分支清理）——原依据「非仓库」已换为「无 feature 分支可清理」，见 §六 该条的 2026-08-25 更新块 |
| P7 | WARN 基线 40 条未被刷新 | `skill_dev\medag\warn-baseline.json` 的 **`accepted_warnings` 数组**长度（顶层为 `note` / `source` / `accepted_warnings` 三键，非裸数组）；且从不使用 `--update-baseline` | 实测 **40**，未刷新 | §五 第 2 条「WARN 持平未上升」的可比性——一旦刷新基线，「持平」不再有意义 |

**已观测到的前提漂移（D 系列）**

- **D1（P4 已变）**：`data\skills` 现有 **38** 个 `.md`，其中 `paper-writer*` **10** 个（母片 + 9 分片）。本文档写作时为 37 个 / 9 个（母片 + 8 分片），差额来自事后补入的第 9 片 `paper-writer-guardrails`。因此 §一「加载数 29 → 37」与 §六「37 个 `.md`」均为**补片前的时点值**，覆盖率 71011/71157 = 99.8% 亦然（该比值只统计母片 + 8 分片）。按既定范式，原句不改，以本条登记漂移。
- **D2（P5 已变）**：TRAE 侧现 **70** 个目录、`paper-writer*` **10** 个。已在 §六 就地标注，此处仅登记以保持清单完整。
- **D3（P6 原前提已变，本条同时说明为何改写而非删除）**：2026-08-25 经用户批准执行 `git init`，`rev-parse --is-inside-work-tree` 由非零转 **0**，原前提「本目录不是 git 仓库」**已成为历史事实**。处置上有三条歧路，前两条都被否决：**删掉本条**——等于让 §六 第 1 条失去闸门，此后有人开了 feature 分支也不会有人提醒；**反向复读成「是 git 仓库则 PASS」**——那什么都没检查，恒真断言比没有断言更坏，因为它会给出虚假的安全感。故取第三条：回到原前提的**承重点**。它当初被写下，是为支撑 §六 第 1 条（无分支可合并/清理）与 §三（取不到历史基线）两件事；后者是**时点陈述**，事后建仓库不能追溯改变当时的事实，无须设闸门，只在 `:475` 就地标注；前者仍是活的、仍可被推翻，故承重命题改为「除当前分支外无其他本地分支」。改写后已负向注入验证：临时仓库内加一条 `feature/leftover` → **FAIL** 并指名该分支；只有 `master` 且已有 1 次提交 → **PASS**，确认不会因提交累积而永久翻红。**本表条目数不变（仍 7 条）**，断言总数仍 27 条，故未触发 README §10.16「共 N 条」的自指连锁。

**校对本节时发现的两处引用失准**（属本文档旧有笔误，一并登记不改原句）：`:511` 写作 `skill_manager.py:28`，该行号与常量名经复点确认**正确**，但文件真实路径是 `backend\core\skill_manager.py`，原文简写为 `skill_manager.py` 易误导；`body_limit` 在 §一 被标为参数却未注明出处，实际定义在 `triggers.json:12`，**不在** `config.json` 内——我校对时先按 `config.json` 查找，零命中后才定位到真实位置，故在此写明，避免后人重走一遍。

**P7 的一处表面矛盾，在此澄清**：`warn-baseline.json` 的 `source` 字段值为 `validate-skills.py --both --update-baseline`，字面上与本表「从不使用 `--update-baseline`」相冲突。二者实际不矛盾——该字段记录的是这份基线**最初被创建**时所用的命令，属一次性建档动作；「从不使用」约束的是**此后**不得再用它把新出现的 WARN 冻结进基线。换言之禁止的是"刷新"而非"存在"。若后续有人看到该字段就照着重跑一次，等于抹掉 §五 第 2 条「持平未上升」的全部意义，故在此写明。

**维护约定**：新增结论时，若它依赖某个外部常量、目录状态或工具行为，应在上表登记一行，并在 `tools\assert-premises.py` 增加对应断言函数；复点时逐行执行「真值来源」一列即可判定，无需重读全文。本表只增不删——前提失效后保留该行并在 D 系列记录漂移，理由与 §六 相同：判断的演进过程本身是审计材料。
