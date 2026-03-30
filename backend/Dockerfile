FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

# uv 설치
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# 시스템 Python에 직접 설치 (컨테이너이므로 venv 불필요)
ENV UV_SYSTEM_PYTHON=1

# 의존성 캐시 레이어 (소스 변경 시 재설치 방지)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 소스 복사
COPY . .

EXPOSE 8000
