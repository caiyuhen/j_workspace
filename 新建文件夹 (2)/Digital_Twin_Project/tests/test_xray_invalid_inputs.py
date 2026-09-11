import importlib.util
from pathlib import Path

import numpy as np
import pytest
from PIL import Image


def load_module(module_path: str, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def create_blank_image(path: Path):
    Image.new("L", (120, 240), color=128).save(path)


def create_black_image(path: Path):
    Image.new("L", (120, 240), color=0).save(path)


def create_white_image(path: Path):
    Image.new("L", (120, 240), color=255).save(path)


def create_noise_image(path: Path):
    rng = np.random.default_rng(1234)
    canvas = rng.integers(0, 256, size=(240, 120), dtype=np.uint8)
    Image.fromarray(canvas).save(path)


@pytest.mark.parametrize(
    ("factory_name", "expected_detail"),
    [
        ("create_blank_image", "无有效脊柱结构"),
        ("create_black_image", "无有效脊柱结构"),
        ("create_white_image", "无有效脊柱结构"),
        ("create_noise_image", "图像质量不足"),
    ],
)
def test_dual_view_invalid_inputs_raise_value_error(tmp_path: Path, factory_name: str, expected_detail: str):
    module = load_module("services/xray-analysis-service/src/analyzer.py", f"xray_analyzer_invalid_{factory_name}")
    coronal_path = tmp_path / "coronal.png"
    sagittal_path = tmp_path / "sagittal.png"

    factory = globals()[factory_name]
    factory(coronal_path)
    factory(sagittal_path)

    with pytest.raises(ValueError, match=expected_detail):
        module.XRayAnalyzer().analyze(
            coronal_path=coronal_path,
            sagittal_path=sagittal_path,
            patient_name="无效患者",
        )
