# 管理路径生成任务输出契约

> 版本：1.0.0  
> 面向：第三方 AiAgent  
> 编码：UTF-8  
> 用途：约束第三方 AiAgent 生成管理路径时的输出结构、字段含义与枚举取值，生成结果需可被后端 `OohSchemePlanServiceImpl` 直接解析入库。

---

## 1. 文档说明

- JSON 中不得出现注释、尾逗号、`NaN`、`undefined` 等非标准内容。
- 字段名区分大小写，必须与契约完全一致。
- 字符串字段不允许为 `null`；无内容时使用空字符串。
- 数组顺序即执行顺序，后端会按数组下标重新赋值 `schemeStageNo` 和 `stageItemNo`。

---

## 2. 输出结构

```text
roadMap: Stage[]                       // 根节点唯一字段，至少 1 个阶段
└── Stage
    ├── schemeStageNo      阶段序号
    ├── stageSendTime      阶段开始时间偏移量
    ├── stageSendTimeUnit  阶段开始时间单位
    └── list: Item[]       阶段内项目列表，至少 1 项
```

```json
{
  "roadMap": [
    {
      "schemeStageNo": 1,
      "stageSendTime": 1,
      "stageSendTimeUnit": 1,
      "list": [
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "提醒内容",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": false,
          "isCheck": false,
          "itemSendTime": "08:00:00"
        }
      ]
    }
  ]
}
```

---

## 3. 字段说明

### 3.1 阶段级字段

| 字段 | 类型 | 必填 | 含义 | 规则 / 示例 |
|---|---|---|---|---|
| `schemeStageNo` | integer | 是 | 阶段序号，决定阶段展示与执行顺序 | 从 1 开始连续递增，不可重复、不可跳号；数组顺序必须与序号顺序一致 |
| `stageSendTime` | integer | 是 | 阶段开始时间偏移量，相对方案基准时间（患者入组日/方案开始日）的偏移数值 | 正整数；与 `stageSendTimeUnit` 组合使用。示例：`2 + 1(天)` 表示方案开始后第 2 天进入本阶段 |
| `stageSendTimeUnit` | integer | 是 | `stageSendTime` 的时间单位 | 枚举见 4.3，示例 `1` |
| `list` | array\<Item\> | 是 | 本阶段需要发送的提醒、任务、量表等全部项目 | 至少 1 项；建议按 `itemSendTime` 升序排列 |

### 3.2 项目公共字段

| 字段 | 类型 | 必填条件 | 含义 | 规则 / 示例 |
|---|---|---|---|---|
| `itemType` | integer | 总是必填 | 项目类型，决定字段集合 | 枚举见 4.1 |
| `itemTypeName` | string | 总是必填 | 项目类型中文名称 | 必须与 `itemType` 一一对应，见 4.1 |
| `itemSendTime` | string | 总是必填 | 项目在阶段当天的发送时刻 | 24 小时制 `HH:mm:ss`，如 `08:00:00`、`20:00:00` |
| `itemContent` | string | 总是必填 | 项目主体内容 | 量表：量表名称；提醒/任务：具体指导文案；消息：消息正文；不可为空字符串 |
| `itemId` | integer | `itemType` 为 0 或 1 | 量表 ID 或随访表单（CRF）ID | 必须大于 0；`itemType` 为 2、3、7 时不输出该字段 |
| `itemTitle` | string | `itemType` 为 2 或 7 时必填；为 3 时必填 | 提醒业务子类型码；任务沿用提醒类型码；消息时为消息标题文本 | 提醒/任务枚举见 4.4，通常使用 `"4"`（自定义提醒）；消息填标题文本 |
| `allEditL` | integer | `itemType` 为 0 时必填；为 1 时可选 | 量表/表单是否要求患者全部填写 | 枚举见 4.5，示例 `1` |
| `showType` | integer | `itemType` 为 0 时必填 | 量表在患者移动端的展示与作答方式 | 枚举见 4.6，示例 `1` |
| `jobType` | integer | `itemType` 为 2 或 7 时必填；为 3 时可选，默认 0 | 任务/记录类型，0 表示无需记录 | 枚举见 4.7；`jobType > 0` 时后端会强制 `needFeedback = true` |
| `jobName` | string | 否 | 任务的具体动作名称 | 建议与运动库 `sport_name` 完全一致，如 `踝泵运动`、`上肢功能锻炼`、`步行`；无关联动作时填 `""` |
| `needFeedback` | boolean | `itemType` 为 2 或 7 时必填；为 3 时可选，默认 false | 患者完成后是否需要回填反馈数据 | 必须与 `jobType` 一致：`jobType > 0` 为 `true`，`jobType = 0` 为 `false`；后端会以 `jobType > 0` 重新计算 |
| `needData` | number | `itemType` 为 2 或 7 时必填；为 3 时可选，默认 0 | 任务要求完成的数量或目标值 | `jobType > 0` 时必须大于 0；`jobType = 0` 时必须为 0；业务单位随 `jobType` 变化 |
| `isMust` | boolean | `itemType` 为 2 或 7 时必填；为 3 时可选，默认 false | 是否关键任务 | `true` 关键任务，`false` 非关键任务 |
| `isCheck` | boolean | `itemType` 为 2 或 7 时必填；为 3 时可选，默认 false | 是否检查检验类型 | `true` 检查检验类，`false` 普通项目 |

