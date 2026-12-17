FROM python:3.10-slim

# 时区：APScheduler 按 Asia/Shanghai 调度，zoneinfo 依赖系统 tzdata
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata curl \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# 先装依赖，利用 Docker 层缓存；锁文件与已验证环境版本严格一致
COPY requirements.txt requirements.lock.txt ./
RUN pip install -r requirements.lock.txt

# 应用代码与配置（PROJECT_ROOT 由 __file__ 推导，容器内统一使用 /app）
COPY app ./app
COPY config.yaml ./config.yaml

# 运行期写入目录，由 compose 挂载持久化卷
RUN mkdir -p data/structured data/export data/attachments

EXPOSE 8020

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD curl -fs http://127.0.0.1:8020/healthz || exit 1

# 单 worker：进程内 APScheduler 定时任务与生成幂等锁均要求单实例
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8020"]
