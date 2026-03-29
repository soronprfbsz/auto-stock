import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";
import { Play, Square, Activity } from "lucide-react";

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

  const pills = [
    { label: "거래 모드", value: data?.isRealMode ? "실전" : "모의", variant: data?.isRealMode ? "danger" as const : "info" as const },
    { label: "데이터 수집", value: data?.isDataCollectorRunning ? "실행 중" : "중지", variant: data?.isDataCollectorRunning ? "live" as const : "default" as const },
    { label: "매매 엔진", value: isRunning ? "실행 중" : "중지", variant: isRunning ? "live" as const : "default" as const },
    { label: "감시 종목", value: `${data?.watchedStockCount ?? 0}개`, variant: "info" as const },
  ];

  return (
    <div className="ui-card">
      <div className="flex items-center gap-3 px-4 md:px-5 py-3 flex-wrap md:flex-nowrap">
        {/* 타이틀 */}
        <div className="flex items-center gap-2 shrink-0">
          <Activity size={14} className="text-tx-3" />
          <span className="text-sm font-semibold text-tx-2">엔진 상태</span>
        </div>

        {/* 구분선 */}
        <div className="hidden md:block w-px h-4 bg-border shrink-0" />

        {/* 상태 Pills */}
        <div className="flex items-center gap-2 flex-1 flex-wrap">
          {pills.map((p) => (
            <div key={p.label} className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-bg">
              <span className="text-[11px] text-tx-3">{p.label}</span>
              <Badge variant={p.variant}>{p.value}</Badge>
            </div>
          ))}
        </div>

        {/* 시작/중지 버튼 */}
        <div className="flex items-center gap-1.5 shrink-0 ml-auto md:ml-0">
          <Button
            size="sm"
            variant={isRunning ? "secondary" : "primary"}
            onClick={() => startMutation.mutate()}
            disabled={startMutation.isPending || isRunning}
          >
            <Play size={12} />
            시작
          </Button>
          <Button
            size="sm"
            variant="danger"
            onClick={() => stopMutation.mutate()}
            disabled={stopMutation.isPending || !isRunning}
          >
            <Square size={12} />
            중지
          </Button>
        </div>
      </div>
    </div>
  );
}

export default EngineStatus;
