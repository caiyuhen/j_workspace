# Deploy 目录说明

本目录包含脊柱数字孪生系统的完整离线部署资源。

## 目录结构

```
deploy/
├── docs/                          # 部署文档
│   ├── OFFLINE_DEPLOYMENT.md      # 离线部署完整指南
│   └── TROUBLESHOOTING.md         # 故障排查手册
├── packages/                      # 离线安装包
│   ├── docker/                    # Docker 安装包（.rpm 或 .deb）
│   └── python/                    # Python 依赖包（备用方案）
├── scripts/                       # 部署脚本
│   ├── install_docker.sh          # 安装 Docker
│   ├── export_images.sh           # 导出镜像（在有网络环境运行）
│   ├── load_images.sh             # 加载镜像
│   ├── start_services.sh          # 启动服务
│   ├── stop_services.sh           # 停止服务
│   ├── backup_data.sh             # 数据备份
│   └── health_check.sh            # 健康检查
├── config/                        # 配置文件
│   ├── docker-compose.yml         # Docker Compose 配置
│   ├── .env.example               # 环境变量模板
│   └── nginx.conf                 # Nginx 配置（可选）
├── images/                        # Docker 镜像文件
│   └── *.tar                      # 镜像文件（需导出）
└── services/                      # 服务代码（需复制）
```

## 快速部署流程

### 第一步：准备离线资源（在有网络的环境）

```bash
# 1. 进入项目目录
cd /path/to/Digital_Twin_Project

# 2. 下载 Docker 安装包
# CentOS/RHEL
mkdir -p deploy/packages/docker
cd deploy/packages/docker
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-ce-20.10.24-3.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-ce-cli-20.10.24-3.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/containerd.io-1.6.9-3.1.el7.x86_64.rpm
wget https://download.docker.com/linux/centos/7/x86_64/stable/Packages/docker-compose-plugin-2.18.1-1.el7.x86_64.rpm

# 3. 导出 Docker 镜像
cd /path/to/Digital_Twin_Project
bash deploy/scripts/export_images.sh

# 4. 复制服务代码
cp -r services deploy/

# 5. 打包整个 deploy 目录
tar -czvf digital-twin-deploy.tar.gz deploy/
```

### 第二步：复制到医院内网服务器

将 `digital-twin-deploy.tar.gz` 通过 U 盘或其他方式复制到医院内网服务器。

```bash
# 解压
tar -xzvf digital-twin-deploy.tar.gz -C /opt/
cd /opt/deploy
```

### 第三步：安装和部署

```bash
# 1. 安装 Docker
sudo bash scripts/install_docker.sh

# 2. 创建数据目录
sudo mkdir -p /data/digital-twin/{license,users,patients,extracted_data,output,timeseries_output,source_data,uploads,logs}
sudo chown -R $(whoami):$(whoami) /data/digital-twin

# 3. 加载镜像
bash scripts/load_images.sh

# 4. 配置环境变量
cp config/.env.example config/.env
vim config/.env  # 修改 JWT_SECRET

# 5. 放置 License 文件
cp /path/to/license.lic /data/digital-twin/license/

# 6. 启动服务
bash scripts/start_services.sh

# 7. 验证部署
bash scripts/health_check.sh
```

### 第四步：访问系统

打开浏览器访问：`http://<服务器IP>:8080`

默认管理员账号：
- 用户名：admin
- 密码：admin123

**重要：首次登录后请立即修改密码！**

## 数据安全说明

所有数据存储在 `/data/digital-twin/` 目录，与 Docker 容器分离：

- Docker 重装或损坏不会影响数据
- 定期备份 `/data/digital-twin/` 目录即可
- 使用 `bash scripts/backup_data.sh` 进行数据备份

## 常用命令

```bash
# 启动服务
bash scripts/start_services.sh

# 停止服务
bash scripts/stop_services.sh

# 查看状态
docker compose -f config/docker-compose.yml ps

# 查看日志
docker compose -f config/docker-compose.yml logs -f

# 健康检查
bash scripts/health_check.sh

# 数据备份
bash scripts/backup_data.sh
```

## 详细文档

- [离线部署完整指南](docs/OFFLINE_DEPLOYMENT.md)
- [故障排查手册](docs/TROUBLESHOOTING.md)
