# ============================================================
# 一键构建所有加密镜像 (Windows PowerShell 版本)
# 运行方法: powershell -ExecutionPolicy Bypass -File .\build_encrypted_images.ps1
# 或右键 -> 以 PowerShell 运行
# ============================================================

# --- 颜色输出函数 ---
function Write-ColorOutput {
    param(
        [string]$Message,
        [string]$Color = "White"
    )
    Write-Host $Message -ForegroundColor $Color
}

# --- 项目根目录 ---
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Resolve-Path (Join-Path $ScriptDir "..\..")
$ServicesDir = Join-Path $ProjectRoot "services"

Write-ColorOutput "========================================" "Green"
Write-ColorOutput "  数字孪生系统 - 加密镜像构建工具" "Green"
Write-ColorOutput "========================================" "Green"
Write-ColorOutput ""
Write-ColorOutput "项目根目录: $ProjectRoot" "Yellow"
Write-ColorOutput ""

# --- 服务清单（名称 端口）---
$Services = @(
    @{ Name = "license-service"; Port = 8006 },
    @{ Name = "patient-service"; Port = 8003 },
    @{ Name = "simulation-service"; Port = 8001 },
    @{ Name = "visualization-service"; Port = 8002 },
    @{ Name = "ocr-service"; Port = 8004 },
    @{ Name = "xray-analysis-service"; Port = 8005 },
    @{ Name = "report-gateway"; Port = 8000 }
)

# --- 检查 Docker ---
Write-ColorOutput ">>> 检查 Docker 是否运行..." "Yellow"
try {
    $null = docker info 2>&1
    Write-ColorOutput "  ✓ Docker 正常" "Green"
} catch {
    Write-ColorOutput "错误: Docker 未启动或不可访问" "Red"
    exit 1
}
Write-ColorOutput ""

# --- 开始构建 ---
Write-ColorOutput ">>> 开始构建 $($Services.Count) 个加密镜像..." "Yellow"
Write-ColorOutput ""

$Failed = New-Object System.Collections.Generic.List[string]

foreach ($Service in $Services) {
    $ServiceName = $Service.Name
    $Port = $Service.Port

    Write-ColorOutput "------------------------------------------------"
    Write-ColorOutput "正在构建: $ServiceName (端口 $Port)" "Yellow"

    $ServiceDir = Join-Path $ServicesDir $ServiceName

    if (-not (Test-Path $ServiceDir)) {
        Write-ColorOutput "  ✗ 目录不存在: $ServiceDir" "Red"
        $Failed.Add("$ServiceName(目录缺失)")
        continue
    }

    # 优先使用加密 Dockerfile
    $Dockerfile = Join-Path $ServiceDir "Dockerfile.encrypted"
    if (-not (Test-Path $Dockerfile)) {
        Write-ColorOutput "  ✗ 未找到 Dockerfile.encrypted，尝试使用普通 Dockerfile" "Yellow"
        $Dockerfile = Join-Path $ServiceDir "Dockerfile"
    }

    if (-not (Test-Path $Dockerfile)) {
        Write-ColorOutput "  ✗ 没有可用的 Dockerfile" "Red"
        $Failed.Add("$ServiceName(Dockerfile缺失)")
        continue
    }

    Write-ColorOutput "  使用 Dockerfile: $(Split-Path $Dockerfile -Leaf)"
    $ImageName = "digital-twin-${ServiceName}:latest"
    Write-ColorOutput "  目标镜像: $ImageName"

    # --- 构建镜像 ---
    docker build -f $Dockerfile -t $ImageName $ServiceDir
    if ($LASTEXITCODE -eq 0) {
        Write-ColorOutput "  ✓ ${ServiceName} 构建成功" "Green"
    } else {
        Write-ColorOutput "  ✗ ${ServiceName} 构建失败" "Red"
        $Failed.Add($ServiceName)
    }
    Write-ColorOutput ""
}

# --- 总结 ---
Write-ColorOutput "------------------------------------------------"
if ($Failed.Count -eq 0) {
    Write-ColorOutput "✓ 全部 $($Services.Count) 个镜像构建成功！" "Green"
} else {
    Write-ColorOutput "✗ 失败 $($Failed.Count) 个服务:" "Red"
    foreach ($s in $Failed) {
        Write-ColorOutput "  - $s" "Red"
    }
}

Write-ColorOutput ""
Write-ColorOutput ">>> 当前镜像列表:" "Yellow"
docker images | Select-String "digital-twin"
Write-ColorOutput ""
Write-ColorOutput "下一步: 执行 docker-compose -f docker-compose.encrypted.yml up -d 启动服务" "Cyan"
