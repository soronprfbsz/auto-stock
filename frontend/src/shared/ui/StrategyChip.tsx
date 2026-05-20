import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";

interface StrategyChipProps {
  strategyType: string;
}

export function StrategyChip({ strategyType }: StrategyChipProps) {
  const color = getStrategyColorValue(strategyType);
  return (
    <span
      className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold"
      style={{ backgroundColor: `${color}22`, color }}
    >
      {getStrategyLabel(strategyType)}
    </span>
  );
}
