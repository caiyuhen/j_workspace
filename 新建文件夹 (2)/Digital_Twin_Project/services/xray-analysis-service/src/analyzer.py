from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

try:
    import pydicom
except ImportError:  # pragma: no cover
    pydicom = None

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pillow_heif = None


def _smooth_vector(values: np.ndarray, window: int = 5) -> np.ndarray:
    if len(values) < window:
        return values
    kernel = np.ones(window, dtype=np.float32) / window
    return np.convolve(values, kernel, mode="same")


class XRayAnalyzer:
    SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".dcm", ".heic", ".heif"}

    def _load_pixels(self, file_path: Path) -> np.ndarray:
        suffix = file_path.suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg"}:
            image = Image.open(file_path).convert("L")
            image = ImageOps.autocontrast(image)
            return np.asarray(image, dtype=np.float32)
        if suffix in {".heic", ".heif"}:
            try:
                image = Image.open(file_path).convert("L")
                image = ImageOps.autocontrast(image)
                return np.asarray(image, dtype=np.float32)
            except Exception as exc:
                raise ValueError("当前环境无法解码 HEIC，请先转换为 PNG 或 JPG 后再上传") from exc
        if suffix == ".dcm":
            if pydicom is None:
                raise ValueError("当前环境未安装 pydicom，无法读取 DICOM")
            ds = pydicom.dcmread(str(file_path))
            pixels = ds.pixel_array.astype(np.float32)
            pixels -= pixels.min()
            if pixels.max() > 0:
                pixels = pixels / pixels.max() * 255.0
            return pixels
        raise ValueError(f"不支持的 X 光文件格式: {suffix}")

    def _validate_suffix(self, file_path: Path, view_name: str) -> None:
        if file_path.suffix.lower() not in self.SUPPORTED_SUFFIXES:
            raise ValueError(f"{view_name}文件格式不受支持")

    def _preprocess(self, pixels: np.ndarray) -> np.ndarray:
        pixels = pixels.astype(np.float32)
        pixels -= pixels.min()
        if pixels.max() > 0:
            pixels = pixels / pixels.max() * 255.0
        return pixels

    def _extract_foreground_mask(self, pixels: np.ndarray) -> np.ndarray:
        threshold = max(float(np.percentile(pixels, 88)), float(pixels.mean() + pixels.std() * 0.35))
        return pixels >= threshold

    def _estimate_centerline(self, mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        height, width = mask.shape[:2]
        sample_rows = np.linspace(0, height - 1, 17).astype(int)
        ys = []
        xs = []
        run_widths = []
        for y in sample_rows:
            row = mask[y].astype(np.int16)
            transitions = np.diff(np.pad(row, (1, 1), mode="constant"))
            starts = np.where(transitions == 1)[0]
            ends = np.where(transitions == -1)[0]
            if len(starts) == 0 or len(ends) == 0:
                continue
            widths = ends - starts
            longest_idx = int(np.argmax(widths))
            run_width = int(widths[longest_idx])
            if run_width < 2 or run_width > max(6, int(width * 0.28)):
                continue
            start = starts[longest_idx]
            end = ends[longest_idx] - 1
            ys.append(float(y))
            xs.append(float((start + end) / 2.0))
            run_widths.append(float(run_width))

        ys_array = np.asarray(ys, dtype=np.float32)
        xs_array = _smooth_vector(np.asarray(xs, dtype=np.float32))
        widths_array = np.asarray(run_widths, dtype=np.float32)

        if len(xs_array) >= 8 and len(xs_array) != 17:
            source = np.linspace(0.0, 1.0, len(xs_array))
            target = np.linspace(0.0, 1.0, 17)
            xs_array = np.interp(target, source, xs_array).astype(np.float32)
            ys_array = np.interp(target, source, ys_array).astype(np.float32)
            widths_array = np.interp(target, source, widths_array).astype(np.float32)

        return ys_array, xs_array, widths_array

    def _compute_view_quality(
        self,
        pixel_stddev: float,
        foreground_ratio: float,
        centerline_points: int,
        variation_amplitude: float,
        roughness: float,
        width: int,
    ) -> float:
        contrast_score = min(pixel_stddev / 48.0, 1.0)
        ratio_score = max(0.0, 1.0 - abs(foreground_ratio - 0.08) / 0.08)
        point_score = min(centerline_points / 17.0, 1.0)
        variation_score = min(variation_amplitude / max(width * 0.12, 1.0), 1.0)
        roughness_penalty = min(roughness / max(width * 0.08, 1.0), 1.0)
        score = (
            0.3 * contrast_score
            + 0.2 * ratio_score
            + 0.25 * point_score
            + 0.25 * variation_score
            - 0.2 * roughness_penalty
        )
        return round(float(min(max(score, 0.0), 1.0)), 2)

    def _analyze_view(self, file_path: Path, expected_view: str) -> Dict[str, Any]:
        view_label = "冠状位X光" if expected_view == "coronal" else "矢状位X光"
        self._validate_suffix(file_path, view_label)
        pixels = self._preprocess(self._load_pixels(file_path))
        mask = self._extract_foreground_mask(pixels)
        _, centerline_xs, run_widths = self._estimate_centerline(mask)
        height, width = pixels.shape[:2]
        foreground_ratio = float(mask.mean()) if mask.size else 0.0
        pixel_stddev = float(np.std(pixels))
        centerline_points = int(len(centerline_xs))

        if foreground_ratio < 0.01 or foreground_ratio > 0.75:
            raise ValueError(f"{view_label}无有效脊柱结构")
        if pixel_stddev < 8.0:
            raise ValueError(f"{view_label}无有效脊柱结构")
        if centerline_points < 8:
            raise ValueError(f"{view_label}无有效脊柱结构")

        image_center = width / 2.0
        offsets_array = (centerline_xs - image_center) / max(width, 1) * 100.0
        variation_amplitude = float(np.ptp(centerline_xs))
        roughness = float(np.mean(np.abs(np.diff(centerline_xs)))) if centerline_points > 1 else float("inf")
        average_run_width = float(np.mean(run_widths)) if len(run_widths) else 0.0

        if variation_amplitude < 6.0:
            raise ValueError(f"{view_label}无有效脊柱结构")
        if average_run_width < 3.5:
            raise ValueError(f"{view_label}图像质量不足")
        if roughness > max(width * 0.08, 8.0):
            raise ValueError(f"{view_label}图像质量不足")

        quality_score = self._compute_view_quality(
            pixel_stddev=pixel_stddev,
            foreground_ratio=foreground_ratio,
            centerline_points=centerline_points,
            variation_amplitude=variation_amplitude,
            roughness=roughness,
            width=width,
        )

        if quality_score < 0.45:
            raise ValueError(f"{view_label}图像质量不足")

        return {
            "pixels": pixels,
            "width": int(width),
            "height": int(height),
            "offsets": offsets_array,
            "quality_score": quality_score,
            "meta": {
                "format": file_path.suffix.lower(),
                "width": int(width),
                "height": int(height),
                "foreground_ratio": round(foreground_ratio, 4),
                "pixel_stddev": round(pixel_stddev, 2),
                "centerline_points": centerline_points,
                "variation_amplitude": round(variation_amplitude, 2),
                "average_run_width": round(average_run_width, 2),
                "quality_score": quality_score,
            },
        }

    def _build_patient_state(
        self,
        coronal: Dict[str, Any],
        sagittal: Dict[str, Any],
        patient_name: Optional[str],
    ) -> Dict[str, Any]:
        coronal_offsets = coronal["offsets"].round(2).tolist()
        sagittal_profile = (sagittal["offsets"] * 1.1).round(2).tolist()

        cobb_angle = round(float(np.ptp(coronal["offsets"]) * 1.15), 1)
        kyphosis_max = round(float(max(np.max(sagittal["offsets"]), 0.0) * 1.8), 1)
        lordosis_max = round(float(max(abs(np.min(sagittal["offsets"])), 0.0) * 1.8), 1)

        if cobb_angle <= 0 or kyphosis_max <= 0 or lordosis_max <= 0:
            raise ValueError("双视图关键指标提取失败")

        coronal_quality = coronal["quality_score"]
        sagittal_quality = sagittal["quality_score"]
        quality_penalty = abs(coronal_quality - sagittal_quality) * 0.25
        image_quality_score = round(max(0.0, min(coronal_quality, sagittal_quality) - quality_penalty), 2)

        rotation_base = np.abs(np.asarray(coronal_offsets, dtype=np.float32)) * 0.22
        sagittal_factor = min(1.2, max(0.4, (kyphosis_max + lordosis_max) / 40.0))
        vertebral_rotation = (rotation_base * sagittal_factor).round(2).tolist()

        confidence = {
            "overall": image_quality_score,
            "cobb_angle": round(coronal_quality, 2),
            "kyphosis_max": round(sagittal_quality, 2),
            "lordosis_max": round(sagittal_quality, 2),
        }

        return {
            "name": patient_name,
            "data_source": "xray",
            "metrics": {
                "cobb_angle": cobb_angle,
                "kyphosis_max": kyphosis_max,
                "lordosis_max": lordosis_max,
            },
            "curve_data": {
                "vertebral_rotation": vertebral_rotation,
                "coronal_offsets": coronal_offsets,
                "sagittal_profile": sagittal_profile,
            },
            "confidence": confidence,
            "review_required": image_quality_score < 0.7,
            "image_quality_score": image_quality_score,
            "analysis_meta": {
                "coronal": coronal["meta"],
                "sagittal": sagittal["meta"],
            },
            "image_meta": {
                "coronal": {
                    "width": coronal["width"],
                    "height": coronal["height"],
                    "format": coronal["meta"]["format"],
                },
                "sagittal": {
                    "width": sagittal["width"],
                    "height": sagittal["height"],
                    "format": sagittal["meta"]["format"],
                },
            },
        }

    def analyze(
        self,
        coronal_path: Path,
        sagittal_path: Path,
        patient_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        coronal = self._analyze_view(coronal_path, expected_view="coronal")
        sagittal = self._analyze_view(sagittal_path, expected_view="sagittal")
        patient_state = self._build_patient_state(coronal=coronal, sagittal=sagittal, patient_name=patient_name)
        return {"status": "success", "patient_state": patient_state}
