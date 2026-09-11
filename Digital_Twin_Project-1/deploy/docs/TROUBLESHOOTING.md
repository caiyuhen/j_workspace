# 故障排查手册

## 一、服务启动问题

### 1.1 Docker 服务无法启动

**症状：** `systemctl start docker` 失败

**排查步骤：**
```bash
# 检查 Docker 服务状态
systemctl status docker

# 查看详细日志
journalctl -u docker -n 50

# 检查配置文件
cat /etc/docker/daemon.json
```

**常见原因及解决方案：**

| 原因 | 解决方案 |
|------|---------|
| SELinux 阻止 | `setenforce 0` 或配置 SELinux 策略 |
| 端口被占用 | `netstat -tlnp | grep 2375` 查找占用进程 |
| 存储驱动问题 | 编辑 `/etc/docker/daemon.json` 设置 `"storage-driver": "overlay2"` |

### 1.2 容器启动失败

**症状：** `docker compose up` 后容器立即退出

**排查步骤：**
```bash
# 查看容器日志
docker compose logs <service-name>

# 查看退出原因
docker inspect <container-id> | grep -A 10 "State"

# 检查镜像是否完整
docker images | grep digital-twin
```

**常见原因及解决方案：**

| 原因 | 解决方案 |
|------|---------|
| 镜像损坏 | 重新加载镜像：`docker load -i images/<service>.tar` |
| 端口冲突 | 修改 docker-compose.yml 中的端口映射 |
| 目录权限 | `chown -R $(whoami):$(whoami) /data/digital-twin` |
| 内存不足 | 检查系统内存：`free -h` |

## 二、网络问题

### 2.1 服务间无法通信

**症状：** Gateway 报 502/503 错误

**排查步骤：**
```bash
# 检查所有容器状态
docker compose ps

# 检查网络
docker network ls
docker network inspect digital-twin_default

# 进入容器测试连通性
docker exec -it report-gateway bash
curl http://patient-service:8003/health
```

**解决方案：**
```bash
# 重建网络
docker compose down
docker network prune
docker compose up -d
```

### 2.2 外部无法访问

**症状：** 浏览器无法打开系统页面

**排查步骤：**
```bash
# 检查端口监听
netstat -tlnp | grep 8080

# 检查防火墙
firewall-cmd --list-all
iptables -L -n

# 本地测试
curl http://localhost:8080/health
```

**解决方案：**
```bash
# 开放端口
firewall-cmd --permanent --add-port=8080/tcp
firewall-cmd --reload

# 或关闭防火墙（不推荐）
systemctl stop firewalld
```

## 三、数据问题

### 3.1 数据库损坏

**症状：** 患者数据无法读取或保存

**排查步骤：**
```bash
# 检查数据库文件
ls -la /data/digital-twin/patients/
ls -la /data/digital-twin/users/

# 检查数据库完整性
sqlite3 /data/digital-twin/patients/patients.db "PRAGMA integrity_check;"
sqlite3 /data/digital-twin/users/users.db "PRAGMA integrity_check;"
```

**解决方案：**
```bash
# 从备份恢复
cp /data/digital-twin/backup/patients.db /data/digital-twin/patients/

# 或重建数据库（会丢失数据）
rm /data/digital-twin/patients/patients.db
docker compose restart patient-service
```

### 3.2 磁盘空间不足

**症状：** 无法上传文件或保存数据

**排查步骤：**
```bash
# 检查磁盘使用
df -h

# 检查大文件
du -sh /data/digital-twin/*
du -sh /var/lib/docker/*
```

**解决方案：**
```bash
# 清理 Docker 缓存
docker system prune -a

# 清理旧日志
find /data/digital-twin/logs -name "*.log" -mtime +30 -delete

# 清理上传文件（谨慎）
rm -rf /data/digital-twin/uploads/*
```

## 四、认证问题

### 4.1 登录失败

**症状：** 提示"用户名或密码错误"

**排查步骤：**
```bash
# 检查用户数据库
sqlite3 /data/digital-twin/users/users.db "SELECT * FROM users;"

# 检查 License 状态
curl http://localhost:8006/license/status
```

**解决方案：**
```bash
# 重置管理员密码
sqlite3 /data/digital-twin/users/users.db "UPDATE users SET password='e99a18c428cb38d5f260853678922e03' WHERE username='admin';"
# 密码重置为: abc123
```

### 4.2 Token 过期

**症状：** 提示"Token 无效或已过期"

**解决方案：**
- 重新登录获取新 Token
- 检查系统时间是否正确：`date`

### 4.3 License 过期

**症状：** 提示"License 已过期"

**排查步骤：**
```bash
# 检查 License 状态
curl http://localhost:8006/license/status

# 查看 License 详情
cat /data/digital-twin/license/license.lic
```

**解决方案：**
- 联系供应商获取新 License
- 将新 License 文件放入 `/data/digital-twin/license/license.lic`
- 重启 License 服务：`docker compose restart license-service`

## 五、性能问题

### 5.1 响应缓慢

**排查步骤：**
```bash
# 检查系统资源
top
free -h
df -h

# 检查容器资源使用
docker stats

# 检查日志中的慢查询
grep -r "slow" /data/digital-twin/logs/
```

**解决方案：**
- 增加服务器内存
- 限制容器资源：在 docker-compose.yml 中添加 `deploy.resources`
- 清理历史数据

### 5.2 OCR/X-Ray 处理超时

**症状：** 上传文件后长时间无响应

**排查步骤：**
```bash
# 检查服务日志
docker compose logs ocr-service
docker compose logs xray-analysis-service

# 检查文件大小
ls -lh /data/digital-twin/uploads/
```

**解决方案：**
- 压缩上传文件大小
- 增加超时时间（在 Gateway 配置中）
- 增加服务资源

## 六、日志分析

### 6.1 查看服务日志

```bash
# 所有服务
docker compose logs -f --tail=100

# 特定服务
docker compose logs -f --tail=100 report-gateway

# 保存日志
docker compose logs > /tmp/all-logs.txt
```

### 6.2 日志位置

| 服务 | 日志路径 |
|------|---------|
| Gateway | `/data/digital-twin/logs/gateway.log` |
| License | `/data/digital-twin/logs/license.log` |
| Patient | `/data/digital-twin/logs/patient.log` |

## 七、紧急恢复

### 7.1 完全重置

**警告：此操作会丢失所有数据！**

```bash
# 停止所有服务
docker compose down

# 删除所有容器和卷
docker compose down -v

# 删除数据（谨慎！）
rm -rf /data/digital-twin/*

# 重新初始化
bash scripts/start_services.sh
```

### 7.2 从备份恢复

```bash
# 停止服务
docker compose down

# 恢复数据
tar -xzf /backup/digital-twin-20240101.tar.gz -C /

# 启动服务
docker compose up -d
```

## 八、常用诊断命令

```bash
# 系统信息
uname -a
cat /etc/os-release

# Docker 信息
docker info
docker version
docker compose version

# 容器状态
docker ps -a
docker compose ps

# 网络检查
docker network ls
docker network inspect digital-twin_default

# 存储检查
df -h
docker system df

# 资源使用
docker stats --no-stream

# 健康检查
curl -s http://localhost:8080/health | jq
```
