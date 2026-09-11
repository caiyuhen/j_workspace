import json
import math
import pathlib
import tempfile
import urllib.error
import urllib.request
import uuid

import numpy as np
from PIL import Image


def create_coronal(path: pathlib.Path) -> None:
    canvas = np.zeros((240, 120), dtype=np.uint8)
    for y in range(20, 220):
        x = int(60 + 15 * math.sin((y - 20) / 30.0))
        canvas[y, max(0, x - 2) : min(120, x + 3)] = 220
    Image.fromarray(canvas).save(path)


def create_sagittal(path: pathlib.Path) -> None:
    canvas = np.zeros((240, 120), dtype=np.uint8)
    for y in range(20, 220):
        x = int(60 + 10 * math.sin((y - 20) / 45.0))
        canvas[y, max(0, x - 2) : min(120, x + 4)] = 215
    Image.fromarray(canvas).save(path)


def build_multipart(fields, files, boundary: str) -> bytes:
    parts = []
    for key, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n".encode("utf-8")
        )
        parts.append(str(value).encode("utf-8"))
        parts.append(b"\r\n")
    for field, filename, content_type, content in files:
        parts.append(
            (
                f"--{boundary}\r\n"
                f"Content-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
        )
        parts.append(content)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts)


def main() -> None:
    login_req = urllib.request.Request(
        "http://127.0.0.1:8000/api/auth/login",
        data=json.dumps({"username": "admin", "password": "admin123"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(login_req, timeout=20) as response:
        token = json.loads(response.read().decode("utf-8"))["access_token"]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = pathlib.Path(tmpdir)
        coronal = tmp_path / "coronal.png"
        sagittal = tmp_path / "sagittal.png"
        create_coronal(coronal)
        create_sagittal(sagittal)

        boundary = "----WebKitFormBoundary" + uuid.uuid4().hex
        body = build_multipart(
            {
                "source_type": "xray_only",
                "duration": "24",
                "compliance": "0.9",
                "patient_name": "按钮测试患者",
            },
            [
                ("coronal_xray_file", "coronal.png", "image/png", coronal.read_bytes()),
                ("sagittal_xray_file", "sagittal.png", "image/png", sagittal.read_bytes()),
            ],
            boundary,
        )

        compare_req = urllib.request.Request(
            "http://127.0.0.1:8000/workflow/compare",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {token}",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(compare_req, timeout=120) as response:
                text = response.read().decode("utf-8", errors="replace")
                print("STATUS", response.status)
                print(text[:4000])
        except urllib.error.HTTPError as error:
            print("HTTP", error.code)
            print(error.read().decode("utf-8", errors="replace")[:4000])
        except Exception as error:
            print("ERROR", repr(error))


if __name__ == "__main__":
    main()