### 3.3 各 itemType 字段矩阵

> `必填` = 必须输出；`可选` = 可省略或按默认值；`—` = 不应输出。

| 字段 | 量表 (0) | 随访表单 (1) | 提醒 (2) | 消息 (3) | 任务 (7) |
|---|---|---|---|---|---|
| `itemType` | 必填 | 必填 | 必填 | 必填 | 必填 |
| `itemTypeName` | 必填 | 必填 | 必填 | 必填 | 必填 |
| `itemId` | 必填 | 必填 | — | — | — |
| `itemTitle` | — | — | 必填 | 必填（标题文本） | 必填 |
| `itemContent` | 必填 | 必填 | 必填 | 必填 | 必填 |
| `itemSendTime` | 必填 | 必填 | 必填 | 必填 | 必填 |
| `allEditL` | 必填 | 可选 | — | — | — |
| `showType` | 必填 | — | — | — | — |
| `jobType` | — | — | 必填 | 可选（默认 0） | 必填 |
| `jobName` | — | — | 可选 | 可选 | 可选 |
| `needFeedback` | — | — | 必填 | 可选（默认 false） | 必填 |
| `needData` | — | — | 必填 | 可选（默认 0） | 必填 |
| `isMust` | — | — | 必填 | 可选（默认 false） | 必填 |
| `isCheck` | — | — | 必填 | 可选（默认 false） | 必填 |

---

## 4. 枚举字典

### 4.1 `itemType` / `itemTypeName`

| `itemType` | `itemTypeName` | 说明 |
|---|---|---|
| 0 | 评估量表 | 关联量表库中的量表，需携带 `itemId`、`allEditL`、`showType` |
| 1 | 随访表单 | CRF 随访表单，需携带表单 `itemId` |
| 2 | 提醒 | 纯提醒或健康宣教，通常 `jobType = 0` |
| 3 | 消息 | 站内消息，`itemTitle` 为消息标题 |
| 7 | 任务 | 需要患者执行或记录的任务，携带 `jobType`、`needData` 等字段 |

### 4.2 `itemTitle`（提醒/任务类型码）

| 值 | 含义 |
|---|---|
| `"1"` | 检验检查 |
| `"2"` | 入院提醒 |
| `"3"` | 复诊提醒 |
| `"4"` | 自定义提醒 |

### 4.3 `stageSendTimeUnit`

| 值 | 含义 |
|---|---|
| 1 | 天 |
| 2 | 周 |
| 3 | 月 |
| 4 | 年 |

### 4.4 `allEditL`

| 值 | 含义 |
|---|---|
| 1 | 全部必填 |
| 0 | 选填 |

### 4.5 `showType`

| 值 | 含义 | 说明 |
|---|---|---|
| 1 | 平铺展示 | 所有题目在同一页面展示 |
| 2 | 逐个询问 | 按题目逐题展示与作答 |

### 4.6 `isMust` / `isCheck` / `needFeedback`

| 字段 | 值 | 含义 |
|---|---|---|
| `isMust` | `true` / `false` | 关键任务 / 非关键任务 |
| `isCheck` | `true` / `false` | 检查检验类 / 普通项目 |
| `needFeedback` | `true` / `false` | 需要患者反馈 / 不需要反馈（仅 `jobType > 0` 时可为 `true`） |

