"""
OOH 院外管理开放接口客户端。

签名规则（OpenAPI接口说明文档.md §2，已实测打通）：
- RSA-SHA256：PKCS1v15 + SHA256，仅对毫秒 timestamp 字符串签名，Base64 输出
- 3 个 Header：X-OpenApi-App-Id / X-OpenApi-Timestamp / X-OpenApi-Signature
- 业务参数（patientId 等）不参与签名
- 服务端可能以 HTTP 200 返回错误体，统一按业务 success/code/returnState 判定
"""
from __future__ import annotations

import base64
import logging
import time
from typing import Any, Dict, Optional

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from app.config import OOHConfig, settings

logger = logging.getLogger(__name__)


class OOHError(RuntimeError):
    """OOH 接口业务/传输错误。"""

    def __init__(self, message: str, payload: Any = None):
        super().__init__(message)
        self.payload = payload


class OOHClient:
    def __init__(self, cfg: Optional[OOHConfig] = None):
        self.cfg = cfg or settings.ooh
        if not (self.cfg.base_url and self.cfg.app_id and self.cfg.private_key_base64):
            raise OOHError(
                "OOH 接入凭证未配置完整：请在 config.yaml 的 ooh 段填写 base_url、app_id "
                "和 PKCS#8 私钥（private_key_base64），或通过环境变量 OOH_PRIVATE_KEY 提供私钥"
            )
        try:
            der_bytes = base64.b64decode(self.cfg.private_key_base64)
            self._private_key = serialization.load_der_private_key(der_bytes, password=None)
        except Exception as e:
            raise OOHError(
                "OOH 私钥解析失败：private_key_base64 应为 PKCS#8 DER 编码私钥的 Base64 单行"
                "（非带 -----BEGIN----- 的 PEM 文本），可用 "
                "`openssl pkcs8 -topk8 -nocrypt -in 私钥.pem -outform DER | base64 -w 0` 转换"
            ) from e

    # ---------------------------------------------------------- 签名
    def _signed_headers(self) -> Dict[str, str]:
        ts = str(int(time.time() * 1000))
        signature = base64.b64encode(
            self._private_key.sign(ts.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        ).decode("utf-8")
        return {
            "X-OpenApi-App-Id": self.cfg.app_id,
            "X-OpenApi-Timestamp": ts,
            "X-OpenApi-Signature": signature,
        }

    # ---------------------------------------------------------- 基础请求
    def _request(
        self,
        method: str,
        endpoint_name: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: int = 30,
    ) -> Any:
        url = self.cfg.endpoint_url(endpoint_name)
        headers = self._signed_headers()
        logger.info("OOH %s %s params=%s", method, endpoint_name, params)
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.request(
                    method, url, params=params, json=json_body, headers=headers
                )
        except httpx.HTTPError as e:
            raise OOHError("OOH 传输失败") from e

        if resp.status_code == 401:
            raise OOHError("OOH 签名校验失败(401)")
        if resp.status_code >= 400:
            raise OOHError(f"OOH HTTP {resp.status_code}")

        try:
            body = resp.json()
        except ValueError as e:
            raise OOHError("OOH 响应非 JSON") from e

        if not self._is_business_success(body):
            raise OOHError("OOH 业务失败", body)
        return body.get("data")

    @staticmethod
    def _is_business_success(body: Dict[str, Any]) -> bool:
        # 两套成功口径：数据接口 success=true / code="200"；计划接口 returnState="1" / code="1"
        if body.get("success") is True:
            return True
        if str(body.get("code")) == "200":
            return True
        if str(body.get("returnState")) == "1" or str(body.get("code")) == "1":
            return True
        return False

    # ---------------------------------------------------------- 患者数据（4 类 GET）
    def get_device_data(self, patient_id: int, start_date: Optional[str] = None,
                        end_date: Optional[str] = None) -> list:
        """4.1 智能设备数据（手环/戒指等）。"""
        params: Dict[str, Any] = {"patientId": patient_id}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        return self._request("GET", "device_data", params=params) or []

    def get_survey_results(self, patient_id: int, studio_id: Optional[int] = None) -> dict:
        """4.2 已填写量表结果（按分类 ID 分组的 Map）。"""
        params: Dict[str, Any] = {"patientId": patient_id}
        if studio_id:
            params["studioId"] = studio_id
        return self._request("GET", "survey", params=params) or {}

    def get_task_completion(self, patient_id: int) -> list:
        """4.3 管理路径任务节点完成情况（按方案分组）。"""
        return self._request("GET", "task_completion", params={"patientId": patient_id}) or []

    def get_diagnosis_data(self, patient_id: int, batch_no: Optional[str] = None,
                           filter_empty: bool = True) -> list:
        """4.4 所有诊次信息。"""
        params: Dict[str, Any] = {"patientId": patient_id, "filterEmpty": filter_empty}
        if batch_no:
            params["batchNo"] = batch_no
        return self._request("GET", "diagnosis", params=params) or []

    def fetch_patient_snapshot(self, patient_id: int) -> Dict[str, Any]:
        """一次性拉齐 4 类患者数据，供 LLM 结构化。单类失败不阻断整体。"""
        snapshot: Dict[str, Any] = {
            "patientId": patient_id,
            "fetchStatus": {},
            "fetchErrors": {},
        }
        for key, fn in (
            ("deviceData", self.get_device_data),
            ("surveyResults", self.get_survey_results),
            ("taskCompletion", self.get_task_completion),
            ("diagnosisData", self.get_diagnosis_data),
        ):
            try:
                data = fn(patient_id)
                snapshot[key] = data
                snapshot["fetchStatus"][key] = "empty" if not data else "ok"
            except OOHError as e:
                logger.warning("拉取 %s 失败: %s", key, type(e).__name__)
                snapshot[key] = {} if key == "surveyResults" else []
                snapshot["fetchStatus"][key] = "error"
                snapshot["fetchErrors"][key] = type(e).__name__
        return snapshot

    # ---------------------------------------------------------- 健康管理计划
    def save_plan(self, patient_id: int, plan_content: Dict[str, Any]) -> Optional[int]:
        """4.5.1 新增计划，返回 OOH 计划主键 ID。"""
        data = self._request(
            "POST", "plan_save",
            json_body={"patientId": patient_id, "planContent": plan_content},
            timeout=60,
        )
        return data if isinstance(data, int) else None

    def update_plan(self, plan_id: int, plan_content: Dict[str, Any]) -> None:
        """4.5.2 整单修改。"""
        self._request(
            "POST", "plan_update",
            json_body={"id": plan_id, "planContent": plan_content},
            timeout=60,
        )

    def get_latest_plan(self, patient_id: int) -> Optional[Dict[str, Any]]:
        """4.5.5 最新一条计划；无计划时服务端 returnState=0，返回 None。"""
        try:
            return self._request(
                "GET", "plan_latest", params={"patientId": patient_id}
            )
        except OOHError as e:
            logger.info("患者 %s 暂无 OOH 计划: %s", patient_id, e)
            return None
