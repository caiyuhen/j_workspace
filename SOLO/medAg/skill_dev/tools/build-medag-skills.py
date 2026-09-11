# -*- coding: utf-8 -*-
"""
build-medag-skills.py —— 由 skill_dev/skills 生成 medAg 侧可调用的 skill 副本。

背景（实测结论，不是推测）：
  * medAg 的 backend/core/skill_manager.py 只扫描 data/skills，
    且靠 frontmatter 的 trigger 字段做「全小写子串匹配」；
    trigger 缺失时 SkillInfo.matches() 恒为 False。
  * skill_dev/skills 下的 21 个 skill 是 TRAE 规范（靠 description 语义匹配），
    没有 trigger 字段，因此即使拷进 data/skills 也永远不会被激活。
  * medAg 的 frontmatter 解析是手写的 line.partition(":")，不是 YAML：
    值里出现半角冒号会被静默截断，出现换行会直接丢字段。
  * research_agent._build_skill_context() 会把命中 skill 的**完整正文**
    注入系统提示词，paper-writer 正文实测 71157 字符，必须压缩后再注入。

本脚本做的事：
  1. 读 skill_dev/medag/triggers.json 取 title / description / 触发关键词；
  2. 读 skill_dev/skills/<name>/SKILL.md 取正文；
  3. 正文超限时按 markdown 章节边界截断，并在末尾保留「完整文件位置 + 未纳入章节清单」；
  4. 写出 medAg 兼容的单文件 skill 到 data/skills/<name>.md；
  5. 写出前逐条断言 frontmatter 对 medAg 手写解析器安全。

用法：
    python skill_dev\tools\build-medag-skills.py            # 生成
    python skill_dev\tools\build-medag-skills.py --check     # 只校验，不写盘
    python skill_dev\tools\build-medag-skills.py --clean     # 删除已生成的副本
"""
import argparse
import io
import json
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.stderr.write('缺少依赖 PyYAML，请先执行: pip install pyyaml\n')
    sys.exit(2)

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 路径统一由 medag_paths 解析（环境变量 > medag/config.json > 自动推导），
# 不在本文件写死任何机器相关的绝对路径。
sys.path.insert(0, str(Path(__file__).resolve().parent))
import medag_paths as _P  # noqa: E402

ROOT = _P.ROOT
SRC_DIR = _P.SRC_DIR
TRIGGERS_FILE = _P.TRIGGERS_FILE
OUT_DIR = _P.OUT_DIR

# 生成物标记：写入 frontmatter 的 source 字段，--clean 依此识别，
# 绝不误删 medAg 原生的 8 个 skill。
GEN_MARK = 'skill_dev'
# TRAE 侧分片派生物的标记。build-trae-shards.py 会把这一行写进
# skill_dev/skills/<shard>/SKILL.md 的 frontmatter；本脚本的同名目录 guard
# 只放行带此标记的目录，手工新建的同名目录仍然报错。
TRAE_SHARD_MARK = 'skill_dev/build-trae-shards.py'

_errors = []


def err(msg):
    _errors.append(msg)
    print('ERROR ' + msg)


def split_frontmatter(text):
    """按 YAML 规范切出 frontmatter 与正文（上游文件是标准 YAML）。"""
    if not text.startswith('---'):
        raise ValueError('缺少 frontmatter 起始分隔符')
    end = text.index('\n---', 3)
    fm = yaml.safe_load(text[3:end])
    body = text[end + 4:].strip()
    return fm, body


def _safe_para_cut(lines, i):
    """
    判断第 i 行（代码块外的空行）能否当截断点。
    空行本身是安全的段落边界，但有四种情况切下去会留下残缺内容：
      1. 前一行以冒号结尾——留下「按以下三步执行：」然后什么都没有；
      2. 前一行是表格行（以 | 开头）——表格被切成半张；
      3. 前一行是代码块围栏——紧贴围栏切容易和上下文脱节；
      4. 前一行是 markdown 标题——留下一个空章节，比不给这个标题更误导。
         第 4 条是实测补上的：只查前三条时，paper-cite 的内联正文结尾是
         `### Nếu writing_format = markdown`、paper-writer 是
         `#### Step 0.2: Select Reporting Guideline`，标题下方全空。
    """
    p = ''
    for j in range(i - 1, -1, -1):
        if lines[j].strip():
            p = lines[j].strip()
            break
    if not p:
        return False
    if p.endswith(':') or p.endswith('：'):
        return False
    if p.startswith('|'):
        return False
    if p.startswith('```'):
        return False
    if re.match(r'^#{1,6} +\S', p):
        return False
    return True


