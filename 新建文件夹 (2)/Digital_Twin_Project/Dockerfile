# Digital Twin Service - 单容器部署
# 所有服务打包到一个容器，只对外暴露 9997 端口

FROM python:3.12-slim

# 安装系统依赖（OCR/X-Ray 服务需要）
RUN apt-get update && apt-get install -y \
    curl \
    libgl1-mesa-glx \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# 设置工作目录
WORKDIR /app

# 复制所有服务的 requirements.txt 并合并安装
COPY services/license-service/requirements.txt ./requirements/
COPY services/report-gateway/requirements.txt ./requirements/
COPY services/simulation-service/requirements.txt ./requirements/
COPY services/visualization-service/requirements.txt ./requirements/
COPY services/patient-service/requirements.txt ./requirements/
COPY services/ocr-service/requirements.txt ./requirements/
COPY services/xray-analysis-service/requirements.txt ./requirements/
COPY services/ct-analysis-service/requirements.txt ./requirements/

# 合并并安装所有依赖（去重）
RUN cat requirements/*.txt | sort | uniq > all_requirements.txt && \
    pip install --no-cache-dir -r all_requirements.txt && \
    rm -rf requirements all_requirements.txt

# 复制所有服务代码
COPY services/ ./services/

# 复制启动脚本
COPY start_all.py ./start_all.py
COPY start_all_docker.py ./start_all_docker.py

# 创建必要的目录
RUN mkdir -p /app/data/license \
             /app/data/users \
             /app/data/patients \
             /app/data/extracted_data \
             /app/data/output \
             /app/data/source_data \
             /app/data/logs \
             /app/data/timeseries_output

# 暴露唯一端口（Gateway）
EXPOSE 9997

# 使用 Docker 专用启动脚本
CMD ["python", "-u", "start_all_docker.py"]