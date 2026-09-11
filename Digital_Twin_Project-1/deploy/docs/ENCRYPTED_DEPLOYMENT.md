# 代码加密部署指南

本项目支持 **PyArmor 加密 + Docker 多阶段构建**，实现源码在部署后的不可读性。

---

## 一、为什么需要加密？

普通 Docker 部署的问题：
```bash
# 普通部署：镜像中包含明文 .py 源码
docker exec -it <container> cat /app/main.py
# 结果：完整的 Python 源码清晰可见
```

普通攻击者可以：
- 从镜像中提取 `.py` 文件
- 通过 `dis` 反编译字节码
- 直接复制整个应用

加密部署后：
```bash
# 加密部署：容器内只有混淆代码
docker exec -it <container> cat /app/main.py
# 结果：仅显示 pyarmor 运行时入口，无任何可读源码
```

---

## 二、快速开始（3 步加密部署）

### 步骤 1：准备环境（部署服务器）

```bash
# 1. 确保 Docker 已安装
docker --version

# 2. 将本仓库代码复制到部署服务器（不含任何敏感数据）
# 方式 A: git clone（如果部署服务器能访问仓库）
git clone http://your-git-server/dev-backend/Digital_Twin_Project.git
cd Digital_Twin_Project

# 方式 B: scp / rsync 复制源码目录
# scp -r Digital_Twin_Project root@server:/opt/
```

### 步骤 2：构建 7 个加密镜像

```bash
cd Digital_Twin_Project

# 一键构建所有加密镜像
bash deploy/scripts/build_encrypted_images.sh

# 确认镜像已生成（应看到 7 个 digital-twin-* 镜像）
docker images | grep digital-twin
```

### 步骤 3：启动服务

```bash
# 进入部署配置目录
cd deploy/config

# 复制环境变量示例
cp .env.encrypted.example .env

# 修改 JWT_SECRET（重要！）
vim .env
# JWT_SECRET=Your_Very_Long_Random_String_32_Chars_Plus

# 启动所有服务
docker-compose -f docker-compose.encrypted.yml up -d

# 查看健康状态
docker-compose -f docker-compose.encrypted.yml ps

# 访问 http://服务器IP:8080 即可使用
```

---

## 三、核心实现原理

### 3.1 多阶段构建流程图

```
┌──────────────────────────────────────────────────────────┐
│                    构建阶段 (builder)                     │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 1. 安装 pyarmor 加密工具                              │ │
│  │    pip install pyarmor==8.5.8                        │ │
│  └──────────────────────────────────────────────────────┘ │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 2. 复制明文源码                                       │ │
│  │    COPY src/ ./src/                                   │ │
│  └──────────────────────────────────────────────────────┘ │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 3. 加密所有 .py 文件                                  │ │
│  │    pyarmor gen --recursive --obf-code 2 src/         │ │
│  │    输出到 dist/ 目录                                  │ │
│  └──────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
                             │
                             │ 多阶段构建隔离
                             │ 仅 dist/ 目录被复制
                             ▼
┌──────────────────────────────────────────────────────────┐
│                   运行阶段 (runtime)                      │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 1. 干净的 Python 镜像（不含 pyarmor 构建工具）         │ │
│  │    FROM python:3.10-slim                             │ │
│  └──────────────────────────────────────────────────────┘ │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 2. 安装运行依赖                                        │ │
│  │    pip install -r requirements.txt                    │ │
│  └──────────────────────────────────────────────────────┘ │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 3. 复制加密后的代码（仅这一步！）                      │ │
│  │    COPY --from=builder /build/dist/ ./               │ │
│  └──────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
```

最终镜像中：
- ❌ **不包含**：任何明文 .py 源码
- ❌ **不包含**：pyarmor 工具本身
- ✅ **只有**：加密后的混淆代码 + pyarmor 运行时（.so/.pyd）

### 3.2 文件目录结构对比

```
普通部署的容器内容：               加密部署的容器内容：
/app/                             /app/
├── main.py      ← 明文可读       ├── main.py        ← 混淆后（不可读）
├── requirements.txt              ├── pyarmor_runtime_xxx.so
├── engine.py    ← 明文可读       ├── engine.py      ← 混淆后
├── parser.py    ← 明文可读       ├── parser.py      ← 混淆后
└── ...                           └── ...
```

---

## 四、安全增强措施（可选）

### 4.1 代码有效期（防止镜像被长期滥用）

修改 `Dockerfile.encrypted` 的构建命令：

```bash
# 设置加密代码在 2026-12-31 后自动失效
pyarmor gen --recursive \
    --output /build/dist \
    --obf-code 2 --obf-mod 1 \
    --expired 2026-12-31 \
    /build/src/
```

### 4.2 硬件绑定（绑定到特定服务器）

```bash
# 1. 在目标服务器获取硬件信息
pyarmor hdinfo

# 2. 使用此硬件信息加密（仅该服务器能运行）
pyarmor gen --recursive \
    --output /build/dist \
    --bind-disk "1000000000000000ABCD" \
    --bind-mac "ff:ee:dd:cc:bb:aa" \
    /build/src/
```

### 4.3 限制调试/反编译工具

