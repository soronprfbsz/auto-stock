# 전략 튜닝 노트

> **분석 일시: 2026-06-11 22:30 KST** (real filled 종결, `analyze_strategy_pnl.py --indicators`(+`--days 10`) + 전략군별 cf 전체 재실행: `counterfactual_scalping_vwap.py`·`counterfactual_daytrading.py`·`counterfactual_daily.py` + 핵심 결론 4건 적대적 검증 패널)
> 신규 전략 후보 발굴·백테스트는 별도 — [docs/strategy-research.md](strategy-research.md) 참조.
> 본문(요약·게이트·지표·제안·평가)은 **위 일시의 스냅샷**이며, 매 실행 시 최신 내용으로 덮어쓴다. 시간에 따른 변화·과거 수치는 각 전략의 **변경 이력**에만 누적한다.
>
> **⚠ 회계 기준 변경: 이번 분석부터 손익 매칭이 FIFO→LIFO(후입선출, main f3c7b8b 2026-06-11).** 고아 매수(체결 ack만 남고 실잔고 없는 buy)가 평단을 오염시키는 왜곡을 제거했다(테스 +29.7%→실제 +4.1% 사례). **과거 문서(FIFO) 수치와 직접 비교 금지** — 종결 건수·합계가 둘 다 달라졌다. 분석 스크립트도 LIFO로 정합(이번 커밋).
>
> **이번 분석의 결론(가장 중요): "적용할 것"보다 "적용하지 말 것"이 검증됐다.**
> - **breakout `volume_ratio_min` 1.5→2.0 상향(cf 손실 46%↓)을 제안하려 했으나 적대적 검증에서 기각** — cf와 라이브 실거래([6])가 **같은 지표에서 정반대 방향**(라이브 승자 평균 vr=1.798이 2.0 컷에 걸러짐, 저 tercile 80%승). cf 승률도 평탄(34.9→34.7%)해 선택성 개선 증거 없음. **cf 단독 신호로 적용하지 말고 라이브 tercile과 교차 확인하라**는 이번 분석 최대 교훈.
> - **daytrading `time_profit_lock` 첫 forward 5건은 중립·판단불가**(1승4패, 합 +11,686이 단일 승자 의존). 대신 **설계 결함 발견: `min_pnl_pct=0`이 gross 기준**(exit_manager.py:142)이라 gross +0~0.3% 포지션을 잠그면 왕복비용(~0.3%) 차감 후 net 손실 확정 — 실제 5건 중 4건 net 손실. **min_pnl_pct 0→0.3~0.5 상향 점검을 큐에 신규 등재.**
> - **scalping_vwap 52종결 42%·-119,122**: 승률은 개선 추세(현체제 10일 50%)이나 tick_stop_loss 16건 -187,929 출혈 지속. 레버 2개(vwap_gap -0.005, falling-knife 60s 가드)가 **막 배포된 상태라 forward 검증이 유일한 깨끗한 수순** — 추가 조이기(-0.008)는 비단조+표본<30으로 보류. 신규 관찰: **10시대 손실 집중**(10일 손실의 58%, 건당 9시의 6배).
> - **swing_ma20 6종결 0%승 -87,818** — 진짜 MA20 신호는 0/5(+manual_backfill 1). shadow가 경고했던 2026-05 단월 셰이프(12%승)와 정합적 진행. **천일고속 손절 다음날 재진입→재손절**(-6.1%→-7.8%, 재진입 쿨다운 부재). 사용자 판단 요청(사이징/신규진입).
> - **closing_price 23종결 -110,986로 악화**, family(+breakout) **-402,027**. 사이징 유일 레버 결론 불변. 신규 관찰: **일반 ETF가 종가베팅에 유입**(SOL AI반도체·TIGER 반도체TOP10, DerivativeEtfFilter는 레버리지/인버스만 차단).
>
> **🔬 2026-06-12 deep-research 보강(별도 워크플로: DB마이닝5+cf확장3+웹5+적대검증10). 06-11 스냅샷 위에 덧댄 보강이며 본문 수치는 06-11 기준 유지.**
> - **가장 중요: 4개 전략 전부 gross 적자(비용 제로 가정에도 음수).** "비용 때문"이 아니라 진입 엣지가 음수다. real LIFO 292종결 합 gross -623,146 / 비용 251,805 / net -874,951. 고회전 2종(scalping_vwap·daytrading)은 비용이 net손실의 47~57%(증폭기), 일봉 family는 비용 7~11%(본체는 갭). → **청산룰·게이트 미세조정으로 흑자 전환 불가, 레버는 노출축소·음수전략중단·체제인프라 3개뿐.**
> - **적용(검증통과 2건)**: ①**C5 daytrading TPL min_pnl_pct 0→0.003** 적용(DB UPDATE+seeds, 아래 큐·이력). gross→net 보험, 비용 산술로 무과적합(cf 매그니튜드는 사후선택이라 인용 안 함). ②**C9 cf 도구 정비** 반영(counterfactual_scalping_vwap.py [7]진입시각·[8]vwap행×rng / counterfactual_daily.py tv상한·ETF제외·★기준에 평균net·밴드 병기 — ★=max(sum_net_krw)가 음수체제서 winner-절단 셀 오채택하던 아티팩트 수정).
> - **기각(refuted)**: C6 scalping 진입게이트 3종(세 레버 이미 라이브 active + blow-off 차단이 평균회귀 승자 죽임, cf 양모멘텀만 남기면 81.8%승), C8 pullback SL -4.5→-2%(라이브 분봉: 최대승자 테스 09:11 -2.19% 관통 후 익절 → SL -2%면 +30,200이 -15,200, 부호 반대).
> - **불확실(즉시적용 불가, 인프라/forward 전제)**: C1 사이징(scalping 축소는 라이브 LOW notional 최악승률로 기각·family만 소폭), C2 scalping rw상한 1.25(라이브 net 지지하나 falling-knife와 43% 중첩·n=18·forward중 금지), C3 거버넌스/중단, C4 universe 정합성(편승 차단은 손익레버 아님 — 손실은 자기후보 집중), C7 pullback holding 정합, C10 체제태깅(디리스킹 게이트는 라이브 반증 — VKOSPI 90피크 06-11에 단기 80%승).
> - **본문 정정(아래 pullback §3·이력 반영)**: "재진입 순번 단조→캡 금지"는 **분할익절 사다리 생존편향 아티팩트** — 진짜 재진입 1건, 진입단위 승률 71%가 아니라 44%(4/9).
> - **긴급 운영 관찰(튜닝 밖)**: ①config 핫리로드 워처가 publish 미반응(engine:reload NUMSUB=1·PUBLISH=1인데 "리로드 신호 수신" 로그 0, 컨테이너 06-08부터 무재시작) → UI 설정 저장도 라이브 미반영 의심, 재시작/워처 재점검 필요 ②KIS "초당 거래건수 초과"(EGW00215) 잔고동기화 반복 실패 ③Gemini AI 게이트 06-08~10 429 무력화(ai_fallback 오염) ④ORB 복원 로그 오진(engine.py:648~664).

> **🎯 2026-06-16 17:30 KST scalping_vwap 집중 재분석** (`analyze_strategy_pnl.py --indicators` + `counterfactual_scalping_vwap.py` 전체 재실행, scalping_vwap 단독). 다른 전략 본문은 06-11/06-12 스냅샷 유지.
> - **06-12에 추가한 cf 도구 [7][8]로 두 미결 관찰을 검증 완료**: ①**range_position 완화 = cf 지지**([8] 실트리거/shadow 모두 양 증분), ②**10시대 cutoff 단축 = 기각**([7] shadow에서 10:00 컷이 +0.15 승자 죽임).
> - **06-11에 보류했던 `vwap_max_gap_pct` -0.005→-0.008 조이기가 이번엔 운영점(range≤0.25)에서 단조 개선으로 확인** — 실트리거 51%→63%·shadow 53%→58%, 양 모집단 win%·pnl 동시↑. 06-11의 "비단조"는 range 무필터 [2] 스윕의 아티팩트였음(운영점 [6]/[8]에선 단조). **이번 분석의 핵심 조정점**(§scalping_vwap 4).
> - **단, 정직한 한계**: cf는 gross%다. 베이스라인 gross 52.9%승/+1.04인데 real은 42%승/net -123,459 — 실행 슬리피지·수수료가 얇은 엣지를 먹는다(deep-research 06-12 "4전략 gross 적자" 정합). vwap 조이기는 **승률을 올리고 SL 출혈을 줄이는 최선의 선별 레버이나, 단독으로 흑자 전환을 보장하진 않는다.** forward 검증 전제.

> **🎯 2026-06-18 closing_price(Dante Core) 집중 재분석** (`analyze_strategy_pnl.py --indicators` + `counterfactual_daily.py --strategy closing_price` + 7-lens 다각도 발굴·적대검증 워크플로 23발견/confirmed 9). 다른 전략 본문은 06-11/06-12/06-16 스냅샷 유지.
> - **손실의 본체는 진입으로 거를 수 없다**: 손절 13/13건 전부 SL -5%를 -5.0~-9.7% 관통(장중 터치 0건)=익일 시초가 갭다운. cf SL 스윕 -3/-5/-8% 전구간 음수 → SL 무효 재확인.
> - **진입 지표 변별력 0**: total_score AUC **0.487**(동전), high_change_pct 비단조 U자(outlier 제거 시 더 뚜렷), volume_ratio 비단조 → **조이면 승자만 절단(헛수고)**. "지표로 나쁜 진입 선별"은 이 전략에 부적용.
> - **전략 자체가 음의 EV**: 평균 +0.17%/건은 화신정공 **+31.1% 단일 runner 의존** — 제거 시 -0.73%, 상위3 제거 -1.58%, median -2.55%. 신규 진입게이트로 적자 해소 불가.
> - **거를 수 있는 유일한 진입 결함 = ETF/파생 위생**: closing_price 스캐너에 `DerivativeEtfFilter` 미적용. 진입 ETF 2건(0167A0·396500) 둘 다 패. 손익 기여 미미(n=2)이나 승리 11건 전부 개별주라 **보존 100% → 위생 사유로 도입 안전**.
> - **거래대금/가격 상한은 보류**: tercile 단조하락(고22%)이나 **Fisher p≈0.12~0.23 미달** + 평균격차는 삼성전자 1건 아티팩트 + 어떤 임계도 승자 동반절단(화신정공726억·삼성8.9조 양극단 분산) → forward 50건+라이브 tercile 재확인 후에만.
> - **유일 직접 레버 = 사이징**(`capital_allocation_pct` 0.10→0.05~0.07): 진입불변·승리 100% 보존하며 갭 tail 축소. 단 빈약한 +EV도 함께 축소 → 비중축소 vs 전략중단은 사용자 판단.

> **🎯 2026-06-18 pullback(Dante 눌림목반등) 집중 재분석** (`analyze_strategy_pnl.py --indicators` + `counterfactual_daily.py --strategy pullback` **확장 스윕**(pullback 밴드·min_score·min_trading_value·max_bearish 추가) **보수+낙관 양모드** + 진입밴드 결합런 + 4-skeptic 적대검증 패널). 사용자 질문: "손실 진입 축소 OR 승자 진입 확대로 수익 개선 가능?". 다른 전략 본문은 06-11/12/16/18 스냅샷 유지.
> - **답: 부분 가능 — "흑자 전환"이 아니라 "음수 꼬리 트리밍".** 손실 진입의 *한 종류*(깊은 눌림 >0.08)만 부분적으로 거를 수 있고, 주된 손실(익일 갭다운)은 진입게이트로 못 거른다.
> - **cf-라이브-양모드 3중 정합하는 유일 레버 = `pullback_max` 0.10→0.08**(깊은 눌림 제거): 보수 -1,018K→-840K(Δ+199K, **신뢰 하한**에서 개선)·낙관 +148K→+184K·라이브 [6] pullback tercile 저75/중80/고**50**(깊을수록 패). **forward-gate 후보**(즉시적용 보류 — 절대부호 여전히 음수, N=19, cf유니버스≠라이브).
> - **밴드 결합 [0.03,0.08] 확인**: 보수 N49→68 40.8%→**51.5%**승 -1,018K→-778K / 낙관 +148K→**+583K** 64.7%승. 보수 승률 점프(+10.7%p)는 분할익절 미반영 하한에서도 나와 단순 인공물로 치부 어려움.
> - **그러나 "승자 진입 확대"(`pullback_min` 0.05→0.03, +32건)는 기각** — 보수 Δ+38K(건당 ~break-even), 헤드라인 낙관 +731K의 거의 전부가 **분할익절 사다리 고가인정 인공물**. 0.03~0.05 구간 라이브 관측 **사실상 0**(외삽). 분할 사다리 포착 가정 없이 인과 불성립.
> - **min_score 50→60 / high_change_max 0.18→0.14 둘 다 기각 — cf-라이브 충돌(breakout volume_ratio_min 함정 재현)**: min_score는 라이브 total_score tercile 저50/중88/고67 비단조(중>고)·N반토막·70서 재악화(과적합 시그니처). high_change_max 0.14는 라이브 高-hc=승(저-hc=최악 두 분석 공통 안정신호)와 정반대로 라이브 83%승자 절단+진입 군집(0.16~0.18) 절멸 위험.
> - **사이징·SL·재진입캡 전부 막다른 길**: [V] 변동성 비단조(中 최선)·inverse_vol tail악화 → 변동성 사이징 무효(closing/breakout과 반대). SL은 손절 전부 갭관통(무효). [R] 단조는 분할익절 생존편향(진짜 재진입 1건).
> - **음의 EV 의심 미해소**: 보수 baseline·전 스윕셀 음수, 라이브 손실 6건 100% 익일 갭다운(진입 비가시). pullback도 사이징축소 vs 전략유지가 진짜 결정 — 단 변동성 사이징 무효라 **균등 비중축소뿐**.

> **🎯 2026-06-18 breakout(Dante 종가돌파추격) 집중 재분석** (`analyze_strategy_pnl.py --indicators` + `counterfactual_daily.py --strategy breakout` 보수/낙관/`--sizing` + 라이브 진입별 직전20일 realized_vol 직접계산 + 5-finding 적대검증 워크플로). 사용자 질문(pullback과 동일): "손실 진입 축소 OR 승자 진입 확대로 수익 개선 가능?". 다른 전략 본문은 06-11/12/16 스냅샷 유지.
> - **답: pullback·closing보다 낫다 — breakout엔 진짜 진입 레버가 있다.** 손익을 **진입직전 realized_vol(오버나이트 갭위험) 단일 신호가 지배** — ETF·재진입·분할은 전부 이 신호의 프록시.
> - **PRIMARY = `max_realized_vol` 게이트 — 2026-06-18 라이브 활성화(0.06)** ✅: **5개 검증선 일치**(closing_price corr+0.140 충돌 기각과 정반대). cf보수 vol≤0.06 -1.74M→**-0.73M**·cf낙관 +0.82M→**+1.38M★(cf최적)**·[V]고변동손실동인(승27%·worst-6.50%·갭45%)·**라이브 corr(vol,승)-0.548**(저88%/고25%)·라이브게이트시뮬 @0.06 +97,712(현행-18.6K 대비**+116K**·78%승). DB UPDATE+trading재시작+스캐너 0.06 검증 완료, seeds 동기화(push 미정).
> - **단 "흑자전환"이 아니라 "고변동 갭다운 손실 트리밍"**: 게이트 후에도 음 EV 잔존, 0.06은 cf최적이나 **최대승자 382800(rv6.98%) 절단**(보존하려면 0.07 — 사용자가 cf최적 0.06 선택). forward 50건 후 재평가.
> - **신규 확정: ETF가 breakout에선 승자(closing_price와 정반대)** — closed ETF/레터코드 net **+81,911**(개별주 -259,200). ETF=저변동 분산바스켓이라 갭 작음→10시 생존. **DerivativeEtfFilter blanket 적용 금지**(저변동 승자 절단), 레버리지/인버스 한정만. (적대검증: 진입단위 5승1패·n≤6 통계불가, 저변동과 교락 → 진짜 레버는 vol게이트.)
> - **막다른 길**: SL 확대(손절 전부 -3.1~7.5% 갭관통·"-3.0%정확" 0건)·volume_ratio_min↑/max_trading_value캡(라이브 [6] 충돌·승자절단)·inverse_vol 사이징(worst/p5 악화·EV불변) 전부 기각. 재진입캡 금지(2-3회=ETF 100% 교락).

