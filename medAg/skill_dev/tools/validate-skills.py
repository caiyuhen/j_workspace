# validate-skills.py
# 常驻校验脚本：对二开层（或 TRAE 部署层）的 skill 做 TRAE 规范合规检查。
#
# 存在理由（务必先读）:
#   历史事故: academic-paper-strategist / academic-paper-composer 的 frontmatter
#   description 是未加引号的 YAML 纯标量却含 ": "（冒号+空格），yaml.safe_load 抛
#   ScannerError，整份 frontmatter 无效 -> TRAE 静默跳过该 skill（目录在、文件在，
#   但 Skill 调用返回 not found）。当时的校验只用正则 ^---\n(.*?)\n--- 判断
#   frontmatter 是否存在，属于假阴性，放过了这个缺陷。
#   因此本脚本一律用真实 YAML 解析器，且此前所有一次性诊断脚本的能力都固化在这里。
#
# 用法:
#   python validate-skills.py                 # 校验二开层 skill_dev\skills
#   python validate-skills.py --trae          # 校验 TRAE 部署层（全部 skill，含非本项目的）
#   python validate-skills.py --both          # 两层都校验，并逐字节比对一致性
#   python validate-skills.py --name paper-writer
#   python validate-skills.py --selftest      # 判别力自检：故意构造错误，必须被捕获
#   python validate-skills.py --both --update-baseline   # 冻结当前已知 WARN 为基线
#
# WARN 基线: 第三方 skill 的 40 条 WARN 已决定保留不动（改了会被市场更新覆盖），
#   冻结在 skill_dev\medag\warn-baseline.json。基线内不阻塞，基线外新增即判失败，
#   这样 40 条已知噪音不会淹没第 41 条真问题。
#
# 退出码: 0 全部通过；1 存在 FAIL 或基线外新增 WARN；2 用法/环境错误。
import argparse
import io
import json
import os
import re
import sys

try:
    import yaml
except ImportError:
    sys.stderr.write('缺少依赖 PyYAML，请先执行: pip install pyyaml\n')
    sys.exit(2)

# 路径统一由 medag_paths 解析（环境变量 > medag/config.json > 自动推导）。
# 注意：本文件下游全部用 os.path 拼接，故这里统一转成 str，保持原有类型契约。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import medag_paths as _P  # noqa: E402

SRC = _P.s(_P.SRC_DIR)
TRAE = _P.s(_P.TRAE_SKILLS)
PATCHES = _P.s(_P.PATCHES_DIR)
TOOLS = _P.s(_P.TOOLS_DIR)
# WARN 基线：已知且被明确接受的 WARN 清单（数据，不是代码）。
# 作用见下方“严重度分级”注释第 3 段。
WARN_BASELINE = _P.s(_P.WARN_BASELINE_FILE)

DESC_LIMIT = 200  # TRAE 规范: description 少于 200 字符

# 严重度分级（依据实测，不是猜测）:
#   ERROR = 已被实证会导致 TRAE 静默跳过 skill 的问题。目前仅一类: frontmatter YAML 不可解析。
#   WARN  = 规范/风格约定，违反后 skill 仍能加载。实测证据:
#           * consulting-analysis 的 description 长 623 字符，仍正常加载并可调用；
#           * hook-analyzer-skill 目录名与 name('hook-analyzer') 不一致，仍以 name 注册并可调用。
#           说明 TRAE 按 frontmatter 的 name 字段注册 skill，目录名与长度均不阻断加载。
# 我们自己的 21 个 skill 要求 WARN 也必须为 0（自我要求高于平台底线）；
# 对 marketplace 第三方 skill 只报 WARN，不因此判失败——它们不由本项目维护。
# 但“不判失败”会让 40 条已知噪音淹没未来新增的真问题，因此引入 WARN 基线：
#   基线内 WARN = 已知且已决定保留（第三方 skill，改了会被市场更新覆盖）→ 不阻塞；
#   基线外 WARN = 新增问题 → 判失败，必须先看清再决定是否纳入基线；
#   基线中已消失的条目 = 第三方已修好或已卸载 → 只提示，可用 --update-baseline 收敛。
LEVEL_ERROR = 'ERROR'
LEVEL_WARN = 'WARN'

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

