import { useQuery } from "@tanstack/react-query";
import Spinner from "@/shared/ui/Spinner";
import Badge from "@/shared/ui/Badge";
import { settingApi } from "@/entities/setting/api";

export function Component() {
    const { data: rulesData, isLoading } = useQuery({
        queryKey: ["trading-rules"],
        queryFn: () => settingApi.getTradingRules().then((r) => r.data),
    });

    return (
        <div className="space-y-6">
            <div className="animate-fade-in-up">
                <h1 className="text-2xl font-bold tracking-tight">시스템 설정</h1>
                <p className="text-sm text-text-muted mt-1">매매 원칙 및 시스템 규칙을 관리합니다</p>
            </div>

            <div className="animate-fade-in-up stagger-1 glass-card p-0 overflow-hidden">
                <div className="px-5 py-4 border-b border-border/50">
                    <h2 className="text-xs font-medium text-text-muted uppercase tracking-wider">매매 원칙</h2>
                </div>
                {isLoading ? (
                    <div className="flex justify-center p-12"><Spinner /></div>
                ) : (
                    <table className="w-full text-left text-sm">
                        <thead className="border-b border-border bg-surface/50">
                            <tr>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">이름</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">유형</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">우선순위</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">상태</th>
                                <th className="px-4 py-3 text-xs font-medium text-text-muted uppercase tracking-wider">설명</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rulesData?.items.map((r) => (
                                <tr key={r.id} className="border-b border-border/50 hover:bg-surface/40 transition-colors">
                                    <td className="px-4 py-3 font-medium text-text-primary">{r.name}</td>
                                    <td className="px-4 py-3 font-mono text-xs text-text-secondary">{r.ruleType}</td>
                                    <td className="px-4 py-3 font-mono text-text-primary">{r.priority}</td>
                                    <td className="px-4 py-3">
                                        <Badge label={r.isActive ? "활성" : "비활성"} variant={r.isActive ? "success" : "default"} />
                                    </td>
                                    <td className="px-4 py-3 text-xs text-text-muted max-w-xs truncate">{r.description || "-"}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </div>
        </div>
    );
}
