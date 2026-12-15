# 医疗大模型 API 文档

本文档基于当前运行代码与实测结果整理，和 `src/api/main.py`、`src/api/routes.py`、`src/api/document_qa.py` 保持一致。

> **文档合并说明（2026-11-12）**：本文件已合并原 `upstream-diagnosis-2026-11-09.md` 的全部内容（见文末「附录 A」），并补充 2026-11-12 全链路接口实测结果（见「第二部分」）。合并后原诊断文件已删除，历史诊断记录在附录 A 中完整保留。

## 基础信息

- Base URL: `http://192.168.0.214:8802`（医疗大模型网关，应用标题 Medical AI Orchestrator）
- 推理服务 Base URL: `http://192.168.0.214:9013`（Qwen3-VL-8B，vLLM Async 加速版，供网关内部调用，也可直接调试）
- 路由来源:
  - 主业务路由: `src/api/routes.py`
  - 文档问答路由: `src/api/document_qa.py`
  - 推理服务: `trainQwen3VL_3.5/deploy_vl_vllm.py`

## 当前已注册接口（2026-11-12 经 openapi.json 实测核对）

### 主业务接口（8802，实测 16 条路由）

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
- `POST /doc_qa/upload`
- `POST /doc_qa/ask`

### 大模型推理服务接口（9013，实测 5 条路由）

- `GET /`（服务标识，返回 `{"message":"Qwen3-VL-8B 部署 API (vLLM Async)","status":"running"}`）
- `POST /generate`
- `POST /batch_generate`
- `GET /health`
- `GET /ready`（就绪探针，含真实引擎探测，区别于浅层 `/health`）

> 每个 FastAPI 应用自带框架级文档页 `/docs`、`/redoc`、`/openapi.json`（如 `http://192.168.0.214:8802/docs`）。

---

# 第一部分：接口规格说明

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
- **下游推理失败时网关可能返回 HTTP 200 + 错误体**（`response`/`error` 字段内嵌 `Unable to connect to LLM service`），调用方不能只判 HTTP 状态码，必须检查响应体是否为错误结构（详见附录 A 结论 4）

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
- **历史状态**：2026-11-09 故障期间该接口超时不可用，WCDM 侧已将计划/任务生成改走 `/chat`；2026-11-12 复测已恢复（7.28s 正常返回），但 WCDM 侧保留 `/chat` 方案，本接口视为备用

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

## 15. 健康检查接口（8802）

- `GET /health`

### 响应示例（2026-11-12 实测）

```json
{
  "status": "ok",
  "services": {
    "rag": "up",
    "llm": "up"
  }
}
```

实测耗时约 0.005s。注意：该接口为**浅层健康检查**，不触发真实推理，服务进程存活但推理链路断裂时仍可能返回 ok（见附录 A 结论 2）。判断真实可用性应结合 9013 `/ready` 或一次最小生成请求。

### curl 示例

```bash
curl "http://192.168.0.214:8802/health"
```

---

## 16. 大模型推理服务接口（Port 9013）

由 `trainQwen3VL_3.5/deploy_vl_vllm.py` 提供，供 Orchestrator 内部调用（compose 网络内服务名 `llm_service:9013`），也可直接用于推理调试。2026-11-10 起由离线 `vllm.LLM.generate`（全局引擎锁、请求串行）改造为 `vllm.AsyncLLMEngine`（continuous batching），HTTP 契约不变。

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

服务端另设有输入预算保护：模型 `max_model_len=65536`，提交引擎前按 tokenizer 计数，超长按尾部保留截断（预留输出 4096 + 保护带 64），超长 prompt 不再触发容器级故障，仅请求级处理。

```bash
curl -X POST "http://192.168.0.214:9013/generate" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "请描述这张胸部CT影像", "image_path": "/path/to/ct.dcm", "max_new_tokens": 512}'
```

### 16.2 `POST /batch_generate`

批量推理接口，请求体为多条生成请求的数组，服务端在同一引擎批次内并发处理。实测 2 条批量请求 1.31s 全部返回。

### 16.3 `GET /health`

浅层健康检查，进程存活即返回：

```bash
curl "http://192.168.0.214:9013/health"
# {"status":"healthy"}
```

### 16.4 `GET /ready`

就绪探针，会触发一次真实引擎探测，能反映模型是否真正可服务。2026-11-12 实测：

```bash
curl "http://192.168.0.214:9013/ready"
# {"status":"ready","probe_seconds":0.04}
```

### 16.5 `GET /`

服务标识：

```bash
curl "http://192.168.0.214:9013/"
# {"message":"Qwen3-VL-8B 部署 API (vLLM Async)","status":"running"}
```

---

## 说明

