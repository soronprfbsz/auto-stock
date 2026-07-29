import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowLeft, ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import { PipelineTimeline, PHASE_CONFIG, isFilledPhase, type PipelineEntry } from "@/widgets/pipeline-timeline";


// ── scan-details/by-pipeline 응답 엔트리 (PipelineEntry + disclosure 결합 필드) ──
interface PipelineDetailEntry extends PipelineEntry {
  disclosureId: string | null;
  aiScore: number | null;
  aiReasoning: string | null;
  excludeReason: string | null;
  entryScore: number | null;
}

// ── 종목 목록 빌더 ──
interface StockSummary {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  latestPhase: string;
  latestPipelineId: string | null;
  latestBlockReason: string | null;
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
        latestPipelineId: latest.pipelineId,
        latestBlockReason: latest.blockReason || latest.detail || null,
      };
    })
    .sort((a, b) => {
      const orderMap: Record<string, number> = {
        entry: 7,
        order_failed: 6,
        max_holdings_block: 6,
        risk_block: 6,
        quality_pass: 6,
        duplicate_block: 6,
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

interface RejectionStat {
  key: string;
  count: number;
  label: string;
}

function parseRejectionStats(text: string): RejectionStat[] {
  const marker = "탈락:";
  const idx = text.indexOf(marker);
  if (idx < 0) return [];
  const raw = text.slice(idx + marker.length).trim();
  if (!raw) return [];

  const labelMap: Record<string, string> = {
    change_rate: "등락률 조건 미달",
    volume_ratio: "거래량 배수 미달",
    trading_value: "거래대금 미달",
    spread: "스프레드 과대",
    skipped_held: "보유중 제외",
    skipped_blocked: "차단종목 제외",
    eval_error: "개별 평가 실패",
    api_error: "API 오류",
  };

  return raw
    .split(",")
    .map((part) => part.trim())
    .map((part) => {
      const m = part.match(/^([a-zA-Z0-9_]+)\s+(\d+)$/);
      if (!m) return null;
      const key = m[1];
      const count = Number(m[2]);
      return {
        key,
        count,
        label: labelMap[key] || key,
      } satisfies RejectionStat;
    })
    .filter((item): item is RejectionStat => Boolean(item));
}

// ── 메인 컴포넌트 ──
interface SelectedStock {
  code: string;
  name: string;
  pipelineId: string | null;
  strategyType: string | null;
}

interface ScanDetailContentProps {
  scanLogId: string;
  summary?: string;
  onBack: () => void;
  // Direct pipeline access (from 2depth)
  pipelineId?: string | null;
  stockCode?: string;
  stockName?: string;
  strategyType?: string;
}

export function ScanDetailContent(props: ScanDetailContentProps) {
  // Direct pipeline access mode — skip stock list, go straight to pipeline view
  if (props.pipelineId && props.stockCode) {
    return (
      <StockPipelineView
        stockCode={props.stockCode}
        stockName={props.stockName || props.stockCode}
        strategyType={props.strategyType || null}
        pipelineId={props.pipelineId}
        scanLogId={null}
        onBack={props.onBack}
      />
    );
  }

  const { scanLogId, summary, onBack } = props;
  const [selectedStock, setSelectedStock] = useState<SelectedStock | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["scan-details", scanLogId],
    queryFn: () => apiClient.get<{ items: PipelineEntry[] }>("/scan-details", { params: { scanLogId } }).then((r) => r.data),
  });

  const items = data?.items ?? [];
  const stocks = buildStockList(items);
  const rejectionStats = parseRejectionStats(summary || "");
  const strategyType = stocks[0]?.strategyType ?? null;
  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;

  if (isLoading) return <Spinner />;

  if (selectedStock) {
    // 실시간 전략은 한 종목 pipeline 이 하루 종일 누적되므로 현재 ScanLog 시점으로
    // 슬라이스해 보여준다 — 백엔드가 scanLogId 받으면 다음 같은 전략의 ScanLog
    // 직전까지로 잘라 반환.
    return (
      <StockPipelineView
        stockCode={selectedStock.code}
        stockName={selectedStock.name}
        strategyType={selectedStock.strategyType ?? strategyType}
        pipelineId={selectedStock.pipelineId}
        scanLogId={scanLogId || null}
        onBack={() => setSelectedStock(null)}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-text-3 hover:text-text-2 transition-colors shrink-0">
          <ArrowLeft size={14} />돌아가기
        </button>
        <div className="flex items-center gap-2 min-w-0">
          {strategyType && (
            <span className="text-xs font-semibold px-2 py-0.5 rounded shrink-0" style={{ color: strategyColor, backgroundColor: `${strategyColor}15` }}>
              {getStrategyLabel(strategyType)}
            </span>
          )}
          {summary && <span className="text-xs text-text-3 truncate">{summary}</span>}
        </div>
      </div>

      {!stocks.length ? (
        <div className="space-y-2">
          {rejectionStats.length > 0 && (
            <div className="ui-card p-4">
              <p className="text-xs font-medium text-text-2 mb-2">스캔 통과 0건 상세</p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {rejectionStats.map((r) => (
                  <div key={r.key} className="flex items-center justify-between text-xs bg-bg rounded-md px-2.5 py-2">
                    <span className="text-text-3">{r.label}</span>
                    <span className="num text-text-2 font-semibold">{r.count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
          <div className="ui-card"><EmptyState icon="🔍" message="상세 기록이 없습니다" /></div>
        </div>
      ) : (
        <div className="space-y-1">
          {stocks.map((s) => {
            const sColor = s.strategyType ? getStrategyColorValue(s.strategyType) : undefined;
            const phaseInfo = PHASE_CONFIG[s.latestPhase] ?? { label: s.latestPhase, variant: "default" as const };
            return (
              <button
                key={s.stockCode}
                onClick={() => setSelectedStock({ code: s.stockCode, name: s.stockName, pipelineId: s.latestPipelineId, strategyType: s.strategyType })}
                className="ui-card w-full text-left px-4 py-3 flex items-center justify-between gap-3 hover:bg-surface-2/50 transition-colors"
                style={sColor ? { borderLeftWidth: 2, borderLeftColor: `${sColor}60` } : undefined}
              >
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <span className="font-semibold text-sm truncate">{s.stockName || s.stockCode}</span>
                  <span className="text-text-3 text-xs num shrink-0">{s.stockCode}</span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {/* 사유 텍스트 — 모바일은 숨김, md(768px)+ 부터 표시 (1.5배: 200→300px) */}
                  {s.latestBlockReason && (
                    <span className="hidden md:inline-block text-text-3 text-[10px] max-w-[300px] truncate">
                      {s.latestBlockReason}
                    </span>
                  )}
                  {isFilledPhase(s.latestPhase) ? (
                    <Badge variant="success">체결</Badge>
                  ) : (
                    <Badge variant="default">미체결</Badge>
                  )}
                  <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                  <ChevronRight size={14} className="text-text-3" />
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ── Level 3: 종목 상세 뷰 — pipeline_id 기반 ──
interface StockPipelineViewProps {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  pipelineId: string | null;
  // 실시간 전략에서 한 종목의 누적 파이프라인을 특정 스크리닝 사이클 윈도우로
  // 슬라이스. null/undefined 면 전체 파이프라인 (예약형 호환).
  scanLogId?: string | null;
  onBack: () => void;
}

function StockPipelineView({ stockCode, stockName, strategyType, pipelineId, scanLogId, onBack }: StockPipelineViewProps) {
  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;

  const { data, isLoading } = useQuery({
    queryKey: ["scan-details-by-pipeline", pipelineId, scanLogId ?? null],
    queryFn: () =>
      apiClient
        .get<{ items: PipelineDetailEntry[] }>(`/scan-details/by-pipeline/${pipelineId}`, {
          params: scanLogId ? { scanLogId } : undefined,
        })
        .then((r) => r.data),
    enabled: !!pipelineId,
  });

  const items = data?.items ?? [];

  // 종목 상태 판정: 터미널 phase 우선, 없으면 마지막 phase
  const lastEntry = items.length ? items[items.length - 1] : null;
  const phaseInfo = lastEntry
    ? PHASE_CONFIG[lastEntry.phase] ?? { label: lastEntry.phase, variant: "default" as const }
    : null;

  // disclosure 결합 — by-pipeline 응답에 이미 평탄화되어 있음 (swing 계열)
  const disclosure = items.find(
    (it) => it.aiReasoning != null || it.aiScore != null || it.excludeReason != null || it.entryScore != null,
  ) ?? null;

  // 폴백: disclosure 매칭 실패 시 (scalping_vwap 등 비공시 전략) scan_detail 자체 필드 사용
  // ai_* phase 엔트리의 detail(AI 추론)과 score를 사용
  const AI_PHASES = new Set(["ai_pass", "ai_block", "ai_buy", "ai_sell", "ai_hold"]);
  const aiEntry = items.find((it) => AI_PHASES.has(it.phase));
  const entryEntry = items.find((it) => it.phase === "entry" || it.phase === "entry_approved");

  const effAiReasoning = disclosure?.aiReasoning ?? aiEntry?.detail ?? null;
  const effAiScore = disclosure?.aiScore ?? aiEntry?.score ?? null;
  const effEntryScore = disclosure?.entryScore ?? entryEntry?.score ?? null;

  // 미달/차단 사유 — block_reason 우선, 없으면 disclosure.excludeReason
  const blockedStep = items.find((it) => it.blockReason != null);
  const blockReason = blockedStep?.blockReason ?? null;
  const excludeReason = disclosure?.excludeReason ?? null;
  const displayScore = effEntryScore ?? effAiScore ?? null;

  return (
    <div className="space-y-4">
      {/* 헤더 */}
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-text-3 hover:text-text-2 transition-colors shrink-0">
          <ArrowLeft size={14} />종목 목록
        </button>
        <div className="flex items-center gap-2 min-w-0">
          <Link to={`/stocks/${stockCode}`} className="font-semibold text-sm hover:text-brand transition-colors">{stockName}</Link>
          <span className="text-text-3 text-xs num">{stockCode}</span>
          {strategyType && (
            <span className="text-xs font-semibold px-2 py-0.5 rounded shrink-0" style={{ color: strategyColor, backgroundColor: `${strategyColor}15` }}>
              {getStrategyLabel(strategyType)}
            </span>
          )}
          {lastEntry &&
            (isFilledPhase(lastEntry.phase) ? (
              <Badge variant="success">체결</Badge>
            ) : (
              <Badge variant="default">미체결</Badge>
            ))}
          {phaseInfo && <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>}
          {displayScore != null && (
            <span className="text-xs text-text-3">
              점수 <span className="num font-medium text-text-2">{displayScore.toFixed(0)}</span>
              <span className="text-text-3">/100</span>
            </span>
          )}
        </div>
      </div>

      {!pipelineId ? (
        <div className="ui-card">
          <EmptyState icon="⚠️" message="파이프라인 ID가 없어 상세를 조회할 수 없습니다" description="구(舊) 데이터일 수 있습니다" />
        </div>
      ) : isLoading ? (
        <Spinner />
      ) : !items.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="파이프라인 기록이 없습니다" /></div>
      ) : (
        <>
          {/* 파이프라인 타임라인 */}
          <PipelineTimeline items={items} pipelinesPerPage={1} strategyColor={strategyColor} />

          {/* 분석 근거 */}
          {(effAiReasoning || effAiScore != null) && (
            <div className="ui-card p-4 space-y-2">
              <div className="flex items-center gap-2">
                <p className="text-[10px] text-text-3 uppercase tracking-wider">분석 근거</p>
                {effAiScore != null && (
                  <span className="text-xs num text-text-2">점수 {effAiScore.toFixed(0)}/100</span>
                )}
              </div>
              {effAiReasoning && (
                <p className="text-xs text-text-2 leading-relaxed bg-bg rounded-lg p-3 whitespace-pre-line">
                  {effAiReasoning}
                </p>
              )}
            </div>
          )}

          {/* 미달/차단 사유 */}
          {(blockReason || excludeReason) && (
            <div className="ui-card p-4 space-y-2">
              <p className="text-[10px] text-text-3 uppercase tracking-wider">미달/차단 사유</p>
              {blockReason && (
                <div className="text-xs">
                  <span className="text-text-3">파이프라인: </span>
                  <span className="text-up-400">{blockReason}</span>
                </div>
              )}
              {excludeReason && (
                <div className="text-xs">
                  <span className="text-text-3">공시 스코어: </span>
                  <span className="text-up-400">{excludeReason}</span>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
