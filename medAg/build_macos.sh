#!/usr/bin/env bash
# ===========================================================================
# MedAg macOS 可执行文件构建脚本
#
# 重要：PyInstaller 不支持跨平台编译，本脚本必须在 macOS 上运行
#       （实体 Mac、macOS 虚拟机，或 GitHub Actions 的 macos runner）。
#
# 产出：
#   dist/MedAg.app              macOS 应用包（推荐，双击或拖入 Applications）
#   dist/MedAg/                 可执行目录（onedir，命令行启动 dist/MedAg/MedAg）
#   dist/MedAg-macos-universal.dmg   可分发的磁盘映像（与 downloads/manifest.json 同名）
#
# 可写数据在首次运行时落到：~/Library/Application Support/MedAg
#
# 用法：
#   chmod +x build_macos.sh
#   ./build_macos.sh
# ===========================================================================
set -euo pipefail
cd "$(dirname "$0")"

echo "[1/5] 检查 Python ..."
if ! command -v python3 >/dev/null 2>&1; then
    echo "[错误] 未找到 python3，请先安装 Python 3.10+（推荐 brew install python）。"
    exit 1
fi
PY=python3
echo "使用: $($PY --version)"

echo "[2/5] 创建虚拟环境并安装依赖 ..."
if [ ! -d ".venv-build" ]; then
    $PY -m venv .venv-build
fi
# shellcheck disable=SC1091
source .venv-build/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pyinstaller

# macOS GUI 后端依赖：pywebview 通过 PyObjC 调用系统 WebKit，
# 独立虚拟环境里需要显式安装，否则 .app 窗口无法创建。
python -m pip install pyobjc-core pyobjc-framework-Cocoa pyobjc-framework-WebKit

echo "[3/5] 清理旧产物 ..."
rm -rf build dist

echo "[4/5] PyInstaller 打包 ..."
# 注意：PyInstaller 在指定 .spec 文件时禁止再传 makespec 选项，
# 传 --windowed / --target-arch 会直接报
#   ERROR: option(s) not allowed ... makespec options not valid when a .spec
# 并中断构建。窗口模式已由 spec 里的 console=False 固定，目标架构改由
# 环境变量 MEDAG_TARGET_ARCH 传给 spec。
#
# 默认跟随本机解释器架构（Intel 出 x86_64，Apple Silicon 出 arm64）。
# 若要构建 Intel + Apple Silicon 通用二进制，需显式设置：
#   MEDAG_TARGET_ARCH=universal2 ./build_macos.sh
# 注意这会要求所有依赖都提供 universal2 轮子；PyPI 上 numpy / pandas /
# scipy / matplotlib 通常只提供 x86_64 与 arm64 两个独立轮子，直接开通用
# 会因为二进制架构不匹配而报错，故不做自动启用以避免踩坑。
if [ -n "${MEDAG_TARGET_ARCH:-}" ]; then
    echo "目标架构：$MEDAG_TARGET_ARCH（由环境变量指定）"
else
    echo "目标架构：$(python -c 'import platform;print(platform.machine())')（本机原生）"
fi
python -m PyInstaller MedAg.spec --noconfirm --clean

echo "[5/5] 生成 DMG ..."
# 用临时目录做 dmg 源：放入 .app + 指向 /Applications 的软链，
# 用户挂载后可直接把应用拖拽进 Applications 完成安装。
APP_PATH="dist/MedAg.app"
if [ ! -d "$APP_PATH" ]; then
    echo "[错误] 未找到 $APP_PATH，无法生成 DMG。"
    exit 1
fi
STAGE="$(mktemp -d)"
cp -R "$APP_PATH" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "MedAg" -srcfolder "$STAGE" \
    -ov -format UDZO dist/MedAg-macos-universal.dmg
rm -rf "$STAGE"

echo ""
echo "==========================================================================="
echo "构建完成："
echo "  应用包 : $(pwd)/dist/MedAg.app"
echo "  可执行 : $(pwd)/dist/MedAg/MedAg"
echo "  安装包 : $(pwd)/dist/MedAg-macos-universal.dmg"
echo ""
echo "上架下载（可选）：把 dist/MedAg-macos-universal.dmg 复制到项目 downloads/ 目录，"
echo "  登录后顶栏的「下载客户端」即可直接下载（文件名需与 manifest.json 一致）。"
echo ""
echo "分发注意："
echo "  - 未做 Apple 开发者签名时，对方首次打开需在"
echo "    系统设置 -> 隐私与安全性 中允许，或执行："
echo "    xattr -dr com.apple.quarantine /path/MedAg.app"
echo "  - 正式对外分发建议加入 codesign + notarize（Developer ID）。"
echo "==========================================================================="
