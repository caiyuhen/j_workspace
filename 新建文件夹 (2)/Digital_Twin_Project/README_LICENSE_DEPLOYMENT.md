# 数字孪生系统 - 医院本地化部署方案（修订版 v1.2）

## 📋 项目概述

本方案为脊柱数字孪生系统提供完整的医院本地化部署解决方案，包含：
- **用户登录认证系统**（管理员+普通医生双角色）
- **授权License控制**（按付费账号数量限制，管理员界面自助更新）
- **多用户数据隔离**（每个用户只能看到自己的患者数据）
- **数据持久化存储**（数据存储在宿主机，不依赖Docker容器）
- **Docker容器化部署**
- **源码加密保护**

---

## 一、系统架构设计

### 1.1 整体架构图

```
┌─────────────────────────────────────────────────────────────────────┐
│                         医院内网环境                                  │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │                   License Gateway (新增)                     │   │
│  │  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐           │   │
│  │  │ 授权验证引擎 │ │ 用户管理模块 │ │ License管理 │           │   │
│  │  └─────────────┘ └─────────────┘ └─────────────┘           │   │
│  │  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐           │   │
│  │  │ 硬件指纹绑定 │ │ 会话Token管理│ │ 审计日志    │           │   │
│  │  └─────────────┘ └─────────────┘ └─────────────┘           │   │
│  └─────────────────────────────────────────────────────────────┘   │
│                              │                                      │
│              ┌───────────────┼───────────────┐                     │
│              ↓               ↓               ↓                     │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────┐ │
│  │report-gateway│ │patient-service│ │simulation    │ │ 其他服务 │ │
│  │ (API网关)    │ │ (用户+数据)   │ │ -service     │ │          │ │
│  └──────────────┘ └──────────────┘ └──────────────┘ └──────────┘ │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │              宿主机数据存储层（Docker Volume挂载）            │   │
│  │  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐    │   │
│  │  │data/users│  │data/patients│ │data/output│ │data/logs │    │   │
│  │  │(用户数据) │  │(患者数据)   │ │(可视化输出)│ │(日志文件) │    │   │
│  │  └──────────┘  └──────────┘  └──────────┘  └──────────┘    │   │
│  │                                                             │   │
│  │  ⚠️ 数据存储在宿主机，不受Docker容器生命周期影响             │   │
│  │  ⚠️ 方便医院进行数据备份和导出                               │   │
│  └─────────────────────────────────────────────────────────────┘   │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 1.2 服务组件清单

| 服务名称 | 端口 | 功能说明 | 状态 |
|---------|------|----------|------|
| report-gateway | 8080 | API网关、前端入口、认证拦截、管理员界面 | 已有，需改造 |
| license-service | 8006 | License验证、用户管理、授权控制 | **新增** |
| patient-service | 8002 | 患者信息管理、用户数据存储、数据隔离 | 已有，需改造 |
| ocr-service | 8001 | OCR文字识别 | 已有 |
| simulation-service | 8003 | 脊柱模拟预测 | 已有 |
| visualization-service | 8004 | 3D可视化 | 已有 |
| xray-analysis-service | 8005 | X光片分析 | 已有 |

---

## 二、登录认证功能设计

### 2.1 用户登录流程

```
┌────────────┐     ┌────────────┐     ┌────────────┐     ┌────────────┐
│   用户     │────>│  登录页面  │────>│ License网关│────>│  验证结果  │
│ 输入账号密码│     │            │     │            │     │            │
└────────────┘     └────────────┘     └────────────┘     └────────────┘
                                              │
                                              ↓
                         ┌─────────────────────────────────────┐
                         │         验证步骤                    │
                         │  1. 检查账号密码是否正确            │
                         │  2. 检查用户状态是否为active        │
                         │  3. 检查License是否有效             │
                         │  4. 生成JWT Token（含用户ID+角色）  │
                         │  5. 记录审计日志                    │
                         └─────────────────────────────────────┘
                                              │
                                              ↓
                         ┌────────────┐     ┌────────────┐
                         │  成功      │     │  失败      │
                         │ 返回Token  │     │ 返回错误   │
                         │ (含角色信息)│     │            │
                         └────────────┘     └────────────┘