### 4.7 `jobType`

| 值 | 含义 | 说明 |
|---|---|---|
| 0 | 无需记录 | 无量化数据采集的提醒或动作任务；必须搭配 `needFeedback = false`、`needData = 0` |
| 11 | 记录步数 | 采集步数，`needData` 为步数目标，如 `1000` |
| 13 | 记录消耗卡路里 | 记录卡路里消耗，`needData` 为填报的目标值 |
| 18 | 即时血糖 | 采集即时血糖（主动指尖血糖） |
| 19 | 糖化血红蛋白 | 记录糖化血红蛋白指标 |
| 20 | 记录体重 | 记录体重数据 |

---

## 5. 校验规则

1. 根节点必须是对象，且包含非空数组 `roadMap`。
2. 每个阶段必须包含 `schemeStageNo`、`stageSendTime`、`stageSendTimeUnit`、`list` 四个字段。
3. `schemeStageNo` 必须从 1 开始连续递增，且与数组位置一致。
4. `stageSendTime` 必须大于 0，`stageSendTimeUnit` 必须属于 `{1, 2, 3, 4}`。
5. 每个阶段的 `list` 至少包含 1 个项目。
6. `itemTypeName` 必须与 `itemType` 严格对应，不允许自由填写。
7. `itemSendTime` 必须匹配 `^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$`。
8. `itemType = 0` 时：`itemId > 0`，`allEditL ∈ {0, 1}`，`showType ∈ {1, 2}`，且不得输出任务类字段。
9. `itemType = 1` 时：`itemId > 0`，`itemContent` 为表单名称。
10. `itemType = 2` 或 `7` 时：`itemTitle ∈ {"1", "2", "3", "4"}`，`jobType` 必须属于 `jobType` 枚举。
11. `itemType = 2` 或 `7` 时：`needFeedback` 必须等于 `jobType > 0` 的结果，否则后端会强制覆盖。
12. `jobType > 0` 时 `needData` 必须大于 0；`jobType = 0` 时 `needData` 必须为 0。
13. `jobName` 在有关联运动动作时必须与运动库名称完全一致，否则无法自动补充图片和视频。
14. 禁止输出契约未定义的额外字段，避免后端解析歧义。

---

## 6. 样例归一化说明

| 原样例情况 | 归一化处理 | 原因 |
|---|---|---|
| `jobType = 23`，出现在“踝泵运动”“上肢功能锻炼”共 3 处 | 改为 `jobType = 0`，同时 `needFeedback = false`、`needData = 0`，保留 `jobName` | 23 不在允许的 `jobType` 枚举内 |
| 量表 180 的 `allEditL = 2` | 改为 `allEditL = 0`（选填） | 契约采用 `1 = 全部必填`、`0 = 选填` |
| 提醒和任务的 `itemTitle` 均为 `"4"` | 保持不变 | 按“自定义提醒”类型码保留 |

补充说明：

- 若业务要求运动类任务也支持反馈或数据记录，需先在 `jobType` 枚举中新增运动类取值，否则只能作为无需记录的普通任务生成。
- 后端解析时会将 `needFeedback` 重新计算为 `jobType > 0`，因此 `jobType = 0` 的项目即使传 `true` 也会被置为 `false`。

---

## 7. 完整样例

