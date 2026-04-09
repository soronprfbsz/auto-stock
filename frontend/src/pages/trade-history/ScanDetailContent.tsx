import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowLeft, ChevronDown, ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { formatKrw } from "@/shared/lib/format-number";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import dayjs from "dayjs";

// ── 타입 ──
interface ScanDetail {
  id: string;
  scanLogId: string;
  stockCode: string;
  stockName: string;
  phase: string;
  signals: string[] | null;
  blockReason: string | null;
  score: number | null;
  detail: string;
  aiDecisionId: string | null;
  priceAtEvent: number | null;
  priceAfter5m: number | null;
  priceAfter10m: number | null;
  context: Record<string, unknown> | null;
  strategyType: string | null;
  createdAt: string;
}

// ── 상수 ──
const PHASE_CONFIG: Record<string, { label: string; variant: "success" | "danger" | "warning" | "info" | "default"; order: number }> = {
  candidate: { label: "후보 감지", variant: "default", order: 0 },
  regime_blocked: { label: "횡보 차단", variant: "danger", order: 1 },
  signal: { label: "신호 감지", variant: "info", order: 2 },
  ai_block: { label: "AI 차단", variant: "warning", order: 3 },
  ai_pass: { label: "AI 승인", variant: "success", order: 3 },
  quality_block: { label: "품질 차단", variant: "danger", order: 4 },
  quality_pass: { label: "품질 통과", variant: "success", order: 4 },
  risk_block: { label: "리스크 차단", variant: "danger", order: 5 },
  entry: { label: "진입", variant: "success", order: 6 },
};

const TERMINAL_PHASES = new Set(["ai_block", "quality_block", "risk_block", "regime_blocked", "quality_pass", "entry"]);
const PIPELINES_PER_PAGE = 8;

// ── 파이프라인 그룹핑 ──
interface Pipeline {
  id: string;
  startTime: string;
  endTime: string;
  startPhase: string;
  endPhase: string;
  steps: ScanDetail[];
  isBlocked: boolean;
}

/** scan_detail 목록을 파이프라인 단위로 그룹핑.
 *  candidate/signal로 시작하여 terminal phase(block/pass)로 끝나는 묶음.
 *  같은 scan_log_id + 5초 이내 시간차를 하나의 파이프라인으로 간주. */
function groupIntoPipelines(items: ScanDetail[]): Pipeline[] {
  // 시간순 정렬 (오래된 것 먼저)
  const sorted = [...items].sort((a, b) => new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime());

  const pipelines: Pipeline[] = [];
  let current: ScanDetail[] = [];

  for (const item of sorted) {
    if (current.length === 0) {
      current.push(item);
      continue;
    }

    const lastTime = new Date(current[current.length - 1].createdAt).getTime();
    const thisTime = new Date(item.createdAt).getTime();
    const lastPhase = current[current.length - 1].phase;
    const sameGroup = thisTime - lastTime < 5000 && item.scanLogId === current[0].scanLogId;
    const lastWasTerminal = TERMINAL_PHASES.has(lastPhase);

    if (sameGroup && !lastWasTerminal) {
      current.push(item);
    } else {
      pipelines.push(buildPipeline(current));
      current = [item];
    }
  }
  if (current.length > 0) pipelines.push(buildPipeline(current));

  // 최신 파이프라인이 위
  return pipelines.reverse();
}

function buildPipeline(steps: ScanDetail[]): Pipeline {
  // 파이프라인 내부는 phase order ASC (candidate→signal→ai→quality)
  steps.sort((a, b) => (PHASE_CONFIG[a.phase]?.order ?? 99) - (PHASE_CONFIG[b.phase]?.order ?? 99));
  const endPhase = steps[steps.length - 1].phase;
  return {
    id: steps[0].id,
    startTime: steps[0].createdAt,
    endTime: steps[steps.length - 1].createdAt,
    startPhase: steps[0].phase,
    endPhase,
    steps,
    isBlocked: endPhase.includes("block"),
  };
}

// ── 종목 목록 (1단계) ──
interface StockSummary {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  latestPhase: string;
  count: number;
}