```

### 2.2 用户角色设计（双角色）

| 角色 | 权限说明 |
|------|----------|
| **admin** | 系统管理员，可管理用户账号、更新License、查看所有日志 |
| **doctor** | 普通医生用户，可使用全部业务功能，只能看到自己的患者数据 |

**管理员权限：**
- 启用/禁用医生账号
- 查看用户列表和状态
- 更新License文件
- 查看系统审计日志

**医生用户权限：**
- 创建和管理自己的患者数据
- 使用OCR、X光分析、模拟、可视化等功能
- 只能查看自己创建的数据

### 2.3 用户表设计

```sql
-- 用户表
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(256) NOT NULL,    -- bcrypt加密
    salt VARCHAR(64) NOT NULL,
    real_name VARCHAR(50),                  -- 真实姓名
    role VARCHAR(20) DEFAULT 'doctor',      -- admin | doctor
    status VARCHAR(20) DEFAULT 'active',     -- active | disabled
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP,
    encrypted_data TEXT                       -- 加密扩展信息
);

-- 患者表（增加用户ID字段实现数据隔离）
CREATE TABLE patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,                -- 所属用户ID
    patient_name VARCHAR(50) NOT NULL,
    patient_id VARCHAR(50),                  -- 患者编号
    age INTEGER,
    gender VARCHAR(10),
    diagnosis TEXT,
    treatment_plan TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP,
    encrypted_data TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- 审计日志表
CREATE TABLE audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    action VARCHAR(50),                      -- login | logout | create_patient | disable_user | ...
    details TEXT,
    ip_address VARCHAR(50),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- License更新记录表
CREATE TABLE license_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    old_max_users INTEGER,
    new_max_users INTEGER,
    old_valid_until TIMESTAMP,
    new_valid_until TIMESTAMP,
    updated_by INTEGER,                      -- 更新操作的管理员ID
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 创建索引优化查询
CREATE INDEX idx_patients_user_id ON patients(user_id);
CREATE INDEX idx_audit_logs_user_id ON audit_logs(user_id);
CREATE INDEX idx_users_status ON users(status);
```

### 2.4 默认账号

系统预置管理员账号：
- **账号**: `admin`
- **密码**: `admin123`
- **角色**: admin
- **首次登录强制修改密码**

---

## 三、管理员功能设计

### 3.1 管理员功能列表

| 功能 | API | 说明 |
|------|-----|------|
| 用户列表 | `/api/admin/users` | 查看所有用户账号和状态 |
| 禁用用户 | `/api/admin/users/{id}/disable` | 禁用医生账号，禁止登录 |
| 启用用户 | `/api/admin/users/{id}/enable` | 启用被禁用的账号 |
| License状态 | `/api/admin/license/status` | 查看当前License信息 |
| 更新License | `/api/admin/license/update` | 上传新License文件 |
| License历史 | `/api/admin/license/history` | 查看License更新历史 |
| 审计日志 | `/api/admin/logs` | 查看系统操作日志 |

### 3.2 管理员界面设计

```
┌─────────────────────────────────────────────────────────────────────┐
│                        管理员控制台                                  │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │                     License信息                              │   │
│  ├─────────────────────────────────────────────────────────────┤   │
│  │  医院名称: XX市第一人民医院                                  │   │
│  │  最大用户数: 10                                              │   │
│  │  当前用户数: 8                                               │   │
│  │  有效期至: 2025-12-31                                        │   │
│  │  License状态: ✅ 有效                                        │   │
│  │                                                             │   │
│  │  [更新License] 按钮                                          │   │
│  └─────────────────────────────────────────────────────────────┘   │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │                     用户管理                                 │   │
│  ├─────────────────────────────────────────────────────────────┤   │
│  │  用户名    | 真实姓名 | 角色   | 状态   | 操作              │   │
│  │  ─────────────────────────────────────────────────────────  │   │
│  │  admin    | 系统管理 | admin  | ✅正常 | -                  │   │
│  │  doctor1  | 张医生   | doctor | ✅正常 | [禁用]             │   │
│  │  doctor2  | 李医生   | doctor | ❌禁用 | [启用]             │   │
│  │  doctor3  | 王医生   | doctor | ✅正常 | [禁用]             │   │
│  │  ...                                                        │   │
│  │                                                             │   │
│  │  [新增用户] 按钮（需要License用户数未满）                    │   │
│  └─────────────────────────────────────────────────────────────┘   │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │                     审计日志                                 │   │
│  ├─────────────────────────────────────────────────────────────┤   │
│  │  时间       | 用户    | 操作         | 详情                 │   │
│  │  ─────────────────────────────────────────────────────────  │   │
│  │  2024-06-11 | doctor1 | 登录         | IP: 192.168.1.100   │   │
│  │  2024-06-11 | admin   | 禁用用户     | 禁用doctor2         │   │
│  │  2024-06-11 | admin   | 更新License  | 用户数5→10          │   │
│  │  ...                                                        │   │
│  └─────────────────────────────────────────────────────────────┘   │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 3.3 禁用/启用用户逻辑