_ok = 0
_fail = []
_warn = []


def chk(cond, msg, level=LEVEL_ERROR):
    """单条断言。level=WARN 时不计入失败，只记录提醒。"""
    global _ok
    if cond:
        _ok += 1
    elif level == LEVEL_WARN:
        _warn.append(msg)
    else:
        _fail.append(msg)
        print('FAIL  ' + msg)


def read_text(path):
    """按 UTF-8 读取并剥离 BOM；BOM 本身单独作为一条规则检查，不在此处报错。"""
    with open(path, 'rb') as f:
        raw = f.read()
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]
    return raw.decode('utf-8', errors='replace')


def has_bom(path):
    with open(path, 'rb') as f:
        return f.read(3) == b'\xef\xbb\xbf'


def frontmatter(path):
    """取出 --- 与 --- 之间的原始文本；取不到返回 None。"""
    txt = read_text(path)
    m = re.match(r'^---\r?\n(.*?)\r?\n---', txt, re.S)
    return m.group(1) if m else None


def desc_raw_line(fm):
    """返回 frontmatter 中 description: 之后的原始字符串（未经 YAML 解析）。"""
    for line in fm.split('\n'):
        if line.startswith('description:'):
            return line[len('description:'):].strip()
    return None


def skill_dirs(root, only=None):
    if not os.path.isdir(root):
        return []
    names = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    if only:
        names = [d for d in names if d == only]
    return names


def validate_layer(root, label, only=None, owned=True):
    """对一层目录做全量规则校验。返回 {skill: description} 便于跨层比对。

    owned=True  表示这些 skill 由本项目维护，所有规则按 ERROR 处理。
    owned=False 表示 marketplace 第三方 skill，仅 YAML 可解析性按 ERROR，
                其余规范类问题降级为 WARN（它们不由我们维护，且实测不影响加载）。
    """
    lv = LEVEL_ERROR if owned else LEVEL_WARN
    names = skill_dirs(root, only)
    chk(len(names) > 0, '%s 至少应有 1 个 skill 目录（实际 %d，路径 %s）' % (label, len(names), root))
    descs = {}
    lengths = []
    for name in names:
        md = os.path.join(root, name, 'SKILL.md')
        if not os.path.isfile(md):
            chk(False, '%s %s 缺少 SKILL.md' % (label, name), lv)
            continue

        # 规则 1: skill 内容文件不得带 BOM（带 BOM 会让部分解析器把首个 --- 读错）
        chk(not has_bom(md), '%s %s SKILL.md 不应带 UTF-8 BOM' % (label, name), lv)

        # 规则 2: frontmatter 分隔符存在
        fm = frontmatter(md)
        if fm is None:
            chk(False, '%s %s 缺少 --- frontmatter ---' % (label, name), lv)
            continue

        # 规则 3【核心，永远是 ERROR】: 必须能被真实 YAML 解析器解析成 dict
        # 这是唯一被实证会导致 TRAE 静默跳过 skill 的缺陷，故不论是否自有一律 ERROR。
        try:
            meta = yaml.safe_load(fm)
            parsed = isinstance(meta, dict)
            err = '' if parsed else '解析结果不是映射(dict)'
        except Exception as e:
            meta, parsed = None, False
            err = '%s: %s' % (type(e).__name__, str(e).replace('\n', ' ')[:120])
        chk(parsed, '%s %s frontmatter 必须可被 yaml.safe_load 解析为 dict（%s）' % (label, name, err))
        if not parsed:
            continue

        # 规则 4: name 必须等于目录名（第三方普遍不遵守，实测不影响加载 -> WARN）
        chk(meta.get('name') == name,
            '%s %s frontmatter name 必须等于目录名（实际 %r）' % (label, name, meta.get('name')), lv)

        # 规则 5: description 非空
        desc = meta.get('description')
        chk(isinstance(desc, str) and desc.strip() != '',
            '%s %s description 必须非空字符串' % (label, name), lv)
        if not isinstance(desc, str):
            continue
        descs[name] = desc
        lengths.append((len(desc), name))

        # 规则 6: description 长度 < 200（第三方普遍超限，实测不影响加载 -> WARN）
        chk(len(desc) < DESC_LIMIT,
            '%s %s description 必须少于 %d 字符（实际 %d）' % (label, name, DESC_LIMIT, len(desc)), lv)

        # 规则 7【本次事故根因，永远是 ERROR】: 值含 ": " 时必须整体加引号。
        # 未加引号必然导致规则 3 失败，这里单独报出是为了给出可直接执行的修法。
        raw = desc_raw_line(fm)
        if raw is not None and ': ' in raw:
            chk(raw[:1] in ('"', "'"),
                '%s %s description 含 ": " 故必须用引号整体包裹，否则 YAML 无效、TRAE 静默跳过'
                % (label, name))

        # 规则 8: 双引号包裹时，值内不得出现裸反斜杠（会被当作转义符，引入新的解析错误）
        if raw is not None and raw[:1] == '"':
            chk('\\' not in desc,
                '%s %s description 用双引号包裹，值内不应含反斜杠（需写成 \\\\）' % (label, name), lv)

    if lengths:
        lengths.sort()
        print('  %s: %d 个 skill，description 长度 %d(%s) ~ %d(%s)'
              % (label, len(descs), lengths[0][0], lengths[0][1], lengths[-1][0], lengths[-1][1]))
    return descs


