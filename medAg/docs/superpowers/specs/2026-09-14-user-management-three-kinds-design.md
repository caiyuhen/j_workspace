# 三类用户管理改造设计规格

- 日期：2026-09-14
- 状态：待用户审批（审批前不得实现）
- 范围：后端 `backend/modules/auth/*`、`backend/database/models.py`、前端 `frontend/`（原生 HTML/JS）、相关测试
- 目标：把现有「管理员 / researcher」二元用户体系改造为三类用户：系统管理员、医院用户、个人用户

## 1. 背景与目标

### 1.1 现状

- `users.role` 仅有 `admin / researcher` 两个值，散落在模型默认值、注册逻辑、后台校验、JWT 载荷、`deps` 守卫与前端角色切换按钮中（后端共 9 处 `researcher` 引用，分布于 4 个文件）。
- 已有完整个人会员支付链路：`Order` + `Subscription` + 用户冗余列 `membership_plan / membership_expire_at`，`pay_order` 当前为本地模拟支付（`mock/wechat/alipay`）。
- 已有守卫 `require_admin`（403）、`require_member`（402），但业务路由目前均未挂会员墙。
- 数据隔离以 `scope_user_id(user)` 为核心：admin→None（不过滤）、普通用户→自身 id、匿名→`ANONYMOUS_SCOPE_ID(-1)`。
- 轻量迁移机制 `models._run_migrations(engine)` 已支持逐列 `ALTER TABLE ADD COLUMN` 与必要时重建单表。
- 前端为原生 HTML/JS，无构建链：`index.html`、`js/api.js`、`js/app.js`、`css/style.css`；后台是单页多 tab（概览/用户/订单/项目）。
- 认证模块目前几乎没有专项测试（`tests/` 下无 auth 专项用例），本次需补齐。

### 1.2 目标用户模型

| 类别（user_kind） | 功能角色（role） | 归属 | 能否登录 | 支付体系 |
|---|---|---|---|---|
| 系统管理员 `system` | `admin` | 无医院、无科室 | 是 | 不涉及（全权限，会员永久有效） |
| 医院管理员 | `hospital_admin`（kind=`hospital`） | 有 hospital_id、无 department_id | 是 | 不走个人支付；看医院授权 |
| 医院科室用户 | `member`（kind=`hospital`） | hospital_id + department_id 齐全 | 是 | 不走个人支付；看医院授权 |
| 个人用户 `personal` | `member` | 均为空 | 是 | 唯一走个人会员支付 |

关键语义：

- **科室不是登录主体**。科室只是组织实体与用户属性（用户标识），不产生账号、不可登录。
- **「身份类别」与「功能角色」正交**：`user_kind` 回答「你是哪一类人、走哪套付费/归属逻辑」，`role` 回答「你能做什么管理操作」。支付互斥等判断只看 `user_kind`，不拼角色字符串。
- 一家医院有且仅有一个初始医院管理员账号（创建医院时一并生成）；医院管理员后续可管理本院科室与本院用户。本期不做多医院管理员、不设科主任等额外角色（数据模型已为此预留扩展空间）。

### 1.3 已确认的四项决策

1. 医院层采用**可登录的医院管理员账号**（属医院用户、不属任何科室），科室不是用户。
2. 医院与初始医院管理员**由系统管理员创建**；公开注册入口永远不能产生医院账号。
3. 医院侧本期只做**机构授权开关**：启用/停用、授权有效期、席位上限；不接任何支付，后续再扩展机构合同/账单。
4. 存量迁移：现存 `researcher` 全部转为个人用户（订单/订阅/有效期原样保留），现存 `admin` 转为系统管理员。

### 1.4 补充定案（采用推荐项）

- 建模采用方案 B（`user_kind` + `role` 正交），医院、科室独立建表。
- **院内数据不共享**：项目/对话等业务数据仍归用户本人；医院管理员只管科室与账号，不查看科研内容，`scope_user_id` 行为不变。
- **授权失效策略（软失效）**：医院被停用或授权到期后，本院账号仍可登录查看历史项目与交付物，但不能新建项目、不能调用 AI 生成类功能（会员墙拦截），续费/重新启用后自动恢复。

