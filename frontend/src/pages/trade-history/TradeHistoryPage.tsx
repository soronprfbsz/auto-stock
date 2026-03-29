import TradeTable from "@/widgets/trade-table/TradeTable";

export function Component() {
  return (
    <div className="space-y-5 animate-enter">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-semibold text-tx">매매 이력</h1>
      </div>
      <div className="v-card">
        <div className="flex items-center px-4 py-3 border-b border-white/[0.06]">
          <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3">체결 내역</span>
        </div>
        <div className="p-4">
          <TradeTable />
        </div>
      </div>
    </div>
  );
}
