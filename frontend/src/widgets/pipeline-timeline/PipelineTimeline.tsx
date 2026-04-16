/**
 * 전략 파이프라인 타임라인 — 공통 위젯
 *
 * scan_detail 로그를 파이프라인(candidate→signal→ai→quality) 단위로 그룹화하여 표시.
 * 사용처: 분석 > 스크리닝 상세, 종목 상세 > 전략 파이프라인
 */

import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Badge } from "@/shared/ui/Badge";
import { formatKrw } from "@/shared/lib/format-number";
import dayjs from "dayjs";

// ── 타입 ──
export interface PipelineEntry {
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
  pipelineId: string | null;
  createdAt: string;
  confidence?: number | null;
}

// ── 상수 ──
export type PhaseVariant = "success" | "danger" | "warning" | "info" | "default";
export interface PhaseInfo { label: string; variant: PhaseVariant }

export const PHASE_CONFIG: Record<string, PhaseInfo> = {
  candidate: { label: "후보 감지", variant: "default" },
  regime_blocked: { label: "횡보 차단", variant: "danger" },
  signal: { label: "신호 감지", variant: "info" },
  score_pass: { label: "스코어 통과", variant: "success" },
  score_block: { label: "스코어 차단", variant: "danger" },
  ai_block: { label: "AI 차단", variant: "warning" },
  ai_pass: { label: "AI 승인", variant: "success" },
  ai_buy: { label: "AI 승인", variant: "success" },
  ai_sell: { label: "AI 차단", variant: "warning" },
  ai_hold: { label: "AI 보류", variant: "default" },
  quality_block: { label: "품질 차단", variant: "danger" },
  quality_pass: { label: "품질 통과", variant: "success" },
  risk_block: { label: "리스크 차단", variant: "danger" },
  max_holdings_block: { label: "보유한도 차단", variant: "danger" },
  already_holding: { label: "이미 보유", variant: "default" },
  price_block: { label: "가격조회 차단", variant: "danger" },
  order_failed: { label: "주문 실패", variant: "danger" },
  entry: { label: "진입", variant: "success" },
  entry_approved: { label: "진입 승인", variant: "success" },
  entry_rejected: { label: "진입 거부", variant: "danger" },
  daily_halt_block: { label: "일일 한도 차단", variant: "danger" },
  cooldown_block: { label: "쿨다운 차단", variant: "danger" },
  capital_block: { label: "자금 부족", variant: "danger" },
  breakeven_exit: { label: "손익분기 매도", variant: "info" },
};

const TERMINAL_PHASES = new Set([
  "ai_block",
  "quality_block",
  "risk_block",
  "max_holdings_block",
  "already_holding",
  "price_block",
  "order_failed",
  "regime_blocked",
  "entry",
  "entry_approved",
  "entry_rejected",
  "daily_halt_block",
  "cooldown_block",
  "capital_block",
  "ai_sell",
]);

// ── 파이프라인 그룹핑 ──
interface Pipeline {
  id: string;
  startTime: string;
  endTime: string;
  endPhase: string;
  steps: PipelineEntry[];
  isBlocked: boolean;
}

