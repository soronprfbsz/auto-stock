import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { tradeApi } from "@/entities/trade/api";
import { apiClient } from "@/shared/api/client";
import { formatKrw } from "@/shared/lib/format-number";

export function PortfolioSummary() {
  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const { data: tradeStats } = useQuery({
    queryKey: ["trades", "stats"],
    queryFn: () => tradeApi.getStats().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const { data: modeData } = useQuery({
    queryKey: ["trading-mode"],
    queryFn: () => apiClient.get<{ isReal: boolean }>("/systems/trading-mode").then((r) => r.data),
  });

  const isMock = !(modeData?.isReal ?? false);
  const totalEvalAmount = balanceData?.totalEvalAmount ?? 0;
  const deposit = balanceData?.deposit ?? 0;
  const unrealizedPnl = balanceData?.totalProfitLoss ?? 0;
  const realizedPnl = tradeStats?.totalProfit ?? 0;
  const totalPnl = unrealizedPnl + realizedPnl;
  const holdingCount = balanceData?.items?.length ?? 0;

  const pnlColor =
    totalPnl > 0 ? "c-up" : totalPnl < 0 ? "c-down" : "";

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="총 평가금액" value={formatKrw(totalEvalAmount)} mono />
      <StatCard
        label="총손익"
        value={formatKrw(totalPnl)}
        mono
        colorClass={pnlColor}
        note={unrealizedPnl !== 0 ? `평가 ${formatKrw(unrealizedPnl)} · 실현 ${formatKrw(realizedPnl)}` : undefined}
      />
      <StatCard
        label="예수금"
        value={formatKrw(deposit)}
        mono
        note={isMock ? "모의투자는 실현손익 미반영" : undefined}
      />
      <StatCard label="보유 종목" value={`${holdingCount}`} unit="종목" />
    </div>
  );
}

function StatCard({
  label,
  value,
  note,
  unit,
  dim,
  mono,
  colorClass,
}: {
  label: string;
  value: string;
  note?: string;
  unit?: string;
  dim?: boolean;
  mono?: boolean;
  colorClass?: string;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p
        className={`text-lg font-bold ${mono ? "num" : ""} ${dim ? "text-tx-3" : ""} ${colorClass ?? ""}`}
      >
        {value}
        {unit && (
          <span className="text-sm font-normal text-tx-3 ml-1">{unit}</span>
        )}
      </p>
      {note && (
        <p className="text-[11px] text-tx-3 mt-0.5 opacity-60">{note}</p>
      )}
    </div>
  );
}

export default PortfolioSummary;