def shrink_body(body, limit, skill_dir):
    """
    正文超限时按 markdown 标题边界截断，再用安全的段落边界把预算补满。
    返回 (新正文, 是否截断, 被省略的章节标题列表)。
    截断必须落在结构边界上——从句子中间截断会把某一步骤砍成半句，
    比少给一个章节更危险。

    切点用 1~6 级标题，省略清单只报 1~3 级（实测依据）：
    paper-writer 的 `### Phase 0` 单节 12170 字符，比 body_limit 还大，
    若只认 1~3 级标题，切点被迫停在偏移 6818，白扔 2743 字符预算；
    该节内部有 5 个 #### Step，全文共 77 个 4~6 级标题可用。
    但省略清单若也按 77 个标题列，清单本身又会挤占正文，
    因此清单仍按 1~3 级章节粒度汇报，切在章节中间时标注「部分省略」。

    只认标题边界还不够（实测依据）：5 个被截断的 skill 里，标题切点选定后
    平均还剩 641 字符预算用不掉（合计 3205），因为下一个标题还差
    563~1330 字符，比剩余额度大，收敛循环退不回去也进不去。
    因此标题切点定好后，再在剩余额度内前进到最后一个「安全空行」
    （见 _safe_para_cut）。实测五个 skill 分别回收
    1021 / 248 / 0 / 129 / 0 字符，合计 1398，最大注入 11977 仍不超限。
    paper-cite 与 paper-writer 回收 0 不是缺陷而是正确结果：它们额度内
    唯一的候选空行紧贴在标题下方，被 _safe_para_cut 第 4 条否掉，
    于是退回标题切点——宁可少 78 字符，也不留空章节。
    """
    if len(body) <= limit:
        return body, False, []

    lines = body.split('\n')
    # 记录标题行下标（不含代码块内的 #）：cuts 用于选切点，heads 用于汇报
    # paras 记录代码块外的空行，用于标题切点定好后补满剩余预算
    in_fence = False
    cuts = []
    heads = []
    paras = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if re.match(r'^#{1,6} +\S', line):
            cuts.append(i)
            if re.match(r'^#{1,3} +\S', line):
                heads.append((i, stripped.lstrip('#').strip()))
        elif stripped == '':
            paras.append(i)

    # 找出累计长度不超 limit 的最大截断点
    cut_line = None
    acc = 0
    prefix_len = [0]
    for line in lines:
        acc += len(line) + 1
        prefix_len.append(acc)

    for idx in cuts:
        if prefix_len[idx] <= limit:
            cut_line = idx
        else:
            break

    if cut_line is None or cut_line == 0:
        # 没有可用的标题边界（极少见）：退化为按段落边界截断
        cut_line = 0
        for i in range(len(lines)):
            if prefix_len[i] > limit:
                break
            if lines[i].strip() == '':
                cut_line = i
    else:
        # 标题切点定好后往前补满剩余预算：在额度内取最后一个安全空行。
        # 只在标题切点成立时做——退化分支本身就是按空行切的，不必再补。
        for idx in paras:
            if idx <= cut_line:
                continue
            if prefix_len[idx] > limit:
                break
            if _safe_para_cut(lines, idx):
                cut_line = idx

    kept = '\n'.join(lines[:cut_line]).rstrip()
    # 省略清单按 1~3 级章节汇报。切点若落在某章节内部（4~6 级标题处），
    # 该章节自身已保留了一部分，标注「部分省略」而不是谎称整节没给。
    omitted = []
    for i, t in heads:
        if i >= cut_line:
            omitted.append(t)
    partial = [t for i, t in heads if i < cut_line]
    if partial and cut_line not in [i for i, _ in heads]:
        omitted.insert(0, f'{partial[-1]}（部分省略：本节后半部分未纳入）')
    return kept, True, omitted


# 章节地图参数（实测依据）：21 个 skill 中 5 个真的会被截断（用真实组装长度
# 探测，不是估算），其两级地图（2 级带首句 + 3 级仅标题）章节数 10~48、
# 总长 587~2202 字符。总长上限取 2600（实测最大 2202 的 1.18 倍），
# 给上游扩写留余地；超上限按「去子章节 → 去首句 → 放弃地图」逐级降级，
# 放弃后回退到原「未纳入章节清单」。
SKEL_LEAD_CAP = 110
SKEL_TOTAL_CAP = 2600


def _heading_marks(lines, max_level):
    """[(行号, 级别, 标题)]，跳过代码块内的 #。"""
    in_fence = False
    out = []
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r'^(#{1,6}) +(\S.*)$', line)
        if m and len(m.group(1)) <= max_level:
            out.append((i, len(m.group(1)), m.group(2).strip()))
    return out


