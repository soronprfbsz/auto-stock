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
import { getStrategyColor, getStrategyColorValue, getStrategyLabel } from "@/shared/lib/strategy-label";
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
  strategyType: string | null;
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

  // 1순위: 승인된 진입(entry/entry_approved)이 맨 위
  // 2순위: 최신 파이프라인이 위
  const ENTRY_PHASES = new Set(["entry", "entry_approved"]);
  return pipelines.sort((a, b) => {
    const aEntry = ENTRY_PHASES.has(a.endPhase) ? 1 : 0;
    const bEntry = ENTRY_PHASES.has(b.endPhase) ? 1 : 0;
    if (aEntry !== bEntry) return bEntry - aEntry;
    return new Date(b.startTime).getTime() - new Date(a.startTime).getTime();
  });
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
  // 시간 오름차순 정렬 (자연스러운 흐름)
  steps.sort((a, b) => {
    const timeDiff = new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime();
    if (timeDiff !== 0) return timeDiff;
    // 같은 시간이면 phase 순서
    const phaseA = PHASE_ORDER[a.phase] ?? 50;
    const phaseB = PHASE_ORDER[b.phase] ?? 50;
    return phaseA - phaseB;
  });
  const endPhase = steps[steps.length - 1].phase;
  // 한 파이프라인은 단일 전략 소속이므로 첫 step의 strategyType 채택
  const strategyType = steps.find((s) => s.strategyType)?.strategyType ?? null;
  return {
    id: steps[0].id,
    startTime: steps[0].createdAt,
    endTime: steps[steps.length - 1].createdAt,
    endPhase,
    steps,
    isBlocked: endPhase.includes("block") || endPhase === "ai_sell",
    strategyType,
  };
}

/** 시도(attempt) 단위 표시용 그룹 — signal → 연속 block을 하나의 시도로 묶음 */
type CollapsedStep =
  | { type: "single"; entry: PipelineEntry; count: 1 }
  | { type: "repeated"; entry: PipelineEntry; lastEntry: PipelineEntry; count: number }
  | { type: "attempt"; signal: PipelineEntry; rejections: PipelineEntry[]; lastRejection: PipelineEntry };

const REJECTION_PHASES = new Set(["entry_rejected", "quality_block", "score_block", "risk_block", "capital_block"]);

