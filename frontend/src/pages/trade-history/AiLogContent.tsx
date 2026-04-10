import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { StrategyFilterChips } from "@/shared/ui/StrategyFilterChips";
import { DateRangeFilter, getDefaultDateRange, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import DecisionBadge from "@/entities/ai-decision/ui/DecisionBadge";
import { aiDecisionApi } from "@/entities/ai-decision/api/aiDecisionApi";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import { useStrategyFilter } from "@/shared/lib/useStrategyFilter";
import usePagination from "@/shared/hooks/usePagination";

type Category = "all" | "trade" | "disclosure";
const CATEGORIES: { key: Category; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "trade", label: "매매 판단 (스캘핑)" },
  { key: "disclosure", label: "전략 스크리닝" },
];

const EVENT_LABELS: Record<string, string> = { earnings: "실적", contract: "수주", buyback: "자사주", approval: "승인", other: "기타" };

interface Disclosure {
  id: string; stockCode: string; corpName: string; reportNm: string; rceptDt: string;
  eventType: string | null; aiScore: number | null; aiReasoning: string | null;
  isActionable: boolean; excludeReason: string | null; createdAt: string;
}

function getStrategyTypeFromReport(reportNm: string): string {
  if (reportNm.includes("[RSI모멘텀")) return "swing_rsi_momentum";
  if (reportNm.includes("[종가베팅")) return "closing_price";
  if (reportNm.includes("[돌파추격")) return "breakout";
  if (reportNm.includes("[눌림목반등")) return "pullback";
  if (reportNm.includes("[데이트레이딩")) return "daytrading";
  return "swing";
}