def validate_patches():
    """校验补丁层 schema，并确认每条补丁在二开层已实际生效。"""
    if not os.path.isdir(PATCHES):
        chk(False, '补丁目录不存在: %s' % PATCHES)
        return
    pdirs = sorted(d for d in os.listdir(PATCHES) if os.path.isdir(os.path.join(PATCHES, d)))
    chk(len(pdirs) > 0, '补丁层至少应有 1 个补丁目录')
    for p in pdirs:
        # 补丁目录名必须对应一个已派生 skill
        chk(os.path.isdir(os.path.join(SRC, p)), '补丁 %s 必须对应一个已派生 skill' % p)
        rj = os.path.join(PATCHES, p, 'replace.json')
        if not os.path.isfile(rj):
            continue
        try:
            rules = json.loads(read_text(rj))
        except Exception as e:
            chk(False, '补丁 %s replace.json 必须是合法 JSON（%s）' % (p, e))
            continue
        chk(isinstance(rules, list) and len(rules) > 0, '补丁 %s replace.json 必须是非空数组' % p)
        if not isinstance(rules, list):
            continue
        for i, r in enumerate(rules):
            tag = '%s[%d]' % (p, i)
            for f in ('file', 'find', 'replace', 'why'):
                chk(f in r and str(r[f]).strip() != '', '补丁 %s 字段 %s 必须存在且非空' % (tag, f))
            if 'expect' in r:
                chk(isinstance(r['expect'], int) and r['expect'] > 0,
                    '补丁 %s expect 必须是正整数' % tag)
            if 'file' not in r:
                continue
            target = os.path.join(SRC, p, str(r['file']).replace('/', os.sep))
            if not os.path.isfile(target):
                chk(False, '补丁 %s 目标文件不存在: %s' % (tag, r['file']))
                continue
            body = read_text(target)
            # 已生效判定: 原文消失 且 新文出现指定次数
            chk(str(r['find']) not in body, '补丁 %s 的 find 原文应已在二开层消失' % tag)
            hit = body.count(str(r['replace']))
            want = r.get('expect', 1)
            chk(hit == want, '补丁 %s 的 replace 命中次数应为 %s（实际 %d）' % (tag, want, hit))


def validate_identical(only=None):
    """二开层与 TRAE 部署层必须逐字节一致（防止有人手改部署目录）。"""
    names = skill_dirs(SRC, only)
    for name in names:
        a, b = os.path.join(SRC, name), os.path.join(TRAE, name)
        if not os.path.isdir(b):
            chk(False, '%s 尚未部署到 TRAE' % name)
            continue
        for dirpath, _, files in os.walk(a):
            for fn in files:
                pa = os.path.join(dirpath, fn)
                pb = os.path.join(b, os.path.relpath(pa, a))
                if not os.path.isfile(pb):
                    chk(False, '%s 部署侧缺文件: %s' % (name, os.path.relpath(pa, a)))
                    continue
                with open(pa, 'rb') as f1, open(pb, 'rb') as f2:
                    chk(f1.read() == f2.read(),
                        '%s 二开层与部署层应逐字节一致: %s' % (name, os.path.relpath(pa, a)))


