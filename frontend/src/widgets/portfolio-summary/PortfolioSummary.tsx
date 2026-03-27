import { useQuery } from "@tanstack/react-query";
import Card from "@/shared/ui/Card";
import Spinner from "@/shared/ui/Spinner";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { apiClient } from "@/shared/api/client";

interface DashboardSummary {
    totalAsset: number;
    totalProfitLoss: number;
    profitRate: number;
    holdingCount: number;
    todayTradeCount: number;
}

export default function PortfolioSummary() {
    const { data, isLoading } = useQuery({
        queryKey: ["dashboard", "summary"],
        queryFn: () => apiClient.get<DashboardSummary>("/dashboards/summary").then((r) => r.data),
        refetchInterval: 30000,
    });

    if (isLoading) return <Card><Spinner /></Card>;
    if (!data) return null;

    const isProfit = data.totalProfitLoss >= 0;

    return (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Card title="총 자산">
                <div className="text-xl font-bold">{formatKrw(data.totalAsset)}</div>
            </Card>
            <Card title="평가 손익">
                <div className={`text-xl font-bold ${isProfit ? "text-red-600" : "text-blue-600"}`}>
                    {formatKrw(data.totalProfitLoss)}
                </div>
                <div className={`text-sm ${isProfit ? "text-red-500" : "text-blue-500"}`}>
                    {formatPercent(data.profitRate)}
                </div>
            </Card>
            <Card title="보유 종목">
                <div className="text-xl font-bold">{data.holdingCount}종목</div>
            </Card>
            <Card title="오늘 거래">
                <div className="text-xl font-bold">{data.todayTradeCount}건</div>
            </Card>
        </div>
    );
}
