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


def test_analyze_dual_view_returns_quality_and_split_analysis_meta(tmp_path: Path):
    module = load_module("services/xray-analysis-service/src/analyzer.py", "xray_analyzer_enhanced")
    coronal_path = tmp_path / "coronal_spine.png"
    sagittal_path = tmp_path / "sagittal_spine.png"
    create_coronal_spine_image(coronal_path)
    create_sagittal_spine_image(sagittal_path)

    result = module.XRayAnalyzer().analyze(
        coronal_path=coronal_path,
        sagittal_path=sagittal_path,
        patient_name="增强患者",
    )

    assert result["status"] == "success"
    state = result["patient_state"]
    assert state["image_quality_score"] > 0
    assert state["confidence"]["overall"] > 0
    assert state["confidence"]["cobb_angle"] > 0
    assert state["confidence"]["kyphosis_max"] > 0
    assert state["analysis_meta"]["coronal"]["centerline_points"] >= 8
    assert state["analysis_meta"]["sagittal"]["centerline_points"] >= 8
    assert state["analysis_meta"]["coronal"]["quality_score"] > 0
    assert state["analysis_meta"]["sagittal"]["quality_score"] > 0
