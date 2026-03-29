import { useQuery } from "@tanstack/react-query";
import Badge from "@/shared/ui/Badge";
import Card from "@/shared/ui/Card";
import { apiClient } from "@/shared/api/client";

interface StatusData {
  isDataCollectorRunning: boolean;
  isTradingEngineRunning: boolean;
  isRealMode: boolean;
  watchedStockCount: number;
}

export function EngineStatus() {
  const { data } = useQuery({
    queryKey: ["dashboard", "status"],
    queryFn: () => apiClient.get<StatusData>("/dashboards/status").then((r) => r.data),
    refetchInterval: 10000,
  });

  const statuses = [
    {
      label: "거래 모드",
      badge: data?.isRealMode ? "실전" : "모의",
      variant: data?.isRealMode ? ("danger" as const) : ("info" as const),
    },
    {
      label: "데이터 수집기",
      badge: data?.isDataCollectorRunning ? "실행 중" : "중지",
      variant: data?.isDataCollectorRunning ? ("live" as const) : ("default" as const),
    },
    {
      label: "매매 엔진",
      badge: data?.isTradingEngineRunning ? "실행 중" : "중지",
      variant: data?.isTradingEngineRunning ? ("live" as const) : ("default" as const),
    },
    {
      label: "감시 종목",
      badge: `${data?.watchedStockCount ?? 0}개`,
      variant: "info" as const,
    },
  ];

  return (
    <Card title="엔진 상태">
      <div className="grid grid-cols-2 gap-3">
        {statuses.map((s) => (
          <div
            key={s.label}
            className="flex items-center justify-between py-2 px-3 rounded-lg bg-midnight/50"
          >
            <span className="text-xs text-text-muted">{s.label}</span>
            <Badge variant={s.variant}>{s.badge}</Badge>
          </div>
        ))}
      </div>
    </Card>
  );
}

export default EngineStatus;