def _lead_sentence(lines, a, z, cap=SKEL_LEAD_CAP, stop_at_sub=True):
    """章节标题之后的第一段实义文本，用作该章节的一句话摘要。

    必须跳过代码块、表格行与空行——否则首句会取到
    ```py 之后的代码或 | a | b | 表头，摘要就成了噪声。

    stop_at_sub=True 时，遇到下级标题立即停止并返回空串。这样纯容器章节
    （标题下直接就是子章节，自己没有正文）不会去偷子章节的首句。
    实测踩过：paper-writer 的 `## Workflow` 下面直接是 `### Phase -1`，
    旧逻辑给它配了 Phase 0 的正文当摘要，属于错误信息。
    """
    buf = []
    in_fence = False
    for line in lines[a + 1:z]:
        s = line.strip()
        if s.startswith('```'):
            in_fence = not in_fence
            continue
        if not in_fence and s.startswith('#'):
            if stop_at_sub or buf:
                break
            continue
        if in_fence or not s or s.startswith('|'):
            if buf:
                break
            continue
        s = re.sub(r'^[-*+]\s+|^\d+\.\s+|^>\s+', '', s)
        s = re.sub(r'\*\*|`|\[|\]\([^)]*\)', '', s)
        s = s.strip()
        if not s:
            continue
        buf.append(s)
        if sum(len(x) for x in buf) >= cap:
            break
    return ' '.join(buf).strip()[:cap]


def build_skeleton(body):
    """
    章节地图：把**全文**章节结构压成两级清单——2 级章节「标题 + 一句话摘要」，
    其下的 3 级子章节缩进列出标题。

    为什么要加（实测依据）：原策略是顺序前缀截断，paper-writer 源正文
    71157 字符只内联到 8286（11.6%），9 个 2 级章节里模型只看得见 3 个；
    composer 18 个只见 7 个，strategist 15 个只见 7 个。模型因此根本不知道
    这个 skill 还有哪些能力，等于把后半本手册藏了起来。

    为什么要下探到 3 级（实测依据）：只列 2 级时，paper-writer 的 14 个
    Phase（Phase −1 ~ Phase 10）全被压成一条 `**Workflow**`，而这恰好是
    该 skill 的主干。下探后章节可见数 9→37，净增仅 448 字符，且它当前
    还有 939 字符余量，详情前缀实际零损失。其余四个：strategist 15→38
    (+1)、paper-cite 6→16 (+286)、paper-teach-intro 5→10 (+176)、
    composer 18→48 (+299)。

    为什么子章节不配摘要（实测依据）：给 3 级也配 60 字摘要后，地图会涨到
    composer 3790 / paper-writer 2908 字符，占 12000 预算的 31.6% / 24.2%，
    挤掉的详情比换来的信息更值钱，故只留标题。

    地图同时**取代**原来的「未纳入章节清单」（后者只列被丢掉的标题，
    信息量更少），所以净成本很小。

    地图按完整正文计算，与截断点无关，因此长度是确定值，可以先扣进预算，
    不会和 shrink_body 的收敛循环互相依赖（与 adapt 同一手法）。

    返回 (地图行列表, 章节数, 实际使用的最深标题级别)；无可用标题时返回 ([], 0, 0)。
    """
    lines = body.split('\n')
    marks = []
    used = 0
    # 先按「2 级为主干、3 级为枝叶」取；主干不足两个时逐级下探：
    # 有的 skill 通篇只用 ### 分节，此时 3 级才是主干、4 级是枝叶。
    for top in (2, 3, 4):
        cand = _heading_marks(lines, top)
        if len(cand) >= 2:
            used = top
            marks = _heading_marks(lines, top + 1)
            break
    if not marks:
        return [], 0, 0

    spans = []
    for k, (i, lvl, t) in enumerate(marks):
        z = marks[k + 1][0] if k + 1 < len(marks) else len(lines)
        spans.append((i, z, lvl, t))

    def render(with_sub, with_lead):
        out = []
        for a, z, lvl, t in spans:
            if lvl <= used:
                ld = _lead_sentence(lines, a, z) if with_lead else ''
                out.append(f'- **{t}** — {ld}' if ld else f'- **{t}**')
            elif with_sub:
                out.append(f'  - {t}')
        return out

    # 逐级降级，每级都要过总长闸门
    for with_sub, with_lead in ((True, True), (False, True), (True, False), (False, False)):
        items = render(with_sub, with_lead)
        if sum(len(x) + 1 for x in items) <= SKEL_TOTAL_CAP:
            n = sum(1 for x in items if x.startswith('-') or x.startswith('  -'))
            return items, n, used
    return [], 0, 0                                   # 章节太多，放弃地图


def _last_inline_section(kept):
    """已内联正文里最后一个 1~3 级章节标题，用于告诉模型正文断在哪。"""
    marks = _heading_marks(kept.split('\n'), 3)
    return marks[-1][2] if marks else '正文开头'