> **🎯 2026-06-19 closing_price 청산 horizon + scalping_vwap ETF 제외 검토** (사용자 질문 2건. 청산 horizon용 신규 도구 `cf_closing_exit.py`(cfd.py 진입로직 재사용, 청산만 다중 horizon 비교) + scalping_vwap real LIFO ETF/비ETF 분리. 다른 전략 본문은 06-11/12/16/18 스냅샷 유지.)
> - **Q1 "Dante Core(closing) 09:30 시간만료에 안 던지고 더 들었으면?" → 답: 전체로는 악화. 현행 유지.** 현대약품(004310)은 09:30 청산 8840(+4%) 후 고가 9290(+9.3%)까지 올라 사용자 관찰이 그 종목엔 맞지만 **생존자 편향**. cf(N=50, 라이브 진입룰·2년·KOSPI200): 현행09:30 평균net -2.41%·승28% 대비 **→T1종가 -2.58%·익절캡제거 -2.63%·T2/T3/T5 -2.9~-3.6%·트레일링 -2.5~-2.8% 전부 악화**. T1고가만 +4.09%(78%승)지만 **도달불가 천장**(장중 고가 찍고 종가로 되밀림: 09:30 28%승→종가 22%승). 비대칭(익절 +5%캡 vs 손절 갭 -8% 관통)이라 보유연장=갭다운 꼬리 노출만 증가. **closing 청산 변경 근거 없음 — 진짜 레버는 청산 아닌 진입품질·노출축소**(06-18 결론과 정합).
> - **Q1 부산물(정밀검증 후 정정): breakout 청산연장도 기각.** 일봉 cf(N=209)는 멀티데이 T3/T5 +1.98~2.73M 개선으로 보였으나 **분봉 정밀+실거래 검증서 역전** — `cf_breakout_precise.py`(T+1 1분봉 리플레이+T2~5 일봉): **REAL(N=15) HOLD_T3/T5 -125K/-135K 악화**(합성 N=45만 여전히 +30만대). 부호역전=**유니버스 자기선택**(합성=KOSPI 상위 대형 생존주 vs 실제=고변동 추격주, 일봉↔분봉 차이 아님). **두 모집단 동시 견고=‘T+1 당일 트레일링 3%’(합성 +74K·실거래 +9K)뿐 → 약한 forward 후보.** 멀티데이 holds·시간연장 기각.
> - **Q2 "스캘핑에서 SOL/KODEX AI반도체TOP2 같은 ETF 제외?" → 답: 기각. ETF가 오히려 저위험·net+ 그룹.** real LIFO(72매칭): **ETF 15건 53.3%승·net +0.024%·worst -0.38%** vs **비ETF(개별주) 57건 31.6%승·net -0.641%·-236,488원·worst -3.46%**. ETF=저변동이라 손절 거의 안 맞음(ETF 손절1/15 vs 개별주19/57). 오늘 두 ETF(-0.37%/-0.38%, tick_time_exit)는 ETF worst 범위 내 노이즈. AI반도체TOP2 단독은 3매칭 -8,228원(표본<5, 단독제외 근거 미달). **보정: 한국 ETF는 증권거래세(0.18%) 면제라 균일비용 0.33% 적용한 위 표가 ETF net을 ~0.28%p 과소평가**(실제 ETF net ≈ +0.3%) → 제외는 더더욱 손해. **진짜 손실원은 개별주**([[scalping-bounce-momentum-guard-2026-06-18]] bounce 가드가 겨냥).
> - 부수 관찰(무해): SOL AI반도체TOP2 코드 `0167A0`(숫자6자리 아님)이 scalping_vwap에 유입 — `DerivativeEtfFilter`(`^\d{6}$` 아니면 제외)가 스캘핑 경로 미적용 추정. 단 ETF가 손실원이 아니라 막을 이유 없음(버그 아닌 무해 통과).

> **🎯 2026-06-24 scalping_vwap trailing_stop 제거/변경 검토** (사용자 질문: 트레일링 청산 종목이 꽤 되는데 트레일링 없거나 다르게 했으면 더 나았나. 신규 도구 `cfs_policy.py`(cfs.py 신호·tick 로드 재사용, 청산 '정책' 비교 전용 — SL/timeout 고정, trailing act·drop·floor만 변화 + BASE-trailing 청산건 페어드 매칭). 다른 전략 본문은 06-11~19 스냅샷 유지.)
> - **답: 제거는 명백히 악화(최악 정책). 변경은 in-sample으로 "더 타이트한 되밀림(drop 1.0%→0.5%)"이 개선 — forward 검증 후 적용.** 실거래(real LIFO) scalping_vwap 청산분해: **trailing 15건 93%승 +89,389가 거의 유일한 이익원**, 손실은 stop_loss 22건 -268,894가 지배. 트레일링은 이익 보호 엔진이지 손실원이 아니다.
> - **cf 정책비교(tick 경로 리플레이, 동일 진입군)**: 베이스라인 진입군(range≤0.25 AND vwap≤-0.005, n=164) pnl_sum **BASE -2.38% vs no_trail -11.63%(Δ-9.2%p)**; 실트리거 전체(n=312) **BASE -46.16% vs no_trail -56.98%(Δ-10.8%p)**. no_trail은 양 모집단서 최악권.
> - **페어드 매칭(결정적)**: BASE가 trailing으로 청산한 건(베이스라인 39건/실트리거 61건, **둘 다 100%승**·avg +1.23%/+1.48%)을 no_trail로 재생하면 승률 **64%/70%로 추락 — 각 모집단 8건이 -2% stop_loss로 전환**, 나머지는 timeout 표류. give-back Δ-9.2/-10.8%p. **트레일링이 없으면 확정이익이 손실로 뒤집힌다.**
> - **변경 방향(in-sample 일관)**: `drop` 1.0%→0.5%가 양 모집단·페어드 모두 최선권 — 베이스라인 **drop0.005 +5.39%(Δ+7.77%p)**, 페어드 Δ+11.4/+12.8%p(여전히 100%승, 건당 ~0.3%p 더 잠금). `act0.010/drop0.005`(발동 +1.0%·되밀림 0.5%)는 승률 최고 54.9%·트레일링 청산건 39→68. 반대로 **느슨화(drop0.015·act0.020↑)는 악화**(되밀림 늘리면 peak 침식). 기전: 스캘핑 peak는 일중 평균회귀로 일시적 → 빨리 잠글수록 보존.
> - **min_floor(0.004) 유지**: no_floor(pre-0616)는 BASE와 사실상 동일(Δ-0.8%p, 1건만 영향)이나 004310형 1틱 오버슈트 꼬리방어 가드라 존치. drop0.005에선 floor 자체가 거의 바인딩 안 됨(peak≥1.5%, 청산≈+1.0%↑).
> - **주의/한계**: scalping_vwap 진입데이터 전체가 ~3주 현체제 안(--days 30=전체, 구체제 과적합 무관·단 진짜 홀드아웃 불가). gross%(슬리피지·수수료 별도, 단 청산 1회로 비용≈동일). in-sample 최적은 "큰 승자 클리핑" 위험 내포([[데이트레이딩-트레일링]] 교훈) — **자동적용 금지, 조치 큐에 forward-gate 제안으로만 등재.**

> **🎯 2026-06-26 전일 미국장 레짐 게이트 백테스트** (사용자 가설: 전일 US 하락→익일 국장 하락 추세. step1 지수적재 인프라(main d229d3b: `market_index_daily`, US=FRED SPX/NDQ·KR=KIS KOSPI/KOSDAQ, 2년백필) 위에서 step2. `counterfactual_daily.py`에 `--regime` 추가([R] 섹션: 진입일 직전 US/KR 종가수익률 tercile + us_prev<th skip 스윕, strict-less 룩어헤드 차단). 오버나이트 일봉 3전략, 유니버스 200, 2년.)
> - **답: breakout·pullback은 지지(전일 US 하락 후 진입이 유의하게 나쁨), closing_price는 무신호(기각).** 우리 일봉 전략은 전부 롱 모멘텀-연속 → 전일 US가 꺾이면 익일 갭다운에 먹힘 — 가설이 2/3에서 데이터로 확인.
> - **breakout (N=182, 가장 견고)**: 전일 SPX<0 진입 차단 시 baseline -0.149%/건 → **keep +0.037%(부호전환)**, 차단분 63건 -0.499%. US tercile은 비단조(중간 최선)지만 **US<0 이진 split이 대표본서 깨끗**. 단 keep도 겨우 +0.037%(in-sample)=손실차단이지 알파 아님.
> - **pullback (N=33, 소표본)**: US tercile **단조** — 저(US하락) **-2.803%**(18%승·갭다운64%) / 중 -1.098% / 고(US상승) **+0.287%**(73%승·갭다운27%). skip US<0: keep -0.707%(개선) vs drop -1.972%. 강하나 분위 11건이라 forward 필수.
> - **closing_price (N=51)**: US tercile **비단조**(저 -2.30%/중 -3.79%/고 -2.48%·전 분위 깊은 음수), 저(US하락) 갭다운29%로 오히려 낮음. skip 무효(keep≈baseline). **US 레짐 무신호 → 기각**. closing 손실은 과열 진입의 구조적 오버나이트 갭(US 무관, [[closing_price-이격도-반증]] 정합).
> - **KOSPI 자체 모멘텀은 비단조/노이즈**(3전략 모두) → US(SPX)가 더 깨끗한 신호. 즉 "KR 어제 방향"보다 "US 간밤 방향"이 예측력.
> - **레버(미구현)**: breakout/pullback 진입 직전 `market_index_daily` SPX 전일 ret<0이면 진입 보류하는 **신규 진입 게이트**(코드: 일봉 스캐너 진입부 + config 플래그). **in-sample·pullback 소표본·알파 아닌 리스크규율(keep도 ~0)** → forward-gate 제안만, 자동적용 금지.

> **🎯 2026-07-02 scalping_vwap·closing_price 중단(기본 비활성화)** (사용자가 라이브 비활성화 후 실데이터 확인 요청. `analyze_strategy_pnl.py`(누적+`--days 30`) real-only.)
> - **답: 둘 다 중단 정당(데이터 지지).** 06-19 사이징 축소 후에도 "forward net 부호 미전환" 중단 트리거(위 06-19 블록)가 그대로 충족됨.
> - **scalping_vwap (real 88종결, 41%·-0.41%/건·누적 -218,224; 최근 30일 60종결 45%·-0.42%·-181,061)**: 표본 충분(생애 손실의 대부분이 최근 30일 = 손실 지속·개선 없음). trailing/bounce-confirm/재진입캡/vwap 조이기/BE floor 반복 튜닝(위 큐)에도 건당 음의 엣지 불변. 유일 이익원 trailing도 SL 출혈을 못 상쇄. → **중단.**
> - **closing_price (real 36종결, 36%·-0.89%/건·누적 -333,492; 최근 30일 17종결 29%·-1.41%·-296,962)**: 단일 -18.1% 주말갭 손절 -233K가 지배(미래에셋생명, [[closing_price-이격도-반증]]). 오버나이트 갭이 **구조적**이고 진입필터 변별력 0(AUC~0.487)·이격도/실현변동성/US레짐 게이트 전부 cf 반증(위 큐) → 튜닝 레버 없음. 승률 36%→29% 악화. → **중단.**
> - **조치**: 라이브 config는 사용자가 이미 비활성화. **기본 seed도 `is_active=False`·`capital_allocation_pct=0.0`**로 변경(seeds.py, 이 커밋) — 신규 DB/`reset_to_defaults` 시 비활성 기본. seed_strategy_configs는 insert-only라 기존 라이브 행 불변.
> - **범위 주의**: breakout(closing_price 엔진 공유·별칭)은 사용자 미언급이라 불변. 단 breakout도 real 누적 -260,483(최근 30일은 -9,268·+1.12%로 완화) — 별도 관찰 대상.

> **🎯 2026-07-10 레짐 게이트 "매우 상승장만" 문턱 양수 스윕** (사용자 재질문: "상승장/매우상승장일 때만 특정 전략 거래하면 승률↑?". 06-26 게이트의 `regime_us_threshold`를 0→+0.3/+0.5/+1%로 올려 breakout·pullback 재검증. `counterfactual_daily.py --regime` SKIP_THRESHOLDS 양수 확장(이 커밋), real 2년 유니버스200 in-sample. scalping_vwap/closing_price는 중단/기각이라 제외.)
> - **답: 일반화된 "상승장에서만 거래" 규칙 없음 — 같은 레짐 신호가 breakout엔 독, pullback엔 약(청산·진입 구조 차이로 반응 반대).**
> - **breakout (N=181): "매우 상승장만" 가설 반증.** 전일 US tercile **비단조** — 저(하락 -2.95~-0.01%) -0.549% / **중(약상승 -0.01~+0.55%) +0.440%** / 고(강상승 +0.56~+2.03%) -0.460%. 문턱 스윕: th=0(현행) keep -0.027% → +0.3% -0.059% → **+0.5% -0.436%(급악화)** → +1.0% -0.164%(N=21). 강상승이 오히려 음수라 문턱↑=좋은 중간 버리고 나쁜 강상승 남김. **현행 th=0이 스윕 최적 → 문턱 상향 기각·변경 없음.**
> - **pullback (N=32): 가설 지지하나 표본 극소.** 전일 US tercile **단조** — 저(하락) 승10%/-3.587% / 중 -1.241% / 고(강상승 +0.69~+2.05%) 승**75%/+0.291%**. 문턱 스윕: th=0 keep -0.707% → **+0.3% +0.234%(14건)** → +0.5% +0.358%(13건) → +1.0% +1.896%(6건). 음→양 전환. **`regime_us_threshold` 0→+0.003 forward-gate 적용**(라이브 DB UPDATE+seeds+재시작, 아래 큐). keep 14건·baseline -1.4% 적자라 소표본 위험↑·되돌림=threshold 0 즉시.
> - **KOSPI 자체 tercile은 둘 다 비단조/역방향**(breakout 중 -0.81%·pullback 고 -2.27%) → 신호는 "국장 추세"가 아니라 **"간밤 US 방향"**. **여전히 알파 아닌 리스크 규율**(breakout keep도 손익분기·pullback baseline 깊은 적자).

> **🎯 2026-06-19 리스크 규율 사이징 — `capital_allocation_pct` 동시 축소(오버구독 해소)** (신규전략 발굴이 막다른길로 확인된 뒤 사용자 요청 B=리스크규율 정량화. 다관점+적대검증 워크플로. 본문 수치는 06-18/06-19 스냅샷 유지.)
> - **핵심 발견(코드 검증): `capital_allocation_pct` 합 = 1.45 = 145% 오버구독.** `capital_manager.py:142-144`이 매 배치 `int(get_orderable_cash()*pct)`로 라이브 주문가능금액을 전략 간 예약 없이 공유 → **부분 축소는 푼 현금을 다른 음EV 전략으로 재배분(누수) → 4건 반드시 동시 적용.**
> - **적용(DB UPDATE 원자 트랜잭션 + trading 재시작, 16:58 KST 장마감후 클린기동·EGW00215 0·엔진 로그 allocations 검증):** closing_price 0.25→0.15, breakout 0.30→0.15, pullback 0.30→0.15, scalping_vwap 0.20→0.10, daytrading 0.20 유지. **합 1.45→0.95**(첫 100% 미만·~5% 현금버퍼). seeds 동기화(이 커밋).
> - **정직: 흑자전환 아님.** 음EV는 size 아닌 sign 문제 — 축소는 (a)손실 누적규모 capping (b)일봉군 갭 fat-left-tail 방어 (c)오버구독 해소뿐. 적대검증은 closing 0.03 stop 권고했으나 **사용자가 0.15 완화 선택**(버퍼 얇음 인지). 진행중 게이트(max_realized_vol 0.06·pullback_max 0.08·vwap -0.008·bounce-confirm)는 사이징과 직교 — 불변.
> - **중단 트리거(관찰):** forward net 부호 미전환 시 재검토 — closing 30·scalping_vwap 30·pullback 20·breakout 50건(견고 레버라 가장 느슨).
> - **다음 actionable = 진입엣지 음수 자체(신규신호 연구).** 신규전략 6후보 적대검증서 5기각·C1(횡단면 저변동 바스켓)만 백테스트 가치(미입증). daytrading `entry_rejected` 진입피처 로깅(~870배 가속)이 첫 단추.

전략별 실거래 성과와 유의미 지표를 기록하는 살아있는 문서.
진입 게이트·파라미터를 **어떻게 튜닝할지 판단**하는 근거로 쓴다. `strategy-tuning-analysis` 스킬로 갱신한다.

## 작성 규칙
- 전략마다 5항목: ①전략 요약 ②진입 게이트 평가 ③지표↔손익 상관(재진입 포함) ④**튜닝 조정점 제안**(config 키/코드 상수 + 현재값→제안값 + 기대 효과, **확신 전까지 비움**) ⑤전략 자체 평가.
- **본문은 최신 분석 스냅샷으로 덮어쓴다** — 과거 비교는 변경 이력으로.
- 표본 30건 미만 = 참고용, 50건↑ = 신뢰. **real 전용 — mock은 유령체결로 부정확, 튜닝에 사용 안 함**(모든 도구 real 기본).
- P&L = LIFO + 수수료·세금 차감(2026-06-11부터, 이전은 FIFO). 게이트/파라미터 변경 시 **변경 이력**에 한 줄.
- **cf 단독 신호로 적용 금지** — 라이브 [6] tercile과 방향 교차 확인 후 제안(2026-06-11 breakout vrm 기각 교훈).

## 전략별 요약 (real-only, mock 튜닝 제외, LIFO)

| 전략 | 종결(real) | 승률 | 평균률 | 순손익 | 비고 |
|---|---|---|---|---|---|
| pullback | 19 | 68% | +1.26% | -58,213 | (06-18 재분석) 손절5+시간만료1=6건 -244K 전부 익일갭다운 vs 분할익절13건 +186K. cf 밴드 `pullback_max`0.08만 3중정합 forward-gate, 나머지 기각·음EV |
| daytrading | 47 | 36% | +0.09% | -47,204 | (06-18 진입품질 재검증) 게이트는 이미 정당, 단일 진입엣지 없음(change_rate 비단조 877건 재확인·ETF우위 아티팩트 철회), 두 신호 모두 forward 음수. **신규 적용 0건** — 진입 ~8건/월이라 계측 누적이 병목, entry_rejected 피처 로깅(~870배)으로 가속 제안 |
| breakout | 14 | 57% | -0.11% | **-271,780** | (06-18 재분석) 손절5건 전부 익일갭다운. **max_realized_vol 게이트 0.06 라이브 활성(06-18)**(cf+라이브 5선정합, 저변동승88%/고변동25%). 승자·재진입·ETF 전부 저변동 프록시. 음EV 잔존(손실축소) |
| closing_price | 28 | 39% | +0.17% | **-29,769** | **🛑 2026-07-02 중단**(real 36종결 -333,492·오버나이트갭 구조적, seeds 비활성). (06-18 재분석) 손절13건 전부 갭다운·진입지표 변별력0(AUC0.487). +EV는 화신정공+31% 단일의존(제거시 -0.73%) |
| scalping(레거시) | 143 | 33% | -0.30% | -162,758 | zero activity 지속(튜닝 대상 아님) |
| **scalping_vwap** | **66** | **42%** | **-0.31%** | **-123,459** | **🛑 2026-07-02 중단**(real 88종결 -218,224·건당 음엣지 지속, seeds 비활성). (06-16 재분석) stop_loss 18건 -217K 출혈 vs trailing 12건 +82K. vwap -0.008 조이기 cf 지지·제안 |
| swing(공시) | 1 | 0% | -3.27% | -4,170 | N=1 |
| swing_ma20 | 11 | 36% | -3.25% | **-92,379** | **2026-06-16 비활성화**(손익분기 승률 72%>>36%, ADR 0003) |
| swing(RSI) | 0 | - | - | - | 후보 출현 0 지속(정상) |

