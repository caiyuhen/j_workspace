import importlib.util
from io import BytesIO

from fastapi.testclient import TestClient


def load_module(module_path: str, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_pdf_only_workflow_returns_unified_response(monkeypatch):
    module = load_module("services/report-gateway/src/main.py", "report_gateway_main_pdf_only")
    client = TestClient(module.app)

    async def fake_call_ocr_service(client_obj, upload):
        return {"extracted_data": {"filename": "病例.pdf", "raw_text": "Cobb angle 18.5"}}

    async def fake_run_pipeline(client_obj, workflow_type, patient_state, treatment_plan, token, phone=None):
        return {
            "workflow_type": workflow_type,
            "patient_state": patient_state,
            "simulation_id": "sim-pdf",
            "evolution_chart_json": {"data": [], "layout": {}},
            "comparison_data": {},
            "summary": "已完成 pdf_only 工作流分析",
            "review_required": False,
        }

    monkeypatch.setattr(module, "call_ocr_service", fake_call_ocr_service)
    monkeypatch.setattr(module, "run_pipeline_from_patient_state", fake_run_pipeline)

    response = client.post(
        "/workflow/analyze",
        data={"workflow_type": "pdf_only", "treatment_type": "Brace", "duration": "24", "compliance": "0.9"},
        files={"pdf_file": ("case.pdf", BytesIO(b"%PDF-1.4"), "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["workflow_type"] == "pdf_only"


def test_multimodal_requires_review_when_modalities_conflict(monkeypatch):
    module = load_module("services/report-gateway/src/main.py", "report_gateway_main_multimodal")
    client = TestClient(module.app)

    async def fake_call_ocr_service(client_obj, upload):
        return {"extracted_data": {"filename": "病例.pdf", "raw_text": "Cobb angle 10.0"}}

    async def fake_call_xray_service(client_obj, coronal_upload, sagittal_upload, patient_name, token):
        return {
            "status": "success",
            "patient_state": {
                "name": "病例",
                "data_source": "xray",
                "metrics": {"cobb_angle": 24.0, "kyphosis_max": 35.0, "lordosis_max": 30.0},
                "curve_data": {"vertebral_rotation": [1.0] * 17, "coronal_offsets": [2.0] * 17, "sagittal_profile": [9.0] * 17},
                "confidence": {"overall": 0.52, "cobb_angle": 0.55, "kyphosis_max": 0.52, "lordosis_max": 0.52},
                "review_required": True,
                "image_quality_score": 0.52,
            },
        }

    calls = {"pipeline": 0}

    async def fake_run_pipeline(client_obj, workflow_type, patient_state, treatment_plan, token, phone=None):
        calls["pipeline"] += 1
        return {
            "workflow_type": workflow_type,
            "patient_state": patient_state,
            "simulation_id": "sim-mm",
            "evolution_chart_json": {"data": [], "layout": {}},
            "comparison_data": {},
            "summary": "已完成 multimodal 工作流分析",
            "review_required": patient_state["review_required"],
        }

    monkeypatch.setattr(module, "call_ocr_service", fake_call_ocr_service)
    monkeypatch.setattr(module, "call_xray_service", fake_call_xray_service)
    monkeypatch.setattr(module, "run_pipeline_from_patient_state", fake_run_pipeline)

    response = client.post(
        "/workflow/analyze",
        data={"workflow_type": "multimodal", "treatment_type": "Brace", "duration": "24", "compliance": "0.9"},
        files={
            "pdf_file": ("a.pdf", BytesIO(b"%PDF-1.4"), "application/pdf"),
            "coronal_xray_file": ("coronal.png", BytesIO(b"fake"), "image/png"),
            "sagittal_xray_file": ("sagittal.png", BytesIO(b"fake"), "image/png"),
        },
    )

    assert response.status_code == 422
    assert calls["pipeline"] == 0


def test_multimodal_requires_both_xray_views():
    module = load_module("services/report-gateway/src/main.py", "report_gateway_main_multimodal_required")
    client = TestClient(module.app)

    response = client.post(
        "/workflow/analyze",
        data={"workflow_type": "multimodal", "treatment_type": "Brace", "duration": "24", "compliance": "0.9"},
        files={
            "pdf_file": ("a.pdf", BytesIO(b"%PDF-1.4"), "application/pdf"),
            "coronal_xray_file": ("coronal.png", BytesIO(b"fake"), "image/png"),
        },
    )

    assert response.status_code == 422
    assert "矢状位" in response.json()["detail"]
