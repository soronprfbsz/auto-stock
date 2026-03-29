import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { formatKrw } from "@/shared/lib/format-number";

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

  return (
    <div className="grid grid-cols-2 md:grid-cols-2 xl:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="총 투자금" value={formatKrw(data?.totalAsset ?? 0)} mono />
      <StatCard label="평가손익" value="미지원" note="실시간 시세 연동 후 제공" dim />
      <StatCard label="보유 종목" value={`${data?.holdingCount ?? 0}`} unit="종목" />
      <StatCard label="오늘 거래" value={`${data?.todayTradeCount ?? 0}`} unit="건" />
    </div>
  );
}

function StatCard({
  label, value, note, unit, dim, mono,
}: {
  label: string;
  value: string;
  note?: string;
  unit?: string;
  dim?: boolean;
  mono?: boolean;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p className={`text-lg font-bold ${mono ? "num" : ""} ${dim ? "text-tx-3" : ""}`}>
        {value}
        {unit && <span className="text-sm font-normal text-tx-3 ml-1">{unit}</span>}
      </p>
      {note && <p className="text-[11px] text-tx-3 mt-0.5 opacity-60">{note}</p>}
    </div>
  );
}

export default PortfolioSummary;
