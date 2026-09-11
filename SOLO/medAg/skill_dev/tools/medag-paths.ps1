# medag-paths.ps1 —— 工具层统一的路径解析（PowerShell 侧）
#
# 与 medag_paths.py 同源同规则，供 .ps1 脚本 dot-source 引入:
#     . (Join-Path $PSScriptRoot 'medag-paths.ps1')
#
# 解析优先级（三层，逐层回退）:
#   1. 环境变量 MEDAG_ROOT / MEDAG_TRAE_SKILLS —— 临时覆盖，不落盘
#   2. skill_dev\medag\config.json 中的非空字段 —— 布局特殊时手工指定
#   3. 自动推导 —— 默认路径，无需任何配置
#
# 自动推导依据: 本文件固定位于 <repo_root>\skill_dev\tools\，
# 故 repo_root = $PSScriptRoot 的上两级；TRAE 目录 = %USERPROFILE%\.trae-cn\skills。
#
# 引入后可用的变量:
#   $MedagRoot       仓库根
#   $MedagSkillDev   skill_dev 目录（注意: 各 .ps1 里原有的 $ROOT 指的是这一层）
#   $MedagTrae       TRAE skills 目录

$MedagToolsDir = $PSScriptRoot
$MedagSkillDev = Split-Path -Parent $MedagToolsDir
$MedagRoot     = Split-Path -Parent $MedagSkillDev

$script:MedagConfig = @{}
$_cfgFile = Join-Path (Join-Path $MedagSkillDev 'medag') 'config.json'
if (Test-Path $_cfgFile) {
    # 配置文件损坏不应让所有脚本挂掉——自动推导本身就是可用的默认值，故静默降级。
    try {
        $script:MedagConfig = Get-Content $_cfgFile -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        Write-Warning "config.json 解析失败，改用自动推导: $_cfgFile"
    }
}

function Resolve-MedagPath($envKey, $cfgKey, $fallback) {
    # 空串与纯空白都视为"未设置"，这样 config.json 里留空即表示走推导。
    $v = [Environment]::GetEnvironmentVariable($envKey)
    if ($v -and $v.Trim()) { return $v.Trim() }
    if ($script:MedagConfig -and $script:MedagConfig.PSObject.Properties[$cfgKey]) {
        $v = $script:MedagConfig.$cfgKey
        if ($v -and "$v".Trim()) { return "$v".Trim() }
    }
    return $fallback
}

$MedagRoot = Resolve-MedagPath 'MEDAG_ROOT' 'repo_root' $MedagRoot

# 覆盖值可能指向不存在的路径。此处必须先校验再拼接：PowerShell 的 Join-Path 会校验
# 驱动器是否存在，对 'X:\...' 这类盘符直接抛 DriveNotFound，且返回空值——下游拿到空
# 字符串会比报错更难排查。故给出可操作的错误信息，并改用 [IO.Path]::Combine 做纯字
# 符串拼接，不触发驱动器校验。
if (-not (Test-Path -LiteralPath $MedagRoot)) {
    throw "仓库根不存在: $MedagRoot（来源：环境变量 MEDAG_ROOT 或 medag\config.json 的 repo_root；留空即自动推导）"
}

$MedagSkillDev = [IO.Path]::Combine($MedagRoot, 'skill_dev')
$MedagTrae     = Resolve-MedagPath 'MEDAG_TRAE_SKILLS' 'trae_skills_dir' `
                     ([IO.Path]::Combine($env:USERPROFILE, '.trae-cn', 'skills'))
