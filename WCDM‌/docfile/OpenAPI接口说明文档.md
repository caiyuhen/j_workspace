# OpenAPI 第三方接口说明文档

## 1. 概述

本文档描述院外管理系统（OOH）对外开放给第三方平台的数据查询接口。所有接口采用 **RSA-SHA256 私钥签名** 方式进行身份验证，不使用 Token。

- 基础路径：`/openapi`
- 请求方式：`GET` / `POST`（健康管理计划的新增、修改接口为 POST，请求体为 JSON）
- 数据格式：`application/json;charset=UTF-8`

---

## 2. 身份验证

### 2.1 密钥分配

| 角色 | 密钥 | 持有方 |
|------|------|--------|
| 私钥 | privateKey（Base64，PKCS#8 格式） | **第三方客户端**，绝不出网 |
| 公钥 | publicKey（Base64，X.509 格式） | **服务端**，由第三方安全提交 |

同时服务端为每个第三方应用分配一个 **AppId**（如 `third-party-001`），与服务端配置的公钥一一对应。

### 2.2 请求头（必传 3 个）

| Header | 类型 | 说明 |
|--------|------|------|
| `X-OpenApi-App-Id` | String | 应用标识（API Key） |
| `X-OpenApi-Timestamp` | Long | 当前毫秒时间戳，服务端校验 ±5 分钟内有效 |
| `X-OpenApi-Signature` | String | 对 timestamp 的 RSA-SHA256 签名结果，Base64 编码 |

### 2.3 签名算法

```
待签名字符串 = timestamp 的字符串形式（例如 "1730000000000"）

signature = Base64( RSA-SHA256-SIGN(privateKey, 待签名字符串) )
```

**注意**：业务入参（如 patientId）不参与签名。

### 2.4 服务端校验流程

1. 3 个 Header 是否齐全 → 缺失返回 401 `签名参数缺失`
2. AppId 是否有效 → 无效返回 401 `应用标识无效`
3. 时间戳是否在 ±5 分钟窗口内 → 超出返回 401 `时间戳超出有效窗口`
4. RSA-SHA256 验签是否通过 → 失败返回 401 `签名验证失败`

### 2.5 Java 签名示例（Hutool）

```java
long timestamp = System.currentTimeMillis();
String signingString = String.valueOf(timestamp);

Sign sign = SecureUtil.sign(SignAlgorithm.SHA256withRSA);
sign.setPrivateKey(KeyUtil.generateRSAPrivateKey(Base64.getDecoder().decode(privateKeyBase64)));
String signature = Base64.getEncoder()
    .encodeToString(sign.sign(signingString.getBytes(StandardCharsets.UTF_8)));

Request request = new Request.Builder()
    .url("https://{host}/openapi/scheme/getPatientTaskCompletion?patientId=123")
    .get()
    .addHeader("X-OpenApi-App-Id", "third-party-001")
    .addHeader("X-OpenApi-Timestamp", String.valueOf(timestamp))
    .addHeader("X-OpenApi-Signature", signature)
    .build();
```

---

## 3. 通用说明

### 3.1 VIP 校验

所有接口在签名验证通过后，会**先校验患者 VIP 是否到期**。若已到期，直接返回 `用户vip已过期`，不再执行后续查询。

### 3.2 统一错误

| HTTP 状态 | 场景 | 返回体 |
|-----------|------|--------|
| 401 | 签名相关校验失败 | `{"code":"401","msg":"具体原因","data":null}` |
| 200 | VIP 已过期 | code 为错误码 / success=false，msg=`用户vip已过期` |

---

## 4. 接口列表

### 4.1 查询患者所有智能设备数据

- **路径**：`GET /openapi/bracelet/queryAllDeviceData`
- **说明**：查询患者所有智能设备（手环/戒指等）采集数据。睡眠数据自动过滤清醒（1），仅保留浅睡（2）、深睡（3）、快速眼动（5）。

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |
| startDate | String | 否 | 开始日期（yyyy-MM-dd） |
| endDate | String | 否 | 结束日期（yyyy-MM-dd），服务端按 +1 天处理 |

