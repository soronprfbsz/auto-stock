@AGENTS.md

## 전략 튜닝
"전략 분석" 또는 "카운터팩추얼 돌려줘" → `strategy-tuning-analysis` 스킬로 운영 데이터를 분석하고 `docs/strategy-tuning.md`를 갱신해 튜닝 조정점을 제안한다. "튜닝 적용해줘"(`/strategy-tuning-run`) → 조치 큐의 cf 검증된 제안을 제안→승인→적용(반자동)으로 라이브 반영한다. 절차·전략군별 도구 표는 [README.md](README.md#전략-튜닝-실행-방법) 참조.
- **진단→확인→튜닝**: ①`analyze_strategy_pnl.py` 진단 → ②전략군별 반사실(`counterfactual_scalping_vwap.py`/`counterfactual_daytrading.py`/`counterfactual_daily.py`)로 청산룰까지 재생해 확인 → ③검증된 것만 적용·기록.
- **mock 데이터는 튜닝에 쓰지 않는다**(유령체결로 부정확). 모든 도구가 real 기본(`analyze_strategy_pnl.py`는 `--include-mock`로만 해제).

## 신규 전략 서칭
- `docs/strategy-tuning.md` — **운영 중인 전략**의 튜닝·게이트·이력만 기록한다.
- `docs/strategy-research.md` — **운영에 도입되지 않은 신규 전략 후보**의 발굴·백테스트·도입 보류 결정을 누적한다. 운영 도입이 결정되면 해당 섹션은 strategy-tuning.md로 이관.