function collapseSteps(steps: PipelineEntry[]): CollapsedStep[] {
  const result: CollapsedStep[] = [];
  let i = 0;
  while (i < steps.length) {
    const step = steps[i];

    // signal 뒤에 연속 rejection이 오면 "시도"로 묶기
    if (step.phase === "signal") {
      const rejections: PipelineEntry[] = [];
      let j = i + 1;
      while (j < steps.length && REJECTION_PHASES.has(steps[j].phase)) {
        rejections.push(steps[j]);
        j++;
      }
      if (rejections.length > 0) {
        result.push({
          type: "attempt",
          signal: step,
          rejections,
          lastRejection: rejections[rejections.length - 1],
        });
        i = j;
        continue;
      }
    }

    // 연속 동일 phase 축약
    if (i + 1 < steps.length && steps[i + 1].phase === step.phase) {
      let j = i + 1;
      while (j < steps.length && steps[j].phase === step.phase) j++;
      result.push({
        type: "repeated",
        entry: step,
        lastEntry: steps[j - 1],
        count: j - i,
      });
      i = j;
      continue;
    }

    // 개별 단계
    result.push({ type: "single", entry: step, count: 1 });
    i++;
  }
  return result;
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
      <div className="flex items-center gap-4 text-[11px] text-text-3 px-0.5">
        <span>파이프라인 <span className="num text-text-2 font-medium">{pipelines.length}</span>건</span>
        <span>총 로그 <span className="num text-text-2 font-medium">{items.length}</span>건</span>
      </div>

      {pagePipelines.map((pl) => (
        <PipelineCard key={pl.id} pipeline={pl} strategyColor={strategyColor} showDate={showDate} />
      ))}

      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-4 text-xs text-text-3 pt-2">
          <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="px-2 py-1 hover:text-text transition-colors disabled:opacity-30">이전</button>
          <span className="num text-text-2">{page} / {totalPages}</span>
          <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="px-2 py-1 hover:text-text transition-colors disabled:opacity-30">다음</button>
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
  const collapsed = collapseSteps(pipeline.steps);
  const stepCount = collapsed.length;
  const isComplete = pipeline.endPhase === "entry" || pipeline.endPhase === "entry_approved";
  const progressPct = isComplete ? 100 : Math.min(90, (stepCount / 6) * 100);
  // strategyColor prop이 미지정이면 파이프라인의 strategyType으로 자동 매칭
  // (여러 전략이 섞여 있는 화면에서 카드별 색상 구분이 가능하도록)
  const effectiveStrategyColor = strategyColor ?? (pipeline.strategyType ? getStrategyColorValue(pipeline.strategyType) : undefined);
  const strategyLabel = getStrategyLabel(pipeline.strategyType);
  const strategyTextColor = getStrategyColor(pipeline.strategyType);

  return (
    <div
      className={`ui-card overflow-hidden ${pipeline.isBlocked ? "opacity-75" : ""}`}
      style={effectiveStrategyColor ? { borderLeftWidth: 2, borderLeftColor: `${effectiveStrategyColor}60` } : undefined}
    >
      <button onClick={() => setExpanded(!expanded)} className="w-full px-4 py-3 flex items-center justify-between hover:bg-surface-2/30 transition-colors">
        <div className="flex items-center gap-2 text-xs">
          {expanded ? <ChevronDown size={13} className="text-text-4" /> : <ChevronRight size={13} className="text-text-4" />}
          <span className="num text-text-3">{startTime}</span>
          {startTime !== endTime && (<><span className="text-text-4">→</span><span className="num text-text-3">{endTime}</span></>)}
          <Badge variant={endInfo.variant}>{endInfo.label}</Badge>
          {strategyLabel && (
            <span className={`text-[10px] font-medium ${strategyTextColor}`}>{strategyLabel}</span>
          )}
          <span className="text-text-4">{stepCount}단계</span>
        </div>
        <div className="w-16 h-1 bg-line rounded-full overflow-hidden hidden sm:block">
          <div className="h-full rounded-full transition-all" style={{ width: `${progressPct}%`, backgroundColor: pipeline.isBlocked ? "#ef4444" : (effectiveStrategyColor ?? "#22c55e") }} />
        </div>
      </button>

      {expanded && (
        <div className="border-t border-line divide-y divide-border">
          {collapseSteps(pipeline.steps).map((cs, i) => {
            if (cs.type === "single") {
              return <PipelineStep key={cs.entry.id} entry={cs.entry} showDate={showDate} />;
            }
            if (cs.type === "repeated") {
              return <CollapsedPipelineStep key={`r-${i}`} collapsed={cs} showDate={showDate} />;
            }
            // type === "attempt"
            return <AttemptStep key={`a-${i}`} attempt={cs} showDate={showDate} />;
          })}
        </div>
      )}
    </div>
  );
}

// ── 축약 파이프라인 단계 (연속 동일 phase ×N) ──
function CollapsedPipelineStep({ collapsed, showDate }: { collapsed: Extract<CollapsedStep, { type: "repeated" }>; showDate?: boolean }) {
  const { entry: p, count, lastEntry } = collapsed;
  const phaseInfo = PHASE_CONFIG[p.phase] ?? { label: p.phase, variant: "default" as const };
  const isBlocked = p.phase.includes("block") || p.phase === "ai_sell";
  const timeFmt = showDate ? "MM.DD HH:mm:ss" : "HH:mm:ss";
  const startTime = dayjs(p.createdAt).format(timeFmt);
  const endTime = dayjs(lastEntry.createdAt).format(timeFmt);
  const reason = p.blockReason || p.detail;

  return (
    <div className={`px-3 md:px-4 py-2 text-xs ${isBlocked ? "bg-up-500/5" : ""}`}>
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="num text-text-4">{startTime}</span>
        {startTime !== endTime && (<><span className="text-text-4">~</span><span className="num text-text-4">{endTime}</span></>)}
        <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
        <span className="text-[10px] num text-text-3 font-medium">×{count}</span>
      </div>
      {reason && (
        <div className="mt-1">
          <p className={isBlocked ? "text-up-400 leading-relaxed" : "text-text-3 leading-relaxed"}>{reason}</p>
        </div>
      )}
    </div>
  );
}

