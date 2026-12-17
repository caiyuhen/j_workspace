# 医疗大模型 API 文档

本文档基于当前运行代码整理，和 `src/api/main.py`、`src/api/routes.py`、`src/api/document_qa.py` 保持一致。

## 基础信息

- Base URL: `http://192.168.0.214:8802`
- 应用标题: `Medical AI Orchestrator`
- 路由来源:
  - 主业务路由: `src/api/routes.py`
  - 文档问答路由: `src/api/document_qa.py`

## 当前已注册接口

### 主业务接口

- `GET /health`
- `POST /upload_material`
- `GET /index/status/{job_id}`
- `GET /index/status?job_id=...`
- `POST /chat`
- `POST /qa`
- `POST /triage`
- `POST /write`
- `POST /clinical`
- `POST /clinical_trial`
- `POST /management_plan`
- `POST /evaluate`
- `POST /generate_integrated`
- `POST /v1/chat/completions`

### 文档问答接口

- `POST /doc_qa/upload`
- `POST /doc_qa/ask`

### 大模型推理服务接口（Port 9013，`deploy_vl.py`）

- `POST /generate`
- `GET /health`

> 以上合计 18 个可调用业务接口。另外每个 FastAPI 应用自带框架级文档页 `/docs`、`/redoc`、`/openapi.json`（如 `http://192.168.0.214:8802/docs`）。

---

## 通用请求模型

### 适用接口

以下接口使用统一的 `ChatRequest` 请求模型，支持 JSON 和 `multipart/form-data` 两种方式：

- `/chat`
- `/qa`
- `/triage`
- `/write`
- `/clinical`
- `/clinical_trial`
- `/management_plan`

### JSON 请求字段

- `prompt` string，必填
- `session_id` string，可选
- `file_paths` string[]，可选
- `image_path` string，可选，兼容保留
- `use_rag` bool，默认 `true`
- `top_k` int，默认 `5`
- `scene` string，默认 `general`
- `retrieval_methods` string[]，可选
- `rag_sources` string[]，可选
- `score_threshold` number，可选
- `history` object[]，可选
- `temperature` number，默认 `0.7`
- `top_p` number，默认 `0.9`
- `repetition_penalty` number，默认 `1.1`
- `max_new_tokens` int，默认 `2046`
- `use_adapter` bool，默认 `true`
- `return_rag_info` bool，默认 `true`
- `request_id` string，可选

### `multipart/form-data` 表单字段

服务端会从表单中读取以下字段：

- `prompt`
- `use_rag`
- `use_adapter`
- `temperature`
- `top_p`
- `repetition_penalty`
- `max_new_tokens`
- `session_id`
- `request_id`
- `retrieval_methods`
- `rag_sources`
- `files`，可重复
- `type`，可选，用于覆盖上传文件 `content_type`

兼容保留但当前不会被核心解析逻辑主动消费的字段：

- `is_json`
- `use_rule_engine`

### 通用响应模型

统一返回 `ChatResponse`，核心字段如下：

- `response`
- `session_id`
- `reply`
- `stage`
- `analysis`
- `recommendation`
- `markdown_report`
- `retrieved_knowledge`
- `pubmed_query`
- `milvus_knowledge`
- `rag_meta`

说明：

- 闲聊短问句可能直接命中本地快速回复，`rag_meta.fallback_reason` 会返回 `fast_local_reply`
- 当 `return_rag_info=false` 时，`retrieved_knowledge` 可能为 `null`

---

## 1. 素材上传接口

用于统一上传文档和影像素材，并可选择异步索引到向量库。

- Endpoint: `POST /upload_material`
- Content-Type: `multipart/form-data`

### 请求字段

- `files` 文件，可重复
- `file` 单文件，兼容保留
- `type` string，可选
- `kb_namespace` string，默认 `materials`
- `auto_index` bool，默认 `true`
- `chunk_size` int，默认 `500`
- `chunk_overlap` int，默认 `50`
- `tags` string，可选

### 当前行为

- 文件上传成功后立即返回
- 若 `auto_index=true`，服务端异步创建索引任务
- 返回值中包含 `index_job_id` 和 `index_status_url`