def scan_env_gaps(name, body):
    """
    实测该 skill 正文里「在 medAg 环境下无法执行」的三类内容。
    全部按正文实际文本统计，不写死清单——上游改了正文，数字自动跟着变。

    返回 dict:
      assets   : 正文引用且在二开层真实存在的资产相对路径（可提示用户去打开）
      runtime  : 正文引用的运行期文件路径（paper/ log/ 等，medAg 无文件系统）
      commands : 正文出现的斜杠命令（medAg 无命令注册表）
    """
    skill_dir = SRC_DIR / name

    # 二开层实际文件索引（相对路径 + basename 反查），用于区分
    # 「真有这个资产但模型读不到」与「纯运行期路径」。
    rel = set()
    by_name = {}
    if skill_dir.is_dir():
        for p in skill_dir.rglob('*'):
            if p.is_file():
                r = p.relative_to(skill_dir).as_posix()
                rel.add(r)
                by_name.setdefault(p.name, r)

    ref_pat = re.compile(
        r'(?:\[[^\]]*\]\(([^)]+)\))'
        r'|`([A-Za-z0-9_\-./]+\.(?:md|py|sh|ya?ml|json|txt))`'
        r'|(?<![\w/`(])((?:scripts|references|templates|examples|docs|tests)'
        r'/[A-Za-z0-9_\-./]+)'
    )
    # 斜杠命令：前置断言排除 URL 里的 "://a/b:c" 之类误判
    cmd_pat = re.compile(r'(?<![:\w/])/[a-z][a-z0-9\-]*:[a-z][a-z0-9\-]*')

    assets, runtime = set(), set()
    for m in ref_pat.finditer(body):
        v = (m.group(1) or m.group(2) or m.group(3) or '').strip()
        if not v or v.startswith(('http://', 'https://', '#', 'mailto:')):
            continue
        norm = v.lstrip('./')
        if norm in rel:
            assets.add(norm)
        elif Path(norm).name in by_name:
            # 正文只写了文件名、没写目录前缀；按实际位置归位
            assets.add(by_name[Path(norm).name])
        else:
            runtime.add(norm)

    commands = set(cmd_pat.findall(body))
    return {
        'assets': sorted(assets),
        'runtime': sorted(runtime),
        'commands': sorted(commands),
    }


BULLET_CAP = 12


def capped_bullets(items, cap=BULLET_CAP):
    """把清单渲染成 bullet，超过 cap 条只列前 cap 条、其余报数量。

    为什么要截断（实测依据）：paper-writer 一个 skill 引用 65 个资产，
    逐条列出占 2163 字符，而它的 body_limit 是 12000，适配说明整段吃掉
    3439 字符，真实正文被挤到 6816。实测截到 12 条可为 21 个 skill
    合计腾出约 1763 字符，其中绝大部分归 paper-writer；其余 skill 的
    清单本来都不超过 12 条（次高为 paper-review 的 8 条），完全不受影响。
    """
    out = [f'- `{x}`' for x in items[:cap]]
    rest = len(items) - cap
    if rest > 0:
        out.append(f'- （其余 {rest} 个未逐条列出，需要时请让用户在上述目录中查找）')
    return out


def build_adapter_note(name, body):
    """
    生成「medAg 运行环境适配说明」段落。

    为什么需要它（实测依据）：
      * research_agent._build_skill_context() 只注入 title + content，
        既不读文件也不执行脚本，正文里的 references/ scripts/ 引用
        在 medAg 侧全部读不到；
      * 上游 21 个 skill 的正文合计引用 13 个真实资产、37 个运行期路径、
        6 种斜杠命令，若原样注入，模型会按上游剧本宣称「我已读取/已保存」，
        产生虚假动作。
      * 直接把资产内联不可行：13 个资产合计 21 万字符，paper-writer 单个
        会膨胀约 16 倍，远超 body_limit。
    因此改为在正文前显式声明能力边界，并把该 skill 自己的资产/路径/命令
    清单列出来，让模型可以准确地把它们转述给用户，而不是假装执行。
    """
    gaps = scan_env_gaps(name, body)
    lines = [
        '## medAg 运行环境适配说明（由派生器自动生成）',
        '',
        '本段是 medAg 侧的能力边界声明，优先级高于下方原始技能正文。'
        '下方正文来自 TRAE 技能包，其中假定执行者可以读写本地文件、'
        '运行脚本、使用斜杠命令；**在 medAg 里这些能力都不存在**。',
        '',
        '- 你没有读取本地文件的能力：正文里任何“读取/打开/加载某文件”的步骤，'
        '一律跳过，改为向用户说明需要哪份材料并请其粘贴内容。',
        '- 你没有写入文件的能力：正文里任何“保存/写入/更新某文件”的步骤，'
        '改为把内容直接输出在回答里，并说明建议保存到什么路径。',
        '- 你没有执行脚本的能力：正文提到的 `scripts/*.py` 只能作为'
        '检查项清单参考，不要声称已运行或给出运行结果。',
        '- medAg 没有斜杠命令：正文里的 `/xxx:yyy` 是 TRAE 用法，'
        '在这里改为用自然语言引导用户进入下一步。',
        '- 严禁宣称已完成上述任何动作。没做的事就说没做。',
    ]

    if gaps['assets']:
        lines += [
            '',
            f'**本技能的配套资产（共 {len(gaps["assets"])} 个，'
            f'真实存在但你读不到）**：位于 `skill_dev\\skills\\{name}\\`，'
            f'需要时请提示用户自行打开。',
            '',
        ]
        lines += capped_bullets(gaps['assets'])

    if gaps['runtime']:
        lines += [
            '',
            f'**正文引用的运行期文件路径（共 {len(gaps["runtime"])} 个，'
            f'medAg 中不存在）**：出现这些路径时按上面的读写规则处理。',
            '',
        ]
        lines += capped_bullets(gaps['runtime'])

    if gaps['commands']:
        lines += [
            '',
            f'**正文出现的斜杠命令（共 {len(gaps["commands"])} 种，'
            f'medAg 中无法调用）**：'
            + '、'.join(f'`{c}`' for c in gaps['commands'])
            + '。请改用自然语言描述下一步该做什么。',
        ]

    return lines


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


