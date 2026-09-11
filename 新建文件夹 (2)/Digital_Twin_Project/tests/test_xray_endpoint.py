import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image


def load_module(module_path: str, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def create_coronal_spine_image(path: Path):
    canvas = np.zeros((240, 120), dtype=np.uint8)
    for y in range(20, 220):
        x = int(60 + 15 * np.sin((y - 20) / 30.0))
        canvas[y, max(0, x - 2) : min(120, x + 3)] = 220
    Image.fromarray(canvas).save(path)


def create_sagittal_spine_image(path: Path):
    canvas = np.zeros((240, 120), dtype=np.uint8)
    for y in range(20, 220):
        x = int(60 + 10 * np.sin((y - 20) / 45.0))
        canvas[y, max(0, x - 2) : min(120, x + 4)] = 215
    Image.fromarray(canvas).save(path)


def test_xray_endpoint_requires_coronal_and_sagittal_files(tmp_path: Path):
    module = load_module("services/xray-analysis-service/src/main.py", "xray_service_main_endpoint")
    client = TestClient(module.app)

    image_path = tmp_path / "coronal.png"
    create_coronal_spine_image(image_path)

    response = client.post(
        "/xray/analyze",
        files={"coronal_file": ("coronal.png", image_path.read_bytes(), "image/png")},
    )

    assert response.status_code == 422


def test_xray_endpoint_accepts_dual_view_files(tmp_path: Path):
    module = load_module("services/xray-analysis-service/src/main.py", "xray_service_main_endpoint_dual")
    client = TestClient(module.app)

    coronal_path = tmp_path / "coronal.png"
    sagittal_path = tmp_path / "sagittal.png"
    create_coronal_spine_image(coronal_path)
    create_sagittal_spine_image(sagittal_path)

    response = client.post(
        "/xray/analyze",
        files={
            "coronal_file": ("coronal.png", coronal_path.read_bytes(), "image/png"),
            "sagittal_file": ("sagittal.png", sagittal_path.read_bytes(), "image/png"),
        },
        data={"patient_name": "接口患者"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["patient_state"]["name"] == "接口患者"