## 2. 数据模型设计

### 2.1 新增表

```python
class Hospital(Base, TimestampMixin):
    __tablename__ = "hospitals"
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), unique=True, nullable=False, comment="医院名称")
    is_active = Column(Boolean, default=True, nullable=False, comment="机构授权开关")
    license_expire_at = Column(DateTime, nullable=True, comment="授权到期时间；空=长期有效")
    seat_limit = Column(Integer, nullable=True, comment="席位上限；空=不限")
    remark = Column(String(255), nullable=True, comment="备注")
    departments = relationship("Department", back_populates="hospital",
                               cascade="all, delete-orphan")
    users = relationship("User", back_populates="hospital",
                         foreign_keys="User.hospital_id")


class Department(Base, TimestampMixin):
    __tablename__ = "departments"
    id = Column(Integer, primary_key=True, autoincrement=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    name = Column(String(128), nullable=False, comment="科室名称（院内标识）")
    is_active = Column(Boolean, default=True, nullable=False)
    hospital = relationship("Hospital", back_populates="departments")
    users = relationship("User", back_populates="department")
    __table_args__ = (
        UniqueConstraint("hospital_id", "name", name="uq_department_hospital_name"),
    )
```

说明：

- 科室名在**院内唯一**（`UniqueConstraint(hospital_id, name)`），但不同医院可有同名科室。
- 医院**只停用、不物理删除**（避免历史用户/项目成为悬挂数据）；科室删除采用「有用户则拒绝」的安全策略（见 4.3）。
- 席位仅统计本院**有效科室用户数**（kind=hospital 且 role=member 且 is_active）；医院管理员不占席位。

### 2.2 users 表扩展

新增三列（均可空/有默认，保证旧行迁移平滑）：

```python
user_kind = Column(String(16), default="personal", nullable=False,
                   comment="身份类别: system/hospital/personal")
hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="SET NULL"),
                     nullable=True, index=True)
department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"),
                       nullable=True, index=True)
```

`role` 列保留，取值扩展为 `admin / hospital_admin / member`。原 `researcher` 值在迁移后不再出现。

不变式（应用层强制，创建/更新入口统一校验）：

| user_kind | role | hospital_id | department_id |
|---|---|---|---|
| system | 必须 `admin` | 必须空 | 必须空 |
| hospital | `hospital_admin` 或 `member` | 必填 | admin 必须空；member 必填 |
| personal | 必须 `member` | 必须空 | 必须空 |

登录名：`username` 仍**全局唯一**（登录键不变）。院内用户标识规则：同一医院内「科室 + 显示姓名」不允许重复（创建/更新时校验），用于解决医院场景下重名辨识；`display_name` 为空时回退 username。

关系：

```python
hospital = relationship("Hospital", back_populates="users", foreign_keys=[hospital_id])
department = relationship("Department", back_populates="users")
```

`membership_plan / membership_expire_at` 列对医院用户**保留但不使用**（恒 free、恒空），仅个人用户与系统管理员使用，避免拆表带来的无谓改动。

### 2.3 存量迁移（写入 `_run_migrations`）

按现有轻量迁移风格实现，全部幂等：

1. `create_all` 会自动建立 `hospitals`、`departments` 新表。
2. users 逐列补 `user_kind / hospital_id / department_id`（沿用 `_add_cols` 模式）。
3. 数据回填（仅在存在旧值时执行，可重复运行）：
   - `UPDATE users SET user_kind='system' WHERE role='admin'`
   - `UPDATE users SET user_kind='personal', role='member' WHERE role='researcher'`
   - 其余情况按不变式兜底（理论上不存在）。
4. 不触碰 orders/subscriptions 及任何业务数据；个人用户的会员有效期原样保留。
5. 外键声明对历史库仅影响新连接（SQLite 需 `PRAGMA foreign_keys=ON` 才强制），应用层删除逻辑本身已显式处理归属，不依赖级联。

## 3. 鉴权与权限矩阵

