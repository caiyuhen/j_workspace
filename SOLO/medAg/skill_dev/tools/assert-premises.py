#!/usr/bin/env python3
"""assert-premises.py —— 前提清单断言脚本

把两份计划文档中「本结论依赖的前提」清单、以及 README 自身的计数与引用声明，
变成可执行断言。每条前提的「真值来源」列对应一个断言函数；真值偏离文档声明值即报错。

用法：
    python assert-premises.py              # 跑全部断言
    python assert-premises.py --deploy     # 只跑部署计划 P1-P13
    python assert-premises.py --delivery   # 只跑交付计划 P1-P7
    python assert-premises.py --readme     # 只跑 README 声明 R1-R8
（开关可叠加，如 --deploy --readme；未知开关退出码 2）

退出码：0 = 全部通过（含 MANUAL / SKIP），1 = 有 FAIL，2 = 参数错误

设计原则：
  - 期望值取自文档声明值（含 D 系列修正后的值），而非最新实测值。
    这样脚本检测的是"文档声明的前提是否仍然成立"。
  - 已消解的前提（交付 P5）标 SKIP，不做断言。
  - 无法静态断言的前提（部署 P1 上游未变）标 MANUAL，只检查必要条件。
  - 行号类前提不检查行号（行号漂移由 D 系列登记），只检查内容特征存在性。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import medag_paths as P

# ─── 工具函数 ───

def _read(path):
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def _contains(path, sub):
    return sub in _read(path)


def _count_lines_with(path, sub):
    """数文件中包含 sub 的非注释行数（# 开头的行跳过）。"""
    count = 0
    for line in _read(path).splitlines():
        if line.strip().startswith('#'):
            continue
        if sub in line:
            count += 1
    return count


def _count_dirs(path):
    p = Path(path)
    if not p.is_dir():
        return -1
    return sum(1 for d in p.iterdir() if d.is_dir())


def _func_body(text, func_name):
    """提取 def func_name 到下一个顶层 def 之间的函数体。"""
    marker = 'def ' + func_name
    idx = text.find(marker)
    if idx < 0:
        return ''
    next_def = text.find('\ndef ', idx + 1)
    return text[idx:next_def] if next_def > 0 else text[idx:]


# ─── 断言结果 ───

PASS = 'PASS'
FAIL = 'FAIL'
SKIP = 'SKIP'
MANUAL = 'MANUAL'


class Assert:
    def __init__(self, doc, pid, premise, status, expected, actual, impact=''):
        self.doc = doc          # '部署' / '交付' / 'README'
        self.pid = pid          # 'P1'..'P13'（部署）/ 'P1'..'P7'（交付）/ 'R1'..'R7'（README）
        self.premise = premise  # 前提或声明简述
        self.status = status    # PASS / FAIL / SKIP / MANUAL
        self.expected = expected
        self.actual = actual
        self.impact = impact    # 若变则失效的结论


# ─── 部署计划断言 (P1-P13) ───
# 期望值取自文档「本结论依赖的前提」表中各行的声明值。

def deploy_p1():
    """P1: 上游三个基线目录未发生变更。
    无法静态断言"未变"——完整验证需跑 diff-vs-upstream.ps1。
    此处只检查必要条件：三个基线目录存在。"""
    bases = ['academic-paper-skills', 'paper-writer-skill',
             'thunphan-paper-pilot']
    missing = [b for b in bases if not (P.UPSTREAM_DIR / b).is_dir()]
    if missing:
        return Assert('部署', 'P1', '上游基线未变', FAIL,
                      '三目录存在', '缺失: %s' % missing,
                      '幂等结论全节')
    return Assert('部署', 'P1', '上游基线未变', MANUAL,
                  '—', '目录均在；完整验证需跑 diff-vs-upstream.ps1',
                  '幂等结论全节')


def deploy_p2():
    """P2: 派生镜像 21 个目录。"""
    dirs = [d.name for d in Path(P.SRC_DIR).iterdir() if d.is_dir()]
    derived = [d for d in dirs if not d.startswith('paper-writer-')]
    return Assert('部署', 'P2', '派生镜像 21 个',
                  PASS if len(derived) == 21 else FAIL,
                  '21', str(len(derived)),
                  '幂等实测「21 个镜像目录」、爆炸半径')


