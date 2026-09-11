import requests
from PIL import Image

# Create valid empty images
img = Image.new('RGB', (100, 100), color = 'white')
img.save('dummy1.png')
img.save('dummy2.png')

url = "http://127.0.0.1:8000/workflow/compare"

data = {
    "source_type": "xray_only",
    "duration": 24,
    "compliance": 0.9,
    "patient_name": "TestPatient",
}

files = {
    "coronal_xray_file": ("coronal_test.png", open("coronal_test.png", "rb"), "image/png"),
    "sagittal_xray_file": ("sagittal_test.png", open("sagittal_test.png", "rb"), "image/png"),
}

headers = {}

try:
    login_resp = requests.post("http://127.0.0.1:8000/api/auth/login", json={"username": "admin", "password": "admin123"})
    if login_resp.status_code == 200:
        token = login_resp.json().get("access_token")
        headers["Authorization"] = f"Bearer {token}"
        print("Logged in successfully.")

    resp = requests.post(url, data=data, files=files, headers=headers)
    print(f"Status Code: {resp.status_code}")
    print(f"Response: {resp.text}")
except Exception as e:
    print(f"Error: {e}")
