# Phase 0 — point-in-time 펀더멘털 데이터 레이어 설계

- 상태: 확정 (2026-07-23)
- 관련: [ADR 0006](../../adr/0006-point-in-time-fundamentals-data-layer.md), [strategy-research.md 장기 가치+퀄리티 후보](../../strategy-research.md)
- 다음 단계: writing-plans(구현 계획) → TDD 구현

## 목적

장기 가치+퀄리티+밸류업 바스켓 전략(strategy-research.md 2026-07-23 후보)의 **룩어헤드
없는 백테스트**를 가능케 하는 데이터 레이어를 구축한다. 현 시스템은 가격/공시/체결
시스템이라 PBR·ROE·재무제표·배당·point-in-time 과거 재무가 전무하다(데이터 점검
2026-07-23). 이 스펙은 **Phase 0(데이터 레이어)만** 다룬다. 전략 로직·백테스트(Phase 1),
AI 필터(Phase 2), 라이브(Phase 3)는 범위 밖이다.

## 스코프: 두 축

데이터 점검에서 드러난 핵심 제약 — `price_history`는 2026-04-22~07-23 **3개월 intraday(틱/분봉)**
뿐, 다년 종가 시계열이 없다. 분기 리밸런싱·다년 백테스트는 펀더멘털만으론 불가하므로
Phase 0는 두 축을 함께 짓는다:

1. **펀더멘털** — DART 재무제표(`fnlttSinglAcntAll`) + 배당(`alotMatter`)
2. **정합되는 장기 종가** — KIS 월봉

## 확정된 설계 결정 (브레인스토밍 2026-07-23)

| 결정 | 선택 | 근거 |
|---|---|---|
| 가격 이력 조달 | **KIS 월봉 백필** | 공식 API·추가 의존성 0·가벼움(월봉 종가 10년×300≈수백 호출). 분기 리밸런싱 검증엔 월봉 충분, 필요 시 일봉 정밀화. |
| 펀더멘털 저장 | **하이브리드** | 정규화 원천(`financial_statement`) + 파생 비율(`fundamental_ratio`). 지표 추가 시 DART 재페치 불필요(원천 보존)·소비 편의. |
| 생존편향 | **단계적: 현재 유니버스 고정 + 편향 명시** | 싼 1차 검증. 낙관 상한에서도 KODEX200 못 이기면 즉시 중단(실제는 더 나쁨). 상한 통과 시에만 엄밀 유니버스에 투자. |
| trading_mode | **없음** | 펀더멘털·가격은 시장 사실, real/mock 무관. |
| 연결/별도 | **CFS(연결) 우선·OFS(별도) 폴백** | 대표 재무. 소형사는 OFS만 존재. |
| 호라이즌 | **2015~현재 목표** | DART `fnlttSinglAcntAll` 커버리지 시작점. 실제 도달 범위는 구현 중 경험적 확인. |
| 리밸런싱 기준 재무 | **v1은 연간 보고서(11011)** | 단순·표준적. 분기 누적금액 TTM 계산은 후속 정밀화. 원천엔 4개 reprt_code 모두 저장해 확장 여지. |

## 테이블 5종 (신규 도메인 `backend/app/domains/fundamental/`)

컨벤션: `app.common.database.Base`, UUID 문자열 PK(`default=lambda: str(uuid4())`),
`DateTime(timezone=True)`+`server_default=func.now()`, 테이블명 단수.

### ① `financial_statement` — 정규화 원천(진실의 원천)
`fnlttSinglAcntAll` 라인아이템을 원형 그대로. **모든 계정을 저장**해 이후 어떤 지표(이자보상배율·
유동비율 등)든 재페치 없이 파생 가능(하이브리드의 핵심 이점).
```
id(UUID PK)
stock_code    String(16)  idx
corp_code     String(8)   idx
bsns_year     String(4)               # "2024"
reprt_code    String(5)               # 11011 사업/11012 반기/11013 1Q/11014 3Q
fs_div        String(3)               # CFS 연결 / OFS 별도
sj_div        String(3)               # BS/IS/CIS/CF
account_id    String(100)             # XBRL id, 표준계정 미사용 시 account_nm 폴백
account_nm    String(200)
thstrm_amount BigInteger  nullable     # 당기금액(콤마 제거·정수화, 결측 null)
rcept_no      String(40)
rcept_dt      String(8)   idx          # 공시일 YYYYMMDD = point-in-time 사용가능 시점
created_at    timestamptz
UNIQUE(stock_code, bsns_year, reprt_code, fs_div, sj_div, account_id)
# 충돌 시 기존 유지(최초 개시 = 원공시 우선). 정정본은 v1 범위 밖(caveat).
```

