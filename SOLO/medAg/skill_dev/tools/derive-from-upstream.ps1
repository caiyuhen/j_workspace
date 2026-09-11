# 从 upstream 派生可编辑的二开源码到 skill_dev\skills，并自动应用本地适配
$ErrorActionPreference = 'Stop'

# 路径统一由 medag-paths.ps1 解析（环境变量 > medag\config.json > 自动推导）。
# 注意：本文件原有的 $ROOT 指 skill_dev 这一层，对应 $MedagSkillDev。
. (Join-Path $PSScriptRoot 'medag-paths.ps1')

$ROOT = $MedagSkillDev
$UP   = Join-Path $ROOT 'upstream'
$DST  = Join-Path $ROOT 'skills'

function Write-Utf8NoBom($path, $text) {
    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($path, $text, $enc)
}

function Copy-Skill($fromDir, $name) {
    $target = Join-Path $DST $name
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    Copy-Item (Join-Path $fromDir '*') $target -Recurse -Force
    # 二开副本内不保留 .git
    $g = Join-Path $target '.git'
    if (Test-Path $g) { Remove-Item $g -Recurse -Force }
    return $target
}

$count = 0

# --- 1. academic-paper-skills: strategist + composer ---
$aps = Join-Path $UP 'academic-paper-skills'
$t = Copy-Skill (Join-Path $aps 'strategist') 'academic-paper-strategist'
Copy-Item (Join-Path $aps 'examples') $t -Recurse -Force
Copy-Item (Join-Path $aps 'LICENSE') (Join-Path $t 'LICENSE.txt') -Force
$count++
$t = Copy-Skill (Join-Path $aps 'composer') 'academic-paper-composer'
Copy-Item (Join-Path $aps 'examples') $t -Recurse -Force
Copy-Item (Join-Path $aps 'LICENSE') (Join-Path $t 'LICENSE.txt') -Force
$count++

# 适配 1: gap_analysis.py 第334行 f-string 嵌套同类型引号（仅 Python 3.12+ 合法）
$gap = Join-Path $DST 'academic-paper-strategist\scripts\gap_analysis.py'
$txt = [System.IO.File]::ReadAllText($gap, [System.Text.Encoding]::UTF8)
$bad = 'f"Status: {"' + [char]0x2713 + ' VALID" if validation[''valid''] else "' + [char]0x26A0 + ' INVALID"}"'
$good = 'f"Status: {''' + [char]0x2713 + ' VALID'' if validation[''valid''] else ''' + [char]0x26A0 + ' INVALID''}"'
if ($txt.Contains($bad)) {
    $txt = $txt.Replace($bad, $good)
    Write-Utf8NoBom $gap $txt
    "fstring-fix: applied"
} elseif ($txt.Contains($good)) {
    "fstring-fix: already-ok"
} else {
    throw "fstring-fix: PATTERN NOT FOUND - upstream changed, inspect manually"
}

# --- 2. Paper Pilot: 18 个 paper-* skill ---
$pilot = Join-Path $UP 'thunphan-paper-pilot\.claude\skills'
foreach ($d in (Get-ChildItem $pilot -Directory)) {
    Copy-Skill $d.FullName $d.Name | Out-Null
    $count++
}

# --- 3. paper-writer ---
$pw = Copy-Skill (Join-Path $UP 'paper-writer-skill') 'paper-writer'
$count++
Remove-Item (Join-Path $pw '.github') -Recurse -Force -ErrorAction SilentlyContinue

# 适配 2: 47 处 ~/.claude/skills/paper-writer/ 绝对路径 -> 相对路径
$rewrite = 0
foreach ($f in @('SKILL.md', 'references\hook-compatibility.md')) {
    $fp = Join-Path $pw $f
    if (-not (Test-Path $fp)) { throw "missing $f" }
    $c = [System.IO.File]::ReadAllText($fp, [System.Text.Encoding]::UTF8)
    $m = ([regex]'~/\.claude/skills/paper-writer/').Matches($c).Count
    if ($m -gt 0) {
        $c = [regex]::Replace($c, '~/\.claude/skills/paper-writer/', '')
        Write-Utf8NoBom $fp $c
        $rewrite += $m
    }
}
"path-rewrite: $rewrite"

