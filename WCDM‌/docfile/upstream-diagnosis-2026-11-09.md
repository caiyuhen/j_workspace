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

## 2. 探测结果

| 探测项 | 结果 |
| --- | --- |
| TCP `192.168.0.214:8802` | OPEN |
| TCP `192.168.0.214:9013` | OPEN |
| `GET 8802/health` | 200 `{"status":"ok","services":{"rag":"up","vllm":"up"}}`（浅层健康检查通过） |
| `GET 9013/health` | 200 `{"status":"healthy"}`（浅层健康检查，假健康） |
| `GET 9013/` | 200 `Qwen3-VL-8B (vLLM加速版) running`（进程存活） |
| `GET 9013/ready` | **超时** |
| `GET 9013/openapi.json` | 正常返回。paths：`/health`、`/ready`、`/generate`、`/batch_generate`、`/`；`GenerateRequest` 字段：`prompt`、`messages`、`max_new_tokens`(4096)、`temperature`(0.3)、`top_p`(0.9)、`repetition_penalty`(1.05)、`seed` |
| `POST 8802/chat` | **200**（8.8s，返回有效 `response`，含 RAG 检索结果） |
| `POST 8802/management_plan` | **超时**（>90s；对照项，该接口仍不可用） |

> 说明：`GET 8802/health` 的响应体按已确认口径记录为 `{"rag":"up","vllm":"up"}`。

## 3. 结论

1. **IP 与端口均正确，网络可达**。8802、9013 的 TCP 连接均可建立，非地址/端口配置问题。
2. **浅层健康检查具有误导性**。8802 与 9013 的 `/health` 均返回正常，但 `/health` 不触发真实推理，无法反映可用性。
3. **`/chat` 实测可用，`/management_plan` 仍不可用**。`POST 8802/chat` 8.8s 返回 200 有效内容；`POST 8802/management_plan` 持续超时（>90s）。
4. `Unable to connect to LLM service` 是 **8802 在 `/management_plan` 真实生成请求时**由上游自身返回/超时产生的，不是我方网络或配置错误。
5. **根因判定：上游 `/management_plan` 链路（9013 vLLM 推理侧）卡死**（端口在、进程在、`/health` 正常，但 `/ready` 与真实生成均挂起）。

## 4. 处置

- **我方已改**：`backend/app/adapters/llm/client.py` 的 `generate_plan` / `generate_tasks` 由 `/management_plan` 改为 `/chat`；`/management_plan` 弃用。
- 在约束下（无兜底、无降级），调用失败仍按指数退避重试，重试耗尽后如实抛 `LlmUnavailableError` 并终止、不落库、不同步 OOH。
- **上游侧**：若后续仍需 `/management_plan`，需重启 / 排查 `192.168.0.214:9013` 的 vLLM 服务。
