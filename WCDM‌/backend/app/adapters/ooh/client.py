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
        self,
        method: str,
        path: str,
        params: dict | None = None,
        json: dict | None = None,
        *,
        allow_missing: bool = False,
    ) -> Any:
        headers = self.signer.headers()
        resp = self._client.request(
            method, f"{self.base_url}{path}", params=params, json=json, headers=headers
        )
        resp.raise_for_status()
        return self._unwrap(resp.json(), allow_missing=allow_missing)

    @staticmethod
    def _is_vip_expired(msg: str) -> bool:
        return "vip" in msg.lower()

    @staticmethod
    def _is_missing(msg: str) -> bool:
        """「无数据」类正常分支（如 4.5.5 该患者无计划）。"""
        return any(hint in msg for hint in ("不存在", "无数据", "未找到"))

    @staticmethod
    def _unwrap(body: dict, *, allow_missing: bool = False) -> Any:
        """解析统一包络。

        先按 `code` / `success` / `returnState` 判定成败（不凭文案猜），
        确认失败后再依据 msg 细分 VIP 过期与「无数据」两类；
        `allow_missing` 为真时「无数据」返回 None 而非抛错。
        """
        msg = str(body.get("msg") or "")
        code = body.get("code")
        failed = (
            body.get("success") is False
            or str(body.get("returnState") or "") == "0"
            or (code is not None and str(code) not in ("200", "1"))
        )
        if not failed:
            return body.get("data")
        if OohClient._is_vip_expired(msg):
            raise OohVipExpiredError(msg or "用户vip已过期")
        if allow_missing and OohClient._is_missing(msg):
            return None
        raise OohApiError(msg or f"OOH 接口返回失败（code={code}）")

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
        """该患者最新计划；无计划属正常分支，返回 None。"""
        return self._request(
            "GET",
            "/openapi/patient/healthPlan/latest",
            params={"patientId": patient_id},
            allow_missing=True,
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
