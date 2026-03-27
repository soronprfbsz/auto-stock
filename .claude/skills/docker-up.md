---
name: docker-up
description: Docker Compose 서비스 시작 (전체 또는 특정 서비스)
---

# Docker Compose Up

## Usage
- `/docker-up` - 전체 서비스
- `/docker-up postgres redis` - 특정 서비스만

## Steps
1. `docker compose up -d {args}`
2. `docker compose ps`로 상태 확인
3. unhealthy 서비스가 있으면 `docker compose logs {service}`로 원인 파악