export function groupIntoPipelines(items: PipelineEntry[]): Pipeline[] {
  // 1. pipeline_id가 있는 항목은 확정적 그룹핑
  const byPipelineId = new Map<string, PipelineEntry[]>();
  const noPipelineId: PipelineEntry[] = [];

  for (const item of items) {
    if (item.pipelineId) {
      if (!byPipelineId.has(item.pipelineId)) byPipelineId.set(item.pipelineId, []);
      byPipelineId.get(item.pipelineId)!.push(item);
    } else {
      noPipelineId.push(item);
    }
  }

  const pipelines: Pipeline[] = [];
  for (const group of byPipelineId.values()) {
    pipelines.push(buildPipeline(group));
  }

  // 2. pipeline_id가 없는 항목은 시간 기반 fallback (기존 데이터 호환)
  if (noPipelineId.length > 0) {
    const sorted = [...noPipelineId].sort((a, b) => new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime());
    let current: PipelineEntry[] = [];
    for (const item of sorted) {
      if (current.length === 0) { current.push(item); continue; }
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
  }

  // 최신 파이프라인이 위
  return pipelines.sort((a, b) => new Date(b.startTime).getTime() - new Date(a.startTime).getTime());
}

// 파이프라인 내 단계 우선순위: candidate가 항상 맨 앞
const PHASE_ORDER: Record<string, number> = {
  candidate: 0,
  signal: 10,
  quality_pass: 20,
  ai_pass: 30, ai_buy: 30,
  entry_approved: 40, entry: 40,
  // 거부/차단 계열
  entry_rejected: 50,
  quality_block: 50,
  ai_block: 50, ai_sell: 50, ai_hold: 50,
  regime_blocked: 50,
  risk_block: 50, max_holdings_block: 50,
  daily_halt_block: 50, cooldown_block: 50, capital_block: 50,
  order_failed: 60,
};

function buildPipeline(steps: PipelineEntry[]): Pipeline {
  // 1차: 파이프라인 단계 순서, 2차: 시간 오름차순, 3차: DB ID
  steps.sort((a, b) => {
    const phaseA = PHASE_ORDER[a.phase] ?? 50;
    const phaseB = PHASE_ORDER[b.phase] ?? 50;
    if (phaseA !== phaseB) return phaseA - phaseB;
    const timeDiff = new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
    if (timeDiff !== 0) return timeDiff;
    return b.id.localeCompare(a.id);
  });
  const endPhase = steps[steps.length - 1].phase;
  return {
    id: steps[0].id,
    startTime: steps[0].createdAt,
    endTime: steps[steps.length - 1].createdAt,
    endPhase,
    steps,
    isBlocked: endPhase.includes("block") || endPhase === "ai_sell",
  };
}

// ── 공통 Props ──
export interface PipelineTimelineProps {
  items: PipelineEntry[];
  pipelinesPerPage?: number;
  strategyColor?: string;
  /** true이면 날짜+시간 표시, false이면 시간만 */
  showDate?: boolean;
}

// ── 메인 컴포넌트 ──
export function PipelineTimeline({ items, pipelinesPerPage = 8, strategyColor, showDate = false }: PipelineTimelineProps) {
  const [page, setPage] = useState(1);
  const pipelines = groupIntoPipelines(items);
  const totalPages = Math.ceil(pipelines.length / pipelinesPerPage);
  const pagePipelines = pipelines.slice((page - 1) * pipelinesPerPage, page * pipelinesPerPage);

  if (!pipelines.length) return null;

  return (
    <div className="space-y-2">
      {/* 요약 */}
      <div className="flex items-center gap-4 text-[11px] text-tx-3 px-0.5">
        <span>파이프라인 <span className="num text-tx-2 font-medium">{pipelines.length}</span>건</span>
        <span>총 로그 <span className="num text-tx-2 font-medium">{items.length}</span>건</span>
      </div>

      {pagePipelines.map((pl) => (
        <PipelineCard key={pl.id} pipeline={pl} strategyColor={strategyColor} showDate={showDate} />
      ))}

      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-4 text-xs text-tx-3 pt-2">
          <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="px-2 py-1 hover:text-tx transition-colors disabled:opacity-30">이전</button>
          <span className="num text-tx-2">{page} / {totalPages}</span>
          <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="px-2 py-1 hover:text-tx transition-colors disabled:opacity-30">다음</button>
        </div>
      )}
    </div>
  );
}

