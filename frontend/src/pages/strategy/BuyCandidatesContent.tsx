import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { formatKrw } from "@/shared/lib/format-number";
import usePagination from "@/shared/hooks/usePagination";

interface Disclosure {
  id: string; rceptNo: string; stockCode: string; corpName: string; reportNm: string; rceptDt: string;
  eventType: string | null; aiScore: number | null; aiSentiment: string | null; aiReasoning: string | null;
  isActionable: boolean; excludeReason: string | null; entryScore: number | null; enteredPrice: number | null;
  enteredAt: string | null; exitDueAt: string | null; createdAt: string;
}

type StrategyFilter = "all" | "swing" | "swing_rsi_momentum" | "closing_price" | "breakout" | "pullback" | "scalping";
type StatusFilter = "all" | "actionable" | "entered" | "excluded";

const STRATEGY_FILTERS: { key: StrategyFilter; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "swing", label: "스윙(공시)" },
  { key: "swing_rsi_momentum", label: "스윙(RSI)" },
  { key: "closing_price", label: "Dante" },
  { key: "breakout", label: "종가돌파추격" },
  { key: "pullback", label: "눌림목반등" },
  { key: "scalping", label: "스캘핑 (실시간)" },
];

interface ScreenerCandidate {
  stockCode: string;
  stockName: string;
  currentPrice: number;
  changeRate: number;
  volumeChangeRate: number;
}
interface ScreenerStatus {
  isRunning: boolean;
  candidateCount: number;
  lastScreenedAt: string | null;
  candidates: ScreenerCandidate[];
}
const STATUS_FILTERS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "actionable", label: "대기" },
  { key: "entered", label: "진입" },
  { key: "excluded", label: "미달/제외" },
];

const EVENT_LABELS: Record<string, string> = { earnings: "실적", contract: "수주", buyback: "자사주", approval: "승인", other: "기타" };

function getStrategySource(reportNm: string): { type: string; label: string; color: string } {
  if (reportNm.includes("[RSI모멘텀")) return { type: "swing_rsi_momentum", label: "스윙(RSI)", color: "text-purple-400" };
  if (reportNm.includes("[종가베팅")) return { type: "closing_price", label: "Dante", color: "text-orange-400" };
  if (reportNm.includes("[돌파추격")) return { type: "breakout", label: "종가돌파추격", color: "text-emerald-400" };
  if (reportNm.includes("[눌림목반등")) return { type: "pullback", label: "눌림목반등", color: "text-cyan-400" };
  return { type: "swing", label: "스윙(공시)", color: "text-blue-400" };
}

function parseRsiMeta(reportNm: string): { rsi?: string; bb?: string; crossType?: string } | null {
  if (!reportNm.includes("[RSI모멘텀")) return null;
  const rsiMatch = reportNm.match(/RSI=([\d.]+)/);
  const bbMatch = reportNm.match(/BB상단=([\d,]+)/);
  const cross = reportNm.includes("[신규크로스]") ? "신규 크로스" : "지속";
  return { rsi: rsiMatch?.[1], bb: bbMatch?.[1], crossType: cross };
}

function getStatusInfo(d: Disclosure): { label: string; variant: "success" | "warning" | "default" | "info" } {
  if (d.enteredAt) return { label: "진입", variant: "success" };
  if (d.excludeReason) return { label: "제외", variant: "default" };
  if (d.isActionable) return { label: "대기", variant: "warning" };
  return { label: "미달", variant: "default" };
}