def deploy_p3():
    """P3: Remove-Item 计数。
    文档原文写「两处」，实测 3 处（见 errata 标注）：
      :19 函数内删 $target / :24 函数内删 .git / :66 函数外删 .github
    期望值已据此修正为 3。"""
    count = _count_lines_with(
        P.TOOLS_DIR / 'derive-from-upstream.ps1', 'Remove-Item')
    return Assert('部署', 'P3', 'Remove-Item 计数',
                  PASS if count == 3 else FAIL,
                  '3 (文档原写 2，已修正)', str(count),
                  'Copy-Skill 删除范围判断、无需从留底还原')


def deploy_p4():
    """P4: DESC_LIMIT = 200。"""
    ok = _contains(P.TOOLS_DIR / 'build-trae-shards.py', 'DESC_LIMIT = 200')
    return Assert('部署', 'P4', 'DESC_LIMIT = 200',
                  PASS if ok else FAIL, '200', '见文件',
                  '超限分支未触发的判断')


def deploy_p5():
    """P5: 末尾空行剥除 (rstrip + newline)。"""
    ok = _contains(P.TOOLS_DIR / 'build-trae-shards.py', "rstrip()")
    return Assert('部署', 'P5', 'rstrip() + newline 约定',
                  PASS if ok else FAIL, '存在', '见文件',
                  '末尾空行差异定性')


def deploy_p6():
    """P6: body_limit = 12000。"""
    data = json.loads(_read(P.TRIGGERS_FILE))
    val = data.get('body_limit')
    return Assert('部署', 'P6', 'body_limit = 12000',
                  PASS if val == 12000 else FAIL,
                  '12000', str(val),
                  '超限 0 / 余量判断、红线第 1 条')


def deploy_p7():
    """P7: test_shard.py EXPECT + 断言未下调。"""
    text = _read(P.TOOLS_DIR / 'test_shard.py')
    ok1 = 'paper-writer-guardrails' in text and '8572' in text
    ok2 = '70900' in text
    return Assert('部署', 'P7', 'test_shard.py 断言未下调',
                  PASS if (ok1 and ok2) else FAIL,
                  'guardrails:8572 + total>=70900',
                  'guardrails/8572:%s, 70900:%s' % (ok1, ok2),
                  '红线第 2 条')


def deploy_p8():
    """P8: WARN 基线 40 条。"""
    data = json.loads(_read(P.WARN_BASELINE_FILE))
    count = len(data.get('accepted_warnings', []))
    return Assert('部署', 'P8', 'WARN 基线 40 条',
                  PASS if count == 40 else FAIL,
                  '40', str(count),
                  'WARN 持平可比性、OK 580->676 对比')


def deploy_p9():
    """P9: validate_identical 无分片豁免。"""
    text = _read(P.TOOLS_DIR / 'validate-skills.py')
    has_func = 'def validate_identical' in text
    body = _func_body(text, 'validate_identical')
    has_exemption = 'paper-writer' in body
    ok = has_func and not has_exemption
    return Assert('部署', 'P9', 'validate_identical 无豁免',
                  PASS if ok else FAIL,
                  '函数存在 + 体无 paper-writer',
                  '函数:%s, 体含pw:%s' % (has_func, has_exemption),
                  '部署件逐字节一致、-Mode deployed 差异 0')


def deploy_p10():
    """P10: 后端对分片零感知。"""
    text = _read(P.ROOT / 'backend' / 'core' / 'skill_manager.py')
    hits = [w for w in ['shard', 'paper-writer', '分片'] if w in text]
    return Assert('部署', 'P10', '后端零分片感知',
                  PASS if not hits else FAIL,
                  '零命中', '命中: %s' % hits,
                  '后端零改动 + 两层独立判断')


def deploy_p11():
    """P11: TRAE 目录 70 (D3 修正值)。"""
    count = _count_dirs(P.TRAE_SKILLS)
    return Assert('部署', 'P11', 'TRAE 目录 70',
                  PASS if count == 70 else FAIL,
                  '70', str(count),
                  'sync-to-trae.ps1 实跑输出基数')


