import { useQuery } from "@tanstack/react-query";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { apiClient } from "@/shared/api/client";

interface DashboardSummary {
  totalAsset: number;
  totalProfitLoss: number;
  profitRate: number;
  holdingCount: number;
  todayTradeCount: number;
}

export function PortfolioSummary() {
  const { data } = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: () => apiClient.get<DashboardSummary>("/dashboards/summary").then((r) => r.data),
    refetchInterval: 30000,
  });

  const isProfit = (data?.totalProfitLoss ?? 0) >= 0;

  const metrics = [
    {
      label: "총 자산",
      value: formatKrw(data?.totalAsset ?? 0),
      color: null as "lime" | "red" | null,
      sub: null as string | null,
      unit: null as string | null,
    },
    {
      label: "수익/손실",
      value: formatKrw(data?.totalProfitLoss ?? 0),
      color: isProfit ? ("lime" as const) : ("red" as const),
      sub: formatPercent(data?.profitRate ?? 0),
      unit: null,
    },
    {
      label: "보유 종목",
      value: String(data?.holdingCount ?? 0),
      color: null,
      sub: null,
      unit: "종목",
    },
    {
      label: "오늘 거래",
      value: String(data?.todayTradeCount ?? 0),
      color: null,
      sub: null,
      unit: "건",
    },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {metrics.map((m) => (
        <div key={m.label} className="v-card px-4 py-3.5">
          <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3 mb-1.5">
            {m.label}
          </p>
          <p
            className={[
              "text-xl font-semibold num",
              m.color === "lime"
                ? "text-lime"
                : m.color === "red"
                  ? "text-red"
                  : "text-tx",
            ].join(" ")}
          >
            {m.value}
            {m.unit && (
              <span className="text-xs font-normal text-tx-3 ml-1">{m.unit}</span>
            )}
          </p>
          {m.sub && (
            <p
              className={`text-xs num mt-0.5 ${m.color === "lime" ? "text-lime/70" : "text-red/70"}`}
            >
              {m.sub}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

export default PortfolioSummary;
