# X-Ray Dual-View Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Require coronal and sagittal X-ray uploads for X-ray workflows, reject invalid or structure-less X-ray images, compute real quality and confidence signals, and block low-quality X-ray results from reaching simulation and 3D rendering.

**Architecture:** The frontend and gateway move from a single `xray_file` contract to a strict dual-file contract. The X-ray service becomes the single source of truth for dual-view validation, extraction, quality scoring, and merged `patient_state` creation, while the gateway enforces workflow-level blocking before simulation and visualization.

**Tech Stack:** FastAPI, Python, pytest, TestClient, NumPy, Pillow, existing HTML/JavaScript frontend

---

## File Map

### Existing Files To Modify

- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\xray-analysis-service\src\analyzer.py`
  - Replace single-image permissive analysis with dual-view validation and merged result generation.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\xray-analysis-service\src\main.py`
  - Change endpoint contract from one uploaded file to two uploaded files.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\report-gateway\src\main.py`
  - Update workflow endpoints, X-ray service call shape, and workflow blocking rules.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\report-gateway\src\static\index.html`
  - Replace one X-ray upload control with separate coronal and sagittal inputs and update request building.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_analyzer.py`
  - Rewrite for dual-view analyzer success path.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_analyzer_enhanced.py`
  - Rewrite for quality metadata and dual-view output.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_endpoint.py`
  - Update to the new two-file API contract.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_xray_only.py`
  - Update gateway workflow tests for two-file uploads and blocking behavior.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_pdf_and_multimodal.py`
  - Update multimodal path to require two X-ray files and block low-quality results.

### New Files To Create

- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_invalid_inputs.py`
  - Focused regression tests for blank, pure black, pure white, random noise, and missing-view failures.
- `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_gateway_xray_quality_blocking.py`
  - Focused tests for gateway refusal to call simulation/visualization when review or low quality is present.

## Task 1: Lock The New Analyzer Contract With Failing Tests

**Files:**
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_analyzer.py`
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_analyzer_enhanced.py`
- Create: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_invalid_inputs.py`
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\xray-analysis-service\src\analyzer.py`

- [ ] **Step 1: Write the failing success-path test for dual-view analysis**

```python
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
    assert state["metrics"]["cobb_angle"] > 0
    assert state["metrics"]["kyphosis_max"] > 0
    assert state["metrics"]["lordosis_max"] > 0
    assert len(state["curve_data"]["coronal_offsets"]) == 17
    assert len(state["curve_data"]["sagittal_profile"]) == 17
    assert "overall" in state["confidence"]
    assert "coronal" in state["analysis_meta"]
    assert "sagittal" in state["analysis_meta"]
```

- [ ] **Step 2: Write the failing invalid-input regression tests**

```python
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
    module = load_module("services/xray-analysis-service/src/analyzer.py", "xray_analyzer_invalid")
    coronal_path = tmp_path / "coronal.png"
    sagittal_path = tmp_path / "sagittal.png"

    factory = globals()[factory_name]
    factory(coronal_path)
    factory(sagittal_path)

    with pytest.raises(ValueError, match=expected_detail):
        module.XRayAnalyzer().analyze(coronal_path=coronal_path, sagittal_path=sagittal_path)
```

- [ ] **Step 3: Run the analyzer tests to verify failure**

Run: `python -m pytest tests\test_xray_analyzer.py tests\test_xray_analyzer_enhanced.py tests\test_xray_invalid_inputs.py -q`

Expected: FAIL because `analyze()` still accepts one file, returns permissive fallback metrics, and does not reject invalid images.

- [ ] **Step 4: Implement minimal dual-view analyzer support**

```python
class XRayAnalyzer:
    def analyze(self, coronal_path: Path, sagittal_path: Path, patient_name: Optional[str] = None) -> Dict[str, Any]:
        coronal = self._analyze_view(coronal_path, expected_view="coronal")
        sagittal = self._analyze_view(sagittal_path, expected_view="sagittal")
        return {
            "status": "success",
            "patient_state": self._build_patient_state(
                coronal=coronal,
                sagittal=sagittal,
                patient_name=patient_name,
            ),
        }
```

