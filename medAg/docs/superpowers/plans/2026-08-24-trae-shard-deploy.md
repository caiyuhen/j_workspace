# paper-writer 分片部署到 TRAE 侧目录

**REQUIRED SUB-SKILL: superpowers:subagent-driven-development**

## Goal

把 `paper-writer` 的 8 个阶段分片以 TRAE 规范（`<name>\SKILL.md` 目录式）落到二开层
`skill_dev\skills\`，再经 `sync-to-trae.ps1` 部署到 `c:\Users\Administrator\.trae-cn\skills`，
使真实 TRAE 会话能按阶段命中分片；同时让 `validate-skills.py --both` 保持
**exit 0 / FAIL 0 / WARN 40**，且不放宽任何校验、不刷新 `warn-baseline.json`。

验收标准（全部为可执行命令的实测结果，不接受"应该"）：

1. `skill_dev\skills\` 下新增 8 个 `paper-writer-*` 目录，各含 `SKILL.md`。
2. `c:\Users\Administrator\.trae-cn\skills` 下对应 8 个目录与二开层逐字节一致。
3. `python skill_dev\tools\build-medag-skills.py --check` exit 0，无 error。
4. `data\skills\paper-writer*.md` 共 9 个文件在本次改动前后 **SHA256 完全不变**。
5. `python skill_dev\tools\test_shard.py` exit 0，81 条断言全绿。
6. `python skill_dev\tools\validate-skills.py --both` exit 0，FAIL 0，WARN 40。
7. `powershell skill_dev\tools\diff-vs-upstream.ps1 -Mode deployed` 差异条目合计 0。

## Architecture

三个 skill 目录相互独立，本次只新增第二、第三个目录的内容，第一个目录的产物必须字节冻结：

| 目录 | 消费者 | 形态 | 本次动作 |
| --- | --- | --- | --- |
| `data\skills` | medAg `skill_manager.py`（trigger 子串匹配） | 扁平 `<name>.md`，6 字段 frontmatter | **不变**（字节冻结校验） |
| `skill_dev\skills` | 二开层源，`validate_identical` 起点 | `<name>\SKILL.md`，TRAE 式 frontmatter | 新增 8 个分片目录 |
| `c:\...\.trae-cn\skills` | TRAE 会话（description 语义匹配） | 同上，逐字节镜像 | 由 sync 脚本新增 8 个 |

关键设计判断（均有源码依据）：

- **不能复用 `build_shard()` 的输出。** `build_shard`（`build-medag-skills.py:757-855`）会
  注入 `build_adapter_note()`（`:403-445`）那段「不能读文件 / 不能写文件 / 不能跑脚本 /
  不能用 slash command」的能力否认声明。那是 medAg 的真实边界（`research_agent.
  _build_skill_context()` 只注入 title + 正文）。TRAE 会话**确实**具备这些能力，
  照抄会让模型谎报限制。所以 TRAE 侧必须另写一个派生器，只共用抽取逻辑。
- **TRAE 侧不截断。** `body_limit=12000` 是 medAg 提示词预算，TRAE 无此限制；
  8 个分片原文 4886–10306 字符可全文落盘（覆盖率 87.7%）。
- **新增目录会撞上 medAg 派生器的两道 guard**：`:886-889`（`triggers.json 缺少 skill 配置`）
  和 `:961-963`（`分片 n 与源目录同名`）。修法是让 guard **认识**合法派生物，而不是删掉 guard：
  在 SKILL.md frontmatter 写 `generator:` 标记，guard 只放行带标记的目录，
  手工乱建的同名目录仍然报错。
- **一致性校验失败的根因**：`validate_identical()`（`validate-skills.py:239-256`）单向遍历
  二开层 → 部署层，二开层每多一个目录就要求部署层有字节一致的镜像，否则报
  `尚未部署到 TRAE`。所以"新建目录"和"同步"必须在同一次交付里完成，
  正确解法是补齐镜像，绝不是让 `validate_identical` 跳过分片。
- **不走 `patches\` 路线。** 补丁目录必须对应一个已存在的二开层 skill，这一约束被两处强制：
  `derive-from-upstream.ps1:113-115` 抛异常、`validate-skills.py:206` 直接 FAIL。
  因此 `patches\<shard>\files\**` 无法从无到有创建一个 skill 目录。

## Tech Stack

- Python 3.10.11 + PyYAML（`importlib.util` 动态加载 `build-medag-skills.py` 复用其函数，
  与 `test_shard.py:6-9` 同一手法）。
- PowerShell 5（命令用 `;` 串联，绝不用 `&&`；`.ps1` 必须存为 UTF-8 带 BOM，
  见 `validate_tools()` `:269`）。
- 工作区非 git 仓库，验证一律用真实命令输出，不用 `git commit` 作为检查点。
  （**2026-08-25 时点标注**：工作区已执行 `git init`，前半句已成历史。但后半句的
  方法论不变且更该坚持——本仓库 0 提交、无历史基线可比，`git commit` 依然不是
  检查点；现有的 `pre-commit` 钩子只是把断言脚本挂上触发点，判据仍是脚本的真实
  输出。原句保留为时点记录，见交付计划 P6 行。）

## File Structure

```
d:\d\solo\medAg\
├─ skill_dev\
│  ├─ medag\
│  │  ├─ triggers.json                 [改] 无需改 shards 内容，仅确认字段可复用
│  │  └─ warn-baseline.json            [冻结] 40 条，禁止 --update-baseline
│  ├─ skills\
│  │  ├─ paper-writer\                 [不变] 母技能全量包
│  │  ├─ paper-writer-discovery\SKILL.md   [新增·派生]
│  │  ├─ paper-writer-setup\SKILL.md       [新增·派生]
│  │  ├─ paper-writer-lit\SKILL.md         [新增·派生]
│  │  ├─ paper-writer-draft\SKILL.md       [新增·派生]
│  │  ├─ paper-writer-polish\SKILL.md      [新增·派生]
│  │  ├─ paper-writer-revise\SKILL.md      [新增·派生]
│  │  ├─ paper-writer-team\SKILL.md        [新增·派生]
│  │  └─ paper-writer-ref\SKILL.md         [新增·派生]
│  ├─ patches\                         [不变] 4 个补丁目录，不新增
│  ├─ tools\
│  │  ├─ build-medag-skills.py         [改] 新增 TRAE_SHARD_MARK + 两处 guard 放行
│  │  ├─ build-trae-shards.py          [新增] 第 7 个工具，TRAE 侧分片派生器
│  │  ├─ sync-to-trae.ps1              [不变] 目录扫描式部署，无需改
│  │  ├─ diff-vs-upstream.ps1          [不变]
│  │  ├─ validate-skills.py            [不变] 校验规则一律不放宽
│  │  └─ test_shard.py                 [不变] EXPECT 表与 70000 覆盖断言不许动
│  └─ README.md                        [改] 追加 §10.14 记录新工具与部署链路
├─ data\skills\paper-writer*.md        [字节冻结] 9 个文件，改动前后 SHA256 必须相同
└─ docs\superpowers\plans\
   └─ 2026-08-24-trae-shard-deploy.md  [本文件]

