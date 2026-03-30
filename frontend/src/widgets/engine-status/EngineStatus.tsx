import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { strategyApi } from "@/entities/strategy/api";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";
import { Play, Square, Activity } from "lucide-react";

interface StatusData {
  isDataCollectorRunning: boolean;
  isTradingEngineRunning: boolean;
  isRealMode: boolean;
  watchedStockCount: number;
}

interface TradingModeData {
  mode: string;
  isReal: boolean;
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

  const { data: modeData } = useQuery({
    queryKey: ["trading-mode"],
    queryFn: () => apiClient.get<TradingModeData>("/systems/trading-mode").then((r) => r.data),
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

  const modeMutation = useMutation({
    mutationFn: (mode: string) => apiClient.post("/systems/trading-mode", { mode }),
    onSuccess: () => {
      // 모드 변경 시 모든 쿼리 캐시 무효화 — 모든 데이터가 모드에 맞게 재조회
      queryClient.invalidateQueries();
    },
  });

  const isRunning = engineStatus?.status === "running";
  const isReal = modeData?.isReal ?? data?.isRealMode ?? false;

  const handleModeSwitch = (targetMode: string) => {
    if (targetMode === "real") {
      const confirmed = window.confirm(
        "⚠️ 실전 모드로 전환하시겠습니까?\n\n" +
        "실제 자금으로 거래가 실행됩니다."
      );
      if (confirmed) modeMutation.mutate("real");
    } else {
      const confirmed = window.confirm(
        "모의투자 모드로 전환하시겠습니까?\n\n" +
        "가상 자금으로 거래가 실행됩니다."
      );
      if (confirmed) modeMutation.mutate("mock");
    }
  };

  const { data: strategyConfigs } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });
  const activeStrategy = strategyConfigs?.find((c) => c.category === "strategy" && c.isActive);
  const strategyLabel = activeStrategy?.displayName ?? "미설정";

  const pills = [
    { label: "전략", value: strategyLabel, variant: "info" as const },
    { label: "데이터 수집", value: data?.isDataCollectorRunning ? "실행 중" : "중지", variant: data?.isDataCollectorRunning ? "live" as const : "default" as const },
    { label: "매매 엔진", value: isRunning ? "실행 중" : "중지", variant: isRunning ? "live" as const : "default" as const },
    { label: "감시 종목", value: `${data?.watchedStockCount ?? 0}개`, variant: "info" as const },
  ];

  return (
    <div className={`ui-card ${isReal ? "!border-red/40" : ""}`}>
      <div className="px-4 md:px-5 py-3 space-y-2.5 md:space-y-0">
        {/* 데스크톱: 한 줄 / 모바일: 첫째 줄 - 타이틀 + 모드 + 버튼 */}
        <div className="flex items-center gap-3">
          {/* 타이틀 */}
          <div className="flex items-center gap-2 shrink-0">
            <Activity size={14} className={isReal ? "text-red" : "text-tx-3"} />
            <span className="text-sm font-semibold text-tx-2">엔진 상태</span>
          </div>

          {/* 구분선 */}
          <div className="hidden md:block w-px h-4 bg-border shrink-0" />

          {/* 모드 전환 세그먼트 버튼 */}
          <div className="flex items-center bg-bg rounded-lg p-0.5 shrink-0">
            <button
              className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${
                !isReal ? "bg-gold text-white" : "text-tx-3 hover:text-tx-2"
              }`}
              onClick={() => handleModeSwitch("mock")}
              disabled={!isReal || modeMutation.isPending}
            >
              모의투자
            </button>
            <button
              className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${
                isReal ? "bg-red text-white" : "text-tx-3 hover:text-tx-2"
              }`}
              onClick={() => handleModeSwitch("real")}
              disabled={isReal || modeMutation.isPending}
            >
              실전투자
            </button>
          </div>

          {/* 구분선 (데스크톱) */}
          <div className="hidden md:block w-px h-4 bg-border shrink-0" />

          {/* 상태 Pills (데스크톱에서만 인라인) */}
          <div className="hidden md:flex items-center gap-2 flex-1">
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

        {/* 모바일: 둘째 줄 - 상태 Pills 가로 배치 */}
        <div className="flex md:hidden items-center gap-2">
          {pills.map((p) => (
            <div key={p.label} className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-bg">
              <span className="text-[11px] text-tx-3">{p.label}</span>
              <Badge variant={p.variant}>{p.value}</Badge>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export default EngineStatus;
