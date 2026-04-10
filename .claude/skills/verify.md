---
name: verify
description: 백엔드 + 프론트엔드 전체 검증 (lint, typecheck, test, build). 구현 완료 후 커밋 전에 실행하여 품질 확인.
---

# Verify

모든 검증을 순서대로 실행하고 결과를 보고한다.

## 실행 순서

```bash
# 1. Backend lint
cd backend && python3 -m ruff check app/ tests/

# 2. Backend typecheck
cd backend && python3 -m mypy app/

# 3. Backend test
cd backend && python3 -m pytest tests/ --ignore=tests/kis_client --ignore=tests/screener -v

# 4. Frontend lint
cd frontend && npm run lint

# 5. Frontend build
cd frontend && npm run build
```

## 보고 형식

각 단계 결과를 표로 정리:

| 단계 | 결과 | 비고 |
|------|------|------|
| ruff check | ✓/✗ | 에러 수 |
| mypy | ✓/✗ | 에러 수 |
| pytest | ✓/✗ | 통과/실패 수 |
| eslint | ✓/✗ | 에러 수 |
| build | ✓/✗ | |

실패 항목이 있으면 원인과 수정 방안을 함께 제시한다.