### ② `fundamental_ratio` — 파생·소비 계층(가격무관 지표), 보고서당 1행
`financial_statement`에서 큐레이트 계정을 뽑아 계산·저장.
```
id(UUID PK)
stock_code          String(16) idx
bsns_year           String(4)
reprt_code          String(5)
fs_div              String(3)
revenue             BigInteger nullable   # 매출액/영업수익
operating_income    BigInteger nullable   # 영업이익
net_income          BigInteger nullable   # 당기순이익
total_equity        BigInteger nullable   # 자본총계
total_liabilities   BigInteger nullable   # 부채총계
operating_cash_flow BigInteger nullable   # 영업활동현금흐름 (CF, 전체재무제표에만 존재)
shares_outstanding  BigInteger nullable   # 발행주식수
eps                 Float      nullable   # 주당순이익
bps                 Float      nullable   # 주당순자산
roe                 Float      nullable   # net_income / total_equity
debt_ratio          Float      nullable   # total_liabilities / total_equity
operating_margin    Float      nullable   # operating_income / revenue
net_margin          Float      nullable   # net_income / revenue
rcept_dt            String(8)  idx        # point-in-time 사용가능 시점
created_at          timestamptz
UNIQUE(stock_code, bsns_year, reprt_code)  # 보고서당 1행. fs_div는 선호본(CFS 우선·없으면 OFS) 기록용
```

> 큐레이트 계정 매핑(account_nm/account_id → 위 canonical 필드)은 한국 XBRL 계정명 변주가
> 있어 구현 계획에서 확정한다: account_nm 한글명 집합 우선 매칭 + account_id 보조, 미매칭은
> null(비율은 가용 계정만으로 계산).

### ③ `dividend` — DART `alotMatter`, 연·종목당
```
id(UUID PK)
stock_code    String(16) idx
bsns_year     String(4)
dps           BigInteger nullable   # 주당 현금배당금(원)
total_dividend BigInteger nullable  # 현금배당금총액
payout_ratio  Float      nullable   # 현금배당성향(%)
rcept_dt      String(8)
created_at    timestamptz
UNIQUE(stock_code, bsns_year)
```

### ④ `price_monthly` — KIS 월봉, 종목·월당
```
id(UUID PK)
stock_code String(16) idx
ym         String(6)  idx          # YYYYMM
close      BigInteger
open       BigInteger nullable
high       BigInteger nullable
low        BigInteger nullable
volume     BigInteger nullable
adj_close  BigInteger nullable      # 수정종가(권리락 반영)
created_at timestamptz
UNIQUE(stock_code, ym)
```

### ⑤ `fundamental_universe` — 고정 유니버스 + corp_code 매핑
생존편향 단계적 대응의 앵커이자 DART corp_code 매핑처.
```
id(UUID PK)
stock_code String(16) idx
corp_code  String(8)
market     String(8)             # KOSPI / KOSDAQ
name       String(100)
is_active  Boolean server_default true
created_at timestamptz
UNIQUE(stock_code)
```

> **PBR/PER/배당수익률은 저장하지 않는다** — 가격의존이라 조회시
> `price_monthly` × (`bps`/`eps`/`dps`)로 계산해 가격 시점 무결성을 보장한다.

## 수집기 3종 + corp_code 매핑

의존 방향 준수: `external/`은 `common`만 의존, 수집기(worker)는 `common`·`external`·
domains models 의존 가능.

1. **corp_code 매핑** (`external/dart` 확장): DART `corpCode.xml`(전체 corp_code↔stock_code
   ZIP) 1회 다운로드 → `fundamental_universe`의 ~300종목에 corp_code 채움. DART API가
   corp_code 키라 필수 선행.