> **closing_price 엔진 family(closing_price+breakout): closing_price -29,769 + breakout -271,780(둘 다 06-18 재분석)**. ⚠ 같은 엔진이나 **진입 변동성 신호는 정반대**: breakout은 corr(vol,승)-0.548로 max_realized_vol 게이트 검증(저변동 ETF가 승자), closing_price는 corr+0.140 충돌로 동일 게이트 기각. ETF도 breakout=승자(저변동)/closing_price=패자 — family라고 같은 처방 쓰면 안 됨. §closing_price/§breakout 참조.

## 게이트 조치 큐 (지금 무엇을 할지)

> 분류: ①헛수고-제거 / ②유의미-유지·강화 / ③도입 / ④수정·미작동. 각 전략 §4의 요약.
> **2026-06-11: 전 전략 cf 재실행 + 적대적 검증 패널.** 신규 적용 0건(제안 1건이 검증에서 기각됨), 신규 등재 4건(TPL min_pnl_pct 점검 / swing_ma20 재진입 쿨다운 / ETF 유입 관찰 / 10시대 손실 추적). falling-knife 60s 가드는 **배포됨**(9eb9e49, 06-08 컨테이너 포함)·발동 0(3거래일)·검증대기.

| 전략 | 게이트/레버 | 분류 | 조치 (한 줄 근거) | 상태 |
|---|---|---|---|---|
| **전 활성전략(사이징)** | **`capital_allocation_pct` 동시 축소 (합 1.45→0.95)** | ④수정(사이징) | **(06-19 적용)** `capital_manager.py:142-144` 공유풀 145% 오버구독 → 부분축소 재배분 누수, **4건 동시**: closing 0.25→0.15·breakout 0.30→0.15·pullback 0.30→0.15·scalping_vwap 0.20→0.10·daytrading 0.20유지. 음EV tail capping+오버구독 해소(흑자전환 아님). 중단트리거: forward 부호 미전환 시 closing30·scalping30·pullback20·breakout50건 | **적용됨-검증대기**(DB UPDATE 원자트랜잭션+재시작 16:58 KST 라이브검증·seeds 동기화) |
| scalping_vwap | **`tick_screening.vwap_max_gap_pct` -0.005 → -0.008** | ②유의미-강화 | **(06-16 재분석)** 운영점(range≤0.25)에서 cf 단조 개선 확정: [6] 실트리거 51%→63%·+0.018→+0.180, [8] shadow(n=358) 53%→58%·+1.043→+1.189. 06-11 "비단조"는 range 무필터 [2] 스윕 아티팩트였음. **VWAP 대비 더 깊은 할인(≥0.8% 아래)에서만 진입 = SL 출혈 차단**. 비용: 실트리거 139→51(-63%) — range 완화 동반 적용 | **적용됨-검증대기**(06-16 DB UPDATE+재시작, seeds 동기화) |
| scalping_vwap | range_position 0.25 → 0.40 (vwap -0.008과 세트) | ①완화 | **(06-16 재분석·적용)** vwap 조이기로 잃는 진입량 보전. cf [8] shadow: vwap-0.005에서 0.25<rng≤0.40 증분 **+0.30**(55.2%승, 양수), vwap-0.008에서 rng≤0.40 +1.521 vs rng≤0.25 +1.189. range 완화가 vwap 규율 하에선 중립~양 | **적용됨-검증대기**(06-16 DB UPDATE+재시작, seeds 동기화) |
| scalping_vwap | 진입창 후반(10시대) 손실 — `max_entry_hhmm` 1100→1000 | 관찰→**기각** | **(06-16 재분석)** cf [7] shadow: 10:00 컷이 drop_pnl **+0.15**(승자 죽임), 10:00~10:30 버킷은 59%승 +0.23로 오히려 양호. 9:50~10:00만 26%승 -0.086(소표본). 10시대 real 손실(-63,418/7건)은 소표본 집중, 구조적 아님 — **컷오프 단축 금지** | **기각(cf 반증)** |
| scalping_vwap | **falling-knife 60s 가드** `RANGE_BOTTOM_RECENT_FALL_60S_PCT=1.0` (`still_falling_60s`) | ③도입 | **배포됨**(9eb9e49 origin/main, 06-08 컨테이너). cf [4] 06-16 재실행: block<-1.0%가 kept_pnl 최대(+0.142)·drop 16건 31%승 -0.124 재확인 | **배포됨-검증대기**(발동 측정중) |
| scalping_vwap | 종목당 일일캡 `max_daily_entries_per_stock`=1 | ④수정→완료 | **enforcement 검증 완료**: 06-02 이후 같은날 같은종목 매수 2회+ = 0건. [R]의 다진입은 일자를 넘는 round 집계라 모순 아님 | **완료(검증)** |
| scalping_vwap | `min_exec_strength` 80→완화 | ①헛수고? — 반증 | [GE] +0.287(strength_low, n=147)은 막힌-틱 재마이닝(과적합). 현행 80에서 50건 검증 먼저 | 보류 |
| scalping_vwap | **bounce-confirmation 진입** (저점 +0.5% 회복 확인 후 매수) | ②유의미-강화(진입타이밍) | **(06-17)** 즉시 진입(현행)이 떨어지는 칼날을 잡음(케이뱅크 279570: gap-0.0088·range0.0·recent60s-0.555%로 7180 매수→7020 -2.23% SL→직후 반등). cf [5]: running_min +0.5% 회복 확인 후 진입 시 net BASE +0.018→**+0.329**(118건 57.6%). 레버: **코드** `_shared/tick/tick_evaluator.py` evaluate() range_bottom/vwap_reversion 발생부 — 신호 즉시 emit 대신 running_min 추적 후 +bounce_pct 회복 tick에서 emit(window 내 미회복 시 skip) + config 신규 `tick_screening.bounce_confirm_pct`(0.005)·`bounce_confirm_window_sec`(120), 0=비활성. **구현 완료**(`_bounce_pending` 상태머신+유닛테스트 9건, seeds 0.005). 사전 영향분석 56건: baseline net +11.83%→bounce **+28.85%**·승률 58.9%→**64.0%**(skip 6건=손실4·승2, 케이뱅크 실제 손실진입 skip 확인) | **구현됨-배포대기**(push+DB UPDATE 시 라이브) |
| scalping_vwap | "구간하단+VWAP회귀" 신호 제거 검토 | 관찰→**기각** | **(06-17)** 케이뱅크 단일 손실 계기 검토. 신호별 실현(real, 종목+당일): 구간하단+VWAP회귀 50건 44%·**-0.164%/건**(핵심·82%) / 호가+ 10건 +0.072% / 체결+ 1건. **약한 음수지 파국 아님 + 제거 시 전략 소멸(남는 11건)**. 실패모드=확인 없는 즉시 칼날매수 → 제거가 아니라 **bounce-confirmation으로 다듬기**(위 행) | **기각(과잉반응)** |
| scalping_vwap | **섹터/테마 ETF 제외 검토** (SOL/KODEX AI반도체TOP2 등) | ①헛수고/해로움 — **기각** | **(06-19)** 사용자 질문(오늘 두 ETF 손실 계기). real LIFO 72매칭: ETF 15건 53.3%승·net +0.024%·worst **-0.38%** vs 개별주 57건 31.6%승·net -0.641%·**-236,488원**·worst -3.46%. ETF=저변동→손절 회피(ETF 손절1/15 vs 개별주19/57). 오늘 KODEX(395160)/SOL(0167A0) -0.37/-0.38% tick_time_exit=노이즈. AI반도체TOP2 단독 3매칭 -8,228원(표본<5). **ETF 거래세 면제로 위 ETF net은 ~0.28%p 과소평가**(실제 ≈+0.3%). 제외 시 유일 net+ 저위험군 상실·적자 개별주만 잔존 — 진짜 손실원=개별주(bounce 가드 겨냥) | **기각 — 관찰**(ETF 표본 누적 후 재확인) |
| scalping_vwap | trailing_stop **제거** | ①해로움 — **기각** | **(06-24)** cfs_policy.py: no_trail이 양 모집단 최악권(베이스라인 Δ-9.2%p·실트리거 Δ-10.8%p). 페어드—BASE-trailing 39/61건(둘다 100%승)을 no_trail로 재생 시 8건씩 -2% SL 전환·승률 64/70%로 추락. real도 trailing 15건 +89,389가 유일 이익원. **트레일링은 이익보호 엔진, 제거 금지** | **기각(cf 반증)** |
| scalping_vwap | trailing **`tick_exit.trailing_stop_drop_pct` 0.010 → 0.005** (선택: `trailing_stop_activation_pct` 0.015→0.010 세트) | ②유의미-강화(청산타이밍) | **(06-24)** cfs_policy.py: drop0.005가 양 모집단·페어드 모두 최선권 — 베이스라인 +5.39%(Δ+7.77%p)·실트리거 Δ+4.68%p, 페어드 Δ+11.4/+12.8%p(100%승 유지·건당 ~0.3%p 더 잠금). act0.010/drop0.005는 승률 54.9% 최고. 레버: **config** `strategy_config.config.tick_exit.trailing_stop_drop_pct`(DB 즉시·재시작). 느슨화(drop0.015/act↑)는 악화. **in-sample·"큰승자 클리핑" 위험** → forward 검증 전 적용 금지 | **제안(forward-gate)** |
| daytrading | **`time_profit_lock.min_pnl_pct` 0 → 0.003** | ④수정(적용) | 트리거가 **gross 기준**(exit_manager.py:142)이라 gross (0, 0.229%] 포지션을 14:00에 잠그면 왕복비용 차감 후 net 손실 확정. 2026-06-12 deep-research 적대검증 supported(비용 산술 항등식·라이브 000080 음수체결 실증). 0.003=0.3%>손익분기 0.229%. **DB UPDATE+seeds 적용**(cf 매그니튜드는 사후선택이라 인용 안 함) | **적용됨-검증대기**(DB UPDATE 06-12·재시작/push 시 라이브) |
| daytrading | `time_profit_lock` 14:00 익절 마감 | ③도입(배포 완료) | 첫 forward 5건 20%승 +11,686 — **중립·판단불가**(합이 단일 승자 1건 의존, "14시 전환" 논거는 순환이라 폐기). 13:30 변경은 cf 격차 0.74%p가 26RT 잡음 수준 — 보류. 발동 30~50건 후 재평가 | **배포됨-검증대기**(5/50건) |
| daytrading | 트레일링 발동선 낮추기 | ②유지(변경금지) | cf 재실행: trail 1.5/1.0 = Δ**-4.40%p**(큰 승자 클리핑) 재확인. 현행 act 2.5%/drop 1.5% 유지 | 변경 금지 |
| daytrading | **VWAP눌림 오후 진입 차단** `trading_windows.pullback_end` 14:30→13:00 | ②유의미(진입) | **(06-16 적용·06-18 추가단축 기각)** 진입유형×시각: VWAP눌림 13시 17%승 -0.628(최악)·12시 +0.513. **06-18 재검증: 12:00/11:30 추가 단축은 기각** — 12시 실거래 소폭 양(+0.51%/건)이라 잘리면 양밴드 희생, candidate 929건 시간대 단조도 hold-duration 미통제(오전 188분 vs 오후 72분). 13:00 유지·forward 관찰 | **적용됨-검증대기**(06-16 DB UPDATE+재시작, seeds 동기화) |
| daytrading | **진입 피처 signal 로깅** (pre5m_change·vwap_gap·intraday_pullback·or_width) | instrumentation | **(06-16 구현·06-18 점검)** signal context에 추가(`entry_features.compute_entry_features`+유닛 7건, engine.py:917). **누적 현실: signal 99 중 신규피처 3건뿐**(~3신호/일·진입 ~8건/월) — 계측 정상이나 진입 win/loss 스윕 50건은 ~6개월. → 아래 가속 행 | **구현됨-배포대기**(코드, push 시 CI 배포·축적은 배포 후) |
| daytrading | **[신규] 진입피처 `entry_rejected` phase 로깅** (계측 ~870배 가속) | ③도입(instrumentation) | **(06-18 제안)** signal(~3/일)에만 로깅돼 누적 병목. `entry_rejected`는 ~2,875건/일·그 시점 engine에 vwap/candles/intraday_high 전부 존재(engine.py:814-817). engine.py:891 record 직전 `compute_entry_features` ctx 부착 → 하루 수천 표본·피처×forward로 [GE] 정밀화. **로깅전용·매매무영향**. 한계: 거부레짐(수락진입 직접대체 아님)·3분 forward 프록시 | **제안**(코드, 사용자 승인 시 구현) |
| daytrading | **파생ETF universe 제외** (`DerivativeEtfFilter`를 daytrading 스캐너에 적용) | ③도입 | **(06-17 구현·06-18 ETF우위 잠정관찰 철회)** daytrading은 KIS 순위 API 직접 호출이라 스크리너 미경유 → 파생ETF/인버스/레버리지 미필터. 최근 7일 후보 52종목 중 13(25%)이 파생ETF. 동일 `DerivativeEtfFilter` 재사용해 universe 제외. **06-18 주의: "일반ETF가 daytrading 승자" 잠정관찰은 권위 LIFO에 -10% 거래 부재로 아티팩트 철회 — 현 정책(파생만 제외·일반ETF 포함) 유지** | **구현됨-배포대기**(push 시 CI 배포) |
| breakout | **`scanner.volume_ratio_min` 1.5→2.0 상향** | **기각(검증 패널)** | cf는 손실 46%↓(-1.67M→-0.90M)이나 **라이브 [6]과 정반대**: volume_ratio 승자 평균 1.798 vs 패자 2.423, 저 tercile 80%승(단조 "낮을수록 좋음") — 2.0 컷은 라이브 승자를 차단. cf 승률 평탄(선택성 개선 없음)+동일데이터 스윕. **라이브 50건 tercile이 cf와 정합할 때만 재론** | **기각 — 관찰** |
| breakout | `scanner.max_change_rate` 0.25→0.20 | ②유의미(적용) | cf 재실행 0.20 = -1.67M(0.25 대비 44%↓) 재확인 + 라이브 change_rate tercile(클수록 나쁨)과 정합. 적용 후 forward 1건뿐 | 적용됨-검증대기 |
| breakout | SL `exit_rules.stop_loss.pct` 확대 | ②유지(변경금지) — 반증 | cf SL 단조증가(-0.08 +2.06M)는 timeout=익일시가 프록시의 회복낙관 아티팩트. 라이브 실현손절 전부 -3.8~7.5% 갭 관통 — SL 넓혀도 갭손실 동일 | 보류(반증 유지) |
| breakout | **변동성 역가중 사이징** (코드: `breakout(=closing_price 별칭)/engine.py` weights에 vol-discount) | ②유의미 → **사이징으론 보류(06-18 강등)** | [S] inverse_vol sum +279K(16%↓)·std↓이나 **worst(-129,964→-133,686)·p5(-71,615→-86,187) 둘 다 악화**·EV 부호 미전환(-1.46M). **변동성 신호의 올바른 활용처는 사이징이 아니라 진입게이트(max_realized_vol)** — 사이징형은 승자 보존 못함 | **보류**(게이트가 우선 레버) |
| breakout | **실현변동성 상한 진입게이트** `scanner.max_realized_vol`=**0.06** (`breakout_scanner.py` compute_realized_vol+_evaluate, 추가 API 0) | ③도입 — **cf+라이브 5선 교차검증 ✅ PRIMARY** | **(06-18 격상→적용)** breakout 유일 검증 진입레버. 5선 일치: cf보수 vol≤0.06 -1.74M→-0.73M·cf낙관 +0.82M→**+1.38M★(cf최적)**·[V]고변동손실동인(승27%·worst-6.50%)·라이브 corr(vol,승)**-0.548**(저88%/고25%)·라이브게이트시뮬 @0.06 +97,712(현행-18.6K 대비**+116K**·78%승). 한계: 음EV 잔존·최대승자 382800(rv6.98%) 절단(0.06=cf최적, 보존하려면 0.07). 코드·TDD 완료(main d6876fb) | **적용됨(0.06)-검증대기**(06-18 DB UPDATE+trading재시작+스캐너 인스턴스 0.06 검증, seeds 0.05→0.06 동기화, push 미정. forward 50건 후 재평가) |
| breakout | **ETF/파생 위생필터** `DerivativeEtfFilter` (breakout_scanner.py 미적용) | ①헛수고/해로움 — **closing_price와 정반대** | **(06-18 신규)** closing_price엔 적용했으나 **breakout엔 적용 금지**: closed ETF/레터코드 net **+81,911**(개별주 -259,200), 승자가 저변동 ETF에 집중(=max_realized_vol이 포착하는 신호). blanket 필터는 레터코드 일반테마ETF(0167A0 등)를 무차별 차단=저변동 승자 절단. **레버리지/인버스/곱버스 한정 차단만**(현 진입 5종 섹터/테마/채권혼합·filled정상). n≤6 통계불가 | **보류 — forward 관찰**(0148J0 청산결과) |
| breakout | 청산 horizon 연장(멀티데이 T3/T5·시간연장) | **기각(유니버스 아티팩트)** | **(06-19 정밀검증)** 일봉 cf(N=209)의 "T3/T5 +1.98~2.73M 개선"이 **분봉 정밀+실거래 검증서 무너짐**. `cf_breakout_precise.py`(T+1 1분봉 리플레이+T2~5 일봉): **REAL 실거래(N=15) HOLD_T3 -125,442·T5 -134,840**(현행10:00 대비, 대폭 악화) vs 합성(N=45) +336K/+303K → **부호 역전=유니버스 자기선택**(합성=KOSPI상위 대형 생존주가 추세 라이드 vs 실제=고변동 추격주가 멀티데이 갭다운에 먹힘, family 갭문제 정합). 일봉↔분봉 근사 차이 아님. 시간연장(14:00/종가)도 실거래− | **기각** |
| breakout | **하드 10:00 강제청산 → T+1 당일 트레일링 3%** (`exit_rules.force_exit` → trailing) | ②유의미 후보(약) — **forward 관찰** | **(06-19 정밀검증)** 두 모집단서 동시 견고한 유일 정책: 합성 Δ**+73,928**·실거래 Δ**+8,728**(현행10:00 대비). 단 실거래 우위 작음(15건 ≈+582/건)·worst 불변(-3.33%). 진입단위 flat 2M sim이라 절대원화≠라이브 LIFO·N15 → forward 전 보류 | **관찰** |
| breakout | **전일 US(SPX) 하락 시 진입 차단** `scanner.regime_us_gate_enabled`=true(+`regime_us_threshold` 기본0.0) | ③도입 — cf 지지(forward-gate) | **(06-26 레짐백테스트)** cf_daily `--regime` N=182(최대표본): 전일 SPX<0 차단 시 baseline -0.149%/건 → keep **+0.037%(부호전환)**, 차단분 63건 -0.499%. US tercile은 비단조(중간 최선)지만 **US<0 이진 split이 대표본서 깨끗**. in-sample·keep도 ~0(알파 아닌 리스크규율). **구현완료**: `app/common/market/regime.py`(전일 SPX ret strict-less·fail-open)+양 엔진 `_closing_price_entry` 게이트, 유닛 8건. **(07-10 문턱 양수 스윕 N=181) 문턱 상향 기각** — th 0→+0.5% keep -0.027%→**-0.436%(급악화)**, US tercile 비단조(약상승 최선·강상승 음수)라 현행 th=0이 최적 | **활성(기본 ON, threshold 0 유지)**(06-26 사용자 지시로 seeds 기본 true + 라이브 DB UPDATE+재시작. forward 검증 건너뜀 — in-sample 위험 인지·되돌림 config off로 즉시. 07-10 문턱 상향 검토했으나 기각) |
| pullback | **전일 US(SPX) 레짐 게이트 — 문턱 상향** `regime_us_threshold` 0.0→**+0.003** (게이트 키는 breakout과 동일) | ②유의미-강화(문턱, forward-gate) | **(06-26)** cf N=33 US tercile 단조(저 -2.80%/중 -1.10%/고 +0.29%). **(07-10 문턱 양수 스윕 N=32)** th=0 keep -0.707% → **+0.3% +0.234%(14건)** → +0.5% +0.358%(13건) 단조 개선(음→양)=강상승일수록 좋음. keep 14건·baseline -1.4%라 소표본. **0.0→+0.003 적용** | **적용됨(threshold 0→+0.003, 07-10)**(라이브 DB UPDATE+seeds+재시작. 소표본 위험↑·되돌림=0 즉시) |
| closing_price | 전일 US(SPX) 레짐 진입필터 | **기각 — 무신호** | **(06-26 레짐백테스트)** cf_daily `--regime` N=51: US tercile 비단조(저 -2.30%/중 -3.79%/고 -2.48%·전 분위 깊은 음수)·저(US하락) 갭다운 29%로 오히려↓. skip 무효(keep≈baseline). closing 손실=과열 진입의 구조적 오버나이트 갭(US 무관, [[강제청산]]·이격도 반증 정합) | **기각(cf 무신호)** |
| closing_price | **변동성 역가중 사이징** (코드: `closing_price/engine.py:552` weights에 vol-discount) | ②유의미 — **신규 정량화** | 2026-06-16 cf `--sizing`(사이징 레이어 신규): [V] 고변동 tercile이 손실동인(net 저-1.48%·중-3.31%·고**-3.53%**, worst 고**-7.97%**, 갭다운 고50%). [S] inverse_vol(동일총노출, cap[0.5,2.0]) = sum **+443K(16%↓)**·std↓. **단 알파 아님(여전히 -2.36M)·in-sample** | **제안** — 코드변경, forward 검증 후 |
| closing_price | 실현변동성 상한 진입게이트 | **기각 — cf/라이브 충돌** | cf는 vol≤0.05 net -2.81→-1.89% 개선처럼 보이나 **라이브 갭 정반대**: corr(vol,갭) **+0.140**(ADR-0002). breakout volume_ratio_min 기각과 같은 함정. **(06-18 재확인)** cf 0.04 흑자는 N4 신기루(0.05까지만 신뢰구간, 여전 음수)·라이브 28건 realized_vol 미기록=검증불가. **적용 금지** | **기각 — 데이터대기** |
| closing_price | **`max_ma_gap` MA20 이격도 상한 진입게이트** (`scanner.py` ma_gap_pct=계측만, 게이트 아님) | **기각 — cf 반증(신규)** | **(06-22)** 사용자 질문(미래에셋생명 06-19 진입 이격 **+61%**→주말 **-18% 갭손절 -233K = closing real 손실 -237K의 98%**). cf_daily에 `max_ma_gap` 스윕 신규 추가(N=50): 무제한 net **-2.81%** 대비 ≤0.40 -3.24%·≤0.30 -3.22%·≤0.25 -3.01% **전부 악화**(이격>0.40 17건 평균 **-1.96%** > 덜과열 33건 -3.24% → 과열일수록 오히려 나음)·≤0.15만 미세개선(-2.54%)인데 ≤0.10 -3.11% 재악화=**비단조**. **이격도는 갭다운 예측력 없음** — 미래에셋생명은 패턴 아닌 단일 tail draw. 진입변별력 0(AUC0.487) 재확인. 레버는 진입필터 아닌 사이징(06-19 0.25→0.15 적용·이 거래 2h 후) | **기각(cf 반증)** |
| closing_price | **ETF/파생 유니버스 위생** `DerivativeEtfFilter`를 `closing_price/scanner.py` universe에 적용 | ③도입(위생) | **(06-18 구현·배포)** closing_price 스캐너에 instrument 필터 전무였음 — 진입 ETF 2건(0167A0=레터코드·396500=일반ETF) 둘 다 패. universe 단계에서 레터코드/레버리지/인버스/ETN 제외(`rejection_counts['derivative_etf']` 계측). 손익효과≈0이나 파생ETF 주문거부·API낭비 차단, **승리 11건 전부 개별주라 보존 100%**. 일반ETF 396500류는 DerivativeEtfFilter 통과(회귀가드 테스트로 명시) → exclude_etf 추가배제는 n=2 보류 | **배포됨-검증대기**(main 7427685, push 06-18) |
| closing_price | `max_trading_value` 거래대금 상한 — **라이브 미적용, forward 보류** | 관찰 | **(06-18 재분석)** [6] tercile 저50/중44/고22(n=28)이나 **Fisher p≈0.12~0.23 유의성 미달** + 승평균>패평균은 삼성전자 단일 아티팩트. cf 1000억상한 net -2.805→-2.695(방향만). **어떤 임계도 승자 동반절단**(1000억=LGD+현대약품+삼성 3건 +17.2 차단, 5000억도 삼성). cf-라이브 충돌 선례 → 단독 적용 금지 | 데이터대기(forward 50건+라이브 tercile 재확인) |
| closing_price | **`capital_allocation_pct` 비중 축소** | ④수정(사이징) | **(06-18 재분석)** 갭 손실의 유일 직접 레버. 0.10→0.05~0.07: 진입불변·승리 100% 보존하며 갭다운 13건 원화손실 30~50% 축소. **단 음 EV 전략이라 알파 아닌 tail 축소 — 빈약한 +EV도 함께 축소** → 비중축소 vs 전략중단 의사결정과 결합 | 사용자 판단 대기 |
| closing_price | **진입 계측 — scanner 3종** (realized_vol·ma_gap_pct·bb_proximity) | instrumentation | **(06-18 구현·배포)** candidate context에 realized_vol(직전20일, breakout `compute_realized_vol` 재사용)·ma_gap_pct(MA20이격)·bb_proximity 기록(게이트 아님). cf/라이브 변동성 충돌(corr+0.140) 라이브 재판정 + tv↔변동성 대리변수 분리용. **발견: ma_period==bb_period==20이라 current>ma 통과분에서 bb_proximity 구조상 항상 0**(bb 점수 무력)→다음 z-score 도입 근거 | **배포됨-검증대기**(main 7427685, ~50건 축적 후 분석) |
| closing_price | 진입 계측 — 재진입 맥락 3종 (prev_entry_result·days_since_last_entry·entry_price_vs_prev_entry_pct) | instrumentation | **(06-18)** 음의 자기상관·추격매수 가설 검증용이나 스캐너(순수·KIS only) 아닌 engine DB 조회 필요(N+1 주의). confidence low·부차 가설이라 분리 | **보류(사용자 판단: 불필요)** |
| closing_price | **09:30 시간만료 청산 연장 / 트레일링** (`exit_rules.force_exit` 09:30 유지 여부) | ②유지(변경금지) — **반증** | **(06-19)** 사용자 질문(현대약품 09:30 청산 후 +9.3% 상승 계기). `cf_closing_exit.py` cf(N=50): 현행09:30 평균net -2.41% 대비 →T1종가 -2.58%·익절캡제거 -2.63%·T2/T3/T5 -2.9~-3.6%·트레일링 -2.5~-2.8% **전부 악화**. T1고가 +4.09%는 도달불가 천장(장중 고가→종가 되밀림: 09:30 28%승→종가 22%승). 현대약품=생존자편향. 비대칭(익절+5%캡 vs 손절 갭-8% 관통)이라 보유연장=갭다운 노출↑ — **청산 변경 금지, 레버는 진입·노출축소** | **기각(cf 반증)** |
| pullback | **`scanner.pullback_max` 0.10→0.08** (깊은 눌림 제거) | ②유의미(진입선별) | **(06-18 재분석)** cf-라이브-양모드 **3중 정합 유일 레버**: 보수 -1,018K→-840K(Δ+199K·신뢰하한 개선)·낙관 +148K→+184K·라이브[6] pullback tercile 저75/중80/고**50**(깊을수록 패). 결합밴드[0.03,0.08]는 보수 승률 40.8→**51.5%**. 절대부호 음수(tail 트리밍)·N19·cf유니버스≠라이브(즉시발효 보류 권고였으나 **사용자가 forward-gate 실험 결정**) | **적용됨-검증대기**(06-18 DB UPDATE+재시작·seeds 동기화. forward 50건 후 라이브 tercile 재확인·정합 깨지면 롤백) |
| pullback | `scanner.pullback_min` 0.05→0.03 (얕은 눌림 추가=승자진입 확대) | **기각(낙관 인공물)** | **(06-18)** 보수 Δ+38K(건당 ~break-even), 헤드라인 낙관 +731K의 거의 전부가 **분할익절 사다리 고가인정 인공물**. 0.03~0.05 구간 라이브 관측 사실상 0=외삽. "승자 확대" 인과는 분할 사다리 포착 가정 없이 불성립 | 기각 |
| pullback | `scanner.min_score` 50→60 | **기각(cf-라이브 충돌)** | **(06-18)** cf 두 모드 ★이나 라이브 total_score tercile 저50/중88/고67 **비단조(중>고)**. N 49→24 반토막+70서 재악화=과적합. score 공식이 밴드와 중첩(이중계상). 진입축소라 "승자확대"와 상반. breakout vrm 함정 | 기각 |
| pullback | `scanner.high_change_max` 0.18→0.14 | **기각(cf-라이브 충돌)** | **(06-18)** cf 두 모드 강한 단조개선이나 라이브[6] 정반대(高-hc=승·저-hc=최악이 06-16/18 두 분석 공통 안정신호). 0.14 상한은 라이브 83%승자(중·고) 절단+진입 군집(0.16~0.18) 절멸 위험. breakout vrm 함정 재현 | 기각 |
| pullback | 변동성 사이징·SL·재진입캡 | ②유지(변경금지) | **(06-18 재확인)** [V] 변동성 비단조(中 최선)·inverse_vol tail악화 → 변동성 사이징 무효(closing/breakout과 반대). SL -0.045: 손절 전부 -4.6~-6.0% 갭관통(무효, C8 -2% 기각). [R] 단조는 분할익절 생존편향(진짜 재진입 1건) — 캡 금지 | 유지 |
| swing_ma20 | **전략 비활성화** `is_active=false` | ⑤평가 → **중단** | real 11종결 36%·-92,379(전 전략 최악). 손익분기 승률 72%(승+2.35% vs 패-6.0%)>>라이브 36%, 멀티데이 갭이 손절선 관통, 도입 백테스트 미재현 → 튜닝 불가. **비활성화**(코드 제거 아님·가역). 보유 5종목은 다음 장중 엔진 init 시 자동 시장가 청산 or 수동 선청산. [ADR 0003] | **비활성화 적용·배포검증**(DB+seeds), 보유 청산 대기 |
| swing_ma20 | (참고) 손절 재진입 쿨다운·무손절 설계 | — | 비활성화로 무의미화 — 재활성화 시 재검토 | 보류(전략 중단) |
| swing(공시) | "무반응 정리" 청산 정책 | ②관찰 | N=1 불변 | 데이터대기(N=1) |
| swing(RSI) | `rsi_threshold` 32 유지 | ②유지 | 백테스트 기각(06-04) 불변. 후보 0 정상 | 기각 유지 |