- [ ] **Step 5: Add hard structure validation helpers with no medical fallback defaults**

```python
def _validate_view_structure(self, pixels: np.ndarray, mask: np.ndarray, centerline_xs: np.ndarray, metrics: Dict[str, float], view_name: str) -> Dict[str, Any]:
    foreground_ratio = float(mask.mean()) if mask.size else 0.0
    pixel_stddev = float(np.std(pixels))
    centerline_points = int(len(centerline_xs))
    variation_amplitude = float(np.ptp(centerline_xs)) if centerline_points else 0.0

    if foreground_ratio < 0.01 or foreground_ratio > 0.75:
        raise ValueError(f"{view_name}无有效脊柱结构")
    if pixel_stddev < 8.0:
        raise ValueError(f"{view_name}无有效脊柱结构")
    if centerline_points < 8:
        raise ValueError(f"{view_name}无有效脊柱结构")
    if variation_amplitude < 6.0:
        raise ValueError(f"{view_name}图像质量不足")

    quality_score = self._compute_view_quality(pixel_stddev, foreground_ratio, centerline_points, variation_amplitude)
    return {
        "foreground_ratio": round(foreground_ratio, 4),
        "pixel_stddev": round(pixel_stddev, 2),
        "centerline_points": centerline_points,
        "variation_amplitude": round(variation_amplitude, 2),
        "quality_score": quality_score,
    }
```

- [ ] **Step 6: Compute real confidence and merged quality**

```python
confidence = {
    "overall": round(min(coronal_meta["quality_score"], sagittal_meta["quality_score"]), 2),
    "cobb_angle": round(coronal_meta["quality_score"], 2),
    "kyphosis_max": round(sagittal_meta["quality_score"], 2),
    "lordosis_max": round(sagittal_meta["quality_score"], 2),
}

image_quality_score = round(
    min(coronal_meta["quality_score"], sagittal_meta["quality_score"]) - quality_penalty,
    2,
)
review_required = image_quality_score < 0.7
```

- [ ] **Step 7: Remove the old one-file fallback behaviors**

```python
# delete patterns like these from analyzer.py
if len(xs) < 3:
    ys = np.linspace(0, height - 1, 17).tolist()
    xs = [width / 2.0] * 17

cobb_angle = round(12.0 + min(amplitude * 8.0, 28.0), 1)
"confidence": {"cobb_angle": 0.65}
```

- [ ] **Step 8: Run the analyzer tests to verify they pass**

Run: `python -m pytest tests\test_xray_analyzer.py tests\test_xray_analyzer_enhanced.py tests\test_xray_invalid_inputs.py -q`

Expected: PASS

- [ ] **Step 9: Commit**

```bash
git add tests/test_xray_analyzer.py tests/test_xray_analyzer_enhanced.py tests/test_xray_invalid_inputs.py services/xray-analysis-service/src/analyzer.py
git commit -m "feat: validate dual-view xray inputs"
```

## Task 2: Upgrade The X-Ray Endpoint To The New Two-File Contract

**Files:**
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\xray-analysis-service\src\main.py`
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_endpoint.py`

- [ ] **Step 1: Write the failing endpoint tests for required dual-view files**

```python
def test_xray_endpoint_requires_coronal_and_sagittal_files(tmp_path: Path):
    module = load_module("services/xray-analysis-service/src/main.py", "xray_service_main")
    client = TestClient(module.app)
    image_path = tmp_path / "coronal.png"
    Image.new("L", (100, 200), color=128).save(image_path)

    response = client.post(
        "/xray/analyze",
        files={"coronal_file": ("coronal.png", image_path.read_bytes(), "image/png")},
    )

    assert response.status_code == 422
```

