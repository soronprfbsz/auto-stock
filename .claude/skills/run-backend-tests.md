---
name: run-backend-tests
description: 백엔드 테스트 실행 (전체 또는 특정 도메인)
---

# Backend Test Runner

## Usage
- `/run-backend-tests` - 전체 테스트
- `/run-backend-tests trade` - 특정 도메인 테스트

## Steps
1. `cd backend`
2. 인자가 있으면: `pytest tests/{arg}/ -v --tb=short`
3. 인자가 없으면: `pytest tests/ -v --tb=short`
4. 실패한 테스트가 있으면 원인 분석 후 수정 제안
