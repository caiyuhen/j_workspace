# 代码加密部署 - 快速参考

## ⚡ 3 条命令完成加密部署

```bash
# 进入项目目录
cd Digital_Twin_Project

# 1. 构建所有加密镜像（Linux/macOS）
bash deploy/scripts/build_encrypted_images.sh

# （Windows 请使用 PowerShell 版本）
powershell -ExecutionPolicy Bypass -File deploy\scripts\build_encrypted_images.ps1

# 2. 配置环境变量
cd deploy/config
cp .env.encrypted.example .env
# 编辑 .env，修改 JWT_SECRET

# 3. 启动服务
docker-compose -f docker-compose.encrypted.yml up -d

# 访问: http://服务器IP:8080
```

---

## 🔍 如何验证加密有效？

```bash
# 查看容器里的 main.py（应该不可读）
docker exec -it license-service cat /app/main.py
# 预期输出：只有 pyarmor 运行时调用，看不到业务代码

# 确认没有敏感字符串泄露
docker exec -it license-service grep -r "def " /app/
# 预期输出：很少或没有定义（都被加密）
```

---

## 📋 文件清单

```
deploy/
├── scripts/
│   ├── build_encrypted_images.sh   ← Linux/macOS 一键构建
│   └── build_encrypted_images.ps1   ← Windows 一键构建
├── config/
│   ├── Dockerfile.encrypted       ← 通用模板
│   ├── docker-compose.encrypted.yml ← 部署配置
│   ├── .env.encrypted.example ← 环境变量示例
│   └── .dockerignore           ← 排除敏感文件
└── docs/
    └── ENCRYPTED_DEPLOYMENT.md ← 完整文档（必读）

services/*/Dockerfile.encrypted     ← 7 个服务加密配置
```

---

## ⚠️ 生产环境检查清单

- [ ] JWT_SECRET 已修改为随机长字符串
- [ ] DATA_ROOT 指向持久化目录（如 /data/digital-twin）
- [ ] 所有 .db 存放在容器外
- [ ] 防火墙仅开放 8080 端口
- [ ] 已构建所有服务健康检查通过
- [ ] 验证容器内源码不可读
- [ ] 已备份部署脚本和配置

---

## 🔐 加密等级（可选）

| 等级 | 方案 | 适用 |
|------|------|------|
| **L1（默认）| PyArmor 混淆 | 普通部署，本方案 |
| L2 | PyArmor + 有效期 | 订阅制部署 |
| L3 | PyArmor + 硬件绑定 | 仅指定服务器 |
| L4 | Cython 编译为 .so | 核心算法模块 |

L2/L3/L4 配置详见 `deploy/docs/ENCRYPTED_DEPLOYMENT.md`

---

## ❓ 常见问题

**Q: 加密后还能调试吗？**
A: 开发环境请使用普通 Dockerfile，不加密。加密仅用于生产部署。

**Q: 镜像体积会增大吗？**
A: 基本不变。pyarmor 运行时仅几十 KB，多阶段构建已自动最小化。

**Q: 如何从普通部署平滑过渡？**
A: 只需把 `docker-compose.yml` 替换为 `docker-compose.encrypted.yml`。
