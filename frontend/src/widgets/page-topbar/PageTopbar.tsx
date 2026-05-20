// frontend/src/widgets/page-topbar/PageTopbar.tsx
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, PanelLeftClose, PanelLeftOpen, Play, Square } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { apiClient } from "@/shared/api/client";
import { EnginePill } from "@/shared/ui/EnginePill";
import { useSidebarStore } from "@/shared/store/sidebarStore";

interface StatusData {
  isDataCollectorRunning: boolean;
  isTradingEngineRunning: boolean;
  isRealMode: boolean;
}

interface TradingModeData {
  mode: string;
  isReal: boolean;
}

interface MarketIndex {
  code: string;
  name: string;
  value: number;
  change: number;
  changeRate: number;
}

interface MarketIndices {
  kospi: MarketIndex;
  kosdaq: MarketIndex;
}

const ROUTE_LABELS: Record<string, string> = {
  "/holdings": "보유 종목",
  "/trades": "매매 이력",
  "/analysis": "분석",
  "/strategy": "전략 설정",
  "/stocks": "종목 검색",
};

function Breadcrumb() {
  const { pathname } = useLocation();
  const crumbs: { label: string; to?: string }[] = [{ label: "홈", to: "/" }];

  const stockMatch = pathname.match(/^\/stocks\/([^/]+)/);
  if (stockMatch) {
    crumbs.push({ label: "종목 검색", to: "/stocks" });
    crumbs.push({ label: stockMatch[1] });
  } else if (pathname !== "/") {
    const label = ROUTE_LABELS[pathname];
    if (label) crumbs.push({ label });
  }

  return (
    <nav aria-label="breadcrumb" className="flex items-center gap-1.5 text-[13px]">
      {crumbs.map((c, i) => {
        const isLast = i === crumbs.length - 1;
        return (
          <span key={i} className="flex items-center gap-1.5">
            {i > 0 && <ChevronRight size={12} className="text-text-3" aria-hidden />}
            {c.to && !isLast ? (
              <Link to={c.to} className="text-text-3 hover:text-text transition-colors">
                {c.label}
              </Link>
            ) : (
              <span className={isLast ? "text-text font-semibold" : "text-text-3"}>{c.label}</span>
            )}
          </span>
        );
      })}
    </nav>
  );
}

function IndexBadge({ name, value, rate }: { name: string; value: number; rate: number }) {
  const positive = rate >= 0;
  return (
    <div className="flex items-center gap-1.5">
      <span className="text-text-3 font-semibold">{name}</span>
      <span className="num font-bold text-text">{value.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
      <span className={`num ${positive ? "text-up" : "text-down"}`}>
        {positive ? "▲" : "▼"} {Math.abs(rate).toFixed(2)}%
      </span>
    </div>
  );
}

export function PageTopbar() {
  const qc = useQueryClient();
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

  const { data: indices } = useQuery({
    queryKey: ["marketIndices"],
    queryFn: () => apiClient.get<MarketIndices>("/systems/market-indices").then((r) => r.data),
    refetchInterval: 30_000,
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

  const onClickEngine = () => {
    const msg = engineRunning
      ? "매매 엔진을 중지하시겠습니까?\n\n실행 중인 전략의 신규 진입이 멈춥니다."
      : `매매 엔진을 시작하시겠습니까?\n\n${isReal ? "실전투자" : "모의투자"} 모드로 주문이 발생할 수 있습니다.`;
    if (!window.confirm(msg)) return;
    if (engineRunning) stopMutation.mutate();
    else startMutation.mutate();
  };

  return (
    <header className="sticky top-0 z-20 h-16 flex items-center justify-center md:justify-between gap-4 bg-surface border-b border-line px-4 md:pl-4 md:pr-9">
      <div className="hidden md:flex items-center gap-4">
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
        <Breadcrumb />
      </div>

      <div className="flex items-center gap-4">
        {indices && (
          <div className="flex items-center gap-3 md:gap-4 text-[11px]">
            <IndexBadge name={indices.kospi.name} value={indices.kospi.value} rate={indices.kospi.changeRate} />
            <IndexBadge name={indices.kosdaq.name} value={indices.kosdaq.value} rate={indices.kosdaq.changeRate} />
          </div>
        )}
        <div className="hidden md:flex flex-col items-stretch justify-center gap-1 py-1">
          <EnginePill label="데이터 수집" active={collectorActive} />
          <EnginePill label="매매 엔진" active={engineRunning} />
        </div>
        <button
          onClick={() => onClickMode(isReal ? "mock" : "real")}
          disabled={modeMutation.isPending}
          aria-label="투자 모드 전환"
          title={`현재: ${isReal ? "실전투자" : "모의투자"} — 클릭하여 전환`}
          className={`hidden md:block px-3.5 py-1.5 text-[12px] font-semibold rounded-[7px] transition-colors ${
            isReal
              ? "bg-negative text-white"
              : "bg-surface-2 text-text hover:bg-chip"
          }`}
        >
          {isReal ? "실전투자" : "모의투자"}
        </button>

        <button
          onClick={onClickEngine}
          disabled={startMutation.isPending || stopMutation.isPending}
          aria-label={engineRunning ? "매매 엔진 중지" : "매매 엔진 시작"}
          title={`현재: ${engineRunning ? "실행 중" : "중지됨"} — 클릭하여 ${engineRunning ? "중지" : "시작"}`}
          className={`hidden md:inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-[7px] text-[12px] font-semibold disabled:opacity-50 transition-colors ${
            engineRunning
              ? "border border-line-strong text-text hover:bg-surface-2"
              : "bg-brand"
          }`}
          style={engineRunning ? undefined : { color: "var(--color-brand-ink)" }}
        >
          {engineRunning ? <Square size={12} aria-hidden /> : <Play size={12} aria-hidden />}
          {engineRunning ? "중지" : "시작"}
        </button>
      </div>
    </header>
  );
}