// ── 파이프라인 카드 ──
function PipelineCard({ pipeline, strategyColor, showDate }: { pipeline: Pipeline; strategyColor?: string; showDate?: boolean }) {
  const [expanded, setExpanded] = useState(true);
  const timeFmt = showDate ? "MM.DD HH:mm:ss" : "HH:mm:ss";
  const startTime = dayjs(pipeline.startTime).format(timeFmt);
  const endTime = dayjs(pipeline.endTime).format(timeFmt);
  const endInfo = PHASE_CONFIG[pipeline.endPhase] ?? { label: pipeline.endPhase, variant: "default" as const };
  const stepCount = pipeline.steps.length;
  const isComplete = pipeline.endPhase === "entry" || pipeline.endPhase === "entry_approved";
  const progressPct = isComplete ? 100 : Math.min(90, (stepCount / 6) * 100);

  return (
    <div
      className={`ui-card overflow-hidden ${pipeline.isBlocked ? "opacity-75" : ""}`}
      style={strategyColor ? { borderLeftWidth: 2, borderLeftColor: `${strategyColor}60` } : undefined}
    >
      <button onClick={() => setExpanded(!expanded)} className="w-full px-4 py-3 flex items-center justify-between hover:bg-elevated/30 transition-colors">
        <div className="flex items-center gap-2 text-xs">
          {expanded ? <ChevronDown size={13} className="text-tx-4" /> : <ChevronRight size={13} className="text-tx-4" />}
          <span className="num text-tx-3">{startTime}</span>
          {startTime !== endTime && (<><span className="text-tx-4">→</span><span className="num text-tx-3">{endTime}</span></>)}
          <Badge variant={endInfo.variant}>{endInfo.label}</Badge>
          <span className="text-tx-4">{stepCount}단계</span>
        </div>
        <div className="w-16 h-1 bg-border rounded-full overflow-hidden hidden sm:block">
          <div className="h-full rounded-full transition-all" style={{ width: `${progressPct}%`, backgroundColor: pipeline.isBlocked ? "#ef4444" : (strategyColor ?? "#22c55e") }} />
        </div>
      </button>

      {expanded && (
        <div className="border-t border-border divide-y divide-border">
          {pipeline.steps.map((p) => (
            <PipelineStep key={p.id} entry={p} showDate={showDate} />
          ))}
        </div>
      )}
    </div>
  );
}

// ── 파이프라인 단계 ──
function PipelineStep({ entry: p, showDate }: { entry: PipelineEntry; showDate?: boolean }) {
  const phaseInfo = PHASE_CONFIG[p.phase] ?? { label: p.phase, variant: "default" as const };
  const isBlocked = p.phase.includes("block") || p.phase === "ai_sell";
  const timeFmt = showDate ? "MM.DD HH:mm:ss" : "HH:mm:ss";
  const timeStr = dayjs(p.createdAt).format(timeFmt);
  const hasPrice = p.priceAtEvent && p.priceAtEvent > 0;
  const pct5 = hasPrice && p.priceAfter5m ? ((p.priceAfter5m - p.priceAtEvent!) / p.priceAtEvent!) * 100 : null;
  const pct10 = hasPrice && p.priceAfter10m ? ((p.priceAfter10m - p.priceAtEvent!) / p.priceAtEvent!) * 100 : null;

  return (
    <div className={`px-3 md:px-4 py-2 text-xs ${isBlocked ? "bg-red-500/5" : ""}`}>
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="num text-tx-4">{timeStr}</span>
        <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
        {p.signals?.map((s) => <span key={s} className="px-1.5 py-0.5 bg-blue-500/10 text-blue-400 rounded text-[10px]">{s}</span>)}
        {p.confidence != null && <span className="text-[10px] num text-tx-3">신뢰도 {(p.confidence * 100).toFixed(0)}%</span>}
        {hasPrice && <span className="num text-tx-3 ml-auto">{formatKrw(p.priceAtEvent!)}</span>}
      </div>
      {(p.blockReason || p.detail) && (
        <div className="mt-1">
          {p.blockReason ? <p className="text-red-400 leading-relaxed">{p.blockReason}</p> : <p className="text-tx-3 leading-relaxed">{p.detail}</p>}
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
}
