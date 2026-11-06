"""OOH OpenAPI 客户端：统一注入签名头、统一解析返回包络、识别 VIP 过期。"""
from __future__ import annotations

from typing import Any

import httpx

from app.adapters.ooh.signer import OohSigner


class OohApiError(Exception):
    """OOH 业务错误。"""


class OohVipExpiredError(OohApiError):
    """患者 VIP 已过期。"""


class OohClient:
    def __init__(
        self,
        base_url: str,
        signer: OohSigner,
        client: httpx.Client | None = None,
        timeout: int = 30,
    ):
        self.base_url = base_url.rstrip("/")
        self.signer = signer
        self._client = client or httpx.Client(timeout=timeout)

    # ---------- 内部 ----------
    def _request(
        self, method: str, path: str, params: dict | None = None, json: dict | None = None
    ) -> Any:
        headers = self.signer.headers()
        resp = self._client.request(
            method, f"{self.base_url}{path}", params=params, json=json, headers=headers
        )
        resp.raise_for_status()
        return self._unwrap(resp.json())

    @staticmethod
    def _unwrap(body: dict) -> Any:
        msg = str(body.get("msg") or "")
        if "vip" in msg.lower():
            raise OohVipExpiredError(msg or "用户vip已过期")
        if body.get("success") is False:
            raise OohApiError(msg or "OOH 接口返回失败")
        if "returnState" in body and str(body.get("returnState")) == "0":
            raise OohApiError(msg or "OOH 接口返回失败")
        code = body.get("code")
        if code is not None and str(code) not in ("200", "1"):
            raise OohApiError(msg or f"OOH 错误码 {code}")
        return body.get("data")

    # ---------- 4.1 智能设备数据 ----------
    def get_device_data(
        self, patient_id: int, start_date: str | None = None, end_date: str | None = None
    ) -> list[dict]:
        params: dict[str, Any] = {"patientId": patient_id}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        return self._request("GET", "/openapi/bracelet/queryAllDeviceData", params=params) or []

    # ---------- 4.2 量表结果 ----------
    def get_survey_results(self, patient_id: int, studio_id: int | None = None) -> dict:
        params: dict[str, Any] = {"patientId": patient_id}
        if studio_id is not None:
            params["studioId"] = studio_id
        return self._request("GET", "/openapi/individual/patientAllSurveyResult", params=params) or {}

    # ---------- 4.3 管理路径任务完成情况 ----------
    def get_task_completion(self, patient_id: int) -> list[dict]:
        return self._request(
            "GET", "/openapi/scheme/getPatientTaskCompletion", params={"patientId": patient_id}
        ) or []

    # ---------- 4.4 诊次信息 ----------
    def get_all_diagnosis(
        self, patient_id: int, batch_no: str | None = None, filter_empty: bool = False
    ) -> list[dict]:
        params: dict[str, Any] = {"patientId": patient_id, "filterEmpty": filter_empty}
        if batch_no:
            params["batchNo"] = batch_no
        return self._request("GET", "/openapi/patient/getAllDiagnosisData", params=params) or []

    # ---------- 4.5 健康管理计划 ----------
    def get_plan_detail(self, plan_id: int) -> dict | None:
        return self._request("GET", "/openapi/patient/healthPlan/detail", params={"id": plan_id})

    def get_latest_plan(self, patient_id: int) -> dict | None:
        return self._request(
            "GET", "/openapi/patient/healthPlan/latest", params={"patientId": patient_id}
        )

    def save_plan(self, patient_id: int, plan_content: dict) -> int | None:
        return self._request(
            "POST",
            "/openapi/patient/healthPlan/save",
            json={"patientId": patient_id, "planContent": plan_content},
        )

    def update_plan(self, plan_id: int, plan_content: dict) -> Any:
        return self._request(
            "POST",
            "/openapi/patient/healthPlan/update",
            json={"id": plan_id, "planContent": plan_content},
        )