```python
# license-service/src/user_management.py

class UserManagement:
    """用户管理模块"""
    
    def disable_user(self, user_id: int, admin_id: int) -> dict:
        """
        禁用用户账号
        
        逻辑：
        1. 检查操作者是否为管理员
        2. 检查目标用户是否为医生（不能禁用管理员）
        3. 更新用户状态为disabled
        4. 记录审计日志
        """
        # 检查操作者权限
        admin = self.get_user(admin_id)
        if admin['role'] != 'admin':
            return {'success': False, 'reason': '只有管理员可以禁用用户'}
        
        # 检查目标用户
        target_user = self.get_user(user_id)
        if target_user['role'] == 'admin':
            return {'success': False, 'reason': '不能禁用管理员账号'}
        
        # 更新状态
        self.db.execute(
            "UPDATE users SET status = 'disabled' WHERE id = ?",
            (user_id,)
        )
        
        # 记录日志
        self.log_action(admin_id, 'disable_user', f'禁用用户: {target_user["username"]}')
        
        return {'success': True, 'message': f'已禁用用户 {target_user["username"]}'}
    
    def enable_user(self, user_id: int, admin_id: int) -> dict:
        """
        启用用户账号
        
        逻辑：
        1. 检查操作者是否为管理员
        2. 检查License用户数是否已满（启用也算一个活跃用户）
        3. 更新用户状态为active
        4. 记录审计日志
        """
        # 检查操作者权限
        admin = self.get_user(admin_id)
        if admin['role'] != 'admin':
            return {'success': False, 'reason': '只有管理员可以启用用户'}
        
        # 检查License用户数
        license_info = self.get_license_info()
        active_users = self.count_active_users()
        
        if active_users >= license_info['max_users']:
            return {'success': False, 'reason': '已达到License用户数上限，无法启用更多用户'}
        
        # 更新状态
        self.db.execute(
            "UPDATE users SET status = 'active' WHERE id = ?",
            (user_id,)
        )
        
        # 记录日志
        target_user = self.get_user(user_id)
        self.log_action(admin_id, 'enable_user', f'启用用户: {target_user["username"]}')
        
        return {'success': True, 'message': f'已启用用户 {target_user["username"]}'}
    
    def count_active_users(self) -> int:
        """统计活跃用户数（用于License限制）"""
        result = self.db.query_one(
            "SELECT COUNT(*) FROM users WHERE status = 'active'"
        )
        return result[0]
```

### 3.4 License更新功能（管理员界面）

```python
# license-service/src/license_update.py

class LicenseUpdate:
    """License更新模块（管理员界面操作）"""
    
    def update_license(self, new_license_content: bytes, admin_id: int) -> dict:
        """
        更新License文件
        
        逻辑：
        1. 检查操作者是否为管理员
        2. 验证新License签名
        3. 验证新License硬件指纹
        4. 备份旧License
        5. 写入新License
        6. 记录更新历史
        7. 返回更新结果
        """
        result = {'success': False, 'reason': ''}
        
        # Step 1: 检查管理员权限
        admin = self.get_user(admin_id)
        if admin['role'] != 'admin':
            result['reason'] = '只有管理员可以更新License'
            return result
        
        # Step 2: 解析并验证新License
        try:
            new_license = json.loads(new_license_content)
        except:
            result['reason'] = 'License文件格式错误'
            return result
        
        # Step 3: 验证签名
        if not self._verify_signature(new_license):
            result['reason'] = 'License签名无效'
            return result
        
        # Step 4: 验证硬件指纹
        if not self._verify_hardware(new_license['hardware_binding']):
            result['reason'] = 'License硬件指纹不匹配'
            return result
        
        # Step 5: 备份旧License
        old_license = self._load_current_license()
        backup_path = self._backup_license()
        
        # Step 6: 写入新License
        self._write_license(new_license_content)
        
        # Step 7: 记录更新历史
        self.db.execute(
            "INSERT INTO license_history (old_max_users, new_max_users, "
            "old_valid_until, new_valid_until, updated_by) VALUES (?, ?, ?, ?, ?)",
            (old_license['authorization']['max_users'],
             new_license['authorization']['max_users'],
             old_license['authorization']['valid_until'],
             new_license['authorization']['valid_until'],
             admin_id)
        )
        
        # Step 8: 记录审计日志
        self.log_action(admin_id, 'update_license',
            f"用户数: {old_license['authorization']['max_users']} → {new_license['authorization']['max_users']}")
        
        result['success'] = True
        result['message'] = 'License更新成功'
        result['new_max_users'] = new_license['authorization']['max_users']
        result['new_valid_until'] = new_license['authorization']['valid_until']
        
        return result
    
    def get_license_history(self) -> list:
        """获取License更新历史"""
        return self.db.query(
            "SELECT h.*, u.username as updated_by_name "
            "FROM license_history h "
            "JOIN users u ON h.updated_by = u.id "
            "ORDER BY h.updated_at DESC"
        )
```

