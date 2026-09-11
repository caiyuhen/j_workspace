import subprocess
import sys

python_path = r"C:\Users\Administrator\AppData\Local\Programs\Python\Python314\python.exe"
script_path = r"D:\d\sql\translate_concepts.py"
log_path = r"D:\d\sql\translate_progress.log"

subprocess.Popen(
    [python_path, script_path],
    cwd="D:\d\sql",
    stdout=open(log_path, "a"),
    stderr=subprocess.STDOUT
)

print(f"Translation script started with Python 314")
print(f"Script: {script_path}")
print(f"Log: {log_path}")
