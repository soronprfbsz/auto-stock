import type { StrategyConfig } from "./types";

/** 백엔드 normalize_threshold_100 동일 로직: 30점 이하 값을 100점 스케일로 변환 */
function normalizeScore(value: number | null | undefined): number | null {
  if (value == null) return null;
  if (value <= 30) return Math.round(value / 30 * 100);
  return Math.round(value);
}

export type StrategyGuide = {
  summary: string;
  buyTiming: string;
  holdTiming: string;
  sellTiming: string;
};

export type StrategySchedule = {
  scanTime: string;
  entryWindow: string;
  exitTime: string;
  mode: "realtime" | "scheduled";
};

export type StrategyGroupKey = "realtime" | "close" | "swing";

export const STRATEGY_GROUPS: {
  key: StrategyGroupKey;
  title: string;
  description: string;
  strategyTypes: string[];
}[] = [
  {
    key: "realtime",
    title: "실시간 신호",
    description: "장중 신호를 지속 평가하며 짧은 시간 안에 진입과 청산이 반복되는 전략 그룹입니다.",
    strategyTypes: ["scalping", "scalping_morning", "daytrading"],
  },
  {
    key: "close",
    title: "종가/장마감",
    description: "장 후반 스캔을 바탕으로 종가 또는 동시호가 진입을 수행하는 전략 그룹입니다.",
    strategyTypes: ["closing_price", "breakout", "pullback"],
  },
  {
    key: "swing",
    title: "스윙/익일",
    description: "당일 스캔 결과를 기준으로 익일 이후 보유를 전제로 운영되는 전략 그룹입니다.",
    strategyTypes: ["swing", "swing_rsi_momentum", "swing_ma20_pullback"],
  },
];

export function pctText(value: unknown, digits = 1, withPlus = false): string {
  if (value == null || Number.isNaN(Number(value))) return "-";
  const num = Number(value) * 100;
  const abs = Math.abs(num).toFixed(digits);
  if (num > 0 && withPlus) return `+${abs}%`;
  if (num < 0) return `-${abs}%`;
  return `${abs}%`;
}

export function resolveExit(er: Record<string, any>) {
  const sl = er.stop_loss ?? er.stopLoss ?? {};
  const tp = er.take_profit ?? er.takeProfit ?? {};
  const ptp = er.partial_take_profit ?? er.partialTakeProfit ?? {};
  const mh = er.max_hold ?? er.maxHold ?? {};
  const ts = er.trailing_stop ?? er.trailingStop ?? {};
  const lvl0 = Array.isArray(ptp.levels) && ptp.levels.length > 0 ? ptp.levels[0] : null;
  return {
    tpPct: tp.pct ?? er.takeProfitPct ?? er.take_profit_pct,
    partialTpPct: lvl0?.pct ?? er.partialTakeProfitPct ?? er.partial_take_profit_pct,
    partialTpRatio: lvl0?.sell_ratio ?? lvl0?.sellRatio ?? er.partialTakeProfitRatio ?? er.partial_take_profit_ratio,
    minSlPct: sl.min_pct ?? sl.minPct ?? er.minStopLossPct ?? er.min_stop_loss_pct,
    maxSlPct: sl.max_pct ?? sl.maxPct ?? er.maxStopLossPct ?? er.max_stop_loss_pct,
    slPct: sl.pct ?? er.stopLossPct ?? er.stop_loss_pct,
    slAtrMult: sl.atr_multiplier ?? sl.atrMultiplier ?? er.stopLossAtrMultiplier ?? er.stop_loss_atr_multiplier,
    tpAtrMult: tp.atr_multiplier ?? tp.atrMultiplier ?? er.takeProfitAtrMultiplier ?? er.take_profit_atr_multiplier,
    maxHoldMin: mh.mode === "minutes" ? mh.value : (er.maxHoldMinutes ?? er.max_hold_minutes),
    maxHoldDays: mh.mode === "days" ? mh.value : (er.maxHoldDays ?? er.max_hold_days),
    trailingEnabled: ts.is_enabled ?? ts.isEnabled ?? er.trailingStopEnabled ?? er.trailing_stop_enabled,
    trailingAtrMult: ts.atr_multiplier ?? ts.atrMultiplier ?? er.trailingStopAtrMultiplier ?? er.trailing_stop_atr_multiplier,
  };
}

