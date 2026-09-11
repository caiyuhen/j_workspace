import subprocess
import sys

subprocess.Popen(
    [r'C:\Users\Administrator\AppData\Local\Programs\Python\Python314\python.exe', r'D:\d\sql\translate_concepts.py'],
    creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
)