```json
{
  "roadMap": [
    {
      "schemeStageNo": 1,
      "stageSendTime": 1,
      "stageSendTimeUnit": 1,
      "list": [
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "您目前处于术后恢复关键期，若出现突发胸痛、气促、单侧下肢肿痛或高热寒战，请立即前往医院急诊或联系乳腺外科，切勿自行在家观察等待。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "08:00:00"
        },
        {
          "itemType": 7,
          "itemTypeName": "任务",
          "itemTitle": "4",
          "itemContent": "进行踝泵运动以预防深静脉血栓，每组20次，每小时休息间隙进行1组。",
          "jobType": 0,
          "jobName": "踝泵运动",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "09:00:00"
        },
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "饮食指导：高蛋白易消化饮食，如鸡蛋羹、鱼肉、瘦肉粥。避免生冷辛辣，多饮水促进代谢。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": false,
          "isCheck": false,
          "itemSendTime": "12:00:00"
        },
        {
          "itemType": 7,
          "itemTypeName": "任务",
          "itemTitle": "4",
          "itemContent": "测量并记录当前体重，用于后续对比恢复情况。",
          "jobType": 20,
          "jobName": "记录体重",
          "needFeedback": true,
          "needData": 1,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "14:00:00"
        },
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "生活作息：保证充足睡眠，午休30分钟。保持室内通风，避免受凉感冒。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": false,
          "isCheck": false,
          "itemSendTime": "15:00:00"
        },
        {
          "itemType": 0,
          "itemTypeName": "量表评估",
          "itemId": 116,
          "itemContent": "癌因性疲乏调查量表（Piper疲乏量表）",
          "allEditL": 1,
          "showType": 2,
          "itemSendTime": "20:00:00"
        }
      ]
    },
    {
      "schemeStageNo": 2,
      "stageSendTime": 2,
      "stageSendTimeUnit": 1,
      "list": [
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "复查提醒：请确认是否已预约术后首次门诊复查，重点关注伤口愈合情况及病理报告解读。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": true,
          "itemSendTime": "08:00:00"
        },
        {
          "itemType": 7,
          "itemTypeName": "任务",
          "itemTitle": "4",
          "itemContent": "进行上肢爬墙练习或弹力带拉伸，增强肩关节活动度，防止粘连。注意动作轻柔，避免牵拉痛。",
          "jobType": 0,
          "jobName": "上肢功能锻炼",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "10:00:00"
        },
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "用药提醒：请按时服用医生开具的止痛药或抗凝药（如有）。若无特殊医嘱，暂不需额外补充保健品。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "12:00:00"
        },
        {
          "itemType": 7,
          "itemTypeName": "任务",
          "itemTitle": "4",
          "itemContent": "在家人陪同下进行室内短距离步行，速度缓慢，以不感到疲劳为宜。",
          "jobType": 11,
          "jobName": "步行",
          "needFeedback": true,
          "needData": 1000,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "15:00:00"
        },
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "饮食指导：增加新鲜蔬果摄入，补充维生素C促进伤口愈合。继续维持优质蛋白摄入。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": false,
          "isCheck": false,
          "itemSendTime": "18:00:00"
        },
        {
          "itemType": 0,
          "itemTypeName": "量表评估",
          "itemId": 180,
          "itemContent": "乳腺癌专用生活质量模块量表",
          "allEditL": 0,
          "showType": 1,
          "itemSendTime": "20:00:00"
        }
      ]
    },
    {
      "schemeStageNo": 3,
      "stageSendTime": 3,
      "stageSendTimeUnit": 1,
      "list": [
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "健康监测：自测体温，若超过38.3℃伴寒战或伤口红肿渗液增多，需立即就医排查感染。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": true,
          "itemSendTime": "08:00:00"
        },
        {
          "itemType": 7,
          "itemTypeName": "任务",
          "itemTitle": "4",
          "itemContent": "继续进行上肢功能锻炼，尝试增加活动幅度，但仍需控制在不引起剧痛的范围内。",
          "jobType": 0,
          "jobName": "上肢功能锻炼",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "09:30:00"
        },
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "生活作息：鼓励适当晒太阳（避开伤口部位），调节情绪，家属多给予陪伴和支持。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": false,
          "isCheck": false,
          "itemSendTime": "11:00:00"
        },
        {
          "itemType": 7,
          "itemTypeName": "任务",
          "itemTitle": "4",
          "itemContent": "记录今日消耗的总卡路里，通过APP或食物日记估算，帮助管理体重。",
          "jobType": 13,
          "jobName": "消耗卡路里",
          "needFeedback": true,
          "needData": 1,
          "isMust": false,
          "isCheck": false,
          "itemSendTime": "14:00:00"
        },
        {
          "itemType": 2,
          "itemTypeName": "提醒",
          "itemTitle": "4",
          "itemContent": "复查提醒：整理好这三天的症状记录、体温数据和运动感受，以便下次复诊时向医生汇报。",
          "jobType": 0,
          "jobName": "",
          "needFeedback": false,
          "needData": 0,
          "isMust": true,
          "isCheck": false,
          "itemSendTime": "16:00:00"
        },
        {
          "itemType": 0,
          "itemTypeName": "量表评估",
          "itemId": 174,
          "itemContent": "简版药物依从性报告量表",
          "allEditL": 1,
          "showType": 2,
          "itemSendTime": "20:00:00"
        }
      ]
    }
  ]
}
```
