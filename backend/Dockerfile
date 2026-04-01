FROM python:3.13-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

# uv 설치
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# 시스템 python을 /usr/bin/python3에도 링크 (uv venv shebang 호환)
RUN ln -sf /usr/local/bin/python3 /usr/bin/python3

# 의존성 캐시 레이어
COPY pyproject.toml uv.lock ./
RUN uv venv && uv sync --frozen --no-dev --no-install-project

# venv 스크립트 shebang 수정 (호스트 경로 → 컨테이너 경로)
RUN find /app/.venv/bin -type f -exec sed -i '1s|^#!.*/python[0-9.]*$|#!/app/.venv/bin/python3|' {} +

# 환경변수
ENV VIRTUAL_ENV="/app/.venv"
ENV PATH="/app/.venv/bin:${PATH}"

# 소스 복사
COPY . .

EXPOSE 8000