function buildStockList(items: ScanDetail[]): StockSummary[] {
  const map = new Map<string, ScanDetail[]>();
  for (const item of items) {
    if (!map.has(item.stockCode)) map.set(item.stockCode, []);
    map.get(item.stockCode)!.push(item);
  }

  const list: StockSummary[] = [];
  for (const [stockCode, details] of map) {
    const latest = details.reduce((a, b) => new Date(a.createdAt) > new Date(b.createdAt) ? a : b);
    list.push({
      stockCode,
      stockName: details.find((d) => d.stockName)?.stockName ?? stockCode,
      strategyType: latest.strategyType,
      latestPhase: latest.phase,
      count: details.length,
    });
  }

  // 최신 활동 종목이 위
  return list.sort((a, b) => {
    const oa = PHASE_CONFIG[a.latestPhase]?.order ?? 99;
    const ob = PHASE_CONFIG[b.latestPhase]?.order ?? 99;
    return ob - oa;
  });
}

// ── 메인 컴포넌트 ──
export function ScanDetailContent({ scanLogId, summary, onBack }: { scanLogId: string; summary?: string; onBack: () => void }) {
  const [selectedStock, setSelectedStock] = useState<{ code: string; name: string } | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["scan-details", scanLogId],
    queryFn: () => apiClient.get<{ items: ScanDetail[] }>("/scan-details", { params: { scanLogId } }).then((r) => r.data),
  });

  const items = data?.items ?? [];
  const stocks = buildStockList(items);
  const strategyType = stocks[0]?.strategyType ?? null;
  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;

  if (isLoading) return <Spinner />;

  // 2단계: 종목 선택됨 → 파이프라인 뷰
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

  // 1단계: 종목 목록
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