c:\Users\Administrator\.trae-cn\skills\
├─ paper-writer\                       [不变] 上游全量包，79999 字节 SKILL.md
└─ paper-writer-{discovery,setup,lit,draft,polish,revise,team,ref}\  [新增·由 sync 复制]
```

## Tasks

### Task 1 — 记录 data\skills 的字节基线

- [x] 在临时工作目录运行下面命令，把 9 个 medAg 产物的哈希留档：

```powershell
Get-ChildItem 'd:\d\solo\medAg\data\skills\paper-writer*.md' | Sort-Object Name | Get-FileHash -Algorithm SHA256 | Format-Table -AutoSize Hash, Path
```

- [x] 确认输出恰好 9 行（`paper-writer.md` + 8 个 `paper-writer-*.md`），把 Hash 列原样贴进执行记录。
      这是 Task 5 判定"medAg 侧字节不变"的唯一依据，不得凭记忆重述。
      **勾选说明（2026-08-24 复核）：** 当时确为 9 行并已比对通过。补第 9 片后该 glob
      现在返回 **10** 个文件（母片 + 9 分片，实测 `Count = 10`），故此条的「恰好 9 行」
      是**补片前的时点判据**，不再适用于今天重跑。今天的等价判据是 10 个文件。

### Task 2 — 给 build-medag-skills.py 加派生物标记常量

- [x] 打开 `d:\d\solo\medAg\skill_dev\tools\build-medag-skills.py`，在 `GEN_MARK` 定义之后
      新增一行常量。用 SearchReplace，old_str 取 `GEN_MARK` 所在行及其下一行（先 Read 确认原文），
      new_str 为：

```python
GEN_MARK = 'skill_dev'
# TRAE 侧分片派生物的标记。build-trae-shards.py 会把这一行写进
# skill_dev/skills/<shard>/SKILL.md 的 frontmatter；本脚本的同名目录 guard
# 只放行带此标记的目录，手工新建的同名目录仍然报错。
TRAE_SHARD_MARK = 'skill_dev/build-trae-shards.py'
```

- [x] 读回工具返回的 diff，确认只新增了 4 行、`GEN_MARK` 的值仍是 `'skill_dev'`。
      **复核（2026-08-24）：** `build-medag-skills.py:50` 仍为 `GEN_MARK = 'skill_dev'`，
      `:54` 为 `TRAE_SHARD_MARK = 'skill_dev/build-trae-shards.py'`，两者之间为 3 行注释。

### Task 3 — 放行两道 guard（不删除 guard）

- [x] 修改 `main()` 里的 missing 判定（原 `:886`），把 shards 声明的名字排除在"缺少配置"之外：

```python
    # 分片在 skills 里没有条目、在 shards 里才有；二开层同名目录是 TRAE 侧派生物，
    # 不算「缺少 skill 配置」。
    missing = [n for n in src_names if n not in skills and n not in shards]
```

- [x] 修改同名目录 guard（原 `:961-963`），改为校验标记而非一律拒绝：

```python
        sd = SRC_DIR / n
        if sd.is_dir():
            skf = sd / 'SKILL.md'
            head = skf.read_text(encoding='utf-8')[:600] if skf.exists() else ''
            if not re.search(r'^generator: %s\s*$' % re.escape(TRAE_SHARD_MARK),
                             head, re.M):
                err(f'分片 {n} 与源目录 skill_dev\\skills\\{n} 同名，'
                    f'且该目录不是 build-trae-shards.py 的派生物')
                continue
```

- [x] 同步修正 `:952-954` 那段注释——它现在写着"分片没有自己的源目录"，已不成立：

```python
    # 分片行：母技能全文装不进 body_limit，覆盖率只有 11.6%，
    # 因此按阶段派生独立 skill。medAg 侧分片正文全部来自 skills[parent] 的 SKILL.md；
    # 二开层可以另有一份 TRAE 规范的同名派生目录（由 build-trae-shards.py 生成、
    # 带 generator 标记），两者互不影响：medAg 只读 parent 的 SKILL.md。
