# 펀더멘털 데이터 레이어 백필 실행

Phase 0 데이터 레이어(ADR [0006-point-in-time-fundamentals-data-layer](adr/0006-point-in-time-fundamentals-data-layer.md) /
spec [2026-07-23-fundamentals-data-layer-design](specs/2026-07-23-fundamentals-data-layer-design.md)) 1회성 백필.

`app/worker/fundamental/backfill.py`가 유니버스 빌드 → 재무·배당 백필 → 월봉 가격 백필을 순서대로 실행한다.
모든 upsert가 멱등이라 재실행해도 안전하다.

## 사전 준비
- **DART API 키**: `settings.dart_api_key` (기존 disclosure 수집과 동일 키, `.env`에 이미 설정되어 있어야 함)
- **KIS 실전 키**: `KIS_IS_REAL=true` 모드의 인증 정보(시세·시가총액 조회에 사용). `create_kis_stock`이 Redis에 저장된 현재 거래 모드를 그대로 따르므로, 모의투자 모드로 떠 있으면 모의 시세로 백필된다 — 실행 전 거래 모드를 확인할 것.
- Redis, PostgreSQL 기동 상태(`docker compose up -d postgres redis` 또는 운영 컨테이너 상시 기동)

## 실행
```bash
# 마이그레이션 (CI가 main push 시 자동 적용하지만, 수동으로 먼저 확인하려면)
docker exec auto-stock-api alembic upgrade head

# 백필 (유니버스 → 재무·배당 → 월봉), 기본 top_n=300, start_year=2015
docker exec auto-stock-trading python -m app.worker.fundamental.backfill
```

`main(top_n=300, start_year=2015)`은 인자를 바꿔 재실행할 수 있다(예: 스모크 테스트로 소규모 재실행):
```bash
docker exec auto-stock-trading python -c "
import asyncio
from app.worker.fundamental.backfill import main
asyncio.run(main(top_n=20, start_year=2023))
"
```

## 규모/시간 (top_n=300, start_year=2015 기준 추정)
- ① 유니버스: 상장사 전수 시총 조회, KIS 호출 ~2,500회(동시성 10 세마포어, 초당 한도 고려 시 약 2~3분)
- ② 재무·배당: 300종목 × (2015~현재 연도 수) × 4보고서(사업/반기/1Q/3Q) ≈ 1만 건 안팎의 DART 호출(요청 간 0.1초 스로틀 포함, DART 일 2만 호출 한도 내). 종목당 실패는 롤백 후 경고 로그만 남기고 계속 진행.
- ③ 월봉: 300종목 × 종목당 1~2회 KIS 호출 ≈ 수백 회, 수 분 내 완료

세 단계 모두 종목(또는 종목×연도×보고서) 단위로 즉시 커밋하므로 중간에 중단돼도 이미 처리된 부분은 남고, 재실행 시 멱등 upsert가 나머지를 이어서 채운다.

## 검증
```sql
-- 유니버스: top_n에 근접한 건수(파생ETF·시총 미조회 종목 제외로 다소 적을 수 있음)
SELECT count(*) FROM fundamental_universe WHERE is_active;

-- 재무 원천 라인(계정 단위)
SELECT count(*) FROM financial_statement;

-- 파생 비율(종목×연도×보고서 단위)
SELECT count(*) FROM fundamental_ratio;

-- 배당(종목×연도, 사업보고서 기준 연 1회)
SELECT count(*) FROM dividend;

-- 월봉 가격 커버리지
SELECT count(DISTINCT stock_code) FROM price_monthly;

-- point-in-time 확인: 특정 기준일(2020-01-01)에 조회 가능한 최신 사업보고서 재무비율
SELECT stock_code, bsns_year, roe, debt_ratio, rcept_dt
  FROM fundamental_ratio
 WHERE reprt_code = '11011' AND rcept_dt <= '20200101'
 ORDER BY stock_code LIMIT 5;
```

## caveat
- **생존편향**: 유니버스는 백필 실행 시점의 시총 상위 300종목을 고정 스냅샷으로 사용한다(과거 상장폐지·편입/편출 종목 미반영). 과거 특정 시점 기준으로는 낙관적 상한(optimistic upper bound)으로 해석해야 하며, 이 데이터로 산출한 백테스트 성과는 실제보다 유리하게 나올 수 있다.
- **rcept_dt(공시일)**: v1은 실제 공시일 대신 보수적 공시 지연 기본값을 사용한다(사업보고서=다음해 4/1, 반기=당해 8/15, 1Q=5/15, 3Q=11/15). point-in-time 조회(`get_latest_ratio_asof`)가 실제보다 늦게 데이터를 "보이게" 하므로 룩어헤드 편향 방향은 안전측(보수적)이나, 실제 공시일보다 정보 반영이 늦어 신호가 무뎌질 수 있다. 정교화(DART 실제 접수일 사용)는 후속 과제.
- **수정주가 검증 미완료**: `price_backfill`이 KIS 월봉 조회 시 `fid_org_adj_prc`(수정주가 반영) 플래그를 사용하지만, 이 플래그가 실제로 액면분할/무상증자 같은 이벤트를 올바르게 반영하는지는 **서버에서 1회성 실측 검증이 아직 안 됐다**. 백필 실행 후 반드시 다음을 확인할 것:
  - 삼성전자(005930)는 2018-05-04 50:1 액면분할이 있었다. `price_monthly`에서 005930의 2018-04와 2018-05 종가를 비교했을 때, 수정주가가 정상 반영됐다면 두 달치 종가가 (분할 조정 후) 연속적으로 이어져야 한다(예: 2018-04 종가가 분할 후 가격 스케일로 나타나야 함 — 미조정이면 2018-04가 2018-05 대비 약 50배로 튀는 단절이 보인다).
  - 이 검증이 끝나기 전까지 가격 기반 지표(PBR, 시총 등 가격 의존 파생값)는 특히 2000년대~2018년 사이 분할·병합 이력이 있는 종목에서 신뢰하지 말 것.
