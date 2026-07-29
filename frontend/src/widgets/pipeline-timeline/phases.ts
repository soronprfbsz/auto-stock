/**
 * 파이프라인 phase 메타데이터 — 라벨·배지 색·종결 여부.
 *
 * 컴포넌트 파일(PipelineTimeline.tsx)에서 분리해 둔다. 컴포넌트와 상수를 한 파일에서
 * 함께 export 하면 fast refresh 가 깨진다(react-refresh/only-export-components).
 */

export type PhaseVariant = "success" | "danger" | "warning" | "info" | "default";
export interface PhaseInfo {
  label: string;
  variant: PhaseVariant;
}

// 초록(success)은 "체결"에만 쓴다. 통과/승인 계열은 중간 단계일 뿐인데 초록으로
// 칠하면 파이프라인이 거기서 끝났을 때 체결된 것처럼 읽힌다(2026-07-29 오인 사례).
export const PHASE_CONFIG: Record<string, PhaseInfo> = {
  candidate: { label: "후보 감지", variant: "default" },
  regime_blocked: { label: "횡보 차단", variant: "danger" },
  signal: { label: "신호 감지", variant: "info" },
  score_pass: { label: "AI 미평가(상위 밖)", variant: "default" },
  score_block: { label: "스코어 차단", variant: "danger" },
  ai_block: { label: "AI 차단", variant: "warning" },
  ai_pass: { label: "AI 승인", variant: "info" },
  ai_buy: { label: "AI 승인", variant: "info" },
  ai_sell: { label: "AI 차단", variant: "warning" },
  ai_hold: { label: "AI 보류", variant: "default" },
  duplicate_block: { label: "중복 차단(타 전략 우선)", variant: "danger" },
  quality_block: { label: "품질 차단", variant: "danger" },
  quality_pass: { label: "품질 통과", variant: "info" },
  risk_block: { label: "리스크 차단", variant: "danger" },
  max_holdings_block: { label: "보유한도 차단", variant: "danger" },
  already_holding: { label: "이미 보유", variant: "default" },
  price_block: { label: "가격조회 차단", variant: "danger" },
  order_failed: { label: "주문 실패", variant: "danger" },
  entry: { label: "진입", variant: "success" },
  entry_approved: { label: "진입 승인", variant: "success" },
  entry_rejected: { label: "진입 거부", variant: "danger" },
  daily_halt_block: { label: "일일 한도 차단", variant: "danger" },
  cooldown_block: { label: "쿨다운 차단", variant: "danger" },
  capital_block: { label: "자금 부족", variant: "danger" },
  breakeven_exit: { label: "손익분기 매도", variant: "info" },
};

/** 체결로 끝난 파이프라인의 종결 phase. 이 둘만 "체결"로 표시한다. */
const FILLED_PHASES = new Set(["entry", "entry_approved"]);

export function isFilledPhase(phase: string | null | undefined): boolean {
  return !!phase && FILLED_PHASES.has(phase);
}

/** 뒤에 더 이어질 수 없는 phase — 시간 기반 그룹핑 fallback 의 경계로 쓴다. */
export const TERMINAL_PHASES = new Set([
  "ai_block",
  "quality_block",
  "duplicate_block",
  "risk_block",
  "max_holdings_block",
  "already_holding",
  "price_block",
  "order_failed",
  "regime_blocked",
  "entry",
  "entry_approved",
  "entry_rejected",
  "daily_halt_block",
  "cooldown_block",
  "capital_block",
  "ai_sell",
]);

/** 같은 시각에 기록된 단계의 표시 순서 — candidate 가 항상 맨 앞. */
export const PHASE_ORDER: Record<string, number> = {
  candidate: 0,
  signal: 10,
  quality_pass: 20,
  ai_pass: 30,
  ai_buy: 30,
  entry_approved: 40,
  entry: 40,
  // 거부/차단 계열
  entry_rejected: 50,
  duplicate_block: 50,
  quality_block: 50,
  ai_block: 50,
  ai_sell: 50,
  ai_hold: 50,
  regime_blocked: 50,
  risk_block: 50,
  max_holdings_block: 50,
  daily_halt_block: 50,
  cooldown_block: 50,
  capital_block: 50,
  order_failed: 60,
};
