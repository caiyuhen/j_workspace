# 脊柱数字孪生系统 - 医院内网离线部署指南

## 目录结构

```
deploy/
├── docs/                          # 部署文档
│   ├── OFFLINE_DEPLOYMENT.md      # 离线部署指南（本文档）
│   └── TROUBLESHOOTING.md         # 故障排查手册
├── packages/                      # 离线安装包
│   ├── docker/                    # Docker 安装包
│   │   ├── docker-ce-20.10.24.rpm
│   │   ├── docker-compose-plugin-2.18.1.rpm
│   │   └── containerd.io-1.6.9.rpm
│   └── python/                    # Python 依赖包（备用）
│       └── requirements.txt
├── scripts/                       # 部署脚本
│   ├── install_docker.sh          # 安装 Docker
│   ├── load_images.sh             # 加载 Docker 镜像
│   ├── start_services.sh          # 启动服务
│   ├── stop_services.sh           # 停止服务
│   ├── backup_data.sh             # 数据备份
│   └── health_check.sh            # 健康检查
├── config/                        # 配置文件
│   ├── docker-compose.yml         # Docker Compose 配置
│   ├── .env.example               # 环境变量模板
│   └── nginx.conf                 # Nginx 配置（可选）
├── images/                        # Docker 镜像文件
│   └── (镜像 tar 文件放置于此)
└── services/                      # 服务代码
    └── (从项目 services/ 目录复制)
```

## 一、前置准备

### 1.1 服务器要求

| 项目 | 最低配置 | 推荐配置 |
|------|---------|---------|
| 操作系统 | Ubuntu 18.04 / CentOS 7 | Ubuntu 20.04 / CentOS 8 |
| CPU | 4 核 | 8 核 |
| 内存 | 8 GB | 16 GB |
| 磁盘 | 100 GB | 500 GB SSD |
| 网络 | 内网 IP | 内网静态 IP |

### 1.2 需要准备的离线资源

在**有网络的环境**中准备以下资源，然后复制到医院内网服务器：

#### 1.2.1 Docker 安装包（CentOS/RHEL）

```bash
# 在有网络的机器上下载
mkdir -p deploy/packages/docker
cd deploy/packages/docker

# 下载 Docker CE
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-ce-20.10.24-3.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-ce-cli-20.10.24-3.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/containerd.io-1.6.9-3.1.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-compose-plugin-2.18.1-1.el7.x86_64.rpm

# 或者 Ubuntu
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/docker-ce_20.10.24~3-0~ubuntu-focal_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/docker-ce-cli_20.10.24~3-0~ubuntu-focal_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/containerd.io_1.6.9-1_amd64.deb
wget https://download.docker.com/linux/ubuntu/dists/focal/pool/stable/amd64/docker-compose-plugin_2.18.1-1~ubuntu.20.04~focal_amd64.deb
```

#### 1.2.2 Docker 镜像

```bash
# 在有网络的机器上构建并导出镜像
cd /path/to/Digital_Twin_Project

# 构建所有镜像
docker-compose build

# 导出镜像到 deploy/images/ 目录
mkdir -p deploy/images
docker save -o deploy/images/license-service.tar digital-twin-license-service:latest
docker save -o deploy/images/report-gateway.tar digital-twin-report-gateway:latest
docker save -o deploy/images/patient-service.tar digital-twin-patient-service:latest
docker save -o deploy/images/simulation-service.tar digital-twin-simulation-service:latest
docker save -o deploy/images/visualization-service.tar digital-twin-visualization-service:latest
docker save -o deploy/images/ocr-service.tar digital-twin-ocr-service:latest
docker save -o deploy/images/xray-analysis-service.tar digital-twin-xray-analysis-service:latest

# 导出基础镜像（可选，如果目标机器没有）
docker pull python:3.10-slim
docker save -o deploy/images/python-3.10-slim.tar python:3.10-slim
```

#### 1.2.3 Python 依赖包（备用方案）

