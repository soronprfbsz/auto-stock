import TradeTable from "@/widgets/trade-table/TradeTable";

export function Component() {
    return (
        <div className="space-y-6">
            <div className="animate-fade-in-up">
                <h1 className="text-2xl font-bold tracking-tight">매매 이력</h1>
                <p className="text-sm text-text-muted mt-1">체결된 매매 내역을 조회합니다</p>
            </div>
            <div className="animate-fade-in-up stagger-1 glass-card p-0 overflow-hidden">
                <TradeTable />
            </div>
        </div>
    );
}
