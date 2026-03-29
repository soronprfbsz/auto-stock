import TradeTable from "@/widgets/trade-table/TradeTable";

export function Component() {
  return (
    <div className="space-y-5 animate-in">
      <div>
        <h1 className="text-xl font-bold">매매 이력</h1>
        <p className="text-sm text-tx-3 mt-1">체결 내역</p>
      </div>
      <TradeTable />
    </div>
  );
}
