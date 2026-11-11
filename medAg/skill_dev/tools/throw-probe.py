"""throw-probe.py —— derive-from-upstream.ps1 的 throw 分支负向探针

用法：
    python throw-probe.py            # 跑全部用例，结束后删除临时沙箱
    python throw-probe.py --keep     # 保留沙箱目录（排查失败用例时用）
退出码：0 = 全部通过，1 = 有 FAIL，2 = 环境不满足（fixture 失效等）

每条用例：从 pristine 快照恢复沙箱 upstream\\ 与 patches\\ -> 施加最小破坏
-> 跑 derive-from-upstream.ps1 -> 比对退出码与错误文案关键片段。

两条硬约束：
  1. 破坏点只能落在 upstream\\ 或 patches\\ —— skills\\ 每轮都被 Copy-Skill
     整目录重建（Remove-Item -Recurse -Force），改它没有意义。
  2. 必须在隔离沙箱里跑。正因为派生脚本会强删重建目标目录，直接在仓库里
     跑探针会破坏 skills\\。沙箱通过给子进程设 MEDAG_ROOT 实现整体重定向，
     本进程自身的 medag_paths 仍指向真实仓库（脚本源码从那里取）。

新增/删除用例时请同步 README §六 的 throw 清单与 assert-premises.py 的 R8
（R8 断言「README 声明的 throw 条数 == 实测 throw 行数 == brk_ 函数数 - 1」，
其中 -1 是 already-ok 正向对照）。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import medag_paths as P

SCRIPT = Path(P.TOOLS_DIR) / 'derive-from-upstream.ps1'

# 沙箱在 setup() 里建立，这些全局量随之填充。
SBX = None
SD = None
PRISTINE = None
GAP = PW_SKILL = PW_HOOK = PJ = None


def setup():
    """建沙箱：SBX/pristine/{upstream,patches} 为只读快照，SBX/skill_dev 为工作区。"""
    global SBX, SD, PRISTINE, GAP, PW_SKILL, PW_HOOK, PJ
    SBX = Path(tempfile.mkdtemp(prefix='medag-throw-probe-'))
    SD = SBX / 'skill_dev'
    PRISTINE = SBX / 'pristine'
    SD.mkdir(parents=True)
    PRISTINE.mkdir()
    shutil.copytree(P.UPSTREAM_DIR, PRISTINE / 'upstream')
    shutil.copytree(P.PATCHES_DIR, PRISTINE / 'patches')

    GAP = (SD / 'upstream' / 'academic-paper-skills' / 'strategist'
           / 'scripts' / 'gap_analysis.py')
    PW_SKILL = SD / 'upstream' / 'paper-writer-skill' / 'SKILL.md'
    PW_HOOK = (SD / 'upstream' / 'paper-writer-skill' / 'references'
               / 'hook-compatibility.md')
    PJ = SD / 'patches' / 'paper-writer' / 'replace.json'


def rt(p):
    return p.read_text(encoding='utf-8')


def wt(p, s):
    p.write_text(s, encoding='utf-8', newline='')


def _onerr(func, path, exc):
    # 上游是真 git checkout，.git\objects\pack\*.idx 带只读位，
    # rmtree 会 WinError 5；清位后重试。
    os.chmod(path, 0o700)
    func(path)


def rmtree(p):
    if Path(p).exists():
        shutil.rmtree(p, onerror=_onerr)


def restore():
    for name in ('upstream', 'patches'):
        dst = SD / name
        rmtree(dst)
        shutil.copytree(PRISTINE / name, dst)
    rmtree(SD / 'skills')


def run():
    env = dict(os.environ)
    env['MEDAG_ROOT'] = str(SBX)
    r = subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
         '-File', str(SCRIPT)],
        capture_output=True, env=env, cwd=str(SBX),
    )
    # PowerShell 的中文错误文案是 UTF-8 字节，按 gbk 解会造成断言假阴性。
    def dec(b):
        return b.decode('utf-8', 'replace')
    return r.returncode, dec(r.stdout), dec(r.stderr)


# ─── 破坏函数：每个对应 derive-from-upstream.ps1 里的一处 throw ───

def brk_fstring():
    """:53  fstring-fix 的三种形态全部失配"""
    s = rt(GAP)
    old = 'f"Status: {"\u2713 VALID" if validation[\'valid\'] else "\u26a0 INVALID"}"'
    assert old in s, 'fixture 失效: 上游待修 fstring 形态未找到'
    wt(GAP, s.replace(old, 'f"Status: {STATUS_TEXT_RENAMED_BY_UPSTREAM}"'))


def brk_missing():
    """:72  依赖的目标文件缺失"""
    assert PW_HOOK.exists(), 'fixture 失效: hook-compatibility.md 不存在'
    PW_HOOK.unlink()


def brk_anchor():
    """:103 追加 TRAE 适配说明所依赖的 anchor 行失配"""
    s = rt(PW_SKILL)
    old = '| \u30ec\u30c3\u30c9\u30c1\u30fc\u30e0 |'
    assert old in s, 'fixture 失效: trae-note anchor 未找到'
    wt(PW_SKILL, s.replace(old, '| RedTeamRenamed |', 1))


def brk_patchdir():
    """:119 补丁目录名不对应任何已派生 skill"""
    d = SD / 'patches' / 'no-such-skill-xyz'
    d.mkdir(parents=True)
    (d / 'replace.json').write_text('[]', encoding='utf-8')


def brk_patchfile():
    """:129 replace.json 的 file 指向不存在的文件"""
    a = json.loads(rt(PJ))
    a[0]['file'] = 'references\\NOT-EXIST.md'
    wt(PJ, json.dumps(a, ensure_ascii=False, indent=2))


def brk_nofind():
    """:138 find 未命中且 replace 也不在文件中"""
    a = json.loads(rt(PJ))
    a[0]['find'] = 'ZZZ_FIND_NEVER_PRESENT_ZZZ'
    a[0]['replace'] = 'ZZZ_REPLACE_NEVER_PRESENT_ZZZ'
    a[0].pop('expect', None)
    wt(PJ, json.dumps(a, ensure_ascii=False, indent=2))


def brk_expect():
    """:141 命中次数与 expect 不符"""
    a = json.loads(rt(PJ))
    a[0]['expect'] = 99
    wt(PJ, json.dumps(a, ensure_ascii=False, indent=2))


def brk_alreadyok():
    """正向对照：上游已自行采纳该改动 -> find 不命中但 replace 已在 -> already-ok"""
    a = json.loads(rt(PJ))
    s = rt(PW_SKILL)
    assert a[0]['find'] in s, 'fixture 失效: find 文本不在上游 SKILL.md'
    wt(PW_SKILL, s.replace(a[0]['find'], a[0]['replace'], 1))


# (标签, 破坏函数, 输出中必须出现的关键片段, 期望退出码)
CASES = [
    (':53  fstring 模式全失配', brk_fstring, 'fstring-fix', 1),
    (':72  目标文件缺失', brk_missing, 'missing', 1),
    (':103 trae-note anchor 失配', brk_anchor, 'trae-note', 1),
    (':119 补丁目录名不对应 skill', brk_patchdir, 'no-such-skill-xyz', 1),
    (':129 replace.json 的 file 不存在', brk_patchfile, 'NOT-EXIST', 1),
    (':138 find 未命中且 replace 也不在', brk_nofind, '\u4eba\u5de5\u6838\u5bf9', 1),
    (':141 命中数与 expect 不符', brk_expect, '\u671f\u671b', 1),
    ('[\u5bf9\u7167] already-ok \u5e42\u7b49\u5206\u652f', brk_alreadyok,
     'already-ok', 0),
]


def main():
    args = sys.argv[1:]
    unknown = [a for a in args if a != '--keep']
    if unknown:
        print('未知参数: %s' % unknown)
        print('可用: --keep（保留沙箱目录）')
        return 2
    keep = '--keep' in args

    if not SCRIPT.exists():
        print('!! 派生脚本不存在: %s' % SCRIPT)
        return 2
    for d in (P.UPSTREAM_DIR, P.PATCHES_DIR):
        if not Path(d).is_dir():
            print('!! 源目录不存在: %s' % d)
            return 2

    setup()
    print('沙箱: %s' % SBX)
    ok = 0
    fail = 0
    try:
        for label, brk, expect_text, expect_code in CASES:
            restore()
            try:
                brk()
            except AssertionError as e:
                print('=' * 72)
                print('CASE %-34s fixture 失效 => FAIL (%s)' % (label, e))
                fail += 1
                continue
            code, out, err = run()
            blob = out + '\n' + err
            hit = expect_text in blob
            good = (code == expect_code) and hit
            print('=' * 72)
            print('CASE %-34s expect_exit=%d actual=%d  文案命中=%s  => %s'
                  % (label, expect_code, code, hit, 'PASS' if good else 'FAIL'))
            lines = [l.rstrip() for l in blob.splitlines() if l.strip()]
            for l in lines[:6]:
                print('   | ' + l[:190])
            if good:
                ok += 1
            else:
                fail += 1
        print('=' * 72)
        print('TOTAL: %d PASS / %d FAIL' % (ok, fail))
    finally:
        if keep:
            print('沙箱保留: %s' % SBX)
        else:
            rmtree(SBX)
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
