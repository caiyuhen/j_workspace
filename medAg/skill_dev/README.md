# skill_dev — 学术论文 skill 二次开发工作区

本目录用于对三个上游学术论文 skill 仓库做**二次开发**：上游只读、本地可改、脚本部署。
禁止直接编辑 TRAE 运行目录 `c:\Users\Administrator\.trae-cn\skills\`，那里只是部署目标。

## 一、三层结构

| 层 | 路径 | 性质 | 说明 |
| --- | --- | --- | --- |
| 上游层 | `skill_dev\upstream\` | **只读** | 三个仓库的 shallow clone，仅作升级/对比基线 |
| 二开层 | `skill_dev\skills\` | **生成物（可临时试改）** | 21 个 skill 的派生副本，已剥离 `.git`；每次派生会被整体重建 |
| 补丁层 | `skill_dev\patches\` | **可编辑（自定义改动的真源）** | 以数据形式保存的自定义扩展，每次派生自动重放，因此能跨上游升级存活 |
| medAg 适配层 | `skill_dev\medag\` | **可编辑（触发词的真源）** | `triggers.json`：为 medAg 补 `trigger` 字段与正文长度上限；`derive-from-upstream.ps1` 不会重建它，详见 §十 |
| 工具层 | `skill_dev\tools\` | 脚本 | 派生、部署、diff 三个 PowerShell 脚本 + 合规校验 `validate-skills.py` + medAg 派生 `build-medag-skills.py` |
| 部署目标（TRAE） | `c:\Users\Administrator\.trae-cn\skills\` | **生成物** | 由 `sync-to-trae.ps1` 覆盖写入，不要手改 |
| 部署目标（medAg） | `d:\d\solo\medAg\data\skills\` | **生成物（与原生混放）** | 由 `build-medag-skills.py` 写入 21 个扁平 `.md`，与 8 个原生 skill 同目录，靠 `source: skill_dev` 区分 |

## 二、上游仓库与锁定版本

| 上游目录 | 仓库 | 锁定 commit | 日期 | 产出 skill |
| --- | --- | --- | --- | --- |
| `upstream\academic-paper-skills` | `lishix520/academic-paper-skills` | `c325557` | 2026-01-04 | 2 个：`academic-paper-strategist`、`academic-paper-composer` |
| `upstream\thunphan-paper-pilot` | `ThuanPne/thunphan-paper-pilot` | `539b7ee` | 2026-06-21 | 18 个：`paper-explore` / `paper-plan` / `paper-cite` / `paper-review` / `paper-teach-*`(7) / `paper-write-*`(7) |
| `upstream\paper-writer-skill` | `kgraph57/paper-writer-skill` | `51031eb` | 2026-08-12 | 1 个：`paper-writer` |

合计 **21 个 skill**。

结构差异需注意：
- `academic-paper-skills` 的 `examples\`（2 个示例论文）和根目录 `LICENSE`（**不是 `LICENSE.txt`**）是两个 skill 共享的，派生时分别复制进各自目录并重命名为 `LICENSE.txt`。
- Paper Pilot 的 18 个 skill 位于 `.claude\skills\` 下，仓库里另有 `bin`、`src`、`paper`、`skills.zip`，均不参与派生。
- `paper-writer-skill` 的仓库根就是 skill 根（`SKILL.md` 在根目录），派生时删掉 `.github\`。

## 三、三处本地适配（每次派生自动重新应用）

`derive-from-upstream.ps1` 会自动施加以下三项改写；若上游把对应文本改掉了，脚本会 `throw` 而不是静默跳过，提醒人工介入。

1. **`academic-paper-strategist\scripts\gap_analysis.py` f-string 修复**（上游缺陷）
   上游写法用了 f-string 内嵌同类型引号，属 PEP 701，仅 Python 3.12+ 合法；本机是 3.10.11，会直接 SyntaxError。
   ```python
   # 上游（3.12+ only）
   print(f"Status: {"✓ VALID" if validation['valid'] else "⚠ INVALID"}")
   # 修复后
   print(f"Status: {'✓ VALID' if validation['valid'] else '⚠ INVALID'}")
   ```

2. **`paper-writer` 的 47 处绝对路径改写**
   上游把自带资源写成 `~/.claude/skills/paper-writer/references/xxx.md`，在 TRAE 下不存在该路径。
   统一去掉前缀改为相对路径（`SKILL.md` 45 处 + `references\hook-compatibility.md` 2 处）。

3. **`paper-writer\SKILL.md` 插入 TRAE 环境适配说明**
   Team Mode 表格里的 8 行 `~/.claude/agents/*.md` 是 Claude Code 的 subagent 定义文件，本机没有，但它们是**说明性引用**（描述职责分工），不能删。
   因此在表格后追加一段说明，指引在 TRAE 下改用通用子代理（Task 工具）+ 表格「役割」列作为任务提示。
   改写后 `SKILL.md` 中 `~/.claude/agents/` 共 **11 处** = 表格 8 + 适配说明 2 + 正文第 1634 行 1。

## 四、十一个工具脚本

`skill_dev\tools\` 现有 11 个文件：4 个 `.ps1`（`derive-from-upstream` / `sync-to-trae` / `diff-vs-upstream` 见本节，`medag-paths` 见 §10.15）与 7 个 `.py`（`validate-skills` 见本节，`build-medag-skills` 见 §十，`test_shard` 见 §10.13，`build-trae-shards` 见 §10.14，`medag_paths` 见 §10.15，`assert-premises` 见 §10.16，`throw-probe` 见 §10.17）。
其中 `medag-paths.ps1` 与 `medag_paths.py` 是被 dot-source / import 的**路径解析模块**，不单独执行；`assert-premises.py` 是前提清单的断言脚本，偏离文档声明值即报错退出；`throw-probe.py` 是派生脚本失败分支的负向探针，在隔离沙箱内逐条构造破坏并核对报错行为。

`.ps1` 脚本必须以 **UTF-8 带 BOM** 保存。PowerShell 5 读取无 BOM 的 UTF-8 `.ps1` 会按 ANSI 解析，中文/日文字面量变乱码并导致 parser error。
反之，脚本**写出**的 skill 内容文件一律用无 BOM UTF-8（`New-Object System.Text.UTF8Encoding($false)`）。`validate-skills.py` 会把这两条编码约定都作为断言校验。

### 1. `derive-from-upstream.ps1` — 上游 → 二开层

```powershell
powershell -File 'd:\d\solo\medAg\skill_dev\tools\derive-from-upstream.ps1'
```

幂等：整目录重建，再自动施加三处上游适配，最后重放补丁层。预期输出：

```
fstring-fix: applied
path-rewrite: 47
trae-note: applied
derived-count: 21
patch-skills: 4  patch-replace: 4  patch-files: 0
```

**此脚本会覆盖 `skill_dev\skills\` 里那 21 个上游目录的全部内容。** 所以自定义改动**不要**直接改二开层，要写成补丁（见第五节），否则下次派生就丢了。
准确范围：`Copy-Skill`（`:12-21`）只 `Remove-Item` 它自己即将重建的那个 `$target`，脚本内 `$DST` 仅出现在 `:5 / :13 / :37 / :112`，**没有**对 `$DST` 整体删除的语句——所以 §10.14 的 9 个 `paper-writer-*` 分片目录（非上游派生物）重跑派生不会被删。但它们也不会被重建，因此标准顺序仍把 `build-trae-shards.py` 放在派生之后（见 §10.14）。

> **行号已漂移（2026-08-25 复点）：上句五个行号均需 +5。** 实测 `Copy-Skill` 函数体为 **`:17-26`**（`function` 在 `:17`，闭合 `}` 在 `:26`），`$DST` 出现在 **`:10 / :18 / :42 / :117`**。
> 成因是后来在脚本头部插入内容，五处整齐后移 5 行；同源漂移也命中部署计划 `:464-465`，已登记在该文档末章「本节校对时发现的一处内部口径不一致」段（`:857-861`）——注意是登记在那里，**不在 D1–D4 系列内**。
> **结论本身不受影响**：`Remove-Item` 仍只作用于 `$target`，仍无对 `$DST` 的整体删除语句，`$DST` 仍是 4 处。按「历史陈述只标注不改写」原则原句保留——它是写下时的真实时点值，且被计数结论引用。

### 2. `sync-to-trae.ps1` — 二开层 → TRAE 运行目录

```powershell
# 预览全部（不改任何文件）
powershell -File '...\tools\sync-to-trae.ps1' -DryRun
# 部署全部
powershell -File '...\tools\sync-to-trae.ps1'
# 只部署单个
powershell -File '...\tools\sync-to-trae.ps1' -Name paper-writer
```

行为：校验两端根目录存在；跳过没有 `SKILL.md` 的目录；对每个 skill **先删除目标目录再整体复制**（保证不留旧文件）。
末尾打印 `deployed: N，skipped: M` 与 TRAE skills 目录总数。

### 3. `diff-vs-upstream.ps1` — 三向对比

```powershell
powershell -File '...\tools\diff-vs-upstream.ps1' -Mode local      # 二开层 vs 上游：看自己改了什么
powershell -File '...\tools\diff-vs-upstream.ps1' -Mode deployed   # 二开层 vs TRAE：看是否需要重新部署
powershell -File '...\tools\diff-vs-upstream.ps1' -Mode pull        # 拉取上游并报告 commit 变动
powershell -File '...\tools\diff-vs-upstream.ps1' -Mode local -Name paper-writer
```

用 MD5 逐文件比对（排除 `.git`、`.github`），输出 `+ 仅本地有` / `~ 内容不同` / `- 仅对端有`。

`-Mode local` 的**基线差异为 12 条**，出现以下之外的条目才说明你做了新改动：

```
academic-paper-composer   + examples\ai-ethics-paper.md / + examples\consciousness-paper.md / + LICENSE.txt
                          ~ 内容不同: SKILL.md            ← 来自补丁层
academic-paper-strategist 上面 3 个 + 文件 + ~ 内容不同: scripts\gap_analysis.py
                          ~ 内容不同: SKILL.md            ← 来自补丁层
paper-teach-experiment    ~ 内容不同: SKILL.md            ← 来自补丁层
paper-writer              ~ 内容不同: references\hook-compatibility.md
                          ~ 内容不同: SKILL.md            ← 来自补丁层
其余 17 个 Paper Pilot skill: SAME
```

每新增一条补丁，基线条目数会相应增加（已从最初的 10 条增至 12 条：新增 composer / strategist 两个 `SKILL.md` 差异，paper-writer 的 `SKILL.md` 差异原已存在）。

`-Mode pull` 会 `git fetch --depth 1` + `git reset --hard origin/HEAD`。若 commit 有变动，重新运行派生脚本即可——补丁层会自动重放；若某条补丁的 `find` 文本已被上游改掉，脚本会 `throw` 并指出是哪条，此时人工核对后更新对应的 `replace.json`。

### 4. `validate-skills.py` — 合规校验（部署前闸门）

```powershell
python '...\tools\validate-skills.py'                    # 默认：二开层 + 补丁层 schema
python '...\tools\validate-skills.py' --both              # 两层 + 补丁 + 逐字节一致性 + 自检
python '...\tools\validate-skills.py' --trae              # 只看 TRAE 部署层
python '...\tools\validate-skills.py' --name paper-writer # 只查一个 skill
python '...\tools\validate-skills.py' --selftest          # 只跑判别力自检
python '...\tools\validate-skills.py' --trae --strict     # 把 WARN 也当失败
```

**为什么存在**：strategist / composer 的无效 YAML 能一路通过派生、部署与当时 261 条断言的回归而无人发现，根因是校验一直写在用完即删的临时脚本里——`tools\` 下没有常驻校验器，管道上没有闸门。此脚本即该闸门。

校验内容：8 条 frontmatter 规则（无 BOM、分隔符、**`yaml.safe_load` 真实解析**、`name` 与目录名、`description` 非空、<200 字符、**含 `": "` 必须带引号**、双引号内无裸 `\`）；补丁层 `replace.json` 的 schema 与命中次数；工具层 `.ps1` 必须带 BOM（与 skill 内容文件的无 BOM 要求正好相反，易写错）；二开层与部署层逐字节一致；外加 5 条判别力自检。

**规则是按目录枚举驱动的，不硬编码 21 个 skill 名**，增删 skill 无需改脚本。严重度按 §八 分级：`--trae` / `--both` 扫描部署层时对第三方 skill 用 `owned=False` 降级为 WARN，但 YAML 可解析性与引号规则任何时候都是 ERROR。

退出码：0 通过 / 1 有 FAIL（或 `--strict` 下有 WARN）/ 2 环境或用法错误。当前实测：`--selftest` 5/5 捕获；默认 **153 条 OK、0 FAIL、0 WARN**；`--both` **580 条 OK、0 FAIL、40 条 WARN**（40 条全部来自 marketplace 第三方 skill——33 条 description 超限、7 条目录名与 `name` 不一致；我方 21 个 skill 0 WARN）。`--trae --strict` 实测退出码 1，确认 `--strict` 生效。

## 五、补丁层：自定义扩展的正确写法

派生脚本会重建整个二开层，所以自定义改动必须以**数据**形式存放在 `skill_dev\patches\` 下，由派生脚本第 4 步自动重放。

```
patches\<skill 目录名>\
  replace.json      文本替换（数组，可多条）
  files\**          文件覆盖/新增，按相对路径原样叠加到该 skill 目录
```

### `replace.json` 字段

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `file` | 是 | 相对该 skill 根的目标文件，如 `SKILL.md`、`references/x.md` |
| `find` | 是 | 要被替换的原文（**必须从文件里复制原文，不能凭记忆写**） |
| `replace` | 是 | 替换后的文本 |
| `expect` | 建议 | 期望命中次数；实际不符即报错，防止误伤同名文本 |
| `why` | 是 | 改动理由；出错时会打印，是给未来的自己看的 |

现有示例 `patches\paper-teach-experiment\replace.json`：把上游 207 字符的 `description` 压到 190 字符以符合 TRAE 的 <200 规范，同时保留「做什么 + 何时触发」两要素。

### 失败即报错（不静默跳过）

以下情形派生脚本直接 `throw`、退出码 1（共 7 处，全在 `derive-from-upstream.ps1` 内，分两层）：

**适配层**——上游文本变了，自动改写无从下手：

- fstring 修复的三种形态全部失配（既非待修的嵌套双引号写法，也非已修好的写法）
- `paper-writer` 的 `SKILL.md` 或 `references\hook-compatibility.md` 缺失
- 追加 TRAE 环境适配说明所依赖的 anchor 行（レッドチーム 那行表格）找不到

**补丁层**——`patches\` 与派生结果对不上：

- 补丁目录名不对应任何已派生 skill（目录名写错，或上游移除了该 skill）
- `file` 指向的目标文件不存在
- `find` 找不到**且** `replace` 也不在文件中 → 上游已改动，需人工核对
- 命中次数与 `expect` 不符

若 `find` 找不到但 `replace` 已在文件中，视为幂等的 `already-ok`，打印后跳过。

以上 7 条 throw 路径已全部用故意构造的负向探针实测验证，探针已固化为 `tools\throw-probe.py`（见 §10.17），可随时复跑：在临时沙箱内复制一份 `upstream\` 与 `patches\`、给子进程设 `MEDAG_ROOT` 重定向，逐条施加最小破坏后跑派生脚本，实测 7 条全部抛错且退出码为 1，错误文案含可定位信息（涉及的 skill 名、文件名、实际命中数与期望数、`why` 理由原文）。同批次另跑一条正向对照：把上游文本预先改成补丁的 `replace` 值，脚本走 `already-ok` 分支、退出码 0、`patch-replace` 计数相应减一，确认幂等分支未被负向用例误伤。沙箱必须隔离——派生脚本会 `Remove-Item -Recurse -Force` 重建目标 skill 目录，直接在仓库里跑探针会破坏 `skills\`。本节声明的「共 7 处」由 `R8` 锁进闭环（见 §10.16）。

## 六、标准二开循环

```
1. 在 patches\<name>\ 写补丁（不要直接改 skills\）
2. derive-from-upstream.ps1                      ← 重建 + 重放补丁
3. validate-skills.py                            ← 闸门：退出码非 0 就不要往下走
4. diff-vs-upstream.ps1 -Mode local              ← 确认多出的差异条目正是你的补丁
5. sync-to-trae.ps1 -Name <name> -DryRun         ← 预览
6. sync-to-trae.ps1 -Name <name>                 ← 部署
7. validate-skills.py --both                     ← 部署后复核（含两层逐字节一致）
8. 在 TRAE 中实际调用该 skill 验证
```

第 3 步是这次事故后新增的。跳过它，无效 YAML 会安静地通过第 4~6 步，直到第 8 步才暴露——而第 8 步的失败现象是 skill "不存在"，极易被误判为环境问题。

试探性改动可以先直接改 `skills\` 里的文件快速试跑，但确认要保留时**必须回写成补丁**，否则下次派生即丢失。

升级上游时：`-Mode pull` → 重跑 `derive-from-upstream.ps1`（补丁自动重放，冲突会报错）→ `sync-to-trae.ps1`。

## 七、注册机制说明

这 21 个 skill **刻意不写入** `c:\Users\Administrator\.trae-cn\skill-config.json` 的 `managedSkills`。
该文件中已有的 40 条全部是 `"marketplace"` 来源；手工安装的 skill 若混入其中，一次 marketplace 同步就可能把它们当作已下架条目删除。
TRAE 通过**扫描目录**发现 skill，因此不注册也能正常加载；但**注册用的标识是 frontmatter 里的 `name`，不是目录名**（见 §8.2 的实测反证）。请勿为了"看起来整齐"把它们加进去。

## 八、编写新 skill 的约束（TRAE 规范）

约束分两级，**分级依据是实测，不是文档措辞**。唯一被证实会导致 TRAE 加载失败的只有 YAML 不可解析一项；其余是规范约定，违反后 skill 仍能加载。

### 8.1 硬性要求（违反则 skill 无法被加载）

- **`description` 的值一旦含 `": "`（冒号+空格），必须用双引号整体包裹。** 未加引号时它是 YAML 纯标量，`yaml.safe_load` 会抛 `ScannerError: mapping values are not allowed here`，整份 frontmatter 无效，**TRAE 会静默跳过该 skill**（目录仍在、文件仍在，但 `Skill` 调用返回 not found）。上游 `academic-paper-skills` 的 strategist / composer 两个 skill 就带有此缺陷（含 `to: `、`phases: `、`Output: ` 等片段且未加引号），从未能被加载；`paper-writer-skill` 上游因为原本就带双引号，所以一直正常。
- 双引号内的 `\` 是转义符。未来若在 `description` 里写 Windows 路径或正则，必须写成 `\\`。

### 8.2 规范约定（违反不影响加载，但本仓库自己必须守）

- 目录名与 `SKILL.md` frontmatter 的 `name` 保持一致，全局唯一。
- `description` 少于 200 字符，且必须同时说明**做什么**和**何时触发**。
- 不要在 skill 里写入敏感信息或与单次任务强绑定的数据。
- 默认用英文撰写 skill 正文（本仓库中日文/中文内容是上游既有的）。

**为什么降级为约定（实测反证，来自 `validate-skills.py --both`）**：

- **注册用的是 frontmatter `name`，不是目录名。** 部署层有 7 个 marketplace skill 目录名与 `name` 不一致（如 `hook-analyzer-skill\` 内为 `name: hook-analyzer`，`knowledge-capture\` 内为 `name: notion-knowledge-capture`），它们全部以 `name` 出现在 TRAE 可用 skill 列表中并可正常调用。
- **`description` 超过 200 字符不阻塞加载。** 部署层 61 个 skill 中有 33 个超限，最长的 `consulting-analysis` 达 623 字符，同样正常加载可调用；最短的 `test-driven-development` 为 79 字符。

因此校验脚本对第三方 skill 用 `owned=False` 把 8.2 类问题降级为 WARN，而 8.1 类**在任何模式下都是 ERROR**——这一点已用故意构造的探针实测确认：宽松模式下未加引号的样本仍被判 FAIL，补上引号的同一段文字不误报。对本仓库自己的 21 个 skill 仍按 ERROR 全量执行。

**当前合规状态**：21 个 skill 的 `name` 全部等于目录名；`description` **全部少于 200 字符（实测区间 145~192，超限 0 条）**。其中 4 条由补丁层压缩而来：

| skill | 上游长度 | 压缩后 | 保留的触发短语 |
| --- | --- | --- | --- |
| `academic-paper-strategist` | 1050 | 192 | `plan a paper on`、`identify research gaps in`、`is this idea original`、`PhilArchive`、`arXiv` |
| `academic-paper-composer` | 694 | 181 | `write the paper from this outline`、`compose the full manuscript`、`execute the outline` |
| `paper-writer` | 439 | 183 | `write paper`、`paper-write`、`start manuscript`、`論文を書く`、`論文執筆`、`原稿作成`、`IMRAD` |
| `paper-teach-experiment` | 207 | 190 | `Use when`、`Experiments section` |

压缩方法（可复用）：**先算触发短语的硬预算，再写描述**。三者的必留触发短语分别占 77 / 79 / 45 字符，剩余 122 / 120 / 154 字符才是可自由撰写的空间。先按此预算写候选、用脚本实测长度并逐条核对触发短语是否仍在，再落成补丁。删掉的只有描述性冗句、内部阶段说明，以及语义重复的泛化触发词（如 `manuscript`、`research paper`、`論文プロジェクト`）。

补丁的 `find` 字段由脚本直接从 `SKILL.md` 读取原始 `description:` 整行（1063 / 707 / 454 字符）生成，不手抄，并自动识别原值是否带双引号（`paper-writer` 带引号）以保持 YAML 形态一致。

`strategist` 与 `composer` 两条补丁的 `replace` 值**主动补上了双引号**：上游原值未加引号且含冒号+空格，属于无效 YAML；只压长度不加引号，skill 依旧无法被 TRAE 加载。因此这两条补丁同时修两个问题——长度超限与 YAML 引号缺失，`why` 字段中已分条记录。

## 九、验证结论

派生 + 部署完成后已执行 10 组共 **268 条断言，全部通过**：

> 本节是 Task A 完成时的**一次性验证记录**，表中数字均为当时实测值，不代表当前状态。已知有一处随后发生变化：A 组的「3 个工具脚本」**先增至 9 个**（2026-08-24，新增 `medag-paths.ps1`、`medag_paths.py` 等路径解析模块，见 §四 与 §10.15），**再增至 10 个**（2026-08-25，新增 `assert-premises.py`，见 §10.16），**现为 11 个**（2026-08-25 同日，新增 `throw-probe.py`，见 §10.17）。此处按时点分层记录而非直接覆盖数字，是为了留下每次变化的轨迹——每次工具层增减都会使本节计数失准，分层写法能看出失准的来源。原句保留不改，以维持这次 268 条断言记录的完整性——删掉它会连带删除 A 组另外三项仍然有效的断言，并让「10 组」与表内行数不符。

| 组 | 内容 |
| --- | --- |
| A | 四层目录齐备（含 `patches\`、`README.md`）、3 个工具脚本存在（**时点值**，2026-08-24 增至 9 个，2026-08-25 先至 10 个、现为 11 个）、派生出 21 个 skill、补丁目录 4 个 |
| B | 21 个 `SKILL.md` frontmatter 的 `name` 等于目录名、`description` 非空且**全部 < 200 字符**（区间 145~192，超限 0） |
| C | 4 个被改写 skill 的**触发短语逐条仍在**（strategist 5/5、composer 3/3、paper-writer 7/7、teach-experiment 2/2） |
| D | 补丁层 schema：4 条规则字段齐备、`expect` 为正整数、目标文件存在、原文已消失、替换命中次数等于 `expect`、`why` 非空 |
| E | 21 个 skill 二开层与 TRAE 部署版**逐字节一致**，且 4 条补丁在部署侧同样生效（长度与触发短语复核） |
| F | 上游 3 个仓库仍为原始只读状态，未被补丁污染（含反向断言：上游 strategist / composer 的 frontmatter **仍然 YAML 不可解析**，证明修复只落在二开层，没有回写上游） |
| G | `skill-config.json` 未被污染（40 条全为 `marketplace`、无二开条目混入） |
| H | 实跑 `diff-vs-upstream.ps1 -Mode local`：退出码 0、差异合计 12 条、4 个补丁 skill 均报告 `SKILL.md` 差异、其余 17 个 `SAME` |
| I | 判别力自检：对 250 字符样本、被剥离触发词的描述、`name` 错配、失效补丁、错误 diff 计数共 5 项故意构造的错误，现有断言全部捕获（不会静默通过） |
| J | **真实 YAML 解析（本次新增）**：TRAE 目录下全部 61 个 skill 的 frontmatter 均可被 `yaml.safe_load` 解析（失败 0）；21 个二开 skill 均可解析且含 `description`；凡 `description` 含 `": "` 者必须带引号；再加 2 条判别力探针（未加引号样本必须解析失败、补上引号后必须解析成功） |

依赖：`paper-writer\requirements.txt` 的 8 个包（numpy、pandas、scipy、statsmodels、lifelines、matplotlib、pypdf、pdfplumber）均已满足，`lifelines 0.30.0` 已通过 `scripts\analysis-template.py` 端到端跑通。

**实际触发验证**：在 TRAE 中真实调用 `academic-paper-strategist` 与 `academic-paper-composer`，两者均成功返回完整 SKILL.md 正文，strategist 的触发短语 `Plan a paper on [topic]` 在正文中如实呈现。修复前这两个 skill 是 61 个中唯一无法加载的 2 个（`Skill` 调用返回 not found）。教训：仅用正则 `^---\n(.*?)\n---` 校验 frontmatter 只能证明分隔符存在，属于假阴性；必须用真实 YAML 解析器校验，这就是新增 J 组的原因。

## 十、medAg 适配层：让这 21 个 skill 在 medAg 里被调用

TRAE 与 medAg 是**两套互不兼容的 skill 机制**，同一份 SKILL.md 无法被两边共用。这一层负责把二开层派生成 medAg 能识别的格式，**不改 medAg 任何代码**。

### 10.1 两套机制的差异（实测于 `backend\core\skill_manager.py`）

| 维度 | TRAE | medAg |
| --- | --- | --- |
| 扫描目录 | `c:\Users\Administrator\.trae-cn\skills\` | 只扫 `data\skills\`（`SKILLS_DIR`，另有一处硬编码在 `backend\modules\extensions\service.py`） |
| 文件名 | `SKILL.md`（大写） | 目录模式要求小写 `skill.md`，或扁平 `<name>.md` |
| frontmatter | `name` + `description` | `name` + `title` + `description` + **`trigger`**（逗号分隔） |
| 匹配方式 | 对 `description` 做语义匹配 | **全小写精确子串匹配**；`matches()` 在无 `trigger` 时永远返回 False |
| 解析器 | 真实 YAML | 手写 `partition(":")`，因此值内不能出现 `:` 或换行 |

三重隔离缺任何一项，skill 都不会被 medAg 发现。本层用**扁平 `<name>.md`** 形式落盘，规避大小写问题。

### 10.2 `triggers.json` — 触发词的唯一真源

`skill_dev\medag\triggers.json` 结构：`_readme`（约定说明）、`body_limit`（单个 skill 注入正文上限，当前 `12000`）、`skills`（21 条 `{title, description, keywords[]}`）。

**关键约定**：
- keywords 全部小写、不含逗号/空白，因为 medAg 会 `lower()` 后按逗号切分。
- 避免「论文」「摘要」这类过宽的裸词，否则任意含该词的消息都会注入整篇正文。
- **必须同时枚举书面语序与口语语序。** medAg 是精确子串匹配，`论文规划` 永远匹配不上「帮我规划一篇论文」，`引言怎么写` 也匹配不上「教我怎么写引言」。这是首轮实测命中率只有 2/9 的唯一原因。

### 10.3 `build-medag-skills.py` — 二开层 → medAg

```powershell
# 只校验、打印统计，不写盘
python skill_dev\tools\build-medag-skills.py --check
# 写入 data\skills
python skill_dev\tools\build-medag-skills.py
# 删除本脚本以往生成的副本（只删带 source: skill_dev 的文件，不动 8 个原生 skill）
python skill_dev\tools\build-medag-skills.py --clean
```

脚本做四件事：

1. **正文截断**：按标题边界裁剪到 `body_limit`，跳过围栏代码块内部，避免截断出半个代码块。`paper-writer` 源正文 71157 字符 → 注入 6816。
2. **写入 `source: skill_dev` 标记**：`--clean` 靠它做幂等清理；原生冲突扫描也靠它跳过自己的产物。
3. **三类子串冲突检查**（medAg 是子串匹配，A 包含 B 时命中 A 必然也命中 B，会**同时注入两篇正文**）：
   - 21 个 skill 之间：完全重复 + 双向子串包含；
   - 与 medAg **原生** skill 之间：原生触发词**从 `data\skills` 现存文件实测读取**（不写死清单），当前基数 114 条，同样检完全重复与双向包含。
   - 这个检查实际抓到过 3 个真冲突：`文献综述章节怎么写` / `起草文献综述章节` 撞原生 `literature-analysis` 的 `文献综述`；`回复审稿意见` 包含 `paper-review` 的 `审稿意见`。均已改词修掉。
4. **frontmatter 安全断言**：`title` / `description` 不得含 `:` 或换行（medAg 手写解析器会解错），keywords 不得含逗号、大写、空白或重复。

### 10.4 medAg 没有读文件和函数调用能力（重要）

实测结论：`backend\core\llm_service.py` 的 `chat_completion(messages, model, temperature, max_tokens, **kwargs)` **没有 `tools` / `functions` / `tool_choice` 参数**；全 `backend` 目录检索 `read_file|readFile|filesystem|file_read` **零命中**。

因此**任何「让模型自己去读某个文件」的指引都是死文本**。生成的两处提示语已据此改写为面向**人类用户**：
- 头部说明：模型没有读取本地文件的能力，只能使用已内联的内容；需要更多材料时提示用户自行打开 `skill_dev\skills\<name>\`。
- 截断说明：如实告知本上下文未包含该章节，并建议用户打开原始 `SKILL.md` 查阅。

### 10.5 注入路径与上下文预算

`research_agent.py` → `_build_skill_context`（注入**整篇**正文）→ `_enhance_system_prompt`（拼成 `--- 技能上下文 ---`）→ 追加 MCP 工具描述 → `[system, user]` → `chat_completion`。注意 `proposal_writing` 与 `data_management` 两个分支会**提前返回**，不走这条路。

由于命中时注入的是整篇正文，必须控预算：当前单个最大注入 **11520 字符**（上限 12000），21 篇合计 155032 字符——但**只在命中时注入命中的那一个**，不会一次性全注入。3 个 skill 触发了截断（`academic-paper-composer` 24616→9113、`academic-paper-strategist` 20679→9712、`paper-writer` 71157→6816）。

### 10.6 验证方式与结果

验证方式是**实例化真实 `SkillManager`**（`get_skill_manager()` + `reload()`）跑三组消息对比，而不是读代码推断。注意 `list_skills()` 返回的是 `SkillInfo` 对象，不是 dict。

三组设计（缺少第三组则结论没有判别力）：

| 组 | 内容 | 写入前基线 | 写入后 |
| --- | --- | --- | --- |
| 已加载 skill 数 | — | 8 | **29**（8 原生 + 21 二开） |
| 对照组（原生 4 条） | 样本量估算 / 数据管理计划 / 临床试验方案 / 文献分析 | 3 HIT，`起草临床试验方案` MISS | **逐条完全一致**，无漂移 |
| 实验组（二开 9 条） | 口语化真实说法 | 8/9 MISS | **9/9 HIT** |
| 空白/无关组 | `''`、`今天天气怎么样`、`帮我订一张机票` | 全 MISS | **全 MISS**（证明匹配有判别力，不是恒真） |

另：全程**零 `MULTI`**（无一条消息命中 2 个以上 skill），即无双重注入。`帮我审阅一下讨论部分` 命中原生 `medical-writing-quality`，这是写入前就存在的行为，非本次引入。

### 10.7 标准循环

改触发词 → `--check`（有冲突就改 `triggers.json`，**不要改脚本绕过检查**）→ 不带参数写盘 → 实跑探针三组对比 → 确认对照组与空白组不变。

上游升级后：`derive-from-upstream.ps1` 只重建 `skills\`，`medag\` 与 `patches\` 都会存活；但正文变了要重跑 `build-medag-skills.py` 以刷新内联内容与截断。

### 10.8 全量覆盖、端到端注入与 `--clean` 实测（第二轮）

10.6 只证明了 9 条口语句能命中。第二轮把覆盖面补到全量，并把验证层次从「matcher 命中」推进到「正文真的进了 system prompt」。全部通过，`FAIL=0`。

**A 全量触发词穷举**：对 `triggers.json` 里 21 个 skill 的**每一个** keyword 造句（模板 `帮我处理一下：{kw}`）——触发词总数 **182**，**唯一命中 182**，多重命中 0，未命中 0。这比抽样测 9 条强得多：它证明没有任何一个触发词是死词，也没有任何一个会拽出第二个 skill。

**B 自然口语句全覆盖**：21 个 skill 各一句真实说法（如 `帮我写方法学部分`、`结论怎么写，和讨论怎么区分`、`我用 zotero 管文献，帮我插入引文`），**21/21 唯一命中**，覆盖 skill 数 = 21。

**C/D 对照组与判别力组**：与 10.6 表格逐条一致（3 HIT + `起草临床试验方案` MISS；`''` / `今天天气怎么样` / `帮我订一张机票` 全 MISS）。结论仍有判别力。

**E 端到端注入（本轮新增，此前从未验证）**：实例化真实 `ResearchAgent()`（`__init__` 四个参数全有默认值，可空参构造），对 `题目定了，帮我规划一篇论文的结构` 依次调 `_build_skill_context` → `_enhance_system_prompt`，断言 9 项全过：

| 断言 | 结果 |
| --- | --- |
| `skill_context` 非空 | 长度 **11337** |
| 含 `## 已激活技能: ` 头 | 通过 |
| 含该 skill 的 `title`（`论文整体结构规划`） | 通过 |
| 含正文首行片段（`# 论文整体结构规划`） | 通过 |
| 命中时**不**追加能力摘要 | 通过 |
| 增强后以 `base_prompt` 开头 | 通过 |
| 含 `--- 技能上下文 ---` 包裹 | 通过 |
| 正文片段确实出现在最终 system prompt | 通过，总长 **11362** |

即：命中一个 skill 后，最终 system prompt = 基础提示词 + `--- 技能上下文 ---` 包裹（共 25 字符开销）+ **11337 字符正文**。正文是真注入，不是仅标记命中。

**F 未命中分支（此前从未测过）**：`_build_skill_context` 里 `if not matched:` 会改注入 `get_capabilities_summary()`。29 个 skill 下实测该摘要 **1867 字符 / 30 行**（1 行表头 + 每 skill 一行），远低于预算——即「随便聊两句」不会因为装了 21 个 skill 而炸上下文。

**`--clean` 安全性与幂等性**：
1. 清理前 29 = 派生 21 + 原生 8（原生：`csr-writing`、`data-management-plan`、`literature-analysis`、`medical-writing-quality`、`protocol-writing`、`rwe-study`、`sample-size`、`sap-writing`）。
2. 第 1 次 `--clean`：删 21 个，剩余集合**恰好等于**原生 8 个，且 8 个文件**逐字节 SHA 未变**。
3. 第 2 次 `--clean`：删 0 个，文件集合不变——幂等。
4. 重新生成：恢复到 29 个，且**每个文件逐字节等于清理前**（构建可重现，无时间戳等不确定内容）。
5. 恢复后重新 `reload()`：29 个，`paper-plan` 与原生 `sample-size` 均仍唯一命中。

结论：`source: skill_dev` 标记足以保证 `--clean` 永远不会碰原生 skill，可以放心反复清理重建。

### 10.9 第三方 40 条 WARN 的处置：保留不动 + 基线闸门

**决定**：`validate-skills.py --both` 报出的 40 条 WARN 全部来自 TRAE 部署层的 marketplace 第三方 skill。实测构成（对 `warn-baseline.json` 逐条统计，非推算）：`description` 超 200 字符 **33 条**，`name` 与目录名不一致 **7 条**，其他 0 条。7 条 name 不一致的目录与其 frontmatter `name` 分别是：

| 目录名 | frontmatter `name` |
| --- | --- |
| `hook-analyzer-skill` | `hook-analyzer` |
| `knowledge-capture` | `notion-knowledge-capture` |
| `meeting-intelligence` | `notion-meeting-intelligence` |
| `react-native-skills` | `vercel-react-native-skills` |
| `report-generator-skill` | `report-generator` |
| `research-documentation` | `notion-research-documentation` |
| `spec-to-implementation` | `notion-spec-to-implementation` |

**一律保留不动**，理由是这些 skill 不由本项目维护，改了下次市场更新就会被覆盖，属于白做功。

**但「保留不动」本身有隐患**：40 条常态噪音会淹没未来新增的第 41 条真问题，而脚本原有的两档设计（WARN 软提示 / `--strict` 全否决）中间是空的——没有「已知的放过、新增的拦住」这一档。因此新增 **WARN 基线闸门**：

- 基线是**数据不是代码**：`skill_dev\medag\warn-baseline.json`，只存 40 条 WARN 的消息原文（不存计数，计数由内容推导，避免自相矛盾）。
- 基线内 WARN → 不阻塞，结论为 `全部通过（40 条 WARN 均在基线内，不阻塞）`。
- 基线外新增 WARN → 单独列在「基线外新增 WARN（必须处理，不能忽略）」并**判失败 EXIT=1**。
- 基线中已消失的条目（第三方修好或卸载）→ 只提示，不判失败，可用 `--update-baseline` 收敛。
- 基线判定只在 `--both` / `--trae` 且不带 `--name` 时生效——其余模式看不到完整第三方部署层，视野不全做判定会误报。
- `--strict` 语义完全不变，仍是把所有 WARN 视为失败。

冻结命令：`python skill_dev\tools\validate-skills.py --both --update-baseline`

**闸门判别力实测**（这是关键，不然基线只是摆设）：在部署层临时放一个 `description` 202 字符的探针 skill，脚本立刻把它单列为基线外新增并 `EXIT=1`；删除探针后恢复 `EXIT=0` / 40 条基线内。过程中的一个教训：第一版探针我按感觉写了中文描述，实测只有 **181 字符**未过 200 门槛，脚本没报——是我估错字数，不是闸门失灵，加长到 202 才复现。字符数必须测，不能估。

其余 5 个分支共 23 条断言全部通过（临时脚本已删，断言条数由脚本自身汇总实测，非人工累加）：

| 分支 | 断言要点 | 结果 |
| --- | --- | --- |
| 基线含已消失条目 | 只提示不判失败、逐条列出原文、不误报为新增、结论仍为基线内不阻塞、**普通校验不得自动改写基线文件**、还原后基线逐字节不变 | 7/7 |
| `--update-baseline` 误用 | 单独使用 → EXIT=1 且给出用法提示；带 `--name` → EXIT=1；两种误用均**不改写基线文件** | 5/5 |
| `--strict` 未被破坏 | 40 条 WARN 下仍 EXIT=1，结论文案保持原样 | 2/2 |
| 非部署层模式 | `--selftest`、默认二开层、`--both --name` 三种模式均 EXIT=0 且输出不含任何基线文案 | 6/6 |
| `--update-baseline` 幂等 | 重复冻结 EXIT=0、仍为 40 条、结果与首次**逐字节一致** | 3/3 |

改动只在 `validate-skills.py`（新增 `load_baseline` / `save_baseline` / `--update-baseline` 与 `main()` 尾部比对逻辑）与新增的基线 JSON，**medAg 代码零改动**。校验后复核：TRAE 61 个 skill 目录、medAg 29 个技能文件均未变化，探针无残留。

### 10.10 运行环境适配说明：派生副本里的「读不到的东西」

**问题**：上游 skill 是给带文件系统与斜杠命令的宿主写的，正文里到处是「读取 `references/xxx.md`」「运行 `/paper:plan`」。medAg 只把正文塞进 system prompt，没有这些能力。模型照着念，就会声称自己做了根本没做的事。

**实测统计**（脚本扫描，非估算）：21 个派生 skill 正文共引用 **56 个唯一外部资源**，按可解决性分五类——A1 上游仓库内存在且可内联 **13** 个、A2 存在但过大 **2** 个、B 上游本就不存在（死引用）**37** 个、C 需运行期生成 **3** 个、D 其他 **1** 个。另有文件路径出现 **45** 处、斜杠命令 **54** 处、读写文件类动作 **43** 处。

**先排除的方案**：全量内联。实测内联后总正文 **215855** 字符，其中 `paper-writer` 单个就是 `body_limit` 的 **16.1 倍**——物理上装不进去，且 37 个死引用本来就无内容可内联。

**采用的方案**：由 `build-medag-skills.py` 的 `build_adapter_note()` 在每个派生副本正文头部自动生成「medAg 运行环境适配说明」，明确 5 条边界（无文件系统、斜杠命令不存在、资产清单仅作说明、不得声称已读取、需要时让用户提供内容），并把该 skill 涉及的资产与运行期路径列出来，附真实数量。说明是**派生时生成的数据**，不是 medAg 代码。

这一轮同时修掉三个缺陷，都是实测发现、实测验证：

**缺陷一：`body_limit` 语义算漏了**。`skill_manager._parse_frontmatter()` 返回的是 `---` 之后的**全部内容**，标题、来源说明、适配说明、省略清单统统计入注入长度。原先只拿 `kept` 去比 12000，等于给自己开了后门。修正为按最终拼装结果计。

**缺陷二：长清单挤爆正文**。`paper-writer` 一个 skill 引用 **65** 个资产，逐条列出占 **2163** 字符，整段适配说明吃掉 **3439** 字符，真实正文被压到 **6816**。加 `BULLET_CAP = 12` + `capped_bullets()`：表头仍报真实总数，正文只列 12 条，其余报「（其余 N 个未逐条列出，需要时请让用户在上述目录中查找）」。实测次高的清单是 `paper-review` 的 8 条，其余 skill 完全不受影响。`paper-writer` 适配说明 **3439 → 1333** 字符。

**缺陷三：省下来的预算没被用掉**。适配说明瘦身后，`paper-writer` 保留仍是 6816、注入掉到 9257——**白扔 2743 字符**。探针定位到根因：`shrink_body` 只把 1~3 级标题当切点，而 `### Phase 0` 单节 **12170** 字符，比 `body_limit` 还大，切点被迫停在偏移 **6818**；该节内部有 5 个 `#### Step`，全文共 **77** 个 4~6 级标题闲置未用。改为**切点取 1~6 级，省略清单仍按 1~3 级汇报**（77 个标题若逐条列出，清单自己又会挤占正文），切在章节中间时标注「部分省略：本节后半部分未纳入」，不谎称整节没给。

**随之暴露的收敛空转**：切点变细后 `--check` 反而 `EXIT=1`。追踪脚本证明 `paper-writer` 连续 **10 轮** `kept` 恒为 **9616**、注入恒为 **12073**——每轮只退 `over+64`（约 **194** 字符），远小于稀疏标题间距，`shrink_body` 每次返回一模一样的结果，纯属空转，不是预算不够。修正为 `budget = min(budget - over - 64, len(kept) - 1)`，保证每轮至少后退一个切点，循环上限 8 → 32。

**最终实测**：`--check` `EXIT=0`，超限 **0**，单个最大注入 **11995**（上限 12000），全部正文合计 **175214**。`paper-writer` 保留 **6816 → 8286（+21.6%）**，`academic-paper-composer` **9113 → 10094**。

**三路独立验证**（全部 `EXIT=0`）：

| 验证 | 手段 | 结果 |
| --- | --- | --- |
| 真实加载 | 直接实例化 medAg 的 `SkillManager()` | 29 个技能 = 派生 21 + 原生 8；21 个派生**全部**含适配说明、8 个原生**全部**不含；最大 `content` 11995 ≤ 12000；无任何连续 bullet 超 12 条；「部分省略」恰好出现在 `academic-paper-composer`、`academic-paper-strategist`、`paper-writer` 三个截断 skill 中；真实检查 FAIL **0**；对照组 OK **4** / FAIL **0**（含「13 条连续清单应被抓出」判别力用例） |
| 校验闸门 | `validate-skills.py --both` | 「全部通过（40 条 WARN 均在基线内，不阻塞）」，基线未被本轮改动破坏 |
| 触发未回归 | matcher 探针 | 3 个正例（strategist / composer / paper-writer）全部唯一命中；3 个空白与无关对照组全部 MISS |

**两次自己踩的坑，都是「凭记忆写」被执行打回**：一是给 `SkillManager` 传了目录参数，实跑 `TypeError: __init__() takes 1 positional argument but 2 were given`——查源码后确认它**不接参数**，技能目录由模块级 `SKILLS_DIR = BASE_DIR / "data" / "skills"` 固定；二是探针里断言 `paper-write` 应命中 `paper-writer`，实测返回 `[]`——这个关键词我是编的，查 frontmatter 才拿到真实的 16 个触发词（含 `write paper`），改用 `help me write paper for JAMA` 才通过。结论：字段名、路径、关键词、字符数一律现测，不许凭印象写。

改动只在 `build-medag-skills.py` 与由它派生的 `data/skills/*.md`，**medAg 代码零改动**。

### 10.11 单文件注入策略优化：把「前缀截断」换成「全局章节地图 + 前缀」

**问题**：§10.10 把预算用满了，但用满的方式是**前缀截断**——`paper-writer` 源正文 71157 字符只内联 8286，覆盖率 **11.6%**，模型看到的是一个从中间被切断的文档，后面 60000 多字符不但读不到，连**存在什么章节都不知道**。原有的「未纳入本上下文的章节」清单只报 1~3 级标题，且只报被切掉的那部分，起不到「让模型判断这个技能能不能覆盖用户问题」的作用。

**先排除的两个方案**（都是实测否决，不是推理否决）：

- **章节剪枝**：按启发式丢掉「低价值」章节以腾出预算给核心章节。探针实测收益 **0** 字符——预算本来就已经被填满到 11995/12000，剪枝只是换内容不是换容量，且判断哪节低价值必然引入主观规则。
- **拆分 skill**：把 `paper-writer` 按 Phase 拆成多个 skill。用户明确要求「先不拆分」，本轮不动 `patches\` 与触发词分配。

**采用的方案**：`build_skeleton()` 在内联正文**之前**先给出**全文**章节地图，地图**取代**原来的省略清单（省略清单仅作降级兜底保留）。是否生成地图由真实探测决定：先跑一次 `probe = assemble(body, False, [])`，只有 `len(probe) > limit` 才生成。这条「用真实组装长度而不是估算」很关键——估算脚本预测 **7** 个 skill 会被截断，实跑只有 **5** 个（`paper-plan` 11858、`paper-teach-results` 11977 不加地图也装得下）。

**地图形态：两级（V2），实测击败另外两种**

三种形态在 5 个截断 skill 上逐个量过：V1 只列主干章节（附一句话摘要）、V2 主干附摘要 + 子章节缩进仅列标题、V3 子章节也配 60 字符摘要。

| skill | 原有余量 | V1 长度/章节 | V2 长度/章节 | V3 长度/章节 | V2 净增 | V2 实际详情损失 |
| --- | --- | --- | --- | --- | --- | --- |
| `paper-writer` | 939 | 1061 / 9 | **1509 / 37** | 2908 / 37 | +448 | **0** |
| `academic-paper-strategist` | 1078 | 1676 / 15 | **1677 / 38** | 2902 / 38 | +1 | **0** |
| `academic-paper-composer` | 43 | 1903 / 18 | **2202 / 48** | 3790 / 48 | +299 | 256 |
| `paper-cite` | 273 | 698 / 6 | **984 / 16** | 1219 / 16 | +286 | 13 |
| `paper-teach-intro` | 107 | 411 / 5 | **587 / 10** | 902 / 10 | +176 | 69 |

「实际详情损失」= 净增字符减去该 skill 原本闲置的余量，即真正从内联正文里换走的量。V2 让可见章节数从 9/15/18/6/5 涨到 37/38/48/16/10，代价是 0~256 字符。**V3 被否决**的理由是硬数字：地图会涨到 composer **3790**、`paper-writer` **2908**，分别占 12000 预算的 **31.6%** 和 **24.2%**——为了看清子章节标题去吃掉近三分之一的正文，不划算。

**执行才发现的缺陷：容器章节偷了子章节的正文**。V1 上线后用交付探针打印 `paper-writer` 的地图样本，看到两个问题挤在一行里：14 个 Phase（Phase −1 … Phase 10）——这个 skill 真正的骨架——被压成单独一条 `- **Workflow**`；更糟的是这条的摘要写着「This phase is what separates a research engine from a manuscript factory…」，那是 **Phase 0 的正文**。`_lead_sentence` 原逻辑遇到下级标题是「跳过继续找」，于是纯容器章节（标题下面直接就是子章节、自己没有正文）会拿子章节的首句当自己的摘要，属于**凭空捏造的错误信息**。修法是加 `stop_at_sub=True`：遇到下级标题立即停止并返回空串，容器章节就老老实实只有标题。对照实测 `- **Workflow**` 现在无摘要，17 个 Phase 级子条目全部列出。

**主干层级自适应 + 四级降级**。主干不固定为 2 级：依次试 `top` = 2 / 3 / 4，第一个出现 ≥2 个标题的层级作主干，`top+1` 作枝叶——照顾只用 `###` 分节的 skill。总长闸门 `SKEL_TOTAL_CAP = 2600`（实测最大 2202 的 **1.18** 倍，给上游扩写留余地），超限按 **「去子章节 → 去首句 → 去两者 → 放弃地图」** 四级降级，放弃后回退到原「未纳入章节清单」。摘要单条上限 `SKEL_LEAD_CAP = 110`。

**最终实测**（`--check` `EXIT=0`）：

| skill | 保留 | 地图 | 章节 | 注入 |
| --- | --- | --- | --- | --- |
| `academic-paper-composer` | 8350 | 2202 | 48 | 11587 |
| `academic-paper-strategist` | 7940 | 1677 | 38 | 10943 |
| `paper-cite` | 9258 | 984 | 16 | 11184 |
| `paper-teach-intro` | 9986 | 587 | 10 | 11551 |
| `paper-writer` | 8286 | 1509 | 37 | 11530 |

超限 **0**，单个最大注入 **11977**（上限 12000，余量 23），全部正文合计 **175214 → 174409**——加了地图，总量反而降了。

**三路独立验证**（全部 `EXIT=0`）：

| 验证 | 手段 | 结果 |
| --- | --- | --- |
| 交付形态 | 逐文件扫描 21 个派生副本 + 8 条断言 | 5 个含地图 / 16 个不含 = 21；含地图者**必有**尾注「以上内联正文截止于…」且地图**在正文之前**；**反向对照**：16 个不含地图的 skill 既无尾注也无地图条目（若断言写错方向，这一条会立刻 FAIL）；全部 `content` ≤ 12000；截断节名非空 |
| 真实加载 | 直接实例化 medAg 的 `SkillManager()` | 29 个技能 = 派生 21 + 原生 8，21 个派生全部在册，最大 11977 |
| 校验闸门 | `validate-skills.py --both` | 「全部通过（40 条 WARN 均在基线内，不阻塞）」，5 个判别力自测全部**成功捕获**，OK 580 / FAIL 0 / WARN 40，基线无新增 |

**又一次被执行打回的判断**：这一轮的核心缺陷（Workflow 偷正文、14 个 Phase 全隐身）不是读代码看出来的，是**打印真实交付样本**看出来的——`--check` 早就 `EXIT=0`，8 条断言当时也全过，因为断言只检查了「地图存在、长度合规」，没检查「地图内容是否属实」。教训是：格式断言过了不等于内容对了，必须把成品拿出来人眼看一眼。另外估算探针说 7 个 skill 截断、实跑 5 个，也再一次说明估算不能进文档。

改动只在 `build-medag-skills.py`（`_lead_sentence` 增 `stop_at_sub`、`build_skeleton` 重写为两级 + 四级降级、`SKEL_*` 常量注释与地图导语按实测重写）与由它派生的 `data/skills/*.md`，`patches\`、触发词分配、**medAg 代码均零改动**。

### 10.12 单文件注入策略优化（续）：把标题切点后剩下的预算装满

**问题是量出来的，不是猜出来的**。§10.11 的地图上线后，截断仍只认 markdown 标题边界。探针逐个量了 5 个截断 skill 在「标题切点选定后还剩多少额度用不掉」：

| skill | 切点后剩余额度 | 到下一个标题还差 | 结果 |
| --- | --- | --- | --- |
| `academic-paper-composer` | 1057 | 644 | 白扔 |
| `academic-paper-strategist` | 1057 | 1155 | 白扔 |
| `paper-cite` | 413 | 845 | 白扔 |
| `paper-teach-intro` | 574 | 563 | 白扔 |
| `paper-writer` | 104 | 1330 | 白扔 |

合计 **3205** 字符付了预算却装不进东西。原因是结构性的：下一个标题距离（563~1330）普遍**大于**剩余额度（104~1057），收敛循环既进不去也退不回，额度就这么悬空。

**方案**：标题切点定好后，在剩余额度内继续前进到最后一个**安全空行**。空行是天然的段落边界，但不是每个空行都能切——`_safe_para_cut()` 定了**四条否决规则**，看空行的上一个非空行：

1. 以 `:` / `：` 结尾 —— 会留下「按以下三步执行：」然后什么都没有；
2. 以 `|` 开头 —— 表格被切成半张；
3. 以三个反引号开头（代码块围栏）—— 紧贴围栏切，容易与上下文脱节；
4. 是 markdown 标题 —— 会留下一个**空章节**。

补齐逻辑只挂在 `else:` 分支（标题切点成立时）；原有的「无标题可用」降级分支本来就是按空行切的，不重复补。

**第 4 条规则是实测逼出来的，格式校验完全看不见它**。只带前三条规则时，`--check`、build、`validate-skills.py --both` **全部 EXIT=0**，OK 580 / FAIL 0。但另写探针把交付文件里内联正文的**尾部三行**打出来，立刻看到两处残缺：`paper-cite` 结尾停在 `### Nếu writing_format = markdown`、`paper-writer` 停在 `#### Step 0.2: Select Reporting Guideline`——两个标题下方全空。给了标题却不给内容，比不给这个标题更误导模型。补上第 4 条后两者都退回标题切点。这和 §10.11 的「Workflow 偷正文」是同一类教训：**格式断言过了不等于内容对了**。

**最终实测**（`--check` `EXIT=0`，对比 §10.11 末表）：

| skill | 保留（10.11 → 本轮） | 回收 | 注入 |
| --- | --- | --- | --- |
| `academic-paper-strategist` | 7940 → **8961** | **+1021** | 11964 |
| `academic-paper-composer` | 8350 → **8598** | **+248** | 11835 |
| `paper-teach-intro` | 9986 → **10115** | **+129** | 11656 |
| `paper-cite` | 9258 → 9258 | 0（规则 4 否决） | 11184 |
| `paper-writer` | 8286 → 8286 | 0（规则 4 否决） | 11530 |

合计回收 **1398** 字符，单个最大注入 **11977**（上限 12000），超限 **0**，全部正文合计 **175783**。`paper-cite` 与 `paper-writer` 回收 0 是正确结果而非失败：它们额度内唯一的候选空行紧贴标题，宁可少这 78 字符也不留空章节。

**对照组差点假通过，这条比结论本身更值得记**。第一版边界用例用 `limit=420` 构造「上一行以冒号结尾」，断言过了——但反向对照（把冒号换成句号，长度应当变长）报出 `381 > 381`，说明该额度下标题切点**早已越过**那个冒号行，补齐逻辑压根没被调用，测了个空气。重构为成对用例后才有判别力：D1/D2（冒号 vs 句号，`limit=240`）、D6/D7（裸标题 vs 标题带正文，`limit=235`），两组都是 **204 vs 216**，反向对照确实更长。构造要点是——必须让标题切点停在某章节开头，剩余额度刚好覆盖该章节内第一个空行、又覆盖不到下一个标题。**一个「通过」的用例，必须先被证明它有能力失败。**

**三路验证**（全部 `EXIT=0`）：交付文件尾部残缺 **0** 条（含代码块围栏配对、未截断 skill 逐字一致、空正文三项兜底）；对照组 FAIL **0**；`validate-skills.py --both` 5 个判别力自测全部成功捕获，OK **580** / FAIL **0** / WARN **40**（均在基线内），结论「全部通过」。

改动只在 `build-medag-skills.py`（新增 `_safe_para_cut()`、扫描循环增 `paras` 列表、标题切点后新增补齐分支、`shrink_body` docstring 按实测补依据）与由它派生的 `data/skills/*.md`，`patches\`、触发词分配、**medAg 代码均零改动**。用户两次明确「先不拆分」，本轮未动 skill 拆分与触发词分配。

### 10.13 从单文件截断到多分片交付

**§10.11 / §10.12 把预算榨到了极限，但天花板还是 12000**。两轮优化把 `paper-writer` 的注入做到 11530，可源正文实测 **71157** 字符（`bms.split_frontmatter()` 计法），其中真正内联出去的原文只有 **8286**（部署件 `data\skills\paper-writer.md` 的原文段去掉 `> 以上内联正文截止于…` 尾注；含尾注 8345），覆盖率 **8286 / 71157 = 11.6%**。也就是说无论切点算法多聪明，模型看到的永远不足源文档的八分之一，剩下 **88.4%** 只能靠 §10.11 那张章节地图「知道有、读不到」。本轮改路线：**不再和上限赛跑，改成把一个 skill 派生成一个家族**——母片 `paper-writer` 保留全局入口与地图，另派生 **9** 个分片各自吃下一段完整正文（第 9 片 `guardrails` 的补片过程见 §10.14.3）。

**10 片体量表**（`python skill_dev\tools\test_shard.py` `EXIT=0` 实测，`body_limit = 12000`）：

| 片 | include 块 | 抽取正文 | 交付注入 | 触发词数 |
| --- | --- | --- | --- | --- |
| `paper-writer`（母片） | —（走 `shrink_body` + 章节地图） | 8286（内联原文段） | 11530 | 9 |
| `paper-writer-draft` | 1（`L3:Phase 3`） | 10306 | **11672** | 3 |
| `paper-writer-setup` | 3（`L4:Phase 0>Step 0.3/0.4/0.5`） | 9369 | 10442 | 2 |
| `paper-writer-polish` | 5（`L3:Phase 4/5/6:/6.5/7`） | 9519 | 10824 | 7 |
| `paper-writer-guardrails` | 5（`L2:Overview` / `Section-Specific AI Guidelines` / `Status Tracking` / `Resuming a Project` / `Language Support`） | 8572 | 9342 | 5 |
| `paper-writer-lit` | 4（`L3:Phase 1:/1.5/2:/2.5`） | 8424 | 9771 | 3 |
| `paper-writer-team` | 1（`L2:Team Mode`） | 7272 | 8402 | 1 |
| `paper-writer-discovery` | 4（`L3:Phase −1` + `L3lead:Phase 0` + `L4:Phase 0>Step 0.1/0.2`） | 6885 | 8006 | 3 |
| `paper-writer-ref` | 1（`L2:Reference Files`） | 5777 | 6944 | 1 |
| `paper-writer-revise` | 3（`L3:Phase 8/9:/10`） | 4886 | 5980 | 3 |

9 个分片抽取合计 **71010**，覆盖率 **71010 / 71157 = 99.79%**——相对 §10.11 的 11.6% 提升 **8.6 倍**，残余 **147** 字符是 3 行结构性文字（L1 标题、其一行摘要、已被完全分配的 `## Workflow` 空壳）。**这里不能再额外加母片的那一份**：第 9 片落地后母片内联的 5 节已被 `guardrails` 完整覆盖，加上去就是把同一批内容重复计一次（旧版本这一行写的 `62438 + 8573 = 71011` 正是该重复，已随 `test_shard.py` 的断言一起改掉，详见 §10.14.3）。超限 **0**，单片最大注入 **11672**（`draft`，余量 328），9 片注入合计 **81383**。medAg 侧 `data\skills` 实测 **38** 个 `.md`＝**30** 个派生物（含 `GEN_MARK = 'skill_dev'`）+ **8** 个 medAg 原生技能（`csr-writing`、`data-management-plan`、`literature-analysis`、`medical-writing-quality`、`protocol-writing`、`rwe-study`、`sample-size`、`sap-writing`，来自任务 A/B）；`SkillManager().load_skills()` 返回 **38**、`list_skills()` 同为 38，**文件数 − 加载数 = 0**（无重名覆盖、无解析失败），9 个 `paper-writer-*` 分片与母片 `paper-writer` 全部在册。

**`Phase 0` 单节 12169 已超限，所以必须下沉到 `#### Step` 粒度**。分片的自然切分单位本来是 `### Phase`——正文实测 11 个 `##` / 30 个 `###` / 54 个 `####`，逐节量下来 `### Phase 0: Project Initialization` **12169** 字符，比 `body_limit` 12000 还多 **169**。这一节做不成分片：连正文本身都装不进去，再加 frontmatter 与来源尾注只会更超。（§10.11 的探针按正则剥离 frontmatter 报的是 12170，与本轮 `bms.split_frontmatter()` + `_shard_heads()` 计法差 **1** 个换行边界字符；两者都 > 12000，结论不受影响。）

解法是**只对这一节破例下沉一层**：`Phase 0` 下实测有 **5** 个 `#### Step`（`Step 0.1 Capture Journal Requirements` … `Step 0.5 Data Analysis`），按语义切成两半——`discovery` 拿导语 + `Step 0.1/0.2`（期刊要求采集、报告规范选择，属「立项决策」），`setup` 拿 `Step 0.3/0.4/0.5`（建目录、整理数据、跑分析，属「工程准备」）。为此 `extract_shard` 专门支持两种规格：`L4:父前缀>子前缀` 取指定子节，`L3lead:前缀` 只取三级标题到**第一个四级标题之前**的导语段（`build-medag-skills.py:521-528`）——没有 `L3lead` 就会丢掉 `Phase 0` 标题下那段总述。切完 `discovery` **6885**、`setup` **9369**，都进了预算。其余 8 节体量足够小（次大的 `Phase 3` **10306**）可以整节一片，**不做无必要的统一下沉**：粒度越细，跨片语义断裂越多。

**`find_matching_skills` 返回全部命中，所以触发词互斥从「整洁性」变成「正确性前提」**。实测 `backend\core\skill_manager.py:149-156` 是一个无 `break`、无排序、无 top-k 的全量收集：

```python
matched = []
for skill in self._skills.values():
    if skill.matches(message):
        matched.append(skill)
return matched
```

而 `matches()`（`:44-49`）是**小写裸子串 OR** 匹配：`any(kw in text for kw in self.trigger_keywords)`。两条合起来的后果是——单文件时代一个 skill 只会命中自己，注入量上限就是 12000；分片之后若两个分片的触发词有交集，**两片正文会一起注入**，实测最大两片叠加可达 11672 + 10824 = 22496，直接把预算撑爆一倍。所以「触发词互斥」不是风格约定，是**分片方案能不能成立的前提**，必须双层设防：

- **配置层**（`test_shard.py:69-90`）：把 `skills` 与 `shards` 合成一张 `owner` 表，同时查**完全重复**与**子串包含**。实测重复 **0** 项、子串包含 **0** 项。子串这条是必要的：`写论文` 是 `写医学论文` 的子串，同属 `paper-writer` 不算冲突（build 脚本 `if na == nb: continue`），但若它与任何分片的词有包含关系，OR 子串匹配会让两片同时命中。
- **运行层**（端到端探针）：不看配置，直接拿 `SkillManager` 实跑。把 **38** 个在册 skill 的触发词全量去重得 **317** 个样本（其中分片自身 **28** 个）逐条送进 `find_matching_skills`，统计「同时命中 ≥2 个分片」的条数——两个样本集实测均为 **0**。（第 9 片落地后复测：38 / 317 / 28，红线仍为 0；补片前是 37 / 312 / 23。）

7 条正向用例逐条实测：`帮我起草正文` → 1 片（`draft`，注入 11672）、`文献筛选怎么做` → 1 片（`lit`，9771）、`回复审稿意见` → 1 片（`revise`，注入合计 11502）、`论文协作分工` → 1 片（`team`，8402）、`write paper for JAMA` / `帮我写论文` / `論文執筆をお願いします` → 0 片、命中母片（11530）。注意 `回复审稿意见` 全量命中 **2** 个（`paper-review` + `paper-writer-revise`），但**分片**只 1 个——**跨 skill 共命中是允许的**（家族外 skill 各有各的职责），红线只卡「同时命中 ≥2 个**分片**」。3 条负例（空串、`今天天气不错`、`hello world`）命中 **0**。

**`extract_shard` 定位失败抛 `ValueError` 而不是静默返回空**（`build-medag-skills.py:511/518/524/533/537`，五个 raise 点覆盖四种 include 规格 + 未知规格兜底）。这条是 §10.11「Workflow 偷正文」与 §10.12「留下空章节」两次教训的直接延伸——那两次的共同点是 `--check`、build、`validate-skills.py --both` **全部 EXIT=0**，格式断言全绿，错的是内容。分片场景里同一个坑更隐蔽：include 规格是人手写的字符串前缀（`L3:Phase 6:` 里那个尾冒号是为了和 `Phase 6.5` 区分），只要上游改一次标题措辞，前缀就匹配不上。若此时静默返回空串，`build_shard` 照样写出一个 frontmatter 合法、`name` 正确、长度 `<= 12000`、`title` 无半角冒号的文件——**test_outputs 的 5 条断言会全过**，而这一片其实什么内容都没有，模型加载后只会看到一个空壳。抛异常是唯一能让 build 当场停下的方式：宁可 build 失败，也不交付「格式完美的空片」。

**反向对照的设计：每条「0」都配一条「必须非 0」**。这轮全部结论都是 0 / 全过，而 §10.12 已经证明过「一个通过的用例可能压根没被调用」，所以 5 条断言各配一条反向对照：

| 被验证的结论 | 反向对照 | 实测 |
| --- | --- | --- |
| 9 片抽取长度全部符合基准 | 抽 `L3:Phase 999`（不存在的块）**必须抛异常** | 抛出，解析器有判别力 |
| 触发词重复 0 / 子串 0 | 已知存在的词 `write paper` **必须在 `owner` 表内** | 在表内（否则整张表是空的，查什么都是 0） |
| 9 片注入全部 `<= 12000` | 把上限改成 **1**，同一批文件**必须全部判超限** | 9 / 9 全部判超限 |
| 分片全部可被加载 | `医学论文写作` **必须命中 ≥1** | 1 命中（否则加载路径不通，后面所有用例集体失效） |
| 317 + 28 个样本同时命中 ≥2 分片 = 0 | 人工拼接两片的触发词 `研究选题` + `imrad` = `研究选题imrad`，**必须命中 ≥2 分片** | 2 命中（`discovery` + `draft`），证明红线检查有牙齿 |

第 3 条和第 5 条是关键：没有「上限=1 时全部超限」，就无法排除 `test_outputs` 因文件路径拼错而跳过全部断言；没有「拼接消息命中 2 片」，那个 **0** 就可能只是 `shard_hits()` 恒返回空列表。**先证明检查有能力报错，再相信它报的 0。**

**全量校验闸门**（`python skill_dev\tools\validate-skills.py --both`，`EXIT=0`）：5 项判别力自检全部**成功捕获**，二开层 21 个 skill（description 145~192），部署层 61 个，工具层 3 个 `.ps1`；**OK 580 / FAIL 0 / WARN 40**，结论「全部通过（40 条 WARN 均在基线内，不阻塞）」。WARN 数与 §10.11 / §10.12 持平**未上升**，故 `skill_dev\medag\warn-baseline.json` **未刷新**——40 条全部来自 marketplace 第三方 skill 的 description 超 200 字符与 `name` 不等于目录名，与本轮改动无关，不能借「更新基线」把数字洗白。

改动只在 `skill_dev\medag\triggers.json`（新增 `shards` 配置块 + `paper-writer.keywords` 补 `写论文` / `論文執筆`）、`build-medag-skills.py`（新增 `_shard_heads()` / `extract_shard()` / `build_shard()`、`assert_fm_safe()` 提取为母片与分片共用）、新增永久交付物 `skill_dev\tools\test_shard.py`，以及由 build 派生的 `data/skills/paper-writer-*.md`；`skill_dev\skills\**`（上游源）与 **medAg 后端代码均零改动**。

（本节记录的 `OK 580` 已被 §10.14 的 **676** 取代——分片进入部署层后校验条目数上升，`FAIL 0 / WARN 40` 不变。）

### 10.14 分片部署到 TRAE 侧：一致性校验从 FAIL 到 EXIT=0

**§10.13 的 8 个分片只活在 medAg 里，TRAE 侧根本没有它们**。`build-medag-skills.py` 的产物是扁平的 `data\skills\<name>.md`，只有 medAg 的 `SkillManager` 读；TRAE 读的是 `c:\Users\Administrator\.trae-cn\skills\<name>\SKILL.md` 这种目录形态。所以 §10.13 结束时「TRAE 会话里只加载 `paper-writer-draft`」这件事**结构上不可能验证**——那 8 个名字在 TRAE 的注册表里不存在。本轮补齐这条链路，并顺带解掉它引出的一致性校验失败。

**失败根因不是分片有问题，而是 `validate_identical()` 的遍历方向**。它以二开层为基准单向遍历到部署层：二开层每多一个目录，就要求部署层有一份**字节一致**的镜像。分片一旦落进 `skill_dev\skills\`，缺镜像就必然 FAIL。两条路——给分片加豁免，或把镜像补齐。前者是拿校验换绿色（§10.12 已经证明过「全绿但内容是错的」），所以只能选后者：**新增一个专门产出 TRAE 形态的生成器**。

**为什么不复用 `build-medag-skills.py`，而是新写第 7 个脚本 `build-trae-shards.py`**（159 行 / 5712 字节 / 无 BOM / 纯 LF）。两个生成器的目标形态和目标能力都不同，硬塞进一个脚本会让二者互相污染：

| 维度 | `build-medag-skills.py` | `build-trae-shards.py` |
| --- | --- | --- |
| 产物 | `data\skills\<name>.md`（扁平单文件） | `skill_dev\skills\<name>\SKILL.md`（目录形态） |
| frontmatter | 6 字段（含 `trigger` 等 medAg 专用） | 3 字段：`name` / `description` / `generator` |
| 正文 | 压到 `body_limit` **12000** 以内 | **不截断**，分片原文全量交付 |
| 适配说明 | 写入 `build_adapter_note()` 的能力声明 | **不写** |

**「TRAE 侧不写适配说明」是正确性要求，不是省事**。`build_adapter_note()`（`build-medag-skills.py:407`）声明的是「不能读文件 / 不能写文件 / 不能跑脚本 / 不能用 slash command」——这对 medAg 成立，因为 `research_agent._build_skill_context()` 只注入标题和正文，模型手里确实没有这些工具。但 TRAE 会话里这些能力**真实存在**。把同一段话复制过去，等于让模型对着自己有的工具说自己没有，直接把一段谎话写进 system 上下文。所以新脚本虽然通过 `importlib` 复用了 `bms.extract_shard` / `bms.split_frontmatter` / `bms.SRC_DIR` / `bms.TRIGGERS_FILE` / `bms.TRAE_SHARD_MARK`，却**刻意不引用** `bms.build_adapter_note`。

**两个生成器共用同一份 `shards` 配置和同一个 `extract_shard()`，所以分片边界天然一致**——这是复用 `bms` 而不是复制代码的真正收益：include 规格只有一处定义，改一次两侧同时生效，不存在「medAg 的 draft 和 TRAE 的 draft 内容不一样」这种漂移。

**同名目录 guard 用「识别」而不是「豁免」放行**。二开层现在同时存在 `paper-writer-draft` 这个目录（TRAE 派生物）和 `triggers.json` 里 `shards.paper-writer-draft` 这个配置项，`build-medag-skills.py` 原有的两道检查都会误报。改法是引入单一事实来源 `TRAE_SHARD_MARK = 'skill_dev/build-trae-shards.py'`（`:54`），由新脚本写进每个派生物的 frontmatter `generator:` 行，再让 guard（`:963-979`）用 `re.search(r'^generator: ...$', head, re.M)` 只放行带这个标记的目录：

```python
sd = SRC_DIR / n
if sd.is_dir():
    skf = sd / 'SKILL.md'
    head = skf.read_text(encoding='utf-8')[:600] if skf.exists() else ''
    if not re.search(r'^generator: %s\s*$' % re.escape(TRAE_SHARD_MARK), head, re.M):
        err(f'分片 {n} 与源目录 skill_dev\\skills\\{n} 同名，'
            f'且该目录不是 build-trae-shards.py 的派生物')
        continue
```

**手工新建的同名目录仍然报错**，收紧程度不降。另一处 `missing` 判定同理只加了 `and n not in shards`（`:892`），没有关掉整条检查。这两条新分支在分片目录生成**之后**的 `--check` 里才第一次被真正执行，实测都未触发。

**9 片交付体量**（`python skill_dev\tools\build-trae-shards.py`，`EXIT=0`；`desc` 上限 `DESC_LIMIT = 200`）。「交付文件」列是**整文件长度**（`build:107-108` 的 `'out': len(out_text)`，含 frontmatter 与三行导语），不是正文长度，两者差 131~188：

| 片 | 分片原文 | 交付文件 | `description` 长度 |
| --- | --- | --- | --- |
| `paper-writer-draft` | 10306 | 10720 | 54 |
| `paper-writer-polish` | 9519 | 9976 | 84 |
| `paper-writer-setup` | 9369 | 9782 | 49 |
| `paper-writer-guardrails` | 8572 | 9056 | 92 |
| `paper-writer-lit` | 8424 | 8844 | 56 |
| `paper-writer-team` | 7272 | 7670 | 41 |
| `paper-writer-discovery` | 6885 | 7306 | 52 |
| `paper-writer-ref` | 5777 | 6177 | 42 |
| `paper-writer-revise` | 4886 | 5322 | 71 |

分片原文合计 **71010**，交付文件合计 **74853**，与 §10.13 表中 9 片抽取合计**完全一致**（同一个 `extract_shard`）。`description` 实测 **41~92**（上界由第 9 片 `guardrails` 的 92 顶起），全部远低于 200，因此 `triggers.json` 只**新增**了 `paper-writer-guardrails` 一个条目，既有条目与 `DESC_LIMIT` 都未松动。描述里用全角 `触发短语：` 和 `、` 拼接，是为了避开半角 `": "`——它会迫使 YAML 加引号，而 `validate-skills.py` 把裸半角冒号列为 FAIL 项。

生成物样例（`skill_dev\skills\paper-writer-draft\SKILL.md`，前 11 行）：

```markdown
---
name: paper-writer-draft
description: 原著、病例报告、综述、系统评价、短篇来信五类稿件的分型起草流程。触发短语：imrad、起草正文、病例报告写作
generator: skill_dev/build-trae-shards.py
---

# 各类稿件正文起草

> 本技能由 skill_dev 从 `paper-writer` 分片派生生成，请勿手工编辑；要改内容请改 `skill_dev\medag\triggers.json` 的 shards 配置后重跑 `skill_dev\tools\build-trae-shards.py`。
> 本片覆盖：原著、病例报告、综述、系统评价、短篇来信五类稿件的分型起草流程。
> 完整原始技能包位于 `skill_dev\skills\paper-writer\`；其余阶段见同系列 `paper-writer-*` 技能。
```

**medAg 侧必须零字节漂移，这是本轮唯一的「不许动」硬指标**。改 `build-medag-skills.py` 有可能顺手改坏已交付的 9 个文件，所以动手前先把 `data\skills\paper-writer*.md` 的 9 个 SHA256 存成基线，改完重跑 build 再逐个比对——实测 **9 / 9 完全一致**（`A1513566…` discovery、`28D777E4…` draft、`3731DD19…` lit、`9BD45E05…` polish、`397D94A7…` ref、`DA3A3861…` revise、`1B13C898…` setup、`3771421F…` team、`A97B4448…` paper-writer）。guard 改动只影响「是否报错」，不影响任何一个字节的产出。

**跨层字节一致性**：`paper-writer-draft\SKILL.md` 在二开层与 TRAE 部署层的 SHA256 均为 `03CB9FCEE4FF2935C3FF1F7AA354F07A2EB4F2CEAD9A0C7002DC7B5971BBD68A`，`MATCH=True`。

**反向对照**（本轮结论同样全是「0 / 全过」，仍然逐条配一条必须非 0 的对照）：

| 被验证的结论 | 反向对照 | 实测 |
| --- | --- | --- |
| `--check` 不写盘 | 跑完 `--check` 后二开层目录数**必须仍是 21** | 21（真实生成后才变 29） |
| 8 片注入全部 `<= 12000` | `test_shard.py` 把上限改成 **1**，**必须全部判超限** | 8 / 8 判超限 |
| 部署层与二开层零差异 | 同一脚本 `-Mode local` **必须报出非 0 差异** | 12 项（8 片列为 `NEW … 无上游对应，纯自研 skill`） |
| 同名目录 guard 已放行 | 去掉 `generator:` 行的目录**必须报错** | 正则不匹配即 `err`，逻辑分支已实测执行且未误伤 |
| 新脚本产物合法 | `validate-skills.py --both` 的 5 项判别力自检**必须全部捕获** | 全部捕获 |

**全量闸门实测**（依次执行，全部 `EXIT=0`）。**注意：本表是「补片前」即 8 片那一轮的原始记录，按时点保留不改写；第 9 片 `guardrails` 落地后的整套复测数字见 §10.14.4。**

| 命令 | 关键输出 |
| --- | --- |
| `build-trae-shards.py` | 生成 8 个 TRAE 分片目录；分片原文合计 62438 |
| `build-medag-skills.py --check` | 29 个 skill；原生触发词基数 114；单片最大注入 11977（上限 12000）；分片最大 11672；正文合计 247824；超限 0；全部检查通过 |
| `test_shard.py` | 失败 **0** 项；反向对照「上限=1 时全部 8 片判超限（实际 8）」 |
| `sync-to-trae.ps1 -DryRun` | 待部署 29 个，跳过 0 个（8 片为 `[新增]`，`paper-writer` 为 `[覆盖] 92 个文件`） |
| `sync-to-trae.ps1` | deployed 29，skipped 0；TRAE skills 目录当前共 **69** 个（原 61） |
| `validate-skills.py --both` | **OK 676 / FAIL 0 / WARN 40**；「全部通过（40 条 WARN 均在基线内，不阻塞）」 |
| `diff-vs-upstream.ps1 -Mode deployed` | 差异条目合计 **0** |
| `diff-vs-upstream.ps1 -Mode local` | 差异条目合计 **12**（与本轮之前持平，8 片均为纯自研 NEW） |

OK 条目由 §10.13 的 **580** 升到 **676**（+96，来自二开层与部署层各多 8 个目录后新增的逐条断言），**FAIL 0**，**WARN 仍是 40 未上升**——所以 `skill_dev\medag\warn-baseline.json` **未刷新**，也没有给 `validate_identical` 加任何分片豁免。一致性校验失败是靠补齐镜像解决的。

**标准执行顺序**（重跑派生后同样适用；每一步都是幂等覆盖）：

```powershell
# 0. 仅在需要同步上游时执行；它只重建那 21 个上游目录，不动 9 个分片目录
.\skill_dev\tools\derive-from-upstream.ps1
# 1. 先出 TRAE 形态分片（母片正文来自二开层 paper-writer，故必须在派生之后、其余步骤之前）
python skill_dev\tools\build-trae-shards.py
# 2. 再出 medAg 形态；此时同名目录已带 generator 标记，guard 放行
python skill_dev\tools\build-medag-skills.py
# 3. 分片专项自测（含反向对照）
python skill_dev\tools\test_shard.py
# 4. 二开层 → TRAE 部署层
.\skill_dev\tools\sync-to-trae.ps1
# 5. 双层全量闸门，必须 FAIL 0
python skill_dev\tools\validate-skills.py --both
```

第 1 步必须早于第 2 步：`build-medag-skills.py` 的同名目录 guard 依赖 `generator:` 标记，标记由第 1 步写入；反过来跑会在首次执行时报「不是 build-trae-shards.py 的派生物」。第 1 步也必须晚于第 0 步：分片正文取自二开层 `paper-writer\SKILL.md`，派生会重建该文件。

**已知取舍**：`build-trae-shards.py` 里 `ROOT = Path(r'd:\d\solo\medAg')` 是硬编码绝对路径，与 `build-medag-skills.py` 的写法保持一致，但**不可移植**——换机器或改目录名要同步改这一行。当前保留原样，如需支持多环境应两个脚本一起改成基于 `__file__` 上溯，避免只改一个造成两侧路径不一致。

本轮改动清单：新增 `skill_dev\tools\build-trae-shards.py`；`build-medag-skills.py` 三处（`:54` 新增 `TRAE_SHARD_MARK`、`:892` `missing` 加 `and n not in shards`、`:963-979` 同名目录标记 guard + 过期注释重写）；新增派生物 `skill_dev\skills\paper-writer-*\SKILL.md` 8 个及其 TRAE 镜像。`triggers.json`、`warn-baseline.json`、`validate-skills.py`、`sync-to-trae.ps1`、`diff-vs-upstream.ps1`、`test_shard.py`、`data\skills\*.md` 与 **medAg 后端代码均零改动**。

#### 10.14.1 实测补记：`context: fork` 把母技能变成了子代理，不是竞争失败

在真实 TRAE 会话里实测「只加载 `paper-writer-draft`」时，发现了一个此前整节都判断错了的前提。原先 §10.13、§10.14 隐含假设是「母技能与 8 个分片同为内联 skill，靠触发词竞争谁被注入」。实测否掉了这个假设。

部署目录下 69 个 skill 逐个解析 frontmatter，带 `context: fork` 的**恰好只有 1 个**，就是 `paper-writer`：

```yaml
name: paper-writer
description: "Medical/scientific paper pipeline: literature search to submission-ready IMRAD manuscript (EN/JA). Triggers: ..."
context: fork
```

会话内的第一手观测：8 个分片全部出现在内联可用 skill 清单里，而 `paper-writer` **不在**——它出现在 `Task` 工具的子代理类型清单里，名字是 `skill_agent_paper-writer`。

| | 母技能 `paper-writer` | 8 个分片 |
|---|---|---|
| frontmatter | 3 字段，含 `context: fork` | 3 字段，无 `context`，含 `generator:` |
| 注册形态 | `Task` 子代理 `skill_agent_paper-writer` | 内联 skill |
| 正文何时进上下文 | 只进**子代理**的上下文 | 调用时进**当前**会话上下文 |
| 正文体量 | 71157（全部署 69 个中最大，是次名 `consulting-analysis` 32783 的 2.2 倍） | 单片最大 10575 |

结论是：母技能的 71157 字符**不可能**进主会话，分片与母技能根本不是竞争关系，而是被这个字段隔离在两个上下文里。这也回过头解释了 §10.11 之前测「`plan a paper on ...`」时那次行为异常——根子在 `context: fork` 这个字段，不在触发词。

两层加载分别量过：

- **元数据预载层**：69 个 `description` 合计 **15263** 字符，69 个正文合计 **610915**，比值 **2.50%**——常驻成本只有正文的 1/40。
- **正文注入层**：调用 `paper-writer-draft` 后，注入内容严格只有该分片（标题 + 3 行派生说明 + `### Phase 3: Drafting` + `#### 3-A`~`3-E`，止于 `Step 3.3-LT`），**无母技能内容、无第二个分片**。文件正文 **10575** 字符 / 纯抽取正文 **10306**，占母技能 **14.86%**。会话里看到的 `description` 与部署文件 `:3` 逐字一致。

反向对照排除了「探测失灵导致的假阴性」：5 个 `3-A`~`3-E` 锚点全部只命中 `draft`，但同一套锚点在母技能里 5/5 命中（证明检测有效）；片间标题重叠 **0**；8 片共 **82** 个标题全部溯源到母技能，外来 **0**。

**顺带印证了一处设计决定**：注入文本里写着 ``Read `templates/methods.md` with the `Read` tool``，而 TRAE 侧确实提供 `Read`。所以 `build-trae-shards.py` 刻意不复用 `build_medag_skills.build_adapter_note()`（该函数声明「无文件/脚本/斜杠命令访问能力」）是对的——照搬会往分片里注入一句假话。这一条从「设计论证」升级为「实测事实」。

#### 10.14.2 更正：覆盖率缺口是 12.25%，不是 9.2%

**本节记录的是「补第 9 片之前」的缺口诊断，按时点保留；缺口已在 §10.14.3 / §10.14.4 补掉，当前实测覆盖率是 99.79%。**

先更正我自己给出的错误数字。「差 6538 字符 / 9.2%」是拿**部署文件正文长度**（含每片的 `#` 标题和 3 行 `>` 派生说明）去减母技能正文，而 §10.13 记录的 62438 是**纯 `extract_shard` 输出**。两个基准混用了。用 `extract_shard` 本身重算：

| 项 | 值 |
|---|---|
| 母技能正文 | 71157 |
| 8 片抽取合计 | 62438 |
| 未覆盖 | **8719 字符 / 12.25%** |
| 覆盖率 | **87.75%** |
| 母技能标题总数 / 未覆盖标题数 | 91 / **14** |
| 未出现在任何分片中的非空行 | 176 行，合计 8488 字符 |

同时要说清 §10.13 那个 **99.8%** 为什么不能搬到 TRAE 侧：它是**medAg 侧的账**——medAg 里母片是一个平铺的 `data\skills\paper-writer.md`，`find_matching_skills()` 能命中它，未覆盖内容由它承载（该文件 `:100` 起就是 `# Paper Writer Skill`、`:104 ## Overview`、`:114 ### AI-for-Science Operating Model`、`:141 ### Supported Paper Types`）。TRAE 侧母技能被 fork 隔离，主会话取不到，所以当时诚实的数字是 **87.75%**。**这个缺口是 TRAE 侧独有的，medAg 侧不存在。**

> **更正（补片后回填）**：本节初稿把 medAg 侧那笔账写成 `(62438 抽取 + 8573 母片) / 71157`，这个写法是错的，8573 与 8286 从来不是同一个量——**8573（用 `extract_shard` 复测为 8572）是母片那 5 节的原文长度，8286 是 medAg 部署件里母片保留正文的长度**（去掉 `> 以上内联正文截止于…` 尾注；含尾注 8345）。把这两个数当同一个量相加，等于把同一批内容重复计了一次。第 9 片落地后这 5 节已由 `guardrails` 覆盖，正确的账就是 9 片抽取合计 **71010 / 71157 = 99.79%**，不再额外加母片那一份。另外声明一句：**8286 在第 9 片落地前后一字未变**，此前我说过「母片保留正文从 8573 降到 8286，被技能地图挤压」，那句话两处都错，特此撤回，没有任何回退发生。

缺口内容的性质是关键。14 个未覆盖标题：`# Paper Writer Skill`、`## Overview`、`### AI-for-Science Operating Model`、`### Supported Paper Types`、`## Workflow`、`## Section-Specific AI Guidelines`、`### What AI Should Do`、`### What AI Should NOT Do`、`## Status Tracking`、`## Resuming a Project`、`### Handling Mid-Project Changes`、`## Language Support`、`### English Papers`、`### Japanese Papers`。其中包含 💡 IDEA / 📊 DATA 两道人类主权闸、「AI must never originate a data point, participant, or result」、三条诚信护栏（预注册 / 新颖性核查 / 对抗式自审）与自主度档位。**这是安全与科研诚信约束，不是装饰性内容**，缺失是实质风险。

#### 10.14.3 处理方案：补第 9 片（**已落地**，复测见 §10.14.4）

用只读探针逐个试抽 5 个候选块，全部成功，且都用**现有已支持的 include 规格**，不需要给 `extract_shard` 加新语法：

| include 规格 | 抽取长度 |
|---|---|
| `L2:Overview` | 2592 |
| `L2:Section-Specific AI Guidelines` | 1042 |
| `L2:Status Tracking` | 3081 |
| `L2:Resuming a Project` | 1536 |
| `L2:Language Support` | 317 |
| **合并** | **8572** |

- 与现有 8 片**标题交集 = 0**，不会重复注入。
- 合并后仍抽不到的残余只有 **3 行 / 133 字符**：`# Paper Writer Skill`（L1 文档标题）、其下一句总述、以及空壳 `## Workflow`（该标题下正文已全部由 discovery/setup/lit/draft/polish/revise 分走）。这三行是结构性外壳，分片自带标题，无需搬运。
- 安全条款定位是决定性证据：`never originate a data point` 与 `What AI Should NOT Do` 在**现有 8 片中一个都没有**（`pre-registration`、`IDEA`、`DATA` 仅在 `discovery`、`ref` 里零散出现），而它们全部落在这第 9 片里。

所以选补片，不选其余两条路。**「不处理」不可接受**——缺的是诚信护栏，主会话拿不到就等于这些约束在 TRAE 侧失效；**「把内容塞进现有片」也不可取**——它会让 8 片里多片重复携带同一段约束，破坏 §10.13 建立的「片间标题重叠 0」不变量，并推高 `draft`（余量仅 328）越过上限。

补片的完整改动面（**已按此四项落地，每项后附实测结果**）：

1. `skill_dev\medag\triggers.json` 的 `shards` 块新增一个条目（含 `include` 上表 5 项、`description` 与触发短语），**这是数据不是代码**；→ 已新增 `paper-writer-guardrails`，`shards` 由 8 条变 9 条，既有 8 条**未改一字**；
2. 因两个生成器共用同一份 `shards` 配置，该条目会同时产出 TRAE 分片目录与 medAg 侧 `data\skills\paper-writer-*.md`，需复核 medAg 侧新增片与母片的内容重叠是否可接受；→ 已复核，见下文「medAg 侧重叠复核」；
3. `skill_dev\tools\test_shard.py` 的 `EXPECT` 字典新增一条基准（**这是新增断言，不是放宽容差**，容差 4 与那段「能挡住任何一整块丢失」的注释保持原样）；→ 已新增 `paper-writer-guardrails: 8572`，容差与注释原样未动；
4. 按 §10.14 的标准执行顺序整套重跑，闸门必须仍是 **FAIL 0**、`warn-baseline.json` 仍**不刷新**。→ 已整套重跑，`OK 688 / FAIL 0 / WARN 40`，基线文件未刷新，明细见 §10.14.4。

**medAg 侧重叠复核**（改动面第 2 项）：medAg 里母片 `paper-writer.md` 是平铺注入的，新片 `guardrails` 与它的标题交集为 **3 个**——`## Overview`（414 字符）、`### AI-for-Science Operating Model`（1527）、`### Supported Paper Types`（576），合计 **2517 字符**重叠。作为对照，母片与既有的 `discovery` 片标题交集是 **7 个**，比新片更多，所以这个量级在 medAg 侧本就是既有常态，不是第 9 片引入的新问题。两者**触发词交集 = 0、子串包含 = 0**，`find_matching_skills()` 不会因一句话同时命中母片和新片而双份注入。判定：可接受，不需要为 medAg 侧另做裁剪。

TRAE 侧覆盖率由 **87.75%** 升到 **71010 / 71157 = 99.79%**（9 片 `extract_shard` 合计，**不再叠加母片那一份**，理由见 §10.14.2 末尾的更正），残余仅前述 3 行结构性外壳（实测 147 字符）。`build-medag-skills.py`、`validate-skills.py`、`sync-to-trae.ps1`、`build-trae-shards.py` 与 **medAg 后端代码全部零改动**——本次落地只动了两个文件：`triggers.json`（数据）与 `test_shard.py`（新增断言）。

#### 10.14.4 第 9 片落地后的整套复测（全部 `EXIT=0`）

| 命令 | 关键输出 |
| --- | --- |
| `build-trae-shards.py` | 生成 **9** 个 TRAE 分片目录；分片原文合计 **71010**；全部检查通过 |
| `build-medag-skills.py` | **30** 个 skill（源技能 21 + 分片 9）；原生触发词基数 114；单片最大注入 **11977**（上限 12000）；分片最大 **11672**（`draft`）；正文合计 **257166**；超限 **0** |
| `test_shard.py` | 失败 **0** 项；`shards 声明 9 个派生分片，实际 9`；`9 片合计覆盖 71010 / 71157`；反向对照「上限=1 时全部 **9** 片判超限（实际 9）」 |
| `sync-to-trae.ps1 -DryRun` | 待部署 **30** 个，跳过 0 个 |
| `sync-to-trae.ps1` | deployed **30**，skipped 0；TRAE skills 目录当前共 **70** 个（原 69） |
| `validate-skills.py --both` | **OK 688 / FAIL 0 / WARN 40**；「全部通过（40 条 WARN 均在基线内，不阻塞）」 |
| `diff-vs-upstream.ps1 -Mode deployed` | 差异条目合计 **0**（30 个全 `SAME`，含新片 `guardrails`） |
| `diff-vs-upstream.ps1 -Mode local` | 差异条目合计 **12**（与补片前持平；9 片均为 `NEW … 无上游对应，纯自研 skill`） |

两处容易被误读的计数，先说清楚：

| 看起来不对的地方 | 实际原因 | 出处 |
| --- | --- | --- |
| `-Mode local` 仍是 **12** 而不是 13，虽然这轮多了一个 `NEW` | `NEW` 分支是 `continue`，**不计入 `$total`**；`$total` 只累加有上游对应者的文件级差异条目。9 个自研分片贡献 0，12 全部来自 `academic-paper-composer`(4) / `academic-paper-strategist`(5) / `paper-teach-experiment`(1) / `paper-writer`(2) 这 4 个改写过的上游 skill | `diff-vs-upstream.ps1:85-88` |
| `test_shard.py` 里 `guardrails` 基准写 **8572**，其余 8 片写「实测基准 N+1」 | 既有 8 条基准是当初按 `N+1` 录入的（容差 4 足以吸收），新增这条直接录了实测值。**不是笔误也不是放宽**——容差常量与「能挡住任何一整块丢失」的注释都原样未动 | `test_shard.py` 的 `EXPECT` |

**medAg 侧实际加载复现**（直接调 `backend\core\skill_manager.py`，不推算）：

| 项 | 值 | 说明 |
| --- | --- | --- |
| `data\skills` 下 `.md` 文件数 | **38** | — |
| 其中派生物 | **30** | 带 `GEN_MARK = 'skill_dev'` |
| 其中 medAg 原生技能 | **8** | `csr-writing`、`data-management-plan`、`literature-analysis`、`medical-writing-quality`、`protocol-writing`、`rwe-study`、`sample-size`、`sap-writing`（来自任务 A/B） |
| `SkillManager().load_skills()` | **38** | — |
| `list_skills()` | **38** | — |
| 文件数 − 加载数 | **0** | 这一项必须查：`load_skills()` 内部是 `self._skills[skill.name] = skill`，同名会静默覆盖，差值非 0 就说明有重名或解析失败 |
| 9 个 `paper-writer-*` 分片 + 母片 `paper-writer` | **全部在册** | — |

**触发词红线复测**（运行时口径）：

| 项 | 补片后 | 补片前 |
| --- | --- | --- |
| 在册 skill 数 | **38** | 37 |
| 触发词全量去重样本 | **317** | 312 |
| 其中分片自身贡献 | **28** | 23 |
| 「同时命中 ≥2 个分片」（全量样本集） | **0** | 0 |
| 「同时命中 ≥2 个分片」（分片样本集） | **0** | 0 |
| 反向对照 `研究选题imrad` | 正确命中 **2** 片（`discovery` + `draft`） | 同 |

反向对照命中 2 片，说明这项检查不是形同虚设。

#### 10.14.5 补记：8286 / 8345 / 8572 / 8573 四个数分别是什么

这四个数在前文多处出现过，量纲不同却长得像，我自己就把它们混用过一次（见 §10.14.2 末尾的更正）。这里一次性钉死，附当场复测值：

| 数 | 它是什么 | 怎么量出来的 | 属于哪一侧 |
| --- | --- | --- | --- |
| **71157** | 母技能 `paper-writer` 的**源正文全长** | `split_frontmatter` 后 `len(body)` | 二开层源文件 |
| **8573** | 母片那 5 节原文长度的**旧探针值**，见 `docs\superpowers\plans\2026-08-24-paper-writer-shard-delivery.md:29/193-194/444/454` | 拆分方案期的一次性探针，与 8572 只差 **1**，差在末尾换行的计法上；该探针脚本已不在，**以 `extract_shard` 的 8572 为准** | 历史值，**已废弃不再引用** |
| **8572** | 同样 5 节，用 `extract_shard` 复测的**权威值** | `L2:Overview` 2592 + `L2:Section-Specific AI Guidelines` 1042 + `L2:Status Tracking` 3081 + `L2:Resuming a Project` 1536 + `L2:Language Support` 317 = 8568，**加 4 个拼接换行**（`build-medag-skills.py:543` 是 `'\n'.join(out)`）= **8572** | TRAE 分片抽取口径，即第 9 片 `guardrails` 的基准 |
| **8286** | medAg 部署件 `data\skills\paper-writer.md` 里**内联的源正文前缀长度** | 源正文前 8286 字符整段出现在部署件正文中（复测 `True`）；截断点落在「Phase 0: Project Initialization」 | medAg 平铺注入口径 |
| **8345** | 同上，**含尾注**的长度 | 8286 + 2（一个空行）+ 57（尾注 `> 以上内联正文截止于「Phase 0: Project Initialization」，后续章节见上方章节地图。`，`build-medag-skills.py:664`）= **8345**，该组合整段出现在部署件中（复测 `True`） | medAg 平铺注入口径 |

**差异来源归结为一句话：8572/8573 是「母片那 5 个具名章节」的长度，8286/8345 是「母片正文从头截断到 12000 注入预算用尽处」的长度。前者按章节选取，后者按预算截断，选中的内容完全不是同一批。**

进一步的关键差别：

| 维度 | 8572（章节抽取） | 8286（前缀截断） |
| --- | --- | --- |
| 选取方式 | 按 `include` 规格定位 5 个 2 级标题及其子树 | 从正文第 0 字符起顺序保留，直到 `shrink_body` 撞上 `body_limit = 12000` |
| 内容位置 | 分散在全文各处（`Overview` 在前，`Language Support` 在文末） | 只有文档最前面那一段连续文本 |
| 是否含诚信护栏 | **含**（`What AI Should NOT Do`、`never originate a data point`、三条护栏都在这 5 节里） | **不含**（这些章节全在 8286 之后） |
| 与源正文的公共前缀 | **2 字符**（复测值，因为它以 `## Overview` 开头而非文档标题） | **8286 字符**（就是前缀本身） |
| 用途 | 第 9 片 `guardrails` 的抽取内容与 `test_shard.py` 基准 | medAg 母片能直接喂给模型的正文部分 |

所以当初写成 `(62438 抽取 + 8573 母片) / 71157` 是把两种口径当成同一个量相加：8286 那部分内容本身已经被 `discovery` 等前几片抽走过一遍，再加 8573 等于重复计数。**正确的账只有一种口径**：9 片 `extract_shard` 合计 **71010 / 71157 = 99.79%**。

还要说清一件事：**8286 在第 9 片落地前后一字未变**（前后均复测为源正文前 8286 字符整段命中）。母片的 `shrink_body` 预算、章节地图与注入长度 11530 都没动，第 9 片是**新增**一个 skill 文件，不从母片里拿走任何东西。此前我说过「母片保留正文从 8573 降到 8286，被技能地图挤压」，两处都错，已在 §10.14.2 撤回，没有任何回退发生。

#### 10.14.6 归因链：怎么证明主会话看到的护栏来自第 9 片而不是母技能

§10.14.1 到 §10.14.5 全部是**离线**证据——读文件、量长度、比字节。这些能证明分片**被正确生成**，但证明不了它**被真正加载**。补第 9 片的立项理由（母技能带 `context: fork`，护栏进不了主会话）在此之前一直停在推理层面。这一节记录把它变成实测的方法。结项记录在 `docs\superpowers\plans\2026-08-24-trae-shard-deploy.md` 的「真实会话触发验证」一节（遗留事项 2）。

**难点不在于观察到护栏文字，而在于排除另一个来源。** 母技能 `paper-writer` 自己也含这些文字，如果它的正文能进主会话，那么「看到护栏」就同时被两个假设解释，观察值为零。所以必须**先**把归因条件固定下来，**再**去调用——顺序反了就变成先看结果再编理由。

三个条件当场复测（本次复核值，非引用旧值）：

| 条件 | 实测结果 | 取证方式 |
| --- | --- | --- |
| 母技能被 fork 隔离 | 扫 TRAE 侧 10 个 `paper-writer*/SKILL.md`，`^context:` **仅 1 处**：`paper-writer\SKILL.md:4` 的 `context: fork` | grep `^context:\|^generator:`，返回 10 行：1 行 `context: fork` + 9 行 `generator:` |
| 9 个分片均不带 `context` | 9 片 `:4` 全为 `generator: skill_dev/build-trae-shards.py`；探针 `split_frontmatter` 复核第 9 片 `含 context = False` | 同上 grep + 探针 |
| 锚点串可唯一归因 | 每个锚点仅出现在「第 9 片 + 母技能」**2 个文件**，各 1 次 | 逐锚点 grep 全目录计数，均为 `2 files / 1 each` |

**三条同时成立 ⇒ 母技能正文被隔离在子会话，取不到；故锚点若出现在主会话，只能来自第 9 片。** 归因链闭合。

锚点的选法也是刻意的：四个锚点跨全片分布，其中一个取**正文末行** `- 論文の書き方ガイドが別途ある場合は参照のこと`。若尾部被截断，这一个必然缺失——即设计成**可被证伪**，而不是只挑必定命中的串。实测四个锚点在主会话返回正文中各命中 1 次，含末行。

反向检查同样做了：grep 第 9 片查 `Phase 0/1/2/3` → **无匹配**，说明没夹带母技能其他阶段章节，不存在「因为多装了东西才碰巧命中」的情况。

一处必须交代的异常：初测 `extract_shard(...) in 部署件正文` 返回 `False`。逐节拆查后定位在 `L2:Language Support`（317 字符）——抽取结果比部署件多出恰好 1 行空字符串，根因是 `build-trae-shards.py:100` 的 `out_text = '\n'.join(lines).rstrip() + '\n'` 做了行尾规范化。改用 `got.rstrip()` 复测为 `True`，**内容零丢失**，非缺陷。完整拆查表见计划文档同节。

这一节的方法论可复用到其余 8 片：**先固定归因条件，再选一个位于内容末端的可证伪锚点，再做反向溢出检查。** 三个只读探针用后已删，未落在工作区。

## 10.15 路径解析模块 `medag_paths.py` / `medag-paths.ps1`

工具层原先在 7 个文件里散落 **13 处**机器相关绝对路径（10 处仓库根 `d:\d\solo\medAg`、3 处 TRAE 目录 `c:\Users\Administrator\.trae-cn\skills`），换机器即失效。现已全部收敛到这两个同源同规则的模块，`tools\` 下再 grep 这两个字面量为 **0 处**。

### 解析优先级（三层回退，逐层降级）

| 优先级 | 来源 | 用途 |
| --- | --- | --- |
| 1 | 环境变量 `MEDAG_ROOT` / `MEDAG_TRAE_SKILLS` | 临时覆盖，不落盘 |
| 2 | `skill_dev\medag\config.json` 的非空字段 `repo_root` / `trae_skills_dir` | 目录布局特殊时手工指定 |
| 3 | 自动推导 | **默认路径，无需任何配置** |

推导规则：两个模块都固定位于 `<repo_root>\skill_dev\tools\`，故仓库根 = 自身位置上溯两级（`Path(__file__).resolve().parent.parent.parent` / `$PSScriptRoot` 两次 `Split-Path`）；TRAE 目录 = `%USERPROFILE%\.trae-cn\skills`。所以**换机器不用改任何东西**，`config.json` 两个字段留空即表示走推导，空串与纯空白都算「未设置」。

`config.json` 缺失或 JSON 损坏时**静默降级**到推导，不抛异常——推导本身就是可用默认值，不该为一个可选文件让全部脚本挂掉（PowerShell 侧另给一条 `Write-Warning`）。

### 引入方式与暴露的名字

```python
# Python：4 个 .py 脚本均如此引入
sys.path.insert(0, str(Path(__file__).resolve().parent))
import medag_paths as _P
ROOT = _P.ROOT            # 另有 SKILL_DEV / SRC_DIR / UPSTREAM_DIR / PATCHES_DIR
                          # MEDAG_DIR / TRIGGERS_FILE / WARN_BASELINE_FILE
                          # OUT_DIR / TRAE_SKILLS / TOOLS_DIR
