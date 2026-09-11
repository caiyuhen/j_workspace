# Docker 离线安装包下载指南

本文档说明如何下载 Docker 离线安装包，用于医院内网部署。

## 一、CentOS 7 / RHEL 7

### 下载地址

```bash
# 创建目录
mkdir -p deploy/packages/docker
cd deploy/packages/docker

# 下载 Docker CE 及依赖
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-ce-20.10.24-3.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-ce-cli-20.10.24-3.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/containerd.io-1.6.9-3.1.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-compose-plugin-2.18.1-1.el7.x86_64.rpm

# 可选：下载依赖包
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-buildx-plugin-0.10.5-1.el7.x86_64.rpm
```

### 验证文件

```bash
ls -la deploy/packages/docker/
# 应该看到以下文件：
# containerd.io-1.6.9-3.1.el7.x86_64.rpm
# docker-ce-20.10.24-3.el7.x86_64.rpm
# docker-ce-cli-20.10.24-3.el7.x86_64.rpm
# docker-compose-plugin-2.18.1-1.el7.x86_64.rpm
```

## 二、CentOS 8 / Rocky Linux 8 / AlmaLinux 8

### 下载地址

```bash
mkdir -p deploy/packages/docker
cd deploy/packages/docker

# 下载 Docker CE 及依赖
wget https://download.docker.com/linux/centos/8/x86_64/stable/Packages/docker-ce-20.10.24-3.el8.x86_64.rpm
wget https://download.docker.com/linux/centos/8/x86_64/stable/Packages/docker-ce-cli-20.10.24-3.el8.x86_64.rpm
wget https://download.docker.com/linux/centos/8/x86_64/stable/Packages/containerd.io-1.6.9-3.1.el8.x86_64.rpm
wget https://download.docker.com/linux/centos/8/x86_64/stable/Packages/docker-compose-plugin-2.18.1-1.el8.x86_64.rpm
```

## 三、Ubuntu 20.04 / 22.04

### 下载地址

```bash
mkdir -p deploy/packages/docker
cd deploy/packages/docker

# Ubuntu 20.04
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/docker-ce_20.10.24~3-0~ubuntu-focal_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/docker-ce-cli_20.10.24~3-0~ubuntu-focal_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/containerd.io_1.6.9-1_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/docker-compose-plugin_2.18.1-1~ubuntu.20.04~focal_amd64.deb

# Ubuntu 22.04
wget https://download.docker.com/linux/ubuntu/dists/jammy/pool/stable/amd64/docker-ce_20.10.24~3-0~ubuntu-jammy_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/jammy/pool/stable/amd64/docker-ce-cli_20.10.24~3-0~ubuntu-jammy_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/jammy/pool/stable/amd64/containerd.io_1.6.9-1_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/jammy/pool/stable/amd64/docker-compose-plugin_2.18.1-1~ubuntu.22.04~jammy_amd64.deb
```

## 四、使用阿里云镜像加速（国内环境）

如果 Docker 官方下载速度慢，可以使用阿里云镜像：

```bash
# 阿里云 Docker CE 镜像（CentOS 7）
wget https://mirrors.aliyun.com/docker-ce/linux/centos/7/x86_64/stable/Packages/docker-ce-20.10.24-3.el7.x86_64.rpm
wget https://mirrors.aliyun.com/docker-ce/linux/centos/7/x86_64/stable/Packages/docker-ce-cli-20.10.24-3.el7.x86_64.rpm
wget https://mirrors.aliyun.com/docker-ce/linux/centos/7/x86_64/stable/Packages/containerd.io-1.6.9-3.1.el7.x86_64.rpm
wget https://mirrors.aliyun.com/docker-ce/linux/centos/7/x86_64/stable/Packages/docker-compose-plugin-2.18.1-1.el7.x86_64.rpm
```

## 五、批量下载脚本

创建 `download_docker.sh`：

```bash
#!/bin/bash
# 下载 Docker 离线安装包

OS=${1:-centos7}  # centos7, centos8, ubuntu20, ubuntu22

mkdir -p deploy/packages/docker
cd deploy/packages/docker

case $OS in
    centos7)
        BASE_URL="https://download.docker.com/linux/centos/7/x86_64/stable/Packages"
        FILES=(
            "docker-ce-20.10.24-3.el7.x86_64.rpm"
            "docker-ce-cli-20.10.24-3.el7.x86_64.rpm"
            "containerd.io-1.6.9-3.1.el7.x86_64.rpm"
            "docker-compose-plugin-2.18.1-1.el7.x86_64.rpm"
        )
        ;;
    centos8)
        BASE_URL="https://download.docker.com/linux/centos/8/x86_64/stable/Packages"
        FILES=(
            "docker-ce-20.10.24-3.el8.x86_64.rpm"
            "docker-ce-cli-20.10.24-3.el8.x86_64.rpm"
            "containerd.io-1.6.9-3.1.el8.x86_64.rpm"
            "docker-compose-plugin-2.18.1-1.el8.x86_64.rpm"
        )
        ;;
    ubuntu20)
        BASE_URL="https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64"
        FILES=(
            "docker-ce_20.10.24~3-0~ubuntu-focal_amd64.deb"
            "docker-ce-cli_20.10.24~3-0~ubuntu-focal_amd64.deb"
            "containerd.io_1.6.9-1_amd64.deb"
            "docker-compose-plugin_2.18.1-1~ubuntu.20.04~focal_amd64.deb"
        )
        ;;
    *)
        echo "Usage: $0 [centos7|centos8|ubuntu20]"
        exit 1
        ;;
esac

echo "下载 Docker 安装包 ($OS)..."
for file in "${FILES[@]}"; do
    echo "下载: $file"
    wget -c "$BASE_URL/$file"
done

echo "下载完成!"
ls -lh
```

## 六、版本说明

| 组件 | 版本 | 说明 |
|------|------|------|
| Docker CE | 20.10.24 | 社区版 |
| Docker CLI | 20.10.24 | 命令行工具 |
| containerd | 1.6.9 | 容器运行时 |
| Docker Compose | 2.18.1 | 容器编排工具 |

## 七、注意事项

1. **版本匹配**：确保下载的版本与目标操作系统匹配
2. **依赖检查**：某些系统可能需要额外安装依赖包
3. **架构确认**：确保下载的是 x86_64 架构的包
4. **文件完整性**：下载后验证文件大小是否正确