- 当前代码中不存在 `/upload_image` 路由，图片和 DICOM 上传已统一归入 `/upload_material` 或 `/doc_qa/upload`
- 若要跨请求复用附件，推荐先调用 `/upload_material`，拿到 `file_path` 后再传给 `/chat` 等接口的 `file_paths`

---

# 第二部分：2026-11-12 全链路接口实测台账

## 1. 测试范围与方法

- 测试时间：2026-11-12（Asia/Shanghai）
- 三层链路：medAg 后端（localhost:8765）→ 网关（192.168.0.214:8802）→ vLLM（192.168.0.214:9013）
- 方法：真实 HTTP 请求（curl），记录状态码、端到端耗时与响应体关键字段；medAg 侧接口使用专用测试账号 JWT

## 2. 网关 8802 实测结果

| 接口 | 请求要点 | 结果 | 耗时 |
| --- | --- | --- | --- |
| `GET /health` | 无 | 200，`rag=up, llm=up` | 0.006s |
| `POST /chat` | `use_rag=false`，小 prompt | 200，回复"连接成功" | 0.173s |
| `POST /chat` | `use_rag=true`，retrieval=pubmed | 200 有效回复；**0 检索命中，rag_used=false** | 1.815s |
| `POST /chat` | `use_rag=true`，retrieval=milvus | 200 长回复，RAG 命中 5 条（检索本身仅 33ms，耗时在生成） | **58.656s** |
| `POST /management_plan` | 11-09 故障接口对照 | 200 有效回复（个案管理师角色响应） | 7.278s |

未在本轮直接压测的 8802 接口（`/qa` `/triage` `/write` `/clinical` `/clinical_trial` `/evaluate` `/generate_integrated` `/v1/chat/completions` `/upload_material` `/index/status` `/doc_qa/*`）：路由注册经 openapi.json 确认存在，请求/响应规格见第一部分，未逐一发起业务调用。

## 3. vLLM 9013 实测结果

| 接口 | 结果 | 耗时 |
| --- | --- | --- |
| `GET /` | 200，`Qwen3-VL-8B 部署 API (vLLM Async) running` | 0.001s |
| `GET /health` | 200 `{"status":"healthy"}` | 0.001s |
| `GET /ready` | 200 `{"status":"ready","probe_seconds":0.04}` | 0.047s |
| `GET /openapi.json` | 200，paths=`/ /health /ready /generate /batch_generate` | - |
| `POST /generate` | 200 正常生成 | 0.423s |
| `POST /batch_generate` | 200，2 条批量请求均返回 | 1.309s |

## 4. medAg 后端 8765 实测结果（调用方视角，供链路对照）

| 接口 | 结果 | 耗时 |
| --- | --- | --- |
| `GET /api/v1/health` | 200，`llm.state=up`，后台探针 102 次 0 失败、延迟 64.3ms | 即时 |
| `GET /api/v1/models`（匿名） | 401 `auth_required`，登录门禁生效 | - |
| `GET /api/v1/models/active`（伪造令牌） | 401，无效 JWT 被拒绝 | - |
| `POST /api/v1/auth/register` | 200，测试账号注册成功（uid=20） | - |
| `GET /api/v1/models`（带令牌） | 200，仅 `builtin-vita` 且为激活态 | - |
| `GET /api/v1/models/active` | 200，`active_model_id=builtin-vita` | - |
| `POST /api/v1/settings/test-llm` | 200 success，回复"连接成功"（走容器网络直连 `llm_service:9013`） | 0.161s |
| `POST /api/v1/chat`（非流式） | 200 有效回复 + trace_id | 21.98s |
| `POST /api/v1/chat`（stream=true） | 200，实际返回整包 JSON 而非 SSE（当前实现如此，非故障） | 1.97s |
| `POST /api/v1/literature/search` | 200，PubMed 实检 3367 篇、返回 3 篇（独立 PubMed 通道，与网关 RAG 检索实现不同） | 19.696s |

## 5. 与 2026-11-09 故障的逐项对照

| 11-09 故障点 | 11-09 现象 | 11-12 实测 | 结论 |
| --- | --- | --- | --- |
| 9013 `GET /ready` | 超时 | 0.047s 返回 ready，probe 0.04s | 已恢复 |
| 8802 `POST /management_plan` | >90s 超时 | 7.278s 返回有效回复 | 已恢复 |
| 网关 → `llm_service:9013` | Connection refused（HTTP 200 包错误体） | medAg `test-llm` 0.161s 经容器网络连通成功 | 已恢复 |
| 8802 `POST /chat` RAG 路径 | 168s 返回错误体 | milvus 路径 58.66s 返回**有效**回复 | 功能恢复，耗时仍偏高 |
| 浅层 `/health` 假健康 | 故障期间仍报 ok | 当前报 ok 且与真实状态一致 | 机制局限仍在，需用 `/ready` 佐证 |