export function BuyCandidatesContent() {
  const [strategyFilter, setStrategyFilter] = useState<StrategyFilter>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const isScalping = strategyFilter === "scalping";

  const { data, isLoading } = useQuery({
    queryKey: ["buy-candidates", page, strategyFilter, statusFilter],
    queryFn: () =>
      apiClient
        .get<{ items: Disclosure[]; pagination: { totalCount: number; totalPages: number } }>("/disclosures", {
          params: {
            page, perPage, scoredOnly: true,
            ...(strategyFilter !== "all" && strategyFilter !== "scalping" && { strategyType: strategyFilter }),
            ...(statusFilter !== "all" && { status: statusFilter }),
          },
        })
        .then((r) => r.data),
    enabled: !isScalping,
  });

  const { data: screenerData } = useQuery({
    queryKey: ["screener", "status"],
    queryFn: () => apiClient.get<ScreenerStatus>("/screener/status").then((r) => r.data),
    refetchInterval: 10_000,
    enabled: isScalping,
  });

  const summary = data?.items
    ? {
        total: data.pagination.totalCount,
        actionable: data.items.filter((d) => d.isActionable && !d.enteredAt).length,
        entered: data.items.filter((d) => d.enteredAt).length,
      }
    : null;

  return (
    <div className="space-y-4">
      <p className="text-xs text-tx-3">전략별 종목 스캔 결과와 매수 대상을 관리합니다. 전략 탭에서 스캔 버튼으로 수동 실행 가능합니다.</p>

      {/* 필터 바 */}
      <div className="flex flex-wrap gap-3">
        <div className="flex gap-1 bg-bg rounded-lg p-0.5">
          {STRATEGY_FILTERS.map((f) => (
            <button
              key={f.key}
              onClick={() => setStrategyFilter(f.key)}
              className={`px-3 py-1.5 text-xs rounded-md transition-colors ${strategyFilter === f.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}
            >{f.label}</button>
          ))}
        </div>
        {!isScalping && (
          <div className="flex gap-1 bg-bg rounded-lg p-0.5">
            {STATUS_FILTERS.map((f) => (
              <button
                key={f.key}
                onClick={() => setStatusFilter(f.key)}
                className={`px-3 py-1.5 text-xs rounded-md transition-colors ${statusFilter === f.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}
              >{f.label}</button>
            ))}
          </div>
        )}
      </div>

      {/* 스캘핑 실시간 후보 */}
      {isScalping && (
        <div className="space-y-3">
          <div className="flex items-center gap-3">
            <div className="py-1.5 px-3 rounded-md bg-bg">
              <span className="text-[10px] text-tx-3">상태</span>
              <p className={`text-sm font-bold ${screenerData?.isRunning ? "text-green-500" : "text-tx-3"}`}>
                {screenerData?.isRunning ? "실행 중" : "중지"}
              </p>
            </div>
            <div className="py-1.5 px-3 rounded-md bg-bg">
              <span className="text-[10px] text-tx-3">추적 종목</span>
              <p className="text-sm font-bold num">{screenerData?.candidateCount ?? 0}종목</p>
            </div>
            {screenerData?.lastScreenedAt && (
              <div className="py-1.5 px-3 rounded-md bg-bg">
                <span className="text-[10px] text-tx-3">마지막 스캔</span>
                <p className="text-xs num text-tx-2">{formatDateTime(screenerData.lastScreenedAt)}</p>
              </div>
            )}
          </div>
          {!screenerData?.candidates?.length ? (
            <div className="ui-card"><EmptyState icon="⚡" message="스캘핑 추적 종목 없음" description="스캘핑 전략이 활성화되면 실시간 종목이 표시됩니다" /></div>
          ) : (
            <div className="space-y-2">
              {screenerData.candidates.map((c) => (
                <div key={c.stockCode} className="ui-card overflow-hidden">
                  <div className="p-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Link to={`/stocks/${c.stockCode}`} className="hover:text-gold transition-colors">
                          <span className="text-sm font-semibold">{c.stockName}</span>
                          <span className="text-xs text-tx-3 num ml-1.5">{c.stockCode}</span>
                        </Link>
                        <Badge variant="info">스캘핑</Badge>
                      </div>
                      <div className="flex items-center gap-3 text-xs num">
                        <span className="text-tx-2">{formatKrw(c.currentPrice)}</span>
                        <span className={c.changeRate >= 0 ? "c-up" : "c-down"}>{c.changeRate >= 0 ? "+" : ""}{c.changeRate.toFixed(1)}%</span>
                        <span className="text-tx-3">거래량 {c.volumeChangeRate.toFixed(0)}%↑</span>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 요약 (스캘핑 외) */}
      {!isScalping && summary && (
        <div className="flex gap-3">
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-tx-3">전체</span>
            <span className="ml-2 text-sm font-bold num">{summary.total}</span>
          </div>
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-gold">대기</span>
            <span className="ml-2 text-sm font-bold num text-gold">{summary.actionable}</span>
          </div>
          <div className="py-1.5 px-3 rounded-md bg-bg">
            <span className="text-[10px] text-green-500">진입</span>
            <span className="ml-2 text-sm font-bold num text-green-500">{summary.entered}</span>
          </div>
        </div>
      )}

      {/* 리스트 (스캘핑 외) */}
      {isScalping ? null : isLoading ? (
        <Spinner />
      ) : !data?.items?.length ? (
        <div className="ui-card">
          <EmptyState icon="📊" message="매수 대상이 없습니다" description="전략 탭에서 스캔을 실행하거나, 자동 스캔 시간(15:40~16:00)을 기다려주세요" />
        </div>
      ) : (
        <div className="space-y-2">
          {data.items.map((d) => {
            const strategy = getStrategySource(d.reportNm);
            const rsiMeta = parseRsiMeta(d.reportNm);
            const status = getStatusInfo(d);
            const isExpanded = expandedId === d.id;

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
                        <Badge variant={status.variant}>{status.label}</Badge>
                        <span className={`text-[10px] font-medium ${strategy.color}`}>{strategy.label}</span>
                      </div>

                      {/* 핵심 지표 */}
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-tx-2">
                        <span className="text-tx-3 num">{d.rceptDt.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}</span>

                        {strategy.type === "swing" && (
                          <>
                            {d.eventType && <Badge variant="info">{EVENT_LABELS[d.eventType] ?? d.eventType}</Badge>}
                            <span className="line-clamp-1 max-w-xs text-tx-3" title={d.reportNm}>{d.reportNm}</span>
                          </>
                        )}

                        {strategy.type === "swing_rsi_momentum" && rsiMeta && (
                          <>
                            <span>RSI <span className="num font-medium text-tx">{rsiMeta.rsi}</span></span>
                            {rsiMeta.bb && <span>BB상단 <span className="num font-medium">{rsiMeta.bb}</span></span>}
                            <Badge variant="info">{rsiMeta.crossType}</Badge>
                          </>
                        )}
                      </div>
                    </div>

                    {/* 점수 + 토글 */}
                    <div className="flex items-center gap-2 shrink-0">
                      {d.aiScore != null && (
                        <div className="text-right">
                          <p className={`text-lg font-bold num leading-tight ${d.aiScore >= 18 ? "text-gold" : "text-tx-3"}`}>{d.aiScore.toFixed(0)}</p>
                          <p className="text-[9px] text-tx-3">/30점</p>
                        </div>
                      )}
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

                  {/* 확장: AI 분석 상세 */}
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
                          <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-1">AI 분석</p>
                          <p className="text-xs text-tx-2 leading-relaxed bg-bg rounded-lg p-3 whitespace-pre-line">{d.aiReasoning}</p>
                        </div>
                      )}
                      {strategy.type === "swing" && (
                        <div className="flex items-center gap-3 text-xs text-tx-3">
                          {d.eventType && <span>이벤트: {EVENT_LABELS[d.eventType] ?? d.eventType}</span>}
                          {d.aiSentiment && <span>감정: {d.aiSentiment}</span>}
                          {d.entryScore != null && <span>진입점수: <span className="num">{d.entryScore.toFixed(1)}</span></span>}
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
      {!isScalping && data?.pagination && data.pagination.totalCount > 0 && (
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