export function getStrategyGuide(config: StrategyConfig): StrategyGuide {
  const cfg = config.config as Record<string, any>;
  const st = String(cfg.strategyType || cfg.strategy_type || "default");
  const guide = cfg.guide || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};
  const ex = resolveExit(exitRules);

  const tierMax: number = cfg.tier_max_threshold ?? cfg.tierMaxThreshold ?? 80;
  const tierBase: number = cfg.tier_base_threshold ?? cfg.tierBaseThreshold ?? 50;

  // ── 스윙 / RSI 모멘텀 ──────────────────────────────────────────
  if (st.includes("swing")) {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct ?? -0.05;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct ?? 0.10;
    const md = ex.maxHoldDays ?? cfg.maxHoldDays ?? cfg.max_hold_days ?? 10;
    const isRsi = st.includes("rsi_momentum");
    // min_ai_score는 30점 기준 → normalizeScore로 100점 변환
    // min_rsi_momentum_score는 이미 100점 기준 → 그대로 사용
    const score = isRsi
      ? (() => { const v = cfg.minRsiMomentumScore ?? cfg.min_rsi_momentum_score; return v != null ? Math.round(Number(v)) : null; })()
      : normalizeScore(cfg.minAiScore ?? cfg.min_ai_score);
    const rsiThr: number = cfg.rsiThreshold ?? cfg.rsi_threshold ?? 30;

    let sellTiming: string;
    if (isRsi) {
      sellTiming = `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)} / 최대 ${md}거래일`;
    } else {
      // swing(공시): 분할익절 / 무반응 정리도 코드 동작이므로 화면에 명시.
      const parts: string[] = [`손절 ${pctText(sl)}`];
      if (ex.partialTpPct != null && ex.partialTpRatio != null) {
        const ratioPct = Math.round(Number(ex.partialTpRatio) * 100);
        parts.push(`분할익절 ${pctText(ex.partialTpPct, 1, true)}(${ratioPct}%)`);
      }
      parts.push(`익절 ${pctText(tp, 1, true)}`);
      const noReaction = exitRules.no_reaction ?? exitRules.noReaction;
      const isNoReactionEnabled = noReaction?.is_enabled ?? noReaction?.isEnabled;
      if (isNoReactionEnabled) {
        const nrDays = noReaction.days ?? 3;
        const nrMin = noReaction.min_profit_pct ?? noReaction.minProfitPct ?? 0.01;
        const nrMinPct = (Number(nrMin) * 100).toFixed(0);
        parts.push(`무반응 ${nrDays}일+${nrMinPct}%미만`);
      }
      parts.push(`최대 ${md}거래일`);
      sellTiming = parts.join(" / ");
    }

    return {
      summary: guide.summary || "후보 스캔과 점수 기준을 통과한 종목을 다음 거래일에 진입하는 스윙 전략입니다.",
      buyTiming: isRsi
        ? `RSI ${rsiThr} 이하 + 모멘텀 점수 ${score != null ? `${score}/100` : "기준"} 이상 종목을 익일 매수`
        : (score != null
            ? `점수 ${score}/100 이상 통과 종목만 다음 거래일에 매수`
            : "점수 기준 통과 종목만 다음 거래일에 매수"),
      holdTiming: "매일 보유 종목의 손절, 익절, 기간만료 조건을 점검",
      sellTiming,
    };
  }

  // ── 종가베팅 / 브레이크아웃 ────────────────────────────────────
  if (st === "closing_price" || st === "breakout") {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
    const defaultSummary = st === "breakout"
      ? "거래량·급등 신호 포착 후 동시호가 진입하는 브레이크아웃 전략입니다."
      : "장 후반 눌림 + 거래량 감소 종목을 동시호가 매수하는 종가베팅 전략입니다.";

    // 분할 익절: engine은 levels 활성 시 take_profit_pct 평가를 건너뛰고 levels의
    // 마지막 단계에서 잔여 전량을 매도한다. 표시도 같은 의미를 따라 분할 단계들 +
    // 마지막 "전량익절" 만 보여준다.
    const partial = (exitRules.partial_take_profit ?? exitRules.partialTakeProfit ?? {}) as Record<string, unknown>;
    const partialEnabled = Boolean(partial.is_enabled ?? partial.isEnabled);
    const levels = Array.isArray(partial.levels) ? (partial.levels as Record<string, unknown>[]) : [];
    const hasPartial = partialEnabled && levels.length > 0;

    let sellTiming: string;
    if (hasPartial) {
      const parts: string[] = [`손절 ${pctText(sl)}`];
      // 마지막 레벨은 잔여 전량 매도이므로 "전량익절"로 표기 — 이전 단계는 "분할익절(비율%)"
      levels.forEach((l, idx) => {
        const isLast = idx === levels.length - 1;
        const pct = l.pct as number;
        if (isLast) {
          parts.push(`전량익절 ${pctText(pct, 1, true)}`);
        } else {
          const ratio = Number(l.sell_ratio ?? l.sellRatio ?? 0);
          const ratioPct = Math.round(ratio * 100);
          parts.push(`분할익절 ${pctText(pct, 1, true)}(${ratioPct}%)`);
        }
      });
      sellTiming = parts.join(" / ");
    } else {
      sellTiming = `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)}`;
    }

    return {
      summary: guide.summary || defaultSummary,
      buyTiming: `스캐너 통과 즉시 동시호가 진입 (점수 무관 매수 — 점수 ${tierBase}↑ 기본 · ${tierMax}↑ 최대 수량)`,
      holdTiming: "다음날 오전 지정가 매도, 손절·익절 조건 도달 시 즉시 청산",
      sellTiming,
    };
  }

  // ── 눌림목 ──────────────────────────────────────────────────────
  if (st === "pullback") {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
    const minScore: number = cfg.minScore ?? cfg.min_score ?? 0;
    const partialLevels = exitRules.partial_take_profit ?? exitRules.partialTakeProfit;
    const hasPartial = partialLevels?.is_enabled && Array.isArray(partialLevels?.levels) && partialLevels.levels.length > 0;
    let sellTiming: string;
    if (hasPartial) {
      const levelStr = partialLevels.levels.map((l: any) => pctText(l.pct, 1, true)).join("·");
      sellTiming = `손절 ${pctText(sl)} / 분할 익절 ${levelStr}`;
    } else {
      sellTiming = `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)}`;
    }
    return {
      summary: guide.summary || "고점 대비 눌림 후 반등 가능성이 높은 종목을 동시호가 매수하는 전략입니다.",
      buyTiming: minScore > 0
        ? `스캐너 점수 ${minScore}/100 이상 종목만 동시호가 진입 (점수 ${tierBase}↑ 기본 · ${tierMax}↑ 최대 수량)`
        : `스캐너 통과 즉시 동시호가 진입 (점수 무관 매수 — 점수 ${tierBase}↑ 기본 · ${tierMax}↑ 최대 수량)`,
      holdTiming: "다음날 오전 지정가 매도, 손절·익절 조건 도달 시 즉시 청산",
      sellTiming,
    };
  }

  // ── 데이트레이딩 ────────────────────────────────────────────────
  if (st === "daytrading") {
    const tw = cfg.trading_windows ?? cfg.tradingWindows ?? {};
    const orbStart: string = tw.orb_start ?? tw.orbStart ?? "09:05";
    const orbEnd: string = tw.orb_end ?? tw.orbEnd ?? "10:30";
    const pbStart: string = tw.pullback_start ?? tw.pullbackStart ?? "13:00";
    const pbEnd: string = tw.pullback_end ?? tw.pullbackEnd ?? "14:20";
    const feStart: string = tw.force_exit_start ?? tw.forceExitStart ?? "15:00";
    const feEnd: string = tw.force_exit_end ?? tw.forceExitEnd ?? "15:05";

    const sl = ex.slPct ?? ex.minSlPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
    const slAtrMult = ex.slAtrMult;

    // exit_rules에서 enabled 항목만 동적으로 조립 (실제 코드 동작과 일치)
    const partial = (exitRules.partial_take_profit ?? exitRules.partialTakeProfit ?? {}) as Record<string, unknown>;
    const partialEnabled = Boolean(partial.is_enabled ?? partial.isEnabled);
    const levels = Array.isArray(partial.levels) ? (partial.levels as Record<string, unknown>[]) : [];

    const fastFail = (exitRules.fast_fail ?? exitRules.fastFail ?? {}) as Record<string, unknown>;
    const fastFailEnabled = Boolean(fastFail.is_enabled ?? fastFail.isEnabled);
    const fastFailMin = Number(fastFail.minutes ?? 0);

    const custom = (exitRules.custom ?? {}) as Record<string, unknown>;
    const vwapExit = Boolean(custom.vwap_exit ?? custom.vwapExit);
    const postPartialVwapExit = Boolean(custom.post_partial_vwap_exit ?? custom.postPartialVwapExit);

    const slParts: string[] = [];
    slParts.push(slAtrMult ? `손절 ${pctText(sl)}(ATR×${slAtrMult} 중 좁은 쪽)` : `손절 ${pctText(sl)}`);
    if (vwapExit) slParts.push("VWAP+저점 이탈");
    if (fastFailEnabled && fastFailMin > 0) slParts.push(`빠른 실패 ${fastFailMin}분`);

    const tpParts: string[] = [];
    if (partialEnabled && levels.length > 0) {
      levels.forEach((l) => {
        const pct = l.pct as number;
        const ratio = Number(l.sell_ratio ?? l.sellRatio ?? 0);
        const ratioPct = Math.round(ratio * 100);
        tpParts.push(`분할익절 ${pctText(pct, 1, true)}(${ratioPct}%)`);
      });
    }
    tpParts.push(`전량익절 ${pctText(tp, 1, true)}`);
    if (partialEnabled && postPartialVwapExit) tpParts.push("분할 후 VWAP/저점 이탈 잔량 청산");

    const sellTiming = `${slParts.join(" / ")} / ${tpParts.join(" / ")} / ${feStart}~${feEnd} 장마감 강제청산`;

    const holdParts: string[] = [];
    if (partialEnabled) holdParts.push("분할 익절");
    holdParts.push("전량 익절");
    if (vwapExit) holdParts.push("VWAP+저점 이탈");
    holdParts.push("장마감 강제청산");
    const holdTiming = `${holdParts.join(" / ")} 순차 평가`;

    return {
      summary: guide.summary || "ORB 돌파 또는 VWAP 눌림 복귀 신호를 기반으로 장중 진입하는 데이트레이딩 전략입니다.",
      buyTiming: `ORB ${orbStart}~${orbEnd} 돌파 또는 VWAP ${pbStart}~${pbEnd} 이탈 복귀 시 신호 기반 진입 (점수 기준 없음)`,
      holdTiming,
      sellTiming,
    };
  }

  // ── 스캘핑 ──────────────────────────────────────────────────────
  if (st.includes("scalp")) {
    const minSig = cfg.minBuySignalCount ?? cfg.min_buy_signal_count ?? cfg.minSignalCount ?? cfg.min_signal_count ?? 2;
    const opposing = cfg.maxOpposingSignals ?? cfg.max_opposing_signals;
    const defaultBuyTiming = opposing != null
      ? `매수 신호 ${minSig}개 이상, 반대 신호 ${opposing}개 이하 시 진입 (점수 기준 없음, 신호 기반)`
      : `매수 신호 ${minSig}개 이상 시 진입 (점수 기준 없음, 신호 기반)`;
    // 스캘핑은 신호별 차등 TP/SL (tick_exit_rules._SIGNAL_EXIT_PARAMS).
    // DB exit_rules의 대표값 대신 tick_exit 섹션의 실제 신호별 범위를 표시한다.
    const tickExit = (cfg.tickExit ?? cfg.tick_exit ?? {}) as Record<string, unknown>;
    const signalEntries = Object.values(tickExit).filter(
      (v): v is Record<string, unknown> => v != null && typeof v === "object" && !Array.isArray(v),
    );
    const tps = signalEntries.map(p => Number(p.tp ?? p.tp_pct ?? p.tpPct)).filter(n => Number.isFinite(n));
    const sls = signalEntries.map(p => Number(p.sl ?? p.sl_pct ?? p.slPct)).filter(n => Number.isFinite(n));
    const tos = signalEntries.map(p => Number(p.timeout ?? p.timeout_sec ?? p.timeoutSec)).filter(n => Number.isFinite(n));

    const parts: string[] = [];
    if (tps.length > 0) {
      const lo = Math.min(...tps); const hi = Math.max(...tps);
      parts.push(lo === hi ? `익절 ${pctText(lo, 1, true)}` : `익절 +${(lo * 100).toFixed(1)}~${(hi * 100).toFixed(1)}%`);
    } else {
      parts.push(`전량 ${pctText(ex.tpPct, 1, true)}`);
    }
    if (sls.length > 0) {
      const lo = Math.min(...sls); const hi = Math.max(...sls);  // 음수: lo가 더 깊은 손절
      parts.push(lo === hi ? `손절 ${pctText(lo)}` : `손절 ${(lo * 100).toFixed(1)}~${(hi * 100).toFixed(1)}%`);
    } else {
      parts.push(`손절 ${pctText(ex.slPct ?? ex.minSlPct)}`);
    }
    if (tos.length > 0) {
      const loMin = Math.min(...tos) / 60; const hiMin = Math.max(...tos) / 60;
      const fmt = (m: number) => Number.isInteger(m) ? `${m}` : m.toFixed(1);
      parts.push(loMin === hiMin ? `최대 ${fmt(loMin)}분` : `최대 ${fmt(loMin)}~${fmt(hiMin)}분`);
    } else if (ex.maxHoldMin != null) {
      parts.push(`최대 ${ex.maxHoldMin}분`);
    }
    const defaultSellTiming = `${parts.join(" / ")} (신호별 차등)`;
    const defaultHoldTiming = "실시간 품질 필터(스프레드·유동성) 통과 + 회로차단기(일일 손실·진입 한도) 점검";
    return {
      summary: guide.summary || "실시간 틱·호가 이벤트 기반 단타 스캘핑. 상승 모멘텀 종목에서 체결강도·호가불균형·레인지하단 등 틱 신호로 짧게 진입·청산합니다.",
      buyTiming: guide.buyTiming || guide.buy_timing || defaultBuyTiming,
      holdTiming: guide.holdTiming || guide.hold_timing || defaultHoldTiming,
      sellTiming: defaultSellTiming,
    };
  }

  // ── 기타 (fallback) ────────────────────────────────────────────
  const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
  const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
  return {
    summary: guide.summary || "조건을 만족한 종목을 추세와 패턴 기준으로 진입하는 전략입니다.",
    buyTiming: "스캐너와 보조 조건을 통과한 종목만 진입",
    holdTiming: "손절, 익절, 시간 만료 규칙을 기준으로 청산",
    sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)}`,
  };
}

export function getStrategySchedule(config: StrategyConfig): StrategySchedule {
  const cfg = config.config as Record<string, any>;
  const st = String(cfg.strategyType || cfg.strategy_type || "default");

  if (st === "scalping_morning") {
    const maxEntry = cfg.tick_screening?.max_entry_hhmm ?? cfg.tickScreening?.maxEntryHhmm ?? 1000;
    const endH = String(Math.floor(Number(maxEntry) / 100)).padStart(2, "0");
    const endM = String(Number(maxEntry) % 100).padStart(2, "0");
    return {
      scanTime: "상시",
      entryWindow: `09:00 ~ ${endH}:${endM}`,
      exitTime: "+120초 고정 청산 (SL -0.6%)",
      mode: "realtime",
    };
  }
  if (st === "scalping") {
    const ew = cfg.screener?.entry_window;
    // 15:00~15:05 동안 다른 전략들의 일괄 청산으로 KIS 부하가 크므로 스캘핑은
    // 15:05까지만 신규 진입을 받고 그 이후 5분간 강제 청산을 시도한다.
    // (실제 코드는 매 tick 시도하므로 보유 0이 되면 자동 종료. 데이트레이딩의
    // 15:00~15:05 강제청산 표시와 일관성 유지.)
    return {
      scanTime: "상시",
      entryWindow: `${ew?.start ?? "09:00"} ~ ${ew?.end ?? "15:05"}`,
      exitTime: "15:05 ~ 15:10 강제청산",
      mode: "realtime",
    };
  }
  if (st === "daytrading") {
    const tw = cfg.trading_windows ?? cfg.tradingWindows ?? {};
    const orbStart = tw.orb_entry_start ?? tw.orbEntryStart ?? "09:30";
    const orbEnd = tw.orb_end ?? tw.orbEnd ?? "10:30";
    const pbStart = tw.pullback_start ?? tw.pullbackStart ?? "13:00";
    const pbEnd = tw.pullback_end ?? tw.pullbackEnd ?? "14:20";
    const feStart = tw.force_exit_start ?? tw.forceExitStart ?? "15:15";
    const feEnd = tw.force_exit_end ?? tw.forceExitEnd ?? "15:20";
    return {
      scanTime: "상시",
      entryWindow: `ORB ${orbStart}~${orbEnd} / VWAP ${pbStart}~${pbEnd}`,
      exitTime: `${feStart} ~ ${feEnd} 강제청산`,
      mode: "realtime",
    };
  }
  if (st === "swing") {
    // 실제 코드 흐름 (swing/engine.py):
    // - 16:00~16:05  DART 공시 수집 + AI 분석 → 매수 후보 (당일 발표 공시만)
    // - 익일 09:45  단일 매수 (갭 흡수 후 표준 진입 시점, 09:45~10:00 catchup)
    // - 매일 14:00~14:05  손절/분할익절/익절/무반응/만료 평가 (최대 10거래일 보유)
    return {
      scanTime: "16:00 ~ 16:05 (장 마감 후 DART)",
      entryWindow: "익일 09:45 매수 (1회)",
      exitTime: "매일 14:00~14:05 손익절·만료 체크 (최대 10거래일 보유)",
      mode: "scheduled",
    };
  }
  if (st === "swing_rsi_momentum") {
    // 실제 코드 흐름 (swing/engine.py):
    // - 15:40~15:50  KOSPI 일봉 RSI(14) 계산 + 모멘텀 점수 → 매수 후보 (장 마감 후)
    // - 익일 09:45  단일 매수 (VKOSPI 높으면 50% 축소, 09:45~10:00 catchup)
    // - 매일 14:00~14:10  손절/익절/만료/RSI≥70/볼린저상단 평가 (최대 10거래일)
    return {
      scanTime: "15:40 ~ 15:50 (장 마감 후)",
      entryWindow: "익일 09:45 매수 (1회)",
      exitTime: "매일 14:00~14:10 손익절·RSI/BB 청산 평가 (최대 10거래일 보유)",
      mode: "scheduled",
    };
  }
  if (st === "swing_ma20_pullback") {
    // 실제 코드 흐름 (swing/engine.py + ma20_pullback_scan_service.py):
    // - 15:40~15:50  KOSPI 일봉 MA20·거래량 평균·반등 평가 → 매수 후보 (장 마감 후)
    // - 익일 09:45  단일 매수 (시장 레짐 분기는 RSI 전용 — 항상 풀 포지션)
    // - 매일 14:00~14:10  손절/익절/만료 기본 평가 (최대 10거래일)
    return {
      scanTime: "15:40 ~ 15:50 (장 마감 후)",
      entryWindow: "익일 09:45 매수 (1회)",
      exitTime: "매일 14:00~14:10 손익절·만료 평가 (최대 10거래일 보유)",
      mode: "scheduled",
    };
  }
  if (st === "closing_price") return { scanTime: "15:10 ~ 15:18", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 09:30 강제청산", mode: "scheduled" };
  if (st === "breakout") return { scanTime: "15:10 ~ 15:18", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 10:00 강제청산", mode: "scheduled" };
  if (st === "pullback") return { scanTime: "14:30 ~ 14:40", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 11:00 강제청산", mode: "scheduled" };
  return { scanTime: "-", entryWindow: "-", exitTime: "-", mode: "scheduled" };
}
