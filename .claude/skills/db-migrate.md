---
name: db-migrate
description: Alembic DB 마이그레이션 생성 및 실행
---

# DB Migration

## Usage
- `/db-migrate` - 최신 마이그레이션 적용
- `/db-migrate "add trade table"` - 새 마이그레이션 생성 후 적용

## Steps
1. `cd backend`
2. 인자가 있으면: `alembic revision --autogenerate -m "{arg}"`
3. `alembic upgrade head`
4. 결과 확인
