# License Generator - 授权License生成工具

## 说明

此目录包含License生成工具，**应放在公司内部使用，不要部署到医院**。

## 文件说明

- `generate_license.py` - License生成工具
- `collect_hardware_fingerprint.py` - MAC地址采集工具（可发送给医院使用）

## 硬件绑定模式

支持两种模式：

1. **不绑定硬件**（默认）- License可在任何机器上使用
2. **绑定MAC地址** - License只能在指定MAC地址的机器上使用

## 使用流程

### 模式一：不绑定硬件（推荐）

```bash
python generate_license.py --hospital "XX市第一人民医院" --max-users 10 --valid-until "2027-12-31"
```

### 模式二：绑定MAC地址

#### 1. 获取目标机器的MAC地址

将 `collect_hardware_fingerprint.py` 发送给医院IT人员，让他们在部署服务器上运行：

```bash
python collect_hardware_fingerprint.py
```

会输出类似：
```
MAC地址:
  AA:BB:CC:DD:EE:FF
```

#### 2. 生成绑定MAC的License

```bash
python generate_license.py --hospital "XX市第一人民医院" --max-users 10 --valid-until "2027-12-31" --mac "AA:BB:CC:DD:EE:FF"
```

**完整命令示例：**

```bash
# 模式一：不绑定硬件（最简单，任何机器都能用）
python generate_license.py --hospital "测试医院" --max-users 10 --valid-until "2027-12-31"

# 模式二：绑定MAC地址（只能在指定机器上用）
python generate_license.py --hospital "XX医院" --max-users 10 --valid-until "2027-12-31" --mac "AA:BB:CC:DD:EE:FF"

# 带完整信息
python generate_license.py --hospital "XX市第一人民医院" --contact "张主任" --phone "13800138000" --max-users 20 --valid-until "2027-12-31" --mac "AA:BB:CC:DD:EE:FF"
```

### 3. 发送License给医院

将生成的 `license.lic` 文件发送给医院管理员，让他们在管理员界面上传更新。

## 参数说明

| 参数 | 说明 | 必填 |
|------|------|------|
| `--hospital` | 医院名称 | 是 |
| `--contact` | 联系人 | 否 |
| `--phone` | 联系电话 | 否 |
| `--max-users` | 最大用户数 | 否（默认5） |
| `--valid-from` | 有效期开始日期 (YYYY-MM-DD) | 否（默认今天） |
| `--valid-until` | 有效期结束日期 (YYYY-MM-DD) | 否（默认明年12月31日） |
| `--mac` | MAC地址（不填则不绑定硬件） | 否 |
| `--output` | 输出文件路径 | 否（默认license.lic） |
| `--verify` | 验证已有的License文件 | 否 |

## License验证

```bash
# 验证License签名
python generate_license.py --verify license.lic
```

## 密钥管理

首次运行会自动生成RSA密钥对，保存在 `keys/` 目录：
- `private_key.pem` - 私钥（**务必保密**）
- `public_key.pem` - 公钥（可公开）

**重要提示：**
- 私钥泄露将导致License系统失效
- 建议将私钥备份到安全位置
- 不同客户可以使用相同的密钥对

## License文件格式

生成的 `.lic` 文件是 JSON 格式，包含以下信息：

```json
{
  "version": "1.0",
  "license_id": "HOSP-20260616-ABC123",
  "license_type": "subscription",
  "hospital_info": {
    "name": "XX医院",
    "contact": "张三",
    "phone": "13800138000"
  },
  "authorization": {
    "max_users": 10,
    "valid_from": "2026-01-01",
    "valid_until": "2027-12-31",
    "features": ["ocr", "xray", "simulation", "visualization"]
  },
  "hardware_binding": {
    "enabled": true,
    "mac_address": "AA:BB:CC:DD:EE:FF",
    "combined_hash": "MAC的哈希值"
  },
  "metadata": {
    "created_at": "2026-06-16T10:30:00Z",
    "created_by": "厂商授权系统",
    "checksum": "校验和"
  },
  "signature": "RSA签名"
}
```

**注意：**
- `hardware_binding.enabled = false` 时，表示不绑定硬件
- `hardware_binding.enabled = true` 时，表示绑定到 `mac_address` 指定的MAC
