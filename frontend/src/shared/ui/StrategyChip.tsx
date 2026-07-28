import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";

interface StrategyChipProps {
  strategyType: string | null | undefined;
  /** 라벨 직접 지정 (미지정 시 strategyType에서 도출). 서버가 행별 라벨을 줄 때 사용 */
  label?: string;
  /** 호출처 여백 조정용 (예: "ml-1") */
  className?: string;
}

/**
 * 전략 뱃지 공통 컴포넌트 — 모든 페이지에서 전략 라벨 표시 시 사용.
 *
 * 반투명 알약(rounded-full): 전략색 반투명 배경 + 전략색 텍스트.
 * 색/라벨은 strategy-label.ts(단일 소스)에서 도출하므로 전략별 색이 전 페이지 동일.
 *
 * `w-fit` 필수: 세로 flex 컨테이너(`flex-col`, align-items 기본 stretch)의 자식이 되면
 * inline-flex 가 blockify 되며 교차축으로 늘어나 알약이 부모 폭 전체를 채운다
 * (보유종목 히트맵 타일에서 실제 발생). 폭을 auto 가 아닌 fit-content 로 고정해 차단.
 */
export function StrategyChip({ strategyType, label, className = "" }: StrategyChipProps) {
  const text = label || getStrategyLabel(strategyType);
  if (!text) return null;
  const color = getStrategyColorValue(strategyType);
  return (
    <span
      className={`inline-flex w-fit items-center px-2 py-0.5 rounded-full text-[10px] font-semibold ${className}`}
      style={{ backgroundColor: `${color}22`, color }}
    >
      {text}
    </span>
  );
}