---

## 四、多用户数据隔离设计

### 4.1 数据隔离原则

```
┌─────────────────────────────────────────────────────────────┐
│                    数据隔离架构                              │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  医生A登录 → Token含user_id=A + role=doctor                 │
│     ↓                                                       │
│  API请求携带Token                                           │
│     ↓                                                       │
│  网关解析Token获取user_id                                   │
│     ↓                                                       │
│  业务服务查询时自动添加 WHERE user_id = A                   │
│     ↓                                                       │
│  只返回医生A的患者数据                                       │
│                                                             │
│  ─────────────────────────────────────────────────────────  │
│                                                             │
│  管理员登录 → Token含user_id=1 + role=admin                 │
│     ↓                                                       │
│  管理员可以查看用户列表、License状态、审计日志              │
│  管理员不能查看医生的患者数据                               │
│                                                             │
│  ─────────────────────────────────────────────────────────  │
│                                                             │
│  医生A无法看到医生B的数据                                    │
│  医生B无法看到医生A的数据                                    │
│  管理员无法看到任何医生的患者数据                           │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 4.2 数据隔离实现

#### API层隔离

```python
# patient-service/src/main.py

from flask import request, jsonify
import jwt

def get_current_user_info():
    """从Token中获取当前用户ID和角色"""
    token = request.headers.get('Authorization', '').replace('Bearer ', '')
    payload = jwt.decode(token, SECRET_KEY, algorithms=['HS256'])
    return {
        'user_id': payload.get('user_id'),
        'role': payload.get('role')
    }

# 获取患者列表 - 自动按用户隔离（仅医生）
@app.route('/api/patients', methods=['GET'])
def get_patients():
    user_info = get_current_user_info()
    
    # 管理员不能查看患者数据
    if user_info['role'] == 'admin':
        return jsonify({'error': '管理员不能查看患者数据'}), 403
    
    user_id = user_info['user_id']
    
    # 自动添加用户过滤条件
    patients = db.query(
        "SELECT * FROM patients WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,)
    )
    
    return jsonify({'patients': patients})

# 创建患者 - 自动绑定当前用户（仅医生）
@app.route('/api/patients', methods=['POST'])
def create_patient():
    user_info = get_current_user_info()
    
    # 管理员不能创建患者
    if user_info['role'] == 'admin':
        return jsonify({'error': '管理员不能创建患者数据'}), 403
    
    user_id = user_info['user_id']
    data = request.json
    
    # 自动设置user_id
    patient_id = db.execute(
        "INSERT INTO patients (user_id, patient_name, age, gender, diagnosis) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, data['name'], data['age'], data['gender'], data['diagnosis'])
    )
    
    return jsonify({'id': patient_id, 'message': '创建成功'})