# 适配 3: Team Mode 表后插入 TRAE 环境说明
$sk = Join-Path $pw 'SKILL.md'
$c = [System.IO.File]::ReadAllText($sk, [System.Text.Encoding]::UTF8)
$anchor = '| レッドチーム | 中心的主張の敵対的科学レビュー（Phase 6.5） | `~/.claude/agents/paper-red-team.md` | opus |'
$noteLines = @(
    '',
    '',
    '> **TRAE 环境适配说明**：上表中的 `~/.claude/agents/*.md` 是 Claude Code 的',
    '> subagent 定义文件，本机（TRAE）未安装这些文件。在 TRAE 中运行 Team Mode 时，',
    '> 请改用通用子代理（Task 工具）并把该行「役割」列的职责描述作为子代理的任务提示，',
    '> 不要尝试读取 `~/.claude/agents/` 下的路径。'
)
$note = $noteLines -join "`n"
if ($c.Contains('TRAE 环境适配说明')) {
    "trae-note: already-present"
} elseif ($c.Contains($anchor)) {
    $c = $c.Replace($anchor, $anchor + $note)
    Write-Utf8NoBom $sk $c
    "trae-note: applied"
} else {
    throw "trae-note: ANCHOR NOT FOUND - upstream changed, inspect manually"
}

"derived-count: $count"

# --- 4. 补丁层：重放 skill_dev\patches\<skill>\ 下的自定义扩展 ---
# 结构: patches\<skill>\replace.json  = [{file,find,replace,expect,why}] 文本替换
#       patches\<skill>\files\**      = 覆盖/新增文件（原样叠加）
$PATCH = Join-Path $ROOT 'patches'
$pReplace = 0
$pFiles = 0
$pSkills = 0
if (Test-Path $PATCH) {
    foreach ($pd in (Get-ChildItem $PATCH -Directory | Sort-Object Name)) {
        $skillDir = Join-Path $DST $pd.Name
        if (-not (Test-Path $skillDir)) {
            throw ("patch: skill '{0}' 不存在于二开层，补丁目录名写错或上游已移除该 skill" -f $pd.Name)
        }
        $pSkills++

        $rj = Join-Path $pd.FullName 'replace.json'
        if (Test-Path $rj) {
            $json = [System.IO.File]::ReadAllText($rj, [System.Text.Encoding]::UTF8)
            foreach ($r in @($json | ConvertFrom-Json)) {
                $fp = Join-Path $skillDir $r.file
                if (-not (Test-Path $fp)) {
                    throw ("patch[{0}]: 目标文件不存在 {1}" -f $pd.Name, $r.file)
                }
                $c = [System.IO.File]::ReadAllText($fp, [System.Text.Encoding]::UTF8)
                $hit = ([regex]::Matches($c, [regex]::Escape($r.find))).Count
                if ($hit -eq 0) {
                    if ($c.Contains($r.replace)) {
                        "patch[{0}] {1}: already-ok" -f $pd.Name, $r.file
                        continue
                    }
                    throw ("patch[{0}]: find 文本在 {1} 中未找到且 replace 也不存在 —— 上游已变更，需人工核对。理由: {2}" -f $pd.Name, $r.file, $r.why)
                }
                if ($r.expect -and $hit -ne [int]$r.expect) {
                    throw ("patch[{0}]: {1} 命中 {2} 处，期望 {3} 处" -f $pd.Name, $r.file, $hit, $r.expect)
                }
                $c = $c.Replace($r.find, $r.replace)
                Write-Utf8NoBom $fp $c
                $pReplace += $hit
            }
        }

        $fdir = Join-Path $pd.FullName 'files'
        if (Test-Path $fdir) {
            foreach ($f in (Get-ChildItem $fdir -Recurse -File)) {
                $rel = $f.FullName.Substring($fdir.Length).TrimStart('\')
                $dest = Join-Path $skillDir $rel
                $dp = Split-Path $dest -Parent
                if (-not (Test-Path $dp)) { New-Item -ItemType Directory -Force -Path $dp | Out-Null }
                Copy-Item $f.FullName $dest -Force
                $pFiles++
            }
        }
    }
}
"patch-skills: $pSkills  patch-replace: $pReplace  patch-files: $pFiles"