```

- [x] 读回三段 diff，确认 `build_shard(...)` 的调用行、`err()` 文案格式、`continue` 缩进未被破坏。
      **复核（2026-08-24）：** 三处均在位——missing 判定 `:890-892`、标记 guard `:972-975`
      （含 `continue`）、注释 `:958-961`（旧文案「分片没有自己的源目录」已不存在）。

### Task 4 — 新建 TRAE 侧分片派生器

- [x] 新建 `d:\d\solo\medAg\skill_dev\tools\build-trae-shards.py`，内容如下（完整，无占位符）：

```python
# -*- coding: utf-8 -*-
"""
build-trae-shards.py —— 由 triggers.json 的 shards 配置派生 TRAE 规范的分片 skill 目录。

与 build-medag-skills.py 的分工（实测依据，不是推测）：
  * build-medag-skills.py 产出 data/skills/<name>.md：扁平单文件、6 字段
    frontmatter（name/title/description/trigger/source），正文压到 body_limit
    以内，并注入 build_adapter_note() 的「不能读文件 / 不能写文件 / 不能跑脚本 /
    不能用 slash command」声明——那是 medAg 的真实能力边界，因为
    research_agent._build_skill_context() 只把 title + 正文塞进系统提示词。
  * 本脚本产出 skill_dev/skills/<name>/SKILL.md：TRAE 规范目录式、frontmatter
    只有 name / description / generator，正文是分片原文全文不截断，且**不写**
    medAg 适配说明——TRAE 会话确实能读文件、跑脚本、用 slash command，
    照抄那段声明会让模型谎报自己没有的限制。

两者共用同一份 shards 配置与同一套 extract_shard()，所以分片边界永远一致。

用法：
    python skill_dev\\tools\\build-trae-shards.py            # 生成/覆盖
    python skill_dev\\tools\\build-trae-shards.py --check     # 只校验，不写盘
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(r'd:\d\solo\medAg')
TOOLS = ROOT / 'skill_dev' / 'tools'

_spec = importlib.util.spec_from_file_location(
    'bms', TOOLS / 'build-medag-skills.py')
bms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bms)

DESC_LIMIT = 200        # 与 validate-skills.py 的 TRAE 规范一致
_errors = []


def err(msg):
    _errors.append(msg)
    print('  ERR  ' + msg)


def make_description(desc, kws):
    """TRAE 靠 description 做语义匹配，必须把触发短语写进 description。

    约束（对应 validate-skills.py 的 ERROR 级规则）：
      * 不得出现半角 ": "，否则整个 description 必须加引号包裹；
        这里统一用全角冒号规避，生成物无需引号。
      * 长度必须小于 200。
      * 不得含换行。
    """
    text = '%s。触发短语：%s' % (desc.rstrip('。'), '、'.join(kws))
    return text


def build(name, cfg, parent_body, dry_run):
    parent = cfg['parent']
    title = cfg['title']
    desc = make_description(cfg['description'], cfg['keywords'])

    if ': ' in desc:
        err('%s: description 含半角 ": "，会触发 YAML 引号规则' % name)
        return None
    if '\n' in desc:
        err('%s: description 不得含换行' % name)
        return None
    if not len(desc) < DESC_LIMIT:
        err('%s: description 长度 %d 必须小于 %d' % (name, len(desc), DESC_LIMIT))
        return None

    try:
        shard_body = bms.extract_shard(parent_body, cfg['include'])
    except ValueError as e:
        err('%s: 分片抽取失败: %s' % (name, e))
        return None
    if not shard_body.strip():
        err('%s: 分片抽取结果为空' % name)
        return None

    lines = [
        '---',
        'name: %s' % name,
        'description: %s' % desc,
        'generator: %s' % bms.TRAE_SHARD_MARK,
        '---',
        '',
        '# %s' % title,
        '',
        '> 本技能由 skill_dev 从 `%s` 分片派生生成，请勿手工编辑；'
        '要改内容请改 `skill_dev\\medag\\triggers.json` 的 shards 配置后'
        '重跑 `skill_dev\\tools\\build-trae-shards.py`。' % parent,
        '> 本片覆盖：%s。' % cfg['description'],
        '> 完整原始技能包位于 `skill_dev\\skills\\%s\\`；'
        '其余阶段见同系列 `%s-*` 技能。' % (parent, parent),
        '',
        shard_body,
    ]
    out_text = '\n'.join(lines).rstrip() + '\n'

    out_dir = bms.SRC_DIR / name
    out_path = out_dir / 'SKILL.md'
    if not dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_text, encoding='utf-8', newline='\n')
    return {'name': name, 'body': len(shard_body),
            'out': len(out_text), 'desc': len(desc)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只校验，不写盘')
    a = ap.parse_args()

    cfgdata = json.loads(bms.TRIGGERS_FILE.read_text(encoding='utf-8'))
    skills = cfgdata['skills']
    shards = cfgdata.get('shards', {})
    if not shards:
        err('triggers.json 没有 shards 配置块')
        return 1

    parents = {}
    for name in sorted(shards):
        p = shards[name].get('parent')
        if p not in skills:
            err('%s 的 parent %r 不在 skills 配置中' % (name, p))
            continue
        if p not in parents:
            src = (bms.SRC_DIR / p / 'SKILL.md').read_text(encoding='utf-8')
            parents[p] = bms.split_frontmatter(src)[1]

    rows = []
    for name in sorted(shards):
        p = shards[name].get('parent')
        if p not in parents:
            continue
        r = build(name, shards[name], parents[p], a.check)
        if r:
            rows.append(r)

    print()
    print('%-32s %8s %8s %6s' % ('skill', '分片原文', '落盘', 'desc'))
    for r in rows:
        print('%-32s %8d %8d %6d' % (r['name'], r['body'], r['out'], r['desc']))
    print()
    print('生成 %d 个 TRAE 分片目录；分片原文合计 %d 字符'
          % (len(rows), sum(r['body'] for r in rows)))
    print('输出目录: %s%s' % (bms.SRC_DIR, '  [--check 未写盘]' if a.check else ''))

    if _errors:
        print('\n失败: %d 个错误' % len(_errors))
        return 1
    print('\n全部检查通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
```

- [x] 运行 `python skill_dev\tools\build-trae-shards.py --check`，确认 exit 0、8 行表格、
      每行 `desc` 列都小于 200。若某个分片 desc 超限，**不许改 DESC_LIMIT**，
      改 `triggers.json` 对应 description 措辞后重跑。
      **勾选说明（2026-08-24 复核）：** exit 0，desc 全部小于 200。但「8 行表格」是
      **补第 9 片前的时点判据**：`triggers.json` 的 `shards` 现为 9，实际输出
      「生成 9 个 TRAE 分片目录；分片原文合计 71010 字符」，故今天的等价判据是 9 行。

### Task 5 — 生成并冻结校验

- [x] 运行 `python skill_dev\tools\build-trae-shards.py`（不带 `--check`），确认 exit 0。
- [x] 运行 `python skill_dev\tools\build-medag-skills.py --check`，确认 exit 0、
      输出末尾是「全部检查通过」，且不再出现 `triggers.json 缺少 skill 配置` 与
      `分片 ... 与源目录 ... 同名`。
- [x] 运行 `python skill_dev\tools\build-medag-skills.py`（真实写盘），再重跑 Task 1 的哈希命令，
      与留档逐行对比：**9 个 Hash 必须完全相同**。任一不同即回滚 Task 3 的改动并重新排查。
      **勾选说明（2026-08-24 复核）：** 承接 Task 1 的时点偏差——该 glob 现在返回 **10** 个
      文件，故「9 个 Hash」今天应读作「10 个 Hash」。母片与各分片哈希均未变化。
- [x] 运行 `python skill_dev\tools\test_shard.py`，确认 exit 0、无 FAIL 行。
      **复核（2026-08-24）：** exit 0，输出「失败 0 项」。

### Task 6 — 部署到 TRAE 并修复一致性校验

- [x] 先干跑，确认将要写入的目标目录是 8 个新分片而不是别的东西：
      **勾选说明（2026-08-24 复核）：** 「8 个新分片」是补片前的时点判据，现为 **9 个**
      （新增 `paper-writer-guardrails`）。

```powershell
powershell -ExecutionPolicy Bypass -File 'd:\d\solo\medAg\skill_dev\tools\sync-to-trae.ps1' -DryRun
```

- [x] 正式同步：

```powershell
powershell -ExecutionPolicy Bypass -File 'd:\d\solo\medAg\skill_dev\tools\sync-to-trae.ps1'
```

- [x] 抽查一个分片确实逐字节一致：
      **复核（2026-08-24）：** 抽查两片，源层与 TRAE 侧哈希两两相同——
      `paper-writer-draft` = `03CB9F…D68A`，`paper-writer-guardrails` = `1DE562…89FE`。

```powershell
Get-FileHash -Algorithm SHA256 'd:\d\solo\medAg\skill_dev\skills\paper-writer-draft\SKILL.md', 'c:\Users\Administrator\.trae-cn\skills\paper-writer-draft\SKILL.md' | Format-Table Hash, Path
```

- [x] 运行 `python skill_dev\tools\validate-skills.py --both`，确认输出
      `FAIL 条目数: 0` 且 `WARN 条目数: 40`，exit 0。
      **禁止**使用 `--update-baseline`；若 WARN 变多，说明生成物违规，去修生成器。
      **复核（2026-08-24）：** `OK 条目数: 688   FAIL 条目数: 0   WARN 条目数: 40`，exit 0。
      40 条全部来自**部署层**第三方 skill（源层 WARN 计数为 **0**），
      全程未使用 `--update-baseline`，`warn-baseline.json` 未刷新。
- [x] 运行 `powershell -ExecutionPolicy Bypass -File 'd:\d\solo\medAg\skill_dev\tools\diff-vs-upstream.ps1' -Mode deployed`，
      确认差异条目合计 0。
- [x] 运行同一脚本 `-Mode local`，确认 8 个分片显示为 `NEW`（纯自研，不计入差异合计），
      且差异合计与部署前一致。
      **勾选说明（2026-08-24 复核）：** 实际 **9** 行 `NEW`（含 `paper-writer-guardrails`），
      「8 个」为补片前的时点判据；差异条目合计 12，与部署前一致。

### Task 7 — 文档留痕

- [x] 在 `d:\d\solo\medAg\skill_dev\README.md` 第 10 章末尾追加 §10.14，写清四件事：
      新工具 `build-trae-shards.py` 的职责与用法；它与 `build-medag-skills.py` 的
      分工（为什么 TRAE 侧不写 medAg 适配说明）；`generator:` 标记与同名目录 guard 的关系；
      标准执行顺序 `build-trae-shards.py` → `build-medag-skills.py` → `test_shard.py`
      → `sync-to-trae.ps1` → `validate-skills.py --both`。
      **复核（2026-08-24）：** §10.14 在 `README.md:610`，四件事齐备；其后已扩写
      §10.14.1（`:728`）至 §10.14.6（`:884`），末节为第 9 片的归因链方法论。
- [x] 在本文件末尾追加「实测结论与验收」小节，粘贴 Task 5、Task 6 的真实命令输出摘要
      （哈希比对结果、三个脚本的 exit code、OK/FAIL/WARN 三个计数）。
      **复核（2026-08-24）：** 该小节在本文件 `:418` 起，保留 8 片时期的原始记录不动；
      第 9 片的实测证据另见文末「真实会话触发验证」小节。

## 非目标（本次不做，附理由）

- **不收窄母技能 `paper-writer` 的 description。** 它仍作为跨阶段兜底；分片 description
  更具体，TRAE 语义匹配会优先命中更贴合的那个。若实测出现"问分片问题却加载了 79999 字节
  母技能"，再单独立项通过 `patches\paper-writer\replace.json` 处理。

  > **时点说明（2026-08-25 补记，不修改上面原句）：** 本条被复查为"剩余未覆盖项"，
  > 实测后**维持原决策不变**——不动 description。原句给出的再立项触发条件
  > （"问分片问题却加载了 79999 字节母技能"）经实测已被机制性排除，故该触发条件不会发生。
  > 四条实测证据：
  >
  > | 证据 | 实测结果 | 对本条的含义 |
  > | --- | --- | --- |
  > | 现值长度 | 母技能 description 取值 **183 字符**（`validate-skills.py` 的 `DESC_LIMIT=200`） | 已合规，无"超长需收窄"问题；上游 439 字符早已由 `patches\paper-writer\replace.json`（`expect: 1`）压到 183，收窄动作**已经做过一次** |
  > | 触发短语重叠 | 母技能引号内触发短语与 9 个 `paper-writer-*` 分片**逐个比对，重叠数全为 0**（分片 description 41–92 字符，均为中文，不含引号触发短语） | 不存在"母子抢同一触发词"的竞争面 |
  > | 后端匹配器语义 | `backend\core\skill_manager.py` 的 `SkillInfo` 读 `metadata.get("trigger", "")` 拆逗号生成 `trigger_keywords`，`matches()` 在 `not self.trigger_keywords` 时直接 `return False`；**它不读 description**。而这 10 个 skill 的 frontmatter 键实测为 `[name, description, context]`（母）/ `[name, description, generator]`（分片），**均无 `trigger` 键** | description 只影响 TRAE 自身的语义匹配，与 medAg 后端匹配器无关；改它不会改变后端行为 |
  > | 隔离机制 | 母技能 `context: fork`（见 §10.14.1），母技能正文被隔离在子会话 | 原句设想的"问分片问题却把 79999 字节母技能拉进主上下文"在该机制下不成立 |
  >
  > 结论：改动 description 既无合规必要（183 < 200），也无功能收益（零重叠、后端不读），
  > 且会白掉一层跨阶段兜底能力。按"刻意不收窄 `回复审稿`，收窄即功能退化"的同类先例
  > （见交付计划同名记录）处理——**记录判定依据，不改产品行为**。
  > 若日后 TRAE 语义匹配侧真的观测到误命中，落点仍是 `patches\paper-writer\replace.json`。
- **不改 `body_limit`、不改 `test_shard.py` 的 EXPECT 表与 `total + 8573 >= 70000` 断言、
  不刷新 `warn-baseline.json`、不给 `validate_identical` 加分片豁免。** 这些都属于
  "为了变绿而降低标准"，一律禁止。

  > **时点说明（2026-08-24 补记，不修改上面原句）：** 这条非目标写于 **8 片时期**。
  > 后续补入第 9 片 `paper-writer-guardrails` 时，`test_shard.py` 的这两项**已经改了**，
  > 因此上面这句在今天读起来与代码不符——保留原句是为了留住当时的决策原貌，
  > 下面记录真实现状与改动理由：
  >
  > | 对象 | 原句所述 | 现状（实测） | 改动理由 |
  > | --- | --- | --- | --- |
  > | `test_shard.py` EXPECT 表 | 不改 | `:30-40` 共 **9** 条，新增 `'paper-writer-guardrails': 8572` | 新增分片必须有自己的期望长度，否则第 9 片不被覆盖 |
  > | 合计覆盖断言 | `total + 8573 >= 70000` | `:67` `chk(total >= 70900, "9 片合计覆盖 %d / 71157" % total)` | 原式里的 `8573` 是「未分片残余」的估算补偿项；第 9 片落地后该残余已并入 `total`，补偿项必须去掉，否则等于重复计数 |
  >
  > **这两项改动方向是收紧而非放宽**，故不违反本条禁令的实质（禁止"为变绿而降低标准"）：
  > 阈值从等效的 `>= 61427`（`70000 - 8573`）提高到 `>= 70900`，且覆盖对象由 8 片增至 9 片。
  > 其余四项至今仍然成立：`body_limit` 未改、`warn-baseline.json` 未刷新
  > （`validate-skills.py --both` 复跑仍为 `WARN 条目数: 40`，全程未用 `--update-baseline`）、
  > `validate_identical` 未加分片豁免、未新增 `patches\paper-writer-*\`。
- **不新增 `patches\paper-writer-*\`。** 补丁目录必须对应已存在的二开层 skill
  （`derive-from-upstream.ps1` 抛 `patch: skill '{0}' 不存在于二开层` 异常，实测在 `:119`；
  `validate-skills.py` 的 `补丁 %s 必须对应一个已派生 skill` 断言 FAIL，实测在 `:211`），
  而分片目录本身就是派生物，没有需要打补丁的上游原文。

  > **订正记录（2026-08-25）：** 本条原写作「`derive-from-upstream.ps1:113-115` 抛异常、
  > `validate-skills.py:206` FAIL」，两处行号均已漂移——实测 `:113-115` 是
  > `$pFiles = 0` / `$pSkills = 0` / `if (Test-Path $PATCH) {`，`validate-skills.py:206` 是
  > `validate_patches()` 里的 `return`。这属于事实错误（非历史决策），故直接订正，
  > 并改为以错误文案/断言文案为主键、行号仅作辅助定位，避免后续再次漂移。

## Self-Review

**规格覆盖**：用户诉求两条——(a) 分片部署到 TRAE 侧目录，(b) 解决一致性校验失败。
(a) 由 Task 4/5/6 覆盖（生成 8 个二开层目录 → sync 到 TRAE）；(b) 由 Task 6 的
`validate-skills.py --both` 实测 FAIL 0 / WARN 40 覆盖，且根因分析已写明失败来自
`validate_identical()` 的单向遍历，解法是补齐镜像而非豁免。

**占位符扫描**：Task 4 的脚本为完整可运行代码，无 `TODO` / `...` / `<name>` 占位；
Task 2/3 的三段修改给出了完整替换文本；所有路径为绝对路径；所有命令可直接粘贴执行。
Task 7 的两处文档写作给出了必须包含的具体条目而非"写点说明"。

**类型与接口一致性**：`build-trae-shards.py` 通过 `importlib` 复用 `bms.extract_shard`
（入参 `(body: str, include: list[str])`，定位失败抛 `ValueError`——已 try/except）、
`bms.split_frontmatter`（返回 `(fm, body)` 二元组——已取 `[1]`）、`bms.SRC_DIR` /
`bms.TRIGGERS_FILE`（`Path`）、`bms.TRAE_SHARD_MARK`（Task 2 新增的 `str`，
被 Task 3 的 guard 与本脚本共用，单一事实来源）。frontmatter 只写
`name` / `description` / `generator`，逐条对齐 `validate_layer` 的 8 条规则：
无 BOM（`encoding='utf-8'` 不带 sig）、`yaml.safe_load` 可解析为 dict、
`name` 等于目录名、description 非空且 <200、无半角 `": "`、无裸反斜杠（描述里不含反斜杠）。
写盘用 `newline='\n'` 保证 LF。新工具是 `.py` 不是 `.ps1`，不受 `validate_tools()`
的 BOM 约定影响。

**风险点**：重跑 `derive-from-upstream.ps1` 不会删除非上游目录，但为稳妥，README §10.14
的执行顺序把 `build-trae-shards.py` 放在最前，任何时候重跑都是幂等覆盖。

---

## 实测结论与验收（2026-08-24 全部完成）

**状态：7 个 Task 全部完成，7 条验收标准全部达成，全部命令 `EXIT=0`。**

上面那条风险点已独立复核：`derive-from-upstream.ps1` 中 `Copy-Skill`（`:12-21`）只
`Remove-Item` 它自己即将重建的 `$target`；`$DST` 仅出现在 `:5 / :13 / :37 / :112`，
**无**整体删除语句 ⇒ 8 个分片目录重跑派生不会被删。但它们也不会被重建，因此
README §10.14 的标准顺序把 `build-trae-shards.py` 放在**派生之后、其余步骤之前**
（原计划写「放在最前」，实测应为「派生之后」，README 已按实测记录）。

> 补注（2026-08-24）：上面这段复核当时只做到**读代码**这一层，`derive-from-upstream.ps1`
> 本身一次都没被执行过。已于同日实跑并用全量 SHA256 回归确认，见末节
> 「上游派生链路幂等性实测」。

### 逐条验收

| # | 验收标准 | 实测结果 |
| --- | --- | --- |
| 1 | 二开层新增 8 个分片目录 | 21 → **29** 个目录，8 个 `paper-writer-*` 全部生成 |
| 2 | TRAE 部署层与二开层字节一致 | `paper-writer-draft\SKILL.md` 两侧 SHA256 均 `03CB9FCE…D68A`，`MATCH=True`；`diff-vs-upstream.ps1 -Mode deployed` 差异合计 **0** |
| 3 | `build-medag-skills.py --check` 通过 | `EXIT=0`；29 skill；触发词基数 114；最大注入 11977 / 上限 12000；分片最大 11672；正文合计 247824；超限 0 |
| 4 | medAg 侧 9 个 `.md` 零字节漂移 | 9 / 9 SHA256 与 Task 1 基线**完全一致** |
| 5 | `test_shard.py` 全绿 | `EXIT=0`；失败 **0** 项；反向对照「上限=1 时 8 片全部判超限（实际 8）」 |
| 6 | `validate-skills.py --both` FAIL 0 / WARN 40 | `EXIT=0`；**OK 676 / FAIL 0 / WARN 40**；「全部通过（40 条 WARN 均在基线内，不阻塞）」 |
| 7 | `diff-vs-upstream.ps1 -Mode deployed` 差异 0 | 差异条目合计 **0**；`-Mode local` 为 **12**（与本轮之前持平，8 片列为 `NEW … 无上游对应，纯自研 skill`） |

OK 条目数由分片前的 **580** 升至 **676**（+96），FAIL 恒为 0，WARN 恒为 40。
`sync-to-trae.ps1` dry-run「待部署 29 个，跳过 0 个」，实跑「deployed 29，skipped 0；
TRAE skills 目录当前共 **69** 个」（原 61）。

### 8 片交付体量（`build-trae-shards.py` 实测）

| 片 | 分片原文 | 交付文件 | `description` 长度 |
| --- | --- | --- | --- |
| `paper-writer-draft` | 10306 | 10720 | 54 |
| `paper-writer-polish` | 9519 | 9976 | 84 |
| `paper-writer-setup` | 9369 | 9782 | 49 |
| `paper-writer-lit` | 8424 | 8844 | 56 |
| `paper-writer-team` | 7272 | 7670 | 41 |
| `paper-writer-discovery` | 6885 | 7306 | 52 |
| `paper-writer-ref` | 5777 | 6177 | 42 |
| `paper-writer-revise` | 4886 | 5322 | 71 |

分片原文合计 **62438**，与 §10.13 表中 8 片抽取合计一致（共用同一个 `extract_shard`）。
`description` 实测 **41~84**，全部 < `DESC_LIMIT = 200` ⇒ 计划中「若超限则改
`triggers.json` 措辞」的分支**未触发**，`triggers.json` 与 `DESC_LIMIT` 均未改动。

### 红线守住情况

计划「禁止事项」逐条对照：`body_limit` 未改；`test_shard.py` 的 EXPECT 表与
`total + 8573 >= 70000` 断言未改；`warn-baseline.json` **未刷新**；`validate_identical`
**未加分片豁免**；未新增 `patches\paper-writer-*\`；母技能 `paper-writer` 的 description
未收窄；medAg 后端代码零改动。一致性校验失败是靠**补齐镜像**解决，不是靠放宽闸门。

> **时点说明（2026-08-24 补记，不修改上面原句）：** 上面这段是 **8 片验收当时**的记录，
> 在当时是准确的。补入第 9 片后，其中「`test_shard.py` 的 EXPECT 表与
> `total + 8573 >= 70000` 断言未改」这一句**已不再成立**：实测 `test_shard.py:30-40`
> 的 EXPECT 表现为 9 条（新增 `'paper-writer-guardrails': 8572`），`:67` 的断言现为
> `chk(total >= 70900, "9 片合计覆盖 %d / 71157" % total)`。原句按当时口径保留，
> 详细改动理由见上文「非目标」同名条目下的时点说明。
> 该段其余各项经复核**至今仍然成立**，未因补片而失效。

### 与计划的偏差

| 项 | 计划 | 实际 |
| --- | --- | --- |
| Task 4 代码 | 计划正文 `:165-325` 给出完整脚本 | 逐行 diff **0 处差异**，159 行 |
| `build_adapter_note` | Self-Review 列为可复用符号 | 存在但**刻意不引用**——TRAE 真有读写文件/跑脚本能力，复制该声明会让模型说谎 |
| 执行顺序 | 「`build-trae-shards.py` 放在最前」 | 修正为「`derive-from-upstream.ps1` → `build-trae-shards.py` → …」：分片正文取自二开层 `paper-writer\SKILL.md`，派生会重建它 |

### 遗留事项

1. ~~`build-trae-shards.py` 的 `ROOT = Path(r'd:\d\solo\medAg')` 为硬编码绝对路径
   （与 `build-medag-skills.py` 写法一致），不可移植。若要支持多环境，两个脚本必须
   **同时**改成基于 `__file__` 上溯，只改一个会造成两侧路径不一致。~~
   **已于 2026-08-24 结项，详见下方「硬编码路径消除」一节。** 该条对范围的判断偏小：
   动手前实测为 **7 个文件、13 处**机器相关字面量，且包含本条未提及的第二类路径
   （`c:\Users\Administrator\.trae-cn\skills`，属用户 profile 而非仓库根）。
2. ~~原被阻塞的诉求「帮我起草正文，验证 TRAE 会话中是否只加载 `paper-writer-draft`」
   现在结构上已可执行（8 个分片已在 TRAE 注册目录内），但需要一次真实 TRAE 会话，
   不能靠脚本自证。~~
   **已完成（2026-08-24，见下节「真实会话触发验证」）。** 该条原文写「8 个分片」，
   补片后为 **9 个**；实际执行的验证对象是第 9 片 `paper-writer-guardrails`，
   因为它才是 `context: fork` 隔离问题的正面标的。
3. 文档债已清：README §四 标题由「四个工具脚本」更正为「七个工具脚本」；`:78` 那句
   「此脚本会覆盖 `skill_dev\skills\` 全部内容」已按实测收窄为「覆盖那 21 个上游目录」。
   **本条的「七个」是写下这行时的时点值，此后已两次变化。**
   第一次（2026-08-24 复点）：`tools\` 增至 **9** 个文件——新增的 `medag-paths.ps1` 与
   `medag_paths.py` 是上面遗留事项 1「硬编码路径消除」的产物，即本节三条遗留事项之间
   存在相互影响：清理路径债的动作本身又让这条文档债重新失准。README `:55` 的标题当时
   已随之改为「九个工具脚本」。
   第二次（2026-08-25 复点）：`tools\` 增至 **10** 个文件——新增 `assert-premises.py`
   （前提清单断言脚本，见末节「本结论依赖的前提」）。README `:55` 已随之改为「十个
   工具脚本」。三次计数（7→9→10）各对应一个真实时点。

---

## 真实会话触发验证（2026-08-24，遗留事项 2 的结项证据）

补第 9 片 `paper-writer-guardrails` 的立项理由，在此之前一直停在推理层面：母技能
`paper-writer` 带 `context: fork`，正文被隔离在子会话，主会话取不到诚信护栏。本节记录
一次**真实 TRAE 会话**的实测，把它从推理变成实测。

### 归因链（为什么「看到内容」能算作「第 9 片触发」）

难点不是观察到护栏文字，而是证明它来自第 9 片、而非母技能。验证前先固定三个条件：

| 条件 | 实测结果 | 取证方式 |
| --- | --- | --- |
| 母技能被 fork 隔离 | `paper-writer\SKILL.md:4` 为 `context: fork`，全目录**仅此一处** | grep `^context:` 扫 TRAE 侧全部 `paper-writer*/SKILL.md` |
| 9 个分片均不带 `context` | 9 片 frontmatter 只有 `name:` + `generator:`；本片探针实测 `含 context = False` | 同上 + `split_frontmatter` 复核 |
| 锚点串可唯一归因 | 各锚点仅出现在「本片 + 母技能」**2 个文件** | 3 次独立 grep 计数，结果均为 2 |

三条同时成立 ⇒ 母技能内容进不了主会话，故锚点若出现在主会话，**只能来自第 9 片**。

### 会话内实测

在主会话直接调用 `paper-writer-guardrails`，返回正文中四个锚点各命中 1 次：

| 锚点 | 命中次数 | 所属章节 | 证明了什么 |
| --- | --- | --- | --- |
| `Write Case Presentation without user-provided clinical details` | 1 | What AI Should NOT Do | 不可编造红线到位 |
| `AI must never originate a data point` | 1 | 人类主权闸（IDEA / DATA） | 主权闸到位 |
| `IMRAD形式は英語論文と同じ（Case Reportは例外: CARE形式）` | 1 | Japanese Papers | 日语支持到位 |
| `論文の書き方ガイドが別途ある場合は参照のこと` | 1 | 正文**末行** | **尾部未被截断** |

末行命中是完整性的关键证据。对照母技能的处境：71157 字符只内联到 8286（11.6%），
护栏根本不在被保留的那一段里（详见 README §10.14.5）。

### 部署件一致性与溢出检查

| 项 | 实测结果 |
| --- | --- |
| TRAE 部署件 vs `skill_dev` 源分片 | **逐字节一致**（`True`） |
| 部署件全长 / 正文长 / 正文行数 | 9056 / 8868 / 179 |
| 5 节 `extract_shard` 合并长度 | **8572**，与 `test_shard.py` 的 `EXPECT` 基准吻合 |
| 是否夹带母技能其他阶段章节 | grep `Phase 0/1/2/3` → **无匹配**，无溢出 |

### 一处必须交代的差异：末尾空行

初测 `extract_shard(...) in 部署件正文` 返回 **`False`**，逐节拆查后定位：

| 章节 | 抽取长度 | 整段命中部署件 |
| --- | --- | --- |
| `L2:Overview` | 2592 | `True` |
| `L2:Section-Specific AI Guidelines` | 1042 | `True` |
| `L2:Status Tracking` | 3081 | `True` |
| `L2:Resuming a Project` | 1536 | `True` |
| `L2:Language Support` | 317 | **`False`** |

`L2:Language Support` 的抽取结果比部署件多出**恰好 1 行**，该行是一个**空字符串**。
根因在 `build-trae-shards.py:100`：

```python
out_text = '\n'.join(lines).rstrip() + '\n'
```

写盘时刻意做行尾规范化——剥掉尾部空行再补单个 `\n`。改用 `got.rstrip() in t_body`
复测即为 **`True`**，**内容零丢失**。这是既定格式约定，非缺陷，不修改。

### 结论

第 9 片在真实会话中成功触发，5 个具名章节完整进入主会话上下文，无截断、无溢出、
与源分片逐字节一致。遗留事项 2 结项。三个只读探针
（`verify_live.py` / `verify_diff.py` / `verify_tail.py`）已用后删除，未落在工作区。

---

## 硬编码路径消除（2026-08-24，遗留事项 1 的结项记录）

### 实测范围

动手前先重新测量，未沿用遗留事项 1 的描述。实测 **7 个文件、13 处**机器相关字面量，
分属两类：

| 类别 | 字面量 | 处数 |
| --- | --- | --- |
| 仓库根 | `d:\d\solo\medAg`（含 `\skill_dev` 后缀形式） | 10 |
| 用户 profile | `c:\Users\Administrator\.trae-cn\skills` | 3 |

第二类是遗留事项 1 完全没提到的，若只按原描述改「两个脚本」，`sync-to-trae.ps1` 与
`diff-vs-upstream.ps1` 里的 TRAE 目录仍然锁死在单一用户名上。

### 方案：自动推导 + 可选覆盖

未采用「config.json 里填绝对路径」——那只是把 13 处硬编码收敛成 1 处，换机器仍需手改。
实际方案是三层回退，**换机器零配置**：

| 优先级 | 来源 | 用途 |
| --- | --- | --- |
| 1 | 环境变量 `MEDAG_ROOT` / `MEDAG_TRAE_SKILLS` | 临时覆盖，不落盘 |
| 2 | `skill_dev\medag\config.json` 中的非空字段 | 目录布局特殊时手工指定 |
| 3 | 自动推导 | 默认路径，无需任何配置 |

推导依据经实测确认成立：7 个脚本全部位于 `<repo_root>\skill_dev\tools\`，故仓库根 =
脚本自身位置上溯两级；`%USERPROFILE%\.trae-cn\skills` 实测存在，等于原硬编码值。
`config.json` 两个字段留空即表示走推导；空串与纯空白都视为「未设置」。
> **「7 个」是写下这行时的时点值**（2026-08-25 复点：`tools\` 现 10 个文件）。
> 推导依据只要求「全部脚本同放 `tools\`」这一事实成立，具体计数不影响结论。
>
> **撤回一句错误断言**（2026-08-25 自查）：本处原先还写着「`validate_tools()` 守着
> 这条约定，新脚本放别处会直接报错」——**读实现后确认不成立**。
> `validate-skills.py:264-276` 的 `validate_tools()` 只做两件事：断言 `.ps1` 至少 1 个、
> 断言每个 `.ps1` 带 BOM。全文搜 `.py` 位置校验为零命中，即它**根本不检查 `.py` 放在哪里**，
> 新增的 `assert-premises.py` 也从未进入它的视野。该错误断言的来源是
> `medag_paths.py:14-15` docstring 那句「该约定由 `validate_tools()` 守着」——
> 那句 docstring 本身就不准确，我转述时又放大了一次（该处已一并加注，见 §10.15 约束 3 附注）。
> 于是暴露出真问题：**这条作为全部路径推导地基的约定，此前实际无人守。**
> 已补 `assert-premises.py` 的 **P13** 断言（检查 `skill_dev\` 顶层与 `medag\` 下无 `.py`/`.ps1`
> 散落、`tools\` 内无异物；刻意排除 `skills\` 与 `upstream\`——那里的 `.py` 是上游 skill
> 自带资源，实测 `skills\` 下 11 个，不属工具层）。上句原文按「历史陈述只标注不改写」
> 之外的另一条原则处理：**它不是时点记录，而是事实错误，故直接撤回而非保留加注。**

新增两个同源同规则的解析模块：`tools\medag_paths.py`（Python，暴露 `ROOT`/`SRC_DIR`/
`TRIGGERS_FILE`/`OUT_DIR`/`TRAE_SKILLS` 等）与 `tools\medag-paths.ps1`（PowerShell，
暴露 `$MedagRoot`/`$MedagSkillDev`/`$MedagTrae`）。配置文件缺失或损坏时静默降级到
推导，不抛异常——推导本身就是可用默认值，不该为一个可选文件让全部脚本挂掉。

### 四个改动中避开的坑（第 4 条是实测才暴露的真实缺陷）

1. **`$ROOT` 语义**：三个 `.ps1` 里的 `$ROOT` 指的是 `skill_dev` 层（它派生出 `$UP`
   `$SRC` `$DST` `$PATCH`），不是仓库根。若直接映射成 `$MedagRoot`，四个下游路径全错。
   故模块把 `$MedagSkillDev` 与 `$MedagRoot` 分开暴露，并在头注释里写明这一点。
2. **`validate-skills.py` 的类型契约**：该文件只 import `io/json/os/re/sys`，**没有
   `pathlib`**，五个路径常量全部经 `os.path.join` / `os.listdir` / `open()` 消费。故
   `medag_paths` 提供 `s()` 把 `Path` 转 `str`，调用方类型假设零改动。
3. **`.ps1` 的 BOM 约定**：`validate_tools()` 要求 `tools\` 下每个 `.ps1` 均为 UTF-8
   带 BOM（PowerShell 5 否则按 ANSI 解析）。新增的 `medag-paths.ps1` 写入时即带 BOM，
   否则闸门直接 FAIL。
4. **`Join-Path` 会校验驱动器，失败时返回空值**：前三条是改动前预判到的，这一条不是——
   它是在实测「可覆盖」这一层是否真的生效时才暴露的。把 `MEDAG_ROOT` 设成 `X:\fake\root`
   后，`medag-paths.ps1` 抛 `Join-Path : Cannot find drive`，且 `$MedagSkillDev` 被留成
   **空字符串**（实测输出 `PS  X:\fake\root |  | X:\fake\trae`，中间为空），空值会一路带到
   `$UP`/`$SRC`/`$DST`/`$PATCH`，比当场报错难查得多。修法：先 `Test-Path -LiteralPath`
   校验并 `throw` 可操作的错误信息，再改用 `[IO.Path]::Combine` 做纯字符串拼接。
   注意默认路径永远走不到这个分支（`D:` 存在），**只有显式覆盖到坏盘符才触发**，所以不实测
   覆盖链就发现不了。

   同一次实测还暴露了两侧的**行为不对称**：同样的坏覆盖值，Python 侧的 `Path()` 不做存在性
   校验，静默接受并输出 `PY  X:\fake\root | X:\fake\root\skill_dev\skills | X:\fake\trae`。
   模块头声称「同源同规则」，故给 `medag_paths.py` 也补了校验——但**只校验被覆盖过的
   `ROOT`**（`ROOT != Path(_DERIVED_ROOT)`），推导值来自文件自身位置必然存在，无需校验。
   修后两侧一致：PS 抛 `仓库根不存在: X:\fake\root（来源：…）`，Python 抛同文案的
   `RuntimeError`。

### 验收（全部实跑，与改动前基线逐项比对）

> 下表在修完第 4 条坑之后**重跑过一遍**，数字未变——即该修复未影响任何既有产物。
> 另有优先级链的双向实测：默认态得 `D:\d\solo\medAg` / `…\skill_dev` /
> `C:\Users\Administrator\.trae-cn\skills`（三者 `Test-Path` 均 True）；坏覆盖态两侧
> 均按预期报错；临时环境变量已清理（`cleared: False False`）。

| 检查 | 结果 | 与基线 |
| --- | --- | --- |
| `Grep` 机器相关字面量 | `tools\` 下 0 处 | 由 13 处降为 0 |
| `test_shard.py` | 失败 0 项；9 片合计 71010 / 71157 | 一致 |
| `build-trae-shards.py --check` | 9 片；合计 71010；全部检查通过 | 一致 |
| `build-medag-skills.py --check` | 30 skill；最大 11977（上限 12000）；超限 0 | 一致 |
| `diff-vs-upstream.ps1 -Mode deployed` | 差异条目合计 0 | 一致 |
| `diff-vs-upstream.ps1 -Mode local` | 9 NEW；合计 12 | 一致 |
| `validate-skills.py --both` | OK 689 / FAIL 0 / WARN 40 | OK 688 → 689 |

OK 条目数 +1 的唯一来源：工具层 `.ps1` 数由 3 增至 4（新增 `medag-paths.ps1`），BOM
校验多出一条。FAIL 与 WARN 均未变动，基线文件未刷新，未使用 `--update-baseline`。

---

## 上游派生链路幂等性实测（2026-08-24）

### 为什么要单独测这一条

`derive-from-upstream.ps1` 是上游升级的唯一入口，功能早已写完，但截至本节之前
**它一次都没有被真正执行过**。此前所有关于它的判断（含 `:464-468` 的风险复核）都只
建立在读代码上。这条空白与其余「主动不做」的空白性质不同：它不是范围外，而是
已实现却未验证。

它也不提供 `-WhatIf` / `-DryRun` 开关（脚本无 `param` 块，不接受任何参数），而
`Copy-Skill`（`:17-26`）会先 `Remove-Item $target -Recurse -Force`（`:19`）再重建。
因此「干跑」只能定义为**真跑 + 外部留底 + 哈希回归**，不存在无副作用的预演。

### 爆炸半径：先量化再动手

动手前先数清脚本会删掉哪些目录，而不是笼统认为「会覆盖整个 `skills\`」：

| 来源 | 位置 | 目录数 |
| --- | --- | --- |
| 硬编码 strategist / composer | `:32` / `:36` | 2 |
| 遍历 `upstream\thunphan-paper-pilot\.claude\skills` | `:58` | 18 |
| `paper-writer-skill` → `paper-writer` | `:64` | 1 |
| **合计（即脚本自报的 `derived-count`）** | | **21** |

`skills\` 实有 **30** 个目录，差出的 **9** 个正是自研分片，`diff-vs-upstream.ps1
-Mode local` 将它们标为 `NEW（无上游对应，纯自研 skill）`，`Copy-Skill` 不会点到它们。
且这 9 个可由 `build-medag-skills.py` / `build-trae-shards.py` 重造。**结论：可逆。**

> 口径更正：此前我曾表述为「重跑派生会动到当前已验证通过的交付状态」。该说法偏保守，
> 实测不成立——21 个被重建的目录全部是上游镜像，由脚本自身完整重造。

### 留底与判据

只比对文件数不足以证明内容未变，故改用**全量 SHA256 清单**（`SHA256  <相对路径>`，
`Sort-Object` 后落盘）：

| 环节 | 产物 | 实测 |
| --- | --- | --- |
| 派生前基线 | `pre-manifest.txt` | 135 文件 / 30 目录，清单 135 行 |
| 复制留底 | `skills-backup\` | 135 文件 / 30 目录 |
| **校验留底自身可信** | `backup-manifest.txt` + `Compare-Object` | 留底与原目录逐文件哈希全同 |
| 派生后 | `post-manifest.txt` | 135 文件 / 30 目录 |

留底本身也要验证——`Copy-Item` 成功不等于副本可信，否则一旦需要回滚才发现留底有缺。

### 执行结果

| 判据 | 期望 | 实测 | 判定 |
| --- | --- | --- | --- |
| `derived-count` | 21（读代码推算） | **21** | 与推算一致，互为交叉验证 |
| `throw` / 错误行扫描 | 0 | `no throw / no error line` | 通过 |
| 脚本退出码 | 0 | **0** | 通过 |
| `pre` vs `post` 全量哈希 | 无差异 | **135 个文件逐一 SHA256 全同** | **幂等** |
| `diff-vs-upstream.ps1 -Mode local` | 差异 12 | **12**，`EXIT=0` | 复现基线 |
| `validate-skills.py --both` | OK 689 / FAIL 0 / WARN 40 | **689 / 0 / 40**，`EXIT=0` | 复现基线 |
| `skills\` 目录数 | 30 | **30** | 9 个自研分片未被触碰 |
| `medag\` / `patches\` 存活 | 3 文件 / 4 目录 | **3 / 4** | 重建不波及这两层 |

三项适配全部生效：`fstring-fix: applied`、`path-rewrite: 47`、`trae-note: applied`；
补丁重放 `patch-skills: 4  patch-replace: 4  patch-files: 0`（4 个补丁目录只含 replace
类改动，无 `files\**`）。

### 结论

**在上游未发生变更的前提下，上游派生链路整体幂等。** 21 个镜像目录被删除后重建、
47 处路径重写、f-string 修复、trae-note 注入、4 条补丁 replace 全部重放，最终 135 个
文件逐一 SHA256 与执行前一字不差。该链路的状态由「代码写完但从未执行」变为
「已实跑且可重复」，三道闸门全部复现基线，**无需从留底还原**。

留底目录与三份 manifest 已删除（四项 `Test-Path` 均为 `False`），临时区无残留。

### 本次仍未覆盖的部分

脚本内 **7 处** `throw`（`:53` fstring-fix PATTERN NOT FOUND、`:72` 路径重写目标文件
缺失 `missing $f`、`:103` trae-note ANCHOR NOT FOUND、`:119` 补丁 skill 不存在、`:129`
目标文件不存在、`:138` find 未命中且 replace 也不存在、`:141` 命中数不符）是**上游文本
变更时的报错护栏**，设计上为 throw-not-skip。本次上游未变，这些分支触发不到，仍属
未验证。它们只能由一次真实的上游升级来覆盖，无法也不应人为制造。因此本节的幂等结论
**限定在「上游未变」这一前提内**，不可外推为「上游变更后重跑也安全」。

> 口径更正：本节初稿写「6 处 `throw`」，落盘后用 `Grep` 复点为 **7 处**——遗漏的是
> `:72`，它守的是适配 2 的两个目标文件（`SKILL.md`、`references\hook-compatibility.md`）
> 是否存在。数目已按实测改正。

## 本结论依赖的前提（2026-08-25 建立）

**为什么要有这一节。** 交付计划 §七 已就此立过规矩，起因是那份文档里出现了一对「原结论 +
推翻标注」——推理本身没错，错的是它依赖的前提被另一份文档记录的动作悄悄消解，而当时没有
任何东西提示要回头改它。本文档的暴露面更大：它引用了 5 个脚本的具体行号、5 组目录计数、
4 处外部常量（`body_limit` / `DESC_LIMIT` / `SKILLS_DIR` / WARN 基线条数），其中任何一项被
改动，相应结论就从「实测事实」退化为「时点记录」，而文档自身不会报警。本节把这些前提显式
列出，使复点成为一个可执行动作而非考古。

**读法**：本节只登记前提与复算方式，**不重述结论**（否则会形成两份各自漂移的副本）。任一
前提被观测为「已变」，对应结论即降级为时点记录，须按既有范式就地加标注而非改写原句。

| # | 前提 | 当前真值来源（可复算） | 2026-08-25 复点 | 若变则失效的结论 |
| --- | --- | --- | --- | --- |
| P1 | 上游三个基线目录未发生变更 | `skill_dev\upstream\` 下各目录内容；`diff-vs-upstream.ps1` | 本次未变（幂等实测即在此前提下完成） | 「上游派生链路整体幂等」全节结论、135 文件 SHA256 一致、三道闸门复现基线——该结论**已在正文明确限定于此前提内** |
| P2 | 派生镜像为 **21** 个目录 | `derive-from-upstream.ps1`：`:32`/`:36` 两个显式 `Copy-Skill` + `:58-59` 遍历 pilot（实测 **18** 个）+ `:64` 母技能 = 2+18+1 | 实测仍为 21（pilot 18 / patches 4） | 幂等实测节「21 个镜像目录被删除后重建」、爆炸半径评估、留底目录规模判断 |
| P3 | `Copy-Skill` 的删除范围只限自己即将重建的 `$target` | `derive-from-upstream.ps1`：`:17` 函数定义、`:18` `$target = Join-Path $DST $name`、`:19` `Remove-Item $target`；`$DST` 定义于 `:10` | 未变。`Remove-Item` 全文仅 `:19`（自建目标）与 `:24`（`.github` 清理）两处 | §「实测结论与验收」旧复核第 1 条（`-Force` 删除不会波及手写内容）、以及据此判定「无需从留底还原」 |
| P4 | 分片 `description` 长度上限 `DESC_LIMIT = 200` | `build-trae-shards.py:42`，检查在 `:75-76` | 未变，仍为 200 | §「与计划的偏差」中「实测 41~84 全部 < 200，故『超限则改 triggers.json 措辞』分支未触发」 |
| P5 | 分片正文末尾空行被刻意剥除（既定格式约定，非缺陷） | `build-trae-shards.py:106` `out_text = '\n'.join(lines).rstrip() + '\n'` | 行为未变；行号**已漂移**，见 D1 | §「一处必须交代的差异：末尾空行」整节的定性——若该行改为保留尾部空行，则「差异属约定」的解释不再成立，须重新判定为缺陷 |
| P6 | 注入上限 `body_limit = 12000` 未被放宽 | `skill_dev\medag\triggers.json:12` | 实测 **12000**，未改 | §「红线守住情况」第 1 条、以及一切「超限 0 / 尚有余量」的判断 |
| P7 | `test_shard.py` 的 EXPECT 表与合计断言未被下调 | `test_shard.py`：EXPECT 表内 `'paper-writer-guardrails': 8572`（`:45`）、合计断言 `chk(total >= 70900, ...)`（`:73`） | 表与断言均在且为**上调后**的值；文档旧引用的行号与断言式**已漂移**，见 D2 | §「红线守住情况」第 2 条（未通过下调期望值换绿） |
| P8 | WARN 基线 40 条未被刷新 | `warn-baseline.json` 的 `accepted_warnings` 数组长度（顶层为 `note`/`source`/`accepted_warnings` 三键，非裸数组） | 实测 **40**，未刷新 | §「红线守住情况」第 3 条，以及 OK 580→676 对比中「WARN 持平未上升」的可比性 |
| P9 | `validate_identical` 未对分片开豁免 | `validate-skills.py:244` `def validate_identical(only=None):` | 函数在，无分片特例分支 | §「部署件一致性与溢出检查」全节（逐字节一致是真校验而非跳过）、`-Mode deployed` 差异 0 |
| P10 | medAg 后端对分片零感知、零改动 | `backend\core\skill_manager.py` 内 `shard`/`paper-writer`/`分片` 检索**零命中**；加载目录常量 `:28` `SKILLS_DIR = BASE_DIR / "data" / "skills"` | 实测零命中，常量未变 | §「红线守住情况」最后一条（后端零改动）、以及「两层是不同运行时、目录常量各自独立」这一整个架构判断 |
| P11 | TRAE 侧 skills 目录规模作为部署后置检查的基数 | `C:\Users\Administrator\.trae-cn\skills` 目录数 | **已变**：实测 **70**，正文记 69，见 D3 | §「8 片交付体量」中 `sync-to-trae.ps1` 实跑输出「TRAE skills 目录当前共 69 个」这一条事实陈述 |
| P12 | `skill_dev\skills` 目录数作为 `--check` 覆盖基数 | `skill_dev\skills` 目录数 | **已变**：实测 **30**（含 9 个 `paper-writer-*`），正文记 29，见 D4 | §「逐条验收」中「21 → 29 个目录」与「`--check` 29 skill」两处计数 |
| P13 | 工具层脚本全部同放 `tools\`（路径推导的地基） | `skill_dev\` 顶层与 `skill_dev\medag\` 下无 `.py`/`.ps1` 散落；`tools\` 内无非 `.py`/`.ps1` 异物。**刻意排除 `skills\` 与 `upstream\`**——那里的 `.py`（实测 `skills\` 下 11 个）是上游 skill 自带资源，不属工具层 | 实测无散落、无异物 | §「三层回退」中「仓库根 = 脚本自身位置上溯两级」这一推导，即**全部路径解析的地基**。本条 2026-08-25 补入：此前文档声称它由 `validate_tools()` 守着，实测不成立（见本节上方撤回说明），这条地基约定实际无人守 |

**已观测到的前提漂移（D 系列）**

- **D1（P5 行号漂移）**：`out_text = '\n'.join(lines).rstrip() + '\n'` 现位于
  `build-trae-shards.py:106`，本文档 §「一处必须交代的差异」记为 `:100`。**代码行为未变，
  只是行号后移了 6 行**，成因是硬编码路径消除时在文件头部插入了路径推导代码（`:28-32`
  的 `sys.path.insert` 与 `import medag_paths as _P`）。结论不受影响，但按 `:100` 去查会
  落在别处。
- **D2（P7 引用漂移）**：本文档「时点说明」段写「`test_shard.py:30-40` 的 EXPECT 表」与
  「`:67` 的断言」，实测 EXPECT 表内目标行在 **`:45`**、断言在 **`:73`**；断言式也已由
  `total + 8573 >= 70000` 改为 `chk(total >= 70900, ...)`。两处均因补入第 9 片而变动。原句
  作为**补片前的时点记录**保留。
- **D3（P11 已变）**：TRAE 侧现 **70** 个目录（正文记 69，更早原始基线为 61）。这不是笔误
  ——61→69 是 8 片首次部署，69→70 是事后补入第 9 片 `paper-writer-guardrails`。三个数字各
  对应一个真实时点，任何一个都不该被改成另一个。
- **D4（P12 已变）**：`skill_dev\skills` 现 **30** 个目录 = 21 个派生镜像 + 9 个
  `paper-writer-*` 分片。正文记 29 个（21 + 8），差额同为第 9 片。因此 `--check` 的
  「29 skill」、触发词基数 114、正文合计 247824 等一并为**补片前时点值**。

**本节校对时发现的一处内部口径不一致**（登记不改）：§「实测结论与验收」旧复核把
`Copy-Skill` 记作「`:12-21`」、`Remove-Item` 未标行号，而幂等实测末节记作「`:17-26`」、
`Remove-Item` 在 `:19`。经 `Grep` 复点，**末节的记法正确**：函数定义在 `:17`，`$target`
赋值 `:18`，`Remove-Item $target` 在 `:19`。旧复核的 `:12-21` 偏移了 5 行，推测是当时凭
就近印象写下、未逐行核对。两处结论一致（删除范围只限自建目标），仅行号口径有差，故只在
此登记，不改动任何原句。

**P3 的 Remove-Item 计数 errata**（断言脚本首次跑出，2026-08-25）：P3 行写「`Remove-Item`
全文仅 `:19` 与 `:24` 两处」，实测 **3** 处。第三处在 `:66`——`Remove-Item (Join-Path $pw
'.github')`，位于 `Copy-Skill` 函数之外，是对母技能 `paper-writer` 目录的 `.github` 清理。
此外 `:24` 的括注写「`.github` 清理」也有误：`:23` 明确 `$g = Join-Path $target '.git'`，
该行删的是 `.git` 而非 `.github`。前提本身（`Copy-Skill` 函数内只删自建目标）不受影响——
`:66` 在函数外。原句不改，断言脚本期望值已据实测修正为 3。

**这一节能做到什么、不能做到什么。** 它把「前提失效只能靠人工撞见」变成「前提失效可以
被复算」——上表每行的「真值来源」列都是一条可直接执行的检索或计数命令。**闭环脚本已
建立**：`tools\assert-premises.py` 把 28 条声明（部署前提 13 + 交付前提 7 + README 声明 8）
变成可执行断言，偏离文档声明值即报错退出（码 1；参数错误为码 2）。脚本首次跑即发现 P3 的
计数 errata（上条），验证了机制有效性；随后补入的 P13 又暴露出「工具脚本同放 `tools\`」这条
地基约定**此前实际无人守**（原以为由 `validate_tools()` 守着，实测不成立）。第三组 `R1–R8`
把 `skill_dev\README.md` 自身的计数、章节交叉引用、闸门数字与断言总条数也纳入同一机制，
其中「README 声明的断言总条数 = 脚本三个列表长度之和」这条形成自指锁扣：此后增删任何
断言而不同步文档即 FAIL（详见 README §10.16）。可见它不只防漂移，还能反向暴露文档里的
虚假保护机制声明。当前终态 **26 PASS / 0 FAIL / 1 SKIP / 1 MANUAL / exit 0**。
脚本的局限是：P1（上游未变）无法静态断言，只检查必要条件并标 MANUAL；已消解的
前提（交付 P5）标 SKIP 不做断言。需要有人主动跑脚本才能触发检查。
支持 `--deploy` / `--delivery` / `--readme` 分组开关（可叠加），不带参数则跑全部三组。

**维护约定**：新增结论时，若它依赖某个脚本行号、外部常量、目录计数或工具行为，应在上表
登记一行，并在 `assert-premises.py` 增加对应断言函数。**本表只增不删**——前提失效后保留
该行并在 D 系列记录漂移，理由与正文各处标注一致：判断的演进过程本身是审计材料。行号类
前提尤其易腐，凡改动过 `tools\` 下任一脚本，应顺手跑一次 `python assert-premises.py`
复点 P3/P4/P5/P7/P9 五行。