### 响应示例

```json
{
  "request_id": "565f98b4-8ba8-472a-9ab0-8896a8d8c48d",
  "kb_namespace": "materials",
  "type": null,
  "file_path": "/home/user/large _model/data/user_uploads/materials/74e47093aa8f400e8371726829cb4a7e_test_material.txt",
  "file_paths": [
    "/home/user/large _model/data/user_uploads/materials/74e47093aa8f400e8371726829cb4a7e_test_material.txt"
  ],
  "files": [
    {
      "file_id": "74e47093aa8f400e8371726829cb4a7e_test_material.txt",
      "file_name": "test_material.txt",
      "file_path": "/home/user/large _model/data/user_uploads/materials/74e47093aa8f400e8371726829cb4a7e_test_material.txt",
      "file_size": 108,
      "content_type": "text/plain",
      "kb_namespace": "materials",
      "index_status": "queued",
      "chunks_count": 0,
      "rag_ready": false,
      "index_error": null
    }
  ],
  "index_job_id": "7d75bb4be14941f1ba97410a2aca26bb",
  "index_status_url": "/index/status/7d75bb4be14941f1ba97410a2aca26bb"
}
```

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/upload_material" \
  -F "file=@./patient.txt" \
  -F "kb_namespace=materials" \
  -F "auto_index=true" \
  -F "chunk_size=500" \
  -F "chunk_overlap=50"
```

---

## 2. 索引状态查询接口

用于查询 `/upload_material` 创建的后台索引任务状态。

### 路径形式

- `GET /index/status/{job_id}`
- `GET /index/status?job_id=...`

### 响应示例

```json
{
  "status": "completed",
  "request_id": "565f98b4-8ba8-472a-9ab0-8896a8d8c48d",
  "created_at": "2026-07-13T02:26:41",
  "kb_namespace": "materials",
  "type": null,
  "chunk_size": 200,
  "chunk_overlap": 20,
  "tags": null,
  "files": [
    {
      "file_id": "74e47093aa8f400e8371726829cb4a7e_test_material.txt",
      "file_name": "test_material.txt",
      "file_path": "/home/user/large _model/data/user_uploads/materials/74e47093aa8f400e8371726829cb4a7e_test_material.txt",
      "file_size": 108,
      "content_type": "text/plain",
      "kb_namespace": "materials",
      "index_status": "completed",
      "chunks_count": 1,
      "rag_ready": true,
      "index_error": null,
      "timings": {
        "extract_ms": 0,
        "split_ms": 0,
        "ingest_ms": 3551,
        "total_ms": 3551
      }
    }
  ],
  "progress": {
    "total": 1,
    "completed": 1,
    "failed": 0
  },
  "job_id": "7d75bb4be14941f1ba97410a2aca26bb",
  "updated_at": "2026-07-13T02:26:45",
  "started_at": "2026-07-13T02:26:41",
  "completed_at": "2026-07-13T02:26:45",
  "elapsed_ms": 3552
}
```

### curl 示例

```bash
# 路径参数写法
curl "http://192.168.0.214:8802/index/status/7d75bb4be14941f1ba97410a2aca26bb"

# 等价写法（query 参数）
curl "http://192.168.0.214:8802/index/status?job_id=7d75bb4be14941f1ba97410a2aca26bb"
```

---

## 3. 通用对话接口

- `POST /chat`

### JSON 示例

```json
{
  "prompt": "请解释乳腺癌 HER2 阳性的临床意义",
  "use_rag": true,
  "use_adapter": true,
  "retrieval_methods": ["milvus", "pubmed"],
  "return_rag_info": true
}
```

### curl 示例（JSON）

```bash
curl -X POST "http://192.168.0.214:8802/chat" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "请解释乳腺癌 HER2 阳性的临床意义",
    "use_rag": true,
    "use_adapter": true,
    "retrieval_methods": ["milvus", "pubmed"],
    "return_rag_info": true
  }'
