import { useParams, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { PriceHeader } from "@/widgets/price-header/PriceHeader";
import { PriceLineChart } from "@/widgets/price-chart/PriceLineChart";
import { StrategyFilterChips } from "@/shared/ui/StrategyFilterChips";
import { useStrategyFilter } from "@/shared/lib/useStrategyFilter";
import { stockApi } from "@/entities/stock/api";
import { tradeApi } from "@/entities/trade/api";
import { aiDecisionApi } from "@/entities/ai-decision/api";
import { portfolioApi } from "@/entities/portfolio/api";
import { apiClient } from "@/shared/api/client";
import { formatKrw, formatQuantity, formatPercent, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel, getStrategyColor, getStrategyColorValue } from "@/shared/lib/strategy-label";

function StatCard({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="ui-card p-4">
      <p className="text-xs text-tx-3 mb-1">{label}</p>
      <p className="num text-sm font-semibold text-tx">{value}</p>
      {sub && <p className="text-[10px] text-tx-3 mt-0.5">{sub}</p>}
    </div>
  );
}

export function Component() {
  const { stockCode } = useParams<{ stockCode: string }>();
  const navigate = useNavigate();
  const { strategies, excluded, toggle, resetAll, strategyTypeParam } = useStrategyFilter();

  const { data: priceData, isLoading } = useQuery({
    queryKey: ["stockPrice", stockCode],
    queryFn: () => stockApi.getPrice(stockCode!).then((r) => r.data),
    enabled: !!stockCode,
    refetchInterval: 30_000,
  });

  const { data: holdingsData } = useQuery({
    queryKey: ["holdings"],
    queryFn: () => portfolioApi.getHoldings().then((r) => r.data),
    enabled: !!stockCode,
  });

  const { data: stockStats } = useQuery({
    queryKey: ["stockStats", stockCode],
    queryFn: () => tradeApi.getStatsByStock(stockCode!).then((r) => r.data),
    enabled: !!stockCode,
  });

  const { data: recentTrades } = useQuery({
    queryKey: ["recentTrades", stockCode],
    queryFn: () => tradeApi.getList({ stockCode: stockCode!, perPage: 10 }).then((r) => r.data),
    enabled: !!stockCode,
  });

  const { data: aiLogs } = useQuery({
    queryKey: ["aiLogs", stockCode, strategyTypeParam],
    queryFn: () => aiDecisionApi.getList({
      stockCode: stockCode!, perPage: 20,
      ...(strategyTypeParam && { strategyType: strategyTypeParam }),
    }).then((r) => r.data),
    enabled: !!stockCode,
  });

  const { data: scanDetailsData } = useQuery({
    queryKey: ["scanDetailsByStock", stockCode, strategyTypeParam],
    queryFn: () => apiClient.get<{ items: Array<{
      id: string; phase: string; detail: string; blockReason: string | null;
      strategyType: string | null; priceAtEvent: number | null; createdAt: string;
      aiDecisionId: string | null;
    }> }>("/scan-details/by-stock", { params: {
      stockCode: stockCode!, limit: 30,
      ...(strategyTypeParam && { strategyType: strategyTypeParam }),
    } }).then((r) => r.data),
    enabled: !!stockCode,
  });

  if (!stockCode) {
    return <EmptyState message="종목코드가 없습니다" />;
  }

  const stockName = priceData?.stockName || "";
  const holding = holdingsData?.items?.find((h) => h.stockCode === stockCode);
  const stats = stockStats?.items?.[0];
  const trades = recentTrades?.items ?? [];
  const decisions = aiLogs?.items ?? [];

  const unrealizedPnl = holding && priceData
    ? (priceData.currentPrice - holding.averageBuyPrice) * holding.quantity
    : 0;
  const unrealizedRate = holding && holding.averageBuyPrice > 0
    ? ((priceData?.currentPrice ?? 0) - holding.averageBuyPrice) / holding.averageBuyPrice * 100
    : 0;

  const today = new Date().toLocaleDateString("ko-KR", { year: "numeric", month: "2-digit", day: "2-digit" });

  return (
    <div className="space-y-4 md:space-y-5">
      {/* header */}
      <div className="animate-in flex items-center gap-3">
        <button
          onClick={() => navigate(-1)}
          className="p-1.5 rounded-lg hover:bg-elevated transition-colors text-tx-3 hover:text-tx"
        >
          <ArrowLeft size={18} />
        </button>
        <div>
          <h1 className="text-lg md:text-xl font-bold flex items-center gap-2">
            {stockName || (isLoading ? <Spinner size="sm" /> : stockCode)}
            <span className="text-sm font-normal text-tx-3 num">{stockCode}</span>
          </h1>
        </div>
      </div>

      {/* real-time price */}
      <PriceHeader stockCode={stockCode} />

      {/* chart */}
      <PriceLineChart stockCode={stockCode} />

      {/* 시세 요약 + 기준일 */}
      {isLoading ? (
        <Spinner size="sm" />
      ) : priceData ? (
        <div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 animate-in delay-3">
            <StatCard label="시가" value={formatKrw(priceData.openPrice)} />
            <StatCard label="고가" value={formatKrw(priceData.highPrice)} />
            <StatCard label="저가" value={formatKrw(priceData.lowPrice)} />
            <StatCard label="거래량" value={formatQuantity(priceData.volume)} />
          </div>
          <p className="text-[11px] text-tx-3 text-right mt-1.5 num">{today} 기준</p>
        </div>
      ) : null}

      {/* 보유 현황 (보유 중일 때만) */}
      {holding && (
        <Card title="보유 현황">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <p className="text-xs text-tx-3 mb-1">보유수량</p>
              <p className="num text-sm font-semibold text-tx">{formatQuantity(holding.quantity)}주</p>
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">평균매수가</p>
              <p className="num text-sm font-semibold text-tx">{formatKrw(holding.averageBuyPrice)}</p>
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">평가손익</p>
              <p className={`num text-sm font-semibold ${unrealizedPnl >= 0 ? "text-red" : "text-blue"}`}>
                {formatSignedKrwWithRate(unrealizedPnl, unrealizedRate)}
              </p>
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">수익률</p>
              <p className={`num text-sm font-semibold ${unrealizedRate >= 0 ? "text-red" : "text-blue"}`}>{formatPercent(unrealizedRate)}</p>
            </div>
          </div>
        </Card>
      )}

      {/* 거래 성과 (거래 이력이 있을 때만) */}
      {stats && stats.totalOrders > 0 && (
        <Card title="거래 성과">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <p className="text-xs text-tx-3 mb-1">총 거래</p>
              <p className="num text-sm font-semibold text-tx">{stats.totalTrades}회 <span className="text-tx-3 font-normal">({stats.totalOrders}건)</span></p>
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">승률</p>
              <p className="num text-sm font-semibold text-tx">{stats.winRate.toFixed(1)}% <span className="text-tx-3 font-normal">{stats.winCount}승 {stats.lossCount}패</span></p>
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">누적손익</p>
              <p className={`num text-sm font-semibold ${stats.totalProfit >= 0 ? "text-red" : "text-blue"}`}>
                {formatSignedKrwWithRate(stats.totalProfit, stats.profitRate)}
              </p>
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">평균 매수/매도가</p>
              <p className="num text-sm font-semibold text-tx">{formatKrw(stats.avgBuyPrice)} / {formatKrw(stats.avgSellPrice)}</p>
            </div>
          </div>
        </Card>
      )}

      {/* 최근 거래 이력 */}
      {trades.length > 0 && (
        <Card title="최근 거래">
          <div className="overflow-x-auto -mx-4 md:mx-0 px-4 md:px-0">
            <table className="w-full text-sm min-w-[600px]">
              <thead>
                <tr className="text-xs text-tx-3 border-b border-border">
                  <th className="text-center py-2 font-medium">일시</th>
                  <th className="text-center py-2 font-medium">전략</th>
                  <th className="text-center py-2 font-medium">구분</th>
                  <th className="text-right py-2 font-medium">수량</th>
                  <th className="text-right py-2 font-medium">가격</th>
                  <th className="text-right py-2 font-medium">금액</th>
                  <th className="text-center py-2 font-medium">상태</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((t) => (
                  <tr key={t.id} className="border-b border-border/50 last:border-0">
                    <td className="py-2 text-center num text-tx-2 text-xs">{formatDateTime(t.executedAt ?? t.createdAt)}</td>
                    <td className="py-2 text-center">
                      {t.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(t.strategyType)}`}>{getStrategyLabel(t.strategyType)}</span>}
                    </td>
                    <td className="py-2 text-center">
                      <Badge variant={t.side === "buy" ? "danger" : "info"}>
                        {t.side === "buy" ? "매수" : "매도"}
                      </Badge>
                    </td>
                    <td className="py-2 text-right num">{formatQuantity(t.quantity)}</td>
                    <td className="py-2 text-right num">{formatKrw(t.price)}</td>
                    <td className="py-2 text-right num">{formatKrw(t.totalAmount)}</td>
                    <td className="py-2 text-center">
                      <Badge variant={t.status === "filled" || t.status === "submitted" ? "success" : t.status === "rejected" ? "danger" : "default"}>
                        {t.status === "filled" ? "체결" : t.status === "submitted" ? "접수" : t.status === "rejected" ? "거부" : t.status}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* 전략 판단 이력 (scan_detail + ai_decision 통합) */}
      {((scanDetailsData?.items?.length ?? 0) > 0 || decisions.length > 0) && (
        <StrategyJudgmentHistory
          scanDetails={scanDetailsData?.items ?? []}
          aiDecisions={decisions}
          strategies={strategies}
          excluded={excluded}
          onToggle={toggle}
          onResetAll={resetAll}
        />
      )}
    </div>
  );
}

// ── 전략 판단 이력 (scan_detail + ai_decision 통합) ────────────
// 모든 전략에서 동일한 파이프라인 라벨 사용
const PHASE_LABEL: Record<string, string> = {
  candidate: "후보 감지", signal: "신호 감지", regime_blocked: "횡보 차단",
  ai_pass: "AI 승인", ai_block: "AI 차단",
  quality_pass: "품질 통과", quality_block: "품질 차단",
  risk_block: "리스크 차단", entry: "체결",
  // ai_decision fallback (scan_detail에 미포함된 경우만 표시)
  ai_buy: "AI 승인", ai_sell: "AI 차단", ai_hold: "AI 보류",
};
const PHASE_VARIANT: Record<string, "success" | "danger" | "warning" | "info" | "default"> = {
  candidate: "default", signal: "info", regime_blocked: "danger",
  ai_pass: "success", ai_block: "warning",
  quality_pass: "success", quality_block: "danger",
  risk_block: "danger", entry: "success",
  ai_buy: "success", ai_sell: "warning", ai_hold: "default",
};

interface UnifiedEntry {
  id: string;
  timestamp: string;
  strategyType: string | null;
  phase: string;
  text: string;
  isBlock: boolean;
  price?: number | null;
  confidence?: number | null;
}

function StrategyJudgmentHistory({ scanDetails, aiDecisions, strategies, excluded, onToggle, onResetAll }: {
  scanDetails: Array<{ id: string; phase: string; strategyType: string | null; createdAt: string; priceAtEvent: number | null; blockReason: string | null; detail: string; aiDecisionId: string | null }>;
  aiDecisions: Array<{ id: string; strategyType: string | null; decision: string; confidence: number | null; responseText: string; decidedAt: string }>;
  strategies: import("@/shared/lib/useStrategyFilter").StrategyFilterItem[];
  excluded: Set<string>;
  onToggle: (key: string) => void;
  onResetAll: () => void;
}) {
  // scan_detail이 이미 참조한 ai_decision ID를 수집 (중복 제거용)
  const linkedAiIds = new Set(scanDetails.map((sd) => sd.aiDecisionId).filter(Boolean));

  // ai_decision → scan_detail ai_pass/ai_block에 confidence 매핑
  const aiConfMap = new Map<string, number>();
  for (const d of aiDecisions) {
    if (d.confidence != null) aiConfMap.set(d.id, d.confidence);
  }

  // 통합 타임라인 (이미 서버 필터 적용됨)
  const entries: UnifiedEntry[] = [
    ...scanDetails.map((sd): UnifiedEntry => ({
      id: `sd-${sd.id}`,
      timestamp: sd.createdAt,
      strategyType: sd.strategyType,
      phase: sd.phase,
      text: sd.blockReason || sd.detail || "",
      isBlock: sd.phase.includes("block"),
      price: sd.priceAtEvent,
      // ai_pass/ai_block에 연결된 ai_decision의 confidence 표시
      confidence: sd.aiDecisionId ? aiConfMap.get(sd.aiDecisionId) ?? null : null,
    })),
    // scan_detail에 이미 포함된 ai_decision은 제외 (중복 방지)
    ...aiDecisions
      .filter((d) => !linkedAiIds.has(d.id))
      .map((d): UnifiedEntry => ({
        id: `ai-${d.id}`,
        timestamp: d.decidedAt,
        strategyType: d.strategyType,
        phase: `ai_${d.decision}`,
        text: d.responseText || "",
        isBlock: d.decision === "sell",
        confidence: d.confidence,
      })),
  ].sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());

  return (
    <Card title="전략 판단 이력">
      <div className="mb-3">
        <StrategyFilterChips strategies={strategies} excluded={excluded} onToggle={onToggle} onResetAll={onResetAll} />
      </div>

      {entries.length === 0 ? (
        <p className="text-xs text-tx-3 text-center py-4">해당 전략의 판단 이력이 없습니다</p>
      ) : (
        <div className="divide-y divide-border">
          {entries.map((e) => {
            const color = e.strategyType ? getStrategyColorValue(e.strategyType) : "#888";
            return (
              <div
                key={e.id}
                className={`py-2.5 ${e.isBlock ? "opacity-60" : ""}`}
                style={{ borderLeftWidth: 2, borderLeftColor: `${color}80`, paddingLeft: 8 }}
              >
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-[11px] num text-tx-4">{formatDateTime(e.timestamp)}</span>
                  {e.strategyType && (
                    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded" style={{ color, backgroundColor: `${color}15` }}>
                      {getStrategyLabel(e.strategyType)}
                    </span>
                  )}
                  <Badge variant={PHASE_VARIANT[e.phase] ?? "default"}>{PHASE_LABEL[e.phase] ?? e.phase}</Badge>
                  {e.confidence != null && (
                    <span className="text-[10px] num text-tx-3">신뢰도 {(e.confidence * 100).toFixed(0)}%</span>
                  )}
                  {e.price != null && (
                    <span className="text-[11px] num text-tx-3 ml-auto">{formatKrw(e.price)}</span>
                  )}
                </div>
                {e.text && (
                  <p className={`text-xs mt-1 line-clamp-2 ${e.isBlock ? "text-red-400" : "text-tx-3"}`}>{e.text}</p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
