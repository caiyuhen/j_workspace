"""患者数据源抽象：真实 OOH 与 Mock 两实现，经配置切换。

Agent 只依赖 PatientDataProvider 接口，不关心底层是真实接口还是 Mock。
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.adapters.ooh.client import OohClient
from app.adapters.ooh import mock_data
from app.config import Settings


class PatientDataProvider(ABC):
    """患者数据聚合接口。"""

    @abstractmethod
    def get_device_data(self, patient_id: int) -> list[dict]: ...

    @abstractmethod
    def get_survey_results(self, patient_id: int) -> dict: ...

    @abstractmethod
    def get_task_completion(self, patient_id: int) -> list[dict]: ...

    @abstractmethod
    def get_diagnosis(self, patient_id: int) -> list[dict]: ...

    @abstractmethod
    def get_latest_plan(self, patient_id: int) -> dict | None: ...

    @abstractmethod
    def save_plan(self, patient_id: int, plan_content: dict) -> int | None: ...

    @abstractmethod
    def update_plan(self, plan_id: int, plan_content: dict): ...


class RealOohProvider(PatientDataProvider):
    def __init__(self, client: OohClient):
        self.client = client

    def get_device_data(self, patient_id: int) -> list[dict]:
        return self.client.get_device_data(patient_id)

    def get_survey_results(self, patient_id: int) -> dict:
        return self.client.get_survey_results(patient_id)

    def get_task_completion(self, patient_id: int) -> list[dict]:
        return self.client.get_task_completion(patient_id)

    def get_diagnosis(self, patient_id: int) -> list[dict]:
        return self.client.get_all_diagnosis(patient_id)

    def get_latest_plan(self, patient_id: int) -> dict | None:
        return self.client.get_latest_plan(patient_id)

    def save_plan(self, patient_id: int, plan_content: dict) -> int | None:
        return self.client.save_plan(patient_id, plan_content)

    def update_plan(self, plan_id: int, plan_content: dict):
        return self.client.update_plan(plan_id, plan_content)


class MockOohProvider(PatientDataProvider):
    def get_device_data(self, patient_id: int) -> list[dict]:
        return mock_data.device_data(patient_id)

    def get_survey_results(self, patient_id: int) -> dict:
        return mock_data.survey_results(patient_id)

    def get_task_completion(self, patient_id: int) -> list[dict]:
        return mock_data.task_completion(patient_id)

    def get_diagnosis(self, patient_id: int) -> list[dict]:
        return mock_data.diagnosis_data(patient_id)

    def get_latest_plan(self, patient_id: int) -> dict | None:
        return mock_data.latest_plan(patient_id)

    def save_plan(self, patient_id: int, plan_content: dict) -> int | None:
        # Mock 返回一个确定性的“远端计划 ID”
        return 900000 + patient_id

    def update_plan(self, plan_id: int, plan_content: dict):
        return None


def build_provider(settings: Settings) -> PatientDataProvider:
    """按配置构建数据源：无凭据或开关为 true 时使用 Mock。"""
    if settings.use_mock_provider or not settings.is_ooh_configured:
        return MockOohProvider()

    from app.adapters.ooh.signer import OohSigner

    signer = OohSigner(settings.ooh_app_id, settings.ooh_private_key)
    client = OohClient(settings.ooh_base_url, signer)
    return RealOohProvider(client)
