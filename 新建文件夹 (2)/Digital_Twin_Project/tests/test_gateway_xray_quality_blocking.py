import importlib.util
from io import BytesIO

from fastapi.testclient import TestClient


def load_module(module_path: str, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_xray_only_workflow_blocks_low_quality_xray_before_simulation(monkeypatch):
    module = load_module("services/report-gateway/src/main.py", "report_gateway_xray_quality_blocking")
    client = TestClient(module.app)
    calls = {"pipeline": 0}

    async def fake_call_xray_service(client_obj, coronal_upload, sagittal_upload, patient_name, token):
        return {
            "status": "success",
            "patient_state": {
                "name": patient_name or "X患者",
                "data_source": "xray",
                "metrics": {"cobb_angle": 22.0, "kyphosis_max": 35.0, "lordosis_max": 30.0},
                "curve_data": {
                    "vertebral_rotation": [1.0] * 17,
                    "coronal_offsets": [2.0] * 17,
                    "sagittal_profile": [9.0] * 17,
                },
                "confidence": {"overall": 0.48, "cobb_angle": 0.5, "kyphosis_max": 0.48, "lordosis_max": 0.48},
                "review_required": True,
                "image_quality_score": 0.48,
            },
        }

    async def fake_run_pipeline(*args, **kwargs):
        calls["pipeline"] += 1
        return {"workflow_type": "xray_only"}

    monkeypatch.setattr(module, "call_xray_service", fake_call_xray_service)
    monkeypatch.setattr(module, "run_pipeline_from_patient_state", fake_run_pipeline)

    response = client.post(
        "/workflow/analyze",
        data={"workflow_type": "xray_only", "treatment_type": "Brace", "duration": "24", "compliance": "0.9"},
        files={
            "coronal_xray_file": ("coronal.png", BytesIO(b"fake"), "image/png"),
            "sagittal_xray_file": ("sagittal.png", BytesIO(b"fake"), "image/png"),
        },
    )

    assert response.status_code == 422
    assert calls["pipeline"] == 0
