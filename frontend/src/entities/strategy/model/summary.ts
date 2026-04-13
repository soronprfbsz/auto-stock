import type { StrategyConfig } from "./types";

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

  if (st.includes("swing")) {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct ?? -0.05;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct ?? 0.10;
    const md = ex.maxHoldDays ?? cfg.maxHoldDays ?? cfg.max_hold_days ?? 10;
    const score = cfg.minAiScore ?? cfg.min_ai_score ?? cfg.minRsiMomentumScore ?? cfg.min_rsi_momentum_score;
    return {
      summary: guide.summary || "후보 스캔과 점수 기준을 통과한 종목을 다음 거래일에 진입하는 스윙 전략입니다.",
      buyTiming: score != null ? `후보를 스캔한 뒤 기준 점수 ${score} 이상 종목만 다음 거래일에 매수` : "후보를 스캔한 뒤 조건을 통과한 종목만 다음 거래일에 매수",
      holdTiming: "매일 보유 종목의 손절, 익절, 기간만료 조건을 점검",
      sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)} / 최대 ${md}거래일`,
    };
  }

  if (st.includes("scalp")) {
    const minSig = cfg.minBuySignalCount ?? cfg.min_buy_signal_count ?? cfg.minSignalCount ?? cfg.min_signal_count ?? 2;
    const opposing = cfg.maxOpposingSignals ?? cfg.max_opposing_signals;
    return {
      summary: guide.summary || "1분봉 기반 단기 스캘핑. 짧은 구간의 모멘텀과 체결 품질을 기준으로 진입합니다.",
      buyTiming: opposing != null ? `매수 신호 ${minSig}개 이상, 반대 신호 ${opposing}개 이하일 때 진입` : `매수 신호 ${minSig}개 이상일 때 진입`,
      holdTiming: "분할 익절, 전량 익절, 트레일링, 시간 청산 규칙을 순차 적용",
      sellTiming: `분할 ${pctText(ex.partialTpPct, 1, true)} / 전량 ${pctText(ex.tpPct, 1, true)} / 손절 ${pctText(ex.minSlPct)}~${pctText(ex.maxSlPct)} / 최대 ${ex.maxHoldMin ?? "-"}분`,
    };
  }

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

  if (st.includes("scalp")) {
    const intervalSec = cfg.screener?.polling_interval_sec ?? cfg.screener?.pollingIntervalSec ?? 60;
    const intervalLabel = intervalSec >= 60 ? `${Math.round(intervalSec / 60)}분` : `${intervalSec}초`;
    return { scanTime: `장중 실시간 (${intervalLabel} 간격)`, entryWindow: "09:30 ~ 15:20", exitTime: "15:20 ~ 15:30 강제청산", mode: "realtime" };
  }
  if (st === "daytrading") {
    const intervalSec = cfg.scan_interval_sec ?? cfg.scanIntervalSec ?? 300;
    const intervalLabel = intervalSec >= 60 ? `${Math.round(intervalSec / 60)}분` : `${intervalSec}초`;
    const tw = cfg.trading_windows ?? cfg.tradingWindows ?? {};
    const orbStart = tw.orb_start ?? tw.orbStart ?? "09:05";
    const orbEnd = tw.orb_end ?? tw.orbEnd ?? "10:30";
    const pbStart = tw.pullback_start ?? tw.pullbackStart ?? "13:00";
    const pbEnd = tw.pullback_end ?? tw.pullbackEnd ?? "14:20";
    const feStart = tw.force_exit_start ?? tw.forceExitStart ?? "15:15";
    const feEnd = tw.force_exit_end ?? tw.forceExitEnd ?? "15:20";
    return {
      scanTime: `장중 실시간 (${intervalLabel} 간격)`,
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
