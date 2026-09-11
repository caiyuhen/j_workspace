# 离线安装包目录

本目录用于存放离线部署所需的安装包文件。

## 目录结构

```
packages/
├── docker/          # Docker 安装包
│   ├── *.rpm        # CentOS/RHEL 安装包
│   └── *.deb        # Ubuntu/Debian 安装包
└── python/          # Python 依赖包（备用）
    └── *.whl        # Python wheel 包
```

## Docker 安装包

请根据目标服务器操作系统下载对应的安装包：

### CentOS 7 / RHEL 7

需要以下文件：
- `docker-ce-20.10.24-3.el7.x86_64.rpm`
- `docker-ce-cli-20.10.24-3.el7.x86_64.rpm`
- `containerd.io-1.6.9-3.1.el7.x86_64.rpm`
- `docker-compose-plugin-2.18.1-1.el7.x86_64.rpm`

### CentOS 8 / Rocky Linux 8

需要以下文件：
- `docker-ce-20.10.24-3.el8.x86_64.rpm`
- `docker-ce-cli-20.10.24-3.el8.x86_64.rpm`
- `containerd.io-1.6.9-3.1.el8.x86_64.rpm`
- `docker-compose-plugin-2.18.1-1.el8.x86_64.rpm`

### Ubuntu 20.04

需要以下文件：
- `docker-ce_20.10.24~3-0~ubuntu-focal_amd64.deb`
- `docker-ce-cli_20.10.24~3-0~ubuntu-focal_amd64.deb`
- `containerd.io_1.6.9-1_amd64.deb`
- `docker-compose-plugin_2.18.1-1~ubuntu.20.04~focal_amd64.deb`

### Ubuntu 22.04

需要以下文件：
- `docker-ce_20.10.24~3-0~ubuntu-jammy_amd64.deb`
- `docker-ce-cli_20.10.24~3-0~ubuntu-jammy_amd64.deb`
- `containerd.io_1.6.9-1_amd64.deb`
- `docker-compose-plugin_2.18.1-1~ubuntu.22.04~jammy_amd64.deb`

## 下载方式

详见 [DOCKER_PACKAGES.md](../docs/DOCKER_PACKAGES.md)

## Python 依赖包（备用方案）

如果医院禁止使用 Docker，可以使用 Python 虚拟环境部署。

下载命令：
```bash
pip download -r ../../services/report-gateway/requirements.txt -d python/
pip download -r ../../services/license-service/requirements.txt -d python/
# ... 其他服务
```

## 验证

下载完成后，运行以下命令验证：

```bash
# 检查 Docker 安装包
ls -la docker/

# 检查 Python 包
ls -la python/
```
