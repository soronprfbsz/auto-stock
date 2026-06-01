---
name: strategy-tuning-run
description: docs/strategy-tuning.md의 게이트 조치 큐에서 cf 검증된 튜닝 제안을 골라 실제 라이브 설정에 적용한다(제안→승인→적용 반자동). "튜닝 적용해줘", "전략 튜닝 적용", "조치 큐 적용해줘", "제안된 튜닝 반영", "strategy-tuning-run" 같은 요청에 사용. config 키는 Oracle DB UPDATE(즉시 라이브), 코드 상수는 워크트리 커밋+별도 push 확인으로 적용하고 변경 이력·큐 상태를 갱신한다. 진단·counterfactual은 strategy-tuning-analysis 스킬이 선행(이 스킬은 적용 전용).
---

# 전략 튜닝 적용 (strategy-tuning.md 조치 큐 → 라이브 반영)

전략 튜닝 파이프라인의 **③적용 단계**다. ①`strategy-tuning-analysis`가 진단+cf 검증으로 `docs/strategy-tuning.md`의 **게이트 조치 큐**에 제안을 적재하고 → ②사용자가 문서를 읽어 확인하면 → 이 스킬이 **cf 검증된 제안만** 골라 라이브에 적용한다.

핵심 원칙:
- **반자동**: 제안 제시 → 항목별 사용자 승인 → 승인된 것만 적용. 라이브 매매(실제 돈)를 건드리므로 자동 적용 금지.
- **cf 검증된 것만**: counterfactual 근거가 붙은 항목만 적용한다. cf는 이 스킬이 재실행하지 않는다(분석 스킬 몫). 근거 없는 단순 forward 관찰·`데이터대기`·`관찰`·`보류`·`변경 금지`·`반증`은 적용 대상이 아니다.
- **mock 금지**: mock 데이터에서 나온 제안은 적용하지 않는다(유령체결로 부정확).

## 0. 신선도 게이트 (경고 후 사용자 판단)

`docs/strategy-tuning.md` 상단 `분석 일시: YYYY-MM-DD HH:MM KST`를 읽는다.
- 문서가 없거나 분석 일시가 **오늘 기준 3일 초과**로 오래됐으면 → 경고: "진단이 오래됐습니다(또는 없음). 먼저 `/strategy-tuning-analysis`를 돌려 큐를 갱신할까요?"라고 되묻는다.
- 사용자가 그래도 진행을 원하면 계속한다(하드 차단 아님 — 사용자 판단 존중).

## 1. 적용 후보 추출

`docs/strategy-tuning.md`의 **게이트 조치 큐** 표를 읽고, 각 행을 의미적으로 판정한다(자유형 표이므로 정규식이 아닌 해석으로):

- ✅ **적용 대상**: 상태가 `제안` / `누락 확인 — 복원 제안` 류이고, 조치 칸에 **cf 근거**(예 "cf +3.94%p", "cf Δ...", "cf 베이스라인 ...")가 명시된 행.
- ❌ **제외**: `데이터대기`·`관찰`·`보류`·`변경 금지`·`반증`·`적용됨-검증대기`·`완료`, cf 없이 [GE] forward만 있는 행, mock 기반 제안.

인자로 범위를 한정할 수 있다: `daytrading`(특정 전략만), 또는 특정 게이트/레버명.

후보가 0건이면 "현재 큐에 cf 검증된 적용 대상이 없습니다"로 명확히 알리고, 무엇이 왜 제외됐는지(예: "time_profit_lock은 이미 적용됨-검증대기") 한 줄씩 보고한다.

## 2. 제안 제시 (변경 전/후) — 항목별 승인

각 후보를 표로 제시:

| # | 전략 | 레버 | 채널 | 현재값 → 제안값 | cf 근거 | 기대효과 |

- **레버 → 실제 위치**를 확정한다: config 키(`strategy_config.config.<경로>`, DB 즉시) 또는 코드 상수(`파일:상수명`, 배포 필요). 큐에 위치가 안 적혀 있으면 코드를 검색해 확정한다.
- 사용자가 적용할 항목 번호를 고른다. 고르지 않은 항목은 건드리지 않는다.

## 3. 승인 항목 적용 — 채널별

SSH 키 준비(없으면 먼저): `mkdir -p ~/.ssh && cp /mnt/c/Soronprfbs/ssh/ssh-key-soron.key ~/.ssh/oracle_key && chmod 600 ~/.ssh/oracle_key`

