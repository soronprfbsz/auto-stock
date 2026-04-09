import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw, formatSignedKrw } from "@/shared/lib/format-number";

export function PortfolioSummary() {
  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const netAsset = balanceData?.netAsset ?? 0;
  const deposit = balanceData?.deposit ?? 0;
  const stockEval = balanceData?.totalEvalAmount ?? 0;
  const settlement = balanceData?.nextDaySettlementAmount ?? 0;

  // D+1 정산: 잔고 증가 예정(양수) = 빨강, 감소 예정(음수) = 파랑
  const settlementColor = settlement > 0 ? "c-up" : settlement < 0 ? "c-down" : "";

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="순자산" value={formatKrw(netAsset)} mono />
      <StatCard label="예수금" value={formatKrw(deposit)} mono />
      <StatCard label="주식 평가" value={formatKrw(stockEval)} mono />
      <StatCard label="D+1 정산" value={formatSignedKrw(settlement)} mono colorClass={settlementColor} />
    </div>
  );
}

function StatCard({ label, value, mono, colorClass }: {
  label: string; value: string; mono?: boolean; colorClass?: string;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p className={`text-lg font-bold ${mono ? "num" : ""} ${colorClass ?? ""}`}>{value}</p>
    </div>
  );
}

export default PortfolioSummary;
