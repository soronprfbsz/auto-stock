/** 전략 타입 → 한글 라벨 매핑 (전역 공통) */
const STRATEGY_LABELS: Record<string, string> = {
  swing: "공시",
  swing_rsi_momentum: "RSI",
  closing_price: "종가베팅",
  breakout: "돌파추격",
  scalping: "스캘핑",
};

export function getStrategyLabel(strategyType: string | null | undefined): string {
  if (!strategyType) return "";
  return STRATEGY_LABELS[strategyType] ?? strategyType;
}