### 이번 분석을 관통하는 핵심 인사이트 3가지
1. **cf 단독 신호는 적용 근거가 못 된다 — 라이브 교차 확인이 게이트다.** breakout `volume_ratio_min` 상향은 cf에서 손실 46%↓로 보였지만, 같은 지표의 라이브 실거래 tercile은 정반대(낮을수록 승)였고 코드 확인 결과 지표 정의도 동일했다. cf 유니버스(마스터 상위 200 자기선택)와 라이브 유니버스(스크리너 통과분)의 모집단 차이가 방향까지 뒤집을 수 있다. 적용 전 체크리스트에 "라이브 [6] tercile 방향 정합"을 추가했다.
2. **"익절 마감" 류 게이트는 net 기준인지 먼저 봐야 한다.** time_profit_lock이 gross +0~0.3%를 잠그면 수수료 차감 후 손실이 확정된다(5건 중 4건). cf가 +4.07%p를 보여줘도 같은 gross 기준이면 결함을 같이 갖고 있다. 임계값 파라미터는 "무엇 기준의 0인가"까지 확인.
3. **막 배포한 레버는 건드리지 말고 forward를 모은다.** scalping_vwap은 vwap_gap(-0.005, 06-05 enforce)과 knife 가드(06-08 배포) 두 레버가 동시에 새것이다. 지금 -0.008 조이기나 다른 변경을 얹으면 어느 레버의 효과인지 영원히 분리 불가 — 출혈이 보여도 검증 윈도우를 지킨다.

---

## scalping_vwap — 66 종결 42%·-123,459 / vwap -0.008 조이기 cf 지지·제안 (06-16 재분석)

### 1. 전략 요약
66건(real), 28승38패 **42%**, -0.31%/건, **-123,459**(LIFO). 청산 분해: **tick_stop_loss 18건 0%승 -217,264 + tick_no_momentum 3건 -9,544 = 출혈 -226,808**, 견인 tick_trailing_stop 12건 92%승 +81,551 + tick_time_exit 32건 50% +16,745 + tick_take_profit 1건 +5,053(+103,349). **구조가 명확하다: 손절 18건만 거르면 흑자.** 견인 +103K vs 출혈 -227K — SL 도달 진입(18건)이 견인분 전부를 상쇄하고도 적자.

진입신호([4]): 구간하단+VWAP회귀 49 / 호가+구간하단+VWAP회귀 10 / 체결+… 1. 시간대([5]): 9시 58건 45% -55,422 / **10시 7건 29% -63,418**(건당 -9.1K) / 11시 1건 -4,619. 10시대 손실은 소표본 집중(아래 §4에서 cf 기각).

### 2. 진입 게이트 평가
candidate 1,092 · signal_shadow 2,575 · signal 226 · entry 60. entry_rejected 60,344.

**[GE]** 정당(음수): signal_cooldown -0.423 / no_entry -0.163 / day_downtrend -0.157 / below_vwap_day -0.131 / low_price -0.093 / blacklisted -0.031 / volume_low -0.019 / after_morning -0.018 / low_tick_rate -0.011 / 5min_downtrend -0.011. **과차단 후보(+)**: not_market_leader **+0.716**(n=68) / change_low +0.408(n=166) / strength_low +0.287(n=147). 셋 다 막힌-틱 forward가 크지만 n<60~170 + forward≠실현 원칙(트레일링/300s 통과 미확인) — 관찰 유지, 적용 금지.

**falling-knife 60s 가드(9eb9e49)**: 06-08 배포 후 발동 측정중. cf [4] 06-16 재실행에서 block<-1.0%가 kept_pnl 최대(+0.142)·drop 16건 31%승 -0.124로 정당성 재확인.

### 3. 지표 ↔ 손익 상관 (N=66)
- **재진입([R], 일자 무관 round 집계)**: 1회 진입 21round 33% **-133,294**(손실 전부) / 2-3회 33round 48% +17,457 / 4-6회 4round 100% +25,426 / 7회+ 8round 12% -33,048. **단발 진입이 손실원, 2~6회 분할이 수익** — 그러나 같은날 캡=1은 enforcement 검증 완료(중복 매수 0). [R]의 다진입은 여러 날에 걸친 round라 캡과 모순 아님.
- **change_rate**(candidate, n=35 참고용): 승 7.78 vs 패 5.99, 경계 6.31/8.21, tercile 저25/중25/고**64** → **클수록 좋음(단조)**. 표본 35로 참고용선(30~50) — 스크리너 `min_change_rate` 상향 후보지만 즉시 적용 금지.
- **volume_change_rate**(n=35 참고용): 승 136 vs 패 177, 경계 132/174.7, tercile 저58/중31/고**20** → **클수록 나쁨(단조)**. 거래량 급증 과열 종목이 패. 표본 부족.
- **[핵심] cf 진입 위치(vwap_day_gap)**: VWAP 대비 진입 할인폭이 깊을수록 승률·pnl 단조↑(§4). 이게 가장 강한 선별 레버.

### 4. 튜닝 조정점 제안
사용자 요청("손실 낼 확률 높은 종목 매수 안 하도록 선별") 직답: **VWAP 대비 진입 할인폭(vwap_day_gap)이 가장 강한 선별 신호다.** 더 깊이 할인된(VWAP 아래) 종목만 사면 승률↑·SL 출혈↓.

