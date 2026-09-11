# Docker 镜像文件目录

本目录用于存放 Docker 镜像的 tar 文件，用于离线部署。

## 镜像文件列表

| 文件名 | 服务 | 说明 |
|--------|------|------|
| license-service.tar | License 服务 | 用户认证和 License 管理 |
| report-gateway.tar | Report Gateway | API 网关，唯一对外暴露 |
| patient-service.tar | Patient 服务 | 患者数据管理 |
| simulation-service.tar | Simulation 服务 | 脊柱演变模拟 |
| visualization-service.tar | Visualization 服务 | 3D 可视化生成 |
| ocr-service.tar | OCR 服务 | PDF 文档解析 |
| xray-analysis-service.tar | X-Ray 服务 | X 光片分析 |
| python-3.10-slim.tar | Python 基础镜像 | 基础镜像（可选） |

## 导出镜像

在有网络的环境中运行：

```bash
# 进入项目根目录
cd /path/to/Digital_Twin_Project

# 运行导出脚本
bash deploy/scripts/export_images.sh
```

或手动导出：

```bash
# 构建镜像
docker-compose build

# 导出单个镜像
docker save -o deploy/images/license-service.tar digital-twin-license-service:latest

# 导出所有镜像
for service in license-service report-gateway patient-service simulation-service visualization-service ocr-service xray-analysis-service; do
    docker save -o deploy/images/${service}.tar digital-twin-${service}:latest
done
```

## 加载镜像

在医院内网服务器运行：

```bash
# 使用脚本加载所有镜像
bash deploy/scripts/load_images.sh

# 或手动加载单个镜像
docker load -i images/license-service.tar
```

## 验证镜像

```bash
# 查看已加载的镜像
docker images | grep digital-twin

# 预期输出：
# digital-twin-license-service       latest    xxxxx   xx MB
# digital-twin-report-gateway        latest    xxxxx   xx MB
# digital-twin-patient-service       latest    xxxxx   xx MB
# ...
```

## 镜像大小参考

| 服务 | 预估大小 |
|------|---------|
| license-service | ~200 MB |
| report-gateway | ~250 MB |
| patient-service | ~200 MB |
| simulation-service | ~200 MB |
| visualization-service | ~250 MB |
| ocr-service | ~400 MB |
| xray-analysis-service | ~300 MB |
| **总计** | **~1.8 GB** |

## 注意事项

1. 确保磁盘空间充足（至少 5 GB）
2. 镜像文件较大，传输时请使用压缩
3. 加载镜像前确保 Docker 服务正常运行
