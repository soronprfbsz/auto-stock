import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { formatKrw } from "@/shared/lib/format-number";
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
  candidate: { label: "후보", variant: "default", order: 0 },
  regime_blocked: { label: "횡보 차단", variant: "danger", order: 1 },
  signal: { label: "신호", variant: "info", order: 2 },
  ai_block: { label: "AI 차단", variant: "warning", order: 3 },
  ai_pass: { label: "AI 통과", variant: "success", order: 3 },
  quality_block: { label: "품질 차단", variant: "danger", order: 4 },
  quality_pass: { label: "품질 통과", variant: "success", order: 4 },
  risk_block: { label: "리스크 차단", variant: "danger", order: 5 },
  entry: { label: "매수", variant: "success", order: 6 },
};

interface StockGroup {
  stockCode: string;
  stockName: string;
  priceAtEvent: number | null;
  phases: ScanDetail[];
  finalPhase: string;
  isTerminalBlock: boolean;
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
    // phase order로 정렬
    phases.sort((a, b) => {
      const oa = PHASE_CONFIG[a.phase]?.order ?? 99;
      const ob = PHASE_CONFIG[b.phase]?.order ?? 99;
      return oa - ob;
    });

    const last = phases[phases.length - 1];
    const isTerminalBlock = last.phase.includes("block");
    const price = phases.find((p) => p.priceAtEvent)?.priceAtEvent ?? null;

    groups.push({
      stockCode,
      stockName: phases.find((p) => p.stockName)?.stockName ?? "",
      priceAtEvent: price,
      phases,
      finalPhase: last.phase,
      isTerminalBlock,
    });
  }

  // 진입 > AI통과 > 신호 > 차단 > 후보 순서
  groups.sort((a, b) => {
    const oa = PHASE_CONFIG[a.finalPhase]?.order ?? 99;
    const ob = PHASE_CONFIG[b.finalPhase]?.order ?? 99;
    if (ob !== oa) return ob - oa; // 높은 order가 위로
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

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-tx-3 hover:text-tx-2 transition-colors shrink-0">
          <ArrowLeft size={14} />
          돌아가기
        </button>
        {summary && (
          <span className="text-xs text-tx-3 truncate">{summary}</span>
        )}
      </div>

      {!groups.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="상세 기록이 없습니다" description="이 스캔에 대한 종목별 상세가 기록되지 않았습니다" /></div>
      ) : (
        <div className="space-y-2">
          {groups.map((g) => (
            <div key={g.stockCode} className={`ui-card overflow-hidden ${g.isTerminalBlock ? "opacity-70" : ""}`}>
              {/* 종목 헤더 */}
              <div className="px-4 py-3 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-sm">
                    {g.stockName || g.stockCode}
                  </span>
                  <span className="text-tx-3 text-xs num">{g.stockCode}</span>
                </div>
                <Badge variant={PHASE_CONFIG[g.finalPhase]?.variant ?? "default"}>
                  {PHASE_CONFIG[g.finalPhase]?.label ?? g.finalPhase}
                </Badge>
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
                    <div key={p.id} className={`px-4 py-2 flex items-start gap-2.5 text-xs ${isBlocked ? "bg-red-500/5" : ""}`}>
                      {/* 시간 */}
                      <span className="shrink-0 w-14 num text-tx-4 pt-0.5">{timeStr}</span>

                      {/* 단계 뱃지 */}
                      <div className="shrink-0 pt-0.5">
                        <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                      </div>

                      {/* 신호 칩 */}
                      {p.signals?.length ? (
                        <div className="flex gap-1 flex-wrap shrink-0">
                          {p.signals.map((s) => (
                            <span key={s} className="px-1.5 py-0.5 bg-blue-500/10 text-blue-400 rounded text-[10px]">{s}</span>
                          ))}
                        </div>
                      ) : null}

                      {/* 상세/사유 */}
                      <div className="flex-1 min-w-0">
                        {p.blockReason ? (
                          <span className="text-red-400 leading-relaxed">{p.blockReason}</span>
                        ) : p.detail ? (
                          <span className="text-tx-3 leading-relaxed">{p.detail}</span>
                        ) : null}
                      </div>

                      {/* 가격 변동 */}
                      {hasPrice && (
                        <div className="shrink-0 text-right num">
                          <div className="text-tx-3">{formatKrw(p.priceAtEvent!)}</div>
                          {(pct5 != null || pct10 != null) && (
                            <div className="flex items-center gap-1.5 mt-0.5 justify-end">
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
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