### (a) config 키 — Oracle DB UPDATE (즉시 라이브)

1. **현재값 확인** (읽기, `statement_timeout` 필수):
   ```bash
   ssh -i ~/.ssh/oracle_key ubuntu@168.107.33.107 \
     'docker exec auto-stock-postgres psql -U soronprfbs1227 -d auto_stock -c "SET statement_timeout='\''10s'\''; SELECT strategy_type, config #> '\''{tick_screening,execution_strength_min}'\'' FROM strategy_config WHERE strategy_type='\''scalping_vwap'\'';"'
   ```
2. **UPDATE 쿼리 생성**(`jsonb_set`) 후 **사용자에게 쿼리를 보여주고 확인**:
   ```sql
   SET statement_timeout='10s';
   UPDATE strategy_config
   SET config = jsonb_set(config, '{tick_screening,execution_strength_min}', '95'::jsonb)
   WHERE strategy_type='scalping_vwap';
   ```
   - 키가 없어 신규 추가/복원하는 경우에도 `jsonb_set`이 경로를 생성한다(필요 시 `create_missing=true` 기본).
3. 확인 시 SSH로 실행. **반영 확인**: config 핫리로드(watch_reload)가 잡으면 즉시, 안 잡히면 `docker restart auto-stock-trading`. UPDATE 후 SELECT로 값이 바뀌었는지 재확인.
4. `seeds.py`에 동일 기본값(seed)이 있으면 코드 채널(b)로 동기화 — 안 그러면 다음 시드 시 되돌아간다.

### (b) 코드 상수 — 워크트리 커밋 + 별도 push 확인 (배포 필요)

1. `EnterWorktree`로 격리(이미 워크트리면 그대로).
2. 파일·상수 edit + 해당 `seeds.py` 기본값 동기화. 변경 전/후를 보여준다.
3. 로컬 커밋 — 커밋 메시지는 `convention-git` 컨벤션. 커밋 후 `git log --oneline -1`로 SHA 확인.
4. **diff 표시** 후 **main push는 별도 재확인**: "이 변경을 main에 push하면 CI/CD가 라이브 trading에 자동 배포합니다. push할까요?" 확인 시에만 push.
5. push 후 워크트리 **머지 + remove** 정리(사용자는 worktree 명령에 익숙하지 않으므로 끝까지 챙긴다). `superpowers:finishing-a-development-branch` 참조.

## 4. 문서 갱신 (적용 직후)

적용된 항목마다 `docs/strategy-tuning.md`를:
- 해당 전략 **변경 이력**에 한 줄: `YYYY-MM-DD + 무엇을 어떻게 + 커밋 SHA(코드) 또는 "DB UPDATE"(config) + cf 근거`.
- 게이트 조치 큐 상태 전이: `제안` → `적용됨-검증대기`(config는 UPDATE, 코드는 SHA 병기). 다음 분석이 효과를 확인할 때까지.

## 5. 검증 안내

마무리: "forward ≈50건 축적 후 다음 `/strategy-tuning-analysis`가 효과를 재평가합니다. 그 전까지는 `적용됨-검증대기`."

## 범위 밖 (하지 않는 것)

- 새 진단·cf **재실행 안 함** — `strategy-tuning-analysis` 몫.
- cf 미검증·mock 기반 제안 **적용 거부**.
- 사용자가 승인하지 않은 항목 변경 금지.
- 새 Python 스크립트 작성 안 함 — SSH(psql)+git만.

## 도메인 주의 (auto-stock)

- **config 즉시 / 코드 배포**: config 키는 DB UPDATE로 라이브 즉시, 코드 상수는 push→CI/CD 배포. 제안 시 항상 구분.
- **SSH psql은 statement_timeout 필수**: SSH가 끊겨도 PG 쿼리는 계속 실행돼 lock 유발 가능.
- **breakout = closing_price 별칭**: 같은 엔진(engine_factory.py). config는 연동되나 거래는 별도 strategy_type 집계.
- **재진입 부호는 전략마다 반대**: 스캘핑 캡은 약, pullback엔 독. 큐가 cf로 검증한 방향만 적용.
- **워크트리 커밋 검증**: WSL 워크트리에서 커밋이 main에 떨어질 수 있으니, 커밋 후 현재 브랜치·SHA를 확인.