1. **【제안·②유의미-강화】`tick_screening.vwap_max_gap_pct` -0.005 → -0.008** (config 키, DB 즉시): VWAP +0.2%까지가 아니라 **VWAP -0.8% 아래에서만 진입**. 운영점(range≤0.25)에서 cf 단조 개선 확정 —
   - [6] 실트리거(signal+entry): -0.005 → 139건 51%승 +0.018 / -0.008 → 51건 **63%승 +0.180**.
   - [8] shadow(라벨 모집단): -0.005 → 612건 53%승 +1.043 / -0.008 → 358건 **58%승 +1.189** (win·pnl 동시↑).
   - 06-11엔 "비단조 보류"였으나 그건 range 무필터 [2] 스윕의 아티팩트(★=-0.006 후 pnl 하락은 진입량 감소 탓). **운영점에선 단조** — 이번에 firm-up.
   - **비용**: 진입량 실트리거 139→51(-63%)·shadow 612→358(-42%). 진입 굶주림 방지 위해 #2 동반 권장.
2. **【제안·①완화, #1과 세트】`tick_screening.range_bottom_threshold` 0.25 → 0.40** (config 키, DB): vwap 조이기로 잃는 진입량 보전. cf [8] shadow에서 vwap-0.005 기준 0.25<rng≤0.40 **증분 +0.30**(55.2%승, 양수), vwap-0.008에서 rng≤0.40(+1.521) > rng≤0.25(+1.189). **vwap 규율이 잡힌 상태에선 range는 완화해도 중립~양** — 진입량을 회복하면서 품질은 vwap이 지킨다.
3. **【기각·cf 반증】10시대 cutoff 단축(`max_entry_hhmm` 1100→1000)**: cf [7] shadow에서 10:00 컷이 drop_pnl **+0.15**(승자 죽임), 10:00~10:30 버킷은 59%승 +0.23로 오히려 양호. 9:50~10:00만 26%승. real 10시 손실(-63,418/7건)은 소표본 집중이지 구조 아님 — **단축 금지**.
4. **【관찰】스크리너 `min_change_rate` 상향 / `min_volume_change_rate` 검토**: [6]에서 change_rate 클수록·volume_change_rate 작을수록 승(단조)이나 n=35 참고용. 50건 누적 후 재검증.
5. **【제안·구현 후보】bounce-confirmation 진입 (코드+config)**: 현행은 신호 즉시 진입이라 떨어지는 칼날을 잡는다(2026-06-17 케이뱅크 279570: range_position 0.0·vwap_gap -0.0088·recent_60s -0.555%로 7,180 매수 → 7,020 -2.23% SL → 직후 7,180 반등 = SL이 정확히 바닥을 잡고 휩쏨). cf [5]: running_min 대비 **+0.5% 회복을 확인한 tick에서 진입**하면 net BASE +0.018 → **+0.329**(118건 57.6%, window 내 미회복 시 진입 skip=칼날 회피). 레버: 코드 `_shared/tick/tick_evaluator.py` `evaluate()`의 range_bottom/vwap_reversion emit부에 running_min 추적 상태머신 추가 + config 신규 `tick_screening.bounce_confirm_pct`(0.005)·`bounce_confirm_window_sec`(120)(0=비활성). **조기청산(SL 조이기)과 혼동 금지** — 그건 휩쏘로 역효과(아래 §청산), 이건 진입 타이밍 지연이라 반대로 net↑. **진입 표본 줄어드니(window 미회복 skip) forward 관찰 전제.**
6. **【기각·과잉반응】"구간하단+VWAP회귀" 신호 제거**: 케이뱅크 단일 손실 계기로 검토했으나 기각. 신호별 실현(real, 종목+당일 페어): **구간하단+VWAP회귀 50건 44%승 -0.164%/건**(핵심 신호·전체의 82%) / 호가+구간하단+VWAP회귀 10건 +0.072% / 체결+ 1건 +1.0%. 핵심 신호가 **약한 음수지 파국이 아니며**, 제거 시 전략이 사실상 소멸(남는 11건). 실패모드는 "확인 없는 즉시 칼날 매수"이므로 제거가 아니라 **5번 bounce-confirmation으로 다듬는 게 정답**(확인신호 붙은 호가/체결 변형이 양수인 것도 같은 방향 — 진입에 확인을 더하라).
7. `min_exec_strength` 80 완화 — [GE] strength_low +0.287은 막힌-틱 재마이닝(과적합), 반증 유지.
8. **【기각·휩쏘】VWAP 회귀실패 조기청산(SL 조이기)**: -2% SL 전에 작게 끊는 아이디어를 461건 틱 리플레이로 검증 — 전부 net 하락(타이트SL -0.6%=Δ-115%p, VWAP-gap -1.0%=Δ-171%p). MAE 분포상 **결국 이기는 거래의 45%가 -0.6%, 30%가 -0.8%까지 빠졌다 반등** → 조기손절은 승자를 휩쓴다. 평균회귀 매수라 추가 하락은 정상 과정, 넓은 -2% SL 유지가 옳음. 진입 타이밍(5번)이 레버지 청산 조이기가 아님.

### 5. 전략 자체 평가
66 종결 42%·-123K. 손절 18건이 견인분(+103K)을 전부 상쇄 — **진입 품질이 유일한 레버**(청산룰은 이미 트레일링 92%승으로 잘 작동). vwap -0.008 + range 0.40 조합이 cf 양 모집단에서 지지되는 **첫 동시-적용 가능한 선별 강화** — 06-11~12의 미결 관찰 2건을 cf [7][8]로 검증한 결과다. 단 **gross 엣지가 얇아(real 42% < gross 53%) 단독 흑자 전환 보장은 못 함** — forward로 SL 비율·net 추이를 본다. 비중(alloc 0.2) 유지. 적용은 `/strategy-tuning-run`(사용자 승인).

**변경 이력**
- 2026-05-27 scalping_vwap 도입(VWAP회귀 5분, SL -2%, net+0.34% 백테스트).
- 2026-05-28 config row 단일화. 첫 8 종결 38%·-7,333.
- 2026-06-01 26 종결 35%·-14,031(FIFO). 캡 3→1 배포. strength_low 완화 반증.
- 2026-06-04 33 종결 36%·-66,265(FIFO). cf 표본 확대로 **vwap_max_gap_pct 0.002→-0.005 적용**(DB+seeds dd467fc).
- 2026-06-08 한켐 falling-knife 규명 → **60s 가드 구현**(9eb9e49). vwap_gap은 06-05부터 실제 enforce 확인.
- 2026-06-11 **LIFO 전환** 52종결 42%·-119,122. 캡=1 enforcement 검증 완료(같은날 중복 0). knife 가드 **배포 확인**(06-08 컨테이너)·발동 0(3거래일). cf 재실행 ★=-0.006 — 현행 유지, -0.008 조이기 보류(비단조·n=34, 검증 패널). 신규 관찰 2건: 10시대 손실 집중(10일 손실 58%), range_position 완화 가능성(둘 다 cf 도구 확장 후 검증).
- 2026-06-12 **C9 cf 도구 정비(분석 도구만, 라이브 무영향)**: `counterfactual_scalping_vwap.py`에 **[7] 진입시각 컷오프 스윕**(KST 진입틱, 실트리거/게이트적용/shadow 3모집단 분리)·**[8] 페어그리드 확장**(현행 vwap=-0.005 행 × range_position {0.25/0.40/제거}) 추가 — 06-11 도구갭(현행 vwap 행 부재·진입시각 차원 없음) 해소. 10시대 손실·range 완화는 다음 분석서 재검증. deep-research에서 발견한 **universe 누수**(틱엔진이 stream:market:tick 전체 소비, 자기 candidate 검사 없이 타 전략 편승; 0162Z0 파생ETF 06-10·11 실체결)는 정합성 문제이나 **손익 레버 아님**(편승 +8,956 vs 자기후보 -63,478) → C4 불확실·관찰.
- 2026-06-16 **scalping_vwap 집중 재분석**(66종결 42%·-123,459 LIFO). 06-12 추가한 cf [7][8]로 미결 관찰 2건 검증: ①**range_position 완화 = cf 지지**([8] shadow vwap-0.005에서 0.25<rng≤0.40 증분 +0.30) → 제안 등재(vwap와 세트). ②**10시대 cutoff 단축 = 기각**([7] shadow 10:00 컷이 +0.15 승자 죽임, 10:00~10:30은 59%승). **06-11 보류했던 vwap_max_gap_pct -0.005→-0.008이 운영점(range≤0.25)에서 단조 개선으로 firm-up** — [6] 실트리거 51%→63%·[8] shadow 53%→58%, win·pnl 동시↑. 06-11 "비단조"는 range 무필터 [2] 스윕 아티팩트. **제안 등재**(cf 지지, 적용 전 forward 전제). 청산구조: 손절 18건 -217K가 견인 12건 트레일링 +82K 전부 상쇄 = 진입품질이 유일 레버.
- 2026-06-16 **적용**: `vwap_max_gap_pct` -0.005→**-0.008** + `range_bottom_threshold` 0.25→**0.4** (둘 다 tick_screening). **Oracle DB UPDATE**(즉시 라이브)+trading 재시작(핫리로드 좀비 회피)+`seeds.py` 동기화. 근거 cf [6]/[8](§4). 다음 분석서 forward ~50건으로 SL 비율·net 재평가.
- 2026-06-17 **bounce-confirmation 구현 후보 등재 + 2건 기각**(라이브 무변경, 분석·큐만). 계기: 케이뱅크 279570 즉시-칼날매수 손실(7,180→-2.23% SL→직후 반등). ①**bounce-confirmation**(저점+0.5% 회복 확인 후 진입, cf [5] net +0.018→+0.329) 구현 후보 등재(코드 tick_evaluator.py+config). ②**"구간하단+VWAP회귀" 제거 기각** — 핵심신호 82%·gross -0.164%/건(약한 음수·파국 아님)·제거 시 전략 소멸, 다듬기로 방향. ③**조기청산(SL 조이기) 기각** — 461건 MAE 분석상 승자 45%가 -0.6%까지 빠졌다 반등→휩쏘, 전 변형 net 하락. 신호변형 실현: 구간하단 50건 44%/-0.164, 호가+ 10건 +0.072, 체결+ 1건 +1.0.
- 2026-06-17 **bounce-confirmation 구현**: `tick_evaluator.py`에 `_bounce_pending` 상태머신(신호 확정 시 즉시 emit 대신 저점 추적→+`bounce_confirm_pct` 회복 tick에서 emit, `bounce_confirm_window_sec` 만료 시 skip) + config 키 2종 배선(engine.py)·seeds 0.005/120·유닛테스트 9건. 사전 영향분석(56건): baseline net +11.83%→bounce +28.85%·승률 58.9%→64.0%(skip 6건 중 손실 4·승 2, 케이뱅크 실제 손실진입 skip 확인). 다른 tick 전략은 기본 0.0이라 무영향. **push(CI 배포) + DB UPDATE 시 라이브**, forward ~50건 후 효과 재평가.
- 2026-06-18 **bounce 모멘텀 가드 구현+배포(0.0)**. 계기: bounce-confirmation 라이브 후 *첫* 두 진입(우리기술 032820 -1.55%·대한전선 001440 -2.05%)이 둘 다 실패 — 진입 확인틱 `recent_60s_pct`가 -0.80/-0.24로 60초 추세는 여전히 하락 중이었음. 진단: bounce 확인이 **단일 최저틱(running_min)+0.5% 회복**만 보므로 지속 하락장의 데드캣 반등틱(둘 다 회복폭 0.56/0.61% = 임계선)에 그대로 매수. 레버: `tick_evaluator.py` bounce 확인 블록에 **모멘텀 가드** 추가 — 확인틱에서 `window.price_change_rate(60s) < bounce_min_recent_60s_pct`면 진입 보류(대기 유지, 추세가 flat/up 으로 돌거나 window 만료까지) + 진입 record `recent_60s_pct`를 확인틱 값으로 갱신. config 신규 `tick_screening.bounce_min_recent_60s_pct`(기본 None=비활성, 0.0=flat-or-up 요구), engine.py 배선·seeds 0.0·유닛테스트 7건. **배포: main `1289e30` push(CI) + Oracle DB UPDATE(`jsonb_set` 0.0) + trading 재시작, 라이브 로그로 `bounce_min_recent_60s_pct=0.0` 로드 확인.** 사전 영향분석(45일 real 63종결, 신호시점 recent_60s 프록시): 가드@0.0이 21승/27패 차단, 잔존손익 -41,422(전체 -93,316서 **+51,894 개선** — 모든 임계값 0.0~-1.0서 순이득). 단 **승리 진입의 81%(21/26)도 차단** — 이 전략은 구조적으로 음수 모멘텀 눌림목 매수라 최대 승자(대한전선 +3.59%·화신정공 +3.62%·LG디스플 +3.43%)도 음수 r60에서 나옴 → 가드는 **승률 개선이 아니라 -2% 손절 꼬리 트리밍**(통과분 승률 33%로 오히려↓). ⚠️ 이 분석은 신호시점 모멘텀+영구차단 가정이라 **상한선**: 실제 가드는 +0.5% 반등 *후* 확인틱(모멘텀 더 높음)을 보고 대기→재진입도 가능하므로 실차단은 더 적음. in-sample 최선은 -0.1(+65,019, 승률 42% 유지)이나 0.0과 4건차=노이즈. **0.0 유지·forward 20~30건 후 `bounce_waiting(momentum...)` 로그로 재평가.**
- 2026-06-19 **스캘핑 ETF 제외 검토 — 기각**(사용자 질문, 라이브 무변경). 오늘 SOL(0167A0)/KODEX(395160) AI반도체TOP2 두 ETF 손실 계기. real LIFO 72매칭 ETF/개별주 분리: **ETF 15건 53.3%승·net +0.024%·worst -0.38%** vs **개별주 57건 31.6%승·net -0.641%·-236,488원·worst -3.46%**. ETF=저변동→손절 회피(손절 ETF1/15 vs 개별주19/57). 오늘 두 건 -0.37/-0.38% tick_time_exit=노이즈, AI반도체TOP2 단독 3매칭 -8,228원(표본<5). **ETF 거래세 면제로 위 net ~0.28%p 과소평가**(실제 ≈+0.3%). 제외 시 유일 net+ 저위험군 상실·적자 개별주만 잔존 → **기각, 진짜 손실원=개별주([[scalping-bounce-momentum-guard-2026-06-18]] 겨냥).** ETF 표본 누적 후 재확인.
- 2026-06-24 **trailing_stop 제거/변경 검토**(사용자 질문, 라이브 무변경). 신규 도구 `cfs_policy.py`(청산 '정책' 비교 — 동일 진입군에 SL/timeout 고정, trailing act·drop·floor만 변화 + BASE-trailing 청산건 페어드 매칭). 같은 커밋에서 `counterfactual_scalping_vwap.py`의 `simulate_exit` **min_floor 미반영 버그 수정**(라이브 0.004 추가, 베이스라인 정합). **결론: 제거=명백 악화(no_trail 양 모집단 최악권 Δ-9.2/-10.8%p, 페어드서 BASE-trailing 100%승 건이 8건씩 -2% SL 전환), 변경=drop 1.0%→0.5% in-sample 최선권(Δ+7.77%p·페어드+11~13%p, 100%승 유지)**. real도 trailing +89,389가 유일 이익원·손실은 SL -268,894 지배. 트레일링=이익보호 엔진. drop 조이기는 **config `tick_exit.trailing_stop_drop_pct`** 즉시레버지만 in-sample·큰승자클리핑 위험 → forward-gate 제안만 등재(조치 큐). min_floor 0.004 존치(꼬리방어, in-sample 영향 ≈0).

---

## pullback (눌림목반등) — 19 종결 68%·-58,213 / `pullback_max` 0.08만 forward-gate, 나머지 기각·음 EV (06-18 재분석)

### 1. 전략 요약
19건(real), 13승6패 **68%**, +1.26%/건, **-58,213**(LIFO). 수익(13건 전부 분할익절): +5% 4건 +104,277 / +2% 5건 +50,412 / +4% 4건 +31,100(**+185,789**). 손실(6건): 손절 5건 **-229,723**(-4.6/-4.7/-4.9/-5.1/-6.0%) + 시간만료11:00 1건 -14,279(**-244,002**) — **손실 6건 전부 9시 매도 = 익일 개장 갭다운, SL -4.5% 관통**. 익절 다수를 큰 손절이 상쇄하는 구조 지속. **표본 N=19는 전 전략 최저 신뢰선 — 진짜 독립진입 ~9건**.

### 2. 진입 게이트 평가
candidate 16 대비 quality_block 1,373(정상 강필터). entry 12, order_failed 27, entry_rejected 1. 차단 사유: low_trading_value 890·insufficient_high_change 392·pullback_out_of_range 210·excessive_high_change 148 — 최대 차단은 거래대금·high_change 밴드(score 차단 11건뿐).