// ── 시도 단계 (signal → 연속 rejection 묶음) ──
function AttemptStep({ attempt, showDate }: { attempt: Extract<CollapsedStep, { type: "attempt" }>; showDate?: boolean }) {
  const { signal, rejections, lastRejection } = attempt;
  const timeFmt = showDate ? "MM.DD HH:mm:ss" : "HH:mm:ss";
  const signalTime = dayjs(signal.createdAt).format(timeFmt);
  const rejEndTime = dayjs(lastRejection.createdAt).format(timeFmt);
  const rejPhaseInfo = PHASE_CONFIG[rejections[0].phase] ?? { label: rejections[0].phase, variant: "danger" as const };
  // 대표 거부 사유: 고유 사유만 추출
  const uniqueReasons = [...new Set(rejections.map((r) => r.blockReason || r.detail).filter(Boolean))];

  return (
    <div className="px-3 md:px-4 py-2 text-xs">
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="num text-text-4">{signalTime}</span>
        <Badge variant="info">신호 감지</Badge>
        {signal.signals?.map((s) => <span key={s} className="px-1.5 py-0.5 bg-down-500/10 text-down-400 rounded text-[10px]">{s}</span>)}
        <span className="text-text-4">→</span>
        <Badge variant={rejPhaseInfo.variant}>{rejPhaseInfo.label}</Badge>
        <span className="text-[10px] num text-text-3 font-medium">×{rejections.length}</span>
        <span className="num text-text-4 text-[10px]">({signalTime}~{rejEndTime})</span>
        {signal.priceAtEvent && signal.priceAtEvent > 0 && (
          <span className="num text-text-3 ml-auto">{formatKrw(signal.priceAtEvent)}</span>
        )}
      </div>
      {uniqueReasons.length > 0 && (
        <div className="mt-1 space-y-0.5">
          {uniqueReasons.slice(0, 3).map((r, i) => (
            <p key={i} className="text-up-400 leading-relaxed">{r}</p>
          ))}
          {uniqueReasons.length > 3 && <p className="text-text-4">외 {uniqueReasons.length - 3}건</p>}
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
    <div className={`px-3 md:px-4 py-2 text-xs ${isBlocked ? "bg-up-500/5" : ""}`}>
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="num text-text-4">{timeStr}</span>
        <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
        {p.signals?.map((s) => <span key={s} className="px-1.5 py-0.5 bg-down-500/10 text-down-400 rounded text-[10px]">{s}</span>)}
        {p.confidence != null && <span className="text-[10px] num text-text-3">신뢰도 {(p.confidence * 100).toFixed(0)}%</span>}
        {hasPrice && <span className="num text-text-3 ml-auto">{formatKrw(p.priceAtEvent!)}</span>}
      </div>
      {(p.blockReason || p.detail) && (
        <div className="mt-1">
          {p.blockReason ? <p className="text-up-400 leading-relaxed">{p.blockReason}</p> : <p className="text-text-3 leading-relaxed">{p.detail}</p>}
        </div>
      )}
      {(pct5 != null || pct10 != null) && (
        <div className="flex items-center gap-2 mt-1 num">
          {pct5 != null && <span className={`text-[10px] ${pct5 >= 0 ? "text-up-400" : "text-down-400"}`}>5분 {pct5 >= 0 ? "+" : ""}{pct5.toFixed(2)}%</span>}
          {pct10 != null && <span className={`text-[10px] ${pct10 >= 0 ? "text-up-400" : "text-down-400"}`}>10분 {pct10 >= 0 ? "+" : ""}{pct10.toFixed(2)}%</span>}
        </div>
      )}
    </div>
  );
}
