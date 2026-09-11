# X-Ray Dual-View Validation And Workflow Blocking Design

## Background

The current X-ray flow accepts a single uploaded image and always tries to derive a `patient_state`, even when the image is blank, pure black, pure white, or otherwise lacks meaningful spine structure. Because downstream services only require a structurally complete `patient_state`, invalid X-ray uploads can still produce simulation results and 3D visualization output.

This design changes the X-ray workflow from permissive single-image inference to a strict dual-view validation pipeline. Both coronal and sagittal X-ray images become mandatory for X-ray based workflows, invalid image content is rejected early, and low-quality X-ray analysis is prevented from reaching simulation and visualization.

## Goals

- Require both coronal and sagittal X-ray images for `xray_only` and `multimodal` workflows.
- Reject uploads that are not valid X-ray-like image inputs or do not contain enough usable structure.
- Remove default medical-value fallbacks that create synthetic metrics for invalid images.
- Compute confidence from actual image quality and extraction signals instead of returning a fixed constant.
- Stop workflow execution before simulation and 3D rendering when X-ray quality is insufficient or manual review is required.
- Add regression coverage for blank, pure black, pure white, and random noise images.

## Non-Goals

- Building a true medical X-ray classifier.
- Adding machine-learning based anatomical detection.
- Preserving backward compatibility with the old single-file X-ray upload contract.

## Scope

This change touches four areas:

1. Frontend upload UI and request payload shape.
2. Report gateway workflow validation and X-ray orchestration.
3. X-ray analysis service input contract, extraction heuristics, quality scoring, and failure behavior.
4. Automated tests across service and workflow boundaries.

## User-Facing Behavior

### Workflow Input Rules

- `xray_only` requires both `coronal_xray_file` and `sagittal_xray_file`.
- `multimodal` requires `pdf_file`, `coronal_xray_file`, and `sagittal_xray_file`.
- Missing either X-ray image returns HTTP `422`.
- The old single-file field `xray_file` is no longer accepted as a successful path.

### Failure Rules

- If either X-ray image cannot be decoded, fails format checks, fails content checks, or fails structure validation, the X-ray request returns HTTP `422`.
- If X-ray analysis succeeds but quality remains below threshold or `review_required` is `True`, the gateway rejects the workflow before simulation and 3D rendering.
- Failure responses provide explicit reason text, for example:
  - `冠状位X光缺失`
  - `矢状位X光缺失`
  - `冠状位无有效脊柱结构`
  - `矢状位图像质量不足`

## API Contract Changes

### Frontend -> Gateway

The frontend sends:

- `coronal_xray_file`
- `sagittal_xray_file`
- `pdf_file` when applicable
- existing text fields such as `workflow_type`, `patient_name`, `phone`, and treatment fields

### Gateway -> X-Ray Service

The gateway calls `/xray/analyze` with:

- `coronal_file`
- `sagittal_file`
- optional `patient_name`

The X-ray service is responsible for validating both images, extracting per-view signals, and merging them into one final `patient_state`.

### X-Ray Success Response

The X-ray service returns:

- `status: "success"`
- `patient_state`

The `patient_state` contains:

- `metrics.cobb_angle` from coronal analysis
- `metrics.kyphosis_max` from sagittal analysis
- `metrics.lordosis_max` from sagittal analysis
- `curve_data.coronal_offsets` from coronal analysis
- `curve_data.sagittal_profile` from sagittal analysis
- `curve_data.vertebral_rotation` from combined heuristics
- `confidence` as a real-valued confidence object derived from extraction quality
- `image_quality_score` as an aggregated dual-view score
- `review_required`
- `analysis_meta` with separate `coronal` and `sagittal` sections

### X-Ray Failure Response

The X-ray service returns HTTP `422` with a clear failure reason when:

- a required file is missing
- uploaded content cannot be decoded
- the file does not satisfy view-specific requirements
- either image fails structure validation
- required extracted metrics cannot be computed

No synthetic `patient_state` is returned on failure.

## Architecture