// ── 종목 파이프라인 뷰 (2단계) ──
function StockPipelineView({ stockCode, stockName, strategyType, onBack }: {
  stockCode: string; stockName: string; strategyType: string | null; onBack: () => void;
}) {
  const [page, setPage] = useState(1);
  const today = dayjs().format("YYYY-MM-DD");

  // 당일 전체 로그 조회 (큰 perPage로 가져와서 프론트에서 파이프라인 그룹핑)
  const { data, isLoading } = useQuery({
    queryKey: ["scan-details-by-stock", stockCode, strategyType, today],
    queryFn: () =>
      apiClient.get<{ items: ScanDetail[]; pagination: { totalCount: number } }>("/scan-details/by-stock", {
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
  const pipelines = groupIntoPipelines(items);
  const totalPages = Math.ceil(pipelines.length / PIPELINES_PER_PAGE);
  const pagePipelines = pipelines.slice((page - 1) * PIPELINES_PER_PAGE, page * PIPELINES_PER_PAGE);

  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;
  const totalCount = data?.pagination?.totalCount ?? items.length;

  if (isLoading) return <Spinner />;

  return (
    <div className="space-y-4">
      {/* 헤더 */}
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

      {/* 요약 */}
      <div className="flex items-center gap-4 text-xs text-tx-3">
        <span>파이프라인 <span className="num text-tx-2 font-medium">{pipelines.length}</span>건</span>
        <span>총 로그 <span className="num text-tx-2 font-medium">{totalCount}</span>건</span>
        <span>{today}</span>
      </div>

      {!pipelines.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="당일 파이프라인 기록이 없습니다" /></div>
      ) : (
        <>
          <div className="space-y-2">
            {pagePipelines.map((pl) => (
              <PipelineCard key={pl.id} pipeline={pl} strategyColor={strategyColor} />
            ))}
          </div>

          {/* 페이징 */}
          {totalPages > 1 && (
            <div className="flex items-center justify-center gap-4 text-xs text-tx-3 pt-2">
              <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="px-2 py-1 hover:text-tx transition-colors disabled:opacity-30">이전</button>
              <span className="num text-tx-2">{page} / {totalPages}</span>
              <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="px-2 py-1 hover:text-tx transition-colors disabled:opacity-30">다음</button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

// ── 파이프라인 카드 ──
function PipelineCard({ pipeline, strategyColor }: { pipeline: Pipeline; strategyColor?: string }) {
  const [expanded, setExpanded] = useState(true);
  const startTime = dayjs(pipeline.startTime).format("HH:mm:ss");
  const endTime = dayjs(pipeline.endTime).format("HH:mm:ss");
  const endInfo = PHASE_CONFIG[pipeline.endPhase] ?? { label: pipeline.endPhase, variant: "default" as const };
  const stepCount = pipeline.steps.length;

  // 파이프라인 진행도 바
  const maxOrder = Math.max(...pipeline.steps.map((s) => PHASE_CONFIG[s.phase]?.order ?? 0));
  const progressPct = Math.min(100, (maxOrder / 5) * 100);

  return (
    <div
      className={`ui-card overflow-hidden ${pipeline.isBlocked ? "opacity-75" : ""}`}
      style={strategyColor ? { borderLeftWidth: 2, borderLeftColor: `${strategyColor}60` } : undefined}
    >
      {/* 파이프라인 헤더 — 클릭으로 접기/펼치기 */}
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full px-4 py-3 flex items-center justify-between hover:bg-elevated/30 transition-colors"
      >
        <div className="flex items-center gap-2 text-xs">
          {expanded ? <ChevronDown size={13} className="text-tx-4" /> : <ChevronRight size={13} className="text-tx-4" />}
          <span className="num text-tx-3">{startTime}</span>
          {startTime !== endTime && (
            <>
              <span className="text-tx-4">→</span>
              <span className="num text-tx-3">{endTime}</span>
            </>
          )}
          <Badge variant={endInfo.variant}>{endInfo.label}</Badge>
          <span className="text-tx-4">{stepCount}단계</span>
        </div>
        <div className="flex items-center gap-2">
          {/* 미니 진행도 */}
          <div className="w-16 h-1 bg-border rounded-full overflow-hidden hidden sm:block">
            <div
              className="h-full rounded-full transition-all"
              style={{
                width: `${progressPct}%`,
                backgroundColor: pipeline.isBlocked ? "#ef4444" : (strategyColor ?? "#22c55e"),
              }}
            />
          </div>
        </div>
      </button>

      {/* 파이프라인 단계 목록 */}
      {expanded && (
        <div className="border-t border-border divide-y divide-border">
          {pipeline.steps.map((p) => {
            const phaseInfo = PHASE_CONFIG[p.phase] ?? { label: p.phase, variant: "default" as const };
            const isBlocked = p.phase.includes("block");
            const timeStr = dayjs(p.createdAt).format("HH:mm:ss");
            const hasPrice = p.priceAtEvent && p.priceAtEvent > 0;
            const pct5 = hasPrice && p.priceAfter5m ? ((p.priceAfter5m - p.priceAtEvent!) / p.priceAtEvent!) * 100 : null;
            const pct10 = hasPrice && p.priceAfter10m ? ((p.priceAfter10m - p.priceAtEvent!) / p.priceAtEvent!) * 100 : null;

            return (
              <div key={p.id} className={`px-3 md:px-4 py-2 text-xs ${isBlocked ? "bg-red-500/5" : ""}`}>
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="num text-tx-4">{timeStr}</span>
                  <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                  {p.signals?.map((s) => (
                    <span key={s} className="px-1.5 py-0.5 bg-blue-500/10 text-blue-400 rounded text-[10px]">{s}</span>
                  ))}
                  {hasPrice && <span className="num text-tx-3 ml-auto">{formatKrw(p.priceAtEvent!)}</span>}
                </div>
                {(p.blockReason || p.detail) && (
                  <div className="mt-1">
                    {p.blockReason ? (
                      <p className="text-red-400 leading-relaxed">{p.blockReason}</p>
                    ) : (
                      <p className="text-tx-3 leading-relaxed">{p.detail}</p>
                    )}
                  </div>
                )}
                {(pct5 != null || pct10 != null) && (
                  <div className="flex items-center gap-2 mt-1 num">
                    {pct5 != null && <span className={`text-[10px] ${pct5 >= 0 ? "text-red-400" : "text-blue-400"}`}>5분 {pct5 >= 0 ? "+" : ""}{pct5.toFixed(2)}%</span>}
                    {pct10 != null && <span className={`text-[10px] ${pct10 >= 0 ? "text-red-400" : "text-blue-400"}`}>10분 {pct10 >= 0 ? "+" : ""}{pct10.toFixed(2)}%</span>}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
