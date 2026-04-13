import type { StrategyConfig } from "./types";

export type EditTab = "common" | "position" | "scan" | "exit" | "risk" | "json";
export type NumericFieldType = "pct" | "negpct" | "int";
export type NumericFieldDef = {
  key: string;
  label: string;
  type: NumericFieldType;
  desc: string;
  min?: number;
  max?: number;
  step?: number;
};
export type LockedFieldDef = {
  label: string;
  getValue: (config: StrategyConfig, cfg: Record<string, any>) => string;
};
export type EditTabDef = {
  key: EditTab;
  label: string;
  isVisible: (cfg: Record<string, any>) => boolean;
};

export const COMMON_FIELDS: NumericFieldDef[] = [
  { key: "capital_allocation_pct", label: "자금 배분", type: "pct", desc: "전체 자금 중 이 전략에 할당할 비율", min: 0, max: 100, step: 1 },
  { key: "position_ratio", label: "종목당 투자 비율", type: "pct", desc: "배분 자금 내 1종목당 최대 투자 비율", min: 0, max: 100, step: 1 },
  { key: "max_holdings", label: "최대 보유 종목", type: "int", desc: "동시에 보유할 수 있는 최대 종목 수", min: 1, max: 30, step: 1 },
  { key: "stop_loss_pct", label: "손절 기준", type: "negpct", desc: "매수가 대비 손절 매도 기준 (음수)", min: -30, max: 0, step: 0.5 },
  { key: "take_profit_pct", label: "익절 기준", type: "pct", desc: "매수가 대비 전량 익절 기준", min: 0, max: 50, step: 0.5 },
  { key: "morning_exit_hour", label: "오전 청산 시", type: "int", desc: "오전 강제 청산 시각 (시)", min: 0, max: 23, step: 1 },
  { key: "morning_exit_minute", label: "오전 청산 분", type: "int", desc: "오전 강제 청산 시각 (분)", min: 0, max: 59, step: 1 },
];

export const RISK_FIELDS: NumericFieldDef[] = [
  { key: "max_position_ratio", label: "종목당 최대 비율", type: "pct", desc: "포트폴리오 내 단일 종목 최대 비중", min: 0, max: 100, step: 1 },
  { key: "daily_max_loss_rate", label: "일일 손실 한도", type: "negpct", desc: "일일 최대 허용 손실률 (음수)", min: -100, max: 0, step: 1 },
  { key: "max_consecutive_losses", label: "연속 손실 한도", type: "int", desc: "연속 손실 허용 횟수 (초과 시 거래 중지)", min: 1, max: 999, step: 1 },
  { key: "daily_max_trades", label: "일일 최대 거래", type: "int", desc: "하루 최대 매매 횟수", min: 1, max: 999, step: 1 },
  { key: "daily_max_order_amount", label: "일일 최대 주문액", type: "int", desc: "하루 최대 주문 금액 (원)", min: 0, max: 10000000000, step: 1000000 },
  { key: "min_order_interval_sec", label: "최소 주문 간격(초)", type: "int", desc: "동일 종목 재주문 최소 간격 (초)", min: 0, max: 3600, step: 10 },
  { key: "max_concurrent_holdings", label: "최대 동시 보유", type: "int", desc: "동시에 보유할 수 있는 최대 포지션 수", min: 1, max: 30, step: 1 },
];

export const LOCKED_FIELDS: LockedFieldDef[] = [
  { label: "전략 키", getValue: (_, cfg) => String(cfg.strategy_type ?? cfg.strategyType ?? "-") },
  { label: "엔진 타입", getValue: (_, cfg) => String(cfg.engine_type ?? cfg.engineType ?? "-") },
  { label: "카테고리", getValue: (config) => config.category },
  { label: "표시 이름", getValue: (config) => config.displayName },
  { label: "정렬 순서", getValue: (config) => String(config.sortOrder) },
  { label: "스캔 태그", getValue: (config) => config.scanTag ?? "-" },
];

export const POSITION_SIZING_FIELDS = [
  { key: "min_ratio", label: "최소 비율", desc: "약한 신호일 때" },
  { key: "base_ratio", label: "기본 비율", desc: "보통 신호일 때" },
  { key: "max_ratio", label: "최대 비율", desc: "강한 신호일 때" },
] as const;

export const POSITION_THRESHOLD_FIELDS = [
  { key: "tier_max_threshold", label: "Max Tier 기준점", desc: "이 점수 이상이면 최대 비율" },
  { key: "tier_base_threshold", label: "Base Tier 기준점", desc: "이 점수 이상이면 기본 비율" },
] as const;

export const SCAN_SECTION_LABELS: Record<string, string> = {
  scanner: "스캐너",
  screener: "스크리너",
  screening: "스크리닝",
  indicators: "기술 지표",
  entry_filters: "진입 필터",
  trading_windows: "거래 시간대",
};

export const CUSTOM_SECTION_LABELS: Record<string, string> = {
  rsi_momentum: "RSI 모멘텀",
  custom: "커스텀",
  ai: "AI 설정",
};

export const EDIT_TABS: EditTabDef[] = [
  { key: "common", label: "기본 설정", isVisible: () => true },
  { key: "position", label: "포지션", isVisible: (cfg) => !!cfg.position_sizing },
  {
    key: "scan",
    label: "스캔 & 진입",
    isVisible: (cfg) =>
      ["scanner", "screener", "screening", "indicators", "entry_filters", "trading_windows"].some((k) => cfg[k] && typeof cfg[k] === "object") ||
      ["rsi_momentum", "custom", "ai"].some((k) => cfg[k] && typeof cfg[k] === "object"),
  },
  { key: "exit", label: "매도 규칙", isVisible: (cfg) => !!cfg.exit_rules },
  { key: "risk", label: "리스크", isVisible: (cfg) => !!cfg.risk && typeof cfg.risk === "object" },
  { key: "json", label: "JSON", isVisible: () => true },
];
