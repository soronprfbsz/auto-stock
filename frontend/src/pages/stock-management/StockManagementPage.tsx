import { useQuery } from "@tanstack/react-query";
import Spinner from "@/shared/ui/Spinner";
import Badge from "@/shared/ui/Badge";
import AddStockForm from "@/features/stock/add-stock/AddStockForm";
import RemoveStockButton from "@/features/stock/remove-stock/RemoveStockButton";
import { stockApi } from "@/entities/stock/api";
import { formatDateTime } from "@/shared/lib/format-date";

export function Component() {
    const { data, isLoading } = useQuery({
        queryKey: ["stocks"],
        queryFn: () => stockApi.getList().then((r) => r.data),
    });

    return (
        <div className="space-y-6">
            <div className="animate-fade-in-up">
                <h1 className="text-2xl font-bold tracking-tight">종목 관리</h1>
                <p className="text-sm text-text-muted mt-1">감시 종목을 추가하거나 제거합니다</p>
            </div>

            <div className="animate-fade-in-up stagger-1 glass-card p-5">
                <h2 className="text-xs font-medium text-text-muted uppercase tracking-wider mb-4">종목 추가</h2>
                <AddStockForm />
            </div>

            <div className="animate-fade-in-up stagger-2 glass-card p-0 overflow-hidden">
                <div className="px-5 py-4 border-b border-border/50">
                    <h2 className="text-xs font-medium text-text-muted uppercase tracking-wider">감시 종목 목록</h2>
                </div>
                {isLoading ? (
                    <div className="flex justify-center p-12"><Spinner /></div>
                ) : (
                    <table className="w-full text-left text-sm">
                        <thead className="border-b border-border bg-surface/50">
                            <tr>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">종목코드</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">종목명</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">시장</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">상태</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">등록일</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider"></th>
                            </tr>
                        </thead>
                        <tbody>
                            {data?.items.map((s) => (
                                <tr key={s.id} className="border-b border-border/50 hover:bg-surface/40 transition-colors">
                                    <td className="px-4 py-3 font-mono text-accent text-sm">{s.stockCode}</td>
                                    <td className="px-4 py-3 font-medium text-text-primary">{s.stockName}</td>
                                    <td className="px-4 py-3 text-text-secondary text-xs font-mono">{s.market.toUpperCase()}</td>
                                    <td className="px-4 py-3">
                                        <Badge label={s.isActive ? "활성" : "비활성"} variant={s.isActive ? "success" : "default"} />
                                    </td>
                                    <td className="px-4 py-3 text-xs text-text-muted font-mono">{formatDateTime(s.createdAt)}</td>
                                    <td className="px-4 py-3"><RemoveStockButton stockCode={s.stockCode} /></td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </div>
        </div>
    );
}