```

#### Token结构设计

```json
{
  "user_id": 1,
  "username": "doctor1",
  "real_name": "张医生",
  "role": "doctor",
  "exp": 1718841600,
  "iat": 1718755200
}
```

### 4.3 数据隔离范围

| 数据类型 | 是否隔离 | 实现方式 |
|---------|---------|----------|
| 患者基本信息 | ✅ 需隔离 | patients表添加user_id字段 |
| OCR提取数据 | ✅ 需隔离 | extracted_data按user_id存储 |
| 模拟预测结果 | ✅ 需隔离 | simulation_results按user_id存储 |
| 可视化输出 | ✅ 需隔离 | output文件按user_id目录隔离 |
| 时间序列数据 | ✅ 需隔离 | timeseries_output按user_id存储 |
| 用户列表 | ❌ 不隔离 | 管理员可查看所有用户 |
| 审计日志 | ❌ 不隔离 | 管理员可查看所有日志 |

---

## 五、数据持久化存储设计

### 5.1 存储架构

```
┌─────────────────────────────────────────────────────────────────────┐
│                    数据存储架构（宿主机存储）                         │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  宿主机目录结构:                                                    │
│  ./data/                                                            │
│    ├── users/                       # 用户数据库                    │
│    │   └── users.db                 # SQLite数据库文件              │
│    │                                                                │
│    ├── patients/                    # 患者数据                      │
│    │   ├── patients.db              # SQLite数据库文件              │
│    │   └── backup/                  # 备份目录                      │
│    │                                                                │
│    ├── extracted_data/              # OCR提取数据                   │
│    │   ├── user_1/                  # 用户1的数据                   │
│    │   ├── user_2/                  # 用户2的数据                   │
│    │   └── ...                                                      │
│    │                                                                │
│    ├── output/                      # 可视化输出                    │
│    │   ├── user_1/                  # 用户1的输出                   │
│    │   ├── user_2/                  # 用户2的输出                   │
│    │   └── ...                                                      │
│    │                                                                │
│    ├── timeseries_output/           # 时间序列数据                  │
│    │   ├── user_1/                  # 用户1的数据                   │
│    │   ├── user_2/                  # 用户2的数据                   │
│    │   └── ...                                                      │
│    │                                                                │
│    ├── logs/                        # 日志文件                      │
│    │   ├── license-service.log                                     │
│    │   ├── patient-service.log                                     │
│    │   └── audit.log                # 审计日志                      │
│    │                                                                │
│    ├── license/                     # License文件                   │
│    │   ├── license.lic              # 当前License                   │
│    │   └── backup/                  # License备份                   │
│    │                                                                │
│    └── source_data/                 # 源数据（X光片、PDF）          │
│        ├── user_1/                  # 用户1上传的源数据             │
│        ├── user_2/                  # 用户2上传的源数据             │
│        └── ...                                                      │
│                                                                     │
│  Docker Volume挂载:                                                 │
│    所有容器通过Volume挂载宿主机data目录                             │
│    容器删除/重建不影响数据                                          │
│    方便医院进行数据备份和导出                                        │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 5.2 Docker Volume配置

```yaml
# docker-compose.yml

services:
  license-service:
    volumes:
      - ./data/license:/data/license          # License文件
      - ./data/users:/data/users              # 用户数据库
      - ./data/logs:/data/logs                # 日志文件
  
  patient-service:
    volumes:
      - ./data/patients:/data/patients        # 患者数据库
      - ./data/extracted_data:/data/extracted # OCR提取数据
      - ./data/output:/data/output            # 可视化输出
      - ./data/timeseries_output:/data/timeseries  # 时间序列
      - ./data/source_data:/data/source       # 源数据
  
  visualization-service:
    volumes:
      - ./data/output:/data/output            # 可视化输出
  
  ocr-service:
    volumes:
      - ./data/source_data:/data/source       # 源数据
      - ./data/extracted_data:/data/extracted # OCR提取数据
  
  xray-analysis-service:
    volumes:
      - ./data/source_data:/data/source       # 源数据
```

### 5.3 数据备份方案

```
┌─────────────────────────────────────────────────────────────┐
│                    数据备份方案                              │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  【自动备份】                                                │
│  - 每天凌晨自动备份数据库                                    │
│  - 保留最近7天的备份                                         │
│  - 备份目录: ./data/patients/backup/                        │
│                                                             │
│  【手动备份】                                                │
│  Windows:                                                   │
│    .\backup_data.ps1                                        │
│                                                             │
│  Linux:                                                     │
│    ./backup_data.sh                                         │
│                                                             │
│  【备份内容】                                                │
│  - users.db (用户数据)                                      │
│  - patients.db (患者数据)                                   │
│  - license.lic (License文件)                                │
│  - extracted_data/ (OCR提取数据)                            │
│  - output/ (可视化输出)                                     │
│                                                             │
│  【数据导出】                                                │
│  管理员界面提供数据导出功能                                  │
│  - 导出格式: ZIP压缩包                                       │
│  - 包含所有用户数据                                          │
│  - 可用于迁移或归档                                          │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 5.4 数据备份脚本

```powershell
# backup_data.ps1
# 数据备份脚本

