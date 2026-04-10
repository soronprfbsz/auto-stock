import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowLeft, ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import { PipelineTimeline, type PipelineEntry } from "@/widgets/pipeline-timeline";
import dayjs from "dayjs";

// ── Phase 설정 (종목 목록용) ──
const PHASE_CONFIG: Record<string, { label: string; variant: "success" | "danger" | "warning" | "info" | "default" }> = {
  candidate: { label: "후보 감지", variant: "default" },
  regime_blocked: { label: "횡보 차단", variant: "danger" },
  signal: { label: "신호 감지", variant: "info" },
  ai_block: { label: "AI 차단", variant: "warning" },
  ai_pass: { label: "AI 승인", variant: "success" },
  quality_block: { label: "품질 차단", variant: "danger" },
  quality_pass: { label: "품질 통과", variant: "success" },
  risk_block: { label: "리스크 차단", variant: "danger" },
  max_holdings_block: { label: "보유한도 차단", variant: "danger" },
  already_holding: { label: "이미 보유", variant: "default" },
  price_block: { label: "가격조회 차단", variant: "danger" },
  order_failed: { label: "주문 실패", variant: "danger" },
  entry: { label: "진입", variant: "success" },
};

// ── 종목 목록 빌더 ──
interface StockSummary {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  latestPhase: string;
  count: number;
}

function buildStockList(items: PipelineEntry[]): StockSummary[] {
  const map = new Map<string, PipelineEntry[]>();
  for (const item of items) {
    if (!map.has(item.stockCode)) map.set(item.stockCode, []);
    map.get(item.stockCode)!.push(item);
  }

  return Array.from(map.entries())
    .map(([stockCode, details]) => {
      const latest = details.reduce((a, b) => (new Date(a.createdAt) > new Date(b.createdAt) ? a : b));
      return {
        stockCode,
        stockName: details.find((d) => d.stockName)?.stockName ?? stockCode,
        strategyType: latest.strategyType,
        latestPhase: latest.phase,
        count: details.length,
      };
    })
    .sort((a, b) => {
      const orderMap: Record<string, number> = {
        entry: 7,
        order_failed: 6,
        max_holdings_block: 6,
        risk_block: 6,
        quality_pass: 6,
        quality_block: 5,
        already_holding: 5,
        price_block: 5,
        ai_pass: 4,
        ai_block: 3,
        signal: 2,
        regime_blocked: 1,
        candidate: 0,
      };
      return (orderMap[b.latestPhase] ?? 0) - (orderMap[a.latestPhase] ?? 0);
    });
}

// ── 메인 컴포넌트 ──
export function ScanDetailContent({ scanLogId, summary, onBack }: { scanLogId: string; summary?: string; onBack: () => void }) {
  const [selectedStock, setSelectedStock] = useState<{ code: string; name: string } | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["scan-details", scanLogId],
    queryFn: () => apiClient.get<{ items: PipelineEntry[] }>("/scan-details", { params: { scanLogId } }).then((r) => r.data),
  });

  const items = data?.items ?? [];
  const stocks = buildStockList(items);
  const strategyType = stocks[0]?.strategyType ?? null;
  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;

  if (isLoading) return <Spinner />;

  if (selectedStock) {
    return (
      <StockPipelineView
        stockCode={selectedStock.code}
        stockName={selectedStock.name}
        strategyType={strategyType}
        onBack={() => setSelectedStock(null)}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-tx-3 hover:text-tx-2 transition-colors shrink-0">
          <ArrowLeft size={14} />돌아가기
        </button>
        <div className="flex items-center gap-2 min-w-0">
          {strategyType && (
            <span className="text-xs font-semibold px-2 py-0.5 rounded shrink-0" style={{ color: strategyColor, backgroundColor: `${strategyColor}15` }}>
              {getStrategyLabel(strategyType)}
            </span>
          )}
          {summary && <span className="text-xs text-tx-3 truncate">{summary}</span>}
        </div>
      </div>

      {!stocks.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="상세 기록이 없습니다" /></div>
      ) : (
        <div className="space-y-1">
          {stocks.map((s) => {
            const sColor = s.strategyType ? getStrategyColorValue(s.strategyType) : undefined;
            const phaseInfo = PHASE_CONFIG[s.latestPhase] ?? { label: s.latestPhase, variant: "default" as const };
            return (
              <button
                key={s.stockCode}
                onClick={() => setSelectedStock({ code: s.stockCode, name: s.stockName })}
                className="ui-card w-full text-left px-4 py-3 flex items-center justify-between hover:bg-elevated/50 transition-colors"
                style={sColor ? { borderLeftWidth: 2, borderLeftColor: `${sColor}60` } : undefined}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span className="font-semibold text-sm">{s.stockName || s.stockCode}</span>
                  <span className="text-tx-3 text-xs num">{s.stockCode}</span>
                  <span className="text-tx-4 text-[10px]">{s.count}건</span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                  <ChevronRight size={14} className="text-tx-4" />
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ── 종목 파이프라인 뷰 (2단계) — 공통 PipelineTimeline 사용 ──
function StockPipelineView({ stockCode, stockName, strategyType, onBack }: {
  stockCode: string; stockName: string; strategyType: string | null; onBack: () => void;
}) {
  const today = dayjs().format("YYYY-MM-DD");
  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;

  const { data, isLoading } = useQuery({
    queryKey: ["scan-details-by-stock", stockCode, strategyType, today],
    queryFn: () =>
      apiClient.get<{ items: PipelineEntry[] }>("/scan-details/by-stock", {
        params: {
          stockCode,
          ...(strategyType && { strategyType }),
          from: `${today}T00:00:00+09:00`,
          to: `${today}T23:59:59.999+09:00`,
          perPage: 200,
        },
      }).then((r) => r.data),
  });

  const items = data?.items ?? [];

  if (isLoading) return <Spinner />;

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-tx-3 hover:text-tx-2 transition-colors shrink-0">
          <ArrowLeft size={14} />종목 목록
        </button>
        <div className="flex items-center gap-2 min-w-0">
          <Link to={`/stocks/${stockCode}`} className="font-semibold text-sm hover:text-gold transition-colors">{stockName}</Link>
          <span className="text-tx-3 text-xs num">{stockCode}</span>
          {strategyType && (
            <span className="text-xs font-semibold px-2 py-0.5 rounded shrink-0" style={{ color: strategyColor, backgroundColor: `${strategyColor}15` }}>
              {getStrategyLabel(strategyType)}
            </span>
          )}
        </div>
      </div>

      {!items.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="당일 파이프라인 기록이 없습니다" /></div>
      ) : (
        <PipelineTimeline items={items} pipelinesPerPage={8} strategyColor={strategyColor} />
      )}
    </div>
  );
}