def deploy_p12():
    """P12: skill_dev\\skills 30 (D4 修正值)。"""
    count = _count_dirs(P.SRC_DIR)
    return Assert('部署', 'P12', 'skill_dev\\skills 30',
                  PASS if count == 30 else FAIL,
                  '30', str(count),
                  '--check 覆盖基数、触发词基数')


def deploy_p13():
    """P13: 工具层脚本全部同放 tools\\（路径推导的地基）。

    部署计划「三层回退」一节的推导依据是「仓库根 = 脚本自身位置上溯两级」，
    该结论只在「全部工具脚本同放 tools\\」时成立。此前文档声称这条约定由
    validate-skills.py 的 validate_tools() 守着——实测不成立：该函数只校验
    .ps1 的数量与 BOM，完全不检查 .py，脚本放到别处不会报错。本断言补上这个缺口。

    检查范围（四条）：
      1. skill_dev\\ 顶层无 .py / .ps1 散落
      2. skill_dev\\medag\\ 下无 .py / .ps1 散落
      3. tools\\ 递归下每个文件都是 .py / .ps1 / 无扩展名（无异物混入）
      4. tools\\ 子目录里的脚本，上溯两级必须仍等于仓库根
    刻意排除 skills\\ 与 upstream\\：那里的 .py 是上游 skill 自带的资源
    （实测 skills\\ 下 11 个），不属工具层，不受本约定约束。

    第 3、4 条 2026-08-25 从非递归改为递归。起因：新建 tools\\hooks\\ 放
    pre-commit 与 install-hooks.ps1 之后，本断言仍 PASS——原实现用
    iterdir() 且只对 is_file() 判后缀，子目录被整体跳过，等于「tools\\ 下
    无异物」这句话只覆盖第一层。第 4 条是实测教训的固化：install-hooks.ps1
    最初照抄了「上溯两级」，而它在 tools\\hooks\\ 里深一级，两级只到
    skill_dev\\——正是本断言声称守护的那条地基被自己踩穿，故补上机器校验。
    无扩展名一并放行是因为 git 钩子必须无扩展名（pre-commit 不能叫
    pre-commit.sh，git 不认）。
    """
    strays = []
    for d in (P.SKILL_DEV, P.MEDAG_DIR):
        if not Path(d).is_dir():
            continue
        for f in Path(d).iterdir():
            if f.is_file() and f.suffix.lower() in ('.py', '.ps1'):
                strays.append(str(f))

    tools = Path(P.TOOLS_DIR)
    root = Path(P.ROOT)
    allowed = ('.py', '.ps1', '')
    aliens, misdepth = [], []
    for f in tools.rglob('*'):
        if not f.is_file():
            continue
        if '__pycache__' in f.parts:
            continue
        rel = f.relative_to(tools)
        if f.suffix.lower() not in allowed:
            aliens.append(str(rel))
        # 上溯两级 == 仓库根？只对 tools\ 直属文件成立；更深的必须自己
        # 解析路径（如 dot-source medag-paths.ps1），不能照抄两级。
        if len(rel.parts) > 1 and f.suffix.lower() == '.ps1':
            if f.parent.parent != root:
                text = _read(f)
                if 'medag-paths.ps1' not in text:
                    misdepth.append(str(rel))

    ok = not strays and not aliens and not misdepth
    if ok:
        actual = '无散落'
    else:
        actual = '散落 %s / 异物 %s / 深度未复用路径模块 %s' % (
            strays or '无', aliens or '无', misdepth or '无')
    return Assert('部署', 'P13', '工具脚本全部同放 tools\\',
                  PASS if ok else FAIL,
                  '无散落', actual,
                  '仓库根 = 脚本位置上溯两级，全部路径推导的地基')


DEPLOY_ASSERTS = [
    deploy_p1, deploy_p2, deploy_p3, deploy_p4, deploy_p5, deploy_p6,
    deploy_p7, deploy_p8, deploy_p9, deploy_p10, deploy_p11, deploy_p12,
    deploy_p13,
]


