import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import DecisionBadge from "@/entities/ai-decision/ui/DecisionBadge";
import { aiDecisionApi } from "@/entities/ai-decision/api";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel } from "@/shared/lib/strategy-label";
import usePagination from "@/shared/hooks/usePagination";

type Category = "all" | "trade" | "disclosure";
type StrategyFilter = "all" | "swing" | "swing_rsi_momentum" | "closing_price" | "breakout" | "pullback";

const CATEGORIES: { key: Category; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "trade", label: "매매 판단 (스캘핑)" },
  { key: "disclosure", label: "전략 스크리닝" },
];

const STRATEGY_FILTERS: { key: StrategyFilter; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "swing", label: "스윙(공시)" },
  { key: "swing_rsi_momentum", label: "스윙(RSI)" },
  { key: "closing_price", label: "Dante" },
  { key: "breakout", label: "종가돌파추격" },
  { key: "pullback", label: "눌림목반등" },
];

const EVENT_LABELS: Record<string, string> = { earnings: "실적", contract: "수주", buyback: "자사주", approval: "승인", other: "기타" };

interface Disclosure {
  id: string; stockCode: string; corpName: string; reportNm: string; rceptDt: string;
  eventType: string | null; aiScore: number | null; aiReasoning: string | null;
  isActionable: boolean; excludeReason: string | null; createdAt: string;
}

function getStrategySource(reportNm: string): { label: string; color: string } {
  if (reportNm.includes("[RSI모멘텀")) return { label: "스윙(RSI)", color: "text-purple-400" };
  if (reportNm.includes("[종가베팅")) return { label: "Dante", color: "text-orange-400" };
  if (reportNm.includes("[돌파추격")) return { label: "종가돌파추격", color: "text-emerald-400" };
  if (reportNm.includes("[눌림목반등")) return { label: "눌림목반등", color: "text-cyan-400" };
  return { label: "스윙(공시)", color: "text-blue-400" };
}

export function AiLogContent({ initialStrategy }: { initialStrategy?: string } = {}) {
  const resolvedInitialCategory: Category =
    initialStrategy === "scalping" ? "trade" : initialStrategy ? "disclosure" : "all";
  const [category, setCategory] = useState<Category>(resolvedInitialCategory);
  const [strategyFilter, setStrategyFilter] = useState<StrategyFilter>(
    initialStrategy && initialStrategy !== "scalping" && STRATEGY_FILTERS.some((f) => f.key === initialStrategy)
      ? (initialStrategy as StrategyFilter)
      : "all",
  );
  const tradePagination = usePagination();
  const disclosurePagination = usePagination();

  const { data: tradeData, isLoading: tradeLoading } = useQuery({
    queryKey: ["ai-logs", tradePagination.page],
    queryFn: () => aiDecisionApi.getList({ page: tradePagination.page, perPage: tradePagination.perPage }).then((r) => r.data),
    enabled: category !== "disclosure",
  });

  const { data: disclosureData, isLoading: disclosureLoading } = useQuery({
    queryKey: ["ai-disclosures", disclosurePagination.page, strategyFilter],
    queryFn: () => apiClient.get<{ items: Disclosure[]; pagination: { totalCount: number; totalPages: number } }>("/disclosures", {
      params: {
        page: disclosurePagination.page,
        perPage: disclosurePagination.perPage,
        scoredOnly: true,
        ...(strategyFilter !== "all" && { strategyType: strategyFilter }),
      },
    }).then((r) => r.data),
    enabled: category !== "trade",
  });

  const showTrade = category === "all" || category === "trade";
  const showDisclosure = category === "all" || category === "disclosure";
  const isLoading = (showTrade && tradeLoading) || (showDisclosure && disclosureLoading);

  return (
    <div className="space-y-4">
      {/* 카테고리 필터 */}
      <div className="flex flex-wrap gap-3">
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
        {/* 전략 필터 (스크리닝 탭) */}
        {(category === "all" || category === "disclosure") && (
          <div className="flex gap-1 bg-bg rounded-lg p-0.5">
            {STRATEGY_FILTERS.map((f) => (
              <button
                key={f.key}
                onClick={() => setStrategyFilter(f.key)}
                className={`px-3 py-1.5 text-xs rounded-md transition-colors ${
                  strategyFilter === f.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"
                }`}
              >{f.label}</button>
            ))}
          </div>
        )}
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
                            <td className="text-center">{d.strategyType && <Badge variant="default">{getStrategyLabel(d.strategyType)}</Badge>}</td>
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
                          const source = getStrategySource(d.reportNm);
                          return (
                            <tr key={d.id}>
                              <td className="text-center num text-tx-3 text-xs whitespace-nowrap">{d.rceptDt.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}</td>
                              <td className="whitespace-nowrap">
                                <Link to={`/stocks/${d.stockCode}`} className="hover:text-gold transition-colors">
                                  <span className="font-medium">{d.corpName}</span><span className="text-tx-3 text-xs ml-1.5 num">{d.stockCode}</span>
                                </Link>
                              </td>
                              <td className="text-center"><span className={`text-[10px] font-medium ${source.color}`}>{source.label}</span></td>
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
