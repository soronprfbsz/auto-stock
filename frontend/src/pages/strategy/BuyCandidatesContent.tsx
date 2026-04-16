import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { StrategyFilterChips } from "@/shared/ui/StrategyFilterChips";
import { DateRangeFilter, getDefaultDateRange, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { formatKrw } from "@/shared/lib/format-number";
import { getDisplayScore, getDisplayScoreScale } from "@/shared/lib/disclosure-score";
import { useStrategyFilter } from "@/shared/hooks/useStrategyFilter";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import usePagination from "@/shared/hooks/usePagination";

interface Disclosure {
  id: string; rceptNo: string; stockCode: string; corpName: string; reportNm: string; rceptDt: string;
  eventType: string | null; aiScore: number | null; aiSentiment: string | null; aiReasoning: string | null;
  isActionable: boolean; excludeReason: string | null; entryScore: number | null; scanPrice: number | null;
  enteredPrice: number | null; enteredAt: string | null; exitDueAt: string | null; createdAt: string;
}

type StatusFilter = "default" | "actionable" | "entered";

const STATUS_FILTERS: { key: StatusFilter; label: string }[] = [
  { key: "default", label: "대기 + 오늘 진입" },
  { key: "actionable", label: "대기" },
  { key: "entered", label: "진입" },
];

const EVENT_LABELS: Record<string, string> = { earnings: "실적", contract: "수주", buyback: "자사주", approval: "승인", other: "기타" };

function getStrategyTypeFromReport(reportNm: string): string {
  if (reportNm.includes("[RSI모멘텀")) return "swing_rsi_momentum";
  if (reportNm.includes("[종가베팅")) return "closing_price";
  if (reportNm.includes("[돌파추격")) return "breakout";
  if (reportNm.includes("[눌림목반등")) return "pullback";
  if (reportNm.includes("[데이트레이딩")) return "daytrading";
  return "swing";
}

function parseRsiMeta(reportNm: string): { rsi?: string; bb?: string; crossType?: string } | null {
  if (!reportNm.includes("[RSI모멘텀")) return null;
  const rsiMatch = reportNm.match(/RSI=([\d.]+)/);
  const bbMatch = reportNm.match(/BB상단=([\d,]+)/);
  const cross = reportNm.includes("[신규크로스]") ? "신규 크로스" : "지속";
  return { rsi: rsiMatch?.[1], bb: bbMatch?.[1], crossType: cross };
}

type Tier = "max" | "base" | "min";

function getPositionTier(displayScore: number | null, scoreScale: number | null): Tier | null {
  if (displayScore == null || scoreScale == null || scoreScale <= 0) return null;
  const normalized = scoreScale !== 100 ? (displayScore / scoreScale) * 100 : displayScore;
  if (normalized >= 80) return "max";
  if (normalized >= 50) return "base";
  return "min";
}

const REALTIME_STRATEGIES = new Set(["scalping", "scalping_momentum", "daytrading"]);

export function BuyCandidatesContent() {
  const { strategies: allStrategies, excluded, toggle, resetAll, strategyTypeParam } = useStrategyFilter();
  const strategies = allStrategies.filter((s) => !REALTIME_STRATEGIES.has(s.key));
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("default");
  const [dateRange, setDateRange] = useState(getDefaultDateRange);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const dtParams = dateRangeToParams(dateRange);
  const { data, isLoading } = useQuery({
    queryKey: ["buy-candidates", page, strategyTypeParam, statusFilter, dateRange],
    queryFn: () =>
      apiClient
        .get<{ items: Disclosure[]; pagination: { totalCount: number; totalPages: number } }>("/disclosures", {
          params: {
            page, perPage, scoredOnly: true,
            ...(strategyTypeParam && { strategyType: strategyTypeParam }),
            ...(statusFilter !== "default" && { status: statusFilter }),
            from: dtParams.from,
            to: dtParams.to,
          },
        })
        .then((r) => r.data),
  });


  const summary = data?.items
    ? {
        total: data.pagination.totalCount,
        max: data.items.filter((d) => getPositionTier(getDisplayScore(d.entryScore, d.aiScore), getDisplayScoreScale(d.entryScore, d.aiScore)) === "max").length,
        base: data.items.filter((d) => getPositionTier(getDisplayScore(d.entryScore, d.aiScore), getDisplayScoreScale(d.entryScore, d.aiScore)) === "base").length,
        min: data.items.filter((d) => getPositionTier(getDisplayScore(d.entryScore, d.aiScore), getDisplayScoreScale(d.entryScore, d.aiScore)) === "min").length,
      }
    : null;

  return (
    <div className="space-y-4">
      <p className="text-xs text-tx-3">
        스크리닝 조건을 충족하여 선정된 매수 후보 종목입니다. 전략 설정에서 스캔 버튼으로 수동 실행도 가능합니다.
        {" "}미달/제외된 종목은 <Link to="/analysis?tab=screening-log" className="text-gold hover:underline">스크리닝</Link>에서 확인할 수 있습니다.
      </p>

      {/* 필터 바 */}
      <div className="flex flex-wrap items-center gap-3">
        <StrategyFilterChips
          strategies={strategies}
          excluded={excluded}
          onToggle={toggle}
          onResetAll={resetAll}
        />
        <div className="w-px h-5 bg-border" />
        <div className="flex gap-1 bg-bg rounded-lg p-0.5">
          {STATUS_FILTERS.map((f) => (
            <button
              key={f.key}
              onClick={() => setStatusFilter(f.key)}
              className={`px-3 py-1.5 text-xs rounded-md transition-colors ${statusFilter === f.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}
            >{f.label}</button>
          ))}
        </div>
        <div className="w-px h-5 bg-border" />
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>

      {/* 요약 */}
      {summary && (
        <div className="flex gap-3">
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-tx-3">전체</span>
            <span className="ml-2 text-sm font-bold num">{summary.total}</span>
          </div>
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-emerald-400">MAX</span>
            <span className="ml-2 text-sm font-bold num text-emerald-400">{summary.max}</span>
          </div>
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-gold">BASE</span>
            <span className="ml-2 text-sm font-bold num text-gold">{summary.base}</span>
          </div>
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-tx-3">MIN</span>
            <span className="ml-2 text-sm font-bold num text-tx-2">{summary.min}</span>
          </div>
        </div>
      )}

      {/* 리스트 (스캘핑 외) */}
      {isLoading ? (
        <Spinner />
      ) : !data?.items?.length ? (
        <div className="ui-card">
          <EmptyState icon="📊" message="매수 대상이 없습니다" description="전략 탭에서 스캔을 실행하거나, 자동 스캔 시간(15:40~16:00)을 기다려주세요" />
        </div>
      ) : (
        <div className="space-y-2">
          {data.items.map((d) => {
            const strategyType = getStrategyTypeFromReport(d.reportNm);
            const rsiMeta = parseRsiMeta(d.reportNm);
            const isExpanded = expandedId === d.id;
            const displayScore = getDisplayScore(d.entryScore, d.aiScore);
            const scoreScale = getDisplayScoreScale(d.entryScore, d.aiScore);
            const tier = getPositionTier(displayScore, scoreScale);
            const tierStyle =
              tier === "max"
                ? { label: "MAX", variant: "success" as const }
                : tier === "base"
                  ? { label: "BASE", variant: "warning" as const }
                  : tier === "min"
                    ? { label: "MIN", variant: "default" as const }
                    : null;

            return (
              <div key={d.id} className={`ui-card overflow-hidden ${d.isActionable && !d.enteredAt ? "border-gold/20" : ""}`}>
                {d.isActionable && !d.enteredAt && <div className="h-px bg-gradient-to-r from-transparent via-gold to-transparent opacity-40" />}
                <div className="p-4">
                  {/* 헤더 */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2 mb-1">
                        <Link to={`/stocks/${d.stockCode}`} className="hover:text-gold transition-colors">
                          <span className="text-sm font-semibold">{d.corpName}</span>
                          <span className="text-xs text-tx-3 num ml-1.5">{d.stockCode}</span>
                        </Link>
                        {tierStyle && <Badge variant={tierStyle.variant}>{tierStyle.label}</Badge>}
                        <span className={`text-[10px] font-medium ${getStrategyColor(strategyType)}`}>{getStrategyLabel(strategyType)}</span>
                      </div>

                      {/* 핵심 지표 */}
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-tx-2">
                        <span className="text-tx-3 num">{d.rceptDt.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}</span>
                        {d.scanPrice != null && (
                          <span>등록가 <span className="num font-medium">{formatKrw(d.scanPrice)}</span></span>
                        )}

                        {strategyType === "swing" && (
                          <>
                            {d.eventType && <Badge variant="info">{EVENT_LABELS[d.eventType] ?? d.eventType}</Badge>}
                            <span className="line-clamp-1 max-w-xs text-tx-3" title={d.reportNm}>{d.reportNm}</span>
                          </>
                        )}

                        {strategyType === "swing_rsi_momentum" && rsiMeta && (
                          <>
                            <span>RSI <span className="num font-medium text-tx">{rsiMeta.rsi}</span></span>
                            {rsiMeta.bb && <span>BB상단 <span className="num font-medium">{rsiMeta.bb}</span></span>}
                            <Badge variant="info">{rsiMeta.crossType}</Badge>
                          </>
                        )}
                      </div>
                    </div>

                    {/* 점수 + 포지션 등급 색상 */}
                    <div className="flex items-center gap-2 shrink-0">
                      {displayScore != null && scoreScale != null && (() => {
                        // 포지션 등급별 색상: max(≥80) 녹색, base(≥50) 금색, min(<50) 회색
                        const normalized = scoreScale !== 100 ? (displayScore / scoreScale) * 100 : displayScore;
                        const tierColor = normalized >= 80 ? "text-emerald-400" : normalized >= 50 ? "text-gold" : "text-tx-3";
                        return (
                          <div className="text-right">
                            <p className={`text-lg font-bold num leading-tight ${tierColor}`}>{displayScore.toFixed(0)}</p>
                            <p className={`text-[9px] ${tierColor} opacity-70`}>/{scoreScale}점</p>
                          </div>
                        );
                      })()}
                      <button
                        onClick={() => setExpandedId(isExpanded ? null : d.id)}
                        className="p-1 text-tx-3 hover:text-tx rounded transition-colors"
                      >
                        {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                      </button>
                    </div>
                  </div>

                  {/* 진입 정보 (진입된 경우) */}
                  {d.enteredAt && (
                    <div className="flex items-center gap-4 mt-2 pt-2 border-t border-border text-xs text-tx-2">
                      <span>진입가 <span className="num font-medium">{d.enteredPrice ? formatKrw(d.enteredPrice) : "-"}</span></span>
                      <span>진입일 <span className="num">{formatDateTime(d.enteredAt)}</span></span>
                      <span>만기 <span className="num">{d.exitDueAt ? formatDateTime(d.exitDueAt) : "-"}</span></span>
                    </div>
                  )}

                  {/* 확장: 분석 상세 */}
                  {isExpanded && (
                    <div className="mt-3 pt-3 border-t border-border space-y-2">
                      {d.excludeReason && (
                        <div className="flex items-center gap-2 text-xs">
                          <span className="text-tx-3">제외 사유:</span>
                          <span className="text-red-400">{d.excludeReason}</span>
                        </div>
                      )}
                      {d.aiReasoning && (
                        <div>
                          <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-1">분석 근거</p>
                          <p className="text-xs text-tx-2 leading-relaxed bg-bg rounded-lg p-3 whitespace-pre-line">{d.aiReasoning}</p>
                        </div>
                      )}
                      {strategyType === "swing" && (
                        <div className="flex items-center gap-3 text-xs text-tx-3">
                          {d.eventType && <span>이벤트: {EVENT_LABELS[d.eventType] ?? d.eventType}</span>}
                          {d.aiSentiment && <span>감정: {d.aiSentiment}</span>}
                          {displayScore != null && scoreScale != null && <span>평가점수: <span className="num">{displayScore.toFixed(1)}/{scoreScale}</span></span>}
                        </div>
                      )}
                      <div className="text-[10px] text-tx-3">
                        <span>공시: {d.reportNm}</span>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* 페이지네이션 (스캘핑 외) */}
      {data?.pagination && data.pagination.totalCount > 0 && (
        <div className="flex items-center justify-between text-xs">
          <span className="text-tx-3">총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건</span>
          <div className="flex items-center gap-3">
            <button onClick={handlePrevPage} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">이전</button>
            <span className="num text-tx-2">{page} / {data.pagination.totalPages}</span>
            <button onClick={handleNextPage} disabled={page >= data.pagination.totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">다음</button>
          </div>
        </div>
      )}
    </div>
  );
}
