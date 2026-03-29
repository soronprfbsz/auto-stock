import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

interface SummaryData {
  totalAsset: number;
  totalProfitLoss: number;
  profitRate: number;
  holdingCount: number;
  todayTradeCount: number;
}

export function PortfolioSummary() {
  const { data } = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: async () => {
      const { data } = await apiClient.get<SummaryData>("/dashboards/summary");
      return data;
    },
    refetchInterval: 30_000,
  });

  const pl = data?.totalProfitLoss ?? 0;

  return (
    <div className="grid grid-cols-2 md:grid-cols-2 xl:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="총 자산" value={formatKrw(data?.totalAsset ?? 0)} mono />
      <StatCard label="수익/손실" value={formatKrw(pl)} sub={formatPercent(data?.profitRate ?? 0)} color={pl >= 0 ? "up" : "down"} mono />
      <StatCard label="보유 종목" value={`${data?.holdingCount ?? 0}`} unit="종목" />
      <StatCard label="오늘 거래" value={`${data?.todayTradeCount ?? 0}`} unit="건" />
    </div>
  );
}

function StatCard({ label, value, sub, unit, color, mono }: { label: string; value: string; sub?: string; unit?: string; color?: "up" | "down"; mono?: boolean }) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p className={`text-lg font-bold ${mono ? "num" : ""} ${color === "up" ? "c-up" : color === "down" ? "c-down" : ""}`}>
        {value}
        {unit && <span className="text-sm font-normal text-tx-3 ml-1">{unit}</span>}
      </p>
      {sub && <p className={`text-xs num mt-0.5 ${color === "up" ? "c-up" : "c-down"}`}>{sub}</p>}
    </div>
  );
}

export default PortfolioSummary;