```

```powershell
# PowerShell：3 个 .ps1 脚本均如此引入
. (Join-Path $PSScriptRoot 'medag-paths.ps1')
# 可用：$MedagRoot / $MedagSkillDev / $MedagTrae / $MedagToolsDir
```

### 四个必须知道的约束

1. **`$ROOT` 指 `skill_dev`，不是仓库根。** 三个 `.ps1` 里的 `$ROOT` 派生出 `$UP`（upstream）、`$SRC`/`$DST`（skills）、`$PATCH`（patches），全在 `skill_dev` 下。故模块把 `$MedagSkillDev` 与 `$MedagRoot` **分开暴露**，改这些脚本时要用前者。
2. **`validate-skills.py` 走 `str` 契约。** 该文件只 import `io/json/os/re/sys`，**没有 `pathlib`**，五个路径常量全部经 `os.path.join` / `os.listdir` / `open()` 消费。故用 `_P.s(...)` 把 `Path` 转 `str` 后赋值，调用方类型假设零改动。
3. **新增 `.ps1` 必须带 BOM。** `validate_tools()` 断言 `tools\` 下每个 `.ps1` 均为 UTF-8 带 BOM，`medag-paths.ps1` 亦然。这也是闸门 OK 条目数由 688 变为 689 的唯一原因（`.ps1` 数 3→4，多一条 BOM 校验），FAIL 与 WARN 均未变。

   > **附注（2026-08-25 自查）：`validate_tools()` 的职责边界仅此一条，不要外推。**
   > 实测 `validate-skills.py:264-276`，该函数只做两件事：断言 `.ps1` 至少 1 个、断言每个 `.ps1` 带 BOM。
   > 它**不检查 `.py` 脚本放在哪里**（全文搜 `.py` 位置校验零命中）。
   > `medag_paths.py` docstring 曾写「全部脚本同放 `tools/` 的约定由 `validate_tools()` 守着」，
   > 部署计划又转述了一次——两处均为错误表述，现已更正。该约定现由
   > `assert-premises.py` 的 **P13** 断言真正守着（见 §10.16）。
4. **不要用 `Join-Path` 拼接覆盖值。** PowerShell 的 `Join-Path` 会校验驱动器是否存在：把 `MEDAG_ROOT` 设成 `X:\fake\root` 这类不存在的盘符时，它抛 `DriveNotFound` 并**返回空值**，于是 `$MedagSkillDev` 静默变成空字符串，一路带到 `$UP`/`$SRC`/`$DST`/`$PATCH`——比直接报错难查得多。故模块先 `Test-Path -LiteralPath` 校验再用 `[IO.Path]::Combine`（纯字符串拼接，不触发驱动器校验）。Python 侧 `Path()` 不做存在性校验，本身不会踩这个坑，但为保持两侧行为同源，`medag_paths.py` 也对**被覆盖过**的 `ROOT` 做了 `is_dir()` 校验并抛 `RuntimeError`（推导值必然存在，不校验）。

> 这一条是实测优先级链时才暴露的：默认路径永远走不到它（`D:` 存在），只有显式覆盖到坏盘符才触发。

### 改动后的验收结果

`test_shard.py` 失败 0 项、9 片合计 71010 / 71157；`build-trae-shards.py --check` 9 片全部通过；`build-medag-skills.py --check` 30 skill、最大 11977、超限 0；`diff-vs-upstream.ps1 -Mode deployed` 合计 0、`-Mode local` 9 NEW 合计 12；`validate-skills.py --both` OK 689 / FAIL 0 / WARN 40。除上述 +1 外全部与改动前逐项一致，基线文件未刷新。

## 10.16 前提断言脚本 `assert-premises.py`

两份计划文档（`docs\superpowers\plans\` 下的部署计划与交付计划）末章各有一份「本结论依赖的前提」清单，逐条写明结论成立所依赖的可观测事实及其**文档声明值**。清单本身是静态文本，会随代码演进而悄悄失真。本脚本把这些前提逐条翻成可执行断言，**实测值偏离文档声明值即报错退出**，让文档债从「靠人记得复核」变成「跑一条命令就暴露」。第三组断言（`R1–R8`）把本 README 自身的声明也纳入同一机制，见下文「README 组」。

```powershell
# 跑全部三组
$env:PYTHONIOENCODING='utf-8'; python 'd:\d\solo\medAg\skill_dev\tools\assert-premises.py'
# 只跑指定组，开关可叠加（如 --deploy --readme）
python 'd:\d\solo\medAg\skill_dev\tools\assert-premises.py' --deploy
python 'd:\d\solo\medAg\skill_dev\tools\assert-premises.py' --delivery
python 'd:\d\solo\medAg\skill_dev\tools\assert-premises.py' --readme
```

退出码：`0` = 全部通过（含 `MANUAL` / `SKIP`），`1` = 有 `FAIL`，`2` = 参数错误。未知开关直接以 2 退出，不会被当作「无参数」而静默跑全部——早期版本用 `'--delivery' not in args` 反向互斥选组，既在加入第三组后失效，也会把拼错的开关当成无参数。

### 覆盖范围与四状态语义

共 **28 条**断言：部署计划 **P1–P13** + 交付计划 **P1–P7** + README 声明 **R1–R8**。每条输出一行，含编号、简述、期望值、实测值。

| 状态 | 含义 | 退出码影响 |
| --- | --- | --- |
| `PASS` | 实测值与文档声明值一致 | 无 |
| `FAIL` | 已偏离，文档或代码有一方需要订正 | **exit 1** |
| `SKIP` | 该前提已被后续变更消解，保留行号以维持清单完整性 | 无 |
| `MANUAL` | 无法静态断言，只能人工核 | 无 |

当前终态：**26 PASS, 0 FAIL, 1 SKIP, 1 MANUAL, exit 0**。`MANUAL` 是部署 P1（上游基线未变，完整验证要跑 `diff-vs-upstream.ps1`），`SKIP` 是交付 P5（分片只在 medAg 侧，已随 TRAE 侧部署消解，见该文档 D2）。README 组 8 条全部可自动判定，无 `MANUAL` / `SKIP`。

### 两条设计约定

1. **期望值锚定文档声明值，不锚定最新实测值。** 否则脚本会自动「跟随」漂移，报警能力归零——那就只是一个复读机。文档写 200 就断言 200，代码改成 300 时必须 FAIL，由人来决定是改回代码还是订正文档。
2. **行号类前提只查内容特征，不查行号。** 无害的上下移动会让行号断言持续误报，故断言查的是「`DESC_LIMIT = 200` 这个赋值是否存在」而非「它是否在第 42 行」。行号漂移改由两份文档的 **D 系列**登记。

### 两次已经奏效的实例

- **首跑即抓出一处 errata**：部署 P3 声明 `derive-from-upstream.ps1` 内 `Remove-Item` 有 2 处，实测 **3** 处（第三处在 `Copy-Skill` 函数体外，负责 `.github`）。文档已按 errata 方式订正，断言期望值现为 3 并附「文档原写 2」。
- **P13 暴露出一条无人守的地基约定**：「全部工具脚本同放 `tools\`」是三层回退里「仓库根 = 脚本自身位置上溯两级」这一推导的前提，此前 `medag_paths.py` docstring 与部署计划都声称它由 `validate-skills.py` 的 `validate_tools()` 守着——读实现后确认**不成立**（该函数只校验 `.ps1` 的数量与 BOM，完全不检查 `.py` 放在哪里，见 §10.15 约束 3 附注）。也就是说这条地基约定此前实际无人守。P13 补上了这个缺口：检查 `skill_dev\` 顶层与 `medag\` 下无 `.py`/`.ps1` 散落、`tools\` 内无异物；**刻意排除 `skills\` 与 `upstream\`**——那里的 `.py`（实测 `skills\` 下 11 个）是上游 skill 自带资源，不属工具层，若不排除会永久 FAIL，断言随即失去意义。

  > **2026-08-25 补：这条断言自己也有过覆盖空洞，并且是被它守护的对象踩穿的。** 新建 `tools\hooks\`（见下文「自动触发」小节）放入两个文件后，P13 仍 PASS——原实现用非递归的 `iterdir()`，子目录被整体跳过，「`tools\` 内无异物」这句话实际只覆盖第一层。同时 `install-hooks.ps1` 照抄了「上溯两级 = 仓库根」的惯例，而它在 `tools\hooks\` 里深一级，两级实测只到 `skill_dev\`——**正是 P13 声称守护的那条地基，第一个踩穿它的是新增脚本自己**。修法：检查范围从三条扩到四条，遍历改 `rglob('*')`，新增第 4 条「`tools\` 子目录里的 `.ps1`，上溯两级须仍等于仓库根，否则必须 dot-source `medag-paths.ps1`」；无扩展名一并放行，因为 git 钩子必须无扩展名。断言总数仍是 27 条（加强既有条目而非新增），已做负向注入验证：植入一个 `.txt` 与一个照抄两级的 `.ps1`，两条新检查分别点名违规文件并 FAIL。

所以这个脚本的作用不止于防漂移，它还能反向暴露文档里的**虚假保护机制声明**——「这件事有人守着」这类断言，写下来很容易，但只有翻成可执行代码时才会被迫核实。

### README 组（R1–R8）：把本文档自己也锁进闭环

前两组校验的是「计划文档末章列出的前提」，本组校验的是**本 README 自身的声明**。选题标准只有一条：**可机器复算，且已经或很可能失准**。纳入的 8 条及其入选理由：

| 编号 | 断言内容 | 为什么值得断言 |
| --- | --- | --- |
| `R1` | §四 的标题中文数字、`现有 N 个文件`、`.ps1` 数、`.py` 数 四个声明值 = `tools\` **顶层**实测四元组；并**递归**检查每个脚本名（含子目录，如 `hooks\`）在正文出现 | 这个计数已两次过时（7 → 9 → 10），每次都是靠人撞见。附带的文件名集合检查比单纯比数字更强：**换名字而总数不变也会被抓到**。计数与清单的范围刻意不同：§四 讲的是「工具脚本」本身，git 钩子不算，故不进这个数；但子目录也不能成为文档盲区，故清单核对递归（2026-08-25 改，已负向注入验证） |
| `R2` | 正文出现的 `§10.x` 引用集 ⊆ 实际章节标题集，差集非空即 FAIL | §10.16 曾被 §四 悬空引用过（真实事故，靠人工校对才发现） |
| `R3` | 上文「共 **28 条**断言」= 脚本内 `DEPLOY_ASSERTS + DELIVERY_ASSERTS + README_ASSERTS` 三个列表长度之和 | **闭环的锁扣**。此后任何人增删断言而不改本节，跑一次即 FAIL |
| `R4` | §10.15 记的 `validate-skills.py --both` OK 689 / FAIL 0 / WARN 40 = 实跑结果 | 689 是由 `.ps1` 数推导出来的，工具层每次增减即失准。本条是唯一需实跑外部脚本的断言，实测约 2.4 秒，成本可接受 |
| `R5` | README 自身无 BOM、`CR` 0 处、替换字符 `U+FFFD` 0 处 | §四 为其他文件立了两条编码约定，却没人校验立约定的这份文档自己 |
| `R6` | §四 漂移标注里「`$DST` 仍是 4 处」的计数结论 + 无对 `$DST` 的整体删除语句 | 该结论支撑「派生脚本不会误删」这一操作安全判断，比行号本身重要 |
| `R7` | 脚本 `GROUPS` 注册表里的每个开关都在本节正文出现 | 防「脚本支持三组、文档只写两组」——即本次改动前的实际状态 |
| `R8` | §六 声明的「共 N 处，全在 `derive-from-upstream.ps1` 内」= 该脚本实测 `throw` 行数 = `throw-probe.py` 内 `brk_` 函数数 − 1（减去 `already-ok` 正向对照） | **三方一致性**，比前几条的两方比对更强。「7 条 throw 已全部负向验证」这句话有两种失真方式：加一处 throw 而不加用例，声明就成了空话；删一条用例而不改文档同理。三方同时断言把两种都堵死（见 §10.17） |

**R3 的方向不能反。** 期望值必须取 README 声明值、实测值取 `len()`；若反过来让 README 自动跟随脚本，报警能力立刻归零，与设计约定 1 同理。

首次实跑的结果正是 `R3` FAIL（声明 20 / 实测 27）与 `R7` FAIL（本节当时无任何开关记载）——两条都是**预期的真报警**，说明锁扣确实咬合，随后按报警订正了本节。

### 自动触发：`pre-commit` 钩子

钩子本体在 `tools\hooks\pre-commit`（`sh` 脚本，git 用自带的 `usr\bin\sh.exe` 执行，与 WSL 的 `bash.exe` 无关）。安装：

```powershell
powershell -File 'd:\d\solo\medAg\skill_dev\tools\hooks\install-hooks.ps1'
```

**放在版本化目录而非 `.git\hooks\`，是刻意的。** `.git\` 不受版本控制，拷进去的钩子不随克隆传播、换机器即丢、改动也无法 review。改用 `core.hooksPath` 指向 `skill_dev/tools/hooks`，钩子本体跟着仓库走，每台机器只需跑一次那行配置。

钩子行为（四条路径均于 2026-08-25 在临时仓库端到端实测）：

| 情形 | 行为 | 实测 |
| --- | --- | --- |
| 断言全绿 | 打印「前提断言全部通过」，放行 | commit 成功，退出码 0 |
| 有 `FAIL` | 打印失效行 + 「提交已阻断」，**拦下提交** | 退出码 1，提交数保持 0 |
| `--no-verify` | 钩子完全不执行 | commit 成功 |
| 断言脚本缺失 | 打印警告后**放行**，不阻断 | commit 成功 |

最后一条是有意的取舍：钩子找不到脚本时选择放行而非拦截。理由是「工具链不完整」不等于「代码有问题」，用前者阻断提交会让人第一反应去加 `--no-verify`，一旦养成习惯，真报警也会被同一个动作跳过。

上表四条是在临时仓库里逐条构造出来的。2026-08-25 钩子在本仓库启用后，另做了一次**生产仓库内的真实触发**实测：在索引为空的状态下执行 `git commit -m ...`，输出顺序为「`pre-commit: 跑前提断言 assert-premises.py ...` → 全量 27 条逐行结果（`25 PASS, 0 FAIL, 1 SKIP, 1 MANUAL`）→ `pre-commit: 前提断言全部通过。` → git 自己的 `nothing added to commit`」，整条命令退出码 1、提交数仍为 0。（该次实测发生在 `R8` 补入之前，故记录里的条数为当时的 27 条 / 25 PASS；`R8` 补入后同一路径的输出为 28 条 / 26 PASS，钩子行为不变。原始记录不改写，见 §10.16 与 §10.17。）

这里要把两件事分清，否则容易读成「钩子把提交拦了」：**退出码 1 来自 git 本身**（无暂存内容时 git 拒绝建提交），钩子已经跑完并放行了——放行是「前提断言全部通过」这句以及它之后 git 继续往下走这个事实证明的。选这个探针正是因为它零副作用：能确认「钩子确实被 `git commit` 调起、能在真实仓库里跑通全量断言、通过时不阻断」，又不会往一个尚无提交的仓库里塞进一个用于测试的提交。上表「commit 成功，退出码 0」那一格描述的是有暂存内容时的完整路径，其证据仍来自临时仓库。

安装器 `install-hooks.ps1` 的两条路径也已实测：**非 git 仓库时打印引导并 `exit 1`**（不代跑 `git init`，理由见下节局限第 1 条）；**真仓库时 `exit 0`**，写入后**回读** `git config --get core.hooksPath` 校验，值不符即报错——不把「写入命令没报错」当成「配置已生效」。

写这个安装器时踩了两个坑，都记在脚本注释里，一并写在此处以免复现：

- **仓库根不能照抄「上溯两级」。** `tools\` 下各脚本用 `$PSScriptRoot` 上溯两级得到仓库根，但本脚本在 `tools\hooks\`，深一级。实测两级只到 `skill_dev\`，三级才是仓库根。修法不是改写死三级——那等于把路径推导规则复制到第二处，还绕过了 `MEDAG_ROOT` / `config.json` 覆盖；而是 dot-source 上一级的 `medag-paths.ps1` 取 `$MedagRoot`，让仓库根始终只有一处定义。这条教训已固化为 P13 的第 4 条机器校验。
- **`$ErrorActionPreference='Stop'` 会吞掉引导文字。** PowerShell 5 下原生命令往 stderr 写东西会被升级成终止错误（`NativeCommandError`）。实测后果：非仓库时 `git rev-parse` 的 `fatal: not a git repository` 让脚本在探针那一行直接崩掉，下面整段「不代跑 `git init` 及其代价」一个字都没打印，用户只看到一段红色调用栈——恰好把这个脚本最该说清的那件事吞掉了。修法：所有原生 git 调用走 `Invoke-Git` 包装，内部局部降级为 `Continue`、`2>&1` 收集输出，只取退出码和文本。

**别把它当强制闸门。** `git commit --no-verify` 可以完全绕过，这是 git 的设计，钩子内部无法封堵；`core.hooksPath` 是本机配置，不随仓库走，重新克隆后要再装一次。所以它降低的是「忘了跑」的概率，不是「不想跑」的概率——这两件事不要混为一谈。

### 局限（不要高估它）

- **触发点已建立并已启用。** 2026-08-25 前本节记「目前没有 pre-commit 钩子或 CI（本仓库非 git 仓库）」，后改记「已提供钩子与安装器，但仓库尚未建立、故钩子未启用」——两句均为时点记录，保留于此。**同日仓库已建立（`git init`，分支 `master`）、`install-hooks.ps1` 已跑通，`core.hooksPath` 回读为 `skill_dev/tools/hooks`，钩子现处于生效状态。** 但仍无 CI，且钩子可被 `--no-verify` 跳过、需每机安装。建仓库这一步推翻了交付计划 P6 的原命题（该条原断言的正是「本仓库非 git 仓库」），已按「原命题降为时点记录、断言改写为后继前提」处置——现断言的是「无待合并/清理的 feature 分支」，即原命题当初真正承重的那件事（详见该函数 docstring 与交付计划 P6 行）。`install-hooks.ps1` 至今仍刻意不代跑 `git init`：这是不可逆动作，应由人显式决定。
- **只覆盖三处显式声明**：两份计划文档末章的前提清单，加本 README 中上表列出的 8 项。README 其余段落的叙述性内容、以及两份计划文档正文（非末章清单）仍无断言覆盖。
- `MANUAL` 与 `SKIP` 各 1 条，即 28 条里真正自动化的是 26 条。

### 维护约定

两份计划文档的前提清单**只增不删**：某条失效时保留原行、在 D 系列登记漂移，避免破坏清单编号与既有引用。**新增前提时必须同步在本脚本增加对应断言函数**并挂入 `DEPLOY_ASSERTS` / `DELIVERY_ASSERTS` / `README_ASSERTS`，否则清单会重新退化成无人校验的静态文本。增删任一列表后，还须回来订正本节的「共 N 条」与终态数字，否则 `R3` 会 FAIL——这是刻意设计的，不是缺陷。

## 10.17 失败分支负向探针 `throw-probe.py`

§六 列了 `derive-from-upstream.ps1` 的 7 处 `throw`，并声称它们**已全部实测抛错**。这种声明最容易变成空话：失败路径平时不会被走到，改了脚本也不会有任何症状。本脚本把那 7 条的验证过程固化下来，可随时复跑。

```powershell
# 跑全部 8 个用例，结束后自动删除临时沙箱
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONUTF8='1'
python 'd:\d\solo\medAg\skill_dev\tools\throw-probe.py'
# 保留沙箱目录（某个用例 FAIL 时用来看现场）
python 'd:\d\solo\medAg\skill_dev\tools\throw-probe.py' --keep
```

退出码：`0` = 全部通过，`1` = 有 `FAIL`，`2` = 环境不满足（派生脚本或源目录不存在）。未知参数以 2 退出。

### 8 个用例

前 7 条为负向（期望退出码 1 且报错文案含可定位信息），第 8 条为正向对照：

| 用例 | 施加的最小破坏 | 期望 |
| --- | --- | --- |
| `:53` fstring 模式全失配 | 把 `gap_analysis.py` 待修那行改成上游改名后的形态 | exit 1，文案含 `fstring-fix` |
| `:72` 目标文件缺失 | 删掉 `paper-writer-skill\references\hook-compatibility.md` | exit 1，文案含 `missing` |
| `:103` trae-note anchor 失配 | 改掉 `SKILL.md` 里的 `レッドチーム` 表格锚点 | exit 1，文案含 `trae-note` |
| `:119` 补丁目录名不对应 skill | 新建 `patches\no-such-skill-xyz\replace.json` | exit 1，文案点名该目录 |
| `:129` `replace.json` 的 `file` 不存在 | 把规则的 `file` 改成不存在的路径 | exit 1，文案点名该文件 |
| `:138` `find` 未命中且 `replace` 也不在 | 换成不存在的 `find` / `replace` 并去掉 `expect` | exit 1，文案含「人工核对」 |
| `:141` 命中数与 `expect` 不符 | 把 `expect` 改成 99 | exit 1，文案含「期望」 |
| **[对照]** `already-ok` 幂等分支 | 把上游文本**预先改成**补丁的 `replace` 值 | **exit 0**，走 `already-ok`，`patch-replace` 计数减一 |

最后一条不是凑数。7 条负向用例都在制造「补丁对不上」的场景，而「补丁已经打过了」在派生脚本里走的是完全不同的分支且必须放行——只测负向，很容易改出一个「任何不精确匹配都报错」的脚本，把幂等性一起毁掉。对照用例实测输出 `patch-skills: 4  patch-replace: 3  patch-files: 0`（比基线的 4 少一次替换）且退出码 0，确认幂等分支未被误伤。

### 为什么必须在隔离沙箱里跑

派生脚本的 `Copy-Skill` 内含 `Remove-Item $target -Recurse -Force`，直接在仓库里跑探针会整目录重建 `skills\`。隔离做法：

1. `tempfile.mkdtemp(prefix='medag-throw-probe-')` 建沙箱，把 `upstream\` 与 `patches\` 各复制一份为 `pristine\` 快照；每个用例前从快照整目录还原，用例之间互不污染。
2. **只给子进程设 `MEDAG_ROOT`**（`env['MEDAG_ROOT'] = str(SBX)`），本进程自身的 `medag_paths` 仍指向真实仓库——派生脚本的源码要从那里取。`medag_paths` 在 import 时求值，本进程改环境变量已经来不及，这是唯一正确的次序。
3. 破坏点**只允许落在 `upstream\` 或 `patches\`**。改 `skills\` 无意义：它每轮都被整目录重建。

另有两处平台细节，改动时容易踩回去：

- **`shutil.rmtree` 需要 `onerror` 钩子。** 上游三个目录是真 git checkout，`.git\objects\pack\*.idx` 带只读位，直接删会 `WinError 5`；钩子里 `os.chmod(path, 0o700)` 后重试。
- **PowerShell 的 stderr 必须按 UTF-8 解码。** 中文错误文案是 UTF-8 字节，按 gbk 解会得到乱码，导致「文案命中」检查假阴性——早期版本正因此少判了 2 条。

### 实测记录与 R8 联动

2026-08-25 固化后实跑：**`TOTAL: 8 PASS / 0 FAIL`、exit 0**，7 条负向的报错分别定位到 `derive-from-upstream.ps1` 的 `:53` / `:72` / `:103` / `:119` / `:129` / `:141` 各处；跑完沙箱自清理（Temp 下 `medag-throw-probe-*` 计数为 0），`git status` 无新增条目。

探针保持 `.py` 而非 `.ps1` 是有意的：`validate-skills.py` 的 `validate_tools()` 只对 `.ps1` 做数量与 BOM 校验，新增 `.py` 不会扰动 `--both` 的 OK 计数（见 §10.15 约束 3 附注）。

**增删用例时必须同步三处**：§六 的 throw 清单、本节表格、以及 `assert-premises.py` 的 `R8`。R8 断言的是「§六 声明的条数 == 派生脚本实测 `throw` 行数 == 探针 `brk_` 函数数 − 1」，只改其中一处即 FAIL（见 §10.16）。

