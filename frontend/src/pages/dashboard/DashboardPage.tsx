import PortfolioSummary from "@/widgets/portfolio-summary/PortfolioSummary";
import EngineStatus from "@/widgets/engine-status/EngineStatus";
import { ScreenerStatus } from "@/widgets/screener-status/ScreenerStatus";
import TradeTable from "@/widgets/trade-table/TradeTable";
import Card from "@/shared/ui/Card";
import StartEngineButton from "@/features/engine/start-engine/StartEngineButton";
import StopEngineButton from "@/features/engine/stop-engine/StopEngineButton";

export function Component() {
    return (
        <div className="space-y-4">
            <div className="flex items-center justify-between">
                <h1 className="text-xl font-bold">대시보드</h1>
                <div className="flex gap-2">
                    <StartEngineButton />
                    <StopEngineButton />
                </div>
            </div>
            <PortfolioSummary />
            <EngineStatus />
            <ScreenerStatus />
            <Card title="최근 매매">
                <TradeTable />
            </Card>
        </div>
    );
}
