import { useQuery } from "@tanstack/react-query";
import Badge from "@/shared/ui/Badge";
import Card from "@/shared/ui/Card";
import { apiClient } from "@/shared/api/client";

interface StatusData {
    isDataCollectorRunning: boolean;
    isTradingEngineRunning: boolean;
    isRealMode: boolean;
    watchedStockCount: number;
}

export default function EngineStatus() {
    const { data } = useQuery({
        queryKey: ["dashboard", "status"],
        queryFn: () => apiClient.get<StatusData>("/dashboards/status").then((r) => r.data),
        refetchInterval: 10000,
    });

    if (!data) return null;

    return (
        <Card title="시스템 상태">
            <div className="flex flex-wrap gap-2">
                <Badge label={data.isRealMode ? "실전" : "모의"} variant={data.isRealMode ? "danger" : "info"} />
                <Badge label={data.isDataCollectorRunning ? "수집기 실행중" : "수집기 중지"} variant={data.isDataCollectorRunning ? "success" : "default"} />
                <Badge label={data.isTradingEngineRunning ? "엔진 실행중" : "엔진 중지"} variant={data.isTradingEngineRunning ? "success" : "default"} />
                <Badge label={data.watchedStockCount + "종목 감시중"} variant="info" />
            </div>
        </Card>
    );
}