# ─── 交付计划断言 (P1-P7) ───

def delivery_p1():
    """P1: body_limit = 12000 (同部署 P6)。"""
    a = deploy_p6()
    return Assert('交付', 'P1', a.premise, a.status,
                  a.expected, a.actual, a.impact)


def delivery_p2():
    """P2: 匹配器语义（小写裸子串 OR、无 break、无 top-k）。"""
    text = _read(P.ROOT / 'backend' / 'core' / 'skill_manager.py')
    ok = ('def matches(self, message' in text
          and 'message.lower()' in text
          and 'def find_matching_skills' in text)
    return Assert('交付', 'P2', '匹配器语义',
                  PASS if ok else FAIL,
                  'matches + lower + find_matching_skills',
                  '见文件',
                  '跨 skill 共命中固有行为、红线口径')


def delivery_p3():
    """P3: 单目录加载 SKILL_DIR。"""
    ok = _contains(
        P.ROOT / 'backend' / 'core' / 'skill_manager.py',
        'SKILLS_DIR = BASE_DIR / "data" / "skills"')
    return Assert('交付', 'P3', 'SKILLS_DIR 单目录常量',
                  PASS if ok else FAIL, '存在', '见文件',
                  '加载数、两层独立判断')


def delivery_p4():
    """P4: 分片 10 个 (D1 修正值，原 9)。"""
    import glob
    files = glob.glob(str(P.OUT_DIR / 'paper-writer*.md'))
    return Assert('交付', 'P4', 'paper-writer*.md 10 个',
                  PASS if len(files) == 10 else FAIL,
                  '10', str(len(files)),
                  '覆盖率、加载数')


def delivery_p5():
    """P5: 分片只在 medAg 侧——已消解 (D2)，SKIP。"""
    return Assert('交付', 'P5', '分片只在 medAg 侧 (已消解)',
                  SKIP, '—', '见 D2',
                  ':511 全条已降级为时点记录')


def delivery_p6(repo=None):
    """P6: 无待合并/清理的 feature 分支（原命题「非 git 仓库」的后继前提）。

    **2026-08-25 状态迁移**：本目录已执行 `git init`（用户批准），
    `rev-parse --is-inside-work-tree` 由非零转 0，原命题「本目录不是 git
    仓库」**已成为历史事实**。处置原则是既不删条目、也不反向复读成「是
    仓库就 PASS」（那什么都没检查），而是回到原命题的承重点——它当初被
    写下来，是为了支撑两件事：

      1. §六 第 1 条：`finishing-a-development-branch` 无分支可合并/清理，
         以文档归档替代；
      2. §三：`git log` / `git diff` 取不到历史基线，故改用实测。

    第 2 条是**时点陈述**（当时确实取不到），后续建了仓库也不能追溯改变
    当时的事实，故不再为它设闸门，只在文档里标注时点。第 1 条则仍然是
    活的、仍可被推翻：一旦出现除当前分支外的本地分支，就存在待合并/清理
    的对象，「以归档替代」这一方法选择当即失效。故承重命题改为此。

    **刻意不把「提交数 = 0」写进判据**：提交会正常累积，用它当闸门等于
    第二次提交起永久 FAIL，会把人逼向 `--no-verify`，连真报警一并跳过。
    提交数只作状态打印。仓库尚未建立时（rc != 0）原命题成立且更强，同样
    PASS——这样脚本被拷到别处也不会误报。

    探针沿用 `rev-parse` 而非 `git log`：后者在「已建仓库、尚无提交」的
    窗口也返回非零，本机 2026-08-25 init 后实测 `rev-parse 0 / log 128`，
    若仍用旧探针此刻会假 PASS。`repo` 参数仅为让负向注入能在临时仓库里
    复算（正式注册表调用不传参），不影响生产判据。
    """
    root = str(repo) if repo else str(P.ROOT)

    def _run(argv):
        try:
            r = subprocess.run(argv, cwd=root,
                               capture_output=True, timeout=10)
            return r.returncode, r.stdout.decode('utf-8', 'replace')
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return -1, ''

    rc_rev, _ = _run(['git', 'rev-parse', '--is-inside-work-tree'])
    _, n_out = _run(['git', 'rev-list', '--count', '--all'])
    n_commit = n_out.strip() or '0'
    _, cur_out = _run(['git', 'branch', '--show-current'])
    cur = cur_out.strip()
    _, br_out = _run(['git', 'branch', '--format=%(refname:short)'])
    others = [b.strip() for b in br_out.splitlines()
              if b.strip() and b.strip() != cur]

    ok = (rc_rev != 0) or not others
    return Assert('交付', 'P6', '无待合并/清理的 feature 分支',
                  PASS if ok else FAIL,
                  '其他本地分支 0 条',
                  'rev-parse %d / 提交 %s / 当前 %s / 其他分支 %s'
                  % (rc_rev, n_commit, cur or '—', others or '无'),
                  '§六 第 1 条以文档归档替代分支清理')


