# P0 운영 검증 — Dante 3전략 진입 시점 로깅

머지 후 1~2 거래일 내 다음 SQL을 운영 DB에서 실행하여 합격선을 만족하는지 확인.

운영 DB 접속: `ssh -i /tmp/oracle_key ubuntu@129.154.53.217 "docker exec -it auto-stock-postgres psql -U soronprfbs1227 -d auto_stock"`

## SQL 1 — context가 모두 채워졌는가

```sql
SELECT strategy_type, phase,
       COUNT(*) AS total,
       SUM(CASE WHEN context::text <> 'null' THEN 1 ELSE 0 END) AS with_context,
       ROUND(100.0 * SUM(CASE WHEN context::text <> 'null' THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct
FROM scan_detail
WHERE strategy_type IN ('closing_price','breakout','pullback')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
GROUP BY 1,2
ORDER BY 1,2;
```

**합격선:** phase ∈ {`candidate`, `ai_pass`, `ai_block`, `score_pass`, `max_holdings_block`, `entry_approved`, `entry_rejected`, `already_holding`, `price_block`, `risk_block`, `capital_block`} 의 pct = 100.0%.
`quality_block` phase는 Rejected 객체 기반이라 context = null 이 정상 (이번 task 범위 밖). (`quality_block`은 `Rejected` 객체에 raw score 구성요소가 없어 context 자체가 생성되지 않으므로 null이 정상.)

## SQL 2 — 키 셋 누락 없는가 (전략별)

closing_price:

```sql
SELECT COUNT(*) AS missing
FROM scan_detail
WHERE strategy_type = 'closing_price'
  AND phase IN ('candidate','ai_pass','entry_approved')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
  AND context::text <> 'null'
  AND (
      (context::jsonb -> 'session' -> 'kospi_change_pct') IS NULL
   OR (context::jsonb -> 'score_components' -> 'volume_ratio') IS NULL
   OR (context::jsonb -> 'captured_phase') IS NULL
  );
```

breakout (score_components 키만 차이):

```sql
SELECT COUNT(*) AS missing
FROM scan_detail
WHERE strategy_type = 'breakout'
  AND phase IN ('candidate','ai_pass','entry_approved')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
  AND context::text <> 'null'
  AND (
      (context::jsonb -> 'session' -> 'kospi_change_pct') IS NULL
   OR (context::jsonb -> 'score_components' -> 'change_rate') IS NULL
   OR (context::jsonb -> 'score_components' -> 'close_vs_high') IS NULL
   OR (context::jsonb -> 'captured_phase') IS NULL
  );
```

pullback:

```sql
SELECT COUNT(*) AS missing
FROM scan_detail
WHERE strategy_type = 'pullback'
  AND phase IN ('candidate','ai_pass','entry')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
  AND context::text <> 'null'
  AND (
      (context::jsonb -> 'session' -> 'kospi_change_pct') IS NULL
   OR (context::jsonb -> 'score_components' -> 'high_change_pct') IS NULL
   OR (context::jsonb -> 'score_components' -> 'pullback_pct') IS NULL
   OR (context::jsonb -> 'captured_phase') IS NULL
  );
```

**합격선:** 각 쿼리의 `missing` = 0.

> `bb_proximity`는 P3 이전까지 항상 null (candidate dataclass에 raw 입력이 없음). SQL에서 `IS NOT NULL` 조건으로 거르지 말 것.

## SQL 3 — AI 키가 ai_pass 이후 phase에서 채워지는가

```sql
SELECT phase, COUNT(*) AS total,
       SUM(CASE WHEN (context::jsonb -> 'ai') IS NOT NULL
                 AND (context::jsonb -> 'ai') <> 'null'::jsonb
            THEN 1 ELSE 0 END) AS with_ai
FROM scan_detail
WHERE strategy_type IN ('closing_price','breakout','pullback')
  AND phase IN ('ai_pass','entry_approved','entry')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
  AND context::text <> 'null'
GROUP BY 1
ORDER BY 1;
```

**합격선:** `with_ai = total` (ai_pass 이후 모든 record는 ai 키를 가진다).
candidate phase는 ai = null 이 정상 (AI 평가 전).

> **재기동 예외:** 워커 재시작 후 entry phase 일부에서 ai = null 이 발생할 수 있다. engine 로그에 `entry-phase: AI assessments cache empty (likely restart)` 경고가 함께 남으므로, 합격선 미달 시 같은 시각의 worker 로그를 먼저 확인할 것.

## SQL 4 — 복구 후보(`_restored=true`) 비율

```sql
SELECT strategy_type, phase, COUNT(*) AS total,
       SUM(CASE WHEN (context::jsonb -> 'score_components' -> '_restored') = 'true'::jsonb
            THEN 1 ELSE 0 END) AS restored
FROM scan_detail
WHERE strategy_type IN ('closing_price','breakout','pullback')
  AND phase IN ('entry_approved','entry','max_holdings_block','already_holding','price_block','capital_block','risk_block','entry_rejected')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
  AND context::text <> 'null'
GROUP BY 1,2
ORDER BY 1,2;
```

**참고:** `restored=true` 자체는 합격/불합격 대상이 아니다. P0 후의 P1 분석(KIS 일봉 역산)에서 `_restored=true` 레코드는 score_components의 raw 입력이 비어 있으므로, 분석 시 별도 보정이 필요하다는 점을 기록하기 위함.

## KIS 지수 API 실패 케이스

KIS 지수 API가 일시적으로 실패하면 해당 사이클의 `context.session.kospi_change_pct` / `kosdaq_change_pct`가 `null`로 기록된다. 매매 자체는 계속 진행되며, engine 로그에 `context 컨텍스트 준비 실패 — context는 부분/null로 기록됨` 경고가 함께 남는다. 분석 SQL은 이 경우를 NULL-safe하게 다룰 것.

## 합격 후

세 SQL(1·2·3) 모두 합격선 충족 시 다음 단계:
1. `docs/plans/2026-04-27-dante-scoring-p0-logging.md` 상단에 "**상태: 운영 검증 통과 (YYYY-MM-DD)**" 추가 commit.
2. P1 implementation plan 작성 (분석 스크립트). spec §5 참조.

## 불합격 시

- SQL 1 pct < 100: 누락된 phase의 호출부를 grep으로 다시 찾아 `context=` 인자가 빠졌는지 확인.
- SQL 2 missing > 0: scanner의 candidate dataclass 필드명이 `extract_score_components`의 키와 일치하는지 확인. PullbackCandidate의 `pullback_pct`처럼 dataclass 필드명이 변경되면 extractor도 함께 갱신.
- SQL 3 with_ai < total (재기동 예외 제외): `_ai_assessments_by_code` 캐싱 시점이 AI 호출 직후가 아닌지, 또는 `serialize_ai_assessment`가 None을 잘못 반환하는지 확인.