### 3. 지표 ↔ 손익 상관 (N=19)
- **재진입([R])**: 단발진입 4round 0%/**-177K**(손실 전부), 다진입 양수. **단조상승은 분할익절 사다리 생존편향 아티팩트**(진짜 독립 재진입 1건, 진입단위 실승률 4/9=44%) — 캡 금지 결론은 표본부족으로 유지하되 근거를 "단조"로 들지 말 것. **재진입은 레버 아님**.
- **pullback_pct**: 승0.072 vs 패0.079, tercile 저(8)75% 중(5)80% 고(6)**50%**(경계 0.068/0.078) → **깊을수록 패**(약하나 cf 양모드와 정합 — §4 핵심).
- **high_change_pct**: 승0.175 vs 패0.158, tercile 저(7)43% 중(6)83% 고(6)83% → 라이브는 **낮을수록 패**처럼 보이나 06-16엔 저33중100고50으로 **분석마다 뒤집힘(N=19 노이즈)**. cf와 정반대(§4).
- **total_score**: 저50중88고67 비단조 / **trading_value**: 승273B≈패273B **변별력 0**.

### 4. 튜닝 조정점 제안 (cf_daily 확장스윕 보수+낙관 양모드, universe 300, baseline 보수 N=49 40.8% -1,018K / 낙관 61.2% +148K)
> cf 보수모드는 분할익절 사다리 미반영(timeout=익일시가 청산)=과대 음수 **하한**, 낙관모드는 고가 전량인정=과대 양수 **상한**. 진짜 엣지는 사이, 라이브(68%/+1.26%)는 낙관 위. **상대비교(어느 임계가 나은가)는 두 모드 일치 시 견고, 절대부호는 분할 사다리 포착도 의존.**

1. **【forward-gate·②유의미】`scanner.pullback_max` 0.10→0.08** (깊은 눌림 제거 = 손실진입 축소): **cf-라이브-양모드 3중 정합 유일 레버.** 보수 -1,018K→-840K(Δ**+199K**, 신뢰하한에서 개선·승 40.8→45.5%)·낙관 +148K→+184K·라이브[6] pullback tercile 고(깊음) 50%승(최악). 결합밴드 [0.03,0.08]는 보수 N49→68 승률 **40.8→51.5%**·낙관 +148K→**+583K**. **단 절대부호 여전히 음수(tail 트리밍, 알파 아님)·N19·cf유니버스(마스터상위300 자기선택)≠라이브 → 즉시적용 보류, forward 50건 후 라이브 tercile 재확인.**
2. **【기각·낙관 인공물】`scanner.pullback_min` 0.05→0.03** (얕은 눌림 추가 = 승자진입 확대): 사용자의 "이득 진입 확대" 요구 직격 후보였으나 기각. 보수 Δ+38K(건당 ~break-even)인데 헤드라인 낙관 +731K의 거의 전부가 **분할익절 사다리 고가인정 인공물**. 0.03~0.05 구간 **라이브 관측 사실상 0**(승0.072/패0.079, tercile 경계 0.068/0.078=전부 현행밴드 안) → 라이브 검증 불가 외삽. "승자 확대" 인과는 분할 사다리 포착 가정 없이 불성립.
3. **【기각·cf-라이브 충돌】`scanner.min_score` 50→60**: cf 두 모드 ★(보수 -213K·낙관 +263K)이나 라이브 total_score tercile **비단조(저50중88고67, 중>고)** + N 49→24 반토막 + 70서 재악화=과적합 시그니처 + score 공식이 pullback근접·high_change 포함해 밴드와 **중첩(이중계상)** + 진입축소라 "승자확대"와 상반. breakout volume_ratio_min 기각 함정.
4. **【기각·cf-라이브 충돌】`scanner.high_change_max` 0.18→0.14**: cf 두 모드 강한 단조개선(낙관 70%승)이나 라이브[6] **정반대**(高-hc=승·저-hc=최악이 두 분석 공통 안정신호). 0.14 상한은 라이브 83%승자(중·고 tercile) 절단 + 진입 군집(0.16~0.18) 절멸로 전략 정지 위험. breakout vrm 함정 재현.
5. **【유지】사이징·SL·재진입캡 변경금지**: [V] 변동성 비단조(中 최선)·[S] inverse_vol sum +5%지만 tail·p5 악화 → **변동성 사이징 무효**(closing/breakout의 inverse_vol과 반대). SL -0.045: 손절 전부 -4.6~-6.0% 갭관통(SL로 못막음, C8 -2% 부호반전 기각). 재진입 캡 금지(§3).

### 5. 전략 자체 평가
real 68%·-58K, **표본 최저(독립진입 ~9건)**. 사용자 질문 직답: **"손실 진입 축소"는 한 종류(깊은 눌림 >0.08)만 부분 가능(forward-gate), "승자 진입 확대"는 라이브 검증 불가한 낙관 인공물이라 기각.** 주된 손실(6건 100% 익일 갭다운)은 진입게이트로 못 거른다 → 진입튜닝으로 흑자 전환 불가(deep-research 06-12 "4전략 gross 적자" 정합). pullback도 closing_price처럼 **사이징축소 vs 전략유지가 진짜 결정**이나 변동성 사이징 무효라 **균등 비중축소뿐**. 4-skeptic 적대검증 패널 만장일치(밴드·min_score·high_change_max·음EV명제 전부 refuted), 교집합=pullback_max 0.08 단일 forward-gate. **신규 적용 0건, forward-gate 1건.**

**변경 이력**
- 2026-05-13 진입 임계값 강화(2496c4e). 2026-05-26 high_change_max 0.20→0.18.
- 2026-06-01~04 real 13건 69%·-41,986(FIFO). cf 현행 유지 재확인.
- 2026-06-11 **LIFO 전환** 17종결 71%·-52,259. 테스(095610) 고아 매수 10주가 FIFO에서 +165K 허수 익절을 만들던 것이 LIFO로 제거(실제 +28,684). cf 재실행 동일 — 현행 유지.
- 2026-06-12 **deep-research 보강**: ①**[R] "순번 단조→캡 금지" 정정** — 분할익절 사다리 생존편향 아티팩트, 진짜 재진입 1건·진입단위 승률 44%(§3). ②손절 5건은 오버나이트 갭 아닌 **익일 09:00~09:31 개장 직후 급락**(MAE -5~-12%), "N일 미반등 조기청산"은 cf Δ=0 무의미. ③**C8 SL -4.5→-2% 기각**(라이브 분봉: 테스 09:11 -2.19% 관통 후 익절 → SL -2%면 +30,200이 -15,200). ④C7: 테스 095610 06-05 lot 10주 KIS 실잔고 대조 필요(0주면 장부 정정만, holding 복원 경로 점검). 현행 유지.
- 2026-06-16 deep-research(Dante 2전략 재조사) — cf_daily 재실행(baseline N=35 34.3% -904K). SL 스윕 전부 음수(★ -0.04 -795K vs 현 -0.045 -904K, 미미). **분할매수가 이익원 재확인**([R] 단발진입 4round 0%/-177K vs 2~3회 82%/+85K, 순번 단조 상승). **사이징: cf `--sizing` [V] 고변동이 오히려 더 나음(net 고-0.88% vs 저-1.87%), inverse_vol sum +21K뿐·tail 악화 → closing/breakout과 반대로 변동성 사이징 무효.** 결론 불변 — 현행 유지.
- 2026-06-18 **pullback 집중 재분석**(19종결 68%·-58,213 LIFO). 사용자 질문: 손실진입 축소/승자진입 확대로 수익개선 가능?. cf_daily **확장 스윕**(pullback_min/max·min_score·min_trading_value·max_bearish 추가) **보수+낙관 양모드**(universe 300, baseline 보수 N49 40.8% -1,018K / 낙관 61.2% +148K) + 진입밴드 결합런(override) + **4-skeptic 적대검증 패널**. **결론: 부분 가능(꼬리 트리밍, 흑자전환 아님).** ①**`pullback_max` 0.10→0.08(깊은눌림 제거)이 cf-라이브-양모드 3중 정합 유일 레버**(보수 Δ+199K·라이브[6] 깊을수록 패) → **forward-gate 등재**(즉시적용 보류·절대부호 음수·N19·cf유니버스≠라이브). 결합밴드[0.03,0.08] 보수 승률 40.8→51.5%·낙관 +583K. ②**`pullback_min` 0.05→0.03(승자확대) 기각** — 낙관 +731K는 분할익절 사다리 인공물(보수 break-even)·0.03~0.05 라이브 표본 0=외삽. ③**min_score 60·high_change_max 0.14 둘 다 기각** — cf-라이브 충돌(breakout vrm 함정 재현·라이브 tercile 정반대). ④사이징/SL/캡 막다른길 재확인. **신규 적용 0, forward-gate 1(pullback_max 0.08).** 적대검증 패널 4명 만장일치 refuted, 교집합=pullback_max 0.08.
- 2026-06-18 **적용(사용자 판단 forward-gate): `scanner.pullback_max` 0.10→0.08**. 즉시발효 보류 권고였으나 사용자가 라이브 실험 결정. **Oracle DB UPDATE**(`jsonb_set {scanner,pullback_max} 0.08`, name='pullback_strategy', 검증 SELECT=0.08) + **trading 재시작**(핫리로드 워처 좀비 재확인 — engine:reload NUMSUB=1·PUBLISH=1인데 "리로드 신호 수신" 로그 0, [[reload-watcher-hardening]]) → 14:34 클린 기동(EGW00215 storm 0건)·재시작 후 스캔 out_of_range 4→5·passed 1→0으로 0.08 발효 확인. `seeds.py:326` 동기화. 근거 cf-라이브-양모드 3중 정합(§4-1). **forward ~50건 후 라이브 tercile(깊을수록 패) 유지·net 부호 이동 재평가, 정합 깨지면 롤백.**

---

## daytrading — 47 종결 36%·-47,204 (06-18 진입품질 재검증) / 진입엣지가 본체 음수, 계측 누적이 병목

> **🎯 2026-06-16 진입 선별 재분석**(`analyze_strategy_pnl.py --indicators` + `counterfactual_daytrading.py` + 진입유형×진입시각 직접 매칭 쿼리). scalping_vwap처럼 "확실히 수익 내는 진입조건"을 찾는 게 목적.
>
> **🔁 2026-06-18 진입품질 재검증**("손실 진입↓·수익 진입↑ 가능?" 사용자 요청 → 5각도 독립 적대검증 워크플로 + 완전성 비평). 종결 표본 변동 없음(47건, 06-16과 동일). **결론: 진입 게이트를 지금 손댈 데이터 근거가 없다** — 게이트는 이미 정당·선별적이고(신호→진입 19.5%, [GE] 막힌 틱 음수), 단일 진입지표 엣지는 없으며(아래 반증), **두 신호유형 모두 진입 직후 forward 음수**(vwap_pullback -0.079%/n=32, orb -0.155%/n=3)다. 가장 가치 있는 행동은 **③`entry_rejected`에 진입피처 로깅을 추가**해 계측 모집단을 ~870배(3/일→2,875/일)로 키우는 것 — 실거래 진입은 ~8건/월이라 win/loss 스윕 50건은 ~6개월, signal 피처도 3건뿐이라 **forward 프록시로 우회해야** 한다. 신규 반증: ①candidate **877건**에서 change_rate 비단조 재확인(0.02-0.04 −0.01/0.04-0.06 0.00/0.06-0.08 −0.14/0.08-0.10 +0.06 → [6]의 "고변동 14%"=26표본 아티팩트, 게이트 조정 근거 없음), ②cfd2 케이스표 기반 "ETF 우위" 잠정관찰은 권위 LIFO에 −10% 거래가 없어 **아티팩트로 철회**(ETF 레버 폐기, scanner의 파생ETF만 제외는 유지), ③시간대 morning≫afternoon은 candidate **929건**에서 재확인(9-10시 +0.06%/49-51%↑ vs 11-13시 −0.06~−0.13%/34-39%)되나 **hold-duration 미통제(오전 188분 vs 오후 72분)·12시 실거래 소폭 양(+0.51%/건)**이라 13:00 추가 단축은 기각.

### 1. 전략 요약
real 47종결 36% **-47,204**(LIFO). 손실: **`vwap_exit` 22건 5%승 -70,798** + `stop_loss` 3건 -50,715 + `market_close` 6건 67% -5,795. 익절: **time_profit_lock 8건 50%승 +35,153**(C5 적용 후 5건20%→8건50%·금액 ↑) + full_tp 2건 +29,366 + partial_tp 6건 +15,585. **실패 모드(cf 케이스별): 손실거래 대부분 진입 후 +0.5%도 못 오르고**(고점 0~0.5%) 바로 스탑/vwap_exit — 진입 직후 추세 미형성이 핵심.

### 2. 진입 게이트 평가 — 대부분 정당, 완화 부적절(불변)
[G] candidate 3,793 → signal 79 → entry 15. **[GE]** 정당(음수 forward): orb_already_triggered -0.084 / below_vwap -0.077(n=3071) / volume_low -0.025 / no_swing_formed -0.023 / pullback_above_vwap -0.020 / pullback_vol_high -0.016(n=6147) / below_or_high -0.009 / vwap_already_triggered -0.004. 과차단 후보(+): not_enough_up_candles +0.145(n=173) — forward+가 vwap_exit(5%승) 통과 실현 안 되는 구조라 완화 부적절. **진입 게이트는 이미 촘촘**(min_pre5m_change·require_above_vwap·or_width·rsi — 06-01·deep-research 강화 완료).

### 3. 진입 선별 분석 (진입유형 × 진입시각 × 재진입)
- **【핵심】진입유형×진입시각 직접 매칭(종목+당일)**: **ORB돌파 09시 9건 56%승 +0.717**(수익 코어) vs VWAP눌림재개 — 10시 7건 29% -0.433 / 11시 5건 20% -0.090 / 12시 14건 43% **+0.513** / **13시 12건 17%승 -0.628**(최악). → **VWAP눌림은 12시(정오)만 양수, 오후(13시) 진입이 최대 손실원**. ORB(오전 돌파)가 daytrading 수익의 코어.
- **재진입([R])**: 1회 진입 19round 21%승 **-83,786**(단발이 손실원) → 2-3회 15round 53% +37,206 → 4-6회 6round 83% +5,711. 순번 단조 상승 — 캡 금지 유지(intraday 추격 아님).
- **[6] candidate 지표 — 비단조 확정(06-18 대표본 재검증)**: change_rate는 candidate **877건 forward**에서도 비단조(버킷 −0.01/0.00/−0.14/+0.06), volume_ratio·trading_value·spread도 단조 forward 상관 없음. (n=26 tercile 저56/중70/고14는 **소표본 아티팩트**.) **스크리너 타이트닝 근거 없음 — `max_change_rate 0.10` 등 불변.** 단조 신호는 **시간대(929건)뿐**: 9-10시 양(+) >> 11-13시 음(−).

### 4. 튜닝 조정점 제안 (진입선별 + cf_daytrading 35RT)
1. **【적용됨·②유의미 / 데이터기반·cf 미검증】VWAP눌림재개 오후 진입 차단 — `trading_windows.pullback_end` 14:30 → 13:00** (config 키 DB): 진입유형×시각 매칭에서 13시 VWAP눌림 12건 17%승 -0.628(최악)·12시는 +0.513. 오후 반납 구조와 정합. **cf_daytrading은 청산 전용이라 진입창 변경을 cf로 재생 못함**(도구 갭) — 직접 trade 데이터(n=12~14, in-sample) + forward 필요. **2026-06-16 사용자 판단 적용**(DB UPDATE+재시작+seeds). 기대: 13시 VWAP눌림 손실 버킷 회피, 12시까지 정상 진입 유지.
2. **【구현됨·instrumentation】진입 판단 피처를 signal context에 로깅**: `pre5m_change_pct`·`vwap_gap_pct`·`intraday_pullback_pct`·`or_width_pct`(`daytrading/entry_features.py`, engine.py:917 ctx.update). **(06-18 누적 점검) signal=99 중 신규피처 보유 3건뿐** — 신호율 ~3/일이라 50건은 ~2-3주, **실거래 진입은 ~8건/월이라 진입 win/loss 스윕 50건은 ~6개월**(계측 정상·버그 아님, 단지 진입이 희소). → 아래 §4-7로 가속.
3. **【적용됨-검증대기】`time_profit_lock.min_pnl_pct` 0→0.003**(C5, 06-12): forward가 5건20%→8건50%·+35,153으로 개선 신호 — 계속 관찰. TPL 자체 13:30 변경은 cf 격차가 잡음 수준이라 보류.
4. 트레일링 발동선: cf 재실행 trail 1.5/1.0 = Δ**-4.02%p** 재확인 — 변경 금지. (trail 2.0/1.0 +2.08%p는 TPL과 타겟 중복 — 관찰만.)
5. 게이트 완화 부적절(§2) 불변.
6. **【구현됨·③도입】파생ETF universe 제외**(코드: `daytrading/scanner.py` scan() 루프): daytrading은 KIS 순위 API 직접 호출이라 스크리너의 `DerivativeEtfFilter` 미경유 → 파생ETF/인버스/레버리지가 후보로 유입(최근 7일 52종목 중 13=25%). 동일 필터 재사용해 universe 단계 제외. **매수 P&L엔 직접 영향 없음**(이들은 어차피 미매수)이나 후보 카운트 오염·주문거부 API 낭비 제거. push 시 CI 배포.
7. **【제안·③도입 / 신규】진입피처를 `entry_rejected` phase에도 로깅 → 계측 모집단 ~870배**: 현재 피처는 signal(~3/일)에만 로깅돼 누적 병목. `entry_rejected`는 **~2,875건/일**이고 그 시점 engine에 `vwap`·`candles`·`intraday_high`·`current_price`가 모두 있다(engine.py:814-817). engine.py:891 record_scan_detail 직전에 `compute_entry_features(...)` ctx를 붙이면 **하루 만에 수천 표본** 확보 → 피처×forward 상관으로 [GE]를 게이트별→피처밴드별로 정밀화하고 pre5m/vwap_gap 같은 연속피처의 forward 예측력을 즉시 검증 가능. **한계(정직)**: ①entry_rejected는 신호 미발생 틱(거부 레짐)이라 *수락 진입* win/loss 직접 대체 아님 — signal-layer 게이트 보정·연속피처 방향성 검증용. ②`price_after_3m`는 인트라데이 hold 대비 3분 드리프트라 *최종* P&L 프록시론 약함(즉시 역행 탐지엔 유효 — 관측된 forward 음수가 바로 그것). ③or_width는 ORB 경로에만 존재. **로깅 전용·매매 무영향**. 코드: engine.py ~891 (배포 필요).

### 5. 전략 자체 평가
real 36%·-47K. **(06-18 재검증)** scalping_vwap식 단일·검증가능한 진입 선별 레버는 **여전히 없다** — 진입 게이트는 이미 정당·선별적이고(완화 금지), 단일 진입지표 엣지는 대표본에서 반증됐으며, **두 신호유형 모두 진입 직후 forward 음수**(약한 신호 자체가 본체 문제). 즉 "손실 진입↓·수익 진입↑"는 *현재 데이터로는 게이트 조정으로 달성 불가*다.
- **무엇을 할 수 있나(우선순위)**: ①**[지금·코드] entry_rejected 진입피처 로깅(§4-7)** — 진입이 ~8건/월이라 win/loss 스윕은 ~6개월, 유일한 단축로가 forward-프록시 대표본 계측. ②**[유지] 모든 진입 게이트·진입창(13:00)·pre5m(0.001) 불변** — forward 누적 전. ③**[관찰] C5(min_pnl_pct 0.003)·진입피처 누적** 다음 분석서 재평가.
- **진짜 P&L 레버는 진입이 아니라 청산·신호품질**(모든 검증 각도가 수렴): vwap_exit 22건 5%승 −70,798 + 오후 장기보유 평균회귀. cf상 현 config(trail 2.5/1.5·TPL 14:00)는 합리적, time 13:30은 격차 잡음 수준. 다만 *진입 요청 범위 밖*이라 별도 큐.
- **부수 관찰(검증 비평, 조사 대기)**: ⓐ**AI block(block_only) 20일간 발동 0건** — 차단 미작동인지 신호가 이미 깨끗한지 확인 필요(죽은 게이트 의심). ⓑ`max_concurrent_holdings=3` 집행이 entry_rejected에 사유 0건이라 미검증. ⓒcfd2/임시LIFO의 SOL −10% 2건은 권위 LIFO 손실버킷(최대 −16,905/건)과 모순 → 매칭 아티팩트로 추정(재진입 캡 결함 단정 금지). 비중(0.2) 유지.

**변경 이력**
- 2026-05-15 RVOL-TOD(718efe5). 2026-05-26 14시 blackout. 2026-06-01 트레일링(6a4e4aa)+게이트 강화(3d1dc84)+**TPL 14:00 배포**.
- 2026-06-04 29종결 38%·-55,206(FIFO). cf time 14:00 +3.94%p(검증대기), below_vwap 강화 정당 확인.
- 2026-06-11 **LIFO 전환** 37종결 32%·-46,752. **TPL 첫 forward 5건 — 중립·판단불가 판정**(검증 패널: 단일 승자 의존, 14시 전환 논거 순환으로 폐기). **신규 발견: min_pnl_pct=0이 gross 기준이라 저수익 포지션 잠그면 net 손실 확정**(5건 중 4건) → min_pnl_pct 상향 점검 큐 등재. cf 재실행 26RT: time 13:30 +4.81%p이나 보류(잡음 수준).
- 2026-06-12 **C5 적용: `time_profit_lock.min_pnl_pct` 0.0→0.003**(deep-research 적대검증 supported). DB UPDATE(`UPDATE strategy_config … jsonb_set(…{exit_rules,time_profit_lock,min_pnl_pct},'0.003')` WHERE name='daytrading_strategy', 06-12 04:55 UTC 반영 확인) + seeds.py 동기화. gross→net 보험(gross 0~0.229% 잠금=net 손실 확정 결함 차단), 0.003>손익분기 0.229%. **라이브 엔진 반영은 재시작/재배포 시**(핫리로드 워처 publish 미반응 관찰 — 상단 운영관찰 ①). 코드 대안(exit_manager.py:142를 has_net_profit 헬퍼로 net화)은 백로그. forward 30~50건 후 재평가.
- 2026-06-16 **진입 선별 재분석**(47종결 36%·-47,204 LIFO). 사용자 요청(scalping_vwap식 진입 선별 강화 가능성). 결론: **단일·cf검증가능 레버 부재.** ①진입유형×시각 직접매칭: ORB 09시 56%승 +0.717(코어) vs VWAP눌림 13시 17%승 -0.628(최악)·12시만 +0.513. ②**진입 피처 계측 부재**(pre5m_change·or_width·vwap_gap 미저장)로 깔끔한 피처 스윕 불가. ③candidate 지표 비단조. ④C5(min_pnl_pct 0.003) forward 5건20%→8건50%·+35,153 개선신호.
- 2026-06-16 **적용 2건**(사용자 승인): ①**`trading_windows.pullback_end` 14:30→13:00**(오후 VWAP눌림 진입 차단, DB UPDATE+재시작+seeds 동기화). cf 미검증·소표본이라 forward 전제 판단. ②**진입 피처 로깅 구현**(`daytrading/entry_features.py` 신규 순수함수+유닛테스트 7건, engine.py:906 signal context에 pre5m_change_pct·vwap_gap_pct·intraday_pullback_pct·or_width_pct 추가). rsi는 미사용이라 제외. push 시 CI 배포, 다음 분석서 이 피처로 진입조건 스윕. 같은 커밋에서 06-12 scalping_vwap seeds 주석 E501 2건도 정리.
- 2026-06-16 **스캔 구동시간 정렬 버그 수정**(engine.py): 후보 스캔 상한이 **리터럴 `14:30` 하드코딩**이라 pullback_end(DB 13:00)와 드리프트 — 13:00~14:00에 진입 불가인데 KIS REST 폴링·콜렉터 구독·"진입 윈도우 외" 후보기록만 낭비. `_in_scan_window` 헬퍼 추출해 상한을 `self._pb_end`(pullback_end)에 묶음(회귀테스트 5건). 보유 청산은 _process_tick 틱청산+_check_held_positions(30초 REST)라 스캔 무관 — 안전. 진입 피처 계측도 진입창 안에서만 작동해 영향 없음. push 시 CI 배포.
- 2026-06-18 **진입품질 재검증**(사용자: "손실 진입↓·수익 진입↑ 가능?"). 5각도 독립 적대검증 워크플로(시간대 실제P&L·계측가속·게이트굶김·pre5m·ETF/반증)+완전성 비평. **신규 적용 0건**(데이터 근거 부족). 확정: ①change_rate 비단조 candidate **877건**서 재확인(스크리너 불변), ②**"ETF 우위" 잠정관찰 철회**(권위 LIFO에 −10% 거래 없음 → 임시매칭 아티팩트), ③시간대 morning≫afternoon 재확인(929건)이나 hold-duration 미통제·12시 소폭+라 **13:00 추가 단축 기각**, ④게이트 굶김 아님(신호→진입 19.5%, 정당), ⑤pre5m 데이터기아(신규피처 signal 3건). **신규 제안 1건 등재(§4-7): entry_rejected 진입피처 로깅으로 계측 ~870배 가속**(진입 ~8건/월이라 win/loss 스윕 ~6개월 → forward 프록시 우회 필수). 부수: AI block 20일 0발동(조사대기)·SOL −10% 매칭 아티팩트 추정. ①당일 distinct 후보 10종목 중 5개가 매매불가 파생ETF, 실매매 가능 5종목의 price_history 당일경로 리플레이 → 휴스틸·성문전자는 고가(+6.8/+6.4%)가 **09시 탐지 이전** 형성 후 하락(추격=손실, below_or_high 정당), 한화생명·케이뱅크 종일 횡보(±0.4% 무이익), 포스코스틸리온만 탐지후 +3% 단발(후보1틱). **샀어도 5중 4종목 손실/무이익.** ②[GE] 누적(N수천): below_vwap -0.073·volume_low -0.040·no_swing_formed -0.021·pullback_vol_high -0.016 — 막힌 틱 평균 하락 = 게이트 정당. **진입차단 완화 근거 없음.** ③유일 signal(한화생명 10:54)은 recent_candle_close 기준 안티-휩쏘 게이트(설계대로)에 차단 — 6200→5670 휩쏘종목이라 방어 정당. **적용: 파생ETF 필터 daytrading 도입**(코드, 위 §4-6). not_enough_up_candles(+0.145, n=173)는 50건 후 재평가 관찰 유지.

---

## closing_price (Dante Core) — 28 종결 39%·-29,769 / 진입 변별력 0·손실=갭다운, 위생·사이징만 레버 (06-18 재분석)

### 1. 전략 요약
real 28건, 11승17패 **39%**, +0.17%/건, **-29,769**(LIFO). 익절 11건 전부 승(+5.0~+31.1%) / 손절 13건 전부 패(-5.0~-9.7%, **전부 SL -5% 관통=익일 시초가 갭다운**) / 시간만료(09:30) 4건 전부 소액 패(-3.0/-2.1/-0.7/+0.2). **+EV는 화신정공 단일 +31.1% runner 의존** — 제거 시 평균 +0.40→-0.73%, 상위3 제거 -1.58%, median -2.55%(일관 음수). KRW 합도 적자 → 음의 기대값 전략.

### 2. 진입 게이트 평가
candidate 75(진입 28·미진입 47=capital_block 등), quality_block 1,416(정상).
**【확정】진입 지표 변별력 0**: total_score 승32.9/패33.1(**AUC 0.487**=동전), high_change_pct 비단조 U자(저40중22고56, outlier 제거 시 더 뚜렷), volume_ratio 비단조. → 단일 임계 게이트로 손익 분리 불가, 조이면 승자만 절단.
**【확정·신규 actionable】ETF/파생 위생 결함**: closing_price 스캐너는 `DerivativeEtfFilter` 미적용 + 이 필터는 일반 ETF(396500류 순수6자리·일반명)도 통과. 라이브 진입 ETF 2건(0167A0 SOL AI반도체=레터코드·396500 TIGER 반도체TOP10=일반ETF) **둘 다 패**. 미진입 후보에도 레버리지/인버스 ETF·ETN 다수 유입(243880·122630·Q530107). 지수 바스켓은 개별주 갭 엣지 부재 → ③도입(위생).

### 3. 지표 ↔ 손익 상관 (N=28)
- **trading_value**: tercile 저50·중44·고22%(단조하락처럼 보이나 **Fisher p≈0.12~0.23 유의성 미달**). 승평균 9,328억>패평균 3,356억은 **삼성전자(8.9조) 단일 아티팩트**(제거 시 역전). cf max_trading_value 1000억상한 net -2.805→-2.695(방향만 일치).
- high_change_pct / volume_ratio: 비단조 U자 — 변별력 없음(§2).
- total_score: AUC 0.487 — 변별력 0(재진입 우선순위 결정에도 무의미).
- 갭다운 노출(cf): 46%. SL 스윕 -3/-5/-8% 전구간 net 음수 → SL 무효.
- (계측부재) bb_proximity=null·realized_vol·MA20이격·재진입맥락 미저장 → tv가 변동성/이격의 대리변수인지 분리 불가.

### 4. 튜닝 조정점 제안 (cf_daily baseline N=50 24% -2.80M)
- **①헛수고-제거(무변경 확정)**: high_change_min 0.12·volume_ratio_max 1.0·SL -5%·min_trading_value 300억·재진입캡·excessive_spike 0.25 — 전부 cf 악화 또는 승자절단. 변경 금지.
- **③도입(위생) — 구현·배포 완료(main 7427685, push 06-18)**: `DerivativeEtfFilter`를 `closing_price/scanner.py` universe에 적용. 손익효과≈0이나 파생ETF 주문거부·API낭비 차단, 승리 11건 전부 개별주라 보존 100%. ~50건 forward 후 효과 확인.
- **instrumentation — scanner 3종 구현·배포 완료(main 7427685)**: realized_vol(breakout `compute_realized_vol` 재사용)·ma_gap_pct·bb_proximity candidate context 기록(게이트 아님). cf/라이브 변동성 충돌(ADR-0002 corr+0.140)을 라이브 표본으로 재판정용. **발견: ma_period==bb_period==20이라 current>ma 통과분에서 bb_proximity 구조상 항상 0**(bb 점수 무력)→다음 z-score 도입 근거. 재진입 맥락 3종은 engine DB 조회 필요로 보류(사용자 판단: 불필요).
- **④수정/사이징(사용자 판단)**: `capital_allocation_pct`(seed 0.10)→0.05~0.07. 진입불변·승리 100% 보존하며 갭 tail 30~50% 축소. 단 빈약한 +EV도 함께 축소 → 전략 존속 판단과 결합.
- **보류(forward 후)**: max_trading_value 상한 — Fisher 미달+cf/라이브 충돌+승자동반절단. forward 50건+라이브 tercile 재확인 후.
- **기각**: 실현변동성 상한 진입게이트 — cf 0.04 흑자는 N4 신기루+ADR corr+0.140 충돌(§breakout과 반대).

### 5. 전략 자체 평가
**진입 게이트로 줄일 수 있는 나쁜 진입은 ETF 위생(n=2, 손익 미미)뿐.** 손실 본체(13건 갭다운)는 진입 시점에 안 보이고 진입 지표와 무상관 → "지표로 나쁜 진입 선별"은 이 전략에 부적용. 더 근본적으로 +EV가 단일 outlier 의존인 음 EV 전략이라 신규 진입게이트로 적자 해소 불가. **다음 actionable = ①ETF위생+계측 즉시 ②사이징축소 or 전략중단(사용자 판단).**

**변경 이력**
- 2026-05-18 high_change_min 0.07→0.12(f247d8b). 2026-06-01 real 19건 42% -36,530(FIFO).
- 2026-06-04 cf 재실행: 사이징 유일 레버 재확인.
- 2026-06-11 **LIFO 전환** 23종결 35%·-110,986(신규 4건 전패 -74K). cf baseline N=51 -2.83M. [6] trading_value 단조(클수록 나쁨) 신규 출현 — 상한 게이트 후보(도구 갭). **일반 ETF 2건 종가베팅 유입 관찰**(DerivativeEtfFilter 미차단 영역).
- 2026-06-16 deep-research(Dante 2전략 재조사) — real 26종결 38%·-12,722(거의 본전, 단일 +52K/+95K 승자 의존). cf_daily 재실행 baseline N=50 24% -2.80M, SL 스윕 전부 -2M대 음수·비단조(SL 구제 불가 재확인). 실거래 손절 전부 익일 09:00~09:30 시초가 갭 관통. **사이징: cf `--sizing` 신규(flat 2M 결함 보완, realized_vol+[V]+[S]). [V] 고변동 tercile이 손실동인(net -3.53%·worst -7.97%·갭다운 50%), [S] inverse_vol = sum +443K(16%↓)·std↓ → 변동성 역가중 사이징 제안(코드변경, in-sample·forward 전제).** SL 결론 불변.
- 2026-06-18 **closing_price 단독 재분석**(7-lens 다각도+적대검증 워크플로, 23발견 confirmed 9). real 28종결 39%·-29,769(직전 26건 -12,722). **핵심 신규 확정**: 진입지표 변별력 0(score AUC 0.487·hc/vr 비단조)·손절 13/13 전부 갭다운 관통·**+EV 화신정공 단일의존**(제거 시 -0.73%, median -2.55%)=음 EV 전략. ETF 진입 2건 둘 다 패 → `DerivativeEtfFilter` 적용을 위생 actionable로 격상(승리 보존 100%). trading_value 상한은 Fisher p≈0.12~0.23 미달+승자동반절단으로 forward 보류. 신규 제안: 5종 계측(bb_proximity·realized_vol·MA20이격·재진입맥락).
- 2026-06-18 **ETF 위생 게이트 + 진입 계측 3종 구현·배포**(main 7427685, push). `DerivativeEtfFilter`를 종가베팅 스캐너 universe에 적용(레터코드/레버리지/인버스/ETN 제외, 일반ETF 396500류는 통과·회귀가드). candidate context에 realized_vol·ma_gap_pct·bb_proximity 기록(게이트 아님). **발견: bb_proximity는 ma_period==bb_period==20이라 current>ma 통과분에서 구조상 항상 0**(bb 점수 무력)→z-score 도입 근거. 재진입 맥락 3종은 engine DB 조회 필요로 보류(사용자 판단). TDD 273 tests·ruff·mypy(신규 0) 통과.
- 2026-06-19 **09:30 시간만료 청산 horizon 검토 — 변경 근거 없음**(사용자 질문, 라이브 무변경). 현대약품(004310) 09:30 청산(8840,+4%) 후 고가 9290(+9.3%)까지 상승 계기. 신규 도구 `cf_closing_exit.py`(cfd 진입로직 재사용·청산만 다중 horizon 비교) cf(N=50): 현행09:30 평균net -2.41%·승28% 대비 →T1종가 -2.58%·익절캡제거 -2.63%·T2/T3/T5 -2.9~-3.6%·트레일링 -2.5~-2.8% **전부 악화**. T1고가 +4.09%(승78%)는 **도달불가 천장**(장중 고가→종가 되밀림, 종가 승22%). 현대약품=생존자편향. 비대칭(익절+5%캡 vs 손절 갭-8% 관통)이라 보유연장=갭다운 노출만↑. **청산 변경 금지·레버는 진입/노출축소(06-18 결론 정합).** 부산물: breakout은 정반대로 T3~T5종가/트레일링 +1.3~2.1M 개선(family 함정) → §breakout 큐 '청산 horizon 연장' 관찰 등재.
- 2026-06-22 **이격도(과열) 진입필터 검토 — cf 반증·라이브 무변경**(사용자 질문: 미래에셋생명 085620 06-19 진입가 34,550=MA20 대비 **+61% 이격**·realized_vol 0.088·BB천장→주말 -18% 갭, **손절 -233,483 = closing real 손익 -237,534의 98%**). 단일거래가 전략 손익을 지배. cf_daily에 `max_ma_gap` 스윕 신규 추가(N=50): 무제한 -2.81% 대비 ≤0.25~0.40 전부 악화(이격>0.40 17건 -1.96% > 덜과열 33건 -3.24%)·비단조 → **이격도는 갭다운 예측력 0, 게이트 도입 기각**. realized_vol(0.08캡이면 이 거래 차단됐겠으나)은 06-18 cf/라이브 충돌로 이미 기각. 진입변별력 0(AUC0.487) 재확인 — **진입필터로 이 손실은 못 거른다**. 데이터 지지 레버=사이징(06-19 17:30 0.25→0.15 적용, 이 거래 15:20 진입 2h 후라 미적용분) or 전략중단. 도구변경(cfd max_ma_gap 스윕)만 커밋.

---

## breakout (종가돌파추격) — 14 종결 57%·-271,780 / 손실=오버나이트 고변동 갭다운, 유일 검증레버=max_realized_vol 게이트 (06-18 재분석)

> **🎯 핵심**: breakout 손익은 **진입직전 realized_vol(오버나이트 갭 위험) 단일 신호가 지배**한다. ETF·재진입·분할매수 등 표면 패턴은 전부 이 신호의 프록시. 유일 직접 actionable = **max_realized_vol 진입게이트 활성화**(이미 구현됨, config만). closing_price(변별력 0)·pullback(forward-gate 1건)과 달리 breakout은 진짜 진입 레버가 있다 — 단 손실 축소지 흑자 전환은 아님(음 EV 잔존).

### 1. 전략 요약
14건(real), **8승 6패 57%**, -0.11%/건, **-271,780**(LIFO). 손익 구조: 손절 5건 -225,795(전부 -3.8~-7.5%, 익일 09:00~09:30 시초가 갭다운, SL -3%보다 깊게 관통) + 대덕전자 market_close -156,507(전략 귀속 버그, ea04330 기수정·재발 0) vs 익절·시간만료 +110K. **[5] 시간대: 9시 매도 9건 33%·-336,445(갭다운 실현) vs 10시 매도 5건 100%·+64,665(갭 면한 종목이 10:00 강제청산까지 생존)** — 손실은 전적으로 오버나이트 갭.

### 2. 진입 게이트 평가
[G] candidate 13 대비 quality_block 1,386(universe 사전필터, 정상). entry 12, entry_rejected 0(candidate 이후 진입게이트 차단 없음). **위생 결함: breakout_scanner.py에 `DerivativeEtfFilter` 미적용**(closing_price/scanner.py는 06-18 적용) — 단 breakout에선 적용이 오히려 해로움(§4-2).

### 3. 지표 ↔ 손익 상관 (N=14)
closing_price(AUC 0.487 변별력 0)와 달리 breakout 진입지표는 **방향성이 있다**:
- **realized_vol(직전20일)**: 라이브 직접계산 corr(vol,승) **-0.548**, 저변동(≤5.86%) 승률 **88%** vs 고변동 **25%**(각 n=8). corr(vol,익일갭) -0.338, 저변동 평균갭 **+3.91%** vs 고변동 **-0.68%** → **클수록 나쁨, 최강 신호**(§4-1).
- **volume_ratio**: 승 1.857 vs 패 2.423, tercile 저(≤1.71) 80%/중 60%/고 25% → **낮을수록 좋음 단조**. volume_ratio_**min** 상향은 역방향(기각), max 캡 후보(§4 여록).
- **change_rate**: 저83/중50/고25 → 클수록 나쁨 단조 — max_change_rate 0.20 적용과 정합.
- trading_value: 승 955B vs 패 363B(비단조, 저 20%) → 큰 거래대금 승자 多, **상한 캡은 승자절단**(기각). close_vs_high: 저 20%/고 75% → 고가 근접=좋음(격차 2%, 최약).

### 4. 튜닝 조정점 제안 (cf_daily N=209 보수 34.4% -1.74M / 낙관 44.0% +0.82M + 라이브 5선 교차검증 + 적대검증 패널)
1. **【PRIMARY·2026-06-18 라이브 적용 ✅ 0.06】`scanner.max_realized_vol` None(비활성)→0.06** (`breakout_scanner.py` compute_realized_vol+_evaluate, **추가 API 0**, 코드 구현·TDD 완료 main d6876fb). ③도입(=활성화). **5개 검증선 전부 일치**(closing_price corr +0.140 충돌로 기각된 것과 정반대): ①cf 보수 vol≤0.06 N=184/209 합 -1.74M→-0.73M(0.05면 -0.55M·77%유지). ②cf 낙관 vol≤0.06 합 +0.82M→**+1.38M★(cf최적, 0.05=+1.36M)**. ③cf [V] 고변동 tercile 손실동인(승26.8%·net-0.804%·worst-6.50%·갭다운45%). ④라이브 corr(vol,승) -0.548·저88%/고25%. ⑤라이브 게이트 시뮬(진입단위 net): @0.06 유지 +97,712(현행 -18,649 대비 **+116,361**·78%승)·@0.05 +110,155(100%승, 단 진입 5건)·@0.07 +185,053(큰승자 382800 보존). **정직한 한계**: (a)게이트 후에도 음 EV 잔존=손실축소지 흑자전환 아님, (b)**0.06은 cf최적(합 최대)이나 라이브 최대승자 382800(+140K·rv6.98%)을 절단**(보존하려면 0.07 — 사용자가 cf최적 0.06 선택), (c)in-sample cf(라이브 corr가 out-of-sample 보강). **적용 절차(완료)**: DB UPDATE(`strategy_config` name='breakout_strategy', config.scanner.max_realized_vol=0.06) + trading 재시작(RestartCount 0·storm無) + 스캐너 인스턴스 `_max_realized_vol=0.06` 직접 검증 + seeds 0.05→0.06 동기화(insert-only·미push). [ADR 0002](adr/0002-dante-overnight-entry-edge-vol-gate.md). forward 50건 후 재평가.
2. **【ETF 위생필터 — breakout엔 적용 금지(closing_price와 정반대)】**: breakout_scanner.py에 `DerivativeEtfFilter` 미적용이나 **적용하면 안 됨**. lifo: closed ETF/레터코드 net **+81,911**(개별주 -259,200), 진입단위 5승1패(0183J0 익일갭 손절 1건 포함). ETF 승자는 전부 저변동대(rv 2.3~5.8%)에 몰려 있어 **"ETF라서"가 아니라 "저변동이라" 이긴 것**(F1 게이트가 ETF/개별주 구분 없이 동일 포착). DerivativeEtfFilter는 레터코드(0167A0 등 일반 테마ETF)를 무차별 차단 → 저변동 승자 절단. **정확한 조치는 '레버리지/인버스/곱버스만 차단, 일반 테마ETF 통과'**(현 진입 5종 전부 섹터/테마/채권혼합, filled 정상·주문거부 없음). ETF 표본 n≤6 통계불가 — forward 관찰(특히 미청산 0148J0 청산결과) 후 재평가.
3. **SL 확대 — 반증 유지(변경금지)**: cf SL -0.08 +2.01M 단조증가는 익일단일바 회복 아티팩트. 라이브 손절 reason 전부 -3.1~-7.5%, "-3.0% 정확" 청산 0건=갭 관통 → SL 넓혀도 갭손실 동일.
4. **변동성 역가중 사이징 — 사이징 레버로는 보류**: [S] inverse_vol sum +279K(16%↓)·std↓이나 worst(-129,964→-133,686)·p5(-71,615→-86,187) 둘 다 악화, 여전히 -1.46M(EV 부호 미전환). 변동성 신호의 올바른 활용처는 **사이징이 아니라 진입게이트(§4-1)** — 사이징형은 승자 보존 못하고 tail 악화. capital_allocation_pct 균등축소도 EV 불변(노출 비례축소뿐) → 사이징군은 '관찰/보류'.
- **여록(forward 스윕 후보)**: volume_ratio_**MAX** 캡(라이브 저80%/고25% 단조인데 cf는 min만 스윕)·close_vs_high_min>0.95 — 단 둘 다 realized_vol과 중복 가능(고volume=고vol). cf 스윕 추가 + 라이브 [6] tercile 재정합 시에만. **재진입 캡은 금지**(자료상 재진입 2-3회=0183J0·396500 둘 다 ETF/저변동 승자, 단발손실엔 대덕버그 포함 → "단발=손실" 인과 약함, 캡은 저변동 승자 절단).

### 5. 전략 자체 평가
real 57%·-271,780(대덕버그 -156K 포함, 실질 음 EV). **사용자 질문 직답: "손실 진입 축소"는 YES**(max_realized_vol 게이트가 고변동 갭다운 손절을 직접 차단 — 라이브 5선 정합·구현완료, breakout이 Dante 3전략 중 유일하게 진짜 진입 레버 보유), **"승자 진입 확대"는 부분적**(승률 34→38%지만 게이트 후에도 음 EV·큰승자 절단 변동성). 손실 본체(오버나이트 갭)는 SL·청산타이밍으로 못 막음(09:00 시초가)=진입 선별이 유일 레버. **다음 actionable: max_realized_vol 활성화 의사결정(사용자) + ETF필터는 레버리지/인버스 한정으로만.**

**변경 이력**
- 2026-05-18 high_change_min 0.07→0.12(공유). 2026-06-01 cf SL 확대 반증.
- 2026-06-04 대덕전자 -156K 전략 귀속 버그 규명·기수정(ea04330). **max_change_rate 0.25→0.20 적용**(21ea572).
- 2026-06-11 **LIFO 전환** 13종결 54%·-291,041. 신규 후성 -39,826(0.20 적용 후 첫 종결). **volume_ratio_min 1.5→2.0 제안이 적대적 검증에서 기각** — cf·라이브 동일 지표 정반대 방향(라이브 저 tercile 80%승). "cf 단독 신호 적용 금지·라이브 tercile 교차 확인" 작성 규칙 추가.
- 2026-06-16 deep-research(Dante 2전략 재조사) — cf_daily 재실행 baseline N=209 34.4% -1.74M. **SL -0.03→-0.08 단조증가(+2.01M)가 또 나왔으나 재차 아티팩트 확정**: 라이브 손절 5건 전부 -3.8~-7.5%(SL -3%보다 깊음=갭다운), "-3.0% 정확히" 청산 0건 → 장중 휩쏘 없음, cf의 익일-전저점 모델이 10:00 강제청산 컷오프 미반영. **SL 변경금지 불변.** change_rate·volume_ratio 클수록 패(과열 회피) tercile 단조 유지. **사이징: cf `--sizing` [V] 고변동 tercile이 손실동인(net -0.80%·worst -6.50%·갭다운 45%), [S] inverse_vol = sum +279K(16%↓)·std↓ → 변동성 역가중 사이징 제안(코드변경, in-sample·forward 전제). 단 알파 아님(여전히 -1.46M).** **진입엣지(B): cf vol게이트(max_realized_vol 신규) vol≤0.05 = net -0.417→-0.171%·승 34→38%·N 77%유지(gross≈손익분기). 라이브 교차검증(vol_gap_crosscheck: 실거래 진입 종목의 진입직전 vol↔익일갭) corr -0.313·저변동 갭+4.81% vs 고변동 -1.49% — cf+라이브 일치 → `breakout_scanner.py` 변동성 상한게이트 제안(추가 API 0). closing_price는 동일 검사서 corr +0.140로 충돌→기각, pullback +0.209 무효. forward 검증 후 적용.** **구현 완료(main d6876fb, config-gated off-by-default·seeds=0.05·TDD 4테스트) — 결정·변경전 스냅샷·롤백 절차는 [ADR 0002](adr/0002-dante-overnight-entry-edge-vol-gate.md). 라이브 활성화 16:00 이후 예정(미실행).**
- 2026-06-18 **breakout 단독 재분석**(analyze --indicators + cf_daily 보수/낙관/사이징 + 라이브 진입별 realized_vol 직접계산 + 5-finding 적대검증 워크플로). real 14종결 57%·-271,780. **max_realized_vol 게이트 활성화 권고로 격상** — 5개 검증선 일치(cf보수 vol≤0.05 -1.74M→-0.55M·cf낙관 +0.82M→+1.36M·[V] 고변동손실동인·라이브 corr(vol,승)-0.548 저88%/고25%·라이브게이트시뮬 진입단위 @0.05 +110K(현행-18.6K 대비+128K)). 단 음EV 잔존·임계 0.05↔0.07 흩어짐·최대승자 382800(rv6.98%) 절단 → 사용자 활성화 판단 대기. **신규 확정: ETF/레터코드 진입은 breakout에선 net +81,911(저변동 프록시)이라 closing_price와 정반대 — DerivativeEtfFilter blanket 적용 금지, 레버리지/인버스 한정만**(적대검증: 진입단위 5승1패·n≤6 통계불가). 재진입 "분할매수=이익"은 ETF 100% 교락으로 강등(관찰). SL 변경금지·inverse_vol 사이징 보류(worst/p5 악화) 불변.
- 2026-06-18 **max_realized_vol 게이트 라이브 활성화 — 0.06**(사용자 승인). 사용자가 0.05/0.06/0.07 중 **cf최적 0.06** 선택(382800 절단 감수 인지). `strategy_config` name='breakout_strategy' config.scanner.max_realized_vol=0.06 DB UPDATE + trading 재시작(RestartCount 0·자금관리 초기화 정상·storm無) + 스캐너 인스턴스 `_max_realized_vol=0.06` 직접 검증 완료. 종가 스캔(15:20) 정상 실행(저변동 ETF 0167A0·395160 매수, realized_vol_too_high 차단 0건=통과분 저변동). seeds 0.05→0.06 동기화(insert-only). **push 미정(사용자 명시 요청 시까지 로컬만)**. forward 50건 후 손실축소 효과·382800류 승자절단 비용 재평가.
- 2026-06-19 **청산 horizon 정밀검증 — 멀티데이 기각, 트레일링만 약한 후보**(라이브 무변경, 분석·문서만). 06-19 일봉 cf(`cf_closing_exit.py`, N=209)가 멀티데이 T3/T5 +1.98~2.73M 개선을 시사 → **분봉 정밀화로 검증**(`cf_breakout_precise.py`: T+1 1분봉 리플레이로 SL -3%·분할익절 +5/+10·강제청산시각·트레일링을 정확 순서 시뮬 + T2~5 일봉 꼬리·베이스라인도 분봉 재현). 두 모집단 SYNTH 재스캔(N=45, since 0101)·REAL 실거래 진입(N=15). **결과 부호 역전 — REAL HOLD_T3 -125,442·T5 -134,840(현행10:00 대비), SYNTH는 +336K/+303K.** 즉 일봉↔분봉 근사 차이가 아니라 **유니버스 자기선택**(합성=KOSPI 상위200 대형 생존주가 추세 라이드 vs 실제 breakout=고변동 추격주가 멀티데이 갭다운에 먹힘, family 갭문제 정합). 시간연장(14:00/종가)도 실거래−. **두 모집단 동시 견고=T+1 당일 트레일링 3%만**(합성 +73,928·실거래 +8,728·worst -3.33% 불변) → 약한 forward 후보 등재. 한계: 진입단위 flat 2M(절대원화≠LIFO)·REAL N15·동일데이터 탐색. 결론: **‘청산 horizon 연장’ 큐 항목 기각, 멀티데이는 운영 금지.**

---

## swing(공시) — N=1, 판정 보류 (불변)

1건(real), 0%, -4,170 (024880, 무반응 정리 -2.9%). candidate 73 · ai_block 65 · entry 1. 표본 대기 — 6~12개월 관찰 유지.

**변경 이력**
- 2026-05-27 첫 real 매도(-4,170). 이후 신규 종결 없음(2026-06-11 확인).

---

## swing(MA20 눌림목) — 2026-06-16 비활성화 (손익비 구조 역전·전 전략 최악)

> 분석 갱신 2026-06-16(real 11 종결). **결정: 비활성화**(코드 제거 아님) — [ADR 0003](adr/0003-swing-ma20-pullback-disable.md).

### 1. 전략 요약
real 11 종결, **승률 36%(4승 7패), 평균 -3.25%/건, 순손익 약 -92,379 (전 전략 최악)**. 승(분할익절) 평균 **+2.35%**(+1.9/2.6/2.3/2.6%, 분할익절 1/2/3% 캡), 패(손절·무반응) 평균 **-6.0%**(-5.1~-7.8%). 미청산 5종목 ≈404K(우선주/지주/저유동).

### 2~3. 손익비 구조 (핵심)
**손익분기 승률 = 6.0/(6.0+2.35) ≈ 72% 필요**, 라이브 36% → 기대값 -3.0%/건. 36%에서 본전 되려면 평균 익절 +10.7% 필요(분할익절 캡상 불가). 손실은 **멀티데이 보유분이 익일 갭다운으로 -5% 손절선 관통**(유한양행 -7.3%·천일고속 -7.8%·대한방직 -7.0%, Dante family와 동일 갭 병폐). 천일고속 손절→익일 재진입→재손절(-18K). 우선주/저유동 유니버스 유입.

### 4. 튜닝 조정점 제안 — 없음(튜닝 불가)
손익비 역전(설계)+멀티데이 갭은 튜닝 불가(72% 승률 요구·갭은 SL로 못 막음). 진입 게이트 문제가 아니라 구조 문제 → **전략 중단이 유일 레버**.

### 5. 전략 자체 평가 — **비활성화 (2026-06-16)**
도입 근거 shadow 백테스트(+4.44M/6개월)가 라이브에서 재현 안 됨(청산룰·갭·유니버스 미반영). 손익비 구조상 흑자 불가, 전 전략 최악 건당손실. **비활성화 결정**(코드 제거 아님 — 19파일/공유 swing 엔진 고위험, 가역성 우선). 보유 5종목은 **시스템이 다음 장중 엔진 init 시 자동 시장가 청산**(`_liquidate_inactive_holdings`; 06-16 15:42 재시작 땐 장후라 실패) 또는 그 전 수동 청산. 재활성화는 청산룰(분할익절→TP+10%)·유니버스·갭 노출 선수정 전제.

**변경 이력**
- 2026-05-26 운영 시작(universe 100, alloc 0.1). 2026-06-01 첫 2종결 전패(FIFO -36,326).
- 2026-06-04 긴급손절 미도입(사용자 결정: 무손절 설계 유지).
- 2026-06-11 **LIFO 전환** 6종결 0% -87,818(진짜 신호 0/5). 천일고속 손절 익일 재진입→재손절. 경고 상향·사용자 판단 요청.
- 2026-06-16 **비활성화**(real 11종결 36%·-92,379, 손익분기 승률 72%>>라이브 36%·멀티데이 갭). 라이브 `is_active=false`(DB UPDATE)+seeds=False+보유 수동청산. 코드 제거 아닌 비활성화(가역). [ADR 0003](adr/0003-swing-ma20-pullback-disable.md).

---

## swing(RSI) — 후보 출현 0 지속 (불변, 완화 기각 유지)

quality_block 6,000 누적, 종결 0. RSI<32 후보 미출현은 정상(엣지=과매도 깊이). 완화(<35) 백테스트 기각(2026-06-04, net -1.6M) 불변.

**변경 이력**
- 2026-05-26 재활성(universe 200). 2026-06-04 RSI<35 완화 기각.
- 2026-06-11 종결 0 지속 확인.

---

## scalping (레거시) — zero activity, scalping_vwap로 대체 (불변)

143 종결(real) 33%·-162,758(LIFO). 2026-05-28부터 신규 활동 없음. **운영 비활성 — 튜닝 대상 아님**, scalping_vwap 참조.