def delivery_p7():
    """P7: WARN 基线 40 条 (同部署 P8)。"""
    a = deploy_p8()
    return Assert('交付', 'P7', a.premise, a.status,
                  a.expected, a.actual, a.impact)


DELIVERY_ASSERTS = [
    delivery_p1, delivery_p2, delivery_p3, delivery_p4,
    delivery_p5, delivery_p6, delivery_p7,
]


# ─── README 断言 (R1-R8) ───
# 与前两组的区别：前两组校验「计划文档末章列出的前提」，本组校验的是
# README 自身的**声明**——计数、交叉引用、闸门数字、编码约定。
# 选题标准：只收「可机器复算 + 已经或很可能失准」的声明。
# README 的工具脚本计数已两次过时（7 -> 9 -> 10），§10.16 曾悬空引用，
# 都是靠人撞见才发现的；本组把这些改成跑一条命令就暴露。

def _readme():
    return _read(P.SKILL_DEV / 'README.md')


def _re1(text, pat):
    """取第一个捕获组；无匹配返回 None。用于从 README 提取声明值。"""
    m = re.search(pat, text)
    return m.group(1) if m else None


def readme_r1():
    """R1: §四 的工具脚本清单与计数（三处数字 + 文件名集合）。

    README §四 同时声明了四个值：标题「十个」、正文「现有 10 个文件」、
    「4 个 .ps1」、「6 个 .py」。它们必须互相一致，且与 tools\\ 实测一致。
    期望值取 README 声明值（正则提取），实测值取文件系统——所以改了
    tools\\ 却忘了改 README，或改了 README 某一处漏改另一处，都会 FAIL。

    计数只算 tools\\ 顶层，这是刻意的：§四 讲的是「工具脚本」本身，
    而 2026-08-25 起 tools\\ 下出现了第一个子目录 hooks\\（git 钩子与其
    安装器）。钩子不是工具脚本，不该混进这个数；但也不能因此就不管——
    否则子目录会变成文档的盲区。故计数维持顶层语义，而**清单核对改为
    递归**：hooks\\ 里的文件名同样必须在 README 中被提到。这样新增子目录
    文件而忘记写文档，仍会 FAIL。
    """
    text = _readme()
    cn = {'七': 7, '八': 8, '九': 9, '十': 10, '十一': 11, '十二': 12}
    title = cn.get(_re1(text, r'##\s*四、([一二三四五六七八九十]+)个工具脚本'))
    total = _re1(text, r'`skill_dev\\tools\\`\s*现有\s*(\d+)\s*个文件')
    n_ps1 = _re1(text, r'(\d+)\s*个\s*`\.ps1`')
    n_py = _re1(text, r'(\d+)\s*个\s*`\.py`')
    declared = (title,
                int(total) if total else None,
                int(n_ps1) if n_ps1 else None,
                int(n_py) if n_py else None)

    files = [f for f in Path(P.TOOLS_DIR).iterdir() if f.is_file()]
    real_ps1 = [f.name for f in files if f.suffix.lower() == '.ps1']
    real_py = [f.name for f in files if f.suffix.lower() == '.py']
    real = (len(files), len(files), len(real_ps1), len(real_py))

    # 文件名逐个核对：README 正文应提到每个脚本的 stem（含扩展名的写法不统一，
    # 故只查 stem）。这比单纯比计数强——换名字而数量不变也能抓到。
    # 递归覆盖子目录（见 docstring），__pycache__ 是构建产物，排除。
    all_files = [f for f in Path(P.TOOLS_DIR).rglob('*')
                 if f.is_file() and '__pycache__' not in f.parts]
    missing = [f.stem for f in all_files if f.stem not in text]

    ok = declared == real and not missing
    return Assert('README', 'R1', '§四 工具脚本清单与计数',
                  PASS if ok else FAIL,
                  '标题/总数/ps1/py = %s' % (declared,),
                  '实测 = %s%s' % (real,
                                   '' if not missing
                                   else '，README 未提及: %s' % missing),
                  '§四 全节、§10.15/§10.16 的模块归属描述')


