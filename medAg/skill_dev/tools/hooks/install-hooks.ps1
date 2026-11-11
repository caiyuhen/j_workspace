# install-hooks.ps1 —— 把 skill_dev\tools\hooks 挂成本仓库的钩子目录
#
# 为什么不直接往 .git\hooks\ 里拷文件：
#   .git\ 不受版本控制，拷进去的钩子不随克隆传播，换机器就丢，
#   而且改动无法被 review。改用 core.hooksPath 指向版本化目录，
#   钩子本体跟着仓库走，只有这一行配置需要每台机器跑一次。
#
# 本脚本刻意不执行 git init。建仓库是不可逆的语义变更（会让交付计划 P6
# 从 PASS 翻转为 FAIL），必须由人显式决定，不能由安装脚本顺手做掉。

$ErrorActionPreference = 'Stop'

# 仓库根不自己推导，dot-source 路径模块拿。
#
# 起初这里写的是 Split-Path (Split-Path $PSScriptRoot -Parent) -Parent，
# 照抄了 tools\ 下各脚本「上溯两级」的惯例——错的：本脚本在 tools\hooks\，
# 比 tools\ 深一级，两级只能上溯到 skill_dev\。实测：
#   上溯两级 = d:\d\solo\medAg\skill_dev   (错)
#   上溯三级 = d:\d\solo\medAg             (对)
# 改成写死三级也能跑，但那等于在第二处复制路径推导规则，且绕过了
# MEDAG_ROOT / config.json 覆盖。改为复用 medag-paths.ps1（它就在上一级），
# 仓库根仍只有一处定义。
. (Join-Path (Split-Path $PSScriptRoot -Parent) 'medag-paths.ps1')

$root = $MedagRoot
$hooksRel = 'skill_dev/tools/hooks'
$hooksAbs = Join-Path $root 'skill_dev\tools\hooks'

Write-Output "仓库根: $root"

function Invoke-Git {
    param([Parameter(Mandatory = $true)][string[]]$GitArgs)
    # 原生命令往 stderr 写东西时，PowerShell 5 在 $ErrorActionPreference='Stop'
    # 下会把它升级成终止错误（NativeCommandError）。实测后果：本目录非仓库时
    # git rev-parse 的 "fatal: not a git repository" 让脚本在探针那一行就崩掉，
    # 下面整段引导文字一个字都没打印，用户只看到一段红色调用栈——恰好把本脚本
    # 最该说清的那件事（不代跑 git init 及其代价）吞掉了。
    # 故原生调用一律走这里，局部降级为 Continue，只取退出码和输出。
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & git @GitArgs 2>&1
        return [pscustomobject]@{
            Code = $LASTEXITCODE
            Out  = ($out | ForEach-Object { "$_" }) -join "`n"
        }
    } finally {
        $ErrorActionPreference = $old
    }
}

# 1. 必须已经是 git 仓库
$probe = Invoke-Git @('-C', $root, 'rev-parse', '--is-inside-work-tree')
if ($probe.Code -ne 0) {
    Write-Output ''
    Write-Output '错误: 这里还不是 git 仓库，无法安装钩子。'
    Write-Output '本脚本不会替你跑 git init —— 建仓库会推翻交付计划 P6'
    Write-Output '（该条断言的正是「本仓库非 git 仓库」）以及若干文档声明，'
    Write-Output '需要你先确认并同步文档，再手动执行：'
    Write-Output "    git -C `"$root`" init"
    exit 1
}

# 2. 钩子目录必须存在
if (-not (Test-Path $hooksAbs)) {
    Write-Output "错误: 找不到钩子目录 $hooksAbs"
    exit 1
}

# 3. 挂载
$set = Invoke-Git @('-C', $root, 'config', 'core.hooksPath', $hooksRel)
if ($set.Code -ne 0) {
    Write-Output "错误: git config 失败：$($set.Out)"
    exit 1
}

# 回读校验：不信任写入成功，只信读回来的值。
$read = Invoke-Git @('-C', $root, 'config', '--get', 'core.hooksPath')
$actual = $read.Out.Trim()
Write-Output "core.hooksPath = $actual"

if ($actual -ne $hooksRel) {
    Write-Output "错误: 回读值与期望不一致（期望 $hooksRel）。"
    exit 1
}

Write-Output ''
Write-Output '已安装。当前钩子:'
Get-ChildItem $hooksAbs -File | ForEach-Object { Write-Output "  $($_.Name)" }
Write-Output ''
Write-Output '验证: 改一个文件后 git commit，应看到 "pre-commit: 跑前提断言"。'
Write-Output '卸载: git -C <root> config --unset core.hooksPath'
Write-Output ''
Write-Output '注意: git commit --no-verify 可绕过钩子，这是 git 的设计，'
Write-Output '      钩子本身无法封堵，别把它当强制闸门。'
