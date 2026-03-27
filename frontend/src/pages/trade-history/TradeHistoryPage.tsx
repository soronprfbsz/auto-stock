import TradeTable from "@/widgets/trade-table/TradeTable";
import Card from "@/shared/ui/Card";

export function Component() {
    return (
        <div className="space-y-4">
            <h1 className="text-xl font-bold">매매 이력</h1>
            <Card>
                <TradeTable />
            </Card>
        </div>
    );
}