def readme_r2():
    """R2: 章节交叉引用无悬空。

    README 用 §10.x 大量互相引用。引用集合必须是标题集合的子集，
    差集非空即悬空引用。本条是从真实事故来的：§10.16 曾被 :57 与
    §10.15 约束 3 附注两处引用，而章节实体当时并不存在。
    注意标题级别 ## / ### / #### 混用（§10.15 是 ##，§10.13 是 ###），
    正则必须覆盖 2-4 级，否则会误报一片悬空。
    """
    text = _readme()
    refs = set(re.findall(r'§\s*(10\.\d+)', text))
    secs = set(re.findall(r'(?m)^#{2,4}\s*(10\.\d+)', text))
    dangling = sorted(refs - secs)
    return Assert('README', 'R2', '§10.x 交叉引用无悬空',
                  PASS if not dangling else FAIL,
                  '引用集 ⊆ 标题集',
                  '无悬空 (%d 引用/%d 章节)' % (len(refs), len(secs))
                  if not dangling else '悬空: %s' % dangling,
                  '文档可导航性；曾发生 §10.16 双处悬空')


def readme_r3():
    """R3: §10.16 声明的断言总条数 = 本脚本实际条数（自指闭环）。

    README §10.16 写「共 N 条断言」。N 必须等于三组挂载列表长度之和。
    这条是整个闭环的锁扣：以后任何人往本脚本增删断言而不改 README，
    立刻 FAIL。期望值取 README 声明值，实测值取 len()——方向不能反，
    反了就变成 README 自动跟随脚本，报警能力归零。
    """
    text = _readme()
    declared = _re1(text, r'共\s*\*\*(\d+)\s*条\*\*断言')
    real = len(DEPLOY_ASSERTS) + len(DELIVERY_ASSERTS) + len(README_ASSERTS)
    ok = declared is not None and int(declared) == real
    return Assert('README', 'R3', '§10.16 断言总数自指一致',
                  PASS if ok else FAIL,
                  str(declared), str(real),
                  '§10.16 覆盖范围小节全部数字')


def readme_r4():
    """R4: §10.15 记的闸门数字 OK 689 / FAIL 0 / WARN 40 仍成立。

    这是 README 里唯一需要实跑外部脚本才能复算的声明（约 2.4 秒）。
    值得付这个代价：689 这个数是「.ps1 数 3->4 多一条 BOM 校验」推出来的，
    工具层每次增减 .ps1 都会让它失准，而它同时被 §10.15 用作「除 +1 外
    全部逐项一致」的论据。
    """
    text = _readme()
    m = re.search(r'`validate-skills\.py --both`\s*OK\s*(\d+)\s*/\s*'
                  r'FAIL\s*(\d+)\s*/\s*WARN\s*(\d+)', text)
    declared = m.groups() if m else None
    try:
        r = subprocess.run(
            [sys.executable, str(P.TOOLS_DIR / 'validate-skills.py'), '--both'],
            capture_output=True, timeout=180)
        out = (r.stdout or b'').decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired) as e:
        return Assert('README', 'R4', '§10.15 闸门数字 689/0/40', FAIL,
                      str(declared), '闸门未能执行: %s' % e,
                      '§10.15「除 +1 外全部逐项一致」的论据')
    m2 = re.search(r'OK\s*条目数:\s*(\d+)\s+FAIL\s*条目数:\s*(\d+)\s+'
                   r'WARN\s*条目数:\s*(\d+)', out)
    real = m2.groups() if m2 else None
    ok = declared is not None and declared == real
    return Assert('README', 'R4', '§10.15 闸门数字 689/0/40',
                  PASS if ok else FAIL,
                  'OK/FAIL/WARN = %s' % (declared,),
                  '实跑 = %s' % (real,),
                  '§10.15「除 +1 外全部逐项一致」的论据')


