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

# TOOLS 就是本脚本所在目录；ROOT 等路径由 medag_paths 统一解析，
# 本文件不写死任何机器相关的绝对路径。
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import medag_paths as _P  # noqa: E402

ROOT = _P.ROOT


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