```bash
# 防止容器内被 attach 调试（需要额外 Docker 安全配置）
# docker-compose 中添加：
security_opt:
  - no-new-privileges
cap_drop:
  - ALL
cap_add:
  - NET_BIND_SERVICE
```

---

## 五、验证加密有效性

构建完成后，验证镜像中确实不含明文代码：

```bash
# 1. 启动一个临时容器检查
docker run --rm --entrypoint="" -it \
    digital-twin-license-service:latest /bin/bash

# 2. 在容器内执行以下检查：

# 检查是否有可读的 main.py 源码
cat /app/main.py
# 应该看到类似：仅 pyarmor 运行时调用，无业务代码

# 检查是否能找到原始代码的关键字符串（如"用户""登录""数据库连接"等）
grep -r "def " /app/ | head -5     # 应该很少/没有
grep -r "password\|secret\|key" /app/  # 不应出现明文

# 3. 尝试运行测试（确保加密后仍能正常运行）
# 先启动依赖服务，再：
curl http://localhost:8006/health   # 应该返回正常的健康检查响应
```

---

## 六、Troubleshooting（常见问题）

### 问题 1：构建失败 - pyarmor 安装失败

**现象**: `pip install pyarmor` 失败或版本不存在
**解决**:
```bash
# 手动检查/更换版本
pip install pyarmor==8.5.8
# 或使用国内镜像
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyarmor==8.5.8
```

### 问题 2：构建后容器启动失败

**现象**: `ModuleNotFoundError: No module named 'main'`
**原因**: 可能目录结构错误
**调试**:
```bash
# 查看容器内实际文件
docker run --rm --entrypoint="" \
    digital-twin-license-service:latest ls -la /app/

# 验证加密后是否仍保留原始目录结构
# 期望看到：main.py, (其他模块), pyarmor_runtime_xxx.so
```

### 问题 3：中文路径/Windows 构建时的编码问题

**现象**: 在 Windows 上构建时，`COPY src/ ./src/` 失败
**解决**: 始终在 Linux 环境构建（或使用 WSL）。Windows 上的换行符、路径分隔符可能导致异常。

### 问题 4：镜像体积过大

**优化**:
```bash
# 多阶段构建已自动最小化，但可额外：
# 1. 使用 alpine 镜像（注意：部分 Python 依赖在 alpine 上编译需额外工具）
FROM python:3.10-alpine AS runtime

# 2. 清除 pip 缓存（已在 requirements.txt 安装命令中加 --no-cache-dir）

# 3. 构建完成后执行 docker image prune -f 清理旧镜像
```

### 问题 5：本地开发调试

**解决**: 开发时使用普通 Dockerfile，生产部署时切换到加密版本：

```bash
# 开发调试：
docker build -f services/license-service/Dockerfile \
    -t digital-twin-license-service:dev services/license-service/

# 生产部署：
docker build -f services/license-service/Dockerfile.encrypted \
    -t digital-twin-license-service:latest services/license-service/
```

---

## 七、CI/CD 集成示例（可选）

如果使用 GitLab CI / GitHub Actions 自动构建：

```yaml
# .gitlab-ci.yml 片段
build_encrypted_images:
  stage: build
  script:
    - bash deploy/scripts/build_encrypted_images.sh
    # 推送镜像到私有仓库（可选）
    - docker tag digital-twin-license-service:latest registry.company.com/digital-twin/license:latest
    - docker push registry.company.com/digital-twin/license:latest
    # ... 其他 6 个服务类似
  only:
    - tags
    - master
```

---

## 八、文件清单（已自动生成）

以下是本次加密部署方案的文件列表：

```
Digital_Twin_Project/
├── deploy/
│   ├── config/
│   │   ├── Dockerfile.encrypted          ← 通用加密模板（参考用）
│   │   ├── docker-compose.encrypted.yml   ← 加密部署 docker-compose
│   │   ├── .dockerignore                 ← 防止敏感文件进入镜像
│   │   └── .env.encrypted.example         ← 环境变量示例
│   └── scripts/
│       └── build_encrypted_images.sh     ← 一键构建脚本 ✨
│
└── services/
    ├── license-service/Dockerfile.encrypted
    ├── patient-service/Dockerfile.encrypted
    ├── simulation-service/Dockerfile.encrypted
    ├── visualization-service/Dockerfile.encrypted
    ├── ocr-service/Dockerfile.encrypted
    ├── xray-analysis-service/Dockerfile.encrypted
    └── report-gateway/Dockerfile.encrypted
```

---

## 九、总结

| 步骤 | 命令 | 耗时 |
|------|------|------|
| 1. 准备代码 | `git clone ...` | ~1 分钟 |
| 2. 构建加密镜像 | `bash deploy/scripts/build_encrypted_images.sh` | ~5-10 分钟（取决于网络） |
| 3. 启动服务 | `docker-compose -f docker-compose.encrypted.yml up -d` | ~1 分钟 |
| 4. 验证访问 | 浏览器访问 http://服务器IP:8080 | 立即 |

加密后，即使有人获取到你的 Docker 镜像或容器访问权限，也无法：
- 看到业务逻辑源码
- 看到数据库连接字符串
- 看到 JWT 密钥生成逻辑
- 直接复制你的应用到别处运行（如果启用了硬件绑定）