**返回示例**

```json
{
  "success": true,
  "msg": "操作成功",
  "data": [
    {
      "id": 1001,
      "userId": 123,
      "studioId": 5,
      "intervalTime": "2026-10-25 22:30:00",
      "dataType": 1,
      "dataValue": "2",
      "timeType": null,
      "dataUnit": null,
      "source": "ring",
      "val": 2.0,
      "alert": false
    }
  ]
}
```

**dataType 说明**：`1`=睡眠；睡眠 dataValue：`2` 浅睡 / `3` 深睡 / `5` 快速眼动。

---

### 4.2 查询患者所有已填写量表结果

- **路径**：`GET /openapi/individual/patientAllSurveyResult`
- **说明**：返回患者所有工作室下已填写的问卷/量表结果，按分类分组。

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |
| studioId | Integer | 否 | 工作室 ID，不传则查全部工作室 |

**返回示例**

```json
{
  "code": "200",
  "msg": "操作成功",
  "data": {
    "1": [
      {
        "questionnaireId": 10,
        "questionnaireName": "匹兹堡睡眠质量指数",
        "classCode": "PSQI",
        "className": "睡眠质量",
        "classScore": "8",
        "createTime": "2026-10-20 10:00:00"
      }
    ]
  }
}
```

`data` 为 Map：key 为分类 ID，value 为该分类下的量表结果列表。

---

### 4.3 查询患者管理路径任务节点完成情况

- **路径**：`GET /openapi/scheme/getPatientTaskCompletion`
- **说明**：查询患者所有管理路径（方案）下的任务节点完成情况，按方案名称分组，组内按任务发送时间正序。仅返回已到发送时间的任务；已过滤暂停、取消、删除的任务。

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |

**返回示例**

```json
{
  "code": "200",
  "msg": "操作成功",
  "data": [
    {
      "schemeName": "高血压管理方案",
      "tasks": [
        {
          "itemTypeName": "提醒",
          "itemContent": "每日记录血压",
          "status": 0,
          "feedbackStatus": 2,
          "jobType": 18,
          "isMust": true,
          "needData": 7.0,
          "feedbackData": 5.0
        }
      ]
    }
  ]
}
```

**字段说明**

| 字段 | 说明 |
|------|------|
| status | 方案状态：`0` 正在进行 / `1` 方案完成 |
| feedbackStatus | 反馈状态（任务完成情况，视业务字典而定） |
| isMust | 是否关键任务 |
| needData / feedbackData | 需要完成的数 / 已完成的数 |

---

### 4.4 查询患者所有诊次信息

- **路径**：`GET /openapi/patient/getAllDiagnosisData`
- **说明**：查询患者所有诊次信息，按诊次/菜单分组返回。

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |
| batchNo | String | 否 | 诊次批次号 |
| filterEmpty | Boolean | 否 | 是否过滤空数据，默认 false |

**返回示例**

```json
{
  "code": "200",
  "msg": "操作成功",
  "data": [
    {
      "diagnosisIndex": 1,
      "batchNo": "B20261001",
      "createDate": "2026-10-01",
      "menuList": []
    }
  ]
}
```

---

### 4.5 患者健康管理计划

> 患者健康管理计划的**新增、修改、查询**接口组。服务端将 `planContent`（含 planMeta / basicHealthAssessment / goalSettingSMART / coreExecutionPlan / trackingAndAdjustment 五大区块）结构化拆分为「1 主表 + 8 子表」存储：基线指标、诊断、生活方式、目标、目标靶值、营养规则、运动方案、预测性干预 8 类可查询统计的数据进子表；风险识别、疾病干预、心理与作息、追踪与调整 4 类整存整取的叙述性数据存主表 JSON 列。
>
> 新增时服务端自动从 `ooh_ic_patient_studio` 取该患者最新关联的 `studioId` 写入主表。
>
> **枚举码映射**（入库/出参统一使用英文码，中文值仅存在于入参 JSON）：
> - 计划状态 `status`：草稿→`DRAFT`、已确认→`CONFIRMED`、执行中→`ACTIVE`、归档/完成→`ARCHIVED`
> - 医护确认 `confirmation`：待医护确认→`PENDING`、已确认→`CONFIRMED`、已驳回→`REJECTED`
> - 目标阶段 `goal.phase`：短期→`SHORT_TERM`、中短期→`MID_SHORT_TERM`、中长期→`MID_LONG_TERM`、长期→`LONG_TERM`
> - 目标类型 `goal.type`：behavioral→`BEHAVIORAL`、measurable→`MEASURABLE`、screening→`SCREENING`

