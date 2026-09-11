from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional
import sys

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from analyzer import XRayAnalyzer


app = FastAPI(title="X-Ray Analysis Service", version="1.0.0")
analyzer = XRayAnalyzer()


async def _save_upload_to_temp(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in XRayAnalyzer.SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=400, detail="仅支持 JPG/PNG/HEIC/DICOM 文件")

    with NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await upload.read())
        return Path(tmp.name)


@app.post("/xray/analyze")
async def analyze_xray(
    coronal_file: UploadFile = File(...),
    sagittal_file: UploadFile = File(...),
    patient_name: Optional[str] = Form(None),
):
    coronal_temp_path: Optional[Path] = None
    sagittal_temp_path: Optional[Path] = None

    try:
        coronal_temp_path = await _save_upload_to_temp(coronal_file)
        sagittal_temp_path = await _save_upload_to_temp(sagittal_file)
        return analyzer.analyze(
            coronal_path=coronal_temp_path,
            sagittal_path=sagittal_temp_path,
            patient_name=patient_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"X光分析失败: {exc}") from exc
    finally:
        if coronal_temp_path is not None:
            coronal_temp_path.unlink(missing_ok=True)
        if sagittal_temp_path is not None:
            sagittal_temp_path.unlink(missing_ok=True)


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "xray-analysis-service"}


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("XRAY_SERVICE_PORT", "9004"))
    uvicorn.run(app, host="0.0.0.0", port=port)
