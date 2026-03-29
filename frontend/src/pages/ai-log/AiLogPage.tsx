import { useQuery } from "@tanstack/react-query";
import Spinner from "@/shared/ui/Spinner";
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
        <div className="space-y-6">
            <div className="animate-fade-in-up">
                <h1 className="text-2xl font-bold tracking-tight">AI 판단 로그</h1>
                <p className="text-sm text-text-muted mt-1">AI 모델의 매매 판단 이력을 조회합니다</p>
            </div>

            <div className="animate-fade-in-up stagger-1 glass-card p-0 overflow-hidden">
                {isLoading ? (
                    <div className="flex justify-center p-12"><Spinner /></div>
                ) : (
                    <div>
                        <table className="w-full text-left text-sm">
                            <thead className="border-b border-border bg-surface/50">
                                <tr>
                                    <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">시간</th>
                                    <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">종목</th>
                                    <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">판단</th>
                                    <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">신뢰도</th>
                                    <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">모델</th>
                                    <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">근거</th>
                                </tr>
                            </thead>
                            <tbody>
                                {data?.items.map((d) => (
                                    <tr key={d.id} className="border-b border-border/50 hover:bg-surface/40 transition-colors">
                                        <td className="px-4 py-3 text-xs text-text-muted font-mono whitespace-nowrap">{formatDateTime(d.decidedAt)}</td>
                                        <td className="px-4 py-3 font-mono text-accent text-sm">{d.stockCode}</td>
                                        <td className="px-4 py-3"><DecisionBadge decision={d.decision} /></td>
                                        <td className="px-4 py-3 font-mono text-sm text-text-primary">
                                            {d.confidence ? (
                                                <span className="text-accent">{(d.confidence * 100).toFixed(0)}%</span>
                                            ) : (
                                                <span className="text-text-muted">-</span>
                                            )}
                                        </td>
                                        <td className="px-4 py-3">
                                            <span className="text-xs text-text-muted font-mono">{d.provider}</span>
                                            <span className="text-xs text-text-muted mx-1">/</span>
                                            <span className="text-xs text-text-secondary font-mono">{d.model}</span>
                                        </td>
                                        <td className="px-4 py-3 max-w-xs">
                                            <span className="text-xs text-text-muted truncate block" title={d.responseText ?? undefined}>
                                                {d.responseText}
                                            </span>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                        {data?.pagination && (
                            <div className="px-4 py-3 flex items-center justify-between border-t border-border/50">
                                <span className="text-sm text-text-muted">총 <span className="font-mono text-text-secondary">{data.pagination.totalCount}</span>건</span>
                                <div className="flex items-center gap-2">
                                    <button
                                        onClick={handlePrevPage}
                                        disabled={page <= 1}
                                        className="px-3 py-1.5 text-xs rounded-lg border border-border text-text-secondary hover:border-accent hover:text-accent transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
                                    >
                                        이전
                                    </button>
                                    <span className="text-xs font-mono text-text-muted px-2">
                                        {page} / {data.pagination.totalPages}
                                    </span>
                                    <button
                                        onClick={handleNextPage}
                                        disabled={page >= data.pagination.totalPages}
                                        className="px-3 py-1.5 text-xs rounded-lg border border-border text-text-secondary hover:border-accent hover:text-accent transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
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
