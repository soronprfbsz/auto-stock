import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { RefreshCw } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { formatKrw } from "@/shared/lib/format-number";
import { getDisplayScore, getDisplayScoreScale, isPassingDisplayScore } from "@/shared/lib/disclosure-score";
import usePagination from "@/shared/hooks/usePagination";

interface Disclosure {
  id: string; rceptNo: string; stockCode: string; corpName: string; reportNm: string; rceptDt: string;
  eventType: string | null; aiScore: number | null; aiSentiment: string | null; aiReasoning: string | null;
  isActionable: boolean; excludeReason: string | null; entryScore: number | null; enteredPrice: number | null;
  enteredAt: string | null; exitDueAt: string | null; createdAt: string;
}

const EVENT_LABELS: Record<string, string> = { earnings: "실적", contract: "수주", buyback: "자사주", approval: "승인", other: "기타" };

interface CollectResult { collected: number; analyzed: number; actionable: number; message: string }

export function DisclosureContent() {
  const queryClient = useQueryClient();
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const collectMutation = useMutation({
    mutationFn: () => apiClient.post<CollectResult>("/disclosures/collect").then((r) => r.data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["disclosures"] }),
  });

  const { data, isLoading } = useQuery({
    queryKey: ["disclosures", page],
    queryFn: () => apiClient.get<{ items: Disclosure[]; pagination: { totalCount: number; totalPages: number } }>("/disclosures", { params: { page, perPage, scoredOnly: true } }).then((r) => r.data),
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-xs text-text-3">DART 공시 수집 및 점수 분석 결과 (스윙 전략)</p>
        <Button size="sm" variant="primary" disabled={collectMutation.isPending} onClick={() => collectMutation.mutate()}>
          <RefreshCw size={13} className={collectMutation.isPending ? "animate-spin" : ""} />
          {collectMutation.isPending ? "수집 중..." : "공시 수집"}
        </Button>
      </div>

      {collectMutation.data && (
        <div className={`text-sm px-4 py-2.5 rounded-lg ${collectMutation.data.actionable > 0 ? "bg-brand/10 text-brand" : "bg-bg text-text-2"}`}>
          {collectMutation.data.message}
        </div>
      )}

      <div className="ui-card">
        {isLoading ? <Spinner /> : !data?.items?.length ? (
          <EmptyState icon="📰" message="수집된 공시가 없습니다" description="공시 수집 버튼을 클릭하거나 16시에 자동 수집됩니다" />
        ) : (
          <div>
            <div className="overflow-x-auto">
              <table className="ui-table">
                <thead><tr>
                  <th className="text-center">수집일</th><th>종목</th><th>공시 제목</th>
                  <th className="text-center">유형</th><th className="text-right">평가 점수</th>
                  <th className="text-center">판정</th>
                  <th className="text-right hidden md:table-cell">진입가</th>
                  <th className="text-center hidden md:table-cell">만기</th>
                </tr></thead>
                <tbody>
                  {data.items.map((d) => {
                    const displayScore = getDisplayScore(d.entryScore, d.aiScore);
                    const scoreScale = getDisplayScoreScale(d.entryScore, d.aiScore);
                    const scorePassed = isPassingDisplayScore(displayScore, scoreScale);
                    return (
                    <tr key={d.id}>
                      <td className="text-center num text-text-3 text-xs whitespace-nowrap">{d.rceptDt.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}</td>
                      <td className="whitespace-nowrap">
                        <Link to={`/stocks/${d.stockCode}`} className="hover:text-brand transition-colors">
                          <span className="font-medium">{d.corpName}</span><span className="text-text-3 text-xs ml-1.5 num">{d.stockCode}</span>
                        </Link>
                      </td>
                      <td className="max-w-xs"><span className="text-xs text-text-2 line-clamp-1" title={d.reportNm}>{d.reportNm}</span></td>
                      <td className="text-center">{d.eventType && <Badge variant="info">{EVENT_LABELS[d.eventType] ?? d.eventType}</Badge>}</td>
                      <td className="text-right">
                        {displayScore != null ? <span className={`num font-semibold text-sm ${scorePassed ? "text-brand" : "text-text-3"}`}>{displayScore.toFixed(1)}{scoreScale != null ? `/${scoreScale}` : ""}</span> : <span className="text-text-3">-</span>}
                      </td>
                      <td className="text-center">
                        {d.enteredAt ? <Badge variant="success">진입</Badge> : d.excludeReason ? <span title={d.excludeReason ?? undefined}><Badge variant="default">제외</Badge></span> : d.isActionable ? <Badge variant="warning">대기</Badge> : <Badge variant="default">미달</Badge>}
                      </td>
                      <td className="text-right num text-text-2 text-xs hidden md:table-cell">{d.enteredPrice ? formatKrw(d.enteredPrice) : "-"}</td>
                      <td className="text-center num text-text-3 text-xs hidden md:table-cell whitespace-nowrap">{d.exitDueAt ? formatDateTime(d.exitDueAt) : "-"}</td>
                    </tr>
                  )})}
                </tbody>
              </table>
            </div>

            <div className="px-4 md:px-5 py-3 space-y-3 border-t border-line">
              <p className="text-xs font-semibold text-text-3">최근 분석 근거</p>
              {data.items.filter((d) => d.aiReasoning).slice(0, 3).map((d) => {
                const displayScore = getDisplayScore(d.entryScore, d.aiScore);
                const scoreScale = getDisplayScoreScale(d.entryScore, d.aiScore);
                const scorePassed = isPassingDisplayScore(displayScore, scoreScale);
                return (
                <div key={d.id} className="bg-bg rounded-lg p-3">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="text-xs font-medium">{d.corpName}</span>
                    <span className="num text-xs text-text-3">{d.stockCode}</span>
                    {displayScore != null && <span className={`num text-xs font-semibold ${scorePassed ? "text-brand" : "text-text-3"}`}>{displayScore.toFixed(1)}{scoreScale != null ? `/${scoreScale}` : ""}점</span>}
                  </div>
                  <p className="text-xs text-text-2 leading-relaxed line-clamp-3">{d.aiReasoning}</p>
                </div>
              )})}
            </div>

            {data.pagination && data.pagination.totalCount > 0 && (
              <div className="px-3 md:px-5 py-3 flex items-center justify-between border-t border-line">
                <span className="text-xs text-text-3">총 <span className="num text-text-2">{data.pagination.totalCount}</span>건</span>
                <div className="flex items-center gap-2 md:gap-3 text-xs">
                  <button onClick={handlePrevPage} disabled={page <= 1} className="text-text-3 hover:text-text transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">이전</button>
                  <span className="num text-text-2 px-1">{page} / {data.pagination.totalPages}</span>
                  <button onClick={handleNextPage} disabled={page >= data.pagination.totalPages} className="text-text-3 hover:text-text transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">다음</button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