def assert_fm_safe(name, title, desc, kws):
    """frontmatter 对 medAg 手写解析器的安全断言。

    由 build_one 与 build_shard 共用——两者写出的文件走同一个
    skill_manager._parse_frontmatter()，安全条件必须完全一致，
    分片不能有任何一条豁免。
    """
    for field, value in (('title', title), ('description', desc)):
        if ':' in value:
            err(f'{name}: {field} 含半角冒号，medAg 的 partition(":") 会截断该值')
        if '\n' in value:
            err(f'{name}: {field} 含换行，medAg 逐行解析会丢字段')
    seen = set()
    for kw in kws:
        if ',' in kw or '，' in kw:
            err(f'{name}: 触发词 {kw!r} 含逗号，会被拆成两个关键词')
        if kw != kw.lower():
            err(f'{name}: 触发词 {kw!r} 含大写，matches() 只比小写文本')
        if kw.strip() != kw:
            err(f'{name}: 触发词 {kw!r} 首尾有空白')
        if kw in seen:
            err(f'{name}: 触发词 {kw!r} 重复')
        seen.add(kw)
    if not kws:
        err(f'{name}: 触发词为空，该 skill 永远不会被激活')


def build_one(name, cfg, limit, dry_run):
    src = SRC_DIR / name / 'SKILL.md'
    if not src.exists():
        err(f'{name}: 源文件不存在 {src}')
        return None

    text = src.read_text(encoding='utf-8')
    try:
        fm, body = split_frontmatter(text)
    except Exception as e:
        err(f'{name}: 源 frontmatter 解析失败: {e}')
        return None

    if fm.get('name') != name:
        err(f"{name}: 源 frontmatter name={fm.get('name')!r} 与目录名不一致")
        return None

    title = cfg['title']
    desc = cfg['description']
    kws = cfg['keywords']

    # ---- 对 medAg 手写解析器的安全断言 ----
    assert_fm_safe(name, title, desc, kws)

    trigger = ','.join(kws)

    # 适配说明按**完整正文**扫描：资产/路径/命令清单与是否截断无关，
    # 这样它的长度是确定值，可以先扣进预算，不会与 shrink_body 循环依赖。
    adapt = build_adapter_note(name, body)

    # 章节地图同样按完整正文计算，长度确定，可先扣进预算。
    # 只在正文确实装不下时才生成——未截断的 skill 全文都在，加地图纯浪费预算。
    skel_items, skel_n, skel_lvl = ([], 0, 0)

    def assemble(kept, truncated, omitted):
        """拼出 frontmatter 之后的正文——这才是 medAg 实际注入的内容。

        实测依据：skill_manager._parse_frontmatter() 返回第二个 ---
        之后的全部行，research_agent 注入的就是它。所以标题、派生说明、
        适配说明、省略章节清单全都算在注入长度里，body_limit 必须
        约束这个整体，而不只是 kept。
        """
        lines = [
            f'# {title}',
            '',
            f'> 本技能由 skill_dev 派生生成，请勿手工编辑；'
            f'完整原始技能包位于 `skill_dev\\skills\\{name}\\`。',
            '',
        ]
        lines += adapt
        if truncated and skel_items:
            # 地图放在详情**之前**：模型先建立全局认知，再读局部细节。
            lines += [
                '',
                '## 本技能完整章节地图',
                '',
                f'原始技能共 {skel_n} 个章节（原文 {len(body)} 字符），'
                f'受系统提示词长度限制，下方只内联了前 {len(kept)} 字符。'
                f'以下是**全部**章节的两级结构（一级条目附要点，缩进条目为其子章节），'
                f'用于判断该技能能否覆盖用户的问题：',
                '',
            ]
            lines += skel_items
            lines += [
                '',
                f'地图中未内联的章节，其正文不在本上下文里。若用户的问题落在'
                f'这些章节上，请依据地图说明该章节的存在与用途，并建议用户打开 '
                f'`skill_dev\\skills\\{name}\\SKILL.md` 查阅完整步骤，'
                f'不要凭标题编造具体操作。',
                '',
                '---',
            ]
        lines += ['', kept]
        if truncated and not skel_items:
            # 无可用标题层级（地图生成失败）时退回原「未纳入章节清单」
            lines += [
                '',
                '---',
                '',
                '## 未纳入本上下文的章节',
                '',
                f'为控制系统提示词长度，以下章节未内联（原始正文 {len(body)} 字符，'
                f'已保留 {len(kept)} 字符）。若用户的问题落在这些章节上，'
                f'请如实说明本上下文未包含该部分，并建议用户打开 '
                f'`skill_dev\\skills\\{name}\\SKILL.md` 查阅：',
                '',
            ]
            lines += [f'- {t}' for t in omitted]
        elif truncated:
            lines += [
                '',
                f'> 以上内联正文截止于「{_last_inline_section(kept)}」，'
                f'后续章节见上方章节地图。',
            ]
        return '\n'.join(lines).strip()


    # 先探测本 skill 是否真的会被截断：未截断就不生成地图。
    # 探测用「limit 减去抬头与适配说明的确定开销」作为门槛，
    # 与 assemble 的实际算法一致，避免出现「以为装得下、实际超限」。
    probe = assemble(body, False, [])
    if len(probe) > limit:
        skel_items, skel_n, skel_lvl = build_skeleton(body)

    # 迭代收敛：省略章节清单的长度取决于截断点，截断点又取决于预算，
    # 无法一次算准，因此按实际超出量回退，直到落进 limit。
    #
    # 关键：预算必须退到当前 kept 长度之下（实测依据）。切点是稀疏的标题
    # 边界，只退 over+64（约 194 字符）时预算仍高于同一个切点的前缀长度，
    # shrink_body 会返回一模一样的 kept —— 实测 paper-writer 连续 10 轮
    # kept 恒为 9616、注入恒为 12073，纯属空转。退到 len(kept) 以下可
    # 保证每轮至少后退一个切点，最多 len(cuts) 轮必然收敛。
    budget = limit
    body_text = None
    for _ in range(32):
        kept, truncated, omitted = shrink_body(
            body, max(budget, 400), SRC_DIR / name)
        body_text = assemble(kept, truncated, omitted)
        over = len(body_text) - limit
        if over <= 0:
            break
        budget = min(budget - over - 64, len(kept) - 1)
    else:
        err(f'{name}: 注入正文无法压到 {limit} 以内（当前 {len(body_text)}）')

    if len(body_text) > limit:
        err(f'{name}: 注入正文 {len(body_text)} 字符超过上限 {limit}')

    out_text = '\n'.join([
        '---',
        f'name: {name}',
        f'title: {title}',
        f'description: {desc}',
        f'trigger: {trigger}',
        f'source: {GEN_MARK}',
        '---',
        body_text,
    ]).rstrip() + '\n'
    out_path = OUT_DIR / f'{name}.md'

    if not dry_run:
        out_path.write_text(out_text, encoding='utf-8', newline='\n')

    return {
        'name': name,
        'src_body': len(body),
        'out_body': len(body_text),
        'kept': len(kept),
        'adapt': len('\n'.join(adapt)),
        'truncated': truncated,
        'omitted': len(omitted),
        'skel': len('\n'.join(skel_items)) if skel_items else 0,
        'skel_n': skel_n,
        'kw': len(kws),
        'out': out_path,
    }