```bash
# 如果医院禁止 Docker，需要准备 Python 依赖包
mkdir -p deploy/packages/python
pip download -r services/report-gateway/requirements.txt -d deploy/packages/python/
pip download -r services/license-service/requirements.txt -d deploy/packages/python/
pip download -r services/patient-service/requirements.txt -d deploy/packages/python/
pip download -r services/simulation-service/requirements.txt -d deploy/packages/python/
pip download -r services/visualization-service/requirements.txt -d deploy/packages/python/
pip download -r services/ocr-service/requirements.txt -d deploy/packages/python/
pip download -r services/xray-analysis-service/requirements.txt -d deploy/packages/python/
```

## 二、安装步骤

### 2.1 安装 Docker（CentOS/RHEL）

```bash
# 进入部署目录
cd /opt/digital-twin/deploy

# 安装 Docker
sudo bash scripts/install_docker.sh

# 验证安装
docker --version
docker compose version
```

### 2.2 创建数据目录

```bash
# 创建数据存储目录（Docker 外部，确保数据安全）
sudo mkdir -p /data/digital-twin/{license,users,patients,extracted_data,output,timeseries_output,source_data,uploads,logs}

# 设置权限
sudo chown -R $(whoami):$(whoami) /data/digital-twin
```

### 2.3 加载 Docker 镜像

```bash
# 加载所有镜像
bash scripts/load_images.sh

# 验证镜像
docker images
```

### 2.4 配置环境变量

```bash
# 复制配置文件
cp config/.env.example config/.env

# 编辑配置（修改 JWT_SECRET 等）
vim config/.env
```

### 2.5 启动服务

```bash
# 启动所有服务
bash scripts/start_services.sh

# 查看服务状态
docker compose -f config/docker-compose.yml ps
```

### 2.6 验证部署

```bash
# 健康检查
bash scripts/health_check.sh

# 或手动检查
curl http://localhost:8080/health
```

## 三、日常运维

### 3.1 启动/停止服务

```bash
# 启动
bash scripts/start_services.sh

# 停止
bash scripts/stop_services.sh

# 重启
bash scripts/stop_services.sh && bash scripts/start_services.sh
```

### 3.2 数据备份

```bash
# 手动备份
bash scripts/backup_data.sh

# 设置定时备份（每天凌晨 2 点）
crontab -e
# 添加以下行：
0 2 * * * /opt/digital-twin/deploy/scripts/backup_data.sh >> /data/digital-twin/logs/backup.log 2>&1
```

### 3.3 查看日志

```bash
# 查看所有服务日志
docker compose -f config/docker-compose.yml logs -f

# 查看特定服务日志
docker compose -f config/docker-compose.yml logs -f report-gateway
```

### 3.4 更新服务

```bash
# 1. 停止服务
bash scripts/stop_services.sh

# 2. 更新代码（从 U 盘或其他方式复制新代码）
cp -r /media/usb/services/* /opt/digital-twin/services/

# 3. 重新构建镜像（如果需要）
docker compose -f config/docker-compose.yml build

# 4. 启动服务
bash scripts/start_services.sh
```

## 四、数据目录说明

所有数据存储在 `/data/digital-twin/` 目录下，与 Docker 容器分离：

```
/data/digital-twin/
├── license/              # License 文件
│   └── license.lic
├── users/                # 用户数据库
│   └── users.db
├── patients/             # 患者数据库
│   └── patients.db
├── extracted_data/       # OCR 提取数据
├── output/               # 可视化输出
├── timeseries_output/    # 时间序列数据
├── source_data/          # 源数据（X 光片、PDF）
├── uploads/              # 上传文件
└── logs/                 # 日志文件
```

## 五、安全配置

### 5.1 防火墙配置

```bash
# 仅允许内网访问
sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="192.168.0.0/16" port protocol="tcp" port="8080" accept'
sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="10.0.0.0/8" port protocol="tcp" port="8080" accept'
sudo firewall-cmd --reload
```

### 5.2 修改默认密码

部署后**必须**修改默认管理员密码：
1. 登录系统（默认账号：admin / admin123）
2. 进入管理员页面 -> 用户管理
3. 修改 admin 用户密码

### 5.3 JWT 密钥

在 `config/.env` 中设置强密钥：
```bash
JWT_SECRET=your-very-strong-secret-key-at-least-32-characters
```

## 六、故障排查

详见 [TROUBLESHOOTING.md](./TROUBLESHOOTING.md)

## 七、联系支持

如遇问题，请联系技术支持团队。
