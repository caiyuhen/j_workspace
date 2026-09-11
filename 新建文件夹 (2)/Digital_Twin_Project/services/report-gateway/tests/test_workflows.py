import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock
import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))
from main import app

client = TestClient(app)

# Helper mock data
MOCK_CT_STATE = {
    "name": "Test Patient",
    "metrics": {"cobb_angle": 30.0, "kyphosis_max": 35.0, "lordosis_max": 28.0},
    "curve_data": {"vertebral_rotation": [0]*17, "coronal_offsets": [0]*17, "sagittal_profile": [0]*17},
    "review_required": False
}

MOCK_XRAY_STATE = {
    "name": "Test Patient",
    "metrics": {"cobb_angle": 20.0, "kyphosis_max": 30.0, "lordosis_max": 25.0},
    "curve_data": {"vertebral_rotation": [0]*17, "coronal_offsets": [0]*17, "sagittal_profile": [0]*17},
    "review_required": False,
    "image_quality_score": 0.9
}

MOCK_FUSED_STATE = {
    "name": "Test Patient",
    "metrics": {"cobb_angle": 27.0, "kyphosis_max": 35.0, "lordosis_max": 28.0},
    "curve_data": {"vertebral_rotation": [0]*17, "coronal_offsets": [0]*17, "sagittal_profile": [0]*17},
    "review_required": False
}

@pytest.fixture
def mock_services():
    with patch("main.call_ct_service", new_callable=AsyncMock) as mock_ct, \
         patch("main.call_xray_service", new_callable=AsyncMock) as mock_xray, \
         patch("main.call_ct_xray_register_service", new_callable=AsyncMock) as mock_register, \
         patch("main.call_ocr_service", new_callable=AsyncMock) as mock_ocr, \
         patch("main.run_pipeline_from_patient_state", new_callable=AsyncMock) as mock_pipeline:
         
        mock_ct.return_value = {"patient_state": MOCK_CT_STATE}
        mock_xray.return_value = {"patient_state": MOCK_XRAY_STATE}
        mock_register.return_value = {"fused_state": MOCK_FUSED_STATE}
        mock_ocr.return_value = {"extracted_data": {"raw_text": "cobb 20.0"}}
        
        mock_pipeline.side_effect = lambda client, wf_type, state, plan, token, phone: {
            "workflow_type": wf_type,
            "patient_state": state,
            "simulation_id": "sim-123",
            "evolution_chart_json": {},
            "summary": "Mock summary",
            "review_required": state.get("review_required", False)
        }
        
        yield {
            "ct": mock_ct,
            "xray": mock_xray,
            "register": mock_register,
            "ocr": mock_ocr,
            "pipeline": mock_pipeline
        }

def test_ct_only_workflow(mock_services):
    files = {
        "ct_file": ("test.zip", b"fake zip content", "application/zip")
    }
    data = {
        "workflow_type": "ct_only",
        "patient_name": "Test Patient"
    }
    
    response = client.post("/workflow/analyze", files=files, data=data)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["workflow_type"] == "ct_only"
    assert res_data["patient_state"]["metrics"]["cobb_angle"] == 30.0
    mock_services["ct"].assert_called_once()
    mock_services["pipeline"].assert_called_once()

def test_ct_xray_workflow(mock_services):
    files = {
        "ct_file": ("test.zip", b"fake zip content", "application/zip"),
        "coronal_xray_file": ("coronal.jpg", b"fake image", "image/jpeg"),
        "sagittal_xray_file": ("sagittal.jpg", b"fake image", "image/jpeg")
    }
    data = {
        "workflow_type": "ct_xray",
        "patient_name": "Test Patient"
    }
    
    response = client.post("/workflow/analyze", files=files, data=data)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["workflow_type"] == "ct_xray"
    assert res_data["patient_state"]["metrics"]["cobb_angle"] == 27.0
    mock_services["ct"].assert_called_once()
    mock_services["xray"].assert_called_once()
    mock_services["register"].assert_called_once()
    mock_services["pipeline"].assert_called_once()

def test_ct_xray_pdf_workflow(mock_services):
    files = {
        "ct_file": ("test.zip", b"fake zip content", "application/zip"),
        "coronal_xray_file": ("coronal.jpg", b"fake image", "image/jpeg"),
        "sagittal_xray_file": ("sagittal.jpg", b"fake image", "image/jpeg"),
        "pdf_file": ("report.pdf", b"fake pdf content", "application/pdf")
    }
    data = {
        "workflow_type": "ct_xray_pdf",
        "patient_name": "Test Patient"
    }
    
    response = client.post("/workflow/analyze", files=files, data=data)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["workflow_type"] == "ct_xray_pdf"
    assert "exported_pdf_base64" in res_data
    assert "并已成功导出综合 PDF 报告" in res_data["summary"]
    
    # Verify PDF content
    pdf_base64 = res_data["exported_pdf_base64"]
    import base64
    pdf_bytes = base64.b64decode(pdf_base64)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 500  # Should be a reasonable size for a PDF
    
    mock_services["ct"].assert_called_once()
    mock_services["xray"].assert_called_once()
    mock_services["register"].assert_called_once()
    mock_services["ocr"].assert_called_once()
    mock_services["pipeline"].assert_called_once()

def test_ct_workflow_missing_files():
    # Missing CT file
    data = {"workflow_type": "ct_only"}
    response = client.post("/workflow/analyze", data=data)
    assert response.status_code == 422
    assert "CT 流程必须上传 CT 文件" in response.json()["detail"]
    
    # Missing X-ray files for ct_xray
    files = {"ct_file": ("test.zip", b"fake", "application/zip")}
    data = {"workflow_type": "ct_xray"}
    response = client.post("/workflow/analyze", files=files, data=data)
    assert response.status_code == 422
    assert "CT+X光 流程必须上传冠状位和矢状位 X光" in response.json()["detail"]