param(
    [string]$BackupPath = ".\backup"
)

Write-Host "========================================" -ForegroundColor Green
Write-Host "数据备份工具" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupDir = Join-Path $BackupPath $Timestamp

# 创建备份目录
New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null

# 备份数据目录
$DataDirs = @(
    "data\users",
    "data\patients",
    "data\license",
    "data\extracted_data",
    "data\output",
    "data\timeseries_output"
)

foreach ($Dir in $DataDirs) {
    if (Test-Path $Dir) {
        $Dest = Join-Path $BackupDir $Dir
        Copy-Item -Path $Dir -Destination $Dest -Recurse -Force
        Write-Host "已备份: $Dir" -ForegroundColor Yellow
    }
}

# 创建压缩包
$ZipFile = Join-Path $BackupPath "backup_$Timestamp.zip"
Compress-Archive -Path $BackupDir -DestinationPath $ZipFile -Force

Write-Host "========================================" -ForegroundColor Green
Write-Host "备份完成！" -ForegroundColor Green
Write-Host "备份文件: $ZipFile" -ForegroundColor Cyan
Write-Host "备份大小: $((Get-Item $ZipFile).Length / 1MB) MB" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Green
```

---

## 六、授权License功能设计

### 6.1 License文件结构

```json
{
  "version": "1.0",
  "license_id": "HOSP-2024-001",
  "license_type": "subscription",
  "hospital_info": {
    "name": "XX市第一人民医院",
    "contact": "张主任",
    "phone": "138xxxx"
  },
  "authorization": {
    "max_users": 10,
    "valid_from": "2024-01-01",
    "valid_until": "2025-12-31",
    "features": ["ocr", "xray", "simulation", "visualization"]
  },
  "hardware_binding": {
    "cpu_id_hash": "a1b2c3...",
    "mac_hash": "d4e5f6...",
    "disk_hash": "g7h8i9...",
    "combined_hash": "j0k1l2..."
  },
  "metadata": {
    "created_at": "2024-01-01T00:00:00Z",
    "created_by": "厂商授权系统",
    "checksum": "sha256..."
  },
  "signature": "RSA-2048签名..."
}
```

### 6.2 用户数限制逻辑（含禁用账号）

```
┌─────────────────────────────────────────────────────────────┐
│                    用户数限制检查                            │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  【新增用户时】                                              │
│  当前活跃用户数 >= License.max_users ?                       │
│      YES → 拒绝新增，提示"已达到用户数上限"                  │
│      NO  → 允许新增                                          │
│                                                             │
│  【启用用户时】                                              │
│  当前活跃用户数 >= License.max_users ?                       │
│      YES → 拒绝启用，提示"已达到用户数上限"                  │
│      NO  → 允许启用                                          │
│                                                             │
│  【禁用用户时】                                              │
│  直接禁用，不检查用户数                                      │
│  禁用后释放一个用户名额                                      │
│                                                             │
│  【用户登录时】                                              │
│  用户状态 == active AND License有效 → 允许登录               │
│  用户状态 == disabled → 拒绝登录，提示"账号已被禁用"         │
│  License无效 → 拒绝登录，提示"License无效或已过期"           │
│                                                             │
│  注：活跃用户数 = status='active'的用户数量                  │
│      禁用用户不计入License用户数限制                         │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 6.3 License自助更新流程（管理员界面）

```
┌─────────────────────────────────────────────────────────────┐
│              License自助更新流程（管理员操作）                │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  Step 1: 医院联系厂商，说明扩容需求                          │
│          例：从5人扩到10人                                   │
│                                                             │
│  Step 2: 厂商生成新License文件                               │
│          - 更新 max_users: 5 → 10                           │
│          - 保持 hardware_binding 不变                       │
│          - 重新RSA签名                                      │
│          - 通过邮件/微信发送新License文件                   │
│                                                             │
│  Step 3: 管理员登录系统                                      │
│          进入管理员控制台                                    │
│          点击"更新License"按钮                               │
│                                                             │
│  Step 4: 上传新License文件                                   │
│          选择厂商发送的license.lic文件                       │
│          点击"上传并更新"                                    │
│                                                             │
│  Step 5: 系统自动验证并更新                                  │
│          - 验证License签名                                  │
│          - 验证硬件指纹                                     │
│          - 备份旧License                                    │
│          - 写入新License                                    │
│          - 记录更新历史                                     │
│          - 显示更新结果                                     │
│                                                             │
│  Step 6: 扩容生效                                           │
│          - 可新增更多用户                                   │
│          - 可启用被禁用的用户                               │
│          - 原有用户不受影响                                 │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## 七、Docker容器化部署

### 7.1 docker-compose.yml 配置（数据持久化）

```yaml
version: '3.8'

