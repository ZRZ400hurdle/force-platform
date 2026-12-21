# 力台工作台 · 对外公开演示容器镜像（默认仅启用无状态计算/演示网关，不加载或暴露真实队伍数据库）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/app \
    TZ=Asia/Shanghai \
    FP_HOST=0.0.0.0 \
    FP_PORT=7860 \
    FP_MODE=public_demo \
    FP_RESEARCH=0

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

COPY app ./app
COPY sample_data ./sample_data
RUN mkdir -p /app/data && chmod -R 755 /app/data

EXPOSE 7860
CMD ["python", "-m", "backend.server"]
