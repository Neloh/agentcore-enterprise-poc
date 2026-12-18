# AgentCore Runtime requires linux/arm64 images. HTTP protocol: port 8080, /invocations and /ping.
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OTEL_PYTHON_DISTRO=aws_distro OTEL_PYTHON_CONFIGURATOR=aws_configurator

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The knowledge base is NOT baked into the image. It is proprietary and arrives through the EFS mount.
COPY wayfarer ./wayfarer

ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}

RUN useradd --uid 1000 --create-home appuser
USER 1000

EXPOSE 8080
CMD ["opentelemetry-instrument", "python", "-m", "wayfarer.app"]