services:
  license-service:
    image: digital-twin/license-service:latest
    container_name: license-service
    ports:
      - "8006:8006"
    volumes:
      # License文件 - 挂载到宿主机
      - ./data/license:/data/license
      # 用户数据库 - 挂载到宿主机
      - ./data/users:/data/users
      # 日志文件 - 挂载到宿主机
      - ./data/logs:/data/logs
    environment:
      - JWT_SECRET=${JWT_SECRET}
      - LICENSE_PATH=/data/license/license.lic
      - DB_PATH=/data/users/users.db
      - LICENSE_CHECK_INTERVAL=300
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8006/health"]
      interval: 30s
      timeout: 10s
      retries: 3

  report-gateway:
    image: digital-twin/report-gateway:latest
    container_name: report-gateway
    ports:
      - "8080:8080"
    volumes:
      # 可视化输出 - 挂载到宿主机
      - ./data/output:/data/output
      # 静态文件
      - ./static:/app/static
    environment:
      - LICENSE_SERVICE_URL=http://license-service:8006
      - JWT_SECRET=${JWT_SECRET}
    depends_on:
      - license-service
    restart: unless-stopped

  patient-service:
    image: digital-twin/patient-service:latest
    container_name: patient-service
    ports:
      - "8002:8002"
    volumes:
      # 患者数据库 - 挂载到宿主机
      - ./data/patients:/data/patients
      # OCR提取数据 - 挂载到宿主机
      - ./data/extracted_data:/data/extracted
      # 可视化输出 - 挂载到宿主机
      - ./data/output:/data/output
      # 时间序列数据 - 挂载到宿主机
      - ./data/timeseries_output:/data/timeseries
      # 源数据 - 挂载到宿主机
      - ./data/source_data:/data/source
    environment:
      - LICENSE_SERVICE_URL=http://license-service:8006
      - JWT_SECRET=${JWT_SECRET}
      - DB_PATH=/data/patients/patients.db
    depends_on:
      - license-service
    restart: unless-stopped

  ocr-service:
    image: digital-twin/ocr-service:latest
    container_name: ocr-service
    ports:
      - "8001:8001"
    volumes:
      # 源数据 - 挂载到宿主机
      - ./data/source_data:/data/source
      # OCR提取数据 - 挂载到宿主机
      - ./data/extracted_data:/data/extracted
    restart: unless-stopped

  simulation-service:
    image: digital-twin/simulation-service:latest
    container_name: simulation-service
    ports:
      - "8003:8003"
    restart: unless-stopped

  visualization-service:
    image: digital-twin/visualization-service:latest
    container_name: visualization-service
    ports:
      - "8004:8004"
    volumes:
      # 可视化输出 - 挂载到宿主机
      - ./data/output:/data/output
    restart: unless-stopped

  xray-analysis-service:
    image: digital-twin/xray-analysis-service:latest
    container_name: xray-analysis-service
    ports:
      - "8005:8005"
    volumes:
      # 源数据 - 挂载到宿主机
      - ./data/source_data:/data/source
    restart: unless-stopped
