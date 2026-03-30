FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

# uv 설치
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# 의존성 캐시 레이어
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# venv의 bin을 PATH에 추가
ENV PATH="/app/.venv/bin:$PATH"

# 소스 복사
COPY . .

EXPOSE 8000
