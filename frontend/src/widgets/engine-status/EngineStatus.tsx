import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";

interface StatusData {
  isDataCollectorRunning: boolean;
  isTradingEngineRunning: boolean;
  isRealMode: boolean;
  watchedStockCount: number;
}

export function EngineStatus() {
  const queryClient = useQueryClient();

  const { data } = useQuery({
    queryKey: ["dashboard", "status"],
    queryFn: async () => {
      const { data } = await apiClient.get<StatusData>("/dashboards/status");
      return data;
    },
    refetchInterval: 10_000,
  });

  const { data: engineStatus } = useQuery({
    queryKey: ["engine", "status"],
    queryFn: async () => {
      const { data } = await apiClient.get<{ status: string }>("/systems/engine/status");
      return data;
    },
    refetchInterval: 5_000,
  });

  const startMutation = useMutation({
    mutationFn: () => apiClient.post("/systems/engine/start"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["engine", "status"] }),
  });

  const stopMutation = useMutation({
    mutationFn: () => apiClient.post("/systems/engine/stop"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["engine", "status"] }),
  });

  const isRunning = engineStatus?.status === "running";

  const rows = [
    { label: "거래 모드", value: data?.isRealMode ? "실전" : "모의", variant: data?.isRealMode ? "danger" as const : "info" as const },
    { label: "데이터 수집", value: data?.isDataCollectorRunning ? "실행 중" : "중지", variant: data?.isDataCollectorRunning ? "live" as const : "default" as const },
    { label: "매매 엔진", value: isRunning ? "실행 중" : "중지", variant: isRunning ? "live" as const : "default" as const },
    { label: "감시 종목", value: `${data?.watchedStockCount ?? 0}개`, variant: "info" as const },
  ];

  return (
    <Card
      title="엔진 상태"
      action={
        <div className="flex gap-1.5">
          <Button size="sm" variant={isRunning ? "secondary" : "primary"} onClick={() => startMutation.mutate()} disabled={startMutation.isPending || isRunning}>
            시작
          </Button>
          <Button size="sm" variant="danger" onClick={() => stopMutation.mutate()} disabled={stopMutation.isPending || !isRunning}>
            중지
          </Button>
        </div>
      }
    >
      <div className="grid grid-cols-2 gap-1.5 md:gap-2">
        {rows.map((r) => (
          <div key={r.label} className="flex items-center justify-between py-2 px-3 rounded-lg bg-bg">
            <span className="text-xs text-tx-3">{r.label}</span>
            <Badge variant={r.variant}>{r.value}</Badge>
          </div>
        ))}
      </div>
    </Card>
  );
}

export default EngineStatus;