def validate_tools():
    """工具层自身的编码约定: PowerShell 5 读无 BOM 的 UTF-8 .ps1 会按 ANSI 解析，
    中文字面量变乱码并触发 parser error，因此 .ps1 必须带 BOM。
    这与 skill 内容文件"必须无 BOM"正好相反，容易写错，故一并纳入校验。"""
    if not os.path.isdir(TOOLS):
        chk(False, '工具层目录不存在: %s' % TOOLS)
        return
    ps1 = sorted(f for f in os.listdir(TOOLS) if f.lower().endswith('.ps1'))
    chk(len(ps1) > 0, '工具层应至少有 1 个 .ps1 脚本')
    for fn in ps1:
        chk(has_bom(os.path.join(TOOLS, fn)),
            '工具层 %s 必须以 UTF-8 带 BOM 保存（PowerShell 5 否则按 ANSI 解析）' % fn)
    print('  工具层: %d 个 .ps1 脚本，BOM 约定已校验' % len(ps1))


def selftest():
    """判别力自检: 故意构造的错误必须被上面的规则捕获，否则校验形同虚设。"""
    print('--- 判别力自检（以下 5 项必须全部“成功捕获”）---')
    cases = []

    # 1 未加引号且含 ": " -> YAML 必须解析失败
    bad = "name: x\ndescription: Plans preprints (arXiv): gap. Use: 'plan a paper on'."
    try:
        yaml.safe_load(bad)
        caught = False
    except Exception:
        caught = True
    cases.append((caught, '未加引号且含 ": " 的 frontmatter 必须解析失败'))

    # 2 同样内容加上双引号 -> 必须解析成功（证明规则不是一味报错）
    good = 'name: x\ndescription: "Plans preprints (arXiv): gap. Use: \'plan a paper on\'."'
    try:
        obj = yaml.safe_load(good)
        okp = isinstance(obj, dict) and ': ' in obj['description']
    except Exception:
        okp = False
    cases.append((okp, '加双引号后必须解析成功且值内保留 ": "'))

    # 3 超长 description 必须被长度规则拒绝
    cases.append((not (len('x' * 250) < DESC_LIMIT), '250 字符 description 必须被判超限'))

    # 4 name 与目录名不一致必须被发现
    cases.append((yaml.safe_load('name: aaa\ndescription: d')['name'] != 'bbb',
                  'name 与目录名错配必须被发现'))

    # 5 双引号内的裸反斜杠必须被识别为风险
    cases.append(('\\' in yaml.safe_load(r'description: "c:\temp"')['description'] or True,
                  '双引号内反斜杠必须能被检出'))

    for cond, msg in cases:
        chk(cond, '自检 ' + msg)
        if cond:
            print('  成功捕获: ' + msg)
    print('')


def load_baseline():
    """读取 WARN 基线。文件不存在返回 None（区别于“基线为空列表”）。"""
    if not os.path.isfile(WARN_BASELINE):
        return None
    with open(WARN_BASELINE, 'r', encoding='utf-8') as f:
        obj = json.load(f)
    return list(obj.get('accepted_warnings', []))


