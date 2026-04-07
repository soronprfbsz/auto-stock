/** 전략 타입 → 한글 라벨 매핑
 *
 * 기본값은 하드코딩 폴백, initStrategyLabels()로 DB 데이터로 갱신.
 */
const DEFAULT_LABELS: Record<string, string> = {
  swing: "스윙(공시)",
  swing_rsi_momentum: "스윙(RSI)",
  closing_price: "Dante",
  breakout: "종가돌파추격",
  scalping: "스캘핑",
  pullback: "눌림목반등",
  unknown: "전략 미확정",
};

let _labels: Record<string, string> = { ...DEFAULT_LABELS };
let _colors: Record<string, string> = {};

/** DB strategy_config 데이터로 라벨/색상 갱신 */
export function initStrategyLabels(
  configs: { config: Record<string, unknown>; displayName: string; color: string | null }[],
): void {
  for (const c of configs) {
    const st = String(c.config.strategy_type ?? c.config.strategyType ?? "");
    if (st && c.displayName) _labels[st] = c.displayName;
    if (st && c.color) _colors[st] = c.color;
  }
}

export function getStrategyLabel(strategyType: string | null | undefined): string {
  if (!strategyType) return "";
  return _labels[strategyType] ?? strategyType;
}

const TEXT_COLOR_MAP: Record<string, string> = {
  blue: "text-blue-400",
  purple: "text-purple-400",
  orange: "text-orange-400",
  emerald: "text-emerald-400",
  red: "text-red-400",
  cyan: "text-cyan-400",
  amber: "text-amber-400",
  gray: "text-gray-400",
};

export function getStrategyColor(strategyType: string | null | undefined): string {
  if (!strategyType) return "text-tx-3";
  const c = _colors[strategyType];
  if (c) return TEXT_COLOR_MAP[c] ?? `text-${c}-400`;
  return "text-tx-3";
}
