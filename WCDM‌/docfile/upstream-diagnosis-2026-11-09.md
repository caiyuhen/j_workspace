# 上游推理服务状态诊断记录（2026-11-09）

## 1. 背景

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

## 2. 探测结果

### 2.1 第一轮：连通性与接口对照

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

### 2.2 第二轮：真实计划 prompt + 隔离 RAG

| 探测项 | 结果 |
| --- | --- |
| 计划 prompt（3792 字符，`build_plan_prompt`）→ `POST 8802/chat`，`use_rag=True` | **168.0s** 返回 200，但 body 为错误体：`{"error": "Unable to connect to LLM service", "details": "HTTPConnectionPool(host='llm_service', port=9013): Max retries exceeded with url: /generate (Caused by NewConnectionError ... Connection refused)"}` |
| 同 prompt → `POST 8802/chat`，`use_rag=False` | **24.8s** 返回 200 有效内容；数分钟后复测退化为 **0.2s 错误体**（同样指向 `llm_service:9013`） |
| 端口 / 健康复测：TCP `8802`、`9013` | 均 OPEN |
| `GET 8802/health` | 200 `{"status":"ok","services":{"rag":"up","llm":"up"}}` |
| `GET 9013/health` | 200 `{"status":"healthy"}` |

> 说明：`GET 8802/health` 的响应体按已确认口径记录为 `{"rag":"up","vllm":"up"}`。

### 2.3 上游网关「大模型设置」佐证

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

## 3. 结论

1. **IP 与端口均正确，网络可达**。8802、9013 的 TCP 连接均可建立，非地址/端口配置问题。
2. **浅层健康检查具有误导性**。8802 与 9013 的 `/health` 均返回正常，但 `/health` 不触发真实推理，无法反映可用性。
3. **根因：网关 8802 内部访问其下游 `llm_service:9013` 被拒绝**（`Errno 111 Connection refused`）。对外暴露的 `192.168.0.214:9013` 健康检查正常，但网关使用的是容器网络主机名 `llm_service`，二者链路不同 → **网关与其下游推理容器之间的连接已断**（容器名 / DNS 失效，或容器重启后网关未恢复）。
4. 网关把该下游错误包装成 **HTTP 200 + 错误体** 返回（`response` 字段内嵌 `{"error": ...}`）。我方协议层可识别为可重试失败，但无法从中得到有效计划。
5. **RAG 路径显著更慢**：`use_rag=True` 时网关内部会重试下游，实测 168s 才返回错误体；`use_rag=False` 时可低至 24.8s。这是前端 `ReadTimeout`（`LLM_TIMEOUT=90`）的直接来源。
6. **不是超时配置问题**。即便调大 `LLM_TIMEOUT`，RAG 路径最终拿到的仍是错误体，而非有效计划，因此加大超时无法解决。

## 4. 处置

- **我方已改**：`backend/app/adapters/llm/client.py` 的 `generate_plan` / `generate_tasks` 由 `/management_plan` 改为 `/chat`；`/management_plan` 弃用。
- 在约束下（无兜底、无降级），调用失败仍按指数退避重试，重试耗尽后如实抛 `LlmUnavailableError` 并终止、不落库、不同步 OOH。
- **我方无配置可解**。需**上游侧**排查网关容器内对 `llm_service:9013` 的连通性：确认下游推理容器是否存活、容器名 / DNS 是否有效，必要时重启该容器；并确认 `/management_plan` 是否仍需保留。
- **上游可选补救（来自 2.3 的配置注释）**：给网关容器设 `VITA_BASE_URL=http://192.168.0.214:8802/clinical_trial` 后重启，切回原「维塔」服务，绕过不可达的 `llm_service:9013`。