def readme_r5():
    """R5: README 自身编码卫生（无 BOM / 无 CR / 无替换字符）。

    README §四 立了两条编码约定（.ps1 带 BOM、写出文件无 BOM），
    但没人校验 README 自己。它被反复用 SearchReplace 编辑，
    一次编码事故就会静默注入 BOM、CRLF 或 U+FFFD 乱码。
    """
    raw = (P.SKILL_DEV / 'README.md').read_bytes()
    has_bom = raw[:3] == b'\xef\xbb\xbf'
    n_cr = raw.count(b'\r')
    n_repl = raw.decode('utf-8-sig').count('\ufffd')
    ok = (not has_bom) and n_cr == 0 and n_repl == 0
    return Assert('README', 'R5', 'README 编码卫生',
                  PASS if ok else FAIL,
                  '无 BOM / CR 0 / 乱码 0',
                  'BOM %s / CR %d / 乱码 %d' % (has_bom, n_cr, n_repl),
                  '文档可 diff 性与跨平台一致性')


def readme_r6():
    """R6: :80 行号漂移标注里的 `$DST` 计数结论仍成立。

    §四 那段的行号已整齐漂移 5 行，按「历史陈述只标注不改写」原则原句
    保留，但标注里给出了一个**不依赖行号的结论**：$DST 仍是 4 处、
    仍无对 $DST 的整体删除语句。该结论支撑「重跑派生不会删掉 9 个分片
    目录」这一操作安全判断，必须守住。
    按既有原则，本条只查内容特征与计数，不查行号。
    """
    text = _readme()
    declared = _re1(text, r'`\$DST`\s*仍是\s*(\d+)\s*处')
    real = _count_lines_with(P.TOOLS_DIR / 'derive-from-upstream.ps1', '$DST')
    body = _read(P.TOOLS_DIR / 'derive-from-upstream.ps1')
    # 「无对 $DST 整体删除」= 不存在 Remove-Item 直接作用于裸 $DST 的行
    bad = [ln.strip() for ln in body.splitlines()
           if 'Remove-Item' in ln and re.search(r'\$DST\s*(?![\w:])', ln)
           and 'Join-Path' not in ln]
    ok = declared is not None and int(declared) == real and not bad
    return Assert('README', 'R6', '$DST 计数与删除范围',
                  PASS if ok else FAIL,
                  '%s 处 + 无整体删除' % declared,
                  '%d 处%s' % (real, '' if not bad else '，发现整体删除: %s' % bad),
                  '「重跑派生不会删掉 9 个分片目录」的安全判断')


def readme_r7():
    """R7: §10.16 记载的命令行开关与本脚本实现一致。

    本脚本的组开关（GROUPS 中的 flag）必须都在 README §10.16 里有交代。
    否则会出现「脚本支持三组、文档只写两组」的静默漂移——这正是本次
    新增 README 组时必须同步改文档的那一笔。
    """
    text = _readme()
    idx = text.find('## 10.16')
    section = text[idx:] if idx >= 0 else ''
    flags = [g[0] for g in GROUPS]
    absent = [f for f in flags if f not in section]
    ok = bool(section) and not absent
    return Assert('README', 'R7', '§10.16 开关与实现一致',
                  PASS if ok else FAIL,
                  '记载 %s' % flags,
                  '§10.16 未找到' if not section
                  else ('全部已记载' if ok else '缺: %s' % absent),
                  '§10.16 用法小节的可执行性')


