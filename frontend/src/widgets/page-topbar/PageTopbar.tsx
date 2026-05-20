// frontend/src/widgets/page-topbar/PageTopbar.tsx
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { PanelLeftClose, PanelLeftOpen, Play, Square } from "lucide-react";
import { useLocation } from "react-router-dom";
import { apiClient } from "@/shared/api/client";
import { EnginePill } from "@/shared/ui/EnginePill";
import { useSidebarStore } from "@/shared/store/sidebarStore";
import { resolvePageMeta } from "./routeMeta";

interface StatusData {
  isDataCollectorRunning: boolean;
  isTradingEngineRunning: boolean;
  isRealMode: boolean;
}

interface TradingModeData {
  mode: string;
  isReal: boolean;
}

export function PageTopbar() {
  const qc = useQueryClient();
  const { pathname } = useLocation();
  const meta = resolvePageMeta(pathname);
  const sidebarCollapsed = useSidebarStore((s) => s.collapsed);
  const toggleSidebar = useSidebarStore((s) => s.toggle);

  const { data: status } = useQuery({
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
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engine", "status"] }),
  });

  const stopMutation = useMutation({
    mutationFn: () => apiClient.post("/systems/engine/stop"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engine", "status"] }),
  });

  const modeMutation = useMutation({
    mutationFn: (mode: string) => apiClient.post("/systems/trading-mode", { mode }),
    onSuccess: () => qc.invalidateQueries(),
  });

  const engineRunning = engineStatus?.status === "running";
  const isReal = modeData?.isReal ?? status?.isRealMode ?? false;
  const collectorActive = status?.isDataCollectorRunning ?? false;

  const onClickMode = (target: "mock" | "real") => {
    const current = isReal ? "real" : "mock";
    if (current === target) return;
    const msg =
      target === "real"
        ? "실전 모드로 전환하시겠습니까?\n\n실제 자금으로 거래가 실행됩니다."
        : "모의투자 모드로 전환하시겠습니까?\n\n가상 자금으로 거래가 실행됩니다.";
    if (!window.confirm(msg)) return;
    modeMutation.mutate(target);
  };

  return (
    <header className="sticky top-0 z-20 h-16 flex items-center justify-between gap-4 bg-surface border-b border-line pl-4 pr-9">
      {/* 좌측: 사이드바 토글 + 페이지 제목/서브타이틀 + 엔진 상태 알약 */}
      <div className="flex items-center gap-4">
        <button
          onClick={toggleSidebar}
          aria-label={sidebarCollapsed ? "사이드바 펼치기" : "사이드바 접기"}
          className="w-9 h-9 flex items-center justify-center rounded-lg text-text-3 hover:text-text hover:bg-surface-2 transition-colors"
        >
          {sidebarCollapsed ? (
            <PanelLeftOpen size={18} aria-hidden />
          ) : (
            <PanelLeftClose size={18} aria-hidden />
          )}
        </button>
        <div className="flex flex-col gap-px">
          <h1 className="font-display font-black text-[22px] leading-[1.1] tracking-[-0.02em]">
            {meta.title}
          </h1>
          <span className="text-[11px] text-text-3">{meta.subtitle}</span>
        </div>
        <div className="flex items-center gap-1.5">
          <EnginePill label="데이터 수집" active={collectorActive} />
          <EnginePill label="매매 엔진" active={engineRunning} />
        </div>
      </div>

      {/* 우측: 모드 전환 + 시작/중지 버튼 */}
      <div className="flex items-center gap-2">
        <div
          className="inline-flex items-center bg-surface-2 rounded-[10px] p-[3px]"
          role="radiogroup"
          aria-label="투자 모드"
        >
          <button
            role="radio"
            aria-checked={!isReal}
            onClick={() => onClickMode("mock")}
            disabled={modeMutation.isPending}
            className={`px-3.5 py-1.5 text-[12px] font-semibold rounded-[7px] transition-colors ${
              !isReal
                ? "bg-surface text-text shadow-[0_1px_2px_rgba(14,15,12,0.06)]"
                : "text-text-3 hover:text-text-2"
            }`}
          >
            모의투자
          </button>
          <button
            role="radio"
            aria-checked={isReal}
            onClick={() => onClickMode("real")}
            disabled={modeMutation.isPending}
            className={`px-3.5 py-1.5 text-[12px] font-semibold rounded-[7px] transition-colors ${
              isReal ? "bg-negative text-white" : "text-text-3 hover:text-text-2"
            }`}
          >
            실전투자
          </button>
        </div>

        <button
          onClick={() => startMutation.mutate()}
          disabled={startMutation.isPending || engineRunning}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[10px] bg-brand text-[13px] font-semibold disabled:opacity-50 transition-opacity"
          style={{ color: "var(--color-brand-ink)" }}
        >
          <Play size={12} aria-hidden />
          시작
        </button>

        <button
          onClick={() => stopMutation.mutate()}
          disabled={stopMutation.isPending || !engineRunning}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[10px] border border-line-strong text-text text-[13px] font-semibold disabled:opacity-50 transition-opacity"
        >
          <Square size={12} aria-hidden />
          중지
        </button>
      </div>
    </header>
  );
}