#### 4.5.1 新增患者健康管理计划

- **路径**：`POST /openapi/patient/healthPlan/save`
- **Content-Type**：`application/json`

**请求体**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |
| planContent | Object | 是 | 完整健康管理计划 JSON 结构 |

**请求示例**

```json
{
  "patientId": 123,
  "planContent": {
    "planMeta": {
      "title": "健康管理计划核心模板",
      "status": "草稿",
      "confirmation": "待医护确认",
      "version": "draft",
      "note": "本计划为草稿，须经医护专业人员确认后方可执行"
    },
    "basicHealthAssessment": { "..." : "..." },
    "goalSettingSMART": { "..." : "..." },
    "coreExecutionPlan": { "..." : "..." },
    "trackingAndAdjustment": { "..." : "..." }
  }
}
```

**返回示例**

```json
{
  "returnState": "1",
  "code": "1",
  "msg": "新增成功",
  "data": 1001
}
```

`data` 为新增计划的主键 ID。

#### 4.5.2 修改患者健康管理计划

- **路径**：`POST /openapi/patient/healthPlan/update`
- **Content-Type**：`application/json`
- **说明**：整体替换（整单替换）：先按计划主键删除 8 张子表再重写，主表字段全量覆盖。`patientId` 不可修改；已软删除的计划无法修改。

**请求体**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| id | Long | 是 | 计划主键 ID |
| planContent | Object | 是 | 更新后的完整计划 JSON |

**返回示例**

```json
{
  "returnState": "1",
  "code": "1",
  "msg": "修改成功",
  "data": null
}
```

#### 4.5.3 查询计划详情

- **路径**：`GET /openapi/patient/healthPlan/detail`

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| id | Long | 是 | 计划主键 ID |

**返回示例**