```

### 表单示例

```bash
curl -X POST "http://192.168.0.214:8802/chat" \
  -F "prompt=请阅读附件并总结要点" \
  -F "use_rag=true" \
  -F "use_adapter=true" \
  -F "temperature=0.7" \
  -F "max_new_tokens=512" \
  -F "type=text/plain" \
  -F "files=@./patient.txt;filename=content.txt;type=text/plain"
```

### 响应说明

- 常规情况下返回 `response + session_id + retrieved_knowledge + rag_meta`
- 命中闲聊快速路径时，`rag_meta.rag_used=false`

---

## 4. 问答别名接口

- `POST /qa`

说明：

- 请求和响应结构与 `/chat` 一致
- 仅系统提示词不同，适合通用问答场景

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/qa" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "什么是 HER2 阳性？", "use_rag": true}'
```

---

## 5. 分诊接口

- `POST /triage`

说明：

- 使用五步问诊状态机
- 支持多轮会话，依赖 `session_id`
- `recommendation` 字段会返回结构化分诊结果

### JSON 示例

```json
{
  "prompt": "我胸口发闷三天了，还有点恶心",
  "session_id": "optional-session-id",
  "use_rag": true
}
```

### curl 示例（JSON）

```bash
curl -X POST "http://192.168.0.214:8802/triage" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "我胸口发闷三天了，还有点恶心", "session_id": "demo-001", "use_rag": true}'
```

### curl 示例（multipart，附影像）

```bash
curl -X POST "http://192.168.0.214:8802/triage" \
  -F "prompt=请结合影像判断病情并给出分诊建议" \
  -F "session_id=demo-001" \
  -F "use_rag=true" \
  -F "files=@./data/images/1_0.dcm"
```

---

## 6. 医学写作接口

- `POST /write`

说明：

- 请求结构与 `/chat` 一致
- 适合病历摘要、科普内容、结构化写作

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/write" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "请根据以下要点写一份乳腺癌术后随访病历摘要：……", "use_rag": false}'
```

---

## 7. 临床建议接口

- `POST /clinical`

说明：

- 请求结构与 `/chat` 一致
- 适合诊疗建议、用药建议、风险提示生成

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/clinical" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "HER2 阳性乳腺癌术后辅助治疗方案建议", "use_rag": true, "retrieval_methods": ["milvus", "clinicaltrials"]}'
```

---

## 8. 临床试验设计接口

- `POST /clinical_trial`

说明：

- 请求结构与 `/chat` 一致
- 适合 RCT/RWE 方案设计、样本量建议、统计方案生成

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/clinical_trial" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "请设计一项评估 XX 药物治疗晚期胃癌的随机对照试验方案", "use_rag": true}'
```

---

## 9. 个案管理接口

- `POST /management_plan`

说明：

- 请求结构与 `/chat` 一致
- 结合规则引擎与 RAG
- 返回内容中常包含结构化管理建议

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/management_plan" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "患者乳腺癌术后 2 周，请给出康复与随访管理计划", "use_rag": true, "retrieval_methods": ["milvus", "rule_engine"]}'
```

---

## 10. 评估接口

- `POST /evaluate`

### 请求字段

- `content` string，可选
- `prompt` string，可选
- `response` string，可选
- `task_type` string，默认 `general`
- `reference_disease` string，可选
- `use_rag` bool，默认 `true`
- `top_k` int，默认 `5`
- `retrieval_methods` string[]，可选
- `score_schema` object，可选
- `return_evidence` bool，默认 `true`
- `request_id` string，可选

### 当前行为

- 若传入 `response`，直接调用奖励模型评分
- 若未传入 `response`，会先检索证据，再生成评估结果

### curl 示例

```bash
# 直接对已有回答评分
curl -X POST "http://192.168.0.214:8802/evaluate" \
  -H "Content-Type: application/json" \
  -d '{
    "content": "HER2 阳性乳腺癌术后建议曲妥珠单抗联合化疗。",
    "task_type": "clinical",
    "reference_disease": "breast cancer",
    "use_rag": true,
    "return_evidence": true
  }'
```

---

## 11. 集成生成接口

- `POST /generate_integrated`

### 请求字段

- `prompt`
- `max_new_tokens`
- `temperature`
- `top_p`
- `repetition_penalty`
- `use_adapter`
- `use_rag`
- `use_pubmed`
- `retrieval_methods`