def readme_r8():
    """R8: §六 声明的 throw 条数 = 派生脚本实测 throw 行数 = 探针负向用例数。

    §六 那段写着「共 7 处，全在 derive-from-upstream.ps1 内」，并声明这 7 条
    已被负向探针逐条实测。这是个三方一致性声明，任何一方单独变动都会让另两方
    的说法失真：加一处 throw 而不加用例，README 的「已全部验证」就成了空话；
    删一条用例而不改文档同理。故三方同时断言。
    探针侧数的是 brk_ 前缀函数个数减 1 —— 减掉的那个是 already-ok 正向对照，
    它不对应任何 throw。
    """
    declared = _re1(_readme(), r'共\s*(\d+)\s*处，全在\s*`derive-from-upstream\.ps1`\s*内')
    real = _count_lines_with(P.TOOLS_DIR / 'derive-from-upstream.ps1', 'throw ')
    probe = P.TOOLS_DIR / 'throw-probe.py'
    if not probe.exists():
        n_neg = None
    else:
        n_brk = len(re.findall(r'(?m)^def (brk_\w+)\(', _read(probe)))
        n_neg = n_brk - 1  # 减去 already-ok 正向对照
    ok = (declared is not None and n_neg is not None
          and int(declared) == real == n_neg)
    return Assert('README', 'R8', 'throw 条数与探针用例数',
                  PASS if ok else FAIL,
                  '声明 %s 处 = 实测 = 负向用例数' % declared,
                  '实测 %d 处 / 负向用例 %s'
                  % (real, '探针脚本缺失' if n_neg is None else n_neg),
                  '§六「7 条 throw 已全部负向验证」这句声明的真实性')


README_ASSERTS = [
    readme_r1, readme_r2, readme_r3, readme_r4,
    readme_r5, readme_r6, readme_r7, readme_r8,
]


# ─── 断言组注册表 ───
# 加第三组时才发现原来的 main() 用 `'--delivery' not in args` 反向互斥来选组，
# 这种写法只在恰好两组时成立：加 --readme 后它不会关掉前两组。改为显式注册表，
# 顺带修掉原写法的第二个缺陷——拼错开关（如 --deply）会被当作"无参数"静默跑全部。
GROUPS = [
    ('--deploy', '部署计划前提断言 (P1-P13)', DEPLOY_ASSERTS),
    ('--delivery', '交付计划前提断言 (P1-P7)', DELIVERY_ASSERTS),
    ('--readme', 'README 声明断言 (R1-R8)', README_ASSERTS),
]


# ─── 输出与主函数 ───

def _print_section(results):
    for r in results:
        tag = '[%s]' % r.status
        print('  %-7s %-4s %-28s 期望: %-20s 实测: %s'
              % (tag, r.pid, r.premise, r.expected, r.actual))
        if r.status == FAIL:
            print('         ↳ 失效: %s' % r.impact)
        elif r.status == MANUAL:
            print('         ↳ 备注: %s' % r.actual)


def main():
    args = sys.argv[1:]
    known = [g[0] for g in GROUPS]
    unknown = [a for a in args if a not in known]
    if unknown:
        print('未知参数: %s' % unknown)
        print('可用: %s（不带参数则跑全部）' % ' '.join(known))
        sys.exit(2)

    # 显式选择：给了开关就只跑被点到的组，没给就跑全部。
    selected = [g for g in GROUPS if g[0] in args] or GROUPS

    all_results = []
    for _flag, title, fns in selected:
        print('== %s ==' % title)
        results = [fn() for fn in fns]
        _print_section(results)
        all_results.extend(results)
        print()

    n_pass = sum(1 for r in all_results if r.status == PASS)
    n_fail = sum(1 for r in all_results if r.status == FAIL)
    n_skip = sum(1 for r in all_results if r.status == SKIP)
    n_manual = sum(1 for r in all_results if r.status == MANUAL)

    print('-' * 60)
    print('合计: %d PASS, %d FAIL, %d SKIP, %d MANUAL'
          % (n_pass, n_fail, n_skip, n_manual))
    sys.exit(1 if n_fail > 0 else 0)


if __name__ == '__main__':
    main()
