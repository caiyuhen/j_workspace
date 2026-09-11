#!/bin/bash
# Docker 离线安装脚本 (CentOS/RHEL/Ubuntu)
# 使用方法: sudo bash install_docker.sh

set -e

# 检测操作系统
detect_os() {
    if [ -f /etc/os-release ]; then
        . /etc/os-release
        OS=$ID
        VER=$VERSION_ID
    else
        echo "无法检测操作系统"
        exit 1
    fi
}

# 安装 Docker (CentOS/RHEL)
install_docker_centos() {
    echo "正在安装 Docker (CentOS/RHEL)..."
    
    # 安装依赖
    yum install -y yum-utils device-mapper-persistent-data lvm2
    
    # 安装本地 RPM 包
    cd "$(dirname "$0")/../packages/docker"
    
    if ls *.rpm 1> /dev/null 2>&1; then
        yum localinstall -y *.rpm
    else
        echo "错误: 未找到 Docker RPM 包"
        echo "请将以下文件放入 packages/docker/ 目录:"
        echo "  - docker-ce-*.rpm"
        echo "  - docker-ce-cli-*.rpm"
        echo "  - containerd.io-*.rpm"
        echo "  - docker-compose-plugin-*.rpm"
        exit 1
    fi
    
    # 启动 Docker
    systemctl start docker
    systemctl enable docker
    
    echo "Docker 安装完成"
}

# 安装 Docker (Ubuntu/Debian)
install_docker_ubuntu() {
    echo "正在安装 Docker (Ubuntu/Debian)..."
    
    # 安装依赖
    apt-get update
    apt-get install -y apt-transport-https ca-certificates curl gnupg lsb-release
    
    # 安装本地 DEB 包
    cd "$(dirname "$0")/../packages/docker"
    
    if ls *.deb 1> /dev/null 2>&1; then
        dpkg -i *.deb || apt-get install -f -y
    else
        echo "错误: 未找到 Docker DEB 包"
        echo "请将以下文件放入 packages/docker/ 目录:"
        echo "  - docker-ce_*.deb"
        echo "  - docker-ce-cli_*.deb"
        echo "  - containerd.io_*.deb"
        echo "  - docker-compose-plugin_*.deb"
        exit 1
    fi
    
    # 启动 Docker
    systemctl start docker
    systemctl enable docker
    
    echo "Docker 安装完成"
}

# 主流程
main() {
    # 检查 root 权限
    if [ "$EUID" -ne 0 ]; then
        echo "请使用 root 权限运行此脚本"
        exit 1
    fi
    
    detect_os
    
    echo "检测到操作系统: $OS $VER"
    
    case $OS in
        centos|rhel|rocky|almalinux)
            install_docker_centos
            ;;
        ubuntu|debian)
            install_docker_ubuntu
            ;;
        *)
            echo "不支持的操作系统: $OS"
            exit 1
            ;;
    esac
    
    # 验证安装
    echo ""
    echo "验证安装..."
    docker --version
    docker compose version
    
    echo ""
    echo "================================"
    echo "Docker 安装成功!"
    echo "================================"
}

main "$@"
