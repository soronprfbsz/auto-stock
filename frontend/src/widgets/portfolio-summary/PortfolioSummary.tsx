import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw, formatSignedKrw } from "@/shared/lib/format-number";

export function PortfolioSummary() {
  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const totalEvalAmount = balanceData?.totalEvalAmount ?? 0;
  const nextDaySettlementAmount = balanceData?.nextDaySettlementAmount ?? 0;
  const holdingCount = balanceData?.items?.length ?? 0;
  const totalBuyAmount = balanceData?.items?.reduce(
    (sum: number, h: { averageBuyPrice: number; quantity: number }) => sum + h.averageBuyPrice * h.quantity, 0,
  ) ?? 0;

  // D+1 정산: 잔고 증가 예정(양수) = c-up(빨강), 감소 예정(음수) = c-down(파랑)
  const settlementColor = nextDaySettlementAmount > 0
    ? "c-up" : nextDaySettlementAmount < 0
      ? "c-down" : "";

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="총 평가금액" value={formatKrw(totalEvalAmount)} mono />
      <StatCard label="총 투자금액" value={formatKrw(totalBuyAmount)} mono />
      <StatCard
        label="D+1 정산"
        value={formatSignedKrw(nextDaySettlementAmount)}
        mono
        colorClass={settlementColor}
      />
      <StatCard label="보유 종목" value={`${holdingCount}`} unit="종목" />
    </div>
  );
}

function StatCard({
  label,
  value,
  unit,
  mono,
  colorClass,
}: {
  label: string;
  value: string;
  unit?: string;
  mono?: boolean;
  colorClass?: string;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p className={`text-lg font-bold ${mono ? "num" : ""} ${colorClass ?? ""}`}>
        {value}
        {unit && (
          <span className="text-sm font-normal text-tx-3 ml-1">{unit}</span>
        )}
      </p>
    </div>
  );
}

export default PortfolioSummary;
