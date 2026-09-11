from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from typing import Dict, Any, Optional
import math
import numpy as np

app = FastAPI(title="CT Analysis Service")

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.post("/ct/analyze")
async def analyze_ct(
    ct_file: UploadFile = File(...),
    patient_name: Optional[str] = Form(None)
):
    """
    基础 CT 处理流程：读取数据，格式解析，生成基础结构化数据。
    这里使用 Mock 逻辑模拟 CT 重建出的高精度脊柱模型。
    """
    # 模拟读取 zip / nii.gz 并解析
    filename = ct_file.filename
    if not (filename.endswith('.zip') or filename.endswith('.nii') or filename.endswith('.nii.gz')):
        raise HTTPException(status_code=400, detail="不支持的 CT 文件格式")
        
    # Mock 生成高精度 Cobb 角和三维空间旋转特征
    # 假设从 CT 扫描中我们能够精准获得椎体在三维空间的三轴旋转和位移
    cobb_angle = 28.5
    kyphosis_max = 35.0
    lordosis_max = 28.0
    
    num_vertebrae = 17
    rotations = []
    offsets = []
    sagittal_profile = []
    
    max_rot = cobb_angle * 0.3
    max_off = cobb_angle * 0.7
    
    for i in range(num_vertebrae):
        val = math.sin(i / (num_vertebrae - 1) * math.pi)
        rotations.append(round(max_rot * val, 2))
        offsets.append(round(max_off * val, 2))
        sagittal_profile.append(round(12.0 * val, 2))
        
    patient_state = {
        "name": patient_name or "CT患者",
        "data_source": "ct",
        "metrics": {
            "cobb_angle": cobb_angle,
            "kyphosis_max": kyphosis_max,
            "lordosis_max": lordosis_max,
        },
        "curve_data": {
            "vertebral_rotation": rotations,
            "coronal_offsets": offsets,
            "sagittal_profile": sagittal_profile,
        },
        "confidence": {
            "overall": 0.95,
            "cobb_angle": 0.98,
            "3d_reconstruction": 0.95
        },
        "review_required": False,
        "image_quality_score": 0.95,
        "analysis_meta": {
            "format": "nifti" if "nii" in filename else "dicom_series",
            "slices_processed": 320,
            "voxel_size": [0.5, 0.5, 1.0],
            "registration_error": 0.0
        }
    }
    
    return {"status": "success", "patient_state": patient_state}

@app.post("/ct/register_with_xray")
async def register_ct_with_xray(
    ct_state: str = Form(...),
    xray_state: str = Form(...)
):
    """
    CT + X光 组合处理流程核心：配准（Registration）。
    实际场景中，将 3D CT 投影为 2D 骨架并与 X 光 2D 骨架进行仿射变换配准。
    """
    import json
    ct_data = json.loads(ct_state)
    xray_data = json.loads(xray_state)
    
    # 取两者的加权平均，模拟“融合”和“配准对齐”过程
    ct_cobb = ct_data["metrics"]["cobb_angle"]
    xray_cobb = xray_data["metrics"]["cobb_angle"]
    
    # 配准后修正的 Cobb
    registered_cobb = round(ct_cobb * 0.7 + xray_cobb * 0.3, 2)
    
    fused_state = {
        "name": ct_data.get("name") or xray_data.get("name"),
        "data_source": "ct_xray_fused",
        "metrics": {
            "cobb_angle": registered_cobb,
            "kyphosis_max": ct_data["metrics"]["kyphosis_max"],
            "lordosis_max": ct_data["metrics"]["lordosis_max"],
        },
        "curve_data": ct_data["curve_data"], # CT 的 3D 曲线更准，直接作为骨架
        "confidence": {
            "overall": 0.98, # 双模态交叉验证，置信度极高
        },
        "review_required": False,
        "image_quality_score": 0.98,
        "analysis_meta": {
            "registration_status": "success",
            "overlay_error_mm": 1.2,
            "ct_slices": 320
        }
    }
    return {"status": "success", "fused_state": fused_state}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=9007)