### Frontend

Update the workflow upload UI to replace the current single X-ray file input with two explicit inputs:

- coronal X-ray
- sagittal X-ray

Form submission logic switches from `xray_file` to `coronal_xray_file` and `sagittal_xray_file`. Validation messaging should clearly explain that both views are required for X-ray-based analysis.

### Report Gateway

The gateway remains the workflow orchestrator but no longer treats X-ray analysis as a permissive upstream step.

Gateway responsibilities:

- validate required upload fields by workflow type
- forward both X-ray files to the X-ray service
- stop the workflow when X-ray service returns HTTP `422`
- stop the workflow when successful X-ray output still indicates low quality or review requirement
- only call simulation and visualization when X-ray quality passes threshold and manual review is not required

This applies to both `/workflow/analyze` and `/workflow/compare` paths that depend on uploaded X-ray input.

### X-Ray Analysis Service

The X-ray service becomes the single source of truth for:

- dual-view upload contract
- file decodability checks
- per-view structure validation
- metric extraction
- confidence scoring
- dual-view quality aggregation

It should not silently synthesize medically meaningful metrics for invalid content.

## Detailed Analysis Rules

### 1. File Acceptance

Accepted image types remain limited to supported image formats already used by the service. Both uploads must:

- have a supported extension
- be decodable into grayscale pixel arrays
- have non-trivial image dimensions

If decoding fails, return HTTP `422`.

### 2. View Identity

The request contract supplies semantic view identity through field names:

- `coronal_file`
- `sagittal_file`

The analyzer should still include view metadata in `analysis_meta`, but it should not rely on filename guessing as the primary source of truth. Filename-derived hints may be retained as diagnostics only.

### 3. Hard Structure Validation

Each image is evaluated independently before any metric generation.

Per-view validation signals:

- grayscale standard deviation
- foreground ratio
- valid centerline sample count
- centerline variation amplitude

Hard reject conditions:

- foreground ratio too low
- foreground ratio too high
- grayscale standard deviation below threshold
- centerline valid points below threshold
- centerline variation amplitude below threshold

If any hard reject condition is met for either view, return HTTP `422`.

### 4. Metric Generation Rules

Coronal image produces:

- `cobb_angle`
- `coronal_offsets`
- coronal contribution to `vertebral_rotation`

Sagittal image produces:

- `kyphosis_max`
- `lordosis_max`
- `sagittal_profile`

Combined output produces:

- final `vertebral_rotation`
- aggregate confidence
- aggregate quality score
- `review_required`

Important rule: no fallback floor values such as `12.0` for Cobb angle or synthetic defaults for other core metrics when extraction is invalid. If required features cannot be computed from the relevant view, the analysis fails.

## Confidence And Quality Model

### Per-View Quality

Each view gets a quality score based on:

- normalized grayscale variance
- acceptable foreground occupancy
- centerline point coverage
- centerline variation strength

### Aggregate Quality

Final `image_quality_score` is computed from both views with worst-case bias:

- start from the lower of the two per-view scores
- apply additional penalty when the two views show inconsistent extraction strength or suspiciously weak geometry

This prevents a good image from masking a bad companion image.

### Confidence

`confidence` is computed from real extraction signals rather than a fixed constant.

Recommended structure:

```json
{
  "overall": 0.0,
  "cobb_angle": 0.0,
  "kyphosis_max": 0.0,
  "lordosis_max": 0.0
}
```

Confidence should decrease when:

- either view is near hard-reject thresholds
- centerline point coverage is weak
- geometric variation is weak
- dual-view quality is imbalanced

### Review Flag

`review_required` becomes `True` when:

- aggregate quality score is below the gateway acceptance threshold
- any per-view quality is marginal
- extraction consistency indicates uncertainty even if hard reject thresholds are not crossed

## Data Shape

Successful X-ray analysis returns:

```json
{
  "status": "success",
  "patient_state": {
    "name": null,
    "data_source": "xray",
    "metrics": {
      "cobb_angle": 0.0,
      "kyphosis_max": 0.0,
      "lordosis_max": 0.0
    },
    "curve_data": {
      "vertebral_rotation": [],
      "coronal_offsets": [],
      "sagittal_profile": []
    },
    "confidence": {
      "overall": 0.0,
      "cobb_angle": 0.0,
      "kyphosis_max": 0.0,
      "lordosis_max": 0.0
    },
    "review_required": false,
    "image_quality_score": 0.0,
    "analysis_meta": {
      "coronal": {
        "format": ".png",
        "width": 0,
        "height": 0,
        "foreground_ratio": 0.0,
        "pixel_stddev": 0.0,
        "centerline_points": 0,
        "variation_amplitude": 0.0,
        "quality_score": 0.0
      },
      "sagittal": {
        "format": ".png",
        "width": 0,
        "height": 0,
        "foreground_ratio": 0.0,
        "pixel_stddev": 0.0,
        "centerline_points": 0,
        "variation_amplitude": 0.0,
        "quality_score": 0.0
      }
    }
  }
}
```

Failure responses should be lean and explanatory, for example:

```json
{
  "detail": "冠状位无有效脊柱结构"
}
```

## Gateway Blocking Rules

The gateway must refuse to call simulation and visualization when any of the following are true:

- X-ray service returns HTTP `422`
- `patient_state.review_required == True`
- `patient_state.image_quality_score < gateway_threshold`

This rule applies to:

- `/workflow/analyze`
- `/workflow/compare`

The gateway should surface the reason back to the frontend rather than attempting degraded downstream behavior.

## Testing Strategy

### X-Ray Analyzer Unit Tests

Add focused tests for:

- dual-view success with valid synthetic coronal and sagittal images
- missing coronal image failure
- missing sagittal image failure
- blank image failure
- pure black image failure
- pure white image failure
- random noise image failure
- no fallback Cobb angle generation on invalid input
- confidence derived from computed quality rather than a fixed literal

### X-Ray Endpoint Tests

Add endpoint tests for:

- new two-file request contract
- HTTP `422` on single-file requests
- HTTP `422` on invalid structure cases
- structured success response on valid dual-view input

### Gateway Workflow Tests

Add workflow tests for:

- `xray_only` rejects requests missing either X-ray file
- `multimodal` rejects requests missing either X-ray file
- gateway does not call simulation when `review_required=True`
- gateway does not call visualization when quality is below threshold
- gateway still passes through successful high-quality X-ray output

### Frontend Contract Checks

Update or add checks ensuring the form submits:

- `coronal_xray_file`
- `sagittal_xray_file`

and no longer treats `xray_file` as a valid success path.

## Migration And Compatibility

This is a deliberate breaking change. Existing clients using the old single-file X-ray contract must be updated. The project should prefer correctness and safety over compatibility for this flow.

## Risks

- Thresholds may initially be too strict and reject borderline but usable images.
- Existing tests and manual workflows that assume one X-ray file will fail until updated.
- Simple heuristic-based X-ray validation still cannot prove an image is medically valid, only that it passes stricter structural sanity checks.

## Mitigations

- Keep thresholds centralized and easy to tune.
- Add synthetic-image coverage for obvious failure modes.
- Log per-view quality metrics and failure reasons for calibration.
- Preserve diagnostic metadata in `analysis_meta` for troubleshooting.

## Implementation Outline

1. Update frontend upload fields and request building.
2. Update gateway workflow endpoints to require and forward both X-ray files.
3. Replace single-image X-ray analysis with dual-view analysis and merge logic.
4. Add hard reject validation before metric generation.
5. Remove default medical fallbacks and fixed confidence literals.
6. Add gateway blocking on low quality and review flag.
7. Expand tests across analyzer, endpoint, and workflow layers.

## Open Questions Resolved

- Dual-view requirement applies to both `xray_only` and `multimodal`.
- Single-image compatibility is intentionally removed.
- Hard reject behavior is preferred over degraded analysis for invalid X-ray structure.