恢复的工程背景：2026-11-10 推理服务已改造为 `vllm.AsyncLLMEngine`（continuous batching），消除旧版全局引擎锁导致的请求串行排队；单请求约 0.8s、6 路并发全部 <3.2s，长请求运行期间 `/ready` 探针 0.04–0.1s 不受阻塞。

## 6. 遗留风险与建议

1. **milvus RAG 路径 58.7s 仍偏慢**：检索本身仅 33ms，耗时几乎全部在长文生成，已接近 WCDM 侧 `LLM_TIMEOUT=90s` 阈值，高并发下有超时复发风险。建议长文生成场景显式下发合理的 `max_new_tokens`，并保留重试。
2. **网关侧 pubmed 检索 0 命中**：本轮 `retrieval_methods=["pubmed"]` 返回 `rag_used=false`；而 medAg 文献检索走独立 PubMed 通道数据正常。两者检索实现不同，建议核查网关侧 pubmed 检索源配置/索引可用性。
3. **浅层健康检查不可单独作为可用性依据**：8802 `/health` 与 9013 `/health` 在 11-09 故障期间均误报正常。监控应结合 9013 `/ready`（真实引擎探测）或周期性 1-token 生成探针（medAg 的 LLMHealthProbe 即此机制，60s 间隔）。
4. **错误体伪装成 200**：网关下游失败时返回 HTTP 200 + `{"error": ...}`，调用方必须校验响应体结构，不能只判状态码。
5. **上下文上限**：模型 `max_model_len=65536`，网关侧已做会话历史滚动裁剪（10 轮 / 60000 字符）与引擎侧输入预算截断双重保护，但超长 prompt 仍应在调用方控制。

---

# 附录 A：上游推理服务故障诊断记录（2026-11-09，历史归档）

> 本附录为原 `upstream-diagnosis-2026-11-09.md` 的完整内容，于 2026-11-12 合并入本文档。其中记录的故障**已在 2026-11-12 复测确认全部恢复**，对照结果见第二部分第 5 节；原文结论仅代表 2026-11-09 当时状态。

## A.1 背景

前端「管理计划生成」环节持续失败，SSE 进度显示重连重试后终态报错：

```
大模型不可用 path=/management_plan attempts=4: 大模型返回错误 path=/management_plan:
Unable to connect to LLM service
```

- 我方调用入口：`LLM_BASE_URL=http://192.168.0.214:8802`（网关）
- 网关下游：`192.168.0.214:9013`（Qwen3-VL-8B，vLLM 加速版）
- 我方配置：`LLM_TIMEOUT=90`、`LLM_MAX_RETRIES=3`、`LLM_RETRY_BACKOFF=2.0`（重试耗尽 → `attempts=4`）
- **处置决定**：弃用 `/management_plan`，计划 / 任务生成统一改走 `/chat`。
- 改走 `/chat` 后前端仍出现：`尝试 1：大模型调用失败，正在重连（第 1/3 次重试）：ReadTimeout - timed out`。

## A.2 探测结果

### A.2.1 第一轮：连通性与接口对照

| 探测项 | 结果 |
| --- | --- |
| TCP `192.168.0.214:8802` | OPEN |
| TCP `192.168.0.214:9013` | OPEN |
| `GET 8802/health` | 200 `{"status":"ok","services":{"rag":"up","vllm":"up"}}`（浅层健康检查通过） |
| `GET 9013/health` | 200 `{"status":"healthy"}`（浅层健康检查，假健康） |
| `GET 9013/` | 200 `Qwen3-VL-8B (vLLM加速版) running`（进程存活） |
| `GET 9013/ready` | **超时** |
| `GET 9013/openapi.json` | 正常返回。paths：`/health`、`/ready`、`/generate`、`/batch_generate`、`/`；`GenerateRequest` 字段：`prompt`、`messages`、`max_new_tokens`(4096)、`temperature`(0.3)、`top_p`(0.9)、`repetition_penalty`(1.05)、`seed` |
| `POST 8802/chat`（小 prompt「你好」，`use_rag=True`） | **200**（8.8s，返回有效 `response`，含 RAG 检索结果） |
| `POST 8802/management_plan` | **超时**（>90s；对照项，该接口仍不可用） |

### A.2.2 第二轮：真实计划 prompt + 隔离 RAG

| 探测项 | 结果 |
| --- | --- |
| 计划 prompt（3792 字符，`build_plan_prompt`）→ `POST 8802/chat`，`use_rag=True` | **168.0s** 返回 200，但 body 为错误体：`{"error": "Unable to connect to LLM service", "details": "HTTPConnectionPool(host='llm_service', port=9013): Max retries exceeded with url: /generate (Caused by NewConnectionError ... Connection refused)"}` |
| 同 prompt → `POST 8802/chat`，`use_rag=False` | **24.8s** 返回 200 有效内容；数分钟后复测退化为 **0.2s 错误体**（同样指向 `llm_service:9013`） |
| 端口 / 健康复测：TCP `8802`、`9013` | 均 OPEN |
| `GET 8802/health` | 200 `{"status":"ok","services":{"rag":"up","llm":"up"}}` |
| `GET 9013/health` | 200 `{"status":"healthy"}` |

