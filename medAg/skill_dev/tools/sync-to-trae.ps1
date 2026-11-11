# sync-to-trae.ps1
# 把 skill_dev\skills 下的二开源码部署到 TRAE skill 目录，使其可被调用。
#
# 用法:
#   powershell -File sync-to-trae.ps1                    # 部署全部 21 个
#   powershell -File sync-to-trae.ps1 -Name paper-writer # 只部署一个
#   powershell -File sync-to-trae.ps1 -DryRun            # 只看会改什么，不落盘
param(
    [string]$Name = '',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'

# 路径统一由 medag-paths.ps1 解析（环境变量 > medag\config.json > 自动推导），
# 本文件不写死任何机器相关的绝对路径。
. (Join-Path $PSScriptRoot 'medag-paths.ps1')

$SRC   = Join-Path $MedagSkillDev 'skills'
$TRAE  = $MedagTrae

if (-not (Test-Path $SRC))  { throw "源目录不存在: $SRC（先跑 derive-from-upstream.ps1）" }
if (-not (Test-Path $TRAE)) { throw "TRAE skill 目录不存在: $TRAE" }

$dirs = if ($Name) {
    $one = Join-Path $SRC $Name
    if (-not (Test-Path $one)) { throw "二开源码中没有 skill: $Name" }
    @(Get-Item $one)
} else {
    Get-ChildItem $SRC -Directory
}

$deployed = 0
$skipped  = 0
foreach ($d in $dirs) {
    $skillMd = Join-Path $d.FullName 'SKILL.md'
    if (-not (Test-Path $skillMd)) {
        Write-Host ("SKIP  {0} (缺少 SKILL.md)" -f $d.Name)
        $skipped++
        continue
    }
    $target = Join-Path $TRAE $d.Name
    if ($DryRun) {
        $state = if (Test-Path $target) { '覆盖' } else { '新增' }
        $n = (Get-ChildItem $d.FullName -Recurse -File).Count
        Write-Host ("DRY   {0}  [{1}]  {2} 个文件" -f $d.Name, $state, $n)
    } else {
        if (Test-Path $target) { Remove-Item $target -Recurse -Force }
        New-Item -ItemType Directory -Force -Path $target | Out-Null
        Copy-Item (Join-Path $d.FullName '*') $target -Recurse -Force
        Write-Host ("OK    {0}" -f $d.Name)
    }
    $deployed++
}

Write-Host ''
if ($DryRun) {
    Write-Host ("dry-run: 待部署 {0} 个，跳过 {1} 个（未修改任何文件）" -f $deployed, $skipped)
} else {
    Write-Host ("deployed: {0}，skipped: {1}" -f $deployed, $skipped)
    Write-Host ("TRAE skills 目录当前共 {0} 个" -f (Get-ChildItem $TRAE -Directory).Count)
    Write-Host '注意: 这些 skill 刻意不写入 skill-config.json 的 managedSkills，靠目录扫描发现。'
}