```python
def test_xray_endpoint_accepts_dual_view_files(tmp_path: Path):
    module = load_module("services/xray-analysis-service/src/main.py", "xray_service_main_dual")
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
    assert response.json()["patient_state"]["name"] == "接口患者"
```

- [ ] **Step 2: Run endpoint tests to verify failure**

Run: `python -m pytest tests\test_xray_endpoint.py -q`

Expected: FAIL because `/xray/analyze` still expects a single `file`.

- [ ] **Step 3: Implement the new endpoint signature**

```python
@app.post("/xray/analyze")
async def analyze_xray(
    coronal_file: UploadFile = File(...),
    sagittal_file: UploadFile = File(...),
    patient_name: Optional[str] = Form(None),
):
    coronal_path = await _save_temp_upload(coronal_file)
    sagittal_path = await _save_temp_upload(sagittal_file)
    try:
        return analyzer.analyze(
            coronal_path=coronal_path,
            sagittal_path=sagittal_path,
            patient_name=patient_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        coronal_path.unlink(missing_ok=True)
        sagittal_path.unlink(missing_ok=True)
```

- [ ] **Step 4: Run endpoint tests to verify they pass**

Run: `python -m pytest tests\test_xray_endpoint.py -q`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/xray-analysis-service/src/main.py tests/test_xray_endpoint.py
git commit -m "feat: require dual-view files in xray endpoint"
```

## Task 3: Update The Gateway To Forward Two X-Ray Files And Block Unsafe Workflows

**Files:**
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\report-gateway\src\main.py`
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_xray_only.py`
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_pdf_and_multimodal.py`
- Create: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_gateway_xray_quality_blocking.py`

- [ ] **Step 1: Write failing gateway tests for missing dual-view inputs**

```python
def test_xray_only_workflow_requires_both_xray_views():
    module = load_module("services/report-gateway/src/main.py", "gateway_xray_required")
    client = TestClient(module.app)

    response = client.post(
        "/workflow/analyze",
        data={"workflow_type": "xray_only", "treatment_type": "Brace", "duration": "24", "compliance": "0.9"},
        files={"coronal_xray_file": ("coronal.png", BytesIO(b"fake"), "image/png")},
    )

    assert response.status_code == 422
    assert "矢状位" in response.json()["detail"]
```

```python
def test_multimodal_workflow_blocks_low_quality_xray_before_simulation(monkeypatch):
    module = load_module("services/report-gateway/src/main.py", "gateway_quality_block")
    client = TestClient(module.app)
    calls = {"simulate": 0}

    async def fake_call_ocr_service(client_obj, upload):
        return {"extracted_data": {"raw_text": "Cobb angle 10.0"}}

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

    async def fake_run_pipeline(*args, **kwargs):
        calls["simulate"] += 1
        return {}

    monkeypatch.setattr(module, "call_ocr_service", fake_call_ocr_service)
    monkeypatch.setattr(module, "call_xray_service", fake_call_xray_service)
    monkeypatch.setattr(module, "run_pipeline_from_patient_state", fake_run_pipeline)

    response = client.post(
        "/workflow/analyze",
        data={"workflow_type": "multimodal", "treatment_type": "Brace", "duration": "24", "compliance": "0.9"},
        files={
            "pdf_file": ("case.pdf", BytesIO(b"%PDF-1.4"), "application/pdf"),
            "coronal_xray_file": ("coronal.png", BytesIO(b"fake"), "image/png"),
            "sagittal_xray_file": ("sagittal.png", BytesIO(b"fake"), "image/png"),
        },
    )

    assert response.status_code == 422
    assert calls["simulate"] == 0