export function AiLogContent({ initialStrategy }: { initialStrategy?: string } = {}) {
  const resolvedInitialCategory: Category =
    initialStrategy === "scalping" ? "trade" : initialStrategy ? "disclosure" : "all";
  const [category, setCategory] = useState<Category>(resolvedInitialCategory);
  const { strategies, excluded, toggle, resetAll, strategyTypeParam } = useStrategyFilter();
  const [dateRange, setDateRange] = useState(getDefaultDateRange);
  const dtParams = dateRangeToParams(dateRange);
  const tradePagination = usePagination();
  const disclosurePagination = usePagination();

  const { data: tradeData, isLoading: tradeLoading } = useQuery({
    queryKey: ["ai-logs", tradePagination.page, strategyTypeParam, dateRange],
    queryFn: () => aiDecisionApi.getList({
      page: tradePagination.page, perPage: tradePagination.perPage,
      ...(strategyTypeParam && { strategyType: strategyTypeParam }),
      from: dtParams.from,
      to: dtParams.to,
    }).then((r) => r.data),
    enabled: category !== "disclosure",
  });

  const { data: disclosureData, isLoading: disclosureLoading } = useQuery({
    queryKey: ["ai-disclosures", disclosurePagination.page, strategyTypeParam, dateRange],
    queryFn: () => apiClient.get<{ items: Disclosure[]; pagination: { totalCount: number; totalPages: number } }>("/disclosures", {
      params: {
        page: disclosurePagination.page,
        perPage: disclosurePagination.perPage,
        scoredOnly: true,
        ...(strategyTypeParam && { strategyType: strategyTypeParam }),
        from: dtParams.from,
        to: dtParams.to,
      },
    }).then((r) => r.data),
    enabled: category !== "trade",
  });

  const showTrade = category === "all" || category === "trade";
  const showDisclosure = category === "all" || category === "disclosure";
  const isLoading = (showTrade && tradeLoading) || (showDisclosure && disclosureLoading);

  return (
    <div className="space-y-4">
      {/* 필터 바 */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-1 bg-bg rounded-lg p-0.5">
          {CATEGORIES.map((c) => (
            <button
              key={c.key}
              onClick={() => setCategory(c.key)}
              className={`px-3 py-1.5 text-xs rounded-md transition-colors ${
                category === c.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"
              }`}
            >{c.label}</button>
          ))}
        </div>
        <div className="w-px h-5 bg-border" />
        <StrategyFilterChips
          strategies={strategies}
          excluded={excluded}
          onToggle={toggle}
          onResetAll={resetAll}
        />
        <div className="w-px h-5 bg-border" />
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>

      {isLoading ? <Spinner /> : (
        <>
          {/* 매매 판단 (ai_decision — 스캘핑) */}
          {showTrade && (
            <div className="ui-card">
              <div className="px-4 md:px-5 py-3 border-b border-border">
                <span className="text-sm font-semibold text-tx-2">매매 판단</span>
                <span className="text-[11px] text-tx-3 ml-2">스캘핑 최종 AI 판단 로그 · 품질 필터 통과 건 저장</span>
              </div>
              {!tradeData?.items?.length ? (
                <EmptyState icon="🤖" message="매매 판단 이력이 없습니다" />
              ) : (
                <div>
                  <div className="overflow-x-auto">
                    <table className="ui-table">
                      <thead><tr>
                        <th className="text-center">시간</th><th>종목</th><th className="text-center">전략</th><th className="text-center">판단</th>
                        <th className="text-right hidden md:table-cell">신뢰도</th>
                        <th className="hidden md:table-cell">모델</th><th className="hidden md:table-cell">근거</th>
                      </tr></thead>
                      <tbody>
                        {tradeData.items.map((d) => (
                          <tr key={d.id}>
                            <td className="text-center num text-tx-3 text-xs whitespace-nowrap">{formatDateTime(d.decidedAt)}</td>
                            <td className="whitespace-nowrap">
                              {d.stockName ? (
                                <><span className="font-medium text-sm">{d.stockName}</span><span className="text-tx-3 text-xs ml-1 num">{d.stockCode}</span></>
                              ) : (
                                <span className="num text-gold text-sm">{d.stockCode}</span>
                              )}
                            </td>
                            <td className="text-center">{d.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(d.strategyType)}`}>{getStrategyLabel(d.strategyType)}</span>}</td>
                            <td className="text-center"><DecisionBadge decision={d.decision} /></td>
                            <td className="text-right hidden md:table-cell">
                              {d.confidence ? <span className="num text-gold text-sm">{(d.confidence * 100).toFixed(0)}%</span> : <span className="text-tx-3">-</span>}
                            </td>
                            <td className="hidden md:table-cell">
                              <span className="text-xs text-tx-3 num">{d.provider}</span><span className="text-xs text-tx-3 mx-1">/</span><span className="text-xs text-tx-2 num">{d.model}</span>
                            </td>
                            <td className="max-w-xs hidden md:table-cell"><span className="text-xs text-tx-3 truncate block" title={d.responseText ?? undefined}>{d.responseText}</span></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {tradeData.pagination && tradeData.pagination.totalCount > 0 && (
                    <Pagination current={tradePagination.page} total={tradeData.pagination.totalPages} totalCount={tradeData.pagination.totalCount} onPrev={tradePagination.handlePrevPage} onNext={tradePagination.handleNextPage} />
                  )}
                </div>
              )}
            </div>
          )}

          {/* 전략 스크리닝 AI 분석 (disclosure) */}
          {showDisclosure && (
            <div className="ui-card">
              <div className="px-4 md:px-5 py-3 border-b border-border">
                <span className="text-sm font-semibold text-tx-2">전략 스크리닝 AI 분석</span>
                <span className="text-[11px] text-tx-3 ml-2">공시/RSI/종가베팅/돌파추격 AI 분석 결과</span>
              </div>
              {!disclosureData?.items?.length ? (
                <EmptyState icon="📰" message="AI 분석 이력이 없습니다" />
              ) : (
                <div>
                  <div className="overflow-x-auto">
                    <table className="ui-table">
                      <thead><tr>
                        <th className="text-center">수집일</th><th>종목</th><th className="text-center">전략</th><th>제목/상세</th>
                        <th className="text-center">유형</th><th className="text-right">AI 점수</th>
                        <th className="text-center">판정</th><th className="hidden md:table-cell">AI 근거</th>
                      </tr></thead>
                      <tbody>
                        {disclosureData.items.map((d) => {
                          const st = getStrategyTypeFromReport(d.reportNm);
                          return (
                            <tr key={d.id}>
                              <td className="text-center num text-tx-3 text-xs whitespace-nowrap">{d.rceptDt.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}</td>
                              <td className="whitespace-nowrap">
                                <Link to={`/stocks/${d.stockCode}`} className="hover:text-gold transition-colors">
                                  <span className="font-medium">{d.corpName}</span><span className="text-tx-3 text-xs ml-1.5 num">{d.stockCode}</span>
                                </Link>
                              </td>
                              <td className="text-center"><span className={`text-[10px] font-medium ${getStrategyColor(st)}`}>{getStrategyLabel(st)}</span></td>
                              <td className="max-w-[200px]"><span className="text-xs text-tx-2 line-clamp-1" title={d.reportNm}>{d.reportNm}</span></td>
                              <td className="text-center">{d.eventType && <Badge variant="info">{EVENT_LABELS[d.eventType] ?? d.eventType}</Badge>}</td>
                              <td className="text-right">
                                {d.aiScore != null ? <span className={`num font-semibold text-sm ${d.aiScore >= 18 ? "text-gold" : "text-tx-3"}`}>{d.aiScore.toFixed(1)}</span> : "-"}
                              </td>
                              <td className="text-center">
                                {d.isActionable ? <Badge variant="success">적합</Badge> : d.excludeReason ? <Badge variant="default">제외</Badge> : <Badge variant="default">미달</Badge>}
                              </td>
                              <td className="max-w-xs hidden md:table-cell"><span className="text-xs text-tx-3 truncate block" title={d.aiReasoning ?? undefined}>{d.aiReasoning}</span></td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {disclosureData.pagination && disclosureData.pagination.totalCount > 0 && (
                    <Pagination current={disclosurePagination.page} total={disclosureData.pagination.totalPages} totalCount={disclosureData.pagination.totalCount} onPrev={disclosurePagination.handlePrevPage} onNext={disclosurePagination.handleNextPage} />
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Pagination({ current, total, totalCount, onPrev, onNext }: { current: number; total: number; totalCount: number; onPrev: () => void; onNext: () => void }) {
  return (
    <div className="px-3 md:px-5 py-3 flex items-center justify-between border-t border-border">
      <span className="text-xs text-tx-3">총 <span className="num text-tx-2">{totalCount}</span>건</span>
      <div className="flex items-center gap-2 md:gap-3 text-xs">
        <button onClick={onPrev} disabled={current <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">이전</button>
        <span className="num text-tx-2 px-1">{current} / {total}</span>
        <button onClick={onNext} disabled={current >= total} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">다음</button>
      </div>
    </div>
  );
}
