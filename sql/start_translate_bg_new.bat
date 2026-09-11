@echo off
start "OMOP 翻译脚本" /B "C:\Users\Administrator\AppData\Local\Programs\Python\Python314\python.exe" "D:\d\sql\translate_concepts.py" >> "D:\d\sql\translate_progress.log" 2>&1
echo Script started at %date% %time%