### 响应结构

返回值包含：

- `generation`
- `retrieved`
- `evaluation`

该接口偏内部或验证用途，不是当前 UI 主入口。

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/generate_integrated" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "请解释 BRCA1 基因突变的临床意义",
    "use_rag": true,
    "retrieval_methods": ["milvus", "pubmed"],
    "use_adapter": true
  }'
```

---

## 12. OpenAI 兼容代理接口

- `POST /v1/chat/completions`

### 鉴权

- Header: `Authorization: Bearer jd-med-chat-key`
- 也可通过环境变量 `API_KEY` 修改

### 请求字段

- `model`，默认 `JDMedChat2.0`
- `messages`
- `temperature`
- `top_p`
- `max_tokens`
- `use_rag`
- `top_k`
- `scene`
- `retrieval_methods`
- `rag_sources`
- `score_threshold`
- `return_citations`

### 说明

- 服务端会提取最后一条用户消息做检索增强
- 若启用 RAG，会将检索上下文注入转发消息
- 返回结果中可附带 `rag_meta`

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jd-med-chat-key" \
  -d '{
    "model": "JDMedChat2.0",
    "messages": [
      {"role": "user", "content": "乳腺癌术后饮食注意事项有哪些？"}
    ],
    "use_rag": true
  }'
```

---

## 13. 文档问答上传接口

- `POST /doc_qa/upload`

### 请求字段

- `files` 文件，可重复
- `file` 单文件，兼容保留
- `type` string，可选

### 说明

- 上传后立即做切块、向量化和入库
- 与 `/upload_material` 不同，该接口是同步索引
- 默认知识库命名空间为 `document_qa`

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/doc_qa/upload" \
  -F "files=@./report.pdf" \
  -F "type=application/pdf"
```

---

## 14. 文档问答提问接口

- `POST /doc_qa/ask`

### 请求体

```json
{
  "query": "请总结上传文档中的诊断结论",
  "top_k": 3
}
```

### 响应体

```json
{
  "answer": "基于已上传文档，主要诊断结论是……",
  "sources": [
    {
      "filename": "report.pdf",
      "text": "原文片段",
      "score": 0.12
    }
  ]
}
```

### curl 示例

```bash
curl -X POST "http://192.168.0.214:8802/doc_qa/ask" \
  -H "Content-Type: application/json" \
  -d '{"query": "请总结上传文档中的诊断结论", "top_k": 3}'
```

---

## 15. 健康检查接口

- `GET /health`

### 响应示例

```json
{
  "status": "ok",
  "services": {
    "rag": "up",
    "llm": "up"
  }
}
```

### curl 示例

```bash
curl "http://192.168.0.214:8802/health"
```

---

## 16. 大模型推理服务接口（Port 9013）

由 `deploy_vl.py` 提供，供 Orchestrator 内部调用，也可直接用于推理调试。

### 16.1 `POST /generate`

请求体为 JSON：

- `prompt` string，可选（与 `messages` 至少提供其一，否则返回 400）
- `messages` object[]，可选
- `image_path` string，可选
- `max_new_tokens` int，默认 `2046`
- `temperature` number，默认 `0.7`
- `top_p` number，默认 `0.9`
- `repetition_penalty` number，默认 `1.1`
- `use_adapter` bool，默认 `true`
- `use_rag` bool，默认 `false`
- `context` string，可选（上游注入的检索上下文）
- `request_id` string，可选

```bash
curl -X POST "http://192.168.0.214:9013/generate" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "请描述这张胸部CT影像", "image_path": "/path/to/ct.dcm", "max_new_tokens": 512}'
```

### 16.2 `GET /health`

```bash
curl "http://192.168.0.214:9013/health"
```

---

## 说明

- 当前代码中不存在 `/upload_image` 路由，图片和 DICOM 上传已统一归入 `/upload_material` 或 `/doc_qa/upload`
- 若要跨请求复用附件，推荐先调用 `/upload_material`，拿到 `file_path` 后再传给 `/chat` 等接口的 `file_paths`
