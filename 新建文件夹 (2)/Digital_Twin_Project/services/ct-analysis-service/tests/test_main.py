from fastapi.testclient import TestClient
import json
import io
import os
import sys

# Add src to path
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))
from main import app

client = TestClient(app)

def test_analyze_ct_success():
    # Simulate a valid CT file
    file_content = b"fake zip content"
    files = {
        "ct_file": ("test.zip", file_content, "application/zip")
    }
    data = {
        "patient_name": "Test Patient"
    }
    
    response = client.post("/ct/analyze", files=files, data=data)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["status"] == "success"
    
    patient_state = res_data["patient_state"]
    assert patient_state["name"] == "Test Patient"
    assert patient_state["data_source"] == "ct"
    assert "metrics" in patient_state
    assert patient_state["metrics"]["cobb_angle"] == 28.5
    assert "curve_data" in patient_state
    assert len(patient_state["curve_data"]["vertebral_rotation"]) == 17

def test_analyze_ct_invalid_format():
    # Simulate an invalid file format
    file_content = b"fake pdf content"
    files = {
        "ct_file": ("test.pdf", file_content, "application/pdf")
    }
    data = {
        "patient_name": "Test Patient"
    }
    
    response = client.post("/ct/analyze", files=files, data=data)
    assert response.status_code == 400
    assert "不支持的 CT 文件格式" in response.json()["detail"]

def test_register_ct_with_xray():
    ct_state = {
        "name": "Test Patient",
        "metrics": {
            "cobb_angle": 30.0,
            "kyphosis_max": 35.0,
            "lordosis_max": 28.0
        },
        "curve_data": {
            "vertebral_rotation": [0.0] * 17,
            "coronal_offsets": [0.0] * 17,
            "sagittal_profile": [0.0] * 17
        }
    }
    xray_state = {
        "name": "Test Patient",
        "metrics": {
            "cobb_angle": 20.0
        }
    }
    
    data = {
        "ct_state": json.dumps(ct_state),
        "xray_state": json.dumps(xray_state)
    }
    
    response = client.post("/ct/register_with_xray", data=data)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["status"] == "success"
    
    fused_state = res_data["fused_state"]
    assert fused_state["data_source"] == "ct_xray_fused"
    # registered_cobb = round(30.0 * 0.7 + 20.0 * 0.3, 2) = 21.0 + 6.0 = 27.0
    assert fused_state["metrics"]["cobb_angle"] == 27.0
    assert fused_state["analysis_meta"]["registration_status"] == "success"