```

- [ ] **Step 2: Run gateway tests to verify failure**

Run: `python -m pytest tests\test_workflow_xray_only.py tests\test_workflow_pdf_and_multimodal.py tests\test_gateway_xray_quality_blocking.py -q`

Expected: FAIL because the gateway still expects `xray_file`, forwards one upload, and allows pipeline execution with low-quality results.

- [ ] **Step 3: Update gateway request signatures and X-ray forwarding**

```python
async def call_xray_service(
    client: httpx.AsyncClient,
    coronal_upload: UploadFile,
    sagittal_upload: UploadFile,
    patient_name: Optional[str],
    token: str,
) -> Dict[str, Any]:
    coronal_content = await coronal_upload.read()
    sagittal_content = await sagittal_upload.read()
    files = {
        "coronal_file": (coronal_upload.filename, coronal_content, coronal_upload.content_type or "application/octet-stream"),
        "sagittal_file": (sagittal_upload.filename, sagittal_content, sagittal_upload.content_type or "application/octet-stream"),
    }
    data = {}
    if patient_name:
        data["patient_name"] = patient_name
    response = await client.post(f"{XRAY_SERVICE_URL}/xray/analyze", files=files, data=data, headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    return response.json()
```

- [ ] **Step 4: Add gateway blocking before simulation and visualization**

```python
def ensure_xray_ready_for_pipeline(patient_state: Dict[str, Any]) -> None:
    if patient_state.get("review_required"):
        raise HTTPException(status_code=422, detail="X光分析结果需要人工复核，已禁止进入模拟与三维渲染")
    if patient_state.get("image_quality_score", 0.0) < 0.7:
        raise HTTPException(status_code=422, detail="X光图像质量不足，已禁止进入模拟与三维渲染")
```

```python
xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
patient_state = xray_result["patient_state"]
ensure_xray_ready_for_pipeline(patient_state)
return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
```

- [ ] **Step 5: Update workflow form parameters for both endpoints**

```python
coronal_xray_file: Optional[UploadFile] = File(None)
sagittal_xray_file: Optional[UploadFile] = File(None)

if workflow_type == "xray_only" and (coronal_xray_file is None or sagittal_xray_file is None):
    raise HTTPException(status_code=422, detail="仅 X光 工作流必须同时上传冠状位和矢状位 X光")
if workflow_type == "multimodal" and (pdf_file is None or coronal_xray_file is None or sagittal_xray_file is None):
    raise HTTPException(status_code=422, detail="联合工作流必须同时上传 PDF、冠状位 X光 和矢状位 X光")
```

- [ ] **Step 6: Run gateway tests to verify they pass**

Run: `python -m pytest tests\test_workflow_xray_only.py tests\test_workflow_pdf_and_multimodal.py tests\test_gateway_xray_quality_blocking.py -q`

Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add services/report-gateway/src/main.py tests/test_workflow_xray_only.py tests/test_workflow_pdf_and_multimodal.py tests/test_gateway_xray_quality_blocking.py
git commit -m "feat: block low-quality dual-view xray workflows"
```

## Task 4: Update The Frontend Upload Contract

**Files:**
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\services\report-gateway\src\static\index.html`

- [ ] **Step 1: Add a failing contract check in the existing support markup test area**

```python
def test_frontend_uses_dual_xray_upload_fields():
    html = Path("services/report-gateway/src/static/index.html").read_text(encoding="utf-8")
    assert 'id="coronal-xray-upload"' in html
    assert 'id="sagittal-xray-upload"' in html
    assert 'formData.append("coronal_xray_file"' in html
    assert 'formData.append("sagittal_xray_file"' in html
    assert 'formData.append("xray_file"' not in html
```

- [ ] **Step 2: Run the markup test to verify failure**

Run: `python -m pytest tests\test_workflow_support_files.py -q`

Expected: FAIL because the frontend still uses a single `xray_file`.

- [ ] **Step 3: Update the HTML inputs**

```html
<label for="coronal-xray-upload">冠状位 X光</label>
<input id="coronal-xray-upload" type="file" accept=".png,.jpg,.jpeg,.dcm,.heic,.heif" />

<label for="sagittal-xray-upload">矢状位 X光</label>
<input id="sagittal-xray-upload" type="file" accept=".png,.jpg,.jpeg,.dcm,.heic,.heif" />
```

- [ ] **Step 4: Update request assembly in both workflow submission paths**

```javascript
const coronalXrayFile = document.getElementById("coronal-xray-upload").files[0];
const sagittalXrayFile = document.getElementById("sagittal-xray-upload").files[0];

if (coronalXrayFile) {
    formData.append("coronal_xray_file", coronalXrayFile);
}
if (sagittalXrayFile) {
    formData.append("sagittal_xray_file", sagittalXrayFile);
}
```

- [ ] **Step 5: Run the markup test to verify it passes**

Run: `python -m pytest tests\test_workflow_support_files.py -q`

Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add services/report-gateway/src/static/index.html tests/test_workflow_support_files.py
git commit -m "feat: require dual xray uploads in frontend"
```

## Task 5: Run Final Regression Coverage And Smoke Checks

**Files:**
- Modify: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_support_files.py` if needed for new contract checks
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_analyzer.py`
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_analyzer_enhanced.py`
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_invalid_inputs.py`
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_xray_endpoint.py`
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_xray_only.py`
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_workflow_pdf_and_multimodal.py`
- Test: `d:\workspace\新建文件夹 (2)\Digital_Twin_Project\tests\test_gateway_xray_quality_blocking.py`

- [ ] **Step 1: Run the focused regression suite**

Run: `python -m pytest tests\test_xray_analyzer.py tests\test_xray_analyzer_enhanced.py tests\test_xray_invalid_inputs.py tests\test_xray_endpoint.py tests\test_workflow_xray_only.py tests\test_workflow_pdf_and_multimodal.py tests\test_gateway_xray_quality_blocking.py tests\test_workflow_support_files.py -q`

Expected: PASS

- [ ] **Step 2: Run diagnostics on edited files and fix any new errors**

Run:

```bash
# Use IDE diagnostics tooling after edits complete
```

Expected: no new diagnostics in:

- `services/xray-analysis-service/src/analyzer.py`
- `services/xray-analysis-service/src/main.py`
- `services/report-gateway/src/main.py`
- `services/report-gateway/src/static/index.html`

- [ ] **Step 3: Smoke-test the standard startup path**

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File .\start_services.ps1`

Expected:

- gateway health passes on `http://127.0.0.1:8000/health`
- xray service health passes on `http://127.0.0.1:8005/health`

- [ ] **Step 4: Manual negative-path smoke check**

Run a browser or API request with blank coronal and sagittal images.

Expected:

- `/xray/analyze` returns `422`
- `/workflow/analyze` with `xray_only` returns `422`
- no simulation or 3D chart response is produced

- [ ] **Step 5: Commit**

```bash
git add tests services
git commit -m "test: cover dual-view xray validation flow"
```

## Spec Coverage Check

- Dual-view requirement for both `xray_only` and `multimodal`: covered in Tasks 2, 3, and 4.
- Hard rejection for blank, black, white, and noise images: covered in Task 1 tests and analyzer validation.
- Removal of fallback `cobb_angle` generation and fixed confidence: covered in Task 1 implementation steps.
- Gateway blocking on low quality or `review_required`: covered in Task 3.
- Regression coverage across analyzer, endpoint, gateway, and frontend contract: covered in Tasks 1 through 5.

## Placeholder Scan

- No `TODO`, `TBD`, or deferred implementation notes remain.
- Every code-changing step includes concrete example code.
- Every validation step includes an exact command and expected result.

## Type Consistency Check

- Frontend field names consistently use `coronal_xray_file` and `sagittal_xray_file`.
- X-ray endpoint field names consistently use `coronal_file` and `sagittal_file`.
- Analyzer method signature consistently uses `coronal_path` and `sagittal_path`.
- Gateway quality checks consistently use `review_required` and `image_quality_score`.
