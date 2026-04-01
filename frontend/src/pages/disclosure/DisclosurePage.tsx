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
import usePagination from "@/shared/hooks/usePagination";

interface Disclosure {
  id: string;
  rceptNo: string;
  stockCode: string;
  corpName: string;
  reportNm: string;
  rceptDt: string;
  eventType: string | null;
  aiScore: number | null;
  aiSentiment: string | null;
  aiReasoning: string | null;
  isActionable: boolean;
  excludeReason: string | null;
  entryScore: number | null;
  enteredPrice: number | null;
  enteredAt: string | null;
  exitDueAt: string | null;
  createdAt: string;
}

const EVENT_LABELS: Record<string, string> = {
  earnings: "실적",
  contract: "수주",
  buyback: "자사주",
  approval: "승인",
  other: "기타",
};

interface CollectResult {
  collected: number;
  analyzed: number;
  actionable: number;
  message: string;
}

export function Component() {
  const queryClient = useQueryClient();
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const collectMutation = useMutation({
    mutationFn: () => apiClient.post<CollectResult>("/disclosures/collect").then((r) => r.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["disclosures"] });
    },
  });

  const { data, isLoading } = useQuery({
    queryKey: ["disclosures", page],
    queryFn: () =>
      apiClient
        .get<{ items: Disclosure[]; pagination: { totalCount: number; totalPages: number } }>(
          "/disclosures",
          { params: { page, perPage, scoredOnly: true } },
        )
        .then((r) => r.data),
  });

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in flex items-center justify-between">
        <div>
          <h1 className="text-lg md:text-xl font-bold">공시 분석</h1>
          <p className="text-xs md:text-sm text-tx-3 mt-0.5">DART 공시 수집 및 AI 점수 분석 결과</p>
        </div>
        <Button
          size="sm"
          variant="primary"
          disabled={collectMutation.isPending}
          onClick={() => collectMutation.mutate()}
        >
          <RefreshCw size={13} className={collectMutation.isPending ? "animate-spin" : ""} />
          {collectMutation.isPending ? "수집 중..." : "공시 수집"}
        </Button>
      </div>

      {collectMutation.data && (
        <div className={`animate-in text-sm px-4 py-2.5 rounded-lg ${
          collectMutation.data.actionable > 0 ? "bg-gold/10 text-gold" : "bg-bg text-tx-2"
        }`}>
          {collectMutation.data.message}
        </div>
      )}

      <div className="ui-card animate-in delay-1">
        <div className="px-4 md:px-5 py-3 border-b border-border">
          <span className="text-sm font-semibold text-tx-2">공시 목록</span>
        </div>
        {isLoading ? (
          <Spinner />
        ) : !data?.items?.length ? (
          <EmptyState icon="📰" message="수집된 공시가 없습니다" description="16시에 DART 공시가 자동 수집됩니다" />
        ) : (
          <div>
            <div className="overflow-x-auto">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th className="text-center">수집일</th>
                    <th>종목</th>
                    <th>공시 제목</th>
                    <th className="text-center">유형</th>
                    <th className="text-right">AI 점수</th>
                    <th className="text-center">판정</th>
                    <th className="text-right hidden md:table-cell">진입가</th>
                    <th className="text-center hidden md:table-cell">만기</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((d) => (
                    <tr key={d.id}>
                      <td className="text-center num text-tx-3 text-xs whitespace-nowrap">
                        {d.rceptDt.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}
                      </td>
                      <td className="whitespace-nowrap">
                        <Link to={`/stocks/${d.stockCode}`} className="hover:text-gold transition-colors">
                          <span className="font-medium">{d.corpName}</span>
                          <span className="text-tx-3 text-xs ml-1.5 num">{d.stockCode}</span>
                        </Link>
                      </td>
                      <td className="max-w-xs">
                        <span className="text-xs text-tx-2 line-clamp-1" title={d.reportNm}>
                          {d.reportNm}
                        </span>
                      </td>
                      <td className="text-center">
                        {d.eventType && (
                          <Badge variant="info">{EVENT_LABELS[d.eventType] ?? d.eventType}</Badge>
                        )}
                      </td>
                      <td className="text-right">
                        {d.aiScore != null ? (
                          <span className={`num font-semibold text-sm ${d.aiScore >= 18 ? "text-gold" : "text-tx-3"}`}>
                            {d.aiScore.toFixed(1)}
                          </span>
                        ) : (
                          <span className="text-tx-3">-</span>
                        )}
                      </td>
                      <td className="text-center">
                        {d.enteredAt ? (
                          <Badge variant="success">진입</Badge>
                        ) : d.excludeReason ? (
                          <span title={d.excludeReason ?? undefined}><Badge variant="default">제외</Badge></span>
                        ) : d.isActionable ? (
                          <Badge variant="warning">대기</Badge>
                        ) : (
                          <Badge variant="default">미달</Badge>
                        )}
                      </td>
                      <td className="text-right num text-tx-2 text-xs hidden md:table-cell">
                        {d.enteredPrice ? formatKrw(d.enteredPrice) : "-"}
                      </td>
                      <td className="text-center num text-tx-3 text-xs hidden md:table-cell whitespace-nowrap">
                        {d.exitDueAt ? formatDateTime(d.exitDueAt) : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* AI 근거 — 테이블 아래 확장 */}
            <div className="px-4 md:px-5 py-3 space-y-3 border-t border-border">
              <p className="text-xs font-semibold text-tx-3">최근 AI 분석 근거</p>
              {data.items
                .filter((d) => d.aiReasoning)
                .slice(0, 3)
                .map((d) => (
                  <div key={d.id} className="bg-bg rounded-lg p-3">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="text-xs font-medium">{d.corpName}</span>
                      <span className="num text-xs text-tx-3">{d.stockCode}</span>
                      {d.aiScore != null && (
                        <span className={`num text-xs font-semibold ${d.aiScore >= 18 ? "text-gold" : "text-tx-3"}`}>
                          {d.aiScore.toFixed(1)}점
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-tx-2 leading-relaxed line-clamp-3">{d.aiReasoning}</p>
                  </div>
                ))}
            </div>

            {data.pagination && data.pagination.totalCount > 0 && (
              <div className="px-3 md:px-5 py-3 flex items-center justify-between border-t border-border">
                <span className="text-xs text-tx-3">
                  총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건
                </span>
                <div className="flex items-center gap-2 md:gap-3 text-xs">
                  <button onClick={handlePrevPage} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">이전</button>
                  <span className="num text-tx-2 px-1">{page} / {data.pagination.totalPages}</span>
                  <button onClick={handleNextPage} disabled={page >= data.pagination.totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">다음</button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