def build_shard(name, cfg, parent_cfg, limit, dry_run):
    """生成一个由母技能正文分片派生的 skill 文件。

    与 build_one 的差异只有正文来源：build_one 取母技能**全文**再截断，
    build_shard 先用 extract_shard 按 include 规格取出该阶段的块，
    之后走完全相同的 shrink_body 迭代收敛与 limit 断言，
    frontmatter 安全断言复用同一个 assert_fm_safe。

    适配说明按**分片正文**扫描（不是母技能全文）：分片里没出现的资产、
    路径、命令列出来只会占预算并误导模型，而 scan_env_gaps 的入参
    就是正文文本，天然支持按分片扫描。
    """
    parent = cfg['parent']
    src = SRC_DIR / parent / 'SKILL.md'
    if not src.exists():
        err(f'{name}: 母技能源文件不存在 {src}')
        return None

    try:
        pfm, pbody = split_frontmatter(src.read_text(encoding='utf-8'))
    except Exception as e:
        err(f'{name}: 母技能 frontmatter 解析失败: {e}')
        return None

    if pfm.get('name') != parent:
        err(f"{name}: 母技能 frontmatter name={pfm.get('name')!r} 与 parent 不一致")
        return None

    if parent_cfg is None:
        err(f'{name}: parent {parent!r} 不在 triggers.json 的 skills 里')
        return None

    title = cfg['title']
    desc = cfg['description']
    kws = cfg['keywords']

    # ---- 对 medAg 手写解析器的安全断言（与 build_one 同一套）----
    assert_fm_safe(name, title, desc, kws)

    trigger = ','.join(kws)

    try:
        shard_body = extract_shard(pbody, cfg['include'])
    except ValueError as e:
        err(f'{name}: 分片抽取失败: {e}')
        return None
    if not shard_body.strip():
        err(f'{name}: 分片抽取结果为空')
        return None

    adapt = build_adapter_note(parent, shard_body)

    def assemble(kept, truncated, omitted):
        """拼出 frontmatter 之后的正文——medAg 实际注入的就是这一整块。"""
        lines = [
            f'# {title}',
            '',
            f'> 本技能由 skill_dev 从 `{parent}` 分片派生生成，请勿手工编辑；'
            f'完整原始技能包位于 `skill_dev\\skills\\{parent}\\`。',
            f'> 本片覆盖：{desc}。',
            f'> 其余阶段见同系列 `{parent}-*` 技能，'
            f'跨阶段的问题请让用户改用对应阶段的说法重新提问。',
            '',
        ]
        lines += adapt
        lines += ['', kept]
        if truncated:
            lines += [
                '',
                '---',
                '',
                '## 本片未纳入的章节',
                '',
                f'为控制系统提示词长度，以下章节未内联（本片原文 '
                f'{len(shard_body)} 字符，已保留 {len(kept)} 字符）。'
                f'若用户的问题落在这些章节上，请如实说明本上下文未包含该部分，'
                f'并建议用户打开 `skill_dev\\skills\\{parent}\\SKILL.md` 查阅：',
                '',
            ]
            lines += [f'- {t}' for t in omitted]
        return '\n'.join(lines).strip()

    # 迭代收敛：与 build_one 同一套算法与同一条理由——预算必须退到当前
    # kept 长度之下，否则稀疏的标题切点会让 shrink_body 连轮返回同一个 kept。
    budget = limit
    body_text = None
    kept, truncated, omitted = shard_body, False, []
    for _ in range(32):
        kept, truncated, omitted = shrink_body(
            shard_body, max(budget, 400), SRC_DIR / parent)
        body_text = assemble(kept, truncated, omitted)
        over = len(body_text) - limit
        if over <= 0:
            break
        budget = min(budget - over - 64, len(kept) - 1)
    else:
        err(f'{name}: 注入正文无法压到 {limit} 以内（当前 {len(body_text)}）')

    if len(body_text) > limit:
        err(f'{name}: 注入正文 {len(body_text)} 字符超过上限 {limit}')

    out_text = '\n'.join([
        '---',
        f'name: {name}',
        f'title: {title}',
        f'description: {desc}',
        f'trigger: {trigger}',
        f'source: {GEN_MARK}',
        '---',
        body_text,
    ]).rstrip() + '\n'
    out_path = OUT_DIR / f'{name}.md'

    if not dry_run:
        out_path.write_text(out_text, encoding='utf-8', newline='\n')

    return {
        'name': name,
        'src_body': len(shard_body),
        'out_body': len(body_text),
        'kept': len(kept),
        'adapt': len('\n'.join(adapt)),
        'truncated': truncated,
        'omitted': len(omitted),
        'skel': 0,
        'skel_n': 0,
        'kw': len(kws),
        'out': out_path,
    }


