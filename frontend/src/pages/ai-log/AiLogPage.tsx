import { useQuery } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import DecisionBadge from "@/entities/ai-decision/ui/DecisionBadge";
import { aiDecisionApi } from "@/entities/ai-decision/api";
import { formatDateTime } from "@/shared/lib/format-date";
import usePagination from "@/shared/hooks/usePagination";

export function Component() {
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const { data, isLoading } = useQuery({
    queryKey: ["ai-logs", page],
    queryFn: () => aiDecisionApi.getList({ page, perPage }).then((r) => r.data),
  });

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">AI 판단 로그</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">AI 매매 판단 이력</p>
      </div>

      <div className="ui-card animate-in delay-1">
        <div className="px-4 md:px-5 py-3 border-b border-border">
          <span className="text-sm font-semibold text-tx-2">판단 이력</span>
        </div>
        {isLoading ? (
          <Spinner />
        ) : !data?.items?.length ? (
          <EmptyState icon="🤖" message="AI 판단 이력이 없습니다" description="엔진이 실행되면 AI 판단 결과가 기록됩니다" />
        ) : (
          <div>
            <div className="overflow-x-auto">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th className="text-center">시간</th>
                    <th>종목</th>
                    <th className="text-center">판단</th>
                    <th className="text-right hidden md:table-cell">신뢰도</th>
                    <th className="hidden md:table-cell">모델</th>
                    <th className="hidden md:table-cell">근거</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((d) => (
                    <tr key={d.id}>
                      <td className="text-center num text-tx-3 text-xs whitespace-nowrap">
                        {formatDateTime(d.decidedAt)}
                      </td>
                      <td className="num text-gold text-sm">{d.stockCode}</td>
                      <td className="text-center">
                        <DecisionBadge decision={d.decision} />
                      </td>
                      <td className="text-right hidden md:table-cell">
                        {d.confidence ? (
                          <span className="num text-gold text-sm">
                            {(d.confidence * 100).toFixed(0)}%
                          </span>
                        ) : (
                          <span className="text-tx-3">-</span>
                        )}
                      </td>
                      <td className="hidden md:table-cell">
                        <span className="text-xs text-tx-3 num">{d.provider}</span>
                        <span className="text-xs text-tx-3 mx-1">/</span>
                        <span className="text-xs text-tx-2 num">{d.model}</span>
                      </td>
                      <td className="max-w-xs hidden md:table-cell">
                        <span
                          className="text-xs text-tx-3 truncate block"
                          title={d.responseText ?? undefined}
                        >
                          {d.responseText}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.pagination && data.pagination.totalCount > 0 && (
              <div className="px-3 md:px-5 py-3 flex items-center justify-between border-t border-border">
                <span className="text-xs text-tx-3">
                  총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건
                </span>
                <div className="flex items-center gap-2 md:gap-3 text-xs">
                  <button
                    onClick={handlePrevPage}
                    disabled={page <= 1}
                    className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1"
                  >
                    이전
                  </button>
                  <span className="num text-tx-2 px-1">
                    {page} / {data.pagination.totalPages}
                  </span>
                  <button
                    onClick={handleNextPage}
                    disabled={page >= data.pagination.totalPages}
                    className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1"
                  >
                    다음
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
