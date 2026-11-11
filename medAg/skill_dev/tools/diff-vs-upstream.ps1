# diff-vs-upstream.ps1
# 对比三层内容差异，用于二开过程中随时确认改动范围。
#
#   -Mode local     二开源码 vs 上游原始（默认）：看自己改了什么
#   -Mode deployed  二开源码 vs 已部署到 TRAE 的版本：看是否需要重新部署
#   -Mode pull      拉取上游最新并显示上游自身的更新
param(
    [ValidateSet('local', 'deployed', 'pull')]
    [string]$Mode = 'local',
    [string]$Name = ''
)
$ErrorActionPreference = 'Stop'

# 路径统一由 medag-paths.ps1 解析（环境变量 > medag\config.json > 自动推导）。
# 注意：本文件原有的 $ROOT 指 skill_dev 这一层，对应 $MedagSkillDev。
. (Join-Path $PSScriptRoot 'medag-paths.ps1')

$ROOT = $MedagSkillDev
$UP   = Join-Path $ROOT 'upstream'
$SRC  = Join-Path $ROOT 'skills'
$TRAE = $MedagTrae

# 二开 skill 名 -> 上游原始目录
$MAP = @{}
$MAP['academic-paper-strategist'] = Join-Path $UP 'academic-paper-skills\strategist'
$MAP['academic-paper-composer']   = Join-Path $UP 'academic-paper-skills\composer'
$MAP['paper-writer']              = Join-Path $UP 'paper-writer-skill'
foreach ($d in (Get-ChildItem (Join-Path $UP 'thunphan-paper-pilot\.claude\skills') -Directory -ErrorAction SilentlyContinue)) {
    $MAP[$d.Name] = $d.FullName
}

function Compare-Tree($aRoot, $bRoot, $label) {
    # 只比较两边共有的文本文件内容，以及各自独有的文件
    $ex = @('.git', '.github')
    function Get-Rel($root) {
        if (-not (Test-Path $root)) { return @{} }
        $h = @{}
        foreach ($f in (Get-ChildItem $root -Recurse -File)) {
            $rel = $f.FullName.Substring($root.Length).TrimStart('\')
            if ($ex | Where-Object { $rel -like "$_\*" -or $rel -like "$_/*" }) { continue }
            $h[$rel] = $f.FullName
        }
        return $h
    }
    $a = Get-Rel $aRoot
    $b = Get-Rel $bRoot
    $diff = @()
    foreach ($k in $a.Keys) {
        if (-not $b.ContainsKey($k)) { $diff += "  + 仅本地有: $k"; continue }
        $ha = (Get-FileHash $a[$k] -Algorithm MD5).Hash
        $hb = (Get-FileHash $b[$k] -Algorithm MD5).Hash
        if ($ha -ne $hb) { $diff += "  ~ 内容不同: $k" }
    }
    foreach ($k in $b.Keys) {
        if (-not $a.ContainsKey($k)) { $diff += "  - 仅对端有: $k" }
    }
    if ($diff.Count -eq 0) {
        Write-Host ("SAME  {0}" -f $label)
    } else {
        Write-Host ("DIFF  {0}" -f $label)
        $diff | ForEach-Object { Write-Host $_ }
    }
    return $diff.Count
}

if ($Mode -eq 'pull') {
    foreach ($r in @('academic-paper-skills', 'thunphan-paper-pilot', 'paper-writer-skill')) {
        $p = Join-Path $UP $r
        Write-Host "=== $r ==="
        $before = (git -C $p rev-parse HEAD)
        git -C $p fetch --depth 1 origin 2>&1 | Out-Null
        git -C $p reset --hard origin/HEAD 2>&1 | Out-Null
        $after = (git -C $p rev-parse HEAD)
        if ($before -eq $after) {
            Write-Host "  上游无更新 ($($after.Substring(0,7)))"
        } else {
            Write-Host "  上游已更新: $($before.Substring(0,7)) -> $($after.Substring(0,7))"
            Write-Host '  下一步: 跑 derive-from-upstream.ps1 重新派生，然后手工合回你的改动'
        }
    }
    exit 0
}

$names = if ($Name) { @($Name) } else { (Get-ChildItem $SRC -Directory).Name }
$total = 0
foreach ($n in $names) {
    $mine = Join-Path $SRC $n
    if ($Mode -eq 'local') {
        if (-not $MAP.ContainsKey($n)) {
            Write-Host ("NEW   {0} (无上游对应，纯自研 skill)" -f $n)
            continue
        }
        $total += Compare-Tree $mine $MAP[$n] $n
    } else {
        $total += Compare-Tree $mine (Join-Path $TRAE $n) $n
    }
}
Write-Host ''
Write-Host ("mode={0}  差异条目合计: {1}" -f $Mode, $total)
