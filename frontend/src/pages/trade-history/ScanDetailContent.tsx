import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { formatKrw } from "@/shared/lib/format-number";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import dayjs from "dayjs";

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

const PHASE_CONFIG: Record<string, { label: string; variant: "success" | "danger" | "warning" | "info" | "default"; order: number }> = {
  candidate: { label: "후보 감지", variant: "default", order: 0 },
  regime_blocked: { label: "횡보 차단", variant: "danger", order: 1 },
  signal: { label: "신호 감지", variant: "info", order: 2 },
  ai_block: { label: "AI 차단", variant: "warning", order: 3 },
  ai_pass: { label: "AI 승인", variant: "success", order: 3 },
  quality_block: { label: "품질 차단", variant: "danger", order: 4 },
  quality_pass: { label: "품질 통과", variant: "success", order: 4 },
  risk_block: { label: "리스크 차단", variant: "danger", order: 5 },
};

// 후보 감지만 있는 경우 파이프라인 종료 사유
const PIPELINE_END_REASON: Record<string, string> = {
  candidate: "매수 신호가 발생하지 않아 다음 단계로 진행되지 않았습니다",
  signal: "AI 판단 요청 전에 조건이 충족되지 않았습니다",
};

interface StockGroup {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  priceAtEvent: number | null;
  phases: ScanDetail[];
  finalPhase: string;
  isTerminalBlock: boolean;
  endReason: string | null;
}

function groupByStock(items: ScanDetail[]): StockGroup[] {
  const map = new Map<string, ScanDetail[]>();
  for (const item of items) {
    const key = item.stockCode;
    if (!map.has(key)) map.set(key, []);
    map.get(key)!.push(item);
  }

  const groups: StockGroup[] = [];
  for (const [stockCode, phases] of map) {
    phases.sort((a, b) => {
      // 초 단위로 절삭하여 비교 (밀리초 차이로 같은 시간이 다르게 정렬되는 것 방지)
      const secA = Math.floor(new Date(a.createdAt).getTime() / 1000);
      const secB = Math.floor(new Date(b.createdAt).getTime() / 1000);
      if (secB !== secA) return secB - secA;
      // 동일 초이면 파이프라인 후순위가 위에 (품질차단 > AI승인 > 신호감지 > 후보감지)
      return (PHASE_CONFIG[b.phase]?.order ?? 99) - (PHASE_CONFIG[a.phase]?.order ?? 99);
    });

    const latest = phases[0];  // 시간 역순이므로 첫 번째가 최신
    const isTerminalBlock = latest.phase.includes("block");
    const price = phases.find((p) => p.priceAtEvent)?.priceAtEvent ?? null;
    // 파이프라인이 중간에서 끝난 경우 (block이 아닌데 최종 단계가 아닌 경우)
    const endReason = !isTerminalBlock && !["ai_pass", "quality_pass"].includes(latest.phase)
      ? PIPELINE_END_REASON[latest.phase] ?? null
      : null;

    groups.push({
      stockCode,
      stockName: phases.find((p) => p.stockName)?.stockName ?? "",
      strategyType: phases[0]?.strategyType ?? null,
      priceAtEvent: price,
      phases,
      finalPhase: latest.phase,
      isTerminalBlock,
      endReason,
    });
  }

  // 최신 활동이 위에 오도록 시간 역순 정렬 (동일 시간이면 AI승인 > 품질통과 순)
  const latestTime = (g: StockGroup) =>
    Math.max(...g.phases.map((p) => new Date(p.createdAt).getTime()));
  groups.sort((a, b) => {
    const timeDiff = latestTime(b) - latestTime(a);
    if (timeDiff !== 0) return timeDiff;
    const oa = PHASE_CONFIG[a.finalPhase]?.order ?? 99;
    const ob = PHASE_CONFIG[b.finalPhase]?.order ?? 99;
    if (ob !== oa) return ob - oa;
    return (b.phases.length) - (a.phases.length);
  });

  return groups;
}