> 说明：`GET 8802/health` 的响应体按已确认口径记录为 `{"rag":"up","vllm":"up"}`；2026-11-12 实测字段名为 `services.llm`（见第二部分），属上游版本演进。

### A.2.3 上游网关「大模型设置」佐证

上游网关内置模型 `builtin-vita` 的推理出口由环境变量决定：

```python
VITA_MODEL_UID = "builtin-vita"
VITA_PROVIDER = "vita"
# 默认走本机 vLLM 推理服务（compose 网络内的服务名 llm_service，见 docker-compose.yml，
# 由 trainQwen3VL_3.5/deploy_vl_vllm.py 提供 /generate 接口）。
# 如需切回原「维塔」服务，设环境变量 VITA_BASE_URL=http://192.168.0.214:8802/clinical_trial
VITA_BASE_URL = os.getenv("VITA_BASE_URL", "http://llm_service:9013/generate")
VITA_RETRIEVAL_METHODS = ["clinicaltrials", "pubmed", "milvus"]
```

- **印证结论 3**：网关访问的下游确实是 compose 网络服务名 `llm_service:9013`，而非对外暴露的 `192.168.0.214:9013`。
- 该内置模型检索源为 `["clinicaltrials","pubmed","milvus"]` 三源；我方请求仅传 `["milvus"]`（我方 `DEFAULT_RETRIEVAL`）。
- 该配置属上游仓库（`docker-compose.yml` / `trainQwen3VL_3.5`），不在本项目内。

## A.3 结论（2026-11-09 当时）

1. **IP 与端口均正确，网络可达**。8802、9013 的 TCP 连接均可建立，非地址/端口配置问题。
2. **浅层健康检查具有误导性**。8802 与 9013 的 `/health` 均返回正常，但 `/health` 不触发真实推理，无法反映可用性。
3. **根因：网关 8802 内部访问其下游 `llm_service:9013` 被拒绝**（`Errno 111 Connection refused`）。对外暴露的 `192.168.0.214:9013` 健康检查正常，但网关使用的是容器网络主机名 `llm_service`，二者链路不同 → **网关与其下游推理容器之间的连接已断**（容器名 / DNS 失效，或容器重启后网关未恢复）。
4. 网关把该下游错误包装成 **HTTP 200 + 错误体** 返回（`response` 字段内嵌 `{"error": ...}`）。我方协议层可识别为可重试失败，但无法从中得到有效计划。
5. **RAG 路径显著更慢**：`use_rag=True` 时网关内部会重试下游，实测 168s 才返回错误体；`use_rag=False` 时可低至 24.8s。这是前端 `ReadTimeout`（`LLM_TIMEOUT=90`）的直接来源。
6. **不是超时配置问题**。即便调大 `LLM_TIMEOUT`，RAG 路径最终拿到的仍是错误体，而非有效计划，因此加大超时无法解决。

## A.4 处置（2026-11-09 当时）

- **我方已改**：`backend/app/adapters/llm/client.py` 的 `generate_plan` / `generate_tasks` 由 `/management_plan` 改为 `/chat`；`/management_plan` 弃用。
- 在约束下（无兜底、无降级），调用失败仍按指数退避重试，重试耗尽后如实抛 `LlmUnavailableError` 并终止、不落库、不同步 OOH。
- **我方无配置可解**。需**上游侧**排查网关容器内对 `llm_service:9013` 的连通性：确认下游推理容器是否存活、容器名 / DNS 是否有效，必要时重启该容器；并确认 `/management_plan` 是否仍需保留。
- **上游可选补救（来自 A.2.3 的配置注释）**：给网关容器设 `VITA_BASE_URL=http://192.168.0.214:8802/clinical_trial` 后重启，切回原「维塔」服务，绕过不可达的 `llm_service:9013`。

## A.5 后续闭环（2026-11-10 ~ 2026-11-12 补充）

- **2026-11-10**：推理服务改造为 `vllm.AsyncLLMEngine`（continuous batching），消除全局引擎锁串行排队；docker-compose 增加单文件挂载防止容器重建丢失改造；宿主机看门狗 `llm_watchdog.sh` 恢复运行。
- **2026-11-12**：第二部分实测确认 A.3 的三项故障表征全部消失，链路恢复；WCDM 侧保留 `/chat` 调用方案不变，`/management_plan` 作为已恢复的备用接口登记。
