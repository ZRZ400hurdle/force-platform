# 力台工作台 · 云端部署镜像（魔搭 ModelScope 创空间 / 任意 Docker 主机）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/app \
    TZ=Asia/Shanghai \
    FP_HOST=0.0.0.0 \
    FP_PORT=7860 \
    FP_RESEARCH=1 \
    FP_ORIGIN=*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

COPY app ./app
COPY sample_data ./sample_data
RUN mkdir -p /app/data && chmod -R 777 /app/data

EXPOSE 7860
CMD ["python", "-m", "backend.server"]
