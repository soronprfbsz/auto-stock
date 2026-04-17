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
    strategyTypes: ["scalping", "daytrading"],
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
    strategyTypes: ["swing", "swing_rsi_momentum"],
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
    return {
      summary: guide.summary || "후보 스캔과 점수 기준을 통과한 종목을 다음 거래일에 진입하는 스윙 전략입니다.",
      buyTiming: isRsi
        ? `RSI ${rsiThr} 이하 + 모멘텀 점수 ${score != null ? `${score}/100` : "기준"} 이상 종목을 익일 매수`
        : (score != null
            ? `점수 ${score}/100 이상 통과 종목만 다음 거래일에 매수`
            : "점수 기준 통과 종목만 다음 거래일에 매수"),
      holdTiming: "매일 보유 종목의 손절, 익절, 기간만료 조건을 점검",
      sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)} / 최대 ${md}거래일`,
    };
  }

  // ── 종가베팅 / 브레이크아웃 ────────────────────────────────────
  if (st === "closing_price" || st === "breakout") {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
    const defaultSummary = st === "breakout"
      ? "거래량·급등 신호 포착 후 동시호가 진입하는 브레이크아웃 전략입니다."
      : "장 후반 눌림 + 거래량 감소 종목을 동시호가 매수하는 종가베팅 전략입니다.";
    return {
      summary: guide.summary || defaultSummary,
      buyTiming: `스캐너 통과 즉시 동시호가 진입 (점수 무관 매수 — 점수 ${tierBase}↑ 기본 · ${tierMax}↑ 최대 수량)`,
      holdTiming: "다음날 오전 지정가 매도, 손절·익절 조건 도달 시 즉시 청산",
      sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)}`,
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
    const sl = ex.minSlPct ?? ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
    return {
      summary: guide.summary || "ORB 돌파 또는 VWAP 눌림 복귀 신호를 기반으로 장중 진입하는 데이트레이딩 전략입니다.",
      buyTiming: `ORB ${orbStart}~${orbEnd} 돌파 또는 VWAP ${pbStart}~${pbEnd} 이탈 복귀 시 신호 기반 진입 (점수 기준 없음)`,
      holdTiming: "분할 익절, 전량 익절, 트레일링, 시간 청산 규칙을 순차 적용",
      sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)} / ${ex.maxHoldMin != null ? `최대 ${ex.maxHoldMin}분` : "장마감 강제청산"}`,
    };
  }

  // ── 스캘핑 ──────────────────────────────────────────────────────
  if (st.includes("scalp")) {
    const minSig = cfg.minBuySignalCount ?? cfg.min_buy_signal_count ?? cfg.minSignalCount ?? cfg.min_signal_count ?? 2;
    const opposing = cfg.maxOpposingSignals ?? cfg.max_opposing_signals;
    const defaultBuyTiming = opposing != null
      ? `매수 신호 ${minSig}개 이상, 반대 신호 ${opposing}개 이하 시 진입 (점수 기준 없음, 신호 기반)`
      : `매수 신호 ${minSig}개 이상 시 진입 (점수 기준 없음, 신호 기반)`;
    // 실제 exit_rules 필드에서 자동 계산 (DB 값 변경 시 동기화됨)
    const fastFail = exitRules.fast_fail ?? exitRules.fastFail ?? {};
    const breakeven = exitRules.breakeven_exit ?? exitRules.breakevenExit ?? {};
    const parts: string[] = [];
    parts.push(`전량 ${pctText(ex.tpPct, 1, true)}`);
    if (ex.partialTpPct != null) parts.push(`분할 ${pctText(ex.partialTpPct, 1, true)}`);
    parts.push(`손절 ${pctText(ex.minSlPct)}~${pctText(ex.maxSlPct)}`);
    if (ex.trailingEnabled) parts.push(`트레일링 ATR×${ex.trailingAtrMult ?? "-"}`);
    if (fastFail.is_enabled || fastFail.isEnabled) parts.push(`빠른 실패 ${fastFail.minutes ?? "-"}분`);
    if (breakeven.is_enabled || breakeven.isEnabled) parts.push(`본전 청산 ${breakeven.trigger_minutes ?? breakeven.triggerMinutes ?? "-"}분 후`);
    if (ex.maxHoldMin != null) parts.push(`최대 ${ex.maxHoldMin}분`);
    const defaultSellTiming = parts.join(" / ");
    return {
      summary: guide.summary || "실시간 틱·호가 이벤트 기반 단타 스캘핑. 상승 모멘텀 종목에서 체결강도·호가불균형·레인지하단 등 틱 신호로 짧게 진입·청산합니다.",
      buyTiming: guide.buyTiming || guide.buy_timing || defaultBuyTiming,
      holdTiming: guide.holdTiming || guide.hold_timing || "실시간 품질 필터(스프레드·유동성) 통과 + 회로차단기(일일 손실·진입 한도) 점검",
      sellTiming: defaultSellTiming,  // exit_rules 기반 자동 계산 (guide 값 무시)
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

  if (st === "scalping") {
    const ew = cfg.screener?.entry_window;
    // tick_screening.lunch_break: "HH:MM~HH:MM" 문자열 우선,
    // 구 형식 screener.entry_window.lunch_break: {start, end} 객체 폴백
    const lunchStr = (() => {
      const ts = cfg.tick_screening ?? cfg.tickScreening ?? {};
      const lunchSpec: string | undefined = ts.lunch_break ?? ts.lunchBreak;
      if (typeof lunchSpec === "string" && lunchSpec.includes("~")) {
        return ` (점심 ${lunchSpec} 제외)`;
      }
      const lunchObj = ew?.lunch_break;
      if (lunchObj?.start && lunchObj?.end) return ` (점심 ${lunchObj.start}~${lunchObj.end} 제외)`;
      return "";
    })();
    return {
      scanTime: "상시",
      entryWindow: `${ew?.start ?? "09:00"} ~ ${ew?.end ?? "15:20"}${lunchStr}`,
      exitTime: "15:20 ~ 15:30 강제청산",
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
  if (st === "swing") return { scanTime: "16:00 ~ 16:05 (장 마감 후)", entryWindow: "익일 09:45~09:55 / 13:00~13:15", exitTime: "14:00 ~ 14:05", mode: "scheduled" };
  if (st === "swing_rsi_momentum") return { scanTime: "15:40 ~ 15:50", entryWindow: "익일 09:10 ~ 09:20", exitTime: "14:00 ~ 14:10", mode: "scheduled" };
  if (st === "closing_price" || st === "breakout") return { scanTime: "15:10 ~ 15:18", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 09:00 ~ 10:00", mode: "scheduled" };
  if (st === "pullback") return { scanTime: "14:30 ~ 14:40", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 09:00 ~ 10:30", mode: "scheduled" };
  return { scanTime: "-", entryWindow: "-", exitTime: "-", mode: "scheduled" };
}
