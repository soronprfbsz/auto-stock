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
  const total = active.reduce((sum, s) => sum + getCapitalPct(s), 0) || active.length || 1;
  const useEqualWeight = active.every((s) => getCapitalPct(s) === 0);

  return (
    <section className="ui-card px-6 py-4.5">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-[13px] font-bold text-text">활성 전략 배분</h2>
        <span className="text-[12px] text-text-3">총 100%</span>
      </div>
      {active.length === 0 ? (
        <p className="text-[12px] text-text-3">활성 전략이 없습니다</p>
      ) : (
        <div className="overflow-x-auto md:overflow-visible">
          <div className="flex gap-[3px] h-11 rounded-[var(--r-card)] overflow-hidden min-w-[640px] md:min-w-0">
            {active.map((s) => {
              const st = getStrategyType(s);
              const rawPct = useEqualWeight ? 100 / active.length : (getCapitalPct(s) / total) * 100;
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
        </div>
      )}
    </section>
  );
}