2. **DART 재무 수집기** (`external/dart` 확장 + `worker/collector/fundamental`): 종목 ×
   연도 × `reprt_code[11011,11012,11013,11014]` → `fnlttSinglAcntAll`(fs_div=CFS 시도 →
   OFS 폴백) → `financial_statement` upsert + 큐레이트 계정 매핑해 `fundamental_ratio`
   계산·upsert.
3. **DART 배당 수집기** (`external/dart` 확장): `alotMatter` 종목 × 연도 → `dividend`.
4. **KIS 월봉 수집기** (`external/kis` 확장): `inquire-daily-itemchartprice` period=M,
   날짜범위 페이지네이션(100행/호출) → `price_monthly`.

## 백필 전략

- **유니버스 선정**: KOSPI200 + 유동성 상위 KOSDAQ ≈ 300 (고정 스냅샷). KIS 순위/시총
   API로 1회 산출해 `fundamental_universe` 적재.
- **호라이즌**: 2015~현재 목표. 실제 도달 범위는 구현 중 경험적 확인.
- **레이트리밋**: DART 개인 2만 호출/일 — 재무 ≈ 300×약10년×4보고서 ≈ 1.2만 호출로 하루 내.
   KIS 월봉 ≈ 수백 호출(EGW00215 초당한도 회피 위해 분산·백오프). 1회성 배치 엔트리포인트로
   실행, 멱등 upsert라 중단 후 재개 가능.
- **point-in-time 규율**: 모든 소비는 `rcept_dt ≤ 기준일` AND `price ym ≤ 기준일`.

## 데이터 흐름 (Phase 1이 소비하는 법 — 참고, 구현은 Phase 1)

리밸런싱 기준일 D:
1. `fundamental_ratio`에서 각 종목의 `rcept_dt ≤ D` 중 최신 연간(11011) 행 선택.
2. `price_monthly`에서 `ym ≤ D` 최신 종가 → `bps`/`eps`/`dps`로 PBR·PER·배당수익률 계산.
3. value+quality+밸류업 복합 스코어 → 상위 15~30 균등가중.
4. 다음 D까지 월봉 종가로 수익률 추적. **하드 게이트: KODEX200 장기보유 net 초과 증명.**

## 에러 처리

- DART status≠"000" / 네트워크 예외 → 해당 (종목,연도,보고서) 스킵 + 구조화 로그
   (`strategy`/`collector` 필드). 백필은 멱등 upsert라 재개 가능.
- CFS 없으면 OFS 폴백, 둘 다 없으면 결측으로 기록(비율 null).
- 금액 파싱: 콤마 제거·정수화 실패 시 null(예외 전파 금지).

## 테스트 (TDD, `tests/`는 `app/` 미러)

- 파서 단위테스트: `fnlttSinglAcntAll` 샘플 JSON → `financial_statement` 라인아이템 +
   `fundamental_ratio` 계산(ROE·부채비율·마진) 정확성.
- upsert 멱등성: 동일 (키) 재수집 시 중복 없음·원공시 우선.
- point-in-time 쿼리: `rcept_dt` 경계에서 미래 데이터 누출 없음.
- 월봉 페이지네이션: 날짜범위 분할·경계·수정종가.
- 외부 API(DART/KIS)는 목킹. 실호출 없음.

## 범위 밖 / caveat / 후속

- **정정 재무제표(restatement)**: v1은 최초 개시본만. 정정본 이력화는 후속.
- **분기 TTM**: v1은 연간(11011) 기준. 분기 누적→TTM 환산은 후속 정밀화.
- **생존편향**: 현재 유니버스 고정 = 낙관 상한. 상한 통과 시에만 시점별 유니버스 재구성
   (전체시장 시총·상폐 백필) 투자. 그 전까지 Phase 1 결론에 편향 할인 명시.
- **일봉 정밀화**: 진입/청산·MDD 정밀화 필요 시 월봉→일봉 확장(별도 결정).
- 전략 파라미터(임계값·종목수·리밸런싱 주기·AI 프롬프트)는 Phase 1/2 소관.