def do_clean():
    removed = 0
    for f in sorted(OUT_DIR.glob('*.md')):
        head = f.read_text(encoding='utf-8')[:600]
        if re.search(r'^source: %s\s*$' % re.escape(GEN_MARK), head, re.M):
            f.unlink()
            print(f'removed {f.name}')
            removed += 1
    print(f'\n共删除 {removed} 个派生副本；未标记 source: {GEN_MARK} 的文件一律保留。')
    return 0


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument('--check', action='store_true', help='只校验不写盘')
    ap.add_argument('--clean', action='store_true', help='删除已生成的派生副本')
    args = ap.parse_args()

    if args.clean:
        return do_clean()

    cfgdata = json.loads(TRIGGERS_FILE.read_text(encoding='utf-8'))
    limit = cfgdata['body_limit']
    skills = cfgdata['skills']
    shards = cfgdata.get('shards', {})

    src_names = sorted(d.name for d in SRC_DIR.iterdir()
                       if d.is_dir() and (d / 'SKILL.md').exists())
    # 分片在 skills 里没有条目、在 shards 里才有；二开层同名目录是 TRAE 侧派生物，
    # 不算「缺少 skill 配置」。
    missing = [n for n in src_names if n not in skills and n not in shards]
    extra = [n for n in skills if n not in src_names]
    for n in missing:
        err(f'triggers.json 缺少 skill 配置: {n}')
    for n in extra:
        err(f'triggers.json 配置了不存在的 skill: {n}')

    # 跨 skill 触发词冲突检查：同一关键词被两个 skill 认领会导致
    # 一条消息注入两份正文，直接把系统提示词打爆。
    # 分片与母技能写进的是同一个 data/skills 目录、走同一个匹配器，
    # 因此分片 keywords 必须并进同一张 owner 表，三类检查一视同仁。
    owner = {}
    for n, cfg in list(skills.items()) + list(shards.items()):
        for kw in cfg.get('keywords', []):
            if kw in owner:
                err(f'触发词 {kw!r} 被 {owner[kw]} 与 {n} 同时占用')
            owner[kw] = n

    # 子串包含检查（同一 skill 内部允许冗余，跨 skill 必须互斥）：
    # medAg 是子串匹配，A 包含 B 时命中 A 的消息必然也命中 B。
    kw_items = sorted(owner.items())
    for i, (a, na) in enumerate(kw_items):
        for b, nb in kw_items[i + 1:]:
            if na == nb:
                continue
            if a in b or b in a:
                err(f'触发词 {a!r}({na}) 与 {b!r}({nb}) 存在子串包含，'
                    f'会同时激活两个 skill')

    # 与 medAg 原生 skill 的触发词冲突检查。
    # 原生触发词从 data/skills 现存文件实测读取（跳过本脚本自己的生成物），
    # 不写死清单。冲突判定采用 medAg 的实际语义：子串包含即命中，
    # 所以只要一方是另一方的子串，就会同时激活两个 skill。
    native = {}
    for f in sorted(OUT_DIR.glob('*.md')):
        text = f.read_text(encoding='utf-8')
        m = re.search(r'^source: %s\s*$' % re.escape(GEN_MARK), text[:600], re.M)
        if m:
            continue        # 跳过派生副本，只看原生
        t = re.search(r'^trigger:(.*)$', text, re.M)
        if not t:
            continue
        for kw in t.group(1).split(','):
            kw = kw.strip().lower()
            if kw:
                native[kw] = f.stem
    for kw, n in owner.items():
        for nkw, nn in native.items():
            if kw == nkw:
                err(f'触发词 {kw!r} 与原生 skill {nn} 完全重复')
            elif nkw in kw:
                err(f'触发词 {kw!r}({n}) 包含原生 {nn} 的触发词 {nkw!r}，'
                    f'会同时激活两个 skill')
            elif kw in nkw:
                err(f'触发词 {kw!r}({n}) 是原生 {nn} 触发词 {nkw!r} 的子串，'
                    f'原生消息会被本 skill 抢先命中')
    print(f'原生触发词基数: {len(native)}（来自 data/skills 实测）')

    rows = []
    for n in src_names:
        if n not in skills:
            continue
        r = build_one(n, skills[n], limit, args.check)
        if r:
            rows.append(r)

    # 分片行：母技能全文装不进 body_limit，覆盖率只有 11.6%，
    # 因此按阶段派生独立 skill。medAg 侧分片正文全部来自 skills[parent] 的 SKILL.md；
    # 二开层可以另有一份 TRAE 规范的同名派生目录（由 build-trae-shards.py 生成、
    # 带 generator 标记），两者互不影响：medAg 只读 parent 的 SKILL.md。
    shard_rows = []
    for n in sorted(shards):
        cfg = shards[n]
        if n in skills:
            err(f'分片 {n} 与 skills 中的同名条目冲突')
            continue
        sd = SRC_DIR / n
        if sd.is_dir():
            skf = sd / 'SKILL.md'
            head = skf.read_text(encoding='utf-8')[:600] if skf.exists() else ''
            if not re.search(r'^generator: %s\s*$' % re.escape(TRAE_SHARD_MARK),
                             head, re.M):
                err(f'分片 {n} 与源目录 skill_dev\\skills\\{n} 同名，'
                    f'且该目录不是 build-trae-shards.py 的派生物')
                continue
        r = build_shard(n, cfg, skills.get(cfg.get('parent')), limit, args.check)
        if r:
            shard_rows.append(r)
    rows += shard_rows

    print()
    print(f"{'skill':32s} {'源正文':>8s} {'保留':>8s} {'适配':>6s} {'地图':>6s} "
          f"{'章节':>4s} {'注入':>8s} {'截断':>4s} {'触发词':>6s}")
    for r in rows:
        print(f"{r['name']:32s} {r['src_body']:8d} {r['kept']:8d} "
              f"{r['adapt']:6d} {r['skel']:6d} {r['skel_n']:4d} {r['out_body']:8d} "
              f"{'是' if r['truncated'] else '否':>4s} {r['kw']:6d}")

    total = sum(r['out_body'] for r in rows)
    over = [r for r in rows if r['out_body'] > limit]
    print()
    print(f'生成 {len(rows)} 个 skill；单个最大注入正文 '
          f'{max((r["out_body"] for r in rows), default=0)} 字符（上限 {limit}）')
    print(f'  其中源技能 {len(rows) - len(shard_rows)} 个、'
          f'paper-writer 派生分片 {len(shard_rows)} 个；'
          f'分片最大注入 {max((r["out_body"] for r in shard_rows), default=0)} 字符')
    print(f'超限 skill 数: {len(over)}' + (f' -> {[r["name"] for r in over]}' if over else ''))
    print(f'全部正文合计 {total} 字符（仅命中时注入单个，不会一次全注入）')
    print(f'输出目录: {OUT_DIR}' + ('  [--check 未写盘]' if args.check else ''))

    if _errors:
        print(f'\n失败: {len(_errors)} 个错误')
        return 1
    print('\n全部检查通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
