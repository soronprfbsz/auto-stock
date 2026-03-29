import TradeTable from "@/widgets/trade-table/TradeTable";

export function Component() {
  return (
    <div className="space-y-4 md:space-y-5 animate-in">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">매매 이력</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">체결 내역</p>
      </div>
      <TradeTable />
    </div>
  );
}