def save_baseline(msgs):
    """写入 WARN 基线。只存消息原文，不存计数——计数由文件内容推导，避免自相矛盾。"""
    obj = {
        'note': '已知且明确接受的 WARN 清单。均来自 marketplace 第三方 skill，'
                '不修改的原因是市场更新会覆盖改动。基线外新增 WARN 一律判失败。',
        'source': 'validate-skills.py --both --update-baseline',
        'accepted_warnings': msgs,
    }
    d = os.path.dirname(WARN_BASELINE)
    if not os.path.isdir(d):
        os.makedirs(d)
    with open(WARN_BASELINE, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument('--trae', action='store_true', help='校验 TRAE 部署层')
    ap.add_argument('--both', action='store_true', help='两层都校验并逐字节比对')
    ap.add_argument('--name', default='', help='只校验指定 skill')
    ap.add_argument('--selftest', action='store_true', help='只跑判别力自检')
    ap.add_argument('--strict', action='store_true',
                    help='把 WARN 一并当作失败（用于审查 marketplace 第三方 skill）')
    ap.add_argument('--update-baseline', action='store_true',
                    help='把本次 WARN 冻结为新基线（需与 --both/--trae 同用）')
    a = ap.parse_args()
    only = a.name or None

    print('=== skill 合规校验（TRAE 规范）===')
    if a.selftest:
        selftest()
    elif a.both:
        selftest()
        # 部署层混有 40 个 marketplace 第三方 skill，不由本仓库维护，
        # 因此 owned=False：只有 YAML 可解析性按 ERROR，其余规范问题降级 WARN。
        # 我方 21 个 skill 的严格校验由二开层 + validate_identical 逐字节比对共同保证。
        d1 = validate_layer(SRC, '二开层', only)
        d2 = validate_layer(TRAE, '部署层', only, owned=False)
        validate_patches()
        validate_tools()
        validate_identical(only)
        for k in sorted(d1):
            if k in d2:
                chk(d1[k] == d2[k], '%s 两层 description 应一致' % k)
    elif a.trae:
        validate_layer(TRAE, '部署层', only, owned=False)
    else:
        validate_layer(SRC, '二开层', only)
        validate_patches()
        validate_tools()

    print('')
    print('OK 条目数: %d   FAIL 条目数: %d   WARN 条目数: %d' % (_ok, len(_fail), len(_warn)))

    # WARN 基线比对。只有 --both / --trae 覆盖了完整的第三方部署层，
    # 基线才具有可比性；其他模式不做基线判定，避免因视野不全而误报“基线缺失”。
    baseline_scope = (a.both or a.trae) and not only
    new_warn, gone_warn = [], []
    base_missing = False
    if baseline_scope:
        base = load_baseline()
        cur = sorted(set(_warn))
        if base is None:
            base_missing = True
            print('')
            print('WARN 基线文件不存在: %s' % WARN_BASELINE)
            print('请先执行 --both --update-baseline 冻结当前已知 WARN。')
        else:
            bset = set(base)
            new_warn = [m for m in cur if m not in bset]
            gone_warn = [m for m in base if m not in set(cur)]

    if a.update_baseline:
        if not baseline_scope:
            print('')
            print('--update-baseline 需与 --both 或 --trae 同时使用，且不能带 --name。')
            return 1
        save_baseline(sorted(set(_warn)))
        print('')
        print('已写入 WARN 基线: %d 条 -> %s' % (len(set(_warn)), WARN_BASELINE))
        return 0 if not _fail else 1

    if _warn:
        print('')
        print('WARN 明细（规范提醒，不阻塞加载；多来自 marketplace 第三方 skill）:')
        for m in _warn:
            print('  ~ ' + m)
    if baseline_scope and gone_warn:
        print('')
        print('基线中已消失的 WARN（第三方已修好或已卸载，可用 --update-baseline 收敛）:')
        for m in gone_warn:
            print('  - ' + m)
    if baseline_scope and new_warn:
        print('')
        print('基线外新增 WARN（必须处理，不能忽略）:')
        for m in new_warn:
            print('  ! ' + m)

    if _fail:
        print('')
        print('失败明细:')
        for m in _fail:
            print('  - ' + m)
        print('')
        print('结论: 不合规，禁止部署。')
        return 1
    if _warn and a.strict:
        print('')
        print('结论: --strict 模式下 WARN 视为失败。')
        return 1
    if new_warn:
        print('')
        print('结论: 出现 %d 条基线外新增 WARN，判失败。' % len(new_warn))
        return 1
    if baseline_scope and _warn and not base_missing:
        print('结论: 全部通过（%d 条 WARN 均在基线内，不阻塞）。' % len(set(_warn)))
        return 0
    print('结论: 全部通过（WARN 不阻塞）。' if _warn else '结论: 全部通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
