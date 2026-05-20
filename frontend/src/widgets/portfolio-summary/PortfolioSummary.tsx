import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatSignedKrw } from "@/shared/lib/format-number";

export function PortfolioSummary() {
  const { data: balanceData, isLoading } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const netAsset = balanceData?.netAsset ?? 0;
  const stockEval = balanceData?.stockEvalAmount ?? 0;
  const deposit = balanceData?.deposit ?? 0;
  const profitLoss = balanceData?.totalProfitLoss ?? 0;

  const plColor = profitLoss > 0 ? "c-up" : profitLoss < 0 ? "c-down" : "";

  if (isLoading) {
    return (
      <div className="ui-card">
        <Spinner />
      </div>
    );
  }

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="총 자산" value={formatKrw(netAsset)} mono />
      <StatCard label="평가 금액" value={formatKrw(stockEval)} mono />
      <StatCard label="예수금" value={formatKrw(deposit)} mono />
      <StatCard label="평가 손익" value={formatSignedKrw(profitLoss)} mono colorClass={plColor} />
    </div>
  );
}

function StatCard({ label, value, mono, colorClass }: {
  label: string; value: string; mono?: boolean; colorClass?: string;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-text-3 font-medium mb-2">{label}</p>
      <p className={`text-lg font-bold ${mono ? "num" : ""} ${colorClass ?? ""}`}>{value}</p>
    </div>
  );
}

export default PortfolioSummary;
