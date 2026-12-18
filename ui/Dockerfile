# Wayfarer local UI for the kind cluster. Offline: stub model, mock supplier, in-memory memory.
# Build from the repo root:  docker build -f ui/Dockerfile -t wayfarer-ui:<tag> .
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY ui/requirements.txt /app/ui/requirements.txt
RUN pip install --no-cache-dir -r /app/ui/requirements.txt
COPY services/wayfarer /app/services/wayfarer
COPY knowledge /app/knowledge
COPY ui /app/ui
RUN useradd --uid 1000 --create-home appuser
USER 1000
EXPOSE 8765
CMD ["python", "/app/ui/dev_server.py"]