### 3.1 守卫调整（deps.py）

- `require_admin`：判定从 `role == "admin"` 改为 `user_kind == "system"`（等价且语义更准）。
- 新增 `require_hospital_admin`：允许系统管理员与医院管理员通过（`role == "admin"` 或 `role == "hospital_admin"`），供医院管理类端点使用；端点内部再做 `hospital_id` 越权校验。
- 新增越权校验辅助：`ensure_same_hospital(actor, target_hospital_id)`——医院管理员只能操作本院 id，否则 403；系统管理员不限。
- `scope_user_id`：**行为不变**（仅 system 管理员返回 None；医院管理员与所有普通登录用户一样返回自身 id），从而保证院内数据不共享。
- JWT：`create_access_token` 增加可选 `user_kind` 载荷（向后兼容，旧令牌缺省按 role 推断）；令牌解析仍以库内 User 为准（`_resolve_user` 已查库），故类别/角色变更在旧令牌过期前也即时生效。

### 3.2 会员资格判定分流（service.py）

新增机构授权判定，`is_member` 按身份分流：

- system：恒 True（管理员永久有效）。
- personal：维持现有逻辑，看 `membership_expire_at`。
- hospital：看医院授权——`hospital.is_active` 且（`license_expire_at` 为空或未到期）。
  - 授权有效 → is_member True（套餐名展示为「机构授权」，`membership_plan` 返回如 `hospital_license`）。
  - 授权失效 → is_member False。此时账号仍可登录（见 3.4），仅会员墙拦截。

`_membership_state` 返回三元组在医院场景下为 `("hospital_license", 医院到期时间, bool)`，供前端展示到期时间与剩余天数。

### 3.3 功能权限矩阵

| 能力 | 系统管理员 | 医院管理员 | 医院科室用户 | 个人用户 | 匿名 |
|---|---|---|---|---|---|
| 登录/查看本人资料 | ✓ | ✓ | ✓ | ✓ | ✗ |
| 使用 AI/新建项目（会员墙） | ✓ | 医院授权有效时✓ | 医院授权有效时✓ | 会员有效期内✓ | ✗ |
| 授权失效后查看本人历史 | ✓ | ✓ | ✓ | ✓（过期同个人规则） | — |
| 个人会员下单/支付 | ✗（无需） | **✗ 拒绝(403)** | **✗ 拒绝(403)** | ✓ | ✗ |
| 公开注册产生账号 | ✗（首个账号除外） | ✗ | ✗ | 仅产生 personal | — |
| 医院管理后台（跨院） | ✓ | ✗ | ✗ | ✗ | ✗ |
| 本院科室/用户管理 | ✓ | ✓（仅本院） | ✗ | ✗ | ✗ |
| 系统后台（用户/订单/项目） | ✓ | ✗ | ✗ | ✗ | ✗ |

### 3.4 授权失效的软失效语义

- 登录不拦截（`_resolve_user` 仅校验账号 `is_active`），医院用户在医院停用/到期后仍能进入。
- 会员墙 `require_member` 对医院用户返回 402，前端引导文案为「医院授权已停用/到期，请联系医院管理员或系统管理员」，而非引导个人购买。
- 只读历史：项目列表、历史交付物、对话记录等读取接口不依赖会员资格（现状即如此），保持可访问；所有 AI 生成/新建类写操作在接入会员墙后被拦。本期若业务路由尚未统一挂会员墙，则至少在下单与前端入口层面完成互斥，并在规格中标记「会员墙全面接入」为沿用既有状态（不在本次强行扩大改造面）。

## 4. 服务层与 API 设计

### 4.1 认证端点（/api/v1/auth/*）

- `register`：**只产生个人用户**（`user_kind=personal, role=member`）。删除「首个用户 admin」之外产生 researcher 的路径；保留「系统首个用户自动成为系统管理员（kind=system, role=admin）」的部署兜底，之后任何公开注册均为 personal。
- `login`：成功返回中增加 `user_kind`、`hospital_id`、`hospital_name`、`department_id`、`department_name`，供前端分流界面。
- `me / profile / change-password`：无类别限制，序列化补充上述归属字段。