```

### 7.2 数据持久化说明

| 数据类型 | 容器内路径 | 宿主机路径 | 说明 |
|---------|-----------|-----------|------|
| License文件 | /data/license | ./data/license | 更新License只需替换宿主机文件 |
| 用户数据库 | /data/users | ./data/users | 用户账号数据，持久化存储 |
| 患者数据库 | /data/patients | ./data/patients | 患者信息，持久化存储 |
| OCR提取数据 | /data/extracted | ./data/extracted_data | OCR结果，按用户隔离 |
| 可视化输出 | /data/output | ./data/output | HTML报告，按用户隔离 |
| 时间序列数据 | /data/timeseries | ./data/timeseries_output | 预测数据，按用户隔离 |
| 源数据 | /data/source | ./data/source_data | 上传的PDF/X光片 |
| 日志文件 | /data/logs | ./data/logs | 服务日志和审计日志 |

**关键优势：**
- Docker容器删除/重建不影响数据
- 医院可直接在宿主机备份data目录
- License更新只需替换宿主机文件，无需重启容器
- 数据迁移只需复制data目录

---

## 八、完整部署流程

### 8.1 厂商端操作

```
┌─────────────────────────────────────────────────────────────┐
│                   Step 1: 准备部署环境                       │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  # 安装依赖                                                 │
│  pip install pyarmor                                        │
│  pip install -r services/*/requirements.txt                 │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 2: 混淆源码                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  python build_obfuscated.py                                 │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 3: 构建Docker镜像                     │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  python build_docker.py                                     │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 4: 生成License                        │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  # 医院运行硬件指纹采集工具                                 │
│  python collect_hardware_fingerprint.py                     │
│                                                             │
│  # 厂商生成License                                          │
│  python generate_license.py ...                             │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 5: 打包部署包                         │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  deploy_package_YYYYMMDD/                                   │
│    ├── docker-images/                                       │
│    │   └── digital-twin-images.tar                          │
│    ├── docker-compose.yml                                   │
│    ├── data/                        # 数据目录结构           │
│    │   ├── license/                                         │
│    │   │   └── license.lic                                  │
│    │   ├── users/                                           │
│    │   ├── patients/                                        │
│    │   ├── logs/                                            │
│    │   └── ...                                              │
│    ├── deploy.ps1                                           │
│    ├── deploy.sh                                            │
│    ├── backup_data.ps1              # 数据备份脚本           │
│    ├── backup_data.sh                                       │
│    └── README.md                                            │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 8.2 医院端操作

```
┌─────────────────────────────────────────────────────────────┐
│                   Step 1: 安装Docker                         │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  Windows: 安装 Docker Desktop                               │
│  Linux: curl -fsSL https://get.docker.com | bash            │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 2: 执行部署                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  .\deploy.ps1 (Windows)                                     │
│  ./deploy.sh (Linux)                                        │
│                                                             │
│  # 自动创建data目录结构                                     │
│  # 自动导入Docker镜像                                       │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 3: 启动服务                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  .\start_services.ps1                                       │
│  或 docker-compose up -d                                    │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 4: 访问系统                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  浏览器访问: http://localhost:8080                          │
│                                                             │
│  默认管理员账号:                                            │
│    用户名: admin                                            │
│    密码: admin123                                           │
│                                                             │
│  ⚠️ 首次登录请立即修改密码！                                │
│                                                             │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                   Step 5: 数据备份                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  定期执行备份脚本:                                          │
│    .\backup_data.ps1                                        │
│                                                             │
│  或直接复制data目录:                                        │
│    Copy-Item ./data ./backup/data_20240611                  │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## 九、常见问题FAQ

### Q1: 管理员如何禁用医生账号？

**操作步骤：**
1. 管理员登录系统
2. 进入管理员控制台
3. 在用户列表中找到目标医生
4. 点击"禁用"按钮
5. 该医生账号立即无法登录

### Q2: 管理员如何更新License？

**操作步骤：**
1. 联系厂商获取新License文件
2. 管理员登录系统
3. 进入管理员控制台
4. 点击"更新License"
5. 上传新License文件
6. 系统自动验证并更新

### Q3: 数据存储在哪里？

**说明：**
- 所有数据存储在宿主机 `./data/` 目录
- Docker容器通过Volume挂载访问
- 容器删除不影响数据
- 直接备份data目录即可

### Q4: 如何备份数据？

**方法：**
- 方法1：运行备份脚本 `.\backup_data.ps1`
- 方法2：直接复制 `./data` 目录
- 方法3：管理员界面导出数据（ZIP格式）

### Q5: 禁用的账号算在License用户数里吗？

**说明：**
- 不算。只有状态为 `active` 的用户计入License用户数
- 禁用账号后释放一个名额
- 可以启用其他账号或新增账号

### Q6: Docker容器损坏会丢失数据吗？

**不会：**
- 数据存储在宿主机，不在容器内
- 容器损坏只需重新启动容器
- 数据完全不受影响

---

## 十、修订记录

| 版本 | 日期 | 修订内容 |
|------|------|----------|
| v1.0 | 2024-06-11 | 初版 |
| v1.1 | 2024-06-11 | 简化用户角色、增加数据隔离、License自助更新 |
| v1.2 | 2024-06-11 | 增加管理员角色、禁用账号功能、管理员界面更新License、数据持久化存储 |

---

**文档版本**: v1.2
**更新日期**: 2024-06-11
**适用系统**: 数字孪生脊柱分析系统