```json
{
  "returnState": "1",
  "code": "1",
  "msg": "success",
  "data": {
    "id": 1001,
    "patientId": 123,
    "studioId": 5,
    "title": "健康管理计划核心模板",
    "status": "DRAFT",
    "confirmation": "PENDING",
    "note": "本计划为草稿，须经医护专业人员确认后方可执行",
    "recentTrend": "近30天血压晨峰值偏高，血糖波动大",
    "riskIdentification": [
      { "level": "高", "risks": ["低血糖事件风险", "心脑血管事件风险"] }
    ],
    "diseaseIntervention": {
      "module": "疾病干预",
      "medication": { "drug": "二甲双胍", "dose": "0.5g", "frequency": "早晚餐后" },
      "reminder": "App提醒按时服药",
      "reviewCycle": "每月复评用药方案"
    },
    "psychologyRoutine": {
      "module": "心理与作息",
      "sleepBefore": "23:00",
      "relaxation": "每周1次放松训练",
      "familySupport": "家属陪伴督促"
    },
    "trackingAdjustment": {
      "routineRecording": { "weekly": ["记录饮食完成情况"], "monthlyMetrics": [] },
      "dynamicAdjustment": { "principle": "动态调整", "basis": [] },
      "assessmentTrigger": { "trigger": "plan-assess 七维评估", "action": "超标即 HITL 迭代" }
    },
    "createUserId": null,
    "createUser": null,
    "createTime": "2026-10-28 10:00:00",
    "updateUser": null,
    "updateTime": "2026-10-28 10:00:00",
    "baselineMetrics": [
      { "id": 1, "planId": 1001, "code": "GLU_FASTING", "name": "空腹血糖",
        "value": 8.2, "unit": "mmol/L", "referenceRangeUp": "6.1",
        "referenceRangeLow": "3.9", "status": "偏高", "systolic": null, "diastolic": null }
    ],
    "diagnoses": [
      { "id": 1, "planId": 1001, "disease": "2型糖尿病", "detail": "病程6年，口服药治疗" }
    ],
    "lifestyle": [
      { "id": 1, "planId": 1001, "category": "饮食", "finding": "主食偏多", "issue": "高盐" }
    ],
    "goals": [
      { "id": 1, "planId": 1001, "goalCode": "ST-1", "phase": "SHORT_TERM",
        "period": "1个月", "type": "BEHAVIORAL", "category": "用药与监测",
        "description": "建立规律用药与监测习惯" }
    ],
    "goalTargets": [
      { "id": 1, "goalId": 1, "metric": "空腹血糖", "code": "GLU_FASTING",
        "operator": "<", "value": 7.5, "unit": "mmol/L" }
    ],
    "nutritionRules": [
      { "id": 1, "planId": 1001, "item": "蔬菜", "rule": null,
        "operator": ">=", "value": 500, "unit": "g/日" }
    ],
    "exercisePlan": [
      { "id": 1, "planId": 1001, "module": "运动规划", "type": "步行",
        "timing": "晚餐后", "frequency": "每日", "durationMin": 30, "splitOption": "可拆为3×10分钟" }
    ],
    "predictiveIntervention": [
      { "id": 1, "planId": 1001, "type": "低血糖风险预测", "action": "提前加强监测与宣教" }
    ]
  }
}
```

`data` 为结构化出参：4 个 JSON 列已反序列化为对象/数组，8 个子表直接以 List 返回，无需客户端二次解析。

#### 4.5.4 分页查询患者的计划列表

- **路径**：`GET /openapi/patient/healthPlan/list`

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |
| status | String | 否 | 计划状态（DRAFT/CONFIRMED/ACTIVE/ARCHIVED） |
| pn | Integer | 否 | 当前页，默认 1 |
| size | Integer | 否 | 每页条数，默认 10 |

**返回示例**

```json
{
  "returnState": "1",
  "code": "1",
  "msg": "success",
  "data": {
    "records": [
      {
        "id": 1001,
        "patientId": 123,
        "studioId": 5,
        "title": "健康管理计划核心模板",
        "status": "DRAFT",
        "confirmation": "PENDING",
        "note": "本计划为草稿",
        "recentTrend": "近30天血压晨峰值偏高",
        "createTime": "2026-10-28 10:00:00"
      }
    ],
    "total": 1,
    "current": 1,
    "size": 10
  }
}
```

> 列表仅返回主表摘要字段（不含子表与 JSON 列），需完整详情请调用 4.5.3。

#### 4.5.5 查询患者最新一条计划

- **路径**：`GET /openapi/patient/healthPlan/latest`

**请求参数**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| patientId | Integer | 是 | 患者 ID |

**返回示例**：`data` 结构同 4.5.3（结构化详情）；该患者无计划时返回 `returnState=0`、`msg=计划不存在`。

---

## 5. 接入清单

1. 向服务端提交应用信息，获取 **AppId**
2. 生成 RSA 2048 密钥对，将**公钥**（Base64 X.509 单行）安全提交给服务端
3. 客户端妥善保管**私钥**（Base64 PKCS#8 单行）
4. 每次请求按第 2 节规则生成签名并携带 3 个 Header
5. 联调环境验证：签名通过 → 200；签名错误 → 401

## 6. 注意事项

- 时间戳使用**毫秒**，且客户端需保证时钟同步（±5 分钟内）
- 业务参数不参与签名，仅 timestamp 参与
- 患者 VIP 到期时接口不返回业务数据
- 私钥一旦泄露请立即联系服务端更换密钥对