### 4.2 系统管理员端点（/api/v1/admin/*，require_admin）

医院管理：

- `GET  /admin/hospitals`：医院分页列表，含席位数（已用/上限）、授权状态、管理员用户名、科室数。
- `POST /admin/hospitals`：创建医院。请求体：医院名称、`license_expire_at?`、`seat_limit?`、备注、**初始医院管理员账号**（username、password、display_name?）。同事务创建 Hospital + 一个 kind=hospital/role=hospital_admin 的用户；任一校验失败整体回滚。
- `PUT  /admin/hospitals/{id}`：改名称、开关 `is_active`、有效期、席位、备注。
- （不提供 DELETE；停用即可。）

用户管理调整：

- 现有 `GET/POST/PUT/DELETE /admin/users` 保留给系统管理员管理**全部**用户。
- `AdminUserCreateRequest` 与 `AdminUserUpdateRequest` 扩展支持 user_kind 及归属字段，并按 2.2 不变式校验；系统管理员可直接建/改任意类别用户（含替医院管理员补建账号）。
- 角色切换按钮的旧二值逻辑（admin↔researcher）在前端替换为按类别管理；后端拒绝任何违反不变式的组合。

### 4.3 医院管理员端点（/api/v1/hospital/*，require_hospital_admin）

所有端点强制 `actor.hospital_id == 资源.hospital_id`（系统管理员调用时可带 hospital 上下文，本期前端仅医院管理员使用）。

科室：

- `GET    /hospital/departments`：本院科室列表（含各科室有效用户数）。
- `POST   /hospital/departments`：新建科室（院内重名 → 400）。
- `PUT    /hospital/departments/{id}`：改名（院内唯一）、停用/启用。
- `DELETE /hospital/departments/{id}`：**仅当该科室下无有效用户时允许**；仍有用户则 400 并提示先转科或停用。删除后历史用户的 department_id 由 `ON DELETE SET NULL` + 应用层提示共同保护（正常路径走不删除）。

本院用户：

- `GET    /hospital/users`：本院用户列表（含医院管理员自身与各科室用户），支持按科室/关键词/状态过滤。
- `POST   /hospital/users`：创建本院科室用户（kind=hospital/role=member，hospital_id 固定为本院，department_id 必选本院科室）。
  - 校验：同院同科室同 display_name 不得重复；席位上限校验（超出 → 400 提示席位不足）。
- `PUT    /hospital/users/{id}`：改显示名、改派科室（须本院科室）、重置密码、启用/停用；不得改 kind/hospital_id，不得操作医院管理员账号（403）。
- `DELETE /hospital/users/{id}`：删除本院科室用户，复用现有 `_purge_user_data / _purge_user_files` 全量清理；禁止删除医院管理员与外院用户。
- 本期支持**单个新建**；批量导入仅提供 CSV 批量建用户（无第三方依赖，标准库 csv 解析，逐行返回成功/失败明细），作为同端点的便捷形态。

### 4.4 会员端点的角色限制（/api/v1/membership/*）

- `create_order / pay_order`：进入即校验 `user_kind == 'personal'`，医院用户与系统管理员返回 **403**（文案：机构账号不支持个人购买/管理员无需购买）。
- `GET /membership/plans、/orders`：医院用户可访问但前端不展示购买入口；为防御纵深，下单/支付必须服务端拦截（不依赖前端隐藏）。
- 个人用户下单、模拟支付、订阅有效期逻辑保持不变。

### 4.5 序列化与统计

- `serialize_user` 增加：`user_kind`、`hospital_id/name`、`department_id/name`；`is_admin` 保留（=kind system），新增 `is_hospital_admin`（role=hospital_admin）。
- `admin_stats` 增加医院数、医院用户数、个人用户数；订单统计天然只含个人用户订单。
- 医院列表/本院用户列表的席位与计数用聚合查询，避免 N+1。

## 5. 前端设计（原生 HTML/JS）

