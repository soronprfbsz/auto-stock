import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { strategyApi } from "@/entities/strategy/api/strategyApi";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";
import { Play, Square, Activity } from "lucide-react";
import { initStrategyLabels, getStrategyColorValue } from "@/shared/lib/strategy-label";

interface StatusData {
  isDataCollectorRunning: boolean;
  isTradingEngineRunning: boolean;
  isRealMode: boolean;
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
    onSuccess: () => queryClient.invalidateQueries(),
  });

  const isRunning = engineStatus?.status === "running";
  const isReal = modeData?.isReal ?? data?.isRealMode ?? false;

  const handleModeSwitch = (targetMode: string) => {
    const msg = targetMode === "real"
      ? "실전 모드로 전환하시겠습니까?\n\n실제 자금으로 거래가 실행됩니다."
      : "모의투자 모드로 전환하시겠습니까?\n\n가상 자금으로 거래가 실행됩니다.";
    if (window.confirm(msg)) modeMutation.mutate(targetMode);
  };

  const { data: strategyConfigs } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  // DB에서 가져온 전략 메타데이터로 라벨/색상 초기화
  if (strategyConfigs) initStrategyLabels(strategyConfigs as any);

  const activeStrategies = (strategyConfigs ?? [])
    .filter((c) => c.category === "strategy" && c.isActive)
    .map((c) => {
      const cfg = c.config as Record<string, any>;
      const st = cfg.strategy_type ?? cfg.strategyType ?? "";
      const alloc = cfg.capital_allocation_pct ?? cfg.capitalAllocationPct ?? 0;
      return { name: c.displayName, type: st, alloc: Math.round(Number(alloc) * 100) };
    });

  return (
    <div className={`ui-card ${isReal ? "!border-red/40" : ""}`}>
      <div className="px-4 md:px-5 py-3 space-y-2.5">
        {/* 첫째 줄: 엔진 상태 + 모드 + 서비스 상태 + 버튼 */}
        <div className="flex items-center gap-3 flex-wrap">
          <div className="flex items-center gap-2 shrink-0">
            <Activity size={14} className={isReal ? "text-red" : "text-tx-3"} />
            <span className="text-sm font-semibold text-tx-2">엔진 상태</span>
          </div>

          <div className="hidden md:block w-px h-4 bg-border shrink-0" />

          {/* 모드 전환 */}
          <div className="flex items-center bg-bg rounded-lg p-0.5 shrink-0 w-full sm:w-auto">
            <button
              className={`flex-1 sm:flex-none px-3 py-1 text-xs font-medium rounded-md transition-colors ${!isReal ? "bg-gold text-white" : "text-tx-3 hover:text-tx-2"}`}
              onClick={() => handleModeSwitch("mock")}
              disabled={!isReal || modeMutation.isPending}
            >모의투자</button>
            <button
              className={`flex-1 sm:flex-none px-3 py-1 text-xs font-medium rounded-md transition-colors ${isReal ? "bg-red text-white" : "text-tx-3 hover:text-tx-2"}`}
              onClick={() => handleModeSwitch("real")}
              disabled={isReal || modeMutation.isPending}
            >실전투자</button>
          </div>

          <div className="hidden md:block w-px h-4 bg-border shrink-0" />

          {/* 서비스 상태 (데스크톱) */}
          <div className="hidden md:flex items-center gap-2">
            <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-bg">
              <span className="text-[11px] text-tx-3">데이터 수집</span>
              <Badge variant={data?.isDataCollectorRunning ? "live" : "default"}>{data?.isDataCollectorRunning ? "실행 중" : "중지"}</Badge>
            </div>
            <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-bg">
              <span className="text-[11px] text-tx-3">매매 엔진</span>
              <Badge variant={isRunning ? "live" : "default"}>{isRunning ? "실행 중" : "중지"}</Badge>
            </div>
          </div>

          {/* 시작/중지 버튼 */}
          <div className="flex items-center gap-1.5 shrink-0 sm:ml-auto w-full sm:w-auto">
            <Button size="sm" variant={isRunning ? "secondary" : "primary"} onClick={() => startMutation.mutate()} disabled={startMutation.isPending || isRunning}>
              <Play size={12} />시작
            </Button>
            <Button size="sm" variant="danger" onClick={() => stopMutation.mutate()} disabled={stopMutation.isPending || !isRunning}>
              <Square size={12} />중지
            </Button>
          </div>
        </div>

        {/* 둘째 줄: 활성 전략 목록 */}
        {activeStrategies.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[11px] text-tx-3 shrink-0">활성 전략</span>
            {activeStrategies.map((s) => {
              const color = getStrategyColorValue(s.type);
              return (
                <div key={s.type} className="flex items-center gap-1 px-2 py-1 rounded-md" style={{ backgroundColor: `${color}15` }}>
                  <span className="text-xs font-medium" style={{ color }}>{s.name}</span>
                  <span className="text-[10px] num" style={{ color: `${color}B3` }}>{s.alloc}%</span>
                </div>
              );
            })}
          </div>
        )}

        {/* 모바일: 서비스 상태 */}
        <div className="flex md:hidden flex-col items-stretch gap-2">
          <div className="flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-lg bg-bg">
            <span className="text-[11px] text-tx-3">데이터 수집</span>
            <Badge variant={data?.isDataCollectorRunning ? "live" : "default"}>{data?.isDataCollectorRunning ? "실행 중" : "중지"}</Badge>
          </div>
          <div className="flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-lg bg-bg">
            <span className="text-[11px] text-tx-3">매매 엔진</span>
            <Badge variant={isRunning ? "live" : "default"}>{isRunning ? "실행 중" : "중지"}</Badge>
          </div>
        </div>
      </div>
    </div>
  );
}

export default EngineStatus;
