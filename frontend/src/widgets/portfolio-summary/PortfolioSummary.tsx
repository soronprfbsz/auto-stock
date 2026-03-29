import { useQuery } from "@tanstack/react-query";
import Spinner from "@/shared/ui/Spinner";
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
  const { data, isLoading } = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: () => apiClient.get<DashboardSummary>("/dashboards/summary").then((r) => r.data),
    refetchInterval: 30000,
  });

  if (isLoading) {
    return (
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="glass-card p-4 flex items-center justify-center h-20">
            <Spinner />
          </div>
        ))}
      </div>
    );
  }

  const isProfit = (data?.totalProfitLoss ?? 0) >= 0;

  const items = [
    {
      label: "총 자산",
      value: formatKrw(data?.totalAsset ?? 0),
      mono: true,
      color: null as "profit" | "loss" | null,
      sub: null as string | null,
      unit: null as string | null,
    },
    {
      label: "평가 손익",
      value: formatKrw(data?.totalProfitLoss ?? 0),
      mono: true,
      color: isProfit ? ("profit" as const) : ("loss" as const),
      sub: formatPercent(data?.profitRate ?? 0),
      unit: null,
    },
    {
      label: "보유 종목",
      value: `${data?.holdingCount ?? 0}`,
      mono: false,
      color: null,
      sub: null,
      unit: "종목",
    },
    {
      label: "오늘 거래",
      value: `${data?.todayTradeCount ?? 0}`,
      mono: false,
      color: null,
      sub: null,
      unit: "건",
    },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {items.map((item, i) => (
        <div
          key={item.label}
          className={`glass-card p-4 stagger-${i + 1} animate-fade-in-up`}
        >
          <p className="text-xs text-text-muted uppercase tracking-wider mb-2">{item.label}</p>
          <p
            className={[
              "text-xl font-bold",
              item.mono ? "font-mono" : "",
              item.color === "profit"
                ? "text-profit"
                : item.color === "loss"
                  ? "text-loss"
                  : "text-text-primary",
            ].join(" ")}
          >
            {item.value}
            {item.unit && (
              <span className="text-sm font-normal text-text-muted ml-1">{item.unit}</span>
            )}
          </p>
          {item.sub && (
            <p
              className={`text-xs font-mono mt-1 ${item.color === "profit" ? "text-profit" : "text-loss"}`}
            >
              {item.sub}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

export default PortfolioSummary;