- `api.js`：新增医院与医院管理接口封装（`listHospitals/createHospital/updateHospital`、科室 CRUD、`listHospitalUsers/createHospitalUser/updateHospitalUser/deleteHospitalUser`）；现有 admin/membership API 保留。
- `app.js`：登录态依据 `user_kind / role` 做界面分流：
  - 导航「会员订阅」：仅 personal 可见；hospital 类用户隐藏。
  - 「系统后台」：仅 system 可见；其内新增「医院」tab（医院列表、新建医院含初始管理员、编辑授权开关/有效期/席位）。
  - 新增「医院管理」视图：仅 hospital_admin 可见，含「科室」「本院用户」两个子区；本院用户表格支持新建、改科室、启停、重置密码、删除、CSV 导入。
  - 个人中心：按身份展示身份标签（系统管理员/医院管理员/科室用户·医院·科室/个人用户）；医院用户展示机构授权到期时间而非会员套餐；授权失效显示提示条。
  - 用户菜单角色文案（现有「管理员/普通用户」）替换为四类中文标签。
- `index.html`：增加医院管理导航项（默认隐藏，按身份显示）与后台「医院」tab 容器。
- `style.css`：复用现有卡片/表格/按钮体系，新增医院与科室管理、身份标签、授权提示条所需最小样式。
- 所有写操作按钮的显隐只做体验优化；安全以后端 403/402 为准。

## 6. 错误处理与边界

- 医院重名、科室院内重名、同院同科同姓名：400 + 明确中文提示。
- 医院管理员越权访问外院资源、操作医院管理员账号：403。
- 席位超限创建用户：400，提示「已达席位上限 N，请调整席位或停用闲置账号」。
- 删除非空科室：400，提示先转科/停用。
- 机构账号访问个人支付：403；授权失效访问会员功能：402（文案区分于个人购买引导）。
- 医院停用不影响其历史数据完整性；不提供物理删除医院。
- 不变式校验集中在服务层单一入口，避免各路由各自拼装导致组合漏洞。

## 7. 测试策略

新建 `tests/test_auth_user_kinds.py`（基于现有 SQLite 测试库与 FastAPI TestClient 风格），覆盖：

1. 迁移：旧库（admin + researcher 行）经 `init_db` 后正确回填 system/personal，订单订阅不丢。
2. 注册：公开注册只产生 personal；首个用户为 system。
3. 不变式：各类非法 kind/role/归属组合被服务层拒绝。
4. 医院生命周期：系统管理员建医院（含初始管理员）、改授权、停用；非系统管理员 403。
5. 医院管理员：建科室/建用户/改派/启停/重置密码/删除本院用户成功；访问外院或操作医院管理员→403；非空科室删除→400；席位超限→400。
6. 支付互斥：医院用户下单/支付→403；个人用户全链路正常（含模拟支付后 is_member 翻转）。
7. 授权软失效：医院停用/到期后医院用户可登录、is_member=False、会员墙 402、读取历史正常；恢复后回正。
8. 隔离：医院管理员 `scope_user_id` 返回自身 id，看不到他人业务数据。
9. 标识唯一性：同院同科同名拒绝，跨院/跨科同名允许。

回归：运行全量 `pytest`，确保现有 317 个用例全部通过；不破坏既有交付物/业务模块测试。

## 8. 实施顺序（供 writing-plans 拆解）

1. 模型 + 迁移（hospitals/departments、users 三列、回填），跑迁移测试。
2. 服务层身份/不变式/会员分流/序列化，单测。
3. 守卫与越权辅助，系统管理员医院端点。
4. 医院管理员科室/用户端点 + 席位 + CSV 导入。
5. 会员端点支付互斥。
6. 前端分流与三类管理界面。
7. 全量测试与手工冒烟（三类账号登录走查）。

## 9. 明确不做（本期范围外）

- 机构合同、机构账单/发票、医院侧付费。
- 医院内项目共享/协作、科主任等更多院内角色、一家医院多个管理员。
- 微信/支付宝真实支付接入（维持模拟支付）。
- 医院的物理删除、科室的物理级联删除。
