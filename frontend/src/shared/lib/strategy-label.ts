/** 전략 타입 → 한글 라벨 매핑
 *
 * 기본값은 하드코딩 폴백, initStrategyLabels()로 DB 데이터로 갱신.
 */
const DEFAULT_LABELS: Record<string, string> = {
  swing: "스윙(공시)",
  swing_rsi_momentum: "스윙(RSI)",
  swing_ma20_pullback: "스윙(MA20)",
  closing_price: "Dante",
  breakout: "종가돌파추격",
  scalping: "스캘핑",
  scalping_morning: "스캘핑(오전)",
  pullback: "눌림목반등",
  daytrading: "데이트레이딩",
  default: "기본전략",
  unknown: "전략 미확정",
};

const _labels: Record<string, string> = { ...DEFAULT_LABELS };
const DEFAULT_COLORS: Record<string, string> = {
  swing: "blue",
  swing_rsi_momentum: "purple",
  swing_ma20_pullback: "teal",
  closing_price: "orange",
  breakout: "emerald",
  scalping: "fuchsia",
  scalping_morning: "pink",
  pullback: "cyan",
  daytrading: "amber",
  default: "gray",
  unknown: "gray",
};

const _colors: Record<string, string> = { ...DEFAULT_COLORS };

/** DB strategy_config 데이터로 라벨/색상 갱신 */
export function initStrategyLabels(
  configs: { config: Record<string, unknown>; displayName: string; color: string | null }[],
): void {
  for (const c of configs) {
    const st = String(c.config.strategy_type ?? c.config.strategyType ?? "");
    if (st && c.displayName) _labels[st] = c.displayName;
    if (st && c.color && !(st in DEFAULT_COLORS)) _colors[st] = c.color;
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
  fuchsia: "text-fuchsia-400",
  pink: "text-pink-400",
  red: "text-red-400",
  cyan: "text-cyan-400",
  teal: "text-teal-400",
  amber: "text-amber-400",
  gray: "text-gray-400",
};

const HEX_COLOR_MAP: Record<string, string> = {
  blue: "#60A5FA",
  purple: "#C084FC",
  orange: "#FB923C",
  emerald: "#34D399",
  fuchsia: "#E879F9",
  pink: "#F472B6",
  red: "#F87171",
  cyan: "#22D3EE",
  teal: "#2DD4BF",
  amber: "#FBBF24",
  gray: "#9CA3AF",
};

export function getStrategyColor(strategyType: string | null | undefined): string {
  if (!strategyType) return "text-text-3";
  const c = _colors[strategyType];
  if (c) return TEXT_COLOR_MAP[c] ?? `text-${c}-400`;
  return "text-text-3";
}

export function getStrategyColorValue(strategyType: string | null | undefined): string {
  if (!strategyType) return HEX_COLOR_MAP.gray;
  const c = _colors[strategyType];
  return c ? HEX_COLOR_MAP[c] ?? HEX_COLOR_MAP.gray : HEX_COLOR_MAP.gray;
}

export function getStrategyColorKey(strategyType: string | null | undefined): string {
  if (!strategyType) return "gray";
  return _colors[strategyType] ?? "gray";
}

const BORDER_COLOR_MAP: Record<string, string> = {
  blue: "border-blue-500/40",
  purple: "border-purple-500/40",
  orange: "border-orange-500/40",
  emerald: "border-emerald-500/40",
  fuchsia: "border-fuchsia-500/40",
  pink: "border-pink-500/40",
  red: "border-red-500/40",
  cyan: "border-cyan-500/40",
  teal: "border-teal-500/40",
  amber: "border-amber-500/40",
  gray: "border-gray-500/40",
};

const ACCENT_LINE_MAP: Record<string, string> = {
  blue: "via-blue-400",
  purple: "via-purple-400",
  orange: "via-orange-400",
  emerald: "via-emerald-400",
  fuchsia: "via-fuchsia-400",
  pink: "via-pink-400",
  red: "via-red-400",
  cyan: "via-cyan-400",
  teal: "via-teal-400",
  amber: "via-amber-400",
  gray: "via-gray-400",
};

export function getStrategyBorderColor(strategyType: string | null | undefined): string {
  if (!strategyType) return "";
  const c = _colors[strategyType];
  return c ? BORDER_COLOR_MAP[c] ?? "" : "";
}

export function getStrategyAccentLine(strategyType: string | null | undefined): string {
  if (!strategyType) return "via-gold";
  const c = _colors[strategyType];
  return c ? ACCENT_LINE_MAP[c] ?? "via-gold" : "via-gold";
}
