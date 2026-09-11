import importlib.util
from pathlib import Path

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
    for y in range(15, 225):
        x = int(60 + 14 * np.sin((y - 15) / 28.0))
        canvas[y, max(0, x - 2) : min(120, x + 3)] = 225
    Image.fromarray(canvas).save(path)


def create_sagittal_spine_image(path: Path):
    canvas = np.zeros((240, 120), dtype=np.uint8)
    for y in range(15, 225):
        x = int(60 + 9 * np.sin((y - 15) / 38.0))
        canvas[y, max(0, x - 3) : min(120, x + 4)] = 210
    Image.fromarray(canvas).save(path)


def test_analyze_dual_view_returns_merged_patient_state(tmp_path: Path):
    module = load_module("services/xray-analysis-service/src/analyzer.py", "xray_analyzer")
    coronal_path = tmp_path / "coronal.png"
    sagittal_path = tmp_path / "sagittal.png"
    create_coronal_spine_image(coronal_path)
    create_sagittal_spine_image(sagittal_path)

    result = module.XRayAnalyzer().analyze(
        coronal_path=coronal_path,
        sagittal_path=sagittal_path,
        patient_name="测试患者",
    )

    state = result["patient_state"]
    assert result["status"] == "success"
    assert state["name"] == "测试患者"
    assert state["data_source"] == "xray"
    assert state["metrics"]["cobb_angle"] > 0
    assert state["metrics"]["kyphosis_max"] > 0
    assert state["metrics"]["lordosis_max"] > 0
    assert len(state["curve_data"]["vertebral_rotation"]) == 17
    assert len(state["curve_data"]["coronal_offsets"]) == 17
    assert len(state["curve_data"]["sagittal_profile"]) == 17