export function ScanDetailContent({ scanLogId, summary, onBack }: { scanLogId: string; summary?: string; onBack: () => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ["scan-details", scanLogId],
    queryFn: () =>
      apiClient
        .get<{ items: ScanDetail[] }>("/scan-details", { params: { scanLogId } })
        .then((r) => r.data),
  });

  const items = data?.items ?? [];
  const groups = groupByStock(items);

  if (isLoading) return <Spinner />;

  // 전략 정보 (모든 항목이 같은 스캔에서 왔으므로 첫 번째에서 추출)
  const strategyType = groups[0]?.strategyType ?? null;
  const strategyColor = strategyType ? getStrategyColorValue(strategyType) : undefined;

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-tx-3 hover:text-tx-2 transition-colors shrink-0">
          <ArrowLeft size={14} />
          돌아가기
        </button>
        {/* 전략 라벨 + 요약 */}
        <div className="flex items-center gap-2 min-w-0">
          {strategyType && (
            <span className="text-xs font-semibold px-2 py-0.5 rounded shrink-0" style={{ color: strategyColor, backgroundColor: `${strategyColor}15` }}>
              {getStrategyLabel(strategyType)}
            </span>
          )}
          {summary && (
            <span className="text-xs text-tx-3 truncate">{summary}</span>
          )}
        </div>
      </div>

      {!groups.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="상세 기록이 없습니다" description="이 스캔에 대한 종목별 상세가 기록되지 않았습니다" /></div>
      ) : (
        <div className="space-y-2">
          {groups.map((g) => {
            const gColor = g.strategyType ? getStrategyColorValue(g.strategyType) : undefined;
            return (
            <div key={g.stockCode} className={`ui-card overflow-hidden ${g.isTerminalBlock ? "opacity-70" : ""}`} style={gColor ? { borderLeftWidth: 2, borderLeftColor: `${gColor}60` } : undefined}>
              {/* 종목 헤더 */}
              <div className="px-4 py-3 flex items-center justify-between">
                <Link to={`/stocks/${g.stockCode}`} className="flex items-center gap-2 hover:text-gold transition-colors">
                  <span className="font-semibold text-sm">
                    {g.stockName || g.stockCode}
                  </span>
                  <span className="text-tx-3 text-xs num">{g.stockCode}</span>
                </Link>
                <div className="flex items-center gap-2">
                  {g.strategyType && strategyType !== g.strategyType && (
                    <span className="text-[10px] font-medium" style={{ color: gColor }}>{getStrategyLabel(g.strategyType)}</span>
                  )}
                  <Badge variant={PHASE_CONFIG[g.finalPhase]?.variant ?? "default"}>
                    {PHASE_CONFIG[g.finalPhase]?.label ?? g.finalPhase}
                  </Badge>
                </div>
              </div>

              {/* 파이프라인 단계 */}
              <div className="border-t border-border divide-y divide-border">
                {g.phases.map((p) => {
                  const phaseInfo = PHASE_CONFIG[p.phase] ?? { label: p.phase, variant: "default" as const, order: 99 };
                  const isBlocked = p.phase.includes("block");
                  const timeStr = dayjs(p.createdAt).format("HH:mm:ss");

                  // 가격 변동 계산
                  const hasPrice = p.priceAtEvent && p.priceAtEvent > 0;
                  const pct5 = hasPrice && p.priceAfter5m ? ((p.priceAfter5m - p.priceAtEvent!) / p.priceAtEvent!) * 100 : null;
                  const pct10 = hasPrice && p.priceAfter10m ? ((p.priceAfter10m - p.priceAtEvent!) / p.priceAtEvent!) * 100 : null;

                  return (
                    <div key={p.id} className={`px-3 md:px-4 py-2 text-xs ${isBlocked ? "bg-red-500/5" : ""}`}>
                      {/* 1행: 시간 + 뱃지 + 신호칩 + 가격 */}
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="num text-tx-4">{timeStr}</span>
                        <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                        {p.signals?.map((s) => (
                          <span key={s} className="px-1.5 py-0.5 bg-blue-500/10 text-blue-400 rounded text-[10px]">{s}</span>
                        ))}
                        {hasPrice && (
                          <span className="num text-tx-3 ml-auto">{formatKrw(p.priceAtEvent!)}</span>
                        )}
                      </div>
                      {/* 2행: 상세/사유 */}
                      {(p.blockReason || p.detail) && (
                        <div className="mt-1">
                          {p.blockReason ? (
                            <p className="text-red-400 leading-relaxed">{p.blockReason}</p>
                          ) : (
                            <p className="text-tx-3 leading-relaxed">{p.detail}</p>
                          )}
                        </div>
                      )}
                      {/* 3행: 가격 변동 (백필 데이터) */}
                      {(pct5 != null || pct10 != null) && (
                        <div className="flex items-center gap-2 mt-1 num">
                          {pct5 != null && (
                            <span className={`text-[10px] ${pct5 >= 0 ? "text-red-400" : "text-blue-400"}`}>
                              5분 {pct5 >= 0 ? "+" : ""}{pct5.toFixed(2)}%
                            </span>
                          )}
                          {pct10 != null && (
                            <span className={`text-[10px] ${pct10 >= 0 ? "text-red-400" : "text-blue-400"}`}>
                              10분 {pct10 >= 0 ? "+" : ""}{pct10.toFixed(2)}%
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
                {/* 파이프라인 종료 사유 */}
                {g.endReason && (
                  <div className="px-3 md:px-4 py-2 text-xs text-tx-4 bg-bg/50">
                    ⏹ {g.endReason}
                  </div>
                )}
              </div>
            </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
