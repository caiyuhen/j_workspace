@echo off
REM ===========================================================================
REM MedAg Windows 可执行文件构建脚本
REM
REM 产出：dist\MedAg.exe（单文件，双击即用）
REM 可写数据在首次运行时落到：%%LOCALAPPDATA%%\MedAg
REM
REM 用法：
REM   1) 双击本脚本，或在项目根目录执行 build_windows.bat
REM   2) 可选：先激活自己的虚拟环境，脚本会使用其中的 python/pyinstaller
REM ===========================================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo [1/4] 检查 Python ...
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 python，请先安装 Python 3.10+ 并加入 PATH。
    exit /b 1
)

echo [2/4] 安装/更新依赖 ...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [错误] 业务依赖安装失败。
    exit /b 1
)
python -m pip install pyinstaller
if errorlevel 1 (
    echo [错误] PyInstaller 安装失败。
    exit /b 1
)

echo [3/4] 清理旧产物 ...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo [4/4] PyInstaller 打包（可能需要数分钟）...
python -m PyInstaller MedAg.spec --noconfirm --clean
if errorlevel 1 (
    echo [错误] 打包失败，请把上方日志贴给开发人员。
    exit /b 1
)

echo.
echo ===========================================================================
echo 构建完成： %CD%\dist\MedAg.exe
echo 首次运行会在 %%LOCALAPPDATA%%\MedAg 下创建数据库与可写目录。
echo 排错时可用控制台版：把 MedAg.spec 里 console=False 改为 True 重新构建。
echo ===========================================================================
endlocal
