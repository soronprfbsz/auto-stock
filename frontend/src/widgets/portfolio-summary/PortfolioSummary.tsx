import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw } from "@/shared/lib/format-number";

interface SummaryData {
  totalAsset: number;
  totalProfitLoss: number;
  profitRate: number;
  holdingCount: number;
  todayTradeCount: number;
  todayBuyCount: number;
  todaySellCount: number;
}

export function PortfolioSummary() {
  const { data: dashboardData } = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: async () => {
      const { data } = await apiClient.get<SummaryData>("/dashboards/summary");
      return data;
    },
    refetchInterval: 30_000,
  });

  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const deposit = balanceData?.deposit ?? 0;
  const totalEvalAmount = balanceData?.totalEvalAmount ?? 0;
  const totalProfitLoss = balanceData?.totalProfitLoss ?? 0;
  const totalAsset = deposit + totalEvalAmount;
  const holdingCount = balanceData?.items?.length ?? dashboardData?.holdingCount ?? 0;
  const todayBuyCount = dashboardData?.todayBuyCount ?? 0;
  const todaySellCount = dashboardData?.todaySellCount ?? 0;

  const profitColor =
    totalProfitLoss > 0 ? "c-up" : totalProfitLoss < 0 ? "c-down" : "";

  return (
    <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2 md:gap-3">
      <StatCard label="총 자산" value={formatKrw(totalAsset)} mono note="예수금 + 주식" />
      <StatCard label="예수금" value={formatKrw(deposit)} mono />
      <StatCard label="주식 평가액" value={formatKrw(totalEvalAmount)} mono />
      <StatCard
        label="평가손익"
        value={formatKrw(totalProfitLoss)}
        mono
        colorClass={profitColor}
      />
      <StatCard label="보유 종목" value={`${holdingCount}`} unit="종목" />
      <StatCard
        label="오늘 거래"
        value={`${todaySellCount}`}
        unit="건"
        note={`매수 ${todayBuyCount} / 매도 ${todaySellCount}`}
      />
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
