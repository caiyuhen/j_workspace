"""分片逻辑测试。运行: python skill_dev\tools\test_shard.py"""
import importlib.util, json, re, sys
from pathlib import Path

# 路径由 medag_paths 统一解析，不写死绝对路径。
_TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(_TOOLS))
import medag_paths as _P

ROOT = _P.ROOT
spec = importlib.util.spec_from_file_location(
    'bms', _TOOLS / 'build-medag-skills.py')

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
    chk(len(sh) == 9, "shards 声明 9 个派生分片，实际 %d" % len(sh))
    for name, c in sh.items():
        chk(c.get('parent') == 'paper-writer',
            "%s 的 parent 为 paper-writer" % name)
        chk(bool(c.get('include')), "%s 有 include 块列表" % name)
        chk(bool(c.get('keywords')), "%s 有 keywords" % name)

EXPECT = {
    'paper-writer-discovery': 6886,
    'paper-writer-setup':     9370,
    'paper-writer-lit':       8425,
    'paper-writer-draft':    10307,
    'paper-writer-polish':    9520,
    'paper-writer-revise':    4887,
    'paper-writer-team':      7273,
    'paper-writer-ref':       5778,
    'paper-writer-guardrails': 8572,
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
    # 注意：第 9 片 paper-writer-guardrails 落地后，母片原先独占的
    # Overview / Section-Specific AI Guidelines / Status Tracking /
    # Resuming a Project / Language Support 已由分片覆盖，
    # 因此不能再额外加 8573（那会把同一批内容重复计一次）。
    # total 实测 71010 / 71157 = 99.79%，残余 3 行结构性文字（133 字符）：
    # L1 标题、其一行摘要、已被完全分配的 '## Workflow' 空壳。
    # 阈值 70900 高于「丢掉最小一块（317）后的 70693」，仍能挡住整块丢失。
    chk(total >= 70900, "9 片合计覆盖 %d / 71157" % total)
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

if __name__ == '__main__':
    test_shards_declared()
    test_extract()
    test_no_keyword_conflict()
    test_outputs()
    print('\n失败 %d 项' % len(_fail))
    sys.exit(1 if _fail else 0)
