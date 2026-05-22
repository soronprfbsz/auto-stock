import { useQuery } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy";
import type { StrategyConfig } from "@/entities/strategy";
import { Spinner } from "@/shared/ui/Spinner";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";

function getStrategyType(s: StrategyConfig): string {
  return String(s.config.strategy_type ?? s.config.strategyType ?? s.name ?? "default");
}

function getCapitalPct(s: StrategyConfig): number {
  const raw = s.config.capital_allocation_pct;
  return typeof raw === "number" ? raw : 0;
}

export function StrategyRope() {
  const { data, isLoading } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => strategyApi.getList(),
  });

  if (isLoading || !data) {
    return (
      <div className="ui-card p-4 flex justify-center">
        <Spinner />
      </div>
    );
  }

  const active = data.filter((s) => s.isActive);
  const useEqualWeight = active.every((s) => getCapitalPct(s) === 0);
  // 설정된 비율을 그대로 표시 (정규화 X). 합이 100%가 아니어도 실제 배분값을 노출한다.
  const totalPct = useEqualWeight
    ? 100
    : Math.round(active.reduce((sum, s) => sum + getCapitalPct(s), 0) * 100);

  return (
    <section className="ui-card px-6 py-4.5">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-[13px] font-bold text-text">활성 전략 배분</h2>
        <span className="text-[12px] text-text-3">총 {totalPct}%</span>
      </div>
      {active.length === 0 ? (
        <p className="text-[12px] text-text-3">활성 전략이 없습니다</p>
      ) : (
        <>
          {/* 모바일: 세로 list — 각 전략별 비율 막대 */}
          <div className="flex flex-col gap-2 md:hidden">
            {active.map((s) => {
              const st = getStrategyType(s);
              const rawPct = useEqualWeight ? 100 / active.length : getCapitalPct(s) * 100;
              const pct = Math.round(rawPct);
              const color = getStrategyColorValue(st);
              return (
                <div key={s.id}>
                  <div className="flex items-center justify-between text-[12px] mb-1">
                    <span className="text-text font-medium">{getStrategyLabel(st)}</span>
                    <span className="num font-bold" style={{ color }}>{pct}%</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-surface-2 overflow-hidden">
                    <div className="h-full rounded-full" style={{ width: `${pct}%`, backgroundColor: color }} />
                  </div>
                </div>
              );
            })}
          </div>
          {/* 데스크탑: 가로 막대 */}
          <div className="hidden md:flex gap-[3px] h-11 rounded-[var(--r-card)] overflow-hidden">
            {active.map((s) => {
              const st = getStrategyType(s);
              const rawPct = useEqualWeight ? 100 / active.length : getCapitalPct(s) * 100;
              const pct = Math.round(rawPct);
              return (
                <div
                  key={s.id}
                  className="flex items-center justify-between px-4 text-white text-[12px] font-bold"
                  style={{ flex: rawPct, backgroundColor: getStrategyColorValue(st) }}
                >
                  <span className="truncate">{getStrategyLabel(st)}</span>
                  <span
                    className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px]"
                    style={{ backgroundColor: "rgba(255,255,255,0.18)" }}
                  >
                    {pct}%
                  </span>
                </div>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